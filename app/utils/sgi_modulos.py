"""Menu de módulos e entrada única entre os sistemas do hospital (SGI, SGI Saúde Integrada, RH, Notas fiscais, Repasse).

O MESMO arquivo fica nos cinco sistemas, com o sgi-modulos.js e o sgi-modulos.css. Cada sistema chama registrar() uma vez.

Menu: a tag do sgi-modulos.js entra antes do </body> só quando a resposta é uma página HTML 200 sem compressão, a página
tem o `marcador` da casca da equipe (login, impressão, TV e portais ficam de fora sozinhos) e pode_ver() diz que é da equipe.

Entrada única (sso=...): o link do menu vai para /sso/ir/<destino> NESTE sistema. Quem está logado aqui ganha um passe
assinado (HMAC-SHA256 com SGI_SSO_SEGREDO, o mesmo nos cinco .env) que vale 60 segundos e uma vez só, e vai para
<destino>/sso/entrar. Lá o passe é conferido e a pessoa entra com a conta DELA naquele sistema, casada pelo código de
usuário do MV ou pelo CPF (nunca pelo nome). Sem conta casada: uma página explica e manda para o login do sistema; quem
entra com a senha uma vez fica ligado (sso_vinculos.json do sistema) e da próxima vez entra direto.
O passe não leva senha nem dado de paciente: só código do MV, CPF, e-mail e nome de quem clicou.
Sem SGI_SSO_SEGREDO o menu continua funcionando como link comum (cada sistema pede o próprio login).

Login central (central=True, SGI_LOGIN_CENTRAL=1): o SGI (Cirurgia), que confere a senha do MV, é o login de todos.
- O login de cada sistema, aberto num navegador que já entrou pelo login central (cookie COOKIE_DICA, só "1"), manda
  para <SGI>/sso/central?para=<sistema>. Lá, quem já está logado e liberado volta na hora com um passe; quem não está
  entra uma vez com a senha do MV e volta logado. Sem o cookie, o login de sempre abre como antes.
- ?local=1 (e /sso/local) abre o login do próprio sistema, sem desviar: para quem não tem usuário no MV e para emergência.
- Sair de um sistema que entrou pelo login central encerra também o login central (<SGI>/sso/sair), para o "Entrar"
  não pôr a pessoa de volta sozinho.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from html import escape

# endereço de cada sistema (a entrada única é <endereço>/sso/entrar). A lista que aparece no menu está no sgi-modulos.js.
MODULOS = {
    'sgi': 'https://agendamento.maxdayhospital.com',
    'sgi-saude': 'https://agendamento.maxdayhospital.com/max',
    'rh': 'https://rh.maxdayhospital.com',
    'nf': 'http://192.168.1.90:5004',
    'repasse': 'https://medicos.maxdayhospital.com',
    'bi': 'http://192.168.1.11:3021',  # porta de entrada do Metabase (bi-maxday/deploy/srv11/bi_sso): o Metabase não tem SSO
}
VALIDADE = 60          # segundos que o passe vale
PENDENTE_SEG = 600     # quanto tempo a ligação da conta espera o login com senha
COOKIE_PENDENTE = 'sgi_sso_pendente'  # fora da sessão: o login de cada sistema limpa a sessão
CENTRAL = 'sgi'        # o login central: o SGI (Cirurgia) confere a senha do MV
COOKIE_DICA = 'sgi_central'      # "este navegador entra pelo login central" (só "1", nenhum dado da pessoa)
COOKIE_IR = 'sgi_central_ir'     # no login central: para qual sistema voltar depois de entrar (assinado, 10 min)
DICA_SEG = 180 * 86400
NOMES = {'sgi': 'SGI', 'sgi-saude': 'SGI Saúde Integrada', 'rh': 'RH', 'nf': 'Notas fiscais', 'repasse': 'Repasse Médico', 'bi': 'BI'}
_lock = threading.Lock()


def _b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip('=')


def _deb64(s):
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def so_digitos(v):
    return ''.join(c for c in str(v or '') if c.isdigit())


def limpar_ident(ident):
    """Só os campos que passam entre sistemas, normalizados."""
    i = ident or {}
    cpf = so_digitos(i.get('cpf'))
    return {k: v for k, v in (('mv', str(i.get('mv') or '').strip().upper()), ('cpf', cpf if len(cpf) == 11 else ''),
                              ('email', str(i.get('email') or '').strip().lower()), ('nome', str(i.get('nome') or '').strip()[:80]))
            if v}


def volta_ok(v):
    """Caminho do próprio site (/...), nunca outro endereço."""
    return (isinstance(v, str) and v.startswith('/') and not v.startswith('//') and '\\' not in v and len(v) <= 500
            and all(32 < ord(c) < 127 for c in v))


def selar(segredo, prefixo, dados):
    corpo = _b64(json.dumps(dados, separators=(',', ':'), ensure_ascii=False).encode())
    return corpo + '.' + _b64(hmac.new(segredo.encode(), (prefixo + corpo).encode(), hashlib.sha256).digest())


def abrir(segredo, prefixo, valor):
    """Dados de um cookie selado e ainda no prazo ("ate"), ou {}."""
    try:
        corpo, ass = (valor or '').split('.', 1)
        certo = _b64(hmac.new(segredo.encode(), (prefixo + corpo).encode(), hashlib.sha256).digest())
        d = json.loads(_deb64(corpo)) if hmac.compare_digest(certo, ass) else {}
    except Exception:  # noqa: BLE001
        return {}
    return d if isinstance(d, dict) and float(d.get('ate') or 0) >= time.time() else {}


def assinar(segredo, dados):
    corpo = _b64(json.dumps(dados, separators=(',', ':'), ensure_ascii=False).encode())
    return corpo + '.' + _b64(hmac.new(segredo.encode(), corpo.encode(), hashlib.sha256).digest())


def conferir(segredo, passe, para, pasta, agora=None):
    """Devolve os dados do passe ou levanta ValueError (motivo curto, sem o passe)."""
    try:
        corpo, ass = (passe or '').split('.', 1)
    except ValueError:
        raise ValueError('passe malformado')
    certo = _b64(hmac.new(segredo.encode(), corpo.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(certo, ass):
        raise ValueError('assinatura')
    try:
        d = json.loads(_deb64(corpo))
    except Exception:  # noqa: BLE001
        raise ValueError('conteúdo')
    agora = time.time() if agora is None else agora
    if d.get('v') != 1 or d.get('para') != para or d.get('de') not in MODULOS:
        raise ValueError('destino')
    if not (agora - 5 <= float(d.get('exp') or 0) <= agora + VALIDADE + 5):
        raise ValueError('vencido')
    n = str(d.get('n') or '')
    if len(n) < 16 or not n.replace('-', '').replace('_', '').isalnum():
        raise ValueError('nonce')
    _usar_nonce(pasta, n, agora)
    return d


def _usar_nonce(pasta, n, agora):
    """Uma vez só, mesmo com vários processos (arquivo criado com O_EXCL)."""
    d = os.path.join(pasta, 'sso_usados')
    os.makedirs(d, exist_ok=True)
    try:
        fd = os.open(os.path.join(d, n), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    except FileExistsError:
        raise ValueError('passe já usado')
    if secrets.randbelow(50) == 0:  # limpeza de vez em quando
        for f in os.listdir(d):
            try:
                if agora - os.path.getmtime(os.path.join(d, f)) > 3600:
                    os.remove(os.path.join(d, f))
            except OSError:
                pass


# ---------------------------------------------------------------- contas ligadas (primeira entrada com senha)

def _arq_vinculos(pasta):
    return os.path.join(pasta, 'sso_vinculos.json')


def vinculos(pasta):
    try:
        with open(_arq_vinculos(pasta), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def ligar(pasta, chave, ident):
    """Guarda que a conta local `chave` é desta pessoa (código do MV e/ou CPF)."""
    ident = limpar_ident(ident)
    if not (ident.get('mv') or ident.get('cpf')):
        return
    with _lock:
        d = vinculos(pasta)
        # a mesma pessoa não fica ligada a duas contas
        for k in [k for k, v in d.items() if k != str(chave) and ((ident.get('mv') and v.get('mv') == ident['mv'])
                                                                  or (ident.get('cpf') and v.get('cpf') == ident['cpf']))]:
            d.pop(k)
        d[str(chave)] = {'mv': ident.get('mv', ''), 'cpf': ident.get('cpf', ''), 'em': time.strftime('%Y-%m-%d %H:%M')}
        os.makedirs(pasta, exist_ok=True)
        tmp = _arq_vinculos(pasta) + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, _arq_vinculos(pasta))


def _tokens_nome(n):
    import unicodedata
    t = unicodedata.normalize('NFKD', str(n or '')).encode('ascii', 'ignore').decode().lower()
    return [x for x in ''.join(c if c.isalpha() else ' ' for c in t).split() if x not in ('da', 'de', 'do', 'das', 'dos', 'e')]


def mesmo_nome(a, b):
    """Primeiro nome igual e mais um nome em comum: trava contra ligar a conta de outra pessoa num computador
    compartilhado (alguém clicou e outra pessoa entrou com a senha)."""
    ta, tb = _tokens_nome(a), _tokens_nome(b)
    return bool(ta and tb and ta[0] == tb[0] and set(ta[1:]) & set(tb[1:]))


def chave_ligada(pasta, ident):
    ident = limpar_ident(ident)
    achou = [k for k, v in vinculos(pasta).items()
             if (ident.get('mv') and v.get('mv') == ident['mv']) or (ident.get('cpf') and v.get('cpf') == ident['cpf'])]
    return achou[0] if len(achou) == 1 else None


# ---------------------------------------------------------------- páginas curtas (sem template de nenhum sistema)

def _pagina(titulo, texto, botao, href):
    return (f'<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
            f'initial-scale=1"><title>{escape(titulo)}</title><style>body{{margin:0;min-height:100vh;display:grid;place-items:center;'
            f'background:#f3f6fa;font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#12233d}}main{{max-width:440px;'
            f'margin:16px;padding:28px;background:#fff;border:1px solid #d9dee6;border-radius:14px;box-shadow:0 8px 24px rgba(15,30,60,.08)}}'
            f'h1{{font-size:19px;margin:0 0 10px}}p{{margin:0 0 18px;color:#3c4a5e}}a{{display:inline-block;padding:10px 18px;'
            f'border-radius:9px;background:#1f5fbf;color:#fff;text-decoration:none;font-weight:600}}</style></head><body><main>'
            f'<h1>{escape(titulo)}</h1><p>{escape(texto)}</p><a href="{escape(href)}">{escape(botao)}</a></main></body></html>')


# ---------------------------------------------------------------- registro

def registrar(app, atual, alvo, marcador, pode_ver, url_estatico, pasta_estatico, sso=None, liberados=None, central=False):
    """atual: id do sistema (MODULOS); alvo: data-alvo ("seletor|modo;..."); marcador: texto que a casca da equipe tem no
    HTML; pode_ver(): bool; url_estatico(nome) -> URL; pasta_estatico: pasta dos 2 arquivos.
    sso: dict com segredo, pasta (onde guardar passes usados e contas ligadas), quem() -> {chave, nome, mv?, cpf?, email?}
    ou None, achar(ident) -> chave local ou None, logar(chave) -> URL para onde ir depois de entrar (ou None se a conta não
    pode entrar), url_login() -> URL do login, completar(ident) -> ident (opcional: acha código do MV pelo CPF e vice-versa).
    liberados: quem vê o menu e usa a entrada única (SGI_MODULOS_LIBERADOS no .env), separados por vírgula: código do
    usuário do MV, CPF, e-mail ou "<sistema>:<conta local>" (ex.: sgi:64). Vazio = ninguém vê o menu.
    central: liga o login central (SGI_LOGIN_CENTRAL=1). Usa do sso: login_endpoint e sair_endpoint (endpoints do login
    e do sair deste sistema); no SGI (CENTRAL) também inicio() -> URL da tela inicial e sair() -> encerra a sessão."""
    from flask import abort, make_response, redirect, request, url_for

    usa_sso = bool(sso and len(sso.get('segredo') or '') >= 32)
    usa_central = bool(central and usa_sso)
    sou_central = atual == CENTRAL
    lista = {x.strip().upper() for x in str(liberados or '').split(',') if x.strip()}

    def liberado():
        """Quem está logado aqui está na lista de liberados? (pelo código do MV, CPF, e-mail ou conta local)"""
        if not lista or not sso:
            return False
        eu = sso['quem']()
        if not eu or eu.get('chave') is None:
            return False
        lig = vinculos(sso['pasta']).get(str(eu['chave'])) or {}
        tem = {str(v).strip().upper() for v in (eu.get('mv'), so_digitos(eu.get('cpf')), eu.get('email'), lig.get('mv'), lig.get('cpf'),
                                                 f"{atual}:{eu['chave']}") if v}
        return bool(tem & lista)

    def _versao():
        try:
            return int(os.path.getmtime(os.path.join(pasta_estatico, 'sgi-modulos.js')))
        except OSError:
            return 0

    def _completar(ident):
        ident = limpar_ident(ident)
        if sso.get('completar') and not (ident.get('mv') and ident.get('cpf')):
            try:
                ident = limpar_ident({**ident, **{k: v for k, v in (sso['completar'](dict(ident)) or {}).items() if v}})
            except Exception:  # noqa: BLE001 - MV fora do ar: segue com o que tem
                pass
        return ident

    @app.after_request
    def _sgi_modulos(resp):
        try:
            if usa_sso and request.cookies.get(COOKIE_PENDENTE):
                _ligar_pendente(resp)
            if usa_central:
                resp = _central_depois(resp)
            if (resp.status_code != 200 or resp.mimetype != 'text/html' or resp.direct_passthrough or resp.is_streamed
                    or resp.headers.get('Content-Encoding')):
                return resp
            corpo = resp.get_data(as_text=True)
            fim = corpo.rfind('</body>')
            if fim < 0 or marcador not in corpo or 'sgi-modulos.js' in corpo or not pode_ver() or not liberado():
                return resp
            v = _versao()

            def url(nome):  # o sistema pode ja por ?v= no url_for do static
                u = url_estatico(nome)
                return escape(u + ('&' if '?' in u else '?') + f'm={v}')
            ir = url_for('sgi_sso_ir', destino='X')[:-1]
            tag = (f'<link rel="stylesheet" href="{url("sgi-modulos.css")}">'
                   f'<script src="{url("sgi-modulos.js")}" charset="utf-8" data-atual="{escape(atual)}" '
                   f'data-alvo="{escape(alvo)}" data-ir="{escape(ir)}" defer></script>')
            resp.set_data(corpo[:fim] + tag + corpo[fim:])
        except Exception:  # noqa: BLE001 - o menu nunca derruba a página
            pass
        return resp

    def _caminho_cookie():
        return (request.script_root or '') + '/'

    def _ligar_pendente(resp):
        p = abrir(sso['segredo'], 'pend:', request.cookies.get(COOKIE_PENDENTE))
        if not p:
            resp.delete_cookie(COOKIE_PENDENTE, path=_caminho_cookie())
            return
        eu = sso['quem']()
        if not eu or eu.get('chave') is None:
            return  # ainda não entrou
        ident = p.get('ident') or {}
        if mesmo_nome(ident.get('nome'), eu.get('nome')):  # entrou com a senha: liga a conta a quem veio do outro sistema
            ligar(sso['pasta'], eu['chave'], ident)
            app.logger.info('SSO: conta ligada na primeira entrada')
        else:
            app.logger.warning('SSO: conta NÃO ligada (o nome de quem entrou não confere com o de quem clicou)')
        resp.delete_cookie(COOKIE_PENDENTE, path=_caminho_cookie())

    @app.route('/sso/ir/<destino>', endpoint='sgi_sso_ir')
    def _sso_ir(destino):
        if destino not in MODULOS:
            abort(404)
        base = MODULOS[destino]
        if destino == atual:
            return redirect(base + '/')
        eu = sso['quem']() if usa_sso and liberado() else None
        return (_passe(destino, eu) if eu else None) or redirect(base + '/')

    def _passe(destino, eu, volta=''):
        """Redirect com o passe para <destino>/sso/entrar, ou None se a pessoa não tem código do MV nem CPF."""
        lig = vinculos(sso['pasta']).get(str(eu.get('chave'))) or {}
        ident = _completar({**{k: v for k, v in lig.items() if k in ('mv', 'cpf')}, **{k: v for k, v in eu.items() if v}})
        if not (ident.get('mv') or ident.get('cpf')):
            return None
        dados = {'v': 1, 'de': atual, 'para': destino, 'exp': int(time.time()) + VALIDADE, 'n': secrets.token_urlsafe(18),
                 'id': ident}
        if volta_ok(volta):
            dados['volta'] = volta
        resp = redirect(MODULOS[destino] + '/sso/entrar?t=' + assinar(sso['segredo'], dados))
        resp.headers['Referrer-Policy'] = 'no-referrer'
        resp.headers['Cache-Control'] = 'no-store'
        return resp

    def _por_dica(resp):
        """Marca o navegador como "entra pelo login central" (no domínio do hospital, vale para os sistemas dele)."""
        h = (request.host or '').split(':')[0].lower()
        dominio = '.maxdayhospital.com' if h.endswith('.maxdayhospital.com') or h == 'maxdayhospital.com' else None
        resp.set_cookie(COOKIE_DICA, '1', max_age=DICA_SEG, path='/', domain=dominio, httponly=True,
                        secure=request.is_secure, samesite='Lax')

    @app.route('/sso/local', endpoint='sgi_sso_local')
    def _sso_local():
        """Login do próprio sistema, sem desviar para o login central."""
        u = sso['url_login']() if sso and sso.get('url_login') else '/'
        return redirect(u + ('&' if '?' in u else '?') + 'local=1')

    @app.route('/sso/entrar', endpoint='sgi_sso_entrar')
    def _sso_entrar():
        if not usa_sso:
            return redirect('/')
        login = url_for('sgi_sso_local')
        try:
            d = conferir(sso['segredo'], request.args.get('t', ''), atual, sso['pasta'])
        except ValueError as e:
            app.logger.warning('SSO recusado: %s', e)  # sem o passe e sem dado da pessoa
            return _pagina('Não deu para entrar direto', 'O link de entrada venceu ou já foi usado. Volte ao outro sistema e '
                           'clique de novo no menu Módulos, ou entre com o seu login.', 'Ir para o login', login), 400
        ident = _completar(d.get('id'))
        chave = None
        try:
            chave = sso['achar'](dict(ident))
        except Exception:  # noqa: BLE001
            app.logger.exception('SSO: falha ao procurar a conta')
        if chave is None:
            chave = chave_ligada(sso['pasta'], ident)
        destino = None
        if chave is not None:
            try:
                destino = sso['logar'](chave)
            except Exception:  # noqa: BLE001
                app.logger.exception('SSO: falha ao entrar')
        if destino:
            app.logger.info('SSO: entrou vindo de %s', d.get('de'))
            volta = d.get('volta')
            if volta_ok(volta):
                raiz = request.script_root or ''
                destino = volta if not raiz or volta == raiz or volta.startswith(raiz + '/') else raiz + volta
            resp = redirect(destino)
            resp.headers['Referrer-Policy'] = 'no-referrer'
            if usa_central and not request.cookies.get(COOKIE_DICA):
                _por_dica(resp)
            return resp
        valor = selar(sso['segredo'], 'pend:', {'ident': ident, 'ate': time.time() + PENDENTE_SEG})
        resp = make_response(_pagina('Primeira vez por aqui', 'Não achamos uma conta sua neste sistema ligada ao seu usuário do MV. Entre '
                       'uma vez com o login e a senha deste sistema: a conta fica ligada e, das próximas vezes, o menu Módulos '
                       'entra direto.', 'Entrar com o meu login', login))
        resp.set_cookie(COOKIE_PENDENTE, valor, max_age=PENDENTE_SEG, path=_caminho_cookie(), httponly=True,
                        secure=request.is_secure, samesite='Lax')
        return resp

    # ------------------------------------------------------------ login central

    def _logado():
        eu = sso['quem']()
        return eu if eu and eu.get('chave') is not None else None

    if usa_central and not sou_central:
        @app.before_request
        def _sgi_central_antes():
            """O login deste sistema, num navegador que entra pelo login central, vai para o login central."""
            if (request.method != 'GET' or request.endpoint != sso.get('login_endpoint') or not request.cookies.get(COOKIE_DICA)
                    or any(request.args.get(k) for k in ('local', 'force', 'trocar'))):
                return None
            try:
                if (sso['logado']() if sso.get('logado') else _logado()):
                    return None
            except Exception:  # noqa: BLE001 - na dúvida, o login de sempre
                return None
            volta = request.args.get('next') or request.args.get('prox') or ''
            base = request.host_url.rstrip('/')
            if volta.startswith(base + '/'):
                volta = volta[len(base):]
            from urllib.parse import urlencode
            q = {'para': atual, **({'volta': volta} if volta_ok(volta) else {})}
            return redirect(MODULOS[CENTRAL] + '/sso/central?' + urlencode(q))

    def _central_depois(resp):
        if not sou_central:
            # sair daqui, tendo entrado pelo login central: encerra o central também (senão o "Entrar" põe de volta)
            if (request.endpoint and request.endpoint == sso.get('sair_endpoint') and request.cookies.get(COOKIE_DICA)
                    and 300 <= resp.status_code < 400):
                resp.status_code = 302
                resp.headers['Location'] = MODULOS[CENTRAL] + '/sso/sair?de=' + atual
            return resp
        ir = abrir(sso['segredo'], 'ir:', request.cookies.get(COOKIE_IR)) if request.cookies.get(COOKIE_IR) else None
        if ir is not None and not ir:
            resp.delete_cookie(COOKIE_IR, path=_caminho_cookie())
        elif ir and 300 <= resp.status_code < 400 and request.endpoint != 'sgi_sso_central':
            # acabou de entrar (o login manda para a tela inicial): segue para o sistema de onde veio
            from urllib.parse import urlsplit, urlencode
            inicio = urlsplit(sso['inicio']()).path or '/'
            if urlsplit(resp.headers.get('Location', '')).path == inicio and _logado():
                resp.status_code = 302
                resp.headers['Location'] = url_for('sgi_sso_central') + '?' + urlencode(
                    {'para': ir['para'], **({'volta': ir['volta']} if volta_ok(ir.get('volta')) else {})})
                resp.delete_cookie(COOKIE_IR, path=_caminho_cookie())
        elif (ir and resp.status_code == 200 and resp.mimetype == 'text/html' and request.endpoint == sso.get('login_endpoint')
              and not resp.headers.get('Content-Encoding') and not resp.direct_passthrough and not resp.is_streamed):
            corpo = resp.get_data(as_text=True)
            i = corpo.find('<body')
            j = corpo.find('>', i) if i >= 0 else -1
            if j > 0:
                aviso = (f'<div role="status" style="position:relative;z-index:9999;margin:0;padding:10px 16px;background:#e8f0fc;'
                         f'border-bottom:1px solid #b9cdf0;color:#12233d;font:14px/1.4 system-ui,sans-serif;text-align:center">'
                         f'Entre com o seu usuário e a senha do MV. Depois você volta para o '
                         f'<strong>{escape(NOMES.get(ir["para"], ir["para"]))}</strong> já logado.</div>')
                resp.set_data(corpo[:j + 1] + aviso + corpo[j + 1:])
        if (resp.status_code == 200 and resp.mimetype == 'text/html' and not request.cookies.get(COOKIE_DICA)
                and request.endpoint != sso.get('login_endpoint')):
            try:
                if pode_ver() and liberado():  # pode_ver primeiro: só sessão, sem banco
                    _por_dica(resp)
            except Exception:  # noqa: BLE001
                pass
        return resp

    if usa_central and sou_central:
        @app.route('/sso/central', endpoint='sgi_sso_central')
        def _sso_central():
            para = request.args.get('para', '')
            volta = request.args.get('volta', '')
            if para not in MODULOS or para == atual:
                return redirect(sso['inicio']())
            eu = _logado()
            if eu:
                r = _passe(para, eu, volta) if liberado() else None
                if r is None:  # não liberado ou sem código do MV: volta para o login do próprio sistema
                    return redirect(MODULOS[para] + '/sso/local')
                if not request.cookies.get(COOKIE_DICA):
                    _por_dica(r)
                return r
            resp = redirect(sso['url_login']())
            resp.set_cookie(COOKIE_IR, selar(sso['segredo'], 'ir:', {'para': para, 'volta': volta if volta_ok(volta) else '',
                                                                     'ate': time.time() + PENDENTE_SEG}),
                            max_age=PENDENTE_SEG, path=_caminho_cookie(), httponly=True, secure=request.is_secure,
                            samesite='Lax')
            return resp

        @app.route('/sso/sair', endpoint='sgi_sso_sair')
        def _sso_sair():
            try:
                sso['sair']()
            except Exception:  # noqa: BLE001
                app.logger.exception('SSO: falha ao sair do login central')
            de = request.args.get('de', '')
            href = (url_for('sgi_sso_central') + '?para=' + de) if de in MODULOS and de != atual else sso['url_login']()
            resp = make_response(_pagina('Você saiu', 'A sua sessão foi encerrada. Para entrar de novo, use o seu usuário e '
                                         'a senha do MV.', 'Entrar de novo', href))
            resp.headers['Cache-Control'] = 'no-store'
            resp.delete_cookie(COOKIE_IR, path=_caminho_cookie())
            return resp

    return _sgi_modulos
