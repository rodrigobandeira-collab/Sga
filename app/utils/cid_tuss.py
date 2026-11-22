"""CID e código TUSS da solicitação de cirurgia.

POR QUE
-------
A operadora não analisa guia sem CID, e o pedido vai pelo código TUSS do
procedimento. Os dois faltavam no SGA: a guia chegava em Pré Autorização e
alguém tinha de abrir o prontuário para descobrir o CID e a tabela para achar
o TUSS.

DE ONDE VÊM
-----------
- CID: do atendimento em que o médico pediu a cirurgia (ATENDIME.CD_CID). O
  item da solicitação também tem CD_CID, mas vem sempre vazio (0 de 189 em 60
  dias); o do atendimento vem em 85%. O sincronismo traz e NÃO sobrescreve o
  que alguém ajustou em "Ajustar dados" (lápis).
- TUSS: tabela TUSS do MV pelo CD_PRO_FAT da cirurgia — a do convênio quando
  existe, senão a geral (CD_CONVENIO nulo), senão o próprio CD_PRO_FAT, que na
  tabela cirúrgica já é o código TUSS (30306027 = facectomia).

A REGRA
-------
Sem CID a guia não entra no fluxo de autorização (ETAPAS_EXIGEM_CID). Como a
lateralidade, é o endpoint que recusa; o botão desabilitado é só cortesia.
Movimentação automática (devolução da agenda, MV) não é bloqueada.
"""

MSG = ("Informe o CID em Ajustar dados (lápis) › CID antes de enviar a guia "
       "para autorização.")

# Etapas do caminho da autorização: daqui em diante a guia vai à operadora.
# Ficam livres a fila de entrada (1), a agenda (2), as devoluções e os finais
# (Faltou, Negada, Não realizará, Desistência, Tratando por outro sistema…).
ETAPAS_EXIGEM_CID = {4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 19, 20, 21, 22, 30, 31, 32}


def _valor(r, chave, i):
    return r[chave] if isinstance(r, dict) else r[i]


def dados(cur, solicitacao_ids):
    """{SolicitacaoID: {"CID": str|None, "TUSS": [códigos]}} numa consulta."""
    ids = [i for i in (solicitacao_ids or []) if i]
    if not ids:
        return {}
    ph = ", ".join(["%s"] * len(ids))
    cur.execute(f"""
        SELECT SolicitacaoID, MAX(NULLIF(TRIM(CID), '')) AS CID,
               GROUP_CONCAT(DISTINCT NULLIF(TRIM(CodigoTUSS), '')
                            ORDER BY SolicitacaoProcedID SEPARATOR ',') AS TUSS,
               MAX(NULLIF(TRIM(MedicoCRM), '')) AS CRM
          FROM solicitacoes
         WHERE SolicitacaoID IN ({ph})
         GROUP BY SolicitacaoID
    """, ids)
    saida = {}
    for r in cur.fetchall():
        tuss = _valor(r, "TUSS", 2)
        saida[_valor(r, "SolicitacaoID", 0)] = {
            "CID": _valor(r, "CID", 1),
            "TUSS": [t for t in (tuss or "").split(",") if t],
            "CRM": _valor(r, "CRM", 3),
        }
    return saida


def marcar(cur, cards):
    """Põe CID, TUSS e SemCID em cada card. Falha não derruba a tela."""
    try:
        info = dados(cur, [c.get("SolicitacaoID") for c in cards])
    except Exception as e:
        print(f"[CID_TUSS] marca não aplicada: {e}")
        info = {}
    for c in cards:
        d = info.get(c.get("SolicitacaoID")) or {}
        c["CID"] = d.get("CID")
        c["TUSS"] = d.get("TUSS") or []
        c["SemCID"] = not d.get("CID")
        c["MedicoCRM"] = d.get("CRM")
    return cards


def travada(cur, solicitacao_id, novo_status_id):
    """True se a guia vai para uma etapa da autorização e não tem CID."""
    try:
        if int(novo_status_id) not in ETAPAS_EXIGEM_CID:
            return False
    except (TypeError, ValueError):
        return False
    try:
        return not (dados(cur, [solicitacao_id]).get(solicitacao_id) or {}).get("CID")
    except Exception as e:
        # Mesma escolha da lateralidade: se a checagem não roda, a guia anda.
        print(f"[CID_TUSS] checagem não avaliada ({solicitacao_id}): {e}")
        return False


def normalizar_cid(valor):
    """'h25.1 - Catarata' → 'H251'. Guarda só o código, como o MV."""
    v = (valor or "").strip().upper()
    if not v:
        return None
    v = v.split(" ")[0].split("-")[0].replace(".", "").strip()
    return v[:10] or None


# ----------------------------------------------------------------------------
# MV
# ----------------------------------------------------------------------------
SQL_TUSS = """
    SELECT c.CD_CIRURGIA,
           COALESCE(
             (SELECT MIN(t.CD_TUSS) FROM DBAMV.TUSS t
               WHERE t.CD_PRO_FAT = c.CD_PRO_FAT AND t.CD_CONVENIO = :conv
                 AND (t.DT_FIM_VIGENCIA IS NULL OR t.DT_FIM_VIGENCIA > SYSDATE)),
             (SELECT MIN(t.CD_TUSS) FROM DBAMV.TUSS t
               WHERE t.CD_PRO_FAT = c.CD_PRO_FAT AND t.CD_CONVENIO IS NULL
                 AND (t.DT_FIM_VIGENCIA IS NULL OR t.DT_FIM_VIGENCIA > SYSDATE)),
             c.CD_PRO_FAT) AS CD_TUSS
      FROM DBAMV.CIRURGIA c
     WHERE c.CD_CIRURGIA IN ({ph})
"""


SQL_TUSS_PRO_FAT = """
    SELECT p.CD_PRO_FAT,
           COALESCE(
             (SELECT MIN(t.CD_TUSS) FROM DBAMV.TUSS t
               WHERE t.CD_PRO_FAT = p.CD_PRO_FAT AND t.CD_CONVENIO = :conv
                 AND (t.DT_FIM_VIGENCIA IS NULL OR t.DT_FIM_VIGENCIA > SYSDATE)),
             (SELECT MIN(t.CD_TUSS) FROM DBAMV.TUSS t
               WHERE t.CD_PRO_FAT = p.CD_PRO_FAT AND t.CD_CONVENIO IS NULL
                 AND (t.DT_FIM_VIGENCIA IS NULL OR t.DT_FIM_VIGENCIA > SYSDATE))) AS CD_TUSS
      FROM DBAMV.PRO_FAT p
     WHERE p.CD_PRO_FAT IN ({ph})
"""


def tuss_do_mv(procedimentos, convenio_cod=None):
    """{código do procedimento (str): código TUSS}.

    O ProcedimentoID da solicitação é o CD_CIRURGIA quando vem do MV (648) e o
    CD_PRO_FAT quando a guia nasceu no SGA (30306027, 00025088). Tenta os dois.
    Código próprio do hospital (00025088, particular) não tem TUSS e fica vazio.
    """
    from conexao_mv import fetch_all
    cods = sorted({str(c).strip() for c in (procedimentos or []) if str(c or "").strip().isdigit()})
    conv = int(convenio_cod) if str(convenio_cod or "").isdigit() else -1
    saida = {}
    # 1) Como CD_CIRURGIA (até 6 dígitos: os PRO_FAT têm 8).
    cirurgias = [c for c in cods if len(c) < 8]
    for i in range(0, len(cirurgias), 500):
        bloco = cirurgias[i:i + 500]
        binds = {f"c{j}": int(v) for j, v in enumerate(bloco)}
        binds["conv"] = conv
        ph = ", ".join(f":c{j}" for j in range(len(bloco)))
        for r in fetch_all(SQL_TUSS.format(ph=ph), binds):
            if r.get("CD_TUSS"):
                saida[str(r["CD_CIRURGIA"])] = str(r["CD_TUSS"]).strip()
    # 2) Como CD_PRO_FAT.
    pro_fat = [c for c in cods if len(c) >= 8 and c not in saida]
    for i in range(0, len(pro_fat), 500):
        bloco = pro_fat[i:i + 500]
        binds = {f"c{j}": v for j, v in enumerate(bloco)}
        binds["conv"] = conv
        ph = ", ".join(f":c{j}" for j in range(len(bloco)))
        for r in fetch_all(SQL_TUSS_PRO_FAT.format(ph=ph), binds):
            if r.get("CD_TUSS"):
                saida[str(r["CD_PRO_FAT"])] = str(r["CD_TUSS"]).strip()
    # 3) Código de 8 dígitos que não começa com 0 já é TUSS (tabela CBHPM/TUSS).
    for c in pro_fat:
        if c not in saida and len(c) == 8 and not c.startswith("0"):
            saida[c] = c
    return saida


def preencher_tuss(cur, solicitacao_id):
    """Preenche o TUSS das linhas desta guia que ainda não têm. Devolve quantas.

    Usado quando um procedimento entra pelo SGA (adicionar, duplicar, externo):
    o sincronismo só cuida das linhas que vieram do MV.
    """
    cur.execute("""SELECT SolicitacaoProcedID, ProcedimentoID, ConvenioCod FROM solicitacoes
                    WHERE SolicitacaoID = %s AND (CodigoTUSS IS NULL OR CodigoTUSS = '')""",
                (solicitacao_id,))
    linhas = cur.fetchall()
    if not linhas:
        return 0
    conv = _valor(linhas[0], "ConvenioCod", 2)
    mapa = tuss_do_mv([_valor(l, "ProcedimentoID", 1) for l in linhas], conv)
    n = 0
    for l in linhas:
        cod = mapa.get(str(_valor(l, "ProcedimentoID", 1)))
        if cod:
            cur.execute("""UPDATE solicitacoes SET CodigoTUSS = %s
                            WHERE SolicitacaoID = %s AND SolicitacaoProcedID = %s""",
                        (cod, solicitacao_id, _valor(l, "SolicitacaoProcedID", 0)))
            n += 1
    return n


SQL_CRM = """
    SELECT p.CD_PRESTADOR, p.NM_PRESTADOR,
           NVL(c.DS_CONSELHO, 'CRM') || ' ' || TRIM(p.DS_CODIGO_CONSELHO)
             || NVL2(c.CD_UF, '/' || c.CD_UF, '') AS CRM
      FROM DBAMV.PRESTADOR p
      LEFT JOIN DBAMV.CONSELHO c ON c.CD_CONSELHO = p.CD_CONSELHO
     WHERE p.DS_CODIGO_CONSELHO IS NOT NULL AND {filtro}
"""


def crm_do_mv(codigos=(), nomes=()):
    """({CD_PRESTADOR: CRM}, {NOME: CRM}) — "CRM 14130/PE".

    Pelo código quando a guia veio do MV; pelo nome nas que nasceram no SGA
    (externas/internas), cujo MedicoCod não é o do MV.
    """
    from conexao_mv import fetch_all
    por_cod, por_nome = {}, {}
    cods = sorted({int(c) for c in codigos if str(c or "").isdigit()})
    for i in range(0, len(cods), 500):
        bloco = cods[i:i + 500]
        binds = {f"c{j}": v for j, v in enumerate(bloco)}
        ph = ", ".join(f":c{j}" for j in range(len(bloco)))
        for r in fetch_all(SQL_CRM.format(filtro=f"p.CD_PRESTADOR IN ({ph})"), binds):
            por_cod[int(r["CD_PRESTADOR"])] = r["CRM"]
    nms = sorted({(n or "").strip().upper() for n in nomes if (n or "").strip()})
    for i in range(0, len(nms), 500):
        bloco = nms[i:i + 500]
        binds = {f"n{j}": v for j, v in enumerate(bloco)}
        ph = ", ".join(f":n{j}" for j in range(len(bloco)))
        for r in fetch_all(SQL_CRM.format(filtro=f"UPPER(TRIM(p.NM_PRESTADOR)) IN ({ph})"), binds):
            por_nome.setdefault((r["NM_PRESTADOR"] or "").strip().upper(), r["CRM"])
    return por_cod, por_nome


def completar(cur, solicitacao_id):
    """Completa CID, CRM e TUSS de uma guia criada ou alterada pelo SGA.

    - CID e CRM: das outras linhas da mesma guia; sem elas, a quimio herda o CID
      da aplicação anterior do mesmo paciente e procedimento (é o mesmo
      tratamento); o CRM, faltando, vem do MV pelo nome do médico.
    - TUSS: do MV (preencher_tuss).
    Falha não interrompe quem chamou: é complemento, não regra.
    """
    try:
        cur.execute("""SELECT MAX(NULLIF(TRIM(CID), '')) AS CID, MAX(NULLIF(TRIM(MedicoCRM), '')) AS CRM,
                              MAX(PacienteID) AS PacienteID, MAX(ProcedimentoID) AS ProcedimentoID,
                              MAX(MedicoNome) AS MedicoNome
                         FROM solicitacoes WHERE SolicitacaoID = %s""", (solicitacao_id,))
        g = cur.fetchone() or {}
        cid, crm = _valor(g, "CID", 0), _valor(g, "CRM", 1)
        if not cid:
            cur.execute("""SELECT CID FROM solicitacoes
                            WHERE PacienteID = %s AND ProcedimentoID = %s AND SolicitacaoID <> %s
                              AND CID IS NOT NULL AND CID <> ''
                            ORDER BY DataSolicitacao DESC LIMIT 1""",
                        (_valor(g, "PacienteID", 2), _valor(g, "ProcedimentoID", 3), solicitacao_id))
            r = cur.fetchone()
            cid = _valor(r, "CID", 0) if r else None
        if not crm and _valor(g, "MedicoNome", 4):
            _, por_nome = crm_do_mv(nomes=[_valor(g, "MedicoNome", 4)])
            crm = por_nome.get((_valor(g, "MedicoNome", 4) or "").strip().upper())
        if cid or crm:
            cur.execute("""UPDATE solicitacoes
                              SET CID = COALESCE(NULLIF(CID, ''), %s),
                                  MedicoCRM = COALESCE(NULLIF(MedicoCRM, ''), %s)
                            WHERE SolicitacaoID = %s""", (cid, crm, solicitacao_id))
        preencher_tuss(cur, solicitacao_id)
    except Exception as e:
        print(f"[CID_TUSS] {solicitacao_id} não completado: {e}")
