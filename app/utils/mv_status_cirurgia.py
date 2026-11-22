"""Situação da cirurgia no MV → status no SGC.

O SGC cria o aviso de cirurgia no MV e guarda o número em
`solicitacoes.CirurgiaISN`. Daí em diante quem manda é o centro cirúrgico: a
cirurgia é realizada ou cancelada LÁ, e o SGC precisa acompanhar sem ninguém
ter de reteclar.

O QUE O MV DIZ (AVISO_CIRURGIA.TP_SITUACAO), conferido em 6.191 avisos dos
últimos 180 dias:

    'G'  agendada   — 691, nenhum com confirmação ou realização
    'R'  realizada  — 5.069, TODOS com DT_REALIZACAO e CD_USUARIO_CONFIRMA
    'C'  cancelada  — 316, com DT_CANCELAMENTO
    'P'  pendente   — 115, sem realização nem cancelamento

O SGC segue exatamente esses três estados. O status 20 'Cirurgia Confirmada'
foi tirado do fluxo: não existe estado "confirmada" no MV — CD_USUARIO_CONFIRMA
só aparece junto com a realização (0 casos de confirmado-sem-realizar em 180
dias) — e manter uma etapa que nada alimenta só criava divergência entre as
duas telas.
"""
from datetime import datetime

from app.utils.database import get_mysql_connection

# Situação no MV -> StatusID no SGC (statusautorizacao).
AGENDADA, REALIZADA, CANCELADA, PENDENTE = "G", "R", "C", "P"
STATUS_SGC = {REALIZADA: 15, CANCELADA: 16}          # 15 Realizada · 16 Cancelada
STATUS_AGENDAMENTO = {15: "Cirurgia Realizada", 16: "Cirurgia Cancelada"}
# Só mexe em quem está neste status: aviso criado e ainda em andamento.
STATUS_ACOMPANHADOS = (14,)                           # Cirurgia Agendada


def situacoes(avisos):
    """{cd_aviso: {...}} para os avisos informados, numa consulta só."""
    codigos = []
    for a in avisos:
        try:
            codigos.append(int(str(a).strip()))
        except (TypeError, ValueError):
            continue
    if not codigos:
        return {}
    try:
        from conexao_mv import fetch_all
    except Exception as e:
        print(f"[MV_STATUS_CIRURGIA] {e}")
        return {}

    binds = ", ".join(f":a{i}" for i in range(len(codigos)))
    try:
        linhas = fetch_all(f"""
            SELECT a.CD_AVISO_CIRURGIA COD, a.TP_SITUACAO SITUACAO,
                   a.DT_REALIZACAO REALIZADA, a.DT_CANCELAMENTO CANCELADA,
                   a.DS_MOTIVO_CANCELAMENTO MOTIVO,
                   a.DT_INICIO_CIRURGIA INICIO, a.DT_FIM_CIRURGIA FIM,
                   a.CD_USUARIO_CONFIRMA CONFIRMOU,
                   TO_CHAR(a.DT_AGENDAMENTO, 'DD/MM/YYYY HH24:MI') AGENDADA_EM,
                   mc.DS_MOT_CANC MOTIVO_NOME
              FROM DBAMV.AVISO_CIRURGIA a
              LEFT JOIN DBAMV.MOT_CANC mc ON mc.CD_MOT_CANC = a.CD_MOT_CANC
             WHERE a.CD_AVISO_CIRURGIA IN ({binds})
        """, {f"a{i}": v for i, v in enumerate(codigos)})
    except Exception as e:
        print(f"[MV_STATUS_CIRURGIA] {str(e).splitlines()[0]}")
        return {}

    fora = {}
    for r in linhas:
        fora[r["COD"]] = {
            "situacao": r["SITUACAO"],
            "status_sgc": STATUS_SGC.get(r["SITUACAO"]),
            "realizada": r["REALIZADA"],
            "cancelada": r["CANCELADA"],
            "motivo": (r["MOTIVO_NOME"] or r["MOTIVO"] or "").strip() or None,
            "inicio": r["INICIO"],
            "fim": r["FIM"],
            "agendada_em": r["AGENDADA_EM"],
        }
    return fora


def _mover(cur, solicitacao_id, status_id, comentario):
    """Move a solicitação de status do mesmo jeito que a tela move.

    O histórico é o que a tela de Autorização lê; gravar só o StatusID deixaria
    a linha do tempo mentindo sobre quando a cirurgia foi realizada.
    """
    cur.execute("""SELECT COALESCE(MAX(Posicao), 0) + 1 AS NovaPos
                     FROM autorizacaostatushistorico WHERE SolicitacaoID = %s""",
                (solicitacao_id,))
    nova_pos = (cur.fetchone() or {}).get("NovaPos", 1)
    cur.execute("""INSERT INTO autorizacaostatushistorico
                       (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                   VALUES (%s, %s, %s, NOW(), %s)""",
                (solicitacao_id, status_id, comentario, nova_pos))
    hist_id = cur.lastrowid
    cur.execute("""UPDATE autorizacao
                      SET StatusHistoricoID = %s, StatusID = %s,
                          DataRegistro = NOW(), Comentario = %s
                    WHERE SolicitacaoID = %s""",
                (hist_id, status_id, comentario, solicitacao_id))
    rotulo = STATUS_AGENDAMENTO.get(status_id)
    if rotulo:
        cur.execute("""UPDATE agendamentos SET StatusAgendamento = %s
                        WHERE SolicitacaoID = %s""", (rotulo, solicitacao_id))


def _etapas_atuais(cur, onde, params):
    """Guias com a etapa atual (último lançamento do histórico, como a Autorização)."""
    cur.execute(f"""
        SELECT s.SolicitacaoID, MAX(s.CirurgiaISN) AS CirurgiaISN,
               MAX(s.PacienteNome) AS PacienteNome, h.StatusID
          FROM solicitacoes s
          JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico
                 GROUP BY SolicitacaoID) u ON u.SolicitacaoID = s.SolicitacaoID
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
         WHERE {onde}
         GROUP BY s.SolicitacaoID, h.StatusID
    """, params)
    return cur.fetchall()


def sincronizar(limite=500):
    """Lê o MV e move no SGC o que mudou lá. (resumo, erro).

    resumo = {"verificados": n, "realizadas": n, "canceladas": n}

    Só a guia que passou pelo SGA até "Cirurgia Agendada" (14) — com o aviso
    criado ou vinculado pelo SGA em solicitacoes.CirurgiaISN — e que o MV
    realizou ou cancelou. Guia em qualquer outra etapa NÃO é movida, ainda que o
    paciente tenha sido operado por um aviso feito fora do SGA: em 19/10/2026 uma
    versão que casava pelo paciente moveu 9 guias de Autorizada/Em Análise para
    Realizada e foi desfeita — a etapa tem de ter sido percorrida no SGA.
    A etapa atual é a do último lançamento do histórico — a mesma da tela.
    """
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    resumo = {"verificados": 0, "realizadas": 0, "canceladas": 0}
    try:
        ph = ",".join(["%s"] * len(STATUS_ACOMPANHADOS))
        pendentes = _etapas_atuais(
            cur, f"s.CirurgiaISN IS NOT NULL AND s.CirurgiaISN <> '' AND h.StatusID IN ({ph})",
            list(STATUS_ACOMPANHADOS))[:int(limite)]
    except Exception as e:
        cur.close(); conn.close()
        return resumo, f"Falha ao listar as cirurgias: {str(e).splitlines()[0]}"

    if not pendentes:
        cur.close(); conn.close()
        return resumo, None

    estados = situacoes([p["CirurgiaISN"] for p in pendentes])
    resumo["verificados"] = len(pendentes)
    try:
        for p in pendentes:
            try:
                aviso = int(str(p["CirurgiaISN"]).strip())
            except (TypeError, ValueError):
                continue
            est = estados.get(aviso)
            if not est or not est["status_sgc"]:
                continue
            novo = est["status_sgc"]
            if novo == p["StatusID"]:
                continue
            if novo == 15:
                quando = est["realizada"] or est["inicio"]
                coment = (f"Cirurgia realizada no MV — aviso nº {aviso}"
                          + (f", em {quando:%d/%m/%Y %H:%M}" if isinstance(quando, datetime) else ""))
                resumo["realizadas"] += 1
            else:
                coment = (f"Cirurgia cancelada no MV — aviso nº {aviso}"
                          + (f" · {est['motivo']}" if est["motivo"] else ""))
                resumo["canceladas"] += 1
            _mover(cur, p["SolicitacaoID"], novo, coment[:255])
        conn.commit()
        return resumo, None
    except Exception as e:
        conn.rollback()
        return resumo, f"Falha ao atualizar os status: {str(e).splitlines()[0]}"
    finally:
        cur.close()
        conn.close()
