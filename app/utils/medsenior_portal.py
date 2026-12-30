"""Portal do credenciado da MedSênior (TopSaúde), lido pelo SGI. SÓ LEITURA.

O portal é ASP clássico dentro de um portal MVC: o login é por formulário (usuário e senha de
Configurações › Integrações, convênio 61) e as telas de autorização abrem num iframe. O SGI usa só a
tela "Autorização › Histórico de Pedido" (atd0021a.asp?ind_forma_abertura=H): digita o Nº do pedido e
lê o que a tela mostra:

  pedido(num)  situação do pedido, situação de cada sequência (com data de autorização e senha),
               procedimentos com a situação de cada um e as glosas/críticas da auditoria

A mesma tela tem botões que gravam (cancelar, confirmar execução, assumir, desbloquear, revisão):
o SGI nunca chama nenhum deles — só preenche o Nº do pedido e chama reexecute(), que é a pesquisa.
Conferido em 07/12/2026.
"""
import base64
import os
import queue
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

SITE = "https://ptlmedsenior.topsaude.com.br"
INICIO = SITE + "/PortalCredenciado"
AREA = SITE + "/PortalCredenciado/HomePortalCredenciado/Home/AreaLogada"
CONVENIO = 61
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
_TRAVA = threading.Lock()
# Sessão do portal guardada depois do login assistido (o login pede reCAPTCHA desde 11/12/2026).
# Vale como uma senha: fica em instance/ (fora do git), só com permissão do dono.
ARQ_SESSAO = Path(__file__).resolve().parents[2] / "instance" / "medsenior_sessao.json"
CAPTCHA_MSG = ("o portal pede o captcha \"Não sou um robô\" e a sessão guardada expirou: "
               "entre pelo botão Atualizar MedSênior em Configurações › Integrações")
VIEW = {"width": 1400, "height": 900}


class PortalErro(Exception):
    """Falha de acesso ao portal (mensagem legível)."""


# Lê a tela do pedido já aberta no iframe. Só lê o DOM.
_JS_LER = r"""
() => {
  const v = n => { const e = document.querySelector('[name="' + n + '"]'); return e ? (e.value || '').trim() : ''; };
  const txt = e => (e ? e.textContent : '').replace(/ /g, ' ').replace(/\s+/g, ' ').trim();
  const out = {numero: v('num_pedido'), situacao: v('nom_situacao'), data_situacao: v('data_situacao'),
               motivo_situacao: v('nom_situacao_ap'), beneficiario: v('nome_associado_cons'),
               carteira: v('num_associado'), data_solicitacao: v('data_solicitacao'),
               sequencias: [], itens: [], glosas: [], mensagem: ''};
  const tb = document.getElementById('tbTodosProcedimentos');
  if (tb) {
    // Mapeia pelo cabeçalho: a coluna "Prazos de Atendimento" só aparece em alguns pedidos.
    let tipo = null, cab = [];
    const col = (tds, nome) => { const i = cab.findIndex(h => h.startsWith(nome)); return i >= 0 && tds[i] ? txt(tds[i]) : ''; };
    for (const tr of tb.querySelectorAll('tr')) {
      const tds = Array.from(tr.children).filter(c => c.tagName === 'TD');
      if (!tds.length) continue;
      if (tds[0].classList.contains('grid_cabec')) {
        cab = tds.map(txt);
        tipo = cab[0].startsWith('Sequ') ? 'seq' : (/^C.digo/.test(cab[0]) ? 'item' : null);
        continue;
      }
      if (tipo === 'seq') {
        out.sequencias.push({seq: col(tds, 'Sequ'), carater: col(tds, 'Carater'), situacao: col(tds, 'Situa'),
                             critica: col(tds, 'Cr'), data_autorizacao: col(tds, 'Data autoriza'), senha: col(tds, 'Senha')});
      } else if (tipo === 'item') {
        out.itens.push({seq: tr.getAttribute('data-seq') || '', codigo: col(tds, 'C'), descricao: col(tds, 'Descri'),
                        qtd_solicitada: col(tds, 'Qtd. Solicitada') || col(tds, 'Qtd.Solicitada') || txt(tds[2]),
                        qtd_autorizada: col(tds, 'Qtd. Autorizada') || col(tds, 'Qtd.Autorizada') || txt(tds[3]),
                        situacao: col(tds, 'Situa')});
      }
    }
  }
  const xml = document.querySelector('[name="xml_autorizacao_glosa"]');
  if (xml && xml.value) {
    const d = new DOMParser().parseFromString(xml.value, 'text/xml');
    for (const g of d.querySelectorAll('DADOS')) {
      const c = k => { const e = g.querySelector(k); return e ? e.textContent.trim() : ''; };
      out.glosas.push({codigo: c('COD_MOTIVO_GLOSA'), liberacao: c('IND_LIBERACAO'), descricao: c('DESC_MOTIVO_GLOSA'),
                       obs: c('TXT_OBS'), seq: c('NUM_SEQ_PEDIDO'), item: c('NUM_SEQ_ITEM')});
    }
  }
  // Ocorrências do pedido (XML num textarea): é aqui que está a Carta Negativa com a glosa e o motivo.
  out.ocorrencias = [];
  for (const ta of document.querySelectorAll('textarea')) {
    if ((ta.value || '').indexOf('<AUTORIZACAO_OCORRENCIA>') < 0) continue;
    const d = new DOMParser().parseFromString(ta.value, 'text/xml');
    for (const g of d.querySelectorAll('DADOS')) {
      const c = k => { const e = g.querySelector(k); return e ? e.textContent.trim() : ''; };
      out.ocorrencias.push({data: c('DT_OCORRENCIA'), tipo: c('NOM_TIPO_OCORRENCIA'), obs_operadora: c('TXT_OBS_OPERADORA'),
                            obs: c('TXT_OBS'), seq: c('NUM_SEQ_PEDIDO')});
    }
  }
  out.mensagem = Array.from(document.querySelectorAll('[data-notify="message"]')).map(txt).join(' ');
  return out;
}
"""


