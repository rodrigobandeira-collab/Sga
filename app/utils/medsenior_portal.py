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
import re
import threading
import time
from contextlib import contextmanager

SITE = "https://ptlmedsenior.topsaude.com.br"
INICIO = SITE + "/PortalCredenciado"
AREA = SITE + "/PortalCredenciado/HomePortalCredenciado/Home/AreaLogada"
CONVENIO = 61
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
_TRAVA = threading.Lock()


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


@contextmanager
def sessao():
    """Entra no portal e devolve um Portal pronto para ler pedidos. Uma sessão por vez no processo."""
    from app.utils.credenciais import obter
    login, senha = obter(CONVENIO)  # Configurações › Integrações; sem ela, MEDSENIOR_LOGIN/SENHA do .env
    if not login or not senha:
        raise PortalErro("Login da MedSênior não configurado (Configurações › Integrações).")
    from playwright.sync_api import sync_playwright
    with _TRAVA, sync_playwright() as pw:
        nav = pw.chromium.launch()
        try:
            ctx = nav.new_context(viewport={"width": 1400, "height": 900}, locale="pt-BR", user_agent=UA)
            pg = ctx.new_page()
            pg.on("dialog", lambda d: d.dismiss())  # nenhum confirm() do portal é aceito
            try:
                pg.goto(INICIO, wait_until="domcontentloaded", timeout=60000)
                pg.fill("#usuario", login)
                pg.fill("#senha", senha)
                pg.click("#login-submit")
                pg.wait_for_url("**/AreaLogada**", timeout=45000)
            except Exception as e:
                raise PortalErro("o portal não aceitou o login (usuário/senha ou portal fora do ar): "
                                 f"{str(e).splitlines()[0][:100]}")
            yield Portal(pg)
        finally:
            nav.close()
