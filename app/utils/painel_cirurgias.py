"""Painel de cirurgias: agendadas × realizadas, e quantas foram pelo SGA.

Lê o MV (somente leitura) e a tabela local `avisos_sga`, que guarda os avisos
que o SGA criou. Ela existe porque o MV não diz quem criou um aviso de forma
confiável: a marca de integração do item foi tirada (o NEOH a estranhava, ver
mv_aviso_cirurgia) e solicitacoes.CirurgiaISN também recebe avisos só
VINCULADOS (criados no MV/NEOH e ligados à guia depois). É gravada em
cirurgia.inserir no momento em que o aviso nasce.

Contagem, por cirurgia no período (dia pela agenda da sala — AGE_CIR —, como
o mapa):
  agendadas   todas que ocuparam agenda: agendada, pendente ou realizada
              (canceladas e suspensas contam à parte)
  realizadas  TP_SITUACAO 'R'
  a realizar  agendadas que ainda não foram realizadas
Especialidade: a principal do cirurgião (ESP_MED), como o filtro do mapa.
"""
from datetime import timedelta

from app.utils import mv_cirurgia_mapa as mapa

DDL = """
    CREATE TABLE IF NOT EXISTS avisos_sga (
        CdAviso        INT          NOT NULL PRIMARY KEY,
        SolicitacaoID  VARCHAR(20)  NULL,
        CriadoEm       DATETIME     NOT NULL,
        CriadoPor      VARCHAR(150) NULL,
        INDEX idx_solicitacao (SolicitacaoID)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

# Avisos que o SGA criou antes de existir o registro (conferidos em 13/10/2026:
# os quatro com o número gravado pela tela de agendamento do SGA).
JA_CRIADOS = (24028, 24158, 24221, 24222)

_PRONTA = False


def garantir(cur):
    global _PRONTA
    if _PRONTA:
        return
    cur.execute(DDL)
    for cd in JA_CRIADOS:
        cur.execute("""INSERT IGNORE INTO avisos_sga (CdAviso, SolicitacaoID, CriadoEm, CriadoPor)
                       SELECT %s, MIN(SolicitacaoID), NOW(), 'registro inicial'
                         FROM solicitacoes WHERE CirurgiaISN = %s""", (cd, cd))
    _PRONTA = True


def registrar(cur, cd_aviso, solicitacao_id, usuario=None):
    """Marca o aviso como criado pelo SGA. Não commita."""
    garantir(cur)
    cur.execute("""INSERT IGNORE INTO avisos_sga (CdAviso, SolicitacaoID, CriadoEm, CriadoPor)
                   VALUES (%s, %s, NOW(), %s)""",
                (int(cd_aviso), solicitacao_id, (usuario or "")[:150] or None))


def avisos_do_sga():
    from app.utils.database import get_mysql_connection
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        garantir(cur)
        conn.commit()
        cur.execute("SELECT CdAviso FROM avisos_sga")
        return {int(r[0]) for r in cur.fetchall()}
    finally:
        cur.close()
        conn.close()


def dados(de, ate, especialidade=None, centro=None, ocultas=()):
    """Totais, por especialidade e por dia. Devolve um dicionário pronto para a tela."""
    p = {"de": de, "ate": ate}
    onde = ["NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO) >= :de",
            "NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO) < :ate + 1",
            "NVL(g.CD_SAL_CIR, a.CD_SAL_CIR) IS NOT NULL"]
    if centro:
        onde.append("a.CD_CEN_CIR = :cen")
        p["cen"] = int(centro)
    if especialidade:
        onde.append(mapa._filtro_especialidade(p, especialidade))
    linhas = mapa._fetch(f"""
        SELECT a.CD_AVISO_CIRURGIA COD,
               TRUNC(NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO)) DIA,
               NVL(g.CD_SAL_CIR, a.CD_SAL_CIR) SALA,
               CASE WHEN a.TP_SITUACAO = 'P' AND a.SN_SUSPENSAO = 'S' THEN 'S'
                    ELSE a.TP_SITUACAO END SIT,
               (SELECT MIN(es.DS_ESPECIALID)
                  FROM DBAMV.PRESTADOR_AVISO pa
                  JOIN DBAMV.ESP_MED em ON em.CD_PRESTADOR = pa.CD_PRESTADOR
                                       AND em.SN_ESPECIAL_PRINCIPAL = 'S'
                  JOIN DBAMV.ESPECIALID es ON es.CD_ESPECIALID = em.CD_ESPECIALID
                 WHERE pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                   AND pa.CD_ATI_MED = '01') ESP
          FROM DBAMV.AVISO_CIRURGIA a
          LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
         WHERE {' AND '.join(onde)}
    """, p)
    linhas = [r for r in linhas if r["SALA"] is None or int(r["SALA"]) not in ocultas]
    sga = avisos_do_sga()

    def vazio():
        return {"agendadas": 0, "realizadas": 0, "a_realizar": 0, "canceladas": 0,
                "suspensas": 0, "sga_agendadas": 0, "sga_realizadas": 0}

    total = vazio()
    por_esp, por_dia = {}, {}
    d = de
    while d <= ate:
        por_dia[d] = vazio()
        d += timedelta(days=1)
    for r in linhas:
        do_sga = int(r["COD"]) in sga
        alvos = [total, por_esp.setdefault(r["ESP"] or "Sem especialidade", vazio()),
                 por_dia.setdefault(r["DIA"].date(), vazio())]
        for t in alvos:
            if r["SIT"] == "C":
                t["canceladas"] += 1
                continue
            if r["SIT"] == "S":
                t["suspensas"] += 1
                continue
            t["agendadas"] += 1
            if do_sga:
                t["sga_agendadas"] += 1
            if r["SIT"] == "R":
                t["realizadas"] += 1
                if do_sga:
                    t["sga_realizadas"] += 1
            else:
                t["a_realizar"] += 1

    def pct(a, b):
        return round(100 * a / b) if b else None

    for t in [total, *por_esp.values(), *por_dia.values()]:
        t["pct_realizadas"] = pct(t["realizadas"], t["agendadas"])
        t["pct_sga"] = pct(t["sga_agendadas"], t["agendadas"])
    return {
        "total": total,
        "por_especialidade": sorted(por_esp.items(), key=lambda kv: -kv[1]["agendadas"]),
        "por_dia": sorted(por_dia.items()),
    }

