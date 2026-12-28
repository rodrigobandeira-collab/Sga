"""Portal do prestador do Saúde Recife (sistema da Prefeitura, eCare/JHeat 1.83.19), operado pelo SGA.

O Saúde Recife não tem webservice: a guia nasce no próprio portal. O SGA entra com o login do hospital
(SAUDERECIFE_LOGIN e SAUDERECIFE_SENHA no .env) por um navegador sem tela (Playwright, Chromium):

  consultar_guia(autorizacao)   situação da guia, histórico, procedimentos (com motivo) e não autorizados.
                                Fluxo "Visualizar/Imprimir Guia" (ReimprimirGuias). Só lê.
  solicitar_exame(...)          cria a guia no fluxo "Solicitar Exame" (SP/SADT — cirurgia oftalmológica
                                ambulatorial): beneficiário, médico, procedimento, anestesia e anexos. Com
                                gravar=False vai até "Conferir Dados" e volta sem gravar; com gravar=True grava
                                e devolve o número da autorização do comprovante.

O navegador é necessário para a solicitação: o portal guarda o estado do fluxo em JavaScript (sessionStorage e
DWR) e, sem ele, recusa o passo de itens ("É obrigatório incluir ao menos um item Medicamento"), conferido em
22/11/2026. A consulta usa a mesma sessão, por requisição direta.

Uma sessão por vez: o portal guarda o passo do fluxo na sessão, e duas operações juntas se atrapalham.
"""
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime

from lxml import html as lhtml

BASE = "https://www.recife.pe.gov.br/sauderecife"
CD_CONVENIO = 53
TIMEOUT_MS = 60000
_TRAVA = threading.Lock()


class PortalErro(Exception):
    """Erro que o portal devolveu (mensagem legível para o faturista)."""


def _credenciais():
    from app.utils.credenciais import obter
    login, senha = obter(CD_CONVENIO)  # Configurações › Integrações; sem ela, SAUDERECIFE_LOGIN/SENHA do .env
    if not login or not senha:
        raise PortalErro("Login do Saúde Recife não configurado (Configurações › Integrações).")
    return login, senha


def cartao_formatado(nr):
    """Carteira do MV (16 dígitos) no formato do portal: 99.9999999999.99.9-9."""
    d = re.sub(r"\D", "", str(nr or ""))
    if len(d) != 16:
        return None
    return f"{d[:2]}.{d[2:12]}.{d[12:14]}.{d[14]}-{d[15]}"


def _texto(el):
    return " ".join((el.text_content() if el is not None else "").split())


def _erro_da_tela(arv):
    for el in arv.xpath('//*[contains(@class,"alert") or contains(@class,"error") or contains(@class,"erro")]'):
        t = _texto(el)
        if t and len(t) < 600:
            return t
    return ""


class Portal:
    def __init__(self, pw):
        self.br = pw.chromium.launch()
        self.ctx = self.br.new_context()
        self.pg = self.ctx.new_page()
        self.pg.set_default_timeout(TIMEOUT_MS)

    def entrar(self):
        login, senha = _credenciais()
        self.pg.goto(BASE + "/getRoles.do")
        self.pg.fill("#login", login)
        self.pg.fill("#senha", senha)
        self.pg.click("button[type=submit], input[type=submit]")
        self.pg.wait_for_load_state()
        if "efetuada com sucesso" not in self.pg.inner_text("body"):
            raise PortalErro("O portal do Saúde Recife não aceitou o login do hospital.")

    def sair(self):
        try:
            self.pg.goto(BASE + "/JHeatAuthenticatorAction.do?action=exit")
        except Exception:
            pass
        try:
            self.br.close()
        except Exception:
            pass

    def iniciar(self, fluxo, secao):
        self.pg.goto(f"{BASE}/JHeatFlowAction.do?action=start&flowName={fluxo}&sectionName={secao}")

    def passo(self, fluxo, secao, passo, dados):
        """POST de um passo do fluxo (só para consultas: mesmo cookie do navegador)."""
        corpo = {"action": "process", "fieldsError": "", "flowName": fluxo, "step": passo, "sectionName": secao, "submit": ""}
        corpo.update(dados)
        r = self.ctx.request.post(f"{BASE}/JHeatFlowAction.do", form=corpo, timeout=TIMEOUT_MS)
        return lhtml.fromstring(r.body().decode("iso-8859-1", "replace"))


@contextmanager
def sessao():
    from playwright.sync_api import sync_playwright
    with _TRAVA:
        with sync_playwright() as pw:
            p = Portal(pw)
            try:
                p.entrar()
                yield p
            finally:
                p.sair()


# --------------------------------------------------------------------------- consulta

def _tabelas(fs):
    """{titulo: [linha como dict]} das tabelas da guia (titulo = a faixa 'separator' antes da tabela)."""
    out = {}
    for tb in fs.xpath(".//table"):
        tit = tb.xpath('preceding::tr[@class="separator"][1]//strong')
        if not tit:
            continue
        cab = [_texto(th) for th in tb.xpath("./thead//th | ./tr[1]/th")]
        if not cab:
            continue
        linhas = []
        for tr in tb.xpath("./tbody/tr | ./tr[td]"):
            cel = [_texto(td) for td in tr.xpath("./td")]
            if len(cel) == len(cab) and cel[0] and not cel[0].startswith("Nenhum"):
                linhas.append(dict(zip(cab, cel)))
        out.setdefault(_texto(tit[0]), []).extend(linhas)
    return out


def _data(v, fmt="%d/%m/%Y"):
    try:
        return datetime.strptime((v or "").strip()[:len(datetime.now().strftime(fmt))], fmt)
    except ValueError:
        return None


def consultar_guia(autorizacao, portal=None, secao="examesPrestador"):
    """Situação da guia no portal. None se o portal não achar a autorização."""
    aut = re.sub(r"\D", "", str(autorizacao or ""))
    if not aut:
        return None

    def ler(p):
        p.iniciar("ReimprimirGuias", secao)
        arv = p.passo("ReimprimirGuias", secao, "buscarGuias",
                      {"autorizacao": aut, "cpfDoTitular": "", "numeroDoCartao": "", "procedimento_codigoEDescricao": "",
                       "tipoDeGuia": "10", "dataInicial": "", "dataFinal": ""})
        if not arv.xpath(f'//input[@name="guias" and @value="{aut}"]'):
            return None
        arv = p.passo("ReimprimirGuias", secao, "selecionarGuia", {"guias": aut})
        fs = arv.xpath('//fieldset[@name="sessionParam"]')
        if not fs:
            raise PortalErro(_erro_da_tela(arv) or "O portal não mostrou a guia.")
        for sc in fs[0].xpath(".//script | .//style"):
            sc.drop_tree()
        t = _texto(fs[0])
        tab = _tabelas(fs[0])
        sit = re.search(r"Situação Atual:\s*(.+?)\s+Data da Situação:\s*(\d{2}/\d{2}/\d{4})", t)
        procs = []
        for x in tab.get("Procedimentos", []):
            procs.append({"codigo": x.get("Codigo") or x.get("Código"), "descricao": x.get("Descrição"), "situacao": x.get("Situação"),
                          "bilateral": x.get("Bilateral"), "quantidade": x.get("Quant.")})
        if not procs:  # Internação Eletiva: os procedimentos vêm em outra tabela, uma linha por função/nível
            por_codigo = {}
            for x in tab.get("Procedimentos Clínicos/Cirúrgicos", []):
                cod = x.get("Codigo") or x.get("Código")
                if not cod or not str(x.get("Função") or "").startswith("Cir"):
                    continue  # as linhas do histórico de cada procedimento caem na mesma tabela; ficam fora
                d = por_codigo.setdefault(cod, {"codigo": cod, "descricao": x.get("Descrição"), "situacao": x.get("Situação"),
                                                "bilateral": None, "quantidade": None})
                if str(x.get("Situação") or "").startswith("Autoriz"):
                    d["situacao"] = x.get("Situação")  # autorizado em algum nível vale como autorizado
            procs = list(por_codigo.values())
        motivos = re.findall(r"Motivo:\s*(.+?)(?=\s+Procedimentos Nao Autorizados|\s+\d{8}\s|\s+Anexos da Guia|$)", t)
        nao = re.search(r"Procedimentos Nao Autorizados(.*?)(?:Anexos da Guia|Honorários do Hospital)", t)
        nao_aut = (nao.group(1).strip() if nao else "")
        if nao_aut.startswith("Nenhum"):
            nao_aut = ""
        p.iniciar("ReimprimirGuias", secao)
        return {
            "autorizacao": aut,
            "situacao": sit.group(1).strip() if sit else None,
            "data_situacao": _data(sit.group(2)) if sit else None,
            "historico": [{"data": _data(h.get("Data"), "%d/%m/%Y %H:%M"), "situacao": h.get("Situação"), "descricao": h.get("Descrição"),
                           "usuario": h.get("Usuário")} for h in tab.get("Histórico de Operações", [])],
            "procedimentos": procs,
            "motivos": [m.strip() for m in motivos if m.strip()],
            "nao_autorizados": nao_aut,
            "anestesia": [{"autorizacao": g.get("Autorização"), "situacao": g.get("Situação")} for g in tab.get("Guias de Acompanhamento Anestésico", [])],
            "consultado_em": datetime.now(),
        }
    if portal:
        return ler(portal)
    with sessao() as p:
        return ler(p)


def guias_do_beneficiario(cartao, dias=365, portal=None, secao="examesPrestador"):
    """Guias do beneficiário no portal (todas as do hospital, de qualquer tipo), do período: [{autorizacao, tipo,
    situacao, data, valor}]. Serve para não pedir de novo o que já foi pedido (à mão ou pela automação)."""
    from datetime import timedelta

    def ler(p):
        hoje = datetime.now()
        p.iniciar("ReimprimirGuias", secao)
        arv = p.passo("ReimprimirGuias", secao, "buscarGuias",
                      {"autorizacao": "", "cpfDoTitular": "", "numeroDoCartao": cartao, "procedimento_codigoEDescricao": "",
                       "tipoDeGuia": "10", "dataInicial": (hoje - timedelta(days=dias)).strftime("%d/%m/%Y"), "dataFinal": hoje.strftime("%d/%m/%Y")})
        out = []
        for tb in arv.xpath("//table[.//input[@name='guias']]"):
            cab = [_texto(th) for th in tb.xpath("./thead//th")]
            for tr in tb.xpath("./tbody/tr | ./tr[td]"):
                cel = [_texto(td) for td in tr.xpath("./td")]
                val = tr.xpath(".//input[@name='guias']/@value")
                if not val or len(cel) != len(cab):
                    continue
                d = dict(zip(cab, cel))
                out.append({"autorizacao": val[0], "tipo": d.get("Tipo da Guia"), "situacao": d.get("Situação"),
                            "data": _data(d.get("Data")), "valor": d.get("Valor Apresentado")})
        # o portal pagina a lista: as demais páginas vêm pelo link de paginação da própria busca
        vistos = {1}
        while True:
            links = [(a.get("href"), int(m.group(1))) for a in arv.xpath("//span[@id='paging']//a[@href]")
                     for m in [re.search(r"-p=(\d+)", a.get("href") or "")] if m and int(m.group(1)) not in vistos]
            if not links:
                break
            href, pag = min(links, key=lambda x: x[1])
            vistos.add(pag)
            r = p.ctx.request.get("https://www.recife.pe.gov.br" + href.replace("&amp;", "&"), timeout=TIMEOUT_MS)
            arv = lhtml.fromstring(r.body().decode("iso-8859-1", "replace"))
            for tr in arv.xpath("//table[.//input[@name='guias']]/tbody/tr | //table[.//input[@name='guias']]/tr[td]"):
                cel = [_texto(td) for td in tr.xpath("./td")]
                val = tr.xpath(".//input[@name='guias']/@value")
                if val and len(cel) >= 6:
                    out.append({"autorizacao": val[0], "tipo": cel[1], "situacao": cel[4], "data": _data(cel[5]), "valor": cel[6] if len(cel) > 6 else None})
        p.iniciar("ReimprimirGuias", secao)
        return out
    if portal:
        return ler(portal)
    with sessao() as p:
        return ler(p)


# --------------------------------------------------------------------------- solicitação (navegador)

def _titulo(pg):
    t = pg.inner_text("body")
    i = t.find("Solicitar Exame /")
    return " ".join(t[i:i + 600].split()) if i >= 0 else ""


