"""Agenda de exames no MV (AGENDA_CENTRAL) — leitura de horários livres e
agendamento pela API oficial do portal (PKG_AGENDAMENTO_WEB).

Como o MV agenda exame (descoberto no banco real):
  - O exame do SGC (`solicitacoes_exames.CodigoExame`) é o CD_EXA_RX (IMAGEM) ou
    CD_EXA_LAB (LABORATORIO) do MV.
  - Cada exame vira um ITEM_AGENDAMENTO (CD_ITEM_AGENDAMENTO, TP_ITEM 'I'/'L').
  - O exame é feito numa agenda por SETOR + RECURSO (AGENDA_CENTRAL, TP_AGENDA='I'),
    não por médico (só alguns vão a prestador). A AGENDA_CENTRAL é um dia com
    grade fixa: os horários são linhas em IT_AGENDA_CENTRAL; as vazias (sem
    CD_PACIENTE) são os horários LIVRES.
  - Agendar = PRC_CONCLUI_AGENDAMENTO_WEB (paciente, item, tipo, agenda, slot).

Leitura é SOMENTE LEITURA. A gravação (`agendar`) está atrás de
SGC_AGENDA_EXAME_MV=1 — desligada, valida tudo e não grava.
"""
import os
from datetime import date


def gravacao_habilitada() -> bool:
    return (os.getenv("SGC_AGENDA_EXAME_MV", "0").strip().lower()
            in ("1", "true", "sim", "on"))


def _fetch(sql, params):
    try:
        from conexao_mv import fetch_all
        return fetch_all(sql, params)
    except Exception as e:
        print(f"[MV_AGENDA_EXAME] {str(e).splitlines()[0]}")
        return []


# Coluna do código do exame no ITEM_AGENDAMENTO conforme o tipo do SGC.
_COL_EXAME = {"IMAGEM": "CD_EXA_RX", "LABORATORIO": "CD_EXA_LAB"}


def _agenda_vinculada(tipo_exame, codigo_exame):
    """(setor, recurso) vinculados ao exame no catálogo do SGC, ou None."""
    try:
        from app.utils.database import get_mysql_connection
        conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
        try:
            cur.execute("""SELECT AgendaSetor, AgendaRecurso FROM exames_catalogo
                            WHERE TipoExame=%s AND CodigoExame=%s
                              AND AgendaSetor IS NOT NULL AND AgendaRecurso IS NOT NULL
                            LIMIT 1""", ((tipo_exame or "").upper(), str(codigo_exame)))
            r = cur.fetchone()
        finally:
            cur.close(); conn.close()
        return (r["AgendaSetor"], r["AgendaRecurso"]) if r else None
    except Exception:
        return None


def mapear_exame(tipo_exame, codigo_exame):
    """Do exame do SGC para o item de agendamento do MV + onde é feito.

    Devolve {cd_item_agendamento, tp_item, ds_item, locais:[{setor,recurso,prestador}]}
    ou None se o exame não tiver item de agendamento no MV.

    Se houver uma agenda VINCULADA ao exame no catálogo (AgendaSetor/Recurso), só
    ela é oferecida. Senão, os locais saem das agendas em que o item já foi
    marcado (histórico)."""
    col = _COL_EXAME.get((tipo_exame or "").upper())
    if not col or not codigo_exame:
        return None
    try:
        cod = int(str(codigo_exame).strip())
    except (TypeError, ValueError):
        return None

    it = _fetch(f"""
        SELECT CD_ITEM_AGENDAMENTO, DS_ITEM_AGENDAMENTO, TP_ITEM
          FROM DBAMV.ITEM_AGENDAMENTO
         WHERE {col} = :cod AND SN_ATIVO = 'S' AND ROWNUM <= 1
    """, {"cod": cod})
    if not it:
        return None
    item = it[0]
    cdi = item["CD_ITEM_AGENDAMENTO"]

    vinculo = _agenda_vinculada(tipo_exame, codigo_exame)
    if vinculo:
        # Agenda vinculada: só esse setor/recurso (o prestador não fixa aqui).
        locais = [{"CD_SETOR": vinculo[0], "CD_RECURSO_CENTRAL": vinculo[1], "CD_PRESTADOR": None}]
    else:
        # Onde esse item é feito, pelas agendas em que já foi marcado.
        locais = _fetch("""
            SELECT DISTINCT ac.CD_SETOR, ac.CD_RECURSO_CENTRAL, ac.CD_PRESTADOR
              FROM DBAMV.IT_AGENDA_CENTRAL it
              JOIN DBAMV.AGENDA_CENTRAL ac ON ac.CD_AGENDA_CENTRAL = it.CD_AGENDA_CENTRAL
             WHERE it.CD_ITEM_AGENDAMENTO = :i AND ac.TP_AGENDA = 'I'
        """, {"i": cdi})

    nomes = _nomes_locais([(r["CD_SETOR"], r["CD_RECURSO_CENTRAL"]) for r in locais])
    return {
        "cd_item_agendamento": cdi,
        "tp_item": item["TP_ITEM"],
        "ds_item": (item["DS_ITEM_AGENDAMENTO"] or "").strip(),
        "vinculada": bool(vinculo),
        "locais": [{"setor": r["CD_SETOR"], "recurso": r["CD_RECURSO_CENTRAL"],
                    "prestador": r["CD_PRESTADOR"],
                    "agenda_nome": nomes.get((r["CD_SETOR"], r["CD_RECURSO_CENTRAL"]), "")}
                   for r in locais],
    }


def listar_agendas_exame():
    """Agendas de exame do MV (setor/recurso ativos, TP='I'), para o vínculo no
    catálogo. Cada uma: {setor, recurso, nome}."""
    linhas = _fetch("""
        SELECT ac.CD_SETOR, ac.CD_RECURSO_CENTRAL, COUNT(*) N
          FROM DBAMV.AGENDA_CENTRAL ac
         WHERE ac.TP_AGENDA = 'I' AND ac.SN_ATIVO = 'S'
           AND ac.DT_AGENDA >= TRUNC(SYSDATE) - 60
         GROUP BY ac.CD_SETOR, ac.CD_RECURSO_CENTRAL
         ORDER BY COUNT(*) DESC
    """, {})
    pares = [(r["CD_SETOR"], r["CD_RECURSO_CENTRAL"]) for r in linhas
             if r["CD_SETOR"] is not None and r["CD_RECURSO_CENTRAL"] is not None]
    nomes = _nomes_locais(pares)
    return [{"setor": s, "recurso": r, "nome": nomes.get((s, r), f"setor {s} / recurso {r}")}
            for s, r in pares]


def _nomes_locais(pares):
    """{(setor, recurso): 'SETOR · RECURSO'} para os pares informados."""
    pares = [(s, r) for s, r in pares if s is not None and r is not None]
    if not pares:
        return {}
    setores = sorted({s for s, _ in pares})
    recursos = sorted({r for _, r in pares})
    ins_s = ",".join(str(int(s)) for s in setores)
    ins_r = ",".join(str(int(r)) for r in recursos)
    ns = {row["CD_SETOR"]: (row["NM_SETOR"] or "").strip()
          for row in _fetch(f"SELECT CD_SETOR, NM_SETOR FROM DBAMV.SETOR WHERE CD_SETOR IN ({ins_s})", {})}
    nr = {row["CD_RECURSO_CENTRAL"]: (row["DS_RECURSO_CENTRAL"] or "").strip()
          for row in _fetch(f"SELECT CD_RECURSO_CENTRAL, DS_RECURSO_CENTRAL FROM DBAMV.RECURSO_CENTRAL WHERE CD_RECURSO_CENTRAL IN ({ins_r})", {})}
    out = {}
    for s, r in pares:
        partes = [p for p in (ns.get(s), nr.get(r)) if p]
        out[(s, r)] = " · ".join(partes) if partes else f"setor {s} / recurso {r}"
    return out


def agendas_livres(tipo_exame, codigo_exame, dias=45, max_datas=30):
    """Horários livres do exame, agrupados por AGENDA (local) → data → horário.

    Devolve {"item": <mapa>, "agendas": [{setor, recurso, prestador, agenda_nome,
    datas: [{data, data_fmt, agenda_central, horarios: [{slot_id, hora}]}]}]}.
    Assim a tela deixa escolher a agenda (setor/recurso), depois a data e a hora.
    Horário livre = linha de IT_AGENDA_CENTRAL sem paciente numa AGENDA_CENTRAL
    futura ativa do setor/recurso que faz o exame."""
    mapa = mapear_exame(tipo_exame, codigo_exame)
    if not mapa or not mapa["locais"]:
        return {"item": mapa, "agendas": []}

    pares = [(l["setor"], l["recurso"]) for l in mapa["locais"]
             if l["setor"] is not None and l["recurso"] is not None]
    if not pares:
        return {"item": mapa, "agendas": []}

    cond = " OR ".join(f"(ac.CD_SETOR = :s{i} AND ac.CD_RECURSO_CENTRAL = :r{i})"
                       for i in range(len(pares)))
    binds = {"dias": dias}
    for i, (s, r) in enumerate(pares):
        binds[f"s{i}"] = s
        binds[f"r{i}"] = r

    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT ac.CD_AGENDA_CENTRAL, ac.DT_AGENDA, ac.CD_SETOR, ac.CD_RECURSO_CENTRAL,
                   ac.CD_PRESTADOR,
                   it.CD_IT_AGENDA_CENTRAL, TO_CHAR(it.HR_AGENDA, 'HH24:MI') HR
              FROM DBAMV.AGENDA_CENTRAL ac
              JOIN DBAMV.IT_AGENDA_CENTRAL it ON it.CD_AGENDA_CENTRAL = ac.CD_AGENDA_CENTRAL
             WHERE ac.TP_AGENDA = 'I' AND ac.SN_ATIVO = 'S'
               AND ac.DT_AGENDA >= TRUNC(SYSDATE)
               AND ac.DT_AGENDA < TRUNC(SYSDATE) + :dias
               AND ({cond})
               AND it.CD_PACIENTE IS NULL
               AND NVL(it.SN_BLOQUEADO, 'N') <> 'S'
             ORDER BY ac.CD_SETOR, ac.CD_RECURSO_CENTRAL, ac.DT_AGENDA, it.HR_AGENDA
        ) WHERE ROWNUM <= 1000
    """, binds)

    nomes = _nomes_locais(pares)
    # agenda (setor/recurso) -> data -> horários
    agendas = {}
    ordem_ag = []
    for r in linhas:
        local = (r["CD_SETOR"], r["CD_RECURSO_CENTRAL"])
        if local not in agendas:
            agendas[local] = {"setor": r["CD_SETOR"], "recurso": r["CD_RECURSO_CENTRAL"],
                              "prestador": r["CD_PRESTADOR"],
                              "agenda_nome": nomes.get(local, f"setor {local[0]} / recurso {local[1]}"),
                              "_datas": {}, "_ordem": []}
            ordem_ag.append(local)
        d = r["DT_AGENDA"].date() if hasattr(r["DT_AGENDA"], "date") else r["DT_AGENDA"]
        ag = agendas[local]
        chave = (d, r["CD_AGENDA_CENTRAL"])
        if chave not in ag["_datas"]:
            if len(ag["_ordem"]) >= max_datas:
                continue
            ag["_datas"][chave] = {"data": d.isoformat(), "data_fmt": d.strftime("%d/%m/%Y"),
                                   "agenda_central": r["CD_AGENDA_CENTRAL"], "horarios": []}
            ag["_ordem"].append(chave)
        ag["_datas"][chave]["horarios"].append({"slot_id": r["CD_IT_AGENDA_CENTRAL"], "hora": r["HR"]})

    saida = []
    for local in ordem_ag:
        ag = agendas[local]
        saida.append({"setor": ag["setor"], "recurso": ag["recurso"], "prestador": ag["prestador"],
                      "agenda_nome": ag["agenda_nome"],
                      "datas": [ag["_datas"][k] for k in ag["_ordem"]]})
    return {"item": mapa, "agendas": saida}


def agendar(cd_paciente, cd_item_agendamento, tp_item, cd_agenda_central, slot_id,
            cd_prestador_solicitante=None):
    """Agenda o exame no MV pela procedure oficial PRC_CONCLUI_AGENDAMENTO_WEB.

    Se `cd_prestador_solicitante` (o médico que pediu o exame) vier, grava-o no
    slot agendado (IT_AGENDA_CENTRAL.CD_PRESTADOR_SOLICITANTE) — a procedure de
    agendamento não recebe esse campo, então gravamos direto no slot que acabou
    de ser marcado.

    Devolve (ok, mensagem). Gravação real só com SGC_AGENDA_EXAME_MV=1;
    desligada, valida e devolve ok=False com aviso, sem tocar na produção."""
    if not all([cd_paciente, cd_item_agendamento, tp_item, cd_agenda_central, slot_id]):
        return False, "Dados incompletos para agendar."

    if not gravacao_habilitada():
        return False, ("Agendamento validado, mas a gravação no MV está desligada "
                       "(SGC_AGENDA_EXAME_MV=0). Nada foi gravado.")

    try:
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return False, f"Sem conexão com o MV: {e}"

    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        import oracledb
        retorno = cur.var(oracledb.NUMBER)
        # PRC_CONCLUI_AGENDAMENTO_WEB(paciente, item, tp_item, agenda_central,
        #   it_agenda_ini, it_agenda_fim, cd_rp, OUT retorno). Slot único: ini=fim.
        cur.callproc("DBAMV.PKG_AGENDAMENTO_WEB.PRC_CONCLUI_AGENDAMENTO_WEB", [
            int(cd_paciente), int(cd_item_agendamento), tp_item,
            int(cd_agenda_central), int(slot_id), int(slot_id), None, retorno,
        ])

        # Médico solicitante: grava no slot que acabou de ser marcado (só se estava
        # vazio e é o nosso paciente — evita tocar em qualquer outro registro).
        if cd_prestador_solicitante:
            try:
                cur.execute("""
                    UPDATE DBAMV.IT_AGENDA_CENTRAL
                       SET CD_PRESTADOR_SOLICITANTE = :med
                     WHERE CD_IT_AGENDA_CENTRAL = :slot
                       AND CD_PACIENTE = :pac
                       AND CD_PRESTADOR_SOLICITANTE IS NULL
                """, {"med": int(cd_prestador_solicitante),
                       "slot": int(slot_id), "pac": int(cd_paciente)})
            except Exception as e:
                print(f"[MV_AGENDA_EXAME] agendou, mas não gravou o solicitante: {e}")

        con.commit()
        return True, f"Exame agendado no MV (ret {retorno.getvalue()})."
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return False, f"Falha ao agendar no MV: {str(e).splitlines()[0]}"
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass
