#!/usr/bin/env python3
"""
Criação e manutenção de escalas, e geração dos dias de agenda a partir delas.

A geração replica o que a rotina do MV faz: para cada data do período cujo dia
da semana bate com a escala, cria um AGENDA_CENTRAL e um IT_AGENDA_CENTRAL por
horário de ESCALA_CENTRAL_HORARIO (respeitando QT_VAGAS), além de copiar os
convênios e itens permitidos. O lote fica registrado em GERACAO_AGENDA /
IT_GERACAO_AGENDA, como na tela do MV.
"""
from __future__ import annotations

import datetime as dt

import auditoria
from mv import (DIAS_SEMANA, ESCRITA_LIBERADA, MVErro, Transacao, consulta,
                consulta_um)

# ESCALA_CENTRAL.TP_DIA_SEMANA: 1=Domingo … 7=Sábado.
# date.weekday(): 0=segunda … 6=domingo.
def _tp_dia_semana(d: dt.date) -> int:
    return (d.weekday() + 1) % 7 + 1


# GERACAO_AGENDA.TP_PERIODO: 'S' = semanal, 'Q' = quinzenal (os dois únicos
# valores gravados pelo MV nesta base).
TP_PERIODO = {"S": "Semanal", "Q": "Quinzenal"}


def _dias_do_periodo(dt_ini: dt.date, dt_fim: dt.date, tp_dia: int,
                     tp_periodo: str = "S") -> list[dt.date]:
    """Datas do período que caem no dia da semana da escala.

    Replica o laço da rotina do MV — DBAMV.PKG_SCMA_M_GERA_AGENDA.FNC_GERA_AGENDA,
    parâmetro P_TP_PERIODO, corpo do pacote nas linhas ~1876-1886:

        vContDiasIntervalo := vContDiasIntervalo + 1;
        IF NVL(p_tp_periodo,'S') = 'S' THEN      -- semanal
           dDataIni := dDataIni + 1;
        ELSIF p_tp_periodo = 'Q' THEN            -- quinzenal
           IF vContDiasIntervalo = 7 THEN
              vContDiasIntervalo := 0;
              dDataIni := dDataIni + 8;          -- pula a semana seguinte
           ELSE
              dDataIni := dDataIni + 1;
           END IF;
        END IF;

    Ou seja: no semanal ele varre dia a dia (todo dia da semana marcado entra);
    no quinzenal ele varre uma semana, pula a seguinte, e assim por diante — a
    contagem começa na DATA INICIAL do período, então é a semana de início que
    define em quais quinzenas a agenda abre.
    """
    out, atual, cont = [], dt_ini, 0
    while atual <= dt_fim:
        if _tp_dia_semana(atual) == tp_dia:
            out.append(atual)
        cont += 1
        if tp_periodo == "Q" and cont == 7:
            cont = 0
            atual += dt.timedelta(days=8)
        else:
            atual += dt.timedelta(days=1)
    return out


def _parse(d: str) -> dt.date:
    return dt.datetime.strptime(d, "%Y-%m-%d").date()


# ── Escala ─────────────────────────────────────────────────────────────────

def criar_escala(*, usuario: str, tp_escala: str,
                 hr_inicio: str, hr_fim: str, cd_setor: int,
                 tp_dia_semana: int | None = None,
                 dias_semana: list[int] | None = None,
                 cd_prestador: int | None = None, cd_recurso_central: int | None = None,
                 cd_unidade_atendimento: int | None = None,
                 qt_atendimento: int = 0, qt_encaixe: int = 0,
                 ds_consultorio: str | None = None,
                 sn_atende_feriado: str = "N", sn_agenda_publica: str = "N",
                 cd_multi_empresa: int = 1,
                 horarios: list[dict] | None = None,
                 convenios: list[int] | None = None,
                 itens: list[int] | None = None,
                 dt_ini: str | None = None, dt_fim: str | None = None,
                 tp_periodo: str = "S") -> dict:
    """Cria a escala (molde) — uma por dia da semana escolhido.

    No MV cada ESCALA_CENTRAL vale para UM dia da semana (TP_DIA_SEMANA): um
    médico que atende segunda, quarta e sexta tem três escalas. Então
    dias_semana=[2,4,6] cria três escalas idênticas mudando só o dia, tudo na
    mesma transação. tp_dia_semana (um dia só) continua aceito.

    Os horários podem vir explícitos ou ser distribuídos igualmente na faixa
    hr_inicio–hr_fim a partir de qt_atendimento.

    Com dt_ini/dt_fim informados, já gera os dias do período junto, com a
    periodicidade escolhida ('S' semanal, 'Q' quinzenal) — é o que a tela de
    geração do MV faz. Sem as datas, cria só o molde.
    """
    if tp_escala not in ("A", "I", "L"):
        raise MVErro("Tipo de escala inválido (use A, I ou L).")
    if cd_prestador is None and cd_recurso_central is None:
        raise MVErro("Informe um prestador ou um recurso para a escala.")

    dias = sorted({int(d) for d in (dias_semana or [])}
                  or ({int(tp_dia_semana)} if tp_dia_semana else set()))
    if not dias:
        raise MVErro("Escolha pelo menos um dia da semana.")
    for d in dias:
        if not 1 <= d <= 7:
            raise MVErro("Dia da semana inválido (1=domingo … 7=sábado).")

    tp_periodo = (tp_periodo or "S").upper()
    if tp_periodo not in TP_PERIODO:
        raise MVErro("Periodicidade inválida (use S=semanal ou Q=quinzenal).")
    gerar = bool(dt_ini and dt_fim)
    if bool(dt_ini) != bool(dt_fim):
        raise MVErro("Para já gerar a agenda, informe as duas datas do período.")
    if gerar:
        d0, d1 = _parse(dt_ini), _parse(dt_fim)
        if d1 < d0:
            raise MVErro("Data final anterior à inicial.")
        if (d1 - d0).days > 400:
            raise MVErro("Período muito longo (máximo de 400 dias por geração).")
        datas_por_dia = {d: [x.isoformat()
                             for x in _dias_do_periodo(d0, d1, d, tp_periodo)]
                         for d in dias}
        if not any(datas_por_dia.values()):
            raise MVErro("O período escolhido não tem nenhum dos dias da semana "
                         f"selecionados na periodicidade "
                         f"{TP_PERIODO[tp_periodo].lower()}.")
    else:
        datas_por_dia = {d: [] for d in dias}

    grade = list(horarios or [])
    if not grade:
        grade = _distribui_horarios(hr_inicio, hr_fim, qt_atendimento)
    if not grade:
        raise MVErro("Informe os horários da escala ou a quantidade de atendimentos.")
    qt_atendimento = qt_atendimento or sum(int(h.get("qt_vagas", 1)) for h in grade)
    grade_mv = [{"HORA": h["hora"], "QT_VAGAS": int(h.get("qt_vagas", 1)),
                 "CD_TIP_MAR": h.get("cd_tip_mar"),
                 "CD_SER_DIS": h.get("cd_ser_dis")} for h in grade]

    criadas: list[dict] = []
    with Transacao() as cur:
        for dia in dias:
            cur.execute("SELECT DBAMV.SEQ_ESCALA_CENTRAL.NEXTVAL FROM DUAL")
            cd = int(cur.fetchone()[0])
            cur.execute("""
                INSERT INTO DBAMV.ESCALA_CENTRAL
                    (CD_ESCALA_CENTRAL, TP_ESCALA, HR_INICIO, HR_FIM, TP_DIA_SEMANA,
                     QT_ENCAIXE, QT_ATENDIMENTO, SN_AGENDA_DINAMICA, SN_AGENDA_PUBLICA,
                     SN_ATENDE_FERIADO, SN_SIA, CD_RECURSO_CENTRAL, CD_PRESTADOR,
                     CD_UNIDADE_ATENDIMENTO, CD_SETOR, SN_SERVICO_LIVRE, SN_TIPO_LIVRE,
                     DS_CONSULTORIO, CD_MULTI_EMPRESA, SN_ATIVO, SN_PERMITE_ENCAIXE_EXTRA,
                     SN_SOLICITA_SENHA_ENCAIXE, SN_PERMITE_FILA_ESPERA, QT_HORARIO,
                     TP_HORARIO)
                VALUES
                    (:cd, :tp, TO_DATE(:hi,'HH24:MI'), TO_DATE(:hf,'HH24:MI'), :dia,
                     :enc, :qt, 'N', :publica,
                     :feriado, 'N', :recurso, :prest,
                     :unid, :setor, 'N', 'N',
                     :consult, :emp, 'S', 'N',
                     'N', 'N', :qth,
                     'M')
            """, cd=cd, tp=tp_escala, hi=hr_inicio, hf=hr_fim, dia=dia,
                 enc=qt_encaixe, qt=qt_atendimento, publica=sn_agenda_publica,
                 feriado=sn_atende_feriado, recurso=cd_recurso_central, prest=cd_prestador,
                 unid=cd_unidade_atendimento, setor=cd_setor,
                 consult=(ds_consultorio or None), emp=cd_multi_empresa, qth=len(grade))
            for h in grade:
                cur.execute("""
                    INSERT INTO DBAMV.ESCALA_CENTRAL_HORARIO
                        (CD_ESCALA_CENTRAL, HR_HORARIO, QT_VAGAS, CD_TIP_MAR, CD_SER_DIS)
                    VALUES (:cd, TO_DATE(:hr,'HH24:MI'), :vagas, :tipmar, :serdis)
                """, cd=cd, hr=h["hora"], vagas=int(h.get("qt_vagas", 1)),
                     tipmar=h.get("cd_tip_mar"), serdis=h.get("cd_ser_dis"))
            for cv in (convenios or []):
                cur.execute("""
                    INSERT INTO DBAMV.ESCALA_CENTRAL_CONVENIO
                        (CD_ESCALA_CENTRAL, CD_CONVENIO, QT_ATENDIMENTO)
                    VALUES (:cd, :cv, :qt)
                """, cd=cd, cv=cv, qt=qt_atendimento)
            for it in (itens or []):
                cur.execute("""
                    INSERT INTO DBAMV.ESCALA_CENTRAL_ITEM_AGENDA
                        (CD_ESCALA_CENTRAL, CD_ITEM_AGENDAMENTO, QT_MAX_ITEM_AGENDAMENTO)
                    VALUES (:cd, :it, :qt)
                """, cd=cd, it=it, qt=qt_atendimento)

            dias_criados, slots_criados = [], 0
            if datas_por_dia[dia]:
                _, dias_criados, slots_criados = _insere_dias(
                    cur, cd_escala=cd,
                    esc={"TP_ESCALA": tp_escala, "HI": hr_inicio, "HF": hr_fim,
                         "TP_DIA_SEMANA": dia, "CD_PRESTADOR": cd_prestador,
                         "CD_RECURSO_CENTRAL": cd_recurso_central,
                         "CD_UNIDADE_ATENDIMENTO": cd_unidade_atendimento,
                         "CD_SETOR": cd_setor, "SN_AGENDA_PUBLICA": sn_agenda_publica,
                         "SN_ATENDE_FERIADO": sn_atende_feriado,
                         "QT_ATENDIMENTO": qt_atendimento, "QT_ENCAIXE": qt_encaixe,
                         "DS_CONSULTORIO": ds_consultorio,
                         "CD_MULTI_EMPRESA": cd_multi_empresa},
                    horarios=grade_mv, datas=datas_por_dia[dia], usuario=usuario,
                    tp_periodo=tp_periodo, dt_ini=dt_ini, dt_fim=dt_fim)
            criadas.append({"cd_escala": cd, "tp_dia_semana": dia,
                            "ds_dia": DIAS_SEMANA[dia],
                            "dias": len(dias_criados), "slots": slots_criados,
                            "datas": [d["data"] for d in dias_criados]})

    total_dias = sum(c["dias"] for c in criadas)
    total_slots = sum(c["slots"] for c in criadas)
    sem_datas = [c["ds_dia"] for c in criadas if gerar and not c["dias"]]
    auditoria.registrar(acao="criar_escala", usuario=usuario,
                        alvo={"cd_escalas": [c["cd_escala"] for c in criadas]},
                        detalhe={"tp_escala": tp_escala, "dias_semana": dias,
                                 "hr": f"{hr_inicio}-{hr_fim}", "setor": cd_setor,
                                 "prestador": cd_prestador, "horarios": len(grade),
                                 "tp_periodo": tp_periodo if gerar else None,
                                 "periodo": [dt_ini, dt_fim] if gerar else None,
                                 "dias": total_dias},
                        afetados=len(criadas) + total_dias,
                        simulado=not ESCRITA_LIBERADA)

    quais = ", ".join(f"{c['ds_dia']} (#{c['cd_escala']})" for c in criadas)
    msg = f"{len(criadas)} escala(s) criada(s): {quais}."
    if gerar:
        msg += f" {total_dias} dia(s) e {total_slots} horário(s) gerados " \
               f"({TP_PERIODO[tp_periodo].lower()})."
        if sem_datas:
            msg += f" Sem datas no período para: {', '.join(sem_datas)}."
    return {"ok": True, "simulado": not ESCRITA_LIBERADA,
            "cd_escala": criadas[0]["cd_escala"], "escalas": criadas,
            "horarios": len(grade), "dias": total_dias, "slots": total_slots,
            "tp_periodo": tp_periodo if gerar else None,
            "mensagem": ("Simulação: escala validada, nada gravado (CC_ESCRITA=0). "
                         + msg if not ESCRITA_LIBERADA else msg)}


def _distribui_horarios(hr_inicio: str, hr_fim: str, qt: int) -> list[dict]:
    """Divide a faixa em `qt` horários iguais — o mesmo critério da tela do MV."""
    if not qt or qt < 1:
        return []
    h0 = dt.datetime.strptime(hr_inicio, "%H:%M")
    h1 = dt.datetime.strptime(hr_fim, "%H:%M")
    total = (h1 - h0).total_seconds() / 60
    if total <= 0:
        raise MVErro("Hora final precisa ser maior que a inicial.")
    passo = total / qt
    return [{"hora": (h0 + dt.timedelta(minutes=passo * i)).strftime("%H:%M"),
             "qt_vagas": 1} for i in range(qt)]


def alterar_status_escala(*, cd_escala: int, usuario: str, ativa: bool) -> dict:
    with Transacao() as cur:
        cur.execute("""
            UPDATE DBAMV.ESCALA_CENTRAL SET SN_ATIVO = :sn
             WHERE CD_ESCALA_CENTRAL = :cd
        """, sn=("S" if ativa else "N"), cd=cd_escala)
        n = cur.rowcount
        if not n:
            raise MVErro(f"Escala {cd_escala} não encontrada.")
    auditoria.registrar(acao="ativar_escala" if ativa else "inativar_escala",
                        usuario=usuario, alvo={"cd_escala": cd_escala},
                        detalhe={"ativa": ativa}, afetados=n,
                        simulado=not ESCRITA_LIBERADA)
    return {"ok": True, "simulado": not ESCRITA_LIBERADA, "afetados": n}


# ── Geração dos dias ───────────────────────────────────────────────────────

def previa_geracao(*, cd_escala: int, dt_ini: str, dt_fim: str,
                   tp_periodo: str = "S") -> dict:
    """Mostra o que a geração criaria, sem tocar em nada."""
    tp_periodo = (tp_periodo or "S").upper()
    if tp_periodo not in TP_PERIODO:
        raise MVErro("Periodicidade inválida (use S=semanal ou Q=quinzenal).")
    esc = consulta_um("""
        SELECT E.*, TO_CHAR(E.HR_INICIO,'HH24:MI') HI, TO_CHAR(E.HR_FIM,'HH24:MI') HF
          FROM DBAMV.ESCALA_CENTRAL E WHERE E.CD_ESCALA_CENTRAL = :cd
    """, cd=cd_escala)
    if not esc:
        raise MVErro(f"Escala {cd_escala} não encontrada.")
    d0, d1 = _parse(dt_ini), _parse(dt_fim)
    if d1 < d0:
        raise MVErro("Data final anterior à inicial.")
    if (d1 - d0).days > 400:
        raise MVErro("Período muito longo (máximo de 400 dias por geração).")
    datas = _dias_do_periodo(d0, d1, int(esc["TP_DIA_SEMANA"]), tp_periodo)
    existentes = {r["DT"] for r in consulta("""
        SELECT TO_CHAR(DT_AGENDA,'YYYY-MM-DD') DT FROM DBAMV.AGENDA_CENTRAL
         WHERE CD_ESCALA_CENTRAL = :cd
           AND DT_AGENDA BETWEEN TO_DATE(:i,'YYYY-MM-DD') AND TO_DATE(:f,'YYYY-MM-DD')
    """, cd=cd_escala, i=dt_ini, f=dt_fim)}
    horarios = consulta("""
        SELECT TO_CHAR(HR_HORARIO,'HH24:MI') HORA, NVL(QT_VAGAS,1) QT_VAGAS,
               CD_TIP_MAR, CD_SER_DIS
          FROM DBAMV.ESCALA_CENTRAL_HORARIO WHERE CD_ESCALA_CENTRAL = :cd
         ORDER BY HR_HORARIO
    """, cd=cd_escala)
    novas = [d.isoformat() for d in datas if d.isoformat() not in existentes]
    return {
        "cd_escala": cd_escala, "horarios_por_dia": len(horarios),
        "slots_por_dia": sum(int(h["QT_VAGAS"]) for h in horarios) or 0,
        "datas_novas": novas, "datas_existentes": sorted(existentes & {d.isoformat() for d in datas}),
        "horarios": horarios,
        "faixa": f"{esc['HI']}–{esc['HF']}",
        "tp_periodo": tp_periodo, "ds_periodo": TP_PERIODO[tp_periodo],
    }


def _insere_dias(cur, *, cd_escala: int, esc: dict, horarios: list[dict],
                 datas: list[str], usuario: str, tp_periodo: str,
                 dt_ini: str, dt_fim: str) -> tuple[int, list[dict], int]:
    """Cria o lote (GERACAO_AGENDA), um AGENDA_CENTRAL por data e os
    IT_AGENDA_CENTRAL de cada dia, usando o cursor recebido.

    Quem abre a transação é o chamador: assim dá para gerar os dias de uma
    escala que já existe (gerar_agenda) ou junto com a criação da escala
    (criar_escala) — neste caso os dois ficam na mesma transação, que é o que
    mantém a simulação do CC_ESCRITA=0 honesta (escala e dias caem juntos no
    rollback).

    esc: dados da escala (colunas de ESCALA_CENTRAL + HI/HF em 'HH:MM').
    horarios: HORA, QT_VAGAS, CD_TIP_MAR, CD_SER_DIS de cada horário do molde.
    datas: datas 'YYYY-MM-DD' a criar, já filtradas pela periodicidade.
    """
    qt_atend = int(esc["QT_ATENDIMENTO"]
                   or sum(int(h["QT_VAGAS"] or 1) for h in horarios) or 1)
    h0 = dt.datetime.strptime(esc["HI"], "%H:%M")
    h1 = dt.datetime.strptime(esc["HF"], "%H:%M")
    tempo_medio = max(1, int((h1 - h0).total_seconds() / 60 / max(qt_atend, 1)))

    dias_criados, slots_criados = [], 0
    cur.execute("SELECT DBAMV.SEQ_GERACAO_AGENDA.NEXTVAL FROM DUAL")
    cd_ger = int(cur.fetchone()[0])
    opera = {d: ("S" if d == int(esc["TP_DIA_SEMANA"]) else "N") for d in range(1, 8)}
    cur.execute("""
        INSERT INTO DBAMV.GERACAO_AGENDA
            (CD_GERACAO_AGENDA, CD_ESCALA, TP_AGENDA, TP_PERIODO, DT_INICIO, DT_FIM,
             SN_OPERA_DOMINGO, SN_OPERA_SEGUNDA, SN_OPERA_TERCA, SN_OPERA_QUARTA,
             SN_OPERA_QUINTA, SN_OPERA_SEXTA, SN_OPERA_SABADO,
             CD_PRESTADOR, CD_RECURSO_CENTRAL, CD_UNIDADE_ATENDIMENTO, CD_SETOR,
             SN_SOBREPOR_AGENDAS, CD_USUARIO, DT_GERACAO_AGENDA, CD_MULTI_EMPRESA)
        VALUES
            (:cd, :esc, :tp, :periodo, TO_DATE(:i,'YYYY-MM-DD'), TO_DATE(:f,'YYYY-MM-DD'),
             :d1, :d2, :d3, :d4, :d5, :d6, :d7,
             :prest, :rec, :unid, :setor,
             'N', :usu, SYSDATE, :emp)
    """, cd=cd_ger, esc=cd_escala, tp=esc["TP_ESCALA"], periodo=tp_periodo,
         i=dt_ini, f=dt_fim,
         d1=opera[1], d2=opera[2], d3=opera[3], d4=opera[4], d5=opera[5],
         d6=opera[6], d7=opera[7], prest=esc["CD_PRESTADOR"],
         rec=esc["CD_RECURSO_CENTRAL"], unid=esc["CD_UNIDADE_ATENDIMENTO"],
         setor=esc["CD_SETOR"], usu=usuario[:200], emp=esc["CD_MULTI_EMPRESA"])

    for iso in datas:
        cur.execute("SELECT DBAMV.SEQ_AGENDA_CENTRAL.NEXTVAL FROM DUAL")
        cd_age = int(cur.fetchone()[0])
        cur.execute("""
            INSERT INTO DBAMV.AGENDA_CENTRAL
                (CD_AGENDA_CENTRAL, TP_AGENDA, SN_AGENDA_PUBLICA,
                 CD_UNIDADE_ATENDIMENTO, CD_RECURSO_CENTRAL, CD_PRESTADOR, CD_SETOR,
                 DT_AGENDA, HR_INICIO, HR_FIM, SN_ATIVO, SN_ATENDE_FERIADO,
                 DT_LIBERACAO, SN_SIA, QT_ATENDIMENTO, QT_ENCAIXES,
                 SN_AGENDA_DINAMICA, QT_MARCADOS, QT_ENCAIXES_MARCADOS,
                 QT_TEMPO_MEDIO, CD_USUARIO, DS_CONSULTORIO, SN_SERVICO_LIVRE,
                 SN_TIPO_LIVRE, CD_MULTI_EMPRESA, CD_ESCALA_CENTRAL, DT_GERACAO,
                 SN_PERMITE_ENCAIXE_EXTRA, SN_SOLICITA_SENHA_ENCAIXE,
                 SN_PERMITE_FILA_ESPERA, TP_HORARIO)
            VALUES
                (:cd, :tp, :publica,
                 :unid, :rec, :prest, :setor,
                 TO_DATE(:dt,'YYYY-MM-DD'), TO_DATE(:hi,'HH24:MI'),
                 TO_DATE(:hf,'HH24:MI'), 'S', :feriado,
                 TRUNC(SYSDATE), 'N', :qt, :enc,
                 'N', 0, 0,
                 :tmedio, :usu, :consult, 'N',
                 'N', :emp, :esc, SYSDATE,
                 'N', 'N',
                 'N', 'M')
        """, cd=cd_age, tp=esc["TP_ESCALA"],
             publica=(esc["SN_AGENDA_PUBLICA"] or "N"),
             unid=esc["CD_UNIDADE_ATENDIMENTO"], rec=esc["CD_RECURSO_CENTRAL"],
             prest=esc["CD_PRESTADOR"], setor=esc["CD_SETOR"], dt=iso,
             hi=esc["HI"], hf=esc["HF"], feriado=(esc["SN_ATENDE_FERIADO"] or "N"),
             qt=qt_atend, enc=int(esc["QT_ENCAIXE"] or 0), tmedio=tempo_medio,
             usu=usuario[:30], consult=esc["DS_CONSULTORIO"],
             emp=str(esc["CD_MULTI_EMPRESA"] or 1), esc=cd_escala)

        for h in horarios:
            for _ in range(int(h["QT_VAGAS"] or 1)):
                cur.execute("""
                    INSERT INTO DBAMV.IT_AGENDA_CENTRAL
                        (CD_IT_AGENDA_CENTRAL, CD_AGENDA_CENTRAL, HR_AGENDA,
                         SN_ATENDIDO, SN_ENCAIXE, SN_BLOQUEADO, SN_PUBLICO,
                         CD_TIP_MAR, CD_SER_DIS, SN_AGENDA_FATURADA, SN_SESSAO,
                         SN_ENCAIXE_EXTRA)
                    VALUES
                        (DBAMV.SEQ_IT_AGENDA_CENTRAL.NEXTVAL, :age,
                         TO_DATE(:dthr,'YYYY-MM-DD HH24:MI'),
                         'N', 'N', 'N', 'N',
                         :tipmar, :serdis, 'N', 'N',
                         'N')
                """, age=cd_age, dthr=f"{iso} {h['HORA']}",
                     tipmar=h["CD_TIP_MAR"], serdis=h["CD_SER_DIS"])
                slots_criados += 1

        cur.execute("""
            INSERT INTO DBAMV.AGENDA_CENTRAL_CONVENIO
                (CD_AGENDA_CENTRAL, CD_CONVENIO, QT_ATENDIMENTO)
            SELECT :age, CD_CONVENIO, QT_ATENDIMENTO
              FROM DBAMV.ESCALA_CENTRAL_CONVENIO WHERE CD_ESCALA_CENTRAL = :esc
        """, age=cd_age, esc=cd_escala)
        cur.execute("""
            INSERT INTO DBAMV.AGENDA_CENTRAL_ITEM_AGENDA
                (CD_AGENDA_CENTRAL, CD_ITEM_AGENDAMENTO, QT_MAX_ITEM_AGENDAMENTO)
            SELECT :age, CD_ITEM_AGENDAMENTO, QT_MAX_ITEM_AGENDAMENTO
              FROM DBAMV.ESCALA_CENTRAL_ITEM_AGENDA WHERE CD_ESCALA_CENTRAL = :esc
        """, age=cd_age, esc=cd_escala)
        dias_criados.append({"data": iso, "cd_agenda": cd_age})

    # IT_GERACAO_AGENDA.TP_STATUS aceita só P/I/FE/FS (constraint do MV):
    # 'FS' = finalizado com sucesso, que é como a rotina do MV fecha o lote.
    cur.execute("""
        INSERT INTO DBAMV.IT_GERACAO_AGENDA
            (CD_GERACAO_AGENDA, CD_IT_GERACAO_AGENDA, DT_INICIO, DT_FIM, TP_STATUS,
             DS_MENSAGEM_PROCESSO, DT_INI_PROC_GERACAO, DT_FIM_PROC_GERACAO)
        VALUES
            (:cd, DBAMV.SEQ_IT_GERACAO_AGENDA.NEXTVAL,
             TO_DATE(:i,'YYYY-MM-DD'), TO_DATE(:f,'YYYY-MM-DD'), 'FS',
             :msg, SYSDATE, SYSDATE)
    """, cd=cd_ger, i=dt_ini, f=dt_fim,
         msg=f"Gerado pelo painel de call-center: {len(dias_criados)} dia(s), "
             f"{slots_criados} horário(s).")

    return cd_ger, dias_criados, slots_criados


def gerar_agenda(*, cd_escala: int, dt_ini: str, dt_fim: str, usuario: str,
                 tp_periodo: str = "S", pular_existentes: bool = True) -> dict:
    """Cria os dias (AGENDA_CENTRAL) e seus horários (IT_AGENDA_CENTRAL).

    tp_periodo: 'S' abre todos os dias da semana da escala no período;
    'Q' abre de 15 em 15 dias, contando a partir da data inicial.
    """
    previa = previa_geracao(cd_escala=cd_escala, dt_ini=dt_ini, dt_fim=dt_fim,
                            tp_periodo=tp_periodo)
    tp_periodo = previa["tp_periodo"]
    if not previa["horarios"]:
        raise MVErro("A escala não tem horários cadastrados — nada a gerar.")
    if previa["datas_existentes"] and not pular_existentes:
        raise MVErro("Já existem dias gerados neste período para esta escala.")
    if not previa["datas_novas"]:
        raise MVErro("Todos os dias do período já estão gerados.")

    esc = consulta_um("""
        SELECT E.*, TO_CHAR(E.HR_INICIO,'HH24:MI') HI, TO_CHAR(E.HR_FIM,'HH24:MI') HF
          FROM DBAMV.ESCALA_CENTRAL E WHERE E.CD_ESCALA_CENTRAL = :cd
    """, cd=cd_escala)
    qt_atend = int(esc["QT_ATENDIMENTO"] or previa["slots_por_dia"] or 1)
    h0 = dt.datetime.strptime(esc["HI"], "%H:%M")
    h1 = dt.datetime.strptime(esc["HF"], "%H:%M")
    tempo_medio = max(1, int((h1 - h0).total_seconds() / 60 / max(qt_atend, 1)))

    dias_criados, slots_criados = [], 0
    with Transacao() as cur:
        cd_ger, dias_criados, slots_criados = _insere_dias(
            cur, cd_escala=cd_escala, esc=esc, horarios=previa["horarios"],
            datas=previa["datas_novas"], usuario=usuario, tp_periodo=tp_periodo,
            dt_ini=dt_ini, dt_fim=dt_fim)

    auditoria.registrar(acao="gerar_agenda", usuario=usuario,
                        alvo={"cd_escala": cd_escala, "cd_geracao": cd_ger},
                        detalhe={"periodo": [dt_ini, dt_fim],
                                 "tp_periodo": tp_periodo,
                                 "dias": len(dias_criados), "slots": slots_criados,
                                 "ja_existiam": previa["datas_existentes"]},
                        afetados=len(dias_criados), simulado=not ESCRITA_LIBERADA)
    return {"ok": True, "simulado": not ESCRITA_LIBERADA, "cd_geracao": cd_ger,
            "tp_periodo": tp_periodo, "ds_periodo": TP_PERIODO[tp_periodo],
            "dias": dias_criados, "slots": slots_criados,
            "ja_existiam": previa["datas_existentes"],
            "mensagem": ("Simulação: geração validada, nada gravado (CC_ESCRITA=0)."
                         if not ESCRITA_LIBERADA
                         else f"{len(dias_criados)} dia(s) e {slots_criados} horário(s) criados.")}