def _erro_passo(pg, esperado):
    """Mensagem de erro do portal quando o passo não avançou para `esperado`."""
    t = _titulo(pg)
    if esperado in t[:60]:
        return None
    m = re.search(r"Solicitar Exame / [^/]+?(?= 1 ?Buscar| 1Buscar)", t)
    passo = (m.group(0) if m else t[:300]).replace("Solicitar Exame /", "").strip() or "O portal não avançou."
    # A mensagem do portal vem depois da lista de passos ("6 Imprimir
    # Comprovante <mensagem> Avançar"). Sem ela o card dizia só o nome do
    # passo ("O portal recusou: Anexar Documentos") e escondia o motivo.
    msg = re.search(r"Imprimir Comprovante (.+?) (?:Avançar|Voltar|Cancelar)", t)
    return f"{passo}: {msg.group(1).strip()}" if msg and msg.group(1).strip() else passo


def _fechar_sugestoes(pg):
    """A lista de sugestões do autocomplete fica por cima dos campos seguintes."""
    pg.wait_for_timeout(700)
    pg.evaluate("document.querySelectorAll('#ajaxAutocompletePopup, .autocomplete').forEach(e => e.style.display = 'none')")


def _marcar(pg, id_):
    """Marca o checkbox como o clique faria (o portal guarda 'true' no value pelo onchange). O clique de verdade às
    vezes é desfeito pelo script da página, que marca/desmarca sozinho conforme a descrição do procedimento."""
    pg.evaluate("""(id) => { const c = document.getElementById(id); if (c && !c.checked) { c.checked = true; c.value = 'true';
                    c.dispatchEvent(new Event('change')); } }""", id_)


def _nome_chave(nome):
    import unicodedata
    s = unicodedata.normalize("NFKD", str(nome or "")).encode("ascii", "ignore").decode().upper()
    return " ".join(re.sub(r"[^A-Z ]", " ", s).split())


def cartao_pelo_cpf(cpf, nome, portal=None):
    """Carteira (16 dígitos, formato do portal) do beneficiário `nome` na família do titular de CPF `cpf`, ou None.

    O cartão antigo do Saúde Recife (15 dígitos, "01…", o que muitos pacientes ainda têm em mãos e no MV) o portal
    não acha em nenhum formato; pelo CPF do titular ele lista a família com os cartões novos (conferido em
    09/12/2026). Só lê: busca no "Solicitar Exame" e sai sem avançar. Só devolve quando o nome bate."""
    d = re.sub(r"\D", "", str(cpf or ""))
    if len(d) != 11 or len(set(d)) == 1:
        return None
    alvo = _nome_chave(nome)
    if not alvo:
        return None

    def fazer(p):
        pg = p.pg
        p.iniciar("solicitarExamePrestador", "examesPrestador")
        try:
            pg.fill("#cpfDoTitular", f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}")
            pg.click("button[name=submit] >> nth=0")
            pg.wait_for_load_state()
            achados = []
            for t in pg.locator("input[name=segurados] >> xpath=ancestor::tr[1]").all_inner_texts():
                m = re.search(r"(\d{2}\.\d{10}\.\d{2}\.\d-\d)\s+(.+?)\s+(Titular|Dependente)", " ".join(t.split()))
                if m:
                    achados.append((m.group(1), _nome_chave(m.group(2))))
            iguais = [c for c, n in achados if n == alvo]
            if not iguais:  # nome abreviado num dos lados: primeiro e último nome iguais
                pa = alvo.split()
                iguais = [c for c, n in achados if n.split()[:1] == pa[:1] and n.split()[-1:] == pa[-1:]]
            return iguais[0] if len(iguais) == 1 else None
        finally:
            try:
                p.iniciar("solicitarExamePrestador", "examesPrestador")
            except Exception:
                pass
    if portal:
        return fazer(portal)
    with sessao() as p:
        return fazer(p)


def buscar_procedimentos(textos, cartao, portal=None):
    """Procura na tabela do Saúde Recife (o autocomplete de procedimento do "Solicitar Exame") cada texto — um TUSS,
    um código ou parte da descrição. Só lê: entra no fluxo com a carteira de um beneficiário (o campo só aparece
    depois dele), digita, lê as sugestões e sai sem avançar. Devolve {texto: [{"codigo", "descricao"}]}."""
    def fazer(p):
        pg = p.pg
        p.iniciar("solicitarExamePrestador", "examesPrestador")
        try:
            pg.fill("#numeroDoCartao", cartao)
            pg.click("button[name=submit] >> nth=0")
            pg.wait_for_load_state()
            if not pg.locator("input[name=segurados]").count():
                raise PortalErro(_erro_passo(pg, "Informar Dados") or f"Beneficiário {cartao} não encontrado no portal.")
            pg.check("input[name=segurados] >> nth=0")
            campo = "#procedimentoDaTabelaCBHPM_codigoEDescricao_procedimentos"
            out = {}
            for texto in textos:
                pg.fill(campo, "")
                pg.type(campo, str(texto), delay=60)
                try:
                    pg.wait_for_selector(".autocomplete li", timeout=8000)
                    pg.wait_for_timeout(600)
                    itens = pg.locator(".autocomplete li").all_inner_texts()
                except Exception:
                    itens = []
                achados = []
                for t in itens:
                    m = re.match(r"\s*(\d{5,10})\s*-\s*(.+)", " ".join(t.split()))
                    if m:
                        achados.append({"codigo": m.group(1), "descricao": m.group(2).strip()[:200]})
                out[str(texto)] = achados
                _fechar_sugestoes(pg)
            return out
        finally:
            try:
                p.iniciar("solicitarExamePrestador", "examesPrestador")
            except Exception:
                pass
    if portal:
        return fazer(portal)
    with sessao() as p:
        return fazer(p)


def solicitar_exame(cartao, crm, codigo_sr=None, bilateral=False, anestesia=False, anexos=None, quantidade=1, gravar=False, portal=None,
                    antes_de_gravar=None, procedimentos=None):
    """Cria a guia de exame/cirurgia ambulatorial no portal.

    procedimentos: [{"codigo", "bilateral", "quantidade"}] — todos entram na MESMA guia (o portal tem "adicionar"
    por item). Sem a lista, vale o procedimento único de codigo_sr/bilateral/quantidade.

    anexos: {"solicitacaoMedica": caminho, "examesComplementares": caminho, "laudo": caminho} (só os que existem).
    Devolve {"gravado": bool, "autorizacao": str|None, "resumo": str}. Erros do portal viram PortalErro."""
    anexos = {k: v for k, v in (anexos or {}).items() if v and os.path.exists(v)}
    if "solicitacaoMedica" not in anexos:
        raise PortalErro("Falta o pedido médico para anexar.")
    if not procedimentos:
        procedimentos = [{"codigo": codigo_sr, "bilateral": bilateral, "quantidade": quantidade}]

    def fazer(p):
        pg = p.pg
        p.iniciar("solicitarExamePrestador", "examesPrestador")
        try:
            pg.fill("#numeroDoCartao", cartao)
            pg.click("button[name=submit] >> nth=0")
            pg.wait_for_load_state()
            if not pg.locator("input[name=segurados]").count():
                raise PortalErro(_erro_passo(pg, "Informar Dados") or f"Beneficiário {cartao} não encontrado no portal.")
            pg.check("input[name=segurados] >> nth=0")
            pg.type("#profissional_crmNome", str(crm), delay=60)
            item = pg.locator(".autocomplete li", has_text=re.compile(r"- " + re.escape(str(crm)) + r"$"))
            try:
                item.first.click(timeout=15000)
            except Exception:
                raise PortalErro(f"Médico com CRM {crm} não encontrado no portal do Saúde Recife.")
            for pr in procedimentos:
                codigo = str(pr["codigo"])
                campo = "#procedimentoDaTabelaCBHPM_codigoEDescricao_procedimentos"
                pg.fill(campo, "")
                pg.type(campo, codigo, delay=60)
                item = pg.locator(".autocomplete li", has_text=re.compile("^" + re.escape(codigo) + " - "))
                try:
                    item.first.click(timeout=15000)
                except Exception:
                    raise PortalErro(f"Procedimento {codigo} não encontrado na tabela do Saúde Recife.")
                _fechar_sugestoes(pg)
                if pr.get("bilateral"):
                    _marcar(pg, "bilateral_procedimentos")
                else:  # o item anterior pode ter deixado marcado
                    pg.evaluate("""(id) => { const c = document.getElementById(id); if (c && c.checked) { c.checked = false;
                                    c.value = 'false'; c.dispatchEvent(new Event('change')); } }""", "bilateral_procedimentos")
                pg.fill("#quantidade_procedimentos", str(pr.get("quantidade") or 1))
                pg.click("button[name=buttonaddprocedimentos]")
                pg.wait_for_function("document.getElementById('viewprocedimentos') && document.getElementById('viewprocedimentos').innerText.includes('%s')"
                                     % codigo, timeout=20000)
                _fechar_sugestoes(pg)
            if anestesia:
                _marcar(pg, "acompanhamentoAnestesico")
            pg.click("button[name=submit] >> nth=0")
            pg.wait_for_load_state()
            e = _erro_passo(pg, "Anexar Documentos")
            if e:
                raise PortalErro(e)
            for campo, caminho in anexos.items():
                pg.set_input_files(f"input[name$=_{campo}]", _como_pdf(caminho))
            pg.click("button[name=submit] >> nth=0")
            pg.wait_for_load_state()
            e = _erro_passo(pg, "Inserir Itens")
            if e:
                raise PortalErro(e)
            pg.click("button[name=submit] >> nth=0")
            pg.wait_for_load_state()
            e = _erro_passo(pg, "Conferir Dados")
            if e:
                raise PortalErro(e)
            conferido = " ".join(pg.inner_text("body").split())
            m = re.search(r"Procedimentos .*?(\d{8} .+Solicitado\(a\))", conferido)
            resumo = (m.group(1) if m else "")[:600]
            if not gravar:
                return {"gravado": False, "autorizacao": None, "resumo": resumo}
            if antes_de_gravar:  # quem chama marca "enviando" antes do clique: se cair depois, não pede de novo
                antes_de_gravar()
            pg.click("button[name=submit] >> nth=0")
            pg.wait_for_load_state()
            t = " ".join(pg.inner_text("body").split())
            aut = re.search(r"(?:Nº da Autorização/Senha|Guia):\s*(\d{6,})", t)
            if not aut:
                raise PortalErro("O portal não devolveu o número da autorização. Confira a guia no portal antes de tentar de novo.")
            return {"gravado": True, "autorizacao": aut.group(1), "resumo": resumo}
        finally:
            try:
                p.iniciar("solicitarExamePrestador", "examesPrestador")  # sai do fluxo (sem gravar, se não chegou ao fim)
            except Exception:
                pass
    if portal:
        return fazer(portal)
    with sessao() as p:
        return fazer(p)


def _como_pdf(caminho):
    """O portal só aceita PDF: o script da página LIMPA o campo de arquivo que
    não for PDF ("O arquivo deve ser no formato PDF.") e o passo não avança
    ("É necessário selecionar ao menos um arquivo"). Imagem (JPEG, PNG, TIFF de
    várias páginas, WEBP, BMP…) vira um PDF temporário; PDF segue como está.
    Outro formato (Word, HEIC sem suporte) vira erro com o nome do arquivo."""
    if caminho.lower().endswith(".pdf"):
        return caminho
    from PIL import Image, ImageSequence, UnidentifiedImageError
    try:
        with Image.open(caminho) as im:
            paginas = []
            for quadro in ImageSequence.Iterator(im):
                pg = quadro.convert("RGB")
                # Foto de celular passa fácil de 4000 px: reduz para caber no
                # limite do portal sem perder a leitura do documento.
                pg.thumbnail((2000, 2000))
                paginas.append(pg.copy())
    except (UnidentifiedImageError, OSError):
        raise PortalErro(f"O anexo {os.path.basename(caminho)} não é PDF nem imagem; o portal só aceita PDF. "
                         f"Anexe o documento em PDF.")
    destino = arquivo_temporario(".pdf")
    paginas[0].save(destino, "PDF", resolution=150.0, save_all=len(paginas) > 1, append_images=paginas[1:])
    return destino


def arquivo_temporario(sufixo=".pdf"):
    fd, caminho = tempfile.mkstemp(suffix=sufixo, prefix="sga_sr_")
    os.close(fd)
    return caminho