class Portal:
    def __init__(self, pg):
        self.pg = pg

    def _frame(self):
        for f in self.pg.frames:
            if "atd0021a.asp" in f.url and "mvcToAsp" not in f.url:
                return f
        return None

    def _abrir_historico(self):
        pg = self.pg
        pg.goto(AREA, wait_until="domcontentloaded", timeout=60000)
        a = pg.locator("a[data-href*='atd0021a.asp?ind_forma_abertura=H']").first
        pg.evaluate("([h, t]) => abrirLink(h, t)", [a.get_attribute("data-href", timeout=30000), "Histórico de Pedido"])
        fim = time.time() + 40
        while time.time() < fim:
            f = self._frame()
            if f:
                try:
                    f.wait_for_selector("#num_pedido", timeout=5000)
                    return f
                except Exception:
                    pass
            pg.wait_for_timeout(1000)
        raise PortalErro("a tela Histórico de Pedido não abriu")

    def pedido(self, numero):
        """Dados do pedido; se a tela não responder, reabre o Histórico de Pedido e tenta de novo uma vez."""
        try:
            return self._pedido(numero)
        except PortalErro:
            self._abrir_historico()
            return self._pedido(numero)

    def _pedido(self, numero):
        """Dados do pedido no portal, ou None se o portal não o mostra para este prestador."""
        numero = re.sub(r"\D", "", str(numero or ""))
        if not numero:
            return None
        f = self._frame() or self._abrir_historico()
        try:
            f.evaluate("n => { document.getElementById('num_pedido').value = n; }", numero)
        except Exception:
            f = self._abrir_historico()
            f.evaluate("n => { document.getElementById('num_pedido').value = n; }", numero)
        f.evaluate("() => { window.__sgi_antiga = 1; }")  # marca a página atual para saber quando a nova chegou
        try:
            f.evaluate("reexecute()")  # a pesquisa da tela (posta o form para atd0021a.asp)
        except Exception:
            pass  # a página navega durante a chamada
        fim = time.time() + 45
        d = None
        while time.time() < fim:
            self.pg.wait_for_timeout(1500)
            f = self._frame()
            if not f:
                continue
            try:
                if f.evaluate("() => window.__sgi_antiga === 1"):
                    continue  # ainda é a página anterior
                d = f.evaluate(_JS_LER)
            except Exception:
                continue  # carregando
            if d.get("numero") == numero and d.get("situacao") and d.get("sequencias") and d.get("itens"):
                return d  # só com a tabela de procedimentos já carregada
            if "não encontrado" in (d.get("mensagem") or "").lower():
                return None
        if d is None:
            raise PortalErro(f"o portal não respondeu à consulta do pedido {numero}")
        return None


def _area_logada(pg):
    """Já dentro do portal (e não na tela de login)."""
    try:
        return "AreaLogada" in pg.url and not pg.query_selector("#login-form")
    except Exception:
        return False


def _menu_ok(pg, espera=15000):
    """O menu da área logada carregou (link do Histórico de Pedido)."""
    try:
        pg.wait_for_selector("a[data-href*='atd0021a.asp?ind_forma_abertura=H']", state="attached", timeout=espera)
        return True
    except Exception:
        return False


