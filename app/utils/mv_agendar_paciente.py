"""Agendar paciente: consulta ou exame direto na agenda do MV (AGENDA_CENTRAL), sem precisar de solicitação.

Mesma gravação do agendamento de exames do SGA (mv_agenda_exame.agendar: PKG_AGENDAMENTO_WEB.
PRC_CONCLUI_AGENDAMENTO_WEB, com a trava contra vaga dupla no mesmo dia e a conferência no banco depois). O
convênio e o plano a procedure tira da carteira do paciente no MV. Gravação real só com SGC_AGENDA_EXAME_MV=1
(ou no modo treinamento), como o agendamento de exames.

  itens(termo)            o que dá para agendar (ITEM_AGENDAMENTO ativo) com vaga livre nos próximos dias
  livres(cd_item, dias)   vagas livres das agendas que oferecem o item (AGENDA_CENTRAL_ITEM_AGENDA), por agenda,
                          dia e turno; turno "por chegada" (TP_HORARIO 'C') mostra a posição, não a hora
  carteiras(cd_paciente)  convênios do paciente no MV (para a pessoa saber qual vai na marcação)
"""
from app.utils.mv_agenda_exame import _fetch, _nomes_locais, _turno, agendamentos_do_paciente, agendar  # noqa: F401

DIAS_PADRAO = 45
VAGAS_POR_TURNO = 40
TIPO = {"A": "Consulta", "I": "Exame", "C": "Cirurgia", "P": "Procedimento"}


def _livre_sql():
    # vaga livre pela mesma regra do MV (PRC_VALIDA_HORARIO): sem paciente, nome nem grupo, e não bloqueada
    return "it.CD_PACIENTE IS NULL AND it.NM_PACIENTE IS NULL AND it.CD_GRUPO_AGENDA IS NULL AND NVL(it.SN_BLOQUEADO, 'N') <> 'S'"


def tp_atendimento(tp_item):
    """Tipo de atendimento que o MV usa na proibição do convênio: exame (imagem/laboratório) é externo, o resto ambulatorial."""
    return "E" if (tp_item or "").upper() in ("I", "L") else "A"


def itens(termo, dias=DIAS_PADRAO, limite=25, cd_convenio=None, cd_con_pla=None):
    """Itens com vaga. Com convênio: só os que o convênio/plano cobre (mv_cobertura: preço na tabela e sem proibição)."""
    termo = (termo or "").strip()
    if len(termo) < 3:
        return []
    params = {"dias": int(dias), "lim": int(limite) * (4 if cd_convenio else 1)}
    # procedimento do item: o do item de agendamento, ou o do exame de imagem/laboratório dele
    pf = "NVL(ia.CD_PRO_FAT, NVL(x.EXA_RX_CD_PRO_FAT, l.CD_PRO_FAT))"
    if termo.isdigit():
        # número: código do item, código do procedimento (CD_PRO_FAT) ou código TUSS (tabela TUSS do MV), pelo começo
        filtro = (f"ia.CD_ITEM_AGENDAMENTO = :cod OR {pf} LIKE :pre"
                  f" OR EXISTS (SELECT 1 FROM DBAMV.TUSS t WHERE t.CD_PRO_FAT = {pf} AND t.CD_TUSS LIKE :pre)")
        params.update(cod=int(termo), pre=termo + "%")
    else:
        partes = [p for p in termo.upper().split() if p][:5]
        filtro = " AND ".join(f"UPPER(ia.DS_ITEM_AGENDAMENTO) LIKE :p{i}" for i in range(len(partes)))
        params.update({f"p{i}": f"%{p}%" for i, p in enumerate(partes)})
    params["conv"] = int(cd_convenio) if cd_convenio else None
    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT ia.CD_ITEM_AGENDAMENTO COD, TRIM(ia.DS_ITEM_AGENDAMENTO) NOME, ia.TP_ITEM, {pf} PF,
                   (SELECT MIN(t.CD_TUSS) KEEP (DENSE_RANK FIRST ORDER BY CASE WHEN t.CD_CONVENIO = :conv THEN 0 WHEN t.CD_CONVENIO IS NULL THEN 1 ELSE 2 END)
                      FROM DBAMV.TUSS t WHERE t.CD_PRO_FAT = {pf} AND (t.DT_FIM_VIGENCIA IS NULL OR t.DT_FIM_VIGENCIA >= TRUNC(SYSDATE))) TUSS,
                   COUNT(DISTINCT ac.CD_AGENDA_CENTRAL) AGENDAS, MIN(ac.DT_AGENDA) PRIMEIRA, MAX(ac.TP_AGENDA) TP_AGENDA
              FROM DBAMV.ITEM_AGENDAMENTO ia
              LEFT JOIN DBAMV.EXA_RX x ON x.CD_EXA_RX = ia.CD_EXA_RX
              LEFT JOIN DBAMV.EXA_LAB l ON l.CD_EXA_LAB = ia.CD_EXA_LAB
              JOIN DBAMV.AGENDA_CENTRAL_ITEM_AGENDA ai ON ai.CD_ITEM_AGENDAMENTO = ia.CD_ITEM_AGENDAMENTO
              JOIN DBAMV.AGENDA_CENTRAL ac ON ac.CD_AGENDA_CENTRAL = ai.CD_AGENDA_CENTRAL
             WHERE ia.SN_ATIVO = 'S' AND ({filtro})
               AND ac.SN_ATIVO = 'S' AND ac.DT_AGENDA >= TRUNC(SYSDATE) AND ac.DT_AGENDA < TRUNC(SYSDATE) + :dias
               AND {_habilitada_sql("ia.CD_ITEM_AGENDAMENTO")}
               AND EXISTS (SELECT 1 FROM DBAMV.IT_AGENDA_CENTRAL it WHERE it.CD_AGENDA_CENTRAL = ac.CD_AGENDA_CENTRAL AND {_livre_sql()})
             GROUP BY ia.CD_ITEM_AGENDAMENTO, ia.DS_ITEM_AGENDAMENTO, ia.TP_ITEM, {pf}
             ORDER BY MIN(ac.DT_AGENDA), TRIM(ia.DS_ITEM_AGENDAMENTO))
         WHERE ROWNUM <= :lim""", params)
    out = [{"cod": int(r["COD"]), "nome": r["NOME"] or "", "tp_item": r["TP_ITEM"], "agendas": int(r["AGENDAS"] or 0),
            "cd_pro_fat": r["PF"], "tuss": r["TUSS"] or (r["PF"] if (r["PF"] or "").isdigit() and len(r["PF"]) == 8 else None),
            "tipo": TIPO.get((r["TP_AGENDA"] or "").upper(), "Agendamento"),
            "primeira": r["PRIMEIRA"].strftime("%d/%m/%Y") if r["PRIMEIRA"] else None} for r in linhas]
    if cd_convenio and out:
        from app.utils.mv_cobertura import avaliar
        av = avaliar(cd_convenio, cd_con_pla, [(i["cod"], tp_atendimento(i["tp_item"])) for i in out])
        out = [dict(i, valor=av[i["cod"]]["vl"]) for i in out if av.get(i["cod"], {}).get("ok")]
    return out[:int(limite)]


def _habilitada_sql(item, alias="ac"):
    """A agenda pode receber o item, pela mesma regra do MV ao agendar (PKG_AGENDAMENTO_WEB.fnc_verifica_prestador_item
    e fnc_verifica_recurso_item): sem lista em ITEM_AGENDAMENTO_PRESTADOR/RECURSO o item vale para qualquer um; com
    lista, só para o prestador/recurso da lista. Sem isso a tela oferecia vaga que o MV recusa ("As configurações de
    prestador por item de agendamento foram alteradas...")."""
    return (f"({alias}.CD_PRESTADOR IS NULL"
            f" OR NOT EXISTS (SELECT 1 FROM DBAMV.ITEM_AGENDAMENTO_PRESTADOR ip WHERE ip.CD_ITEM_AGENDAMENTO = {item})"
            f" OR EXISTS (SELECT 1 FROM DBAMV.ITEM_AGENDAMENTO_PRESTADOR ip WHERE ip.CD_ITEM_AGENDAMENTO = {item} AND ip.CD_PRESTADOR = {alias}.CD_PRESTADOR))"
            f" AND ({alias}.CD_RECURSO_CENTRAL IS NULL"
            f" OR NOT EXISTS (SELECT 1 FROM DBAMV.ITEM_AGENDAMENTO_RECURSO ir WHERE ir.CD_ITEM_AGENDAMENTO = {item})"
            f" OR EXISTS (SELECT 1 FROM DBAMV.ITEM_AGENDAMENTO_RECURSO ir WHERE ir.CD_ITEM_AGENDAMENTO = {item} AND ir.CD_RECURSO_CENTRAL = {alias}.CD_RECURSO_CENTRAL))")


def _aceita_sql(alias="ac"):
    """A agenda aceita o convênio: sem lista de convênios (aceita todos) ou com ele na lista (AGENDA_CENTRAL_CONVENIO)."""
    return (f"(NOT EXISTS (SELECT 1 FROM DBAMV.AGENDA_CENTRAL_CONVENIO acc WHERE acc.CD_AGENDA_CENTRAL = {alias}.CD_AGENDA_CENTRAL)"
            f" OR EXISTS (SELECT 1 FROM DBAMV.AGENDA_CENTRAL_CONVENIO acc WHERE acc.CD_AGENDA_CENTRAL = {alias}.CD_AGENDA_CENTRAL"
            f" AND acc.CD_CONVENIO = :conv))")


def livres(cd_item, dias=DIAS_PADRAO, cd_convenio=None):
    """{"item": {...}, "agendas": [{nome, prestador, tipo, dias: [{data, data_fmt, turnos: [{agenda_central, turno,
    hr_inicio, hr_fim, por_chegada, livres, total, vagas: [{slot, hora, ordem}]}]}]}]}"""
    it = _fetch("""SELECT CD_ITEM_AGENDAMENTO, TRIM(DS_ITEM_AGENDAMENTO) DS, TP_ITEM FROM DBAMV.ITEM_AGENDAMENTO
                    WHERE CD_ITEM_AGENDAMENTO = :i AND SN_ATIVO = 'S'""", {"i": int(cd_item)})
    if not it:
        return {"item": None, "agendas": []}
    item = {"cod": int(it[0]["CD_ITEM_AGENDAMENTO"]), "nome": it[0]["DS"] or "", "tp_item": it[0]["TP_ITEM"]}
    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT t.*, COUNT(*) OVER (PARTITION BY t.CD_AGENDA_CENTRAL) LIVRES,
                   ROW_NUMBER() OVER (PARTITION BY t.CD_AGENDA_CENTRAL ORDER BY t.HR, t.CD_IT_AGENDA_CENTRAL) SEQ
              FROM (
                SELECT ac.CD_AGENDA_CENTRAL, ac.DT_AGENDA, ac.CD_SETOR, ac.CD_RECURSO_CENTRAL, ac.CD_PRESTADOR, ac.TP_AGENDA,
                       ac.TP_HORARIO, ac.QT_ATENDIMENTO, TO_CHAR(ac.HR_INICIO, 'HH24:MI') HR_INICIO, TO_CHAR(ac.HR_FIM, 'HH24:MI') HR_FIM,
                       TRIM(p.NM_PRESTADOR) PRESTADOR, it.CD_IT_AGENDA_CENTRAL, TO_CHAR(it.HR_AGENDA, 'HH24:MI') HR,
                       ROW_NUMBER() OVER (PARTITION BY ac.CD_AGENDA_CENTRAL ORDER BY it.HR_AGENDA, it.CD_IT_AGENDA_CENTRAL) ORDEM,
                       CASE WHEN {_livre_sql()} THEN 1 ELSE 0 END LIVRE
                  FROM DBAMV.AGENDA_CENTRAL ac
                  JOIN DBAMV.AGENDA_CENTRAL_ITEM_AGENDA ai ON ai.CD_AGENDA_CENTRAL = ac.CD_AGENDA_CENTRAL AND ai.CD_ITEM_AGENDAMENTO = :i
                  JOIN DBAMV.IT_AGENDA_CENTRAL it ON it.CD_AGENDA_CENTRAL = ac.CD_AGENDA_CENTRAL
                  LEFT JOIN DBAMV.PRESTADOR p ON p.CD_PRESTADOR = ac.CD_PRESTADOR
                 WHERE ac.SN_ATIVO = 'S' AND ac.DT_AGENDA >= TRUNC(SYSDATE) AND ac.DT_AGENDA < TRUNC(SYSDATE) + :dias
                   AND {_habilitada_sql(":i")}
                   {"AND " + _aceita_sql() if cd_convenio else ""}
              ) t WHERE t.LIVRE = 1)
         WHERE SEQ <= :por
         ORDER BY DT_AGENDA, HR_INICIO, CD_AGENDA_CENTRAL, ORDEM""",
                    {"i": int(cd_item), "dias": int(dias), "por": VAGAS_POR_TURNO, **({"conv": int(cd_convenio)} if cd_convenio else {})})
    nomes = _nomes_locais({(r["CD_SETOR"], r["CD_RECURSO_CENTRAL"]) for r in linhas if r["CD_SETOR"] is not None})
    agendas, ordem = {}, []
    for r in linhas:
        chave = (r["CD_SETOR"], r["CD_RECURSO_CENTRAL"], r["CD_PRESTADOR"])
        if chave not in agendas:
            nome = nomes.get((r["CD_SETOR"], r["CD_RECURSO_CENTRAL"]), "") if r["CD_RECURSO_CENTRAL"] is not None else ""
            agendas[chave] = {"nome": nome or (r["PRESTADOR"] or "Agenda"),
                              "prestador": r["PRESTADOR"] or "", "tipo": TIPO.get((r["TP_AGENDA"] or "").upper(), "Agendamento"),
                              "_dias": {}, "_ordem": []}
            ordem.append(chave)
        ag = agendas[chave]
        d = r["DT_AGENDA"].date() if hasattr(r["DT_AGENDA"], "date") else r["DT_AGENDA"]
        if d not in ag["_dias"]:
            ag["_dias"][d] = {"data": d.isoformat(), "data_fmt": d.strftime("%d/%m/%Y"), "semana": "seg ter qua qui sex sáb dom".split()[d.weekday()],
                              "_turnos": {}, "_ordem": []}
            ag["_ordem"].append(d)
        dia = ag["_dias"][d]
        cac = r["CD_AGENDA_CENTRAL"]
        if cac not in dia["_turnos"]:
            dia["_turnos"][cac] = {"agenda_central": int(cac), "turno": _turno(r["HR_INICIO"]), "hr_inicio": r["HR_INICIO"],
                                   "hr_fim": r["HR_FIM"], "por_chegada": (r["TP_HORARIO"] or "").upper() == "C",
                                   "livres": int(r["LIVRES"] or 0), "total": int(r["QT_ATENDIMENTO"] or 0), "vagas": []}
            dia["_ordem"].append(cac)
        dia["_turnos"][cac]["vagas"].append({"slot": int(r["CD_IT_AGENDA_CENTRAL"]), "hora": r["HR"], "ordem": int(r["ORDEM"] or 0)})
    saida = []
    for k in ordem:
        ag = agendas[k]
        dias_ = []
        for d in ag["_ordem"]:
            dia = ag["_dias"][d]
            dias_.append({"data": dia["data"], "data_fmt": dia["data_fmt"], "semana": dia["semana"],
                          "turnos": [dia["_turnos"][c] for c in dia["_ordem"]]})
        saida.append({"nome": ag["nome"], "prestador": ag["prestador"], "tipo": ag["tipo"], "dias": dias_})
    return {"item": item, "agendas": saida}


def carteiras(cd_paciente):
    """Carteiras do paciente no MV (convênio, plano, número, validade), a mais nova primeiro."""
    linhas = _fetch("""SELECT c.CD_CONVENIO, TRIM(cv.NM_CONVENIO) CONVENIO, c.CD_CON_PLA, TRIM(cp.DS_CON_PLA) PLANO, c.NR_CARTEIRA, c.DT_VALIDADE
                         FROM DBAMV.CARTEIRA c JOIN DBAMV.CONVENIO cv ON cv.CD_CONVENIO = c.CD_CONVENIO
                         LEFT JOIN DBAMV.CON_PLA cp ON cp.CD_CONVENIO = c.CD_CONVENIO AND cp.CD_CON_PLA = c.CD_CON_PLA
                        WHERE c.CD_PACIENTE = :p ORDER BY c.DT_VALIDADE DESC NULLS LAST""", {"p": int(cd_paciente)})
    from datetime import datetime
    vistos, out = set(), []
    for r in linhas:
        chave = (r["CD_CONVENIO"], r["CD_CON_PLA"])
        if chave in vistos:
            continue
        vistos.add(chave)
        out.append({"cd_convenio": int(r["CD_CONVENIO"]), "convenio": r["CONVENIO"], "cd_con_pla": int(r["CD_CON_PLA"]) if r["CD_CON_PLA"] is not None else None,
                    "plano": r["PLANO"], "carteira": r["NR_CARTEIRA"], "validade": r["DT_VALIDADE"].strftime("%d/%m/%Y") if r["DT_VALIDADE"] else None,
                    "vencida": bool(r["DT_VALIDADE"] and r["DT_VALIDADE"] < datetime.now())})
    return out[:8]


def convenios(cd_item=None, dias=DIAS_PADRAO):
    """Convênios ativos do hospital. Com o item: marca os que têm agenda com vaga para ele (agenda sem lista de
    convênios aceita todos; com lista, só os da lista - AGENDA_CENTRAL_CONVENIO)."""
    todos = _fetch("""SELECT c.CD_CONVENIO, TRIM(c.NM_CONVENIO) NOME, c.TP_CONVENIO
                        FROM DBAMV.CONVENIO c JOIN DBAMV.EMPRESA_CONVENIO e ON e.CD_CONVENIO = c.CD_CONVENIO AND e.CD_MULTI_EMPRESA = 1
                       WHERE e.SN_ATIVO = 'S' ORDER BY TRIM(c.NM_CONVENIO)""", {})
    aceitos, livre_para_todos = set(), False
    if cd_item:
        ags = _fetch(f"""
            SELECT ac.CD_AGENDA_CENTRAL,
                   (SELECT LISTAGG(acc.CD_CONVENIO, ',') WITHIN GROUP (ORDER BY acc.CD_CONVENIO) FROM DBAMV.AGENDA_CENTRAL_CONVENIO acc
                     WHERE acc.CD_AGENDA_CENTRAL = ac.CD_AGENDA_CENTRAL) CONVS
              FROM DBAMV.AGENDA_CENTRAL ac
              JOIN DBAMV.AGENDA_CENTRAL_ITEM_AGENDA ai ON ai.CD_AGENDA_CENTRAL = ac.CD_AGENDA_CENTRAL AND ai.CD_ITEM_AGENDAMENTO = :i
             WHERE ac.SN_ATIVO = 'S' AND ac.DT_AGENDA >= TRUNC(SYSDATE) AND ac.DT_AGENDA < TRUNC(SYSDATE) + :dias
               AND {_habilitada_sql(":i")}
               AND EXISTS (SELECT 1 FROM DBAMV.IT_AGENDA_CENTRAL it WHERE it.CD_AGENDA_CENTRAL = ac.CD_AGENDA_CENTRAL AND {_livre_sql()})""",
                     {"i": int(cd_item), "dias": int(dias)})
        for a in ags:
            if not a["CONVS"]:
                livre_para_todos = True
            else:
                aceitos.update(int(x) for x in a["CONVS"].split(",") if x)
    out = []
    for r in todos:
        cd = int(r["CD_CONVENIO"])
        out.append({"cd_convenio": cd, "nome": r["NOME"], "tipo": r["TP_CONVENIO"],
                    "aceita": (not cd_item) or livre_para_todos or cd in aceitos})
    out.sort(key=lambda x: (not x["aceita"], x["nome"] or ""))
    return out


def planos(cd_convenio):
    linhas = _fetch("""SELECT CD_CON_PLA, TRIM(DS_CON_PLA) NOME FROM DBAMV.CON_PLA
                        WHERE CD_CONVENIO = :c AND NVL(SN_ATIVO, 'S') = 'S' ORDER BY TRIM(DS_CON_PLA)""", {"c": int(cd_convenio)})
    return [{"cd_con_pla": int(r["CD_CON_PLA"]), "nome": r["NOME"]} for r in linhas]


def subplanos(cd_convenio, cd_con_pla):
    """Subplanos ativos do plano (DBAMV.SUB_PLANO). A maioria dos planos não tem nenhum."""
    linhas = _fetch("""SELECT CD_SUB_PLANO, TRIM(DS_SUB_PLANO) NOME FROM DBAMV.SUB_PLANO
                        WHERE CD_CONVENIO = :c AND CD_CON_PLA = :p AND NVL(SN_ATIVO, 'S') = 'S'
                        ORDER BY TRIM(DS_SUB_PLANO)""", {"c": int(cd_convenio), "p": int(cd_con_pla)})
    return [{"cd_sub_plano": str(r["CD_SUB_PLANO"]), "nome": r["NOME"] or str(r["CD_SUB_PLANO"])} for r in linhas]


def gravar_convenio(cd_paciente, slots, cd_convenio, cd_con_pla):
    """Convênio e plano escolhidos nas vagas que acabaram de ser marcadas. A procedure do MV grava o da carteira mais
    nova (ou nenhum, sem carteira); aqui fica o que a pessoa escolheu. Só nas vagas deste paciente. (ok, mensagem)"""
    if not cd_convenio or not slots:
        return True, ""
    try:
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return False, f"Sem conexão com o MV para gravar o convênio: {e}"
    cur = con.cursor()
    try:
        n = 0
        for slot in slots:
            cur.execute("""UPDATE DBAMV.IT_AGENDA_CENTRAL SET CD_CONVENIO = :c, CD_CON_PLA = :p
                            WHERE CD_IT_AGENDA_CENTRAL = :s AND CD_PACIENTE = :pac""",
                        {"c": int(cd_convenio), "p": int(cd_con_pla) if cd_con_pla else None, "s": int(slot), "pac": int(cd_paciente)})
            n += cur.rowcount
        con.commit()
        return n == len(slots), ("" if n == len(slots) else f"O convênio foi gravado em {n} de {len(slots)} vaga(s).")
    except Exception as e:
        con.rollback()
        return False, f"Agendado, mas o convênio não foi gravado: {str(e).splitlines()[0]}"
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass
