"""Números da operadora na solicitação: nº do pedido e nº da autorização.

O pedido é o protocolo que a operadora devolve quando a guia é enviada; a
autorização é a senha/número que ela dá ao aprovar. Os dois moram aqui, um
registro por solicitação, e aparecem no card depois de preenchidos.

Pedir o número ao mudar de etapa é CONFIGURAÇÃO, não regra fixa: há
solicitações antigas que estão só passando pelas etapas e não têm número. Por
etapa de destino e por campo, em Configurações › Nº da operadora, gravado em
configuracoes_tempo:

    sem linha   o "Enviar para" não mostra o campo
    Valor = 1   mostra, e deixa passar vazio
    Valor = 2   mostra, e só deixa passar preenchido

Nada vem ligado.
"""
import re

from app.utils.esquema import uma_vez

CHAVE_PEDIDO = "exige_num_pedido"
CHAVE_AUTORIZACAO = "exige_num_autoriz"

# O que a tela de configuração sugere ao ligar (não é gravado sozinho).
SUGESTAO_PEDIDO = (6,)            # Em Análise
SUGESTAO_AUTORIZACAO = (9, 10)    # Autorizada, Autorizada Parcialmente

DDL = """
CREATE TABLE IF NOT EXISTS solicitacao_operadora (
    SolicitacaoID      VARCHAR(20)  NOT NULL PRIMARY KEY,
    NumeroPedido       VARCHAR(60)  NULL,
    NumeroAutorizacao  VARCHAR(60)  NULL,
    AtualizadoEm       DATETIME     NOT NULL,
    AtualizadoPor      VARCHAR(150) NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


def garantir(cur):
    if uma_vez("solicitacao_operadora"):
        cur.execute(DDL)


def _d(cur, r):
    return r if isinstance(r, dict) else dict(zip(cur.column_names, r))


def dados(cur, solicitacao_ids):
    """{SolicitacaoID: {"NumeroPedido", "NumeroAutorizacao"}}."""
    ids = [s for s in (solicitacao_ids or []) if s]
    if not ids:
        return {}
    garantir(cur)
    marcas = ", ".join(["%s"] * len(ids))
    cur.execute(f"""SELECT SolicitacaoID, NumeroPedido, NumeroAutorizacao
                      FROM solicitacao_operadora WHERE SolicitacaoID IN ({marcas})""", ids)
    return {r["SolicitacaoID"]: r for r in (_d(cur, x) for x in cur.fetchall())}


def somente_numero(valor, autorizacao=False):
    """Os dois campos guardam SÓ o número (pedido do hospital, 22/11/2026).

    O faturamento costumava colar o texto do portal ("AUTORIZAÇÃO DA GUIA DE EXAME: 3913586 ...", "Pedido nº
    19273544 aprovado, Senha autorização: 10022374335"). Regra:
      - texto sem letras: fica só com os dígitos ("3.913.586" -> "3913586");
      - texto com letras: o primeiro número de 5 dígitos ou mais; na autorização, o número depois de "senha" vem antes;
      - nada que pareça número ("solicitado por email", "particular", "11/11/2026"): vazio.
    """
    s = str(valor or "").strip()
    if not s:
        return None
    if not re.search(r"[A-Za-zÀ-ÿ]", s):
        d = re.sub(r"\D", "", s)
        return d[:60] or None
    if autorizacao:
        m = re.search(r"senha\D{0,40}?(\d{4,})", s, re.I)
        if m:
            return m.group(1)[:60]
    m = re.search(r"\d{5,}", s)
    return m.group(0)[:60] if m else None


def salvar(cur, solicitacao_id, pedido, autorizacao, usuario=None):
    """Grava os dois números (vazio apaga), só os dígitos (somente_numero). Devolve {campo: [antes, depois]} do que mudou."""
    garantir(cur)
    pedido, autorizacao = somente_numero(pedido), somente_numero(autorizacao, autorizacao=True)
    antes = dados(cur, [solicitacao_id]).get(solicitacao_id) or {}
    cur.execute("""INSERT INTO solicitacao_operadora
                       (SolicitacaoID, NumeroPedido, NumeroAutorizacao, AtualizadoEm, AtualizadoPor)
                   VALUES (%s, %s, %s, NOW(), %s)
                   ON DUPLICATE KEY UPDATE NumeroPedido = VALUES(NumeroPedido),
                       NumeroAutorizacao = VALUES(NumeroAutorizacao),
                       AtualizadoEm = NOW(), AtualizadoPor = VALUES(AtualizadoPor)""",
                (solicitacao_id, pedido, autorizacao, (usuario or "")[:150] or None))
    mudou = {}
    if antes.get("NumeroPedido") != pedido:
        mudou["Nº do pedido"] = [antes.get("NumeroPedido") or "", pedido or ""]
    if antes.get("NumeroAutorizacao") != autorizacao:
        mudou["Nº da autorização"] = [antes.get("NumeroAutorizacao") or "", autorizacao or ""]
    return mudou


MOSTRA, OBRIGATORIO = 1, 2


def config(cur):
    """{"pedido": {StatusID: 1|2}, "autorizacao": {StatusID: 1|2}}."""
    try:
        cur.execute("""SELECT Chave, StatusID, Valor FROM configuracoes_tempo
                        WHERE Chave IN (%s, %s) AND Valor IN (1, 2)""",
                    (CHAVE_PEDIDO, CHAVE_AUTORIZACAO))
        linhas = [_d(cur, r) for r in cur.fetchall()]
    except Exception as e:
        print(f"[OPERADORA] configuração não lida: {e}")
        linhas = []
    saida = {"pedido": {}, "autorizacao": {}}
    for r in linhas:
        campo = "pedido" if r["Chave"] == CHAVE_PEDIDO else "autorizacao"
        saida[campo][int(r["StatusID"])] = int(r["Valor"])
    return saida


def exigencias(cur):
    """{"pedido": {StatusID...}, "autorizacao": {StatusID...}} — etapas que OBRIGAM."""
    c = config(cur)
    return {k: {sid for sid, v in c[k].items() if v == OBRIGATORIO} for k in c}


def salvar_config(cur, pedido, autorizacao, usuario=None):
    """Troca a configuração inteira. pedido/autorizacao = {StatusID: 0|1|2}."""
    cur.execute("DELETE FROM configuracoes_tempo WHERE Chave IN (%s, %s)",
                (CHAVE_PEDIDO, CHAVE_AUTORIZACAO))
    for chave, niveis in ((CHAVE_PEDIDO, pedido), (CHAVE_AUTORIZACAO, autorizacao)):
        for sid, nivel in (niveis or {}).items():
            try:
                sid, nivel = int(sid), int(nivel)
            except (TypeError, ValueError):
                continue
            if nivel in (MOSTRA, OBRIGATORIO):
                cur.execute("""INSERT INTO configuracoes_tempo (Chave, StatusID, Valor, AtualizadoPor)
                               VALUES (%s, %s, %s, %s)""", (chave, sid, nivel, (usuario or "")[:150]))


def outro_olho_com_mesmo_numero(cur, solicitacao_id):
    """Saúde Recife: cada olho tem a sua guia no portal. Se o Nº do pedido desta guia é o mesmo de uma guia do
    OUTRO olho (OD × OE) do SGI, devolve (guia, olho, número); senão None. Foi a M105765 (OE) com a guia
    3930942, pedida para a M105765B (OD): o OE ficou Autorizada sem nunca ter sido pedido."""
    d = dados(cur, [solicitacao_id]).get(solicitacao_id) or {}
    m = re.search(r"\b(\d{7})\b", str(d.get("NumeroPedido") or ""))
    if not m:
        return None
    cur.execute("""SELECT MAX(ConvenioCod) AS c, MAX(UPPER(TRIM(Lateralidade))) AS l
                     FROM solicitacoes WHERE SolicitacaoID = %s""", (solicitacao_id,))
    eu = cur.fetchone() or {}
    if str(eu.get("c") or "") != "53" or eu.get("l") not in ("OD", "OE"):
        return None
    cur.execute("""SELECT o.SolicitacaoID, MAX(UPPER(TRIM(s.Lateralidade))) AS l
                     FROM solicitacao_operadora o JOIN solicitacoes s ON s.SolicitacaoID = o.SolicitacaoID
                    WHERE o.SolicitacaoID <> %s AND o.NumeroPedido LIKE %s
                    GROUP BY o.SolicitacaoID""", (solicitacao_id, f"%{m.group(1)}%"))
    outros = [r for r in cur.fetchall() if r["l"] in ("OD", "OE") and r["l"] != eu["l"]]
    if not outros:
        return None
    # a dona do número é a guia que o recebeu primeiro (pedido pela automação ou digitado): ela segue normal
    n = m.group(1)
    def primeiro(sid):
        cur.execute("""SELECT MIN(t) AS t FROM (
                           SELECT MIN(DataRegistro) AS t FROM autorizacaostatushistorico
                            WHERE SolicitacaoID = %s AND Comentario LIKE %s
                           UNION ALL
                           SELECT MIN(DataHora) FROM auditoria
                            WHERE SolicitacaoID = %s AND Acao = 'NUMEROS_OPERADORA' AND CamposAlterados LIKE %s) x""",
                    (sid, f"%{n}%", sid, f"%{n}%"))
        return (cur.fetchone() or {}).get("t")
    meu = primeiro(solicitacao_id)
    for r in outros:
        dele = primeiro(r["SolicitacaoID"])
        if meu and (not dele or meu < dele):
            continue  # esta guia teve o número antes: a errada é a outra
        return r["SolicitacaoID"], r["l"], n
    return None


def checar(cur, solicitacao_id, novo_status):
    """Mensagem de recusa se a etapa de destino exige um número que falta; senão None."""
    try:
        novo = int(novo_status)
    except (TypeError, ValueError):
        return None
    try:
        dup = outro_olho_com_mesmo_numero(cur, solicitacao_id)
    except Exception:
        dup = None
    if dup and novo in (6, 8, 9, 10):  # Em Análise, Exigência, Autorizada, Autorizada Parcial
        return (f"O Nº do pedido {dup[2]} é da guia {dup[0]} ({dup[1]}): no Saúde Recife cada olho tem a sua guia "
                f"no portal. Informe o número da guia deste olho (ou deixe sem número em Pré Autorização para o SGI pedir).")
    ex = exigencias(cur)
    if novo not in ex["pedido"] and novo not in ex["autorizacao"]:
        return None
    d = dados(cur, [solicitacao_id]).get(solicitacao_id) or {}
    faltam = []
    if novo in ex["pedido"] and not d.get("NumeroPedido"):
        faltam.append("o nº do pedido na operadora")
    if novo in ex["autorizacao"] and not d.get("NumeroAutorizacao"):
        faltam.append("o nº da autorização")
    if not faltam:
        return None
    return ("Para passar para esta etapa, informe " + " e ".join(faltam)
            + " (no “Enviar para” ou no botão # do card).")