def _guardar_sessao(ctx):
    try:
        ARQ_SESSAO.parent.mkdir(exist_ok=True)
        tmp = ARQ_SESSAO.with_suffix(".tmp")
        ctx.storage_state(path=str(tmp))
        os.chmod(tmp, 0o600)
        os.replace(tmp, ARQ_SESSAO)
    except Exception as e:
        print(f"[MEDSENIOR_PORTAL] não guardou a sessão: {str(e).splitlines()[0][:150]}")


def sessao_guardada_em():
    """Quando a sessão do login assistido foi gravada pela última vez (ou None)."""
    try:
        from datetime import datetime
        return datetime.fromtimestamp(ARQ_SESSAO.stat().st_mtime)
    except OSError:
        return None


def _novo_contexto(nav, guardada=False):
    kw = {"viewport": VIEW, "locale": "pt-BR", "user_agent": UA}
    if guardada:
        kw["storage_state"] = str(ARQ_SESSAO)
    ctx = nav.new_context(**kw)
    pg = ctx.new_page()
    pg.on("dialog", lambda d: d.dismiss())  # nenhum confirm() do portal é aceito
    return ctx, pg


@contextmanager
def sessao():
    """Entra no portal e devolve um Portal pronto para ler pedidos. Uma sessão por vez no processo.

    Primeiro tenta a sessão guardada pelo login assistido; sem ela (ou expirada), o login pelo formulário —
    que hoje esbarra no reCAPTCHA e devolve CAPTCHA_MSG."""
    from app.utils.credenciais import obter
    from playwright.sync_api import sync_playwright
    with _TRAVA, sync_playwright() as pw:
        nav = pw.chromium.launch()
        try:
            ctx = pg = None
            if ARQ_SESSAO.exists():
                try:
                    ctx, pg = _novo_contexto(nav, guardada=True)
                    pg.goto(AREA, wait_until="domcontentloaded", timeout=60000)
                    pg.wait_for_timeout(2000)
                    # Sessão vencida no portal ainda abre a URL da AreaLogada, mas sem o menu: sem o link
                    # do Histórico de Pedido, a sessão não vale (em 28/12 os ciclos davam 10 timeouts de 30 s).
                    if not _area_logada(pg) or not _menu_ok(pg):
                        ctx.close()
                        ctx = pg = None
                except Exception:
                    ctx = pg = None
            if ctx is None:
                login, senha = obter(CONVENIO)  # Configurações › Integrações; sem ela, MEDSENIOR_LOGIN/SENHA do .env
                if not login or not senha:
                    raise PortalErro("Login da MedSênior não configurado (Configurações › Integrações).")
                ctx, pg = _novo_contexto(nav)
                try:
                    pg.goto(INICIO, wait_until="domcontentloaded", timeout=60000)
                    pg.fill("#usuario", login)
                    pg.fill("#senha", senha)
                    pg.click("#login-submit")
                    pg.wait_for_url("**/AreaLogada**", timeout=45000)
                except Exception as e:
                    try:
                        captcha = bool(pg.query_selector(".g-recaptcha"))
                    except Exception:
                        captcha = False
                    if captcha:
                        raise PortalErro(CAPTCHA_MSG)
                    raise PortalErro("o portal não aceitou o login (usuário/senha ou portal fora do ar): "
                                     f"{str(e).splitlines()[0][:100]}")
            yield Portal(pg)
            _guardar_sessao(ctx)  # cookies renovados para a próxima volta
        finally:
            nav.close()


# ------------------------------------------------------------------ login assistido (Integrações)
# A pessoa vê a tela do portal no SGI (imagens a cada segundo), marca o "Não sou um robô" e clica em
# ENTRAR; o SGI preenche usuário e senha sozinho (a senha nunca vai para o navegador de quem usa).
# Logado, guarda a sessão e já lê as guias. O SGI nunca resolve o captcha: só repassa os cliques.
# O Playwright síncrono só funciona na thread que o abriu, então tudo roda numa thread própria e
# as rotas só conversam com ela (cliques numa fila, imagem e estado em atributos).

ASSIST_SEG = 300
_assist = None
_assist_trava = threading.Lock()


class _Assistida:
    def __init__(self, usuario):
        self.usuario = usuario
        self.estado = "abrindo"   # abrindo | aguardando | lendo | pronto | erro | cancelado
        self.mensagem = "Abrindo o portal da MedSênior…"
        self.tela = None
        self.cliques = queue.Queue()
        self.inicio = time.time()
        self.parar = False
        self.resumo = None
        self.progresso = ""

    def viva(self):
        return self.estado in ("abrindo", "aguardando", "lendo")


def assistida_iniciar(usuario, ao_logar):
    """Abre o login assistido. ao_logar(portal, assistida) lê as guias e devolve o resumo.
    Devolve (ok, mensagem)."""
    global _assist
    with _assist_trava:
        if _assist and _assist.viva():
            if _assist.estado == "lendo":
                return False, f"{_assist.usuario} já está atualizando a MedSênior. Aguarde terminar."
            _assist.parar = True  # outra pessoa abriu e largou: recomeça para quem chegou agora
            time.sleep(1.5)
        _assist = _Assistida(usuario)
        threading.Thread(target=_assist_trabalho, args=(_assist, ao_logar),
                         name="medsenior-assistida", daemon=True).start()
    return True, "ok"


def assistida_estado():
    a = _assist
    if not a:
        return {"estado": "nenhum"}
    d = {"estado": a.estado, "mensagem": a.mensagem, "progresso": a.progresso, "usuario": a.usuario,
         "restam": max(0, int(ASSIST_SEG - (time.time() - a.inicio))) if a.estado == "aguardando" else None,
         "resumo": a.resumo}
    if a.estado == "aguardando" and a.tela:
        d["tela"] = base64.b64encode(a.tela).decode("ascii")
        d["largura"], d["altura"] = VIEW["width"], VIEW["height"]
    return d


def assistida_clicar(x, y):
    a = _assist
    if not a or a.estado != "aguardando":
        return False
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        return False
    if 0 <= x <= VIEW["width"] and 0 <= y <= VIEW["height"]:
        a.cliques.put((x, y))
        return True
    return False


def assistida_cancelar():
    a = _assist
    if a and a.estado in ("abrindo", "aguardando"):
        a.parar = True
        return True
    return False


def _assist_trabalho(a, ao_logar):
    from app.utils.credenciais import obter
    login, senha = obter(CONVENIO)
    if not login or not senha:
        a.estado, a.mensagem = "erro", "Login da MedSênior não configurado (salve usuário e senha acima)."
        return
    if not _TRAVA.acquire(timeout=120):
        a.estado, a.mensagem = "erro", "Uma leitura do portal da MedSênior está em andamento. Tente de novo em alguns minutos."
        return
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            nav = pw.chromium.launch()
            try:
                ctx, pg = _novo_contexto(nav)
                pg.goto(INICIO, wait_until="domcontentloaded", timeout=60000)
                pg.wait_for_selector("#usuario", timeout=30000)
                pg.fill("#usuario", login)
                pg.fill("#senha", senha)
                a.estado = "aguardando"
                a.mensagem = ("Usuário e senha já preenchidos. Clique em \"Não sou um robô\" (resolva as imagens se o "
                              "Google pedir) e depois em ENTRAR.")
                while True:
                    if a.parar:
                        a.estado, a.mensagem = "cancelado", "Login cancelado."
                        return
                    if time.time() - a.inicio > ASSIST_SEG:
                        a.estado, a.mensagem = "erro", "Tempo esgotado (5 min) sem entrar no portal. Abra de novo."
                        return
                    while not a.cliques.empty():
                        x, y = a.cliques.get_nowait()
                        try:
                            pg.mouse.click(x, y)
                        except Exception:
                            pass
                        pg.wait_for_timeout(250)
                    if _area_logada(pg):
                        break
                    try:  # o portal recarrega o formulário depois de um captcha recusado
                        if pg.query_selector("#usuario") and not pg.input_value("#usuario"):
                            pg.fill("#usuario", login)
                            pg.fill("#senha", senha)
                    except Exception:
                        pass
                    try:
                        a.tela = pg.screenshot(type="jpeg", quality=70)
                    except Exception:
                        pass
                    pg.wait_for_timeout(600)
                a.tela = None
                a.estado, a.mensagem = "lendo", "Login feito. Lendo as guias da MedSênior no portal…"
                _guardar_sessao(ctx)
                a.resumo = ao_logar(Portal(pg), a)
                _guardar_sessao(ctx)
                a.estado, a.mensagem = "pronto", "Portal lido e SGI atualizado."
            finally:
                nav.close()
    except Exception as e:
        a.estado, a.mensagem = "erro", f"Falha no portal: {str(e).splitlines()[0][:200]}"
        print(f"[MEDSENIOR_PORTAL] login assistido: {str(e).splitlines()[0][:200]}")
    finally:
        a.tela = None
        _TRAVA.release()
