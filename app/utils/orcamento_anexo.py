"""Orçamento pago vai sozinho para os anexos da guia (pedido de 23/12/2026).

Quando o orçamento ligado a uma guia fica pago por inteiro (Finalizado em
orcamentos_gerados), a folha do orçamento — a mesma da impressão — vira um PDF
e entra nos anexos da guia como "ORÇAMENTO PARTICULAR" (tipo 15). Roda no laço
do Fluxo Particular (fluxo_particular._laco_caixa), uma vez por orçamento:
orcamentos_gerados.AnexoPagoID guarda o anexo gerado.

Só os finalizados a partir de DESDE (o dia da entrega): os antigos não são
refeitos em massa.

A folha é renderizada pela própria rota de impressão (sem login, dentro de um
contexto de requisição) e o PDF sai pelo Chromium do Playwright, que já está
instalado para os portais. CSS e imagens vêm do próprio SGI (URL_BASE).
"""
import os
import time

from app.utils.database import get_mysql_connection

DESDE = os.getenv("SGC_ORCAMENTO_ANEXO_DESDE", "2026-12-23")
URL_BASE = os.getenv("SGC_URL_INTERNA", "http://127.0.0.1:5051/")
TIPO_ORCAMENTO = 15   # tipos_anexo: ORÇAMENTO PARTICULAR
LIGADO = os.getenv("SGC_ORCAMENTO_ANEXO", "1").strip() != "0"

_app = None
_pronto = False


def configurar(app):
    global _app
    _app = app


def _garantir(cur):
    global _pronto
    if _pronto:
        return
    try:
        cur.execute("ALTER TABLE orcamentos_gerados ADD COLUMN AnexoPagoID VARCHAR(80) NULL")
    except Exception:
        pass   # já existe
    _pronto = True


def pendentes(limite=5):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _garantir(cur)
        cur.execute("""SELECT NumeroMV, SolicitacaoID FROM orcamentos_gerados
                        WHERE Status = 'Finalizado' AND AnexoPagoID IS NULL
                          AND SolicitacaoID IS NOT NULL AND SolicitacaoID <> ''
                          AND FinalizadoEm >= %s
                        ORDER BY FinalizadoEm LIMIT %s""", (DESDE, int(limite)))
        return cur.fetchall()
    finally:
        cur.close()
        conn.close()


def _html(numero):
    """A folha do orçamento, como a impressão mostra (sem a barra de botões)."""
    import inspect
    from app.routes import orcamento as rota
    with _app.test_request_context(f"/orcamento/{numero}/impressao?embed=1"):
        r = inspect.unwrap(rota.impressao)(str(numero))
        html = r if isinstance(r, str) else r.get_data(as_text=True)
    if "<head>" in html:
        html = html.replace("<head>", f'<head><base href="{URL_BASE}">', 1)
    return html


def _pdf(html):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            pg = b.new_page()
            pg.set_content(html, wait_until="load", timeout=30000)
            return pg.pdf(format="A4", print_background=True)
        finally:
            b.close()


def anexar(numero, sid):
    """Gera o PDF do orçamento pago e põe nos anexos da guia. Devolve o AnexoSolicitacaoID."""
    from app.routes import anexos as an
    html = _html(numero)
    if "Orçamento não encontrado" in html or len(html) < 500:
        raise RuntimeError("folha do orçamento não gerada")
    dados = _pdf(html)
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT MAX(PacienteID) FROM solicitacoes WHERE SolicitacaoID=%s", (sid,))
        r = cur.fetchone()
        if r is None or (r[0] is None and not _guia_existe(cur, sid)):
            raise RuntimeError(f"guia {sid} não encontrada")
        pac = r[0] or "SEM_CADASTRO"
        pasta = an.build_unc_dest(pac, sid)
        an.makedirs_safe(pasta)
        nome = an._nome_padrao(f"ORÇAMENTO PARTICULAR PAGO {numero}", sid, an._paciente_da_guia(cur, sid))
        destino = an.ensure_unique_path(pasta / an._arquivo_padrao(nome, ".pdf"))
        with open(an.caminho_local(destino), "wb") as f:
            f.write(dados)
        anexo_id = f"{sid}-{int(time.time())}-orc{numero}"
        cur.execute("SET @usuario_id = 0")
        cur.execute("""INSERT INTO anexossolicitacao (AnexoSolicitacaoID, AnexoNome, TipoAnexoID, CaminhoAnexo, DataAnexo)
                       VALUES (%s, %s, %s, %s, NOW())""", (anexo_id, nome, TIPO_ORCAMENTO, str(destino)))
        cur.execute("UPDATE orcamentos_gerados SET AnexoPagoID=%s WHERE NumeroMV=%s", (anexo_id, int(numero)))
        cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                       VALUES (%s, NULL, 'Anexo', 'INSERIR', %s, 'SGC')""",
                    (sid, f"Orçamento {numero} pago: folha do orçamento anexada à guia automaticamente"))
        conn.commit()
        return anexo_id
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def _guia_existe(cur, sid):
    cur.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID=%s LIMIT 1", (sid,))
    return bool(cur.fetchall())


_falhas = {}


def processar():
    """Anexa os orçamentos pagos que ainda não foram anexados. Devolve quantos."""
    if not LIGADO or _app is None:
        return 0
    feitos = 0
    for o in pendentes():
        n = o["NumeroMV"]
        if _falhas.get(n, 0) >= 3:
            continue   # não insiste para sempre num que não gera (log uma vez por tentativa)
        try:
            anexar(n, o["SolicitacaoID"])
            feitos += 1
            print(f"[ORCAMENTO_ANEXO] orçamento {n} anexado à guia {o['SolicitacaoID']}")
        except Exception as e:
            _falhas[n] = _falhas.get(n, 0) + 1
            print(f"[ORCAMENTO_ANEXO] orçamento {n}: {str(e).splitlines()[0][:200]}")
    return feitos
