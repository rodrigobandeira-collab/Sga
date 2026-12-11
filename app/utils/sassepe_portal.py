"""Portal do prestador do IRH Sassepe (Maida Health), lido pelo SGA. SÓ LEITURA.

O portal é uma aplicação web sobre APIs REST (*.sassepe.maida.health). O login é pelo MVOnePass
(SASSEPE_LOGIN e SASSEPE_SENHA no .env), feito num navegador sem tela (Playwright); depois do login o
SGA pega o cabeçalho Authorization que o próprio portal usa e faz só GETs nas APIs:

  historico()        lista de guias do prestador (todas as situações), da mais nova para a mais antiga
  guia_spsadt(id)    detalhe da SP/SADT: procedimentos com a situação de cada um, críticas e carta negativa
  observacoes(num)   observações da regulação da guia (o motivo de exigência/negativa, quando há)

Nada é enviado ao portal: nenhum POST/PUT, nenhum clique que grave. Conferido em 04/12/2026.
"""
import os
import threading
import time
from contextlib import contextmanager

SITE = "https://sassepe.maida.health"
EVENTOS = "https://eventos-guia-api.sassepe.maida.health"
SPSADT = "https://sp-sadt-api.sassepe.maida.health"
CADASTRO = "https://solicitacao-cadastro-api.sassepe.maida.health"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
_TRAVA = threading.Lock()


class PortalErro(Exception):
    """Falha de acesso ao portal (mensagem legível)."""


def _id_prestador():
    return os.getenv("SASSEPE_ID_PRESTADOR", "276688fb-c4d1-4dc6-aed8-ad98b6f2ef4c").strip()


class Portal:
    def __init__(self, ctx, cabecalho):
        self.ctx, self.h = ctx, cabecalho

    def _get(self, url):
        r = self.ctx.request.get(url, headers=self.h, timeout=60000)
        if r.status == 404:
            return None
        if r.status != 200:
            raise PortalErro(f"o portal respondeu {r.status} em {url.split('?')[0].split('/')[2]}")
        return r.json()

    def historico(self, parar=None, max_paginas=60, antes_de=None):
        """Guias do prestador, da mais nova para a mais antiga.

        parar(lista_ate_agora) -> True encerra a leitura (já achou o que queria);
        antes_de (datetime ISO 'AAAA-MM-DD'): para quando a página inteira for mais antiga que isso."""
        todas = []
        for pagina in range(max_paginas):
            j = self._get(f"{EVENTOS}/historico/prestador?idPrestador={_id_prestador()}&page={pagina}&size=100") or {}
            itens = j.get("content") or []
            todas += itens
            if j.get("last", True) or not itens:
                break
            if parar and parar(todas):
                break
            if antes_de and all((g.get("data") or "")[:10] < antes_de for g in itens):
                break
        return todas

    def guia_spsadt(self, id_guia):
        return self._get(f"{SPSADT}/guiaspsadt-v2/{id_guia}")

    def observacoes(self, numero):
        try:
            return self._get(f"{CADASTRO}/proxy/regulacao/observacao-guia/findByAutorizacao/{numero}") or []
        except PortalErro:
            return []


@contextmanager
def sessao():
    """Entra no portal e devolve um Portal pronto para os GETs. Uma sessão por vez no processo."""
    from app.utils.credenciais import obter
    login, senha = obter(39)  # Configurações › Integrações; sem ela, SASSEPE_LOGIN/SENHA do .env
    if not login or not senha:
        raise PortalErro("Login do IRH Sassepe não configurado (Configurações › Integrações).")
    from playwright.sync_api import sync_playwright
    with _TRAVA, sync_playwright() as pw:
        nav = pw.chromium.launch()
        try:
            ctx = nav.new_context(viewport={"width": 1400, "height": 900}, locale="pt-BR", user_agent=UA)
            pg = ctx.new_page()
            cab = {}

            def _req(r):
                if "-api." in r.url and "authorization" in r.headers and "accounts-api" not in r.url:
                    cab["authorization"] = r.headers["authorization"]
            pg.on("request", _req)
            try:
                pg.goto(SITE + "/", wait_until="domcontentloaded", timeout=60000)
                pg.wait_for_timeout(3000)
                pg.get_by_text("Acessar com MVOnePass").click(timeout=30000)
                pg.wait_for_selector("input", timeout=30000)
                pg.wait_for_timeout(1000)
                campos = pg.query_selector_all("input")
                campos[0].fill(login)
                campos[1].fill(senha)
                pg.get_by_text("Iniciar sessão").last.click()
                pg.wait_for_timeout(10000)
                pg.goto(SITE + "/solicitacoes/historico/solicitacao", wait_until="domcontentloaded", timeout=60000)
            except Exception as e:
                raise PortalErro(f"não foi possível entrar no portal ({str(e).splitlines()[0][:120]})")
            fim = time.time() + 40
            while "authorization" not in cab and time.time() < fim:
                pg.wait_for_timeout(1000)
            if "authorization" not in cab:
                raise PortalErro("o portal não liberou o acesso (login recusado ou portal fora do ar)")
            yield Portal(ctx, {"authorization": cab["authorization"], "accept": "application/json"})
        finally:
            nav.close()
