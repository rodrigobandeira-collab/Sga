#!/usr/bin/env python3
"""Consultas de leitura do painel: escalas → dias → horários → paciente."""
from __future__ import annotations

import datetime as dt
from typing import Any

from mv import DIAS_SEMANA, DIAS_SEMANA_CURTO, TP_AGENDA, TP_ESCALA, consulta, consulta_um


def _rotula_escala(r: dict[str, Any]) -> dict[str, Any]:
    r["DS_DIA_SEMANA"] = DIAS_SEMANA.get(r.get("TP_DIA_SEMANA"), "?")
    r["DS_DIA_CURTO"] = DIAS_SEMANA_CURTO.get(r.get("TP_DIA_SEMANA"), "?")
    r["DS_TIPO"] = TP_ESCALA.get(r.get("TP_ESCALA"), r.get("TP_ESCALA"))
    return r


# ── Nível 1: escalas ───────────────────────────────────────────────────────

SQL_ESCALAS = """
WITH AG AS (
    SELECT A.CD_ESCALA_CENTRAL,
           COUNT(*)                       QT_DIAS,
           MIN(A.DT_AGENDA)               DT_PRIMEIRO,
           MAX(A.DT_AGENDA)               DT_ULTIMO
      FROM DBAMV.AGENDA_CENTRAL A
     WHERE A.DT_AGENDA >= TRUNC(SYSDATE)
       AND A.SN_ATIVO = 'S'
       AND A.CD_ESCALA_CENTRAL IS NOT NULL
     GROUP BY A.CD_ESCALA_CENTRAL
), SL AS (
    SELECT A.CD_ESCALA_CENTRAL,
           COUNT(*)                                                          QT_SLOT,
           SUM(CASE WHEN NVL(I.SN_BLOQUEADO,'N') = 'S' THEN 1 ELSE 0 END)    QT_BLOQ,
           SUM(CASE WHEN I.NM_PACIENTE IS NOT NULL THEN 1 ELSE 0 END)        QT_OCUP,
           SUM(CASE WHEN I.NM_PACIENTE IS NULL
                     AND NVL(I.SN_BLOQUEADO,'N') = 'N' THEN 1 ELSE 0 END)    QT_LIVRE
      FROM DBAMV.AGENDA_CENTRAL A
      JOIN DBAMV.IT_AGENDA_CENTRAL I ON I.CD_AGENDA_CENTRAL = A.CD_AGENDA_CENTRAL
     WHERE A.DT_AGENDA >= TRUNC(SYSDATE)
       AND A.SN_ATIVO = 'S'
       AND A.CD_ESCALA_CENTRAL IS NOT NULL
     GROUP BY A.CD_ESCALA_CENTRAL
)
SELECT E.CD_ESCALA_CENTRAL, E.TP_ESCALA, E.TP_DIA_SEMANA, E.SN_ATIVO,
       TO_CHAR(E.HR_INICIO,'HH24:MI') HR_INICIO,
       TO_CHAR(E.HR_FIM,'HH24:MI')    HR_FIM,
       E.CD_PRESTADOR, P.NM_PRESTADOR,
       E.CD_SETOR, S.NM_SETOR,
       E.CD_RECURSO_CENTRAL, RC.DS_RECURSO_CENTRAL,
       E.QT_ATENDIMENTO, E.QT_ENCAIXE, E.QT_HORARIO, E.DS_CONSULTORIO,
       NVL(AG.QT_DIAS,0) QT_DIAS,
       TO_CHAR(AG.DT_PRIMEIRO,'DD/MM/YYYY') DT_PRIMEIRO,
       TO_CHAR(AG.DT_ULTIMO,'DD/MM/YYYY')   DT_ULTIMO,
       TRUNC(AG.DT_ULTIMO) - TRUNC(SYSDATE) QT_DIAS_COBERTURA,
       NVL(SL.QT_SLOT,0) QT_SLOT, NVL(SL.QT_OCUP,0) QT_OCUP,
       NVL(SL.QT_BLOQ,0) QT_BLOQ, NVL(SL.QT_LIVRE,0) QT_LIVRE
  FROM DBAMV.ESCALA_CENTRAL E
  LEFT JOIN DBAMV.PRESTADOR P        ON P.CD_PRESTADOR = E.CD_PRESTADOR
  LEFT JOIN DBAMV.SETOR S            ON S.CD_SETOR = E.CD_SETOR
  LEFT JOIN DBAMV.RECURSO_CENTRAL RC ON RC.CD_RECURSO_CENTRAL = E.CD_RECURSO_CENTRAL
  LEFT JOIN AG ON AG.CD_ESCALA_CENTRAL = E.CD_ESCALA_CENTRAL
  LEFT JOIN SL ON SL.CD_ESCALA_CENTRAL = E.CD_ESCALA_CENTRAL
 WHERE (:so_ativas = 0 OR NVL(E.SN_ATIVO,'N') = 'S')
   AND (:cd_setor IS NULL OR E.CD_SETOR = :cd_setor)
   AND (:cd_prestador IS NULL OR E.CD_PRESTADOR = :cd_prestador)
   AND (:dia_semana IS NULL OR E.TP_DIA_SEMANA = :dia_semana)
   AND (:tp_escala IS NULL OR E.TP_ESCALA = :tp_escala)
   AND (:busca IS NULL OR UPPER(P.NM_PRESTADOR) LIKE '%'||UPPER(:busca)||'%'
                       OR UPPER(S.NM_SETOR) LIKE '%'||UPPER(:busca)||'%'
                       OR UPPER(RC.DS_RECURSO_CENTRAL) LIKE '%'||UPPER(:busca)||'%'
                       OR TO_CHAR(E.CD_ESCALA_CENTRAL) = :busca)
 ORDER BY E.TP_DIA_SEMANA, E.HR_INICIO, P.NM_PRESTADOR
"""


def escalas(*, so_ativas: bool = True, cd_setor: int | None = None,
            cd_prestador: int | None = None, dia_semana: int | None = None,
            tp_escala: str | None = None, busca: str | None = None) -> list[dict]:
    rows = consulta(SQL_ESCALAS, so_ativas=1 if so_ativas else 0, cd_setor=cd_setor,
                    cd_prestador=cd_prestador, dia_semana=dia_semana,
                    tp_escala=tp_escala, busca=(busca or None))
    return [_rotula_escala(r) for r in rows]


SQL_ESCALA = """
SELECT E.CD_ESCALA_CENTRAL, E.TP_ESCALA, E.TP_DIA_SEMANA, E.SN_ATIVO,
       TO_CHAR(E.HR_INICIO,'HH24:MI') HR_INICIO, TO_CHAR(E.HR_FIM,'HH24:MI') HR_FIM,
       E.CD_PRESTADOR, P.NM_PRESTADOR, E.CD_SETOR, S.NM_SETOR,
       E.CD_RECURSO_CENTRAL, RC.DS_RECURSO_CENTRAL, E.CD_UNIDADE_ATENDIMENTO,
       E.QT_ATENDIMENTO, E.QT_ENCAIXE, E.QT_HORARIO, E.DS_CONSULTORIO,
       E.SN_AGENDA_PUBLICA, E.SN_ATENDE_FERIADO, E.SN_AGENDA_DINAMICA,
       E.QT_DIAS_LIBERACAO, E.CD_MULTI_EMPRESA, E.TP_HORARIO
  FROM DBAMV.ESCALA_CENTRAL E
  LEFT JOIN DBAMV.PRESTADOR P        ON P.CD_PRESTADOR = E.CD_PRESTADOR
  LEFT JOIN DBAMV.SETOR S            ON S.CD_SETOR = E.CD_SETOR
  LEFT JOIN DBAMV.RECURSO_CENTRAL RC ON RC.CD_RECURSO_CENTRAL = E.CD_RECURSO_CENTRAL
 WHERE E.CD_ESCALA_CENTRAL = :cd
"""


def escala(cd: int) -> dict | None:
    r = consulta_um(SQL_ESCALA, cd=cd)
    return _rotula_escala(r) if r else None


def escala_horarios(cd: int) -> list[dict]:
    return consulta("""
        SELECT TO_CHAR(H.HR_HORARIO,'HH24:MI') HR_HORARIO, H.QT_VAGAS,
               H.CD_TIP_MAR, TM.DS_TIP_MAR, H.CD_SER_DIS, SD.DS_SER_DIS
          FROM DBAMV.ESCALA_CENTRAL_HORARIO H
          LEFT JOIN DBAMV.TIP_MAR TM ON TM.CD_TIP_MAR = H.CD_TIP_MAR
          LEFT JOIN DBAMV.SER_DIS SD ON SD.CD_SER_DIS = H.CD_SER_DIS
         WHERE H.CD_ESCALA_CENTRAL = :cd
         ORDER BY H.HR_HORARIO
    """, cd=cd)


def escala_convenios(cd: int) -> list[dict]:
    return consulta("""
        SELECT EC.CD_CONVENIO, C.NM_CONVENIO, EC.QT_ATENDIMENTO
          FROM DBAMV.ESCALA_CENTRAL_CONVENIO EC
          JOIN DBAMV.CONVENIO C ON C.CD_CONVENIO = EC.CD_CONVENIO
         WHERE EC.CD_ESCALA_CENTRAL = :cd
         ORDER BY C.NM_CONVENIO
    """, cd=cd)


def escala_itens(cd: int) -> list[dict]:
    return consulta("""
        SELECT EI.CD_ITEM_AGENDAMENTO, IA.DS_ITEM_AGENDAMENTO, EI.QT_MAX_ITEM_AGENDAMENTO
          FROM DBAMV.ESCALA_CENTRAL_ITEM_AGENDA EI
          JOIN DBAMV.ITEM_AGENDAMENTO IA ON IA.CD_ITEM_AGENDAMENTO = EI.CD_ITEM_AGENDAMENTO
         WHERE EI.CD_ESCALA_CENTRAL = :cd
         ORDER BY IA.DS_ITEM_AGENDAMENTO
    """, cd=cd)


# ── Nível 2: dias gerados da escala ────────────────────────────────────────

SQL_DIAS = """
SELECT A.CD_AGENDA_CENTRAL, A.CD_ESCALA_CENTRAL, A.TP_AGENDA, A.SN_ATIVO,
       TO_CHAR(A.DT_AGENDA,'YYYY-MM-DD') DT_AGENDA_ISO,
       TO_CHAR(A.DT_AGENDA,'DD/MM/YYYY') DT_AGENDA,
       MOD(TRUNC(A.DT_AGENDA) - TO_DATE('04/01/1970','DD/MM/YYYY'), 7) + 1 NR_DIA_SEMANA,
       TO_CHAR(A.HR_INICIO,'HH24:MI') HR_INICIO, TO_CHAR(A.HR_FIM,'HH24:MI') HR_FIM,
       A.CD_PRESTADOR, P.NM_PRESTADOR, A.CD_SETOR, S.NM_SETOR,
       A.QT_ATENDIMENTO, A.QT_ENCAIXES, A.DS_CONSULTORIO,
       (SELECT COUNT(*) FROM DBAMV.IT_AGENDA_CENTRAL I
         WHERE I.CD_AGENDA_CENTRAL = A.CD_AGENDA_CENTRAL)                     QT_SLOT,
       (SELECT COUNT(*) FROM DBAMV.IT_AGENDA_CENTRAL I
         WHERE I.CD_AGENDA_CENTRAL = A.CD_AGENDA_CENTRAL
           AND I.NM_PACIENTE IS NOT NULL)                                     QT_OCUP,
       (SELECT COUNT(*) FROM DBAMV.IT_AGENDA_CENTRAL I
         WHERE I.CD_AGENDA_CENTRAL = A.CD_AGENDA_CENTRAL
           AND NVL(I.SN_BLOQUEADO,'N') = 'S')                                 QT_BLOQ,
       (SELECT COUNT(*) FROM DBAMV.IT_AGENDA_CENTRAL I
         WHERE I.CD_AGENDA_CENTRAL = A.CD_AGENDA_CENTRAL
           AND I.NM_PACIENTE IS NULL AND NVL(I.SN_BLOQUEADO,'N') = 'N')       QT_LIVRE
  FROM DBAMV.AGENDA_CENTRAL A
  LEFT JOIN DBAMV.PRESTADOR P ON P.CD_PRESTADOR = A.CD_PRESTADOR
  LEFT JOIN DBAMV.SETOR S     ON S.CD_SETOR = A.CD_SETOR
 WHERE (:cd_escala IS NULL OR A.CD_ESCALA_CENTRAL = :cd_escala)
   AND (:cd_prestador IS NULL OR A.CD_PRESTADOR = :cd_prestador)
   AND (:cd_setor IS NULL OR A.CD_SETOR = :cd_setor)
   AND A.DT_AGENDA >= TO_DATE(:dt_ini,'YYYY-MM-DD')
   AND A.DT_AGENDA <= TO_DATE(:dt_fim,'YYYY-MM-DD')
 ORDER BY A.DT_AGENDA, A.HR_INICIO
"""


def dias(*, cd_escala: int | None = None, cd_prestador: int | None = None,
         cd_setor: int | None = None, dt_ini: str, dt_fim: str) -> list[dict]:
    rows = consulta(SQL_DIAS, cd_escala=cd_escala, cd_prestador=cd_prestador,
                    cd_setor=cd_setor, dt_ini=dt_ini, dt_fim=dt_fim)
    for r in rows:
        r["DS_TIPO"] = TP_AGENDA.get(r.get("TP_AGENDA"), r.get("TP_AGENDA"))
        r["DS_DIA_CURTO"] = DIAS_SEMANA_CURTO.get(int(r["NR_DIA_SEMANA"]), "?")
    return rows


# ── Nível 3: horários do dia ───────────────────────────────────────────────

SQL_AGENDA = """
SELECT A.CD_AGENDA_CENTRAL, A.CD_ESCALA_CENTRAL, A.TP_AGENDA, A.SN_ATIVO,
       TO_CHAR(A.DT_AGENDA,'DD/MM/YYYY') DT_AGENDA,
       TO_CHAR(A.DT_AGENDA,'YYYY-MM-DD') DT_AGENDA_ISO,
       MOD(TRUNC(A.DT_AGENDA) - TO_DATE('04/01/1970','DD/MM/YYYY'), 7) + 1 NR_DIA_SEMANA,
       TO_CHAR(A.HR_INICIO,'HH24:MI') HR_INICIO, TO_CHAR(A.HR_FIM,'HH24:MI') HR_FIM,
       A.CD_PRESTADOR, P.NM_PRESTADOR, A.CD_SETOR, S.NM_SETOR,
       A.QT_ATENDIMENTO, A.QT_ENCAIXES, A.QT_MARCADOS, A.DS_CONSULTORIO,
       A.CD_UNIDADE_ATENDIMENTO, A.CD_RECURSO_CENTRAL, RC.DS_RECURSO_CENTRAL,
       A.CD_MULTI_EMPRESA, A.SN_PERMITE_ENCAIXE_EXTRA,
       TO_CHAR(A.DT_GERACAO,'DD/MM/YYYY HH24:MI') DT_GERACAO, A.CD_USUARIO
  FROM DBAMV.AGENDA_CENTRAL A
  LEFT JOIN DBAMV.PRESTADOR P        ON P.CD_PRESTADOR = A.CD_PRESTADOR
  LEFT JOIN DBAMV.SETOR S            ON S.CD_SETOR = A.CD_SETOR
  LEFT JOIN DBAMV.RECURSO_CENTRAL RC ON RC.CD_RECURSO_CENTRAL = A.CD_RECURSO_CENTRAL
 WHERE A.CD_AGENDA_CENTRAL = :cd
"""

SQL_SLOTS = """
SELECT I.CD_IT_AGENDA_CENTRAL, I.CD_AGENDA_CENTRAL,
       TO_CHAR(I.HR_AGENDA,'HH24:MI') HORA,
       TO_CHAR(I.HR_FIM,'HH24:MI')    HORA_FIM,
       I.CD_PACIENTE, I.NM_PACIENTE,
       TO_CHAR(I.DT_NASCIMENTO,'DD/MM/YYYY') DT_NASCIMENTO,
       CASE WHEN I.DT_NASCIMENTO IS NOT NULL
            THEN TRUNC(MONTHS_BETWEEN(SYSDATE, I.DT_NASCIMENTO)/12) END IDADE,
       I.TP_SEXO, I.CD_CONVENIO, CV.NM_CONVENIO,
       I.CD_ITEM_AGENDAMENTO, IA.DS_ITEM_AGENDAMENTO,
       I.CD_TIP_MAR, TM.DS_TIP_MAR,
       I.TP_SITUACAO, NVL(I.SN_BLOQUEADO,'N') SN_BLOQUEADO,
       I.CD_TIPO_BLOQUEIO, TB.DS_TIPO_BLOQUEIO,
       NVL(I.SN_ENCAIXE,'N') SN_ENCAIXE, NVL(I.SN_ATENDIDO,'N') SN_ATENDIDO,
       I.CD_ATENDIMENTO, I.TP_PRESENCA_FALTA,
       I.NR_DDD_CELULAR, I.NR_CELULAR, I.NR_FONE,
       I.NR_CARTEIRA, I.CD_SENHA, I.NR_GUIA,
       I.DS_OBSERVACAO, I.CD_USUARIO,
       TO_CHAR(I.DT_GRAVACAO,'DD/MM/YYYY HH24:MI') DT_GRAVACAO
  FROM DBAMV.IT_AGENDA_CENTRAL I
  LEFT JOIN DBAMV.CONVENIO CV              ON CV.CD_CONVENIO = I.CD_CONVENIO
  LEFT JOIN DBAMV.ITEM_AGENDAMENTO IA      ON IA.CD_ITEM_AGENDAMENTO = I.CD_ITEM_AGENDAMENTO
  LEFT JOIN DBAMV.TIP_MAR TM               ON TM.CD_TIP_MAR = I.CD_TIP_MAR
  LEFT JOIN DBAMV.TIPO_BLOQUEIO_HORARIO TB ON TB.CD_TIPO_BLOQUEIO = I.CD_TIPO_BLOQUEIO
 WHERE I.CD_AGENDA_CENTRAL = :cd
 ORDER BY I.HR_AGENDA, I.CD_IT_AGENDA_CENTRAL
"""

# TP_SITUACAO: 'E' em atendimento (gerado por trigger do MV), 'A' atendido,
# 'C' cancelado. NULL = agendado/livre — o que diferencia é ter paciente.
_SITUACAO = {"E": "Em atendimento", "A": "Atendido", "C": "Cancelado"}


def _status_slot(s: dict) -> str:
    if s["SN_BLOQUEADO"] == "S":
        return "bloqueado"
    if not s["NM_PACIENTE"]:
        return "livre"
    if s["TP_PRESENCA_FALTA"] == "F":
        return "falta"
    if s["SN_ATENDIDO"] == "S" or s["TP_SITUACAO"] in ("A", "E"):
        return "atendido"
    return "marcado"


def agenda(cd: int) -> dict | None:
    a = consulta_um(SQL_AGENDA, cd=cd)
    if a:
        a["DS_TIPO"] = TP_AGENDA.get(a.get("TP_AGENDA"), a.get("TP_AGENDA"))
        a["DS_DIA_SEMANA"] = DIAS_SEMANA.get(int(a["NR_DIA_SEMANA"]), "?")
    return a


def slots(cd: int) -> list[dict]:
    out = consulta(SQL_SLOTS, cd=cd)
    for s in out:
        s["STATUS"] = _status_slot(s)
        s["DS_SITUACAO"] = _SITUACAO.get(s.get("TP_SITUACAO"))
        ddd = s.get("NR_DDD_CELULAR")
        cel = s.get("NR_CELULAR") or s.get("NR_FONE")
        s["FONE"] = f"({int(ddd)}) {cel}" if ddd and cel else (cel or None)
    return out


# ── Mapa do dia: recursos × horários ───────────────────────────────────────
# A visão "o que está acontecendo no dia": cada recurso (consultório, sala) com
# os médicos que ocupam sua faixa de horário, o que sobra em branco (recurso
# ocioso), e, à parte, os médicos que atendem sem recurso amarrado.

SQL_MAPA_AGENDAS = """
SELECT A.CD_AGENDA_CENTRAL, A.CD_ESCALA_CENTRAL, A.TP_AGENDA,
       NVL(A.SN_ATIVO,'S') SN_ATIVO,
       A.CD_RECURSO_CENTRAL, RC.DS_RECURSO_CENTRAL,
       TO_CHAR(A.HR_INICIO,'HH24:MI') HR_INICIO,
       TO_CHAR(A.HR_FIM,'HH24:MI')    HR_FIM,
       A.CD_PRESTADOR, P.NM_PRESTADOR, A.CD_SETOR, S.NM_SETOR,
       A.DS_CONSULTORIO, A.QT_ATENDIMENTO, A.QT_ENCAIXES
  FROM DBAMV.AGENDA_CENTRAL A
  LEFT JOIN DBAMV.RECURSO_CENTRAL RC ON RC.CD_RECURSO_CENTRAL = A.CD_RECURSO_CENTRAL
  LEFT JOIN DBAMV.PRESTADOR P        ON P.CD_PRESTADOR = A.CD_PRESTADOR
  LEFT JOIN DBAMV.SETOR S            ON S.CD_SETOR = A.CD_SETOR
 WHERE A.DT_AGENDA = TO_DATE(:dia,'YYYY-MM-DD')
   AND (:cd_setor IS NULL OR A.CD_SETOR = :cd_setor)
 ORDER BY A.HR_INICIO, A.CD_AGENDA_CENTRAL
"""

SQL_MAPA_SLOTS = """
SELECT I.CD_AGENDA_CENTRAL, I.CD_IT_AGENDA_CENTRAL,
       TO_CHAR(I.HR_AGENDA,'HH24:MI') HORA,
       I.NM_PACIENTE, I.CD_PACIENTE, CV.NM_CONVENIO,
       NVL(I.SN_BLOQUEADO,'N') SN_BLOQUEADO, NVL(I.SN_ENCAIXE,'N') SN_ENCAIXE,
       NVL(I.SN_ATENDIDO,'N') SN_ATENDIDO, I.TP_SITUACAO, I.TP_PRESENCA_FALTA
  FROM DBAMV.IT_AGENDA_CENTRAL I
  JOIN DBAMV.AGENDA_CENTRAL A ON A.CD_AGENDA_CENTRAL = I.CD_AGENDA_CENTRAL
  LEFT JOIN DBAMV.CONVENIO CV ON CV.CD_CONVENIO = I.CD_CONVENIO
 WHERE A.DT_AGENDA = TO_DATE(:dia,'YYYY-MM-DD')
   AND (:cd_setor IS NULL OR A.CD_SETOR = :cd_setor)
 ORDER BY I.HR_AGENDA, I.CD_IT_AGENDA_CENTRAL
"""

# Escala ativa daquele dia da semana que não tem agenda gerada para a data:
# é o buraco que o call-center precisa enxergar ("médico abre nesse dia, mas
# não tem agenda para vender"). Escala quinzenal aparece aqui na semana de
# folga — por isso a tela mostra até quando a escala já está gerada.
SQL_MAPA_NAO_GERADO = """
SELECT E.CD_ESCALA_CENTRAL, E.TP_ESCALA,
       TO_CHAR(E.HR_INICIO,'HH24:MI') HR_INICIO,
       TO_CHAR(E.HR_FIM,'HH24:MI')    HR_FIM,
       E.CD_RECURSO_CENTRAL, RC.DS_RECURSO_CENTRAL,
       E.CD_PRESTADOR, P.NM_PRESTADOR, E.CD_SETOR, S.NM_SETOR,
       E.QT_ATENDIMENTO,
       (SELECT TO_CHAR(MAX(A.DT_AGENDA),'DD/MM/YYYY') FROM DBAMV.AGENDA_CENTRAL A
         WHERE A.CD_ESCALA_CENTRAL = E.CD_ESCALA_CENTRAL)        DT_GERADA_ATE,
       (SELECT COUNT(*) FROM DBAMV.AGENDA_CENTRAL A
         WHERE A.CD_ESCALA_CENTRAL = E.CD_ESCALA_CENTRAL
           AND A.DT_AGENDA > TO_DATE(:dia,'YYYY-MM-DD'))         QT_DEPOIS
  FROM DBAMV.ESCALA_CENTRAL E
  LEFT JOIN DBAMV.RECURSO_CENTRAL RC ON RC.CD_RECURSO_CENTRAL = E.CD_RECURSO_CENTRAL
  LEFT JOIN DBAMV.PRESTADOR P        ON P.CD_PRESTADOR = E.CD_PRESTADOR
  LEFT JOIN DBAMV.SETOR S            ON S.CD_SETOR = E.CD_SETOR
 WHERE NVL(E.SN_ATIVO,'N') = 'S'
   AND E.TP_DIA_SEMANA = MOD(TO_DATE(:dia,'YYYY-MM-DD')
                             - TO_DATE('04/01/1970','DD/MM/YYYY'), 7) + 1
   AND (:cd_setor IS NULL OR E.CD_SETOR = :cd_setor)
   AND NOT EXISTS (SELECT 1 FROM DBAMV.AGENDA_CENTRAL A
                    WHERE A.CD_ESCALA_CENTRAL = E.CD_ESCALA_CENTRAL
                      AND A.DT_AGENDA = TO_DATE(:dia,'YYYY-MM-DD'))
 ORDER BY E.HR_INICIO, P.NM_PRESTADOR
"""

SQL_RECURSOS_ATIVOS = """
SELECT RC.CD_RECURSO_CENTRAL, RC.DS_RECURSO_CENTRAL, RC.TP_RECURSO,
       RC.DS_SIGLA_AGENDAMENTO
  FROM DBAMV.RECURSO_CENTRAL RC
 WHERE NVL(RC.SN_ATIVO,'S') = 'S'
 ORDER BY RC.DS_RECURSO_CENTRAL
"""

JANELA_PADRAO = ("07:00", "19:00")  # faixa mínima desenhada na régua do dia
LIMITE_DIA_INTEIRO = 12 * 60      # acima disso a agenda é tratada como "dia inteiro"


def _minutos(hhmm: str | None) -> int | None:
    if not hhmm or ":" not in hhmm:
        return None
    h, m = hhmm.split(":")[:2]
    return int(h) * 60 + int(m)


def _mescla(intervalos: list[tuple[int, int]]) -> int:
    """Minutos cobertos por uma lista de faixas, sem contar sobreposição duas vezes."""
    total, fim_atual = 0, -1
    for ini, fim in sorted(intervalos):
        if fim <= fim_atual:
            continue
        total += fim - max(ini, fim_atual)
        fim_atual = fim
    return total


def mapa_dia(dia: str, cd_setor: int | None = None) -> dict[str, Any]:
    """Tudo o que existe (e o que falta) em um dia, agrupado por recurso."""
    agendas = consulta(SQL_MAPA_AGENDAS, dia=dia, cd_setor=cd_setor)
    itens = consulta(SQL_MAPA_SLOTS, dia=dia, cd_setor=cd_setor)
    nao_gerados = consulta(SQL_MAPA_NAO_GERADO, dia=dia, cd_setor=cd_setor)

    por_agenda: dict[int, list[dict]] = {}
    for s in itens:
        s["STATUS"] = _status_slot(s)
        por_agenda.setdefault(s["CD_AGENDA_CENTRAL"], []).append(s)

    blocos = []
    for a in agendas:
        s = por_agenda.get(a["CD_AGENDA_CENTRAL"], [])
        conta = lambda st: sum(1 for x in s if x["STATUS"] == st)  # noqa: E731
        a["DS_TIPO"] = TP_AGENDA.get(a.get("TP_AGENDA"), a.get("TP_AGENDA"))
        a["QT_SLOT"] = len(s)
        a["QT_BLOQ"] = conta("bloqueado")
        a["QT_LIVRE"] = conta("livre")
        a["QT_OCUP"] = a["QT_SLOT"] - a["QT_BLOQ"] - a["QT_LIVRE"]
        a["MIN_INICIO"] = _minutos(a["HR_INICIO"])
        a["MIN_FIM"] = _minutos(a["HR_FIM"])
        # Agenda sem faixa válida (ou invertida) não entra na régua: vira bloco
        # de largura mínima no início da janela, para não sumir da tela.
        if a["MIN_INICIO"] is None or a["MIN_FIM"] is None or a["MIN_FIM"] <= a["MIN_INICIO"]:
            a["MIN_INICIO"] = a["MIN_INICIO"] or _minutos(JANELA_PADRAO[0])
            a["MIN_FIM"] = a["MIN_INICIO"] + 30
        if a["SN_ATIVO"] != "S":
            a["SITUACAO"] = "cancelada"
        elif a["QT_SLOT"] and a["QT_BLOQ"] == a["QT_SLOT"]:
            a["SITUACAO"] = "bloqueada"
        elif a["QT_OCUP"] > 0:
            a["SITUACAO"] = "com_paciente"
        else:
            a["SITUACAO"] = "sem_paciente"
        a["HORARIOS"] = [{"HORA": x["HORA"], "STATUS": x["STATUS"],
                          "NM_PACIENTE": x["NM_PACIENTE"],
                          "NM_CONVENIO": x["NM_CONVENIO"],
                          "SN_ENCAIXE": x["SN_ENCAIXE"]} for x in s]
        blocos.append(a)

    # Recursos: todos os ativos entram, mesmo sem nada no dia — é justamente o
    # recurso vazio que mostra a capacidade ociosa.
    recursos = {r["CD_RECURSO_CENTRAL"]: dict(r, BLOCOS=[], NAO_GERADOS=[])
                for r in consulta(SQL_RECURSOS_ATIVOS)}
    fora: dict[Any, dict] = {}
    for b in blocos:
        cd = b["CD_RECURSO_CENTRAL"]
        if cd in recursos:
            recursos[cd]["BLOCOS"].append(b)
            continue
        if cd is not None:  # recurso inativo: mantém a linha para não sumir bloco
            recursos[cd] = {"CD_RECURSO_CENTRAL": cd,
                            "DS_RECURSO_CENTRAL": b["DS_RECURSO_CENTRAL"] or f"Recurso {cd}",
                            "INATIVO": True, "BLOCOS": [b], "NAO_GERADOS": []}
            continue
        chave = b["CD_PRESTADOR"] or f"s{b['CD_SETOR']}"
        linha = fora.setdefault(chave, {
            "CD_PRESTADOR": b["CD_PRESTADOR"],
            "NM_PRESTADOR": b["NM_PRESTADOR"] or b["NM_SETOR"] or "Sem médico",
            "NM_SETOR": b["NM_SETOR"], "BLOCOS": [], "NAO_GERADOS": []})
        linha["BLOCOS"].append(b)

    for e in nao_gerados:
        e["MIN_INICIO"] = _minutos(e["HR_INICIO"])
        e["MIN_FIM"] = _minutos(e["HR_FIM"])
        if e["MIN_INICIO"] is None or e["MIN_FIM"] is None or e["MIN_FIM"] <= e["MIN_INICIO"]:
            e["MIN_INICIO"] = e["MIN_INICIO"] or _minutos(JANELA_PADRAO[0])
            e["MIN_FIM"] = e["MIN_INICIO"] + 30
        cd = e["CD_RECURSO_CENTRAL"]
        if cd in recursos:
            recursos[cd]["NAO_GERADOS"].append(e)
        elif cd is None:
            chave = e["CD_PRESTADOR"] or f"s{e['CD_SETOR']}"
            linha = fora.setdefault(chave, {
                "CD_PRESTADOR": e["CD_PRESTADOR"],
                "NM_PRESTADOR": e["NM_PRESTADOR"] or e["NM_SETOR"] or "Sem médico",
                "NM_SETOR": e["NM_SETOR"], "BLOCOS": [], "NAO_GERADOS": []})
            linha["NAO_GERADOS"].append(e)

    # Janela do dia: a faixa padrão, esticada pelo que houver antes/depois.
    # Agenda de dia inteiro (00:00–23:59, típica de sala de exame) fica de fora
    # da conta — senão ela sozinha estica a régua para 24h e espreme o resto.
    ini_j, fim_j = _minutos(JANELA_PADRAO[0]), _minutos(JANELA_PADRAO[1])
    for x in blocos + nao_gerados:
        if x["MIN_FIM"] - x["MIN_INICIO"] > LIMITE_DIA_INTEIRO:
            continue
        ini_j = min(ini_j, x["MIN_INICIO"] // 60 * 60)
        fim_j = max(fim_j, -(-x["MIN_FIM"] // 60) * 60)
    for x in blocos + nao_gerados:  # o que transborda é recortado na régua
        x["DIA_INTEIRO"] = x["MIN_INICIO"] < ini_j and x["MIN_FIM"] > fim_j
        x["MIN_INICIO"] = min(max(x["MIN_INICIO"], ini_j), fim_j)
        x["MIN_FIM"] = max(min(x["MIN_FIM"], fim_j), x["MIN_INICIO"] + 10)

    linhas_rec = sorted(recursos.values(), key=lambda r: (not r["BLOCOS"],
                                                          r["DS_RECURSO_CENTRAL"] or ""))
    linhas_fora = sorted(fora.values(), key=lambda r: r["NM_PRESTADOR"] or "")
    for linha in linhas_rec + linhas_fora:
        ativos = [b for b in linha["BLOCOS"] if b["SN_ATIVO"] == "S"]
        linha["QT_OCUP"] = sum(b["QT_OCUP"] for b in ativos)
        linha["QT_LIVRE"] = sum(b["QT_LIVRE"] for b in ativos)
        linha["QT_BLOQ"] = sum(b["QT_BLOQ"] for b in ativos)
        linha["MIN_AGENDA"] = _mescla([(b["MIN_INICIO"], b["MIN_FIM"]) for b in ativos])
        linha["MIN_VAGO"] = max(0, (fim_j - ini_j) - linha["MIN_AGENDA"])

    ativos = [b for b in blocos if b["SN_ATIVO"] == "S"]
    resumo = {
        "QT_AGENDAS": len(ativos),
        "QT_CANCELADAS": len(blocos) - len(ativos),
        "QT_OCUP": sum(b["QT_OCUP"] for b in ativos),
        "QT_LIVRE": sum(b["QT_LIVRE"] for b in ativos),
        "QT_BLOQ": sum(b["QT_BLOQ"] for b in ativos),
        "QT_SLOT": sum(b["QT_SLOT"] for b in ativos),
        "QT_SEM_PACIENTE": sum(1 for b in ativos if b["SITUACAO"] == "sem_paciente"),
        "QT_NAO_GERADO": len(nao_gerados),
        "QT_MEDICOS": len({b["CD_PRESTADOR"] for b in ativos if b["CD_PRESTADOR"]}),
        "QT_RECURSOS": len(linhas_rec),
        "QT_RECURSOS_USADOS": sum(1 for r in linhas_rec
                                  if any(b["SN_ATIVO"] == "S" for b in r["BLOCOS"])),
        "QT_FORA_RECURSO": len(linhas_fora),
        "HORAS_AGENDA": round(sum(r["MIN_AGENDA"] for r in linhas_rec) / 60, 1),
        "HORAS_VAGAS": round(sum(r["MIN_VAGO"] for r in linhas_rec) / 60, 1),
    }

    d = dt.date.fromisoformat(dia)
    return {
        "DIA": dia,
        "DT_AGENDA": d.strftime("%d/%m/%Y"),
        "DS_DIA_SEMANA": DIAS_SEMANA.get(d.isoweekday() % 7 + 1, "?"),
        "MIN_JANELA": ini_j, "MAX_JANELA": fim_j,
        "RECURSOS": linhas_rec, "FORA_RECURSO": linhas_fora,
        "NAO_GERADOS": nao_gerados, "RESUMO": resumo,
    }


SQL_MAPA_FAIXA = """
WITH SL AS (
    SELECT A.DT_AGENDA,
           COUNT(*)                                                        QT_SLOT,
           SUM(CASE WHEN NVL(I.SN_BLOQUEADO,'N') = 'S' THEN 1 ELSE 0 END)  QT_BLOQ,
           SUM(CASE WHEN I.NM_PACIENTE IS NOT NULL
                     AND NVL(I.SN_BLOQUEADO,'N') = 'N' THEN 1 ELSE 0 END)  QT_OCUP
      FROM DBAMV.AGENDA_CENTRAL A
      JOIN DBAMV.IT_AGENDA_CENTRAL I ON I.CD_AGENDA_CENTRAL = A.CD_AGENDA_CENTRAL
     WHERE A.DT_AGENDA BETWEEN TO_DATE(:ini,'YYYY-MM-DD') AND TO_DATE(:fim,'YYYY-MM-DD')
       AND NVL(A.SN_ATIVO,'S') = 'S'
       AND (:cd_setor IS NULL OR A.CD_SETOR = :cd_setor)
     GROUP BY A.DT_AGENDA
), AG AS (
    SELECT A.DT_AGENDA, COUNT(*) QT_AGENDAS,
           COUNT(DISTINCT A.CD_PRESTADOR) QT_MEDICOS,
           COUNT(DISTINCT A.CD_RECURSO_CENTRAL) QT_RECURSOS
      FROM DBAMV.AGENDA_CENTRAL A
     WHERE A.DT_AGENDA BETWEEN TO_DATE(:ini,'YYYY-MM-DD') AND TO_DATE(:fim,'YYYY-MM-DD')
       AND NVL(A.SN_ATIVO,'S') = 'S'
       AND (:cd_setor IS NULL OR A.CD_SETOR = :cd_setor)
     GROUP BY A.DT_AGENDA
)
SELECT TO_CHAR(AG.DT_AGENDA,'YYYY-MM-DD') DIA,
       MOD(TRUNC(AG.DT_AGENDA) - TO_DATE('04/01/1970','DD/MM/YYYY'), 7) + 1 NR_DIA_SEMANA,
       AG.QT_AGENDAS, AG.QT_MEDICOS, AG.QT_RECURSOS,
       NVL(SL.QT_SLOT,0) QT_SLOT, NVL(SL.QT_OCUP,0) QT_OCUP, NVL(SL.QT_BLOQ,0) QT_BLOQ,
       NVL(SL.QT_SLOT,0) - NVL(SL.QT_OCUP,0) - NVL(SL.QT_BLOQ,0) QT_LIVRE
  FROM AG LEFT JOIN SL ON SL.DT_AGENDA = AG.DT_AGENDA
 ORDER BY AG.DT_AGENDA
"""


def mapa_faixa(dt_ini: str, dt_fim: str, cd_setor: int | None = None) -> list[dict]:
    """Uma linha por dia do período — a régua de dias do topo do mapa."""
    por_dia = {r["DIA"]: r for r in consulta(SQL_MAPA_FAIXA, ini=dt_ini, fim=dt_fim,
                                             cd_setor=cd_setor)}
    d, fim = dt.date.fromisoformat(dt_ini), dt.date.fromisoformat(dt_fim)
    out = []
    while d <= fim:
        iso = d.isoformat()
        nr = d.isoweekday() % 7 + 1
        r = por_dia.get(iso) or {"DIA": iso, "NR_DIA_SEMANA": nr, "QT_AGENDAS": 0,
                                 "QT_MEDICOS": 0, "QT_RECURSOS": 0, "QT_SLOT": 0,
                                 "QT_OCUP": 0, "QT_BLOQ": 0, "QT_LIVRE": 0}
        r["DS_DIA_CURTO"] = DIAS_SEMANA_CURTO.get(int(r["NR_DIA_SEMANA"]), "?")
        r["DS_DATA"] = d.strftime("%d/%m")
        out.append(r)
        d += dt.timedelta(days=1)
    return out

# ── Paciente ───────────────────────────────────────────────────────────────

def busca_paciente(termo: str, limite: int = 30) -> list[dict]:
    termo = (termo or "").strip()
    if len(termo) < 3 and not termo.isdigit():
        return []
    return consulta("""
        SELECT * FROM (
            SELECT P.CD_PACIENTE, P.NM_PACIENTE, P.NM_MAE, P.TP_SEXO, P.NR_CPF,
                   TO_CHAR(P.DT_NASCIMENTO,'DD/MM/YYYY') DT_NASCIMENTO,
                   P.DT_NASCIMENTO DT_NASC_RAW,
                   P.NR_DDD_CELULAR, P.NR_CELULAR, P.NR_FONE
              FROM DBAMV.PACIENTE P
             WHERE (UPPER(P.NM_PACIENTE) LIKE '%'||UPPER(:termo)||'%'
                    OR TO_CHAR(P.CD_PACIENTE) = :termo
                    OR REPLACE(REPLACE(P.NR_CPF,'.',''),'-','') = :termo)
             ORDER BY P.NM_PACIENTE
        ) WHERE ROWNUM <= :lim
    """, termo=termo, lim=limite)


def agendamentos_paciente(cd_paciente: int | None = None, nome: str | None = None,
                          dias_passado: int = 180) -> list[dict]:
    return consulta("""
        SELECT I.CD_IT_AGENDA_CENTRAL, I.CD_AGENDA_CENTRAL,
               TO_CHAR(A.DT_AGENDA,'DD/MM/YYYY') DT_AGENDA,
               TO_CHAR(A.DT_AGENDA,'YYYY-MM-DD') DT_AGENDA_ISO,
               TO_CHAR(I.HR_AGENDA,'HH24:MI') HORA,
               I.CD_PACIENTE, I.NM_PACIENTE,
               A.CD_PRESTADOR, P.NM_PRESTADOR, A.CD_SETOR, S.NM_SETOR,
               A.CD_ESCALA_CENTRAL,
               CV.NM_CONVENIO, IA.DS_ITEM_AGENDAMENTO,
               I.TP_SITUACAO, NVL(I.SN_ATENDIDO,'N') SN_ATENDIDO,
               NVL(I.SN_BLOQUEADO,'N') SN_BLOQUEADO, I.TP_PRESENCA_FALTA,
               I.CD_ATENDIMENTO
          FROM DBAMV.IT_AGENDA_CENTRAL I
          JOIN DBAMV.AGENDA_CENTRAL A   ON A.CD_AGENDA_CENTRAL = I.CD_AGENDA_CENTRAL
          LEFT JOIN DBAMV.PRESTADOR P   ON P.CD_PRESTADOR = A.CD_PRESTADOR
          LEFT JOIN DBAMV.SETOR S       ON S.CD_SETOR = A.CD_SETOR
          LEFT JOIN DBAMV.CONVENIO CV   ON CV.CD_CONVENIO = I.CD_CONVENIO
          LEFT JOIN DBAMV.ITEM_AGENDAMENTO IA ON IA.CD_ITEM_AGENDAMENTO = I.CD_ITEM_AGENDAMENTO
         WHERE (:cd IS NOT NULL AND I.CD_PACIENTE = :cd
                OR :nome IS NOT NULL AND UPPER(I.NM_PACIENTE) LIKE '%'||UPPER(:nome)||'%')
           AND A.DT_AGENDA >= TRUNC(SYSDATE) - :dias
         ORDER BY A.DT_AGENDA DESC, I.HR_AGENDA
    """, cd=cd_paciente, nome=nome, dias=dias_passado)


# ── Listas de apoio ────────────────────────────────────────────────────────

def lookups() -> dict[str, list[dict]]:
    return {
        "setores": consulta("""
            SELECT S.CD_SETOR, S.NM_SETOR FROM DBAMV.SETOR S
             WHERE S.CD_SETOR IN (SELECT DISTINCT CD_SETOR FROM DBAMV.ESCALA_CENTRAL)
             ORDER BY S.NM_SETOR"""),
        "prestadores": consulta("""
            SELECT P.CD_PRESTADOR, P.NM_PRESTADOR FROM DBAMV.PRESTADOR P
             WHERE P.CD_PRESTADOR IN (SELECT DISTINCT CD_PRESTADOR FROM DBAMV.ESCALA_CENTRAL
                                       WHERE CD_PRESTADOR IS NOT NULL)
             ORDER BY P.NM_PRESTADOR"""),
        "convenios": consulta("""
            SELECT CD_CONVENIO, NM_CONVENIO FROM DBAMV.CONVENIO
             WHERE NVL(SN_ATIVO,'S') = 'S' ORDER BY NM_CONVENIO"""),
        "tipos_bloqueio": consulta("""
            SELECT CD_TIPO_BLOQUEIO, DS_TIPO_BLOQUEIO, SN_PADRAO, SN_IRREVERSIVEL
              FROM DBAMV.TIPO_BLOQUEIO_HORARIO ORDER BY DS_TIPO_BLOQUEIO"""),
        "motivos_cancelamento": consulta("""
            SELECT CD_MOT_CANC, DS_MOT_CANC FROM DBAMV.MOT_CANC ORDER BY DS_MOT_CANC"""),
        "tipos_marcacao": consulta("""
            SELECT CD_TIP_MAR, DS_TIP_MAR FROM DBAMV.TIP_MAR ORDER BY DS_TIP_MAR"""),
        "dias_semana": [{"TP_DIA_SEMANA": k, "DS_DIA": v} for k, v in DIAS_SEMANA.items()],
        "tipos_escala": [{"TP_ESCALA": k, "DS_TIPO": v} for k, v in TP_ESCALA.items()],
    }


def prestadores_busca(termo: str, limite: int = 30) -> list[dict]:
    """Busca por nome ou código do prestador.

    PRESTADOR não tem SN_ATIVO (só ESCALA_CENTRAL, AGENDA_CENTRAL e RECURSO_CENTRAL
    têm); quem marca o prestador ativo é TP_SITUACAO = 'A'.
    """
    return consulta("""
        SELECT * FROM (
            SELECT CD_PRESTADOR, NM_PRESTADOR FROM DBAMV.PRESTADOR
             WHERE NVL(TP_SITUACAO,'A') = 'A'
               AND (UPPER(NM_PRESTADOR) LIKE '%'||UPPER(:t)||'%'
                    OR TO_CHAR(CD_PRESTADOR) = :t)
             ORDER BY NM_PRESTADOR
        ) WHERE ROWNUM <= :lim
    """, t=(termo or ""), lim=limite)


def itens_agendamento(termo: str = "", limite: int = 40) -> list[dict]:
    return consulta("""
        SELECT * FROM (
            SELECT CD_ITEM_AGENDAMENTO, DS_ITEM_AGENDAMENTO FROM DBAMV.ITEM_AGENDAMENTO
             WHERE NVL(SN_ATIVO,'S') = 'S'
               AND (:t IS NULL OR UPPER(DS_ITEM_AGENDAMENTO) LIKE '%'||UPPER(:t)||'%')
             ORDER BY DS_ITEM_AGENDAMENTO
        ) WHERE ROWNUM <= :lim
    """, t=(termo or None), lim=limite)


def historico_agenda(cd_agenda: int, limite: int = 200) -> list[dict]:
    return consulta("""
        SELECT * FROM (
            SELECT L.CD_LOG_OPERA_AGENDA, L.TP_OPERACAO,
                   TO_CHAR(L.DT_OPERA_AGENDA,'DD/MM/YYYY HH24:MI') DT_OPERACAO,
                   L.CD_USUARIO, L.DS_MOTIVO, L.NM_PACIENTE, L.CD_PACIENTE,
                   L.CD_IT_AGENDA_CENTRAL, TO_CHAR(L.HR_AGENDA,'HH24:MI') HORA,
                   TB.DS_TIPO_BLOQUEIO, MC.DS_MOT_CANC, L.DS_TELA
              FROM DBAMV.LOG_OPERA_AGENDA_CENTRAL L
              LEFT JOIN DBAMV.TIPO_BLOQUEIO_HORARIO TB ON TB.CD_TIPO_BLOQUEIO = L.CD_TIPO_BLOQUEIO
              LEFT JOIN DBAMV.MOT_CANC MC ON MC.CD_MOT_CANC = L.CD_MOT_CANC
             WHERE L.CD_AGENDA_CENTRAL = :cd
             ORDER BY L.CD_LOG_OPERA_AGENDA DESC
        ) WHERE ROWNUM <= :lim
    """, cd=cd_agenda, lim=limite)


# Códigos de operação do log do MV (os confirmados nos dados da base).
OPERACOES_LOG = {
    "A": "Agendamento", "CP": "Cancelamento do paciente", "C": "Cancelamento",
    "B": "Bloqueio", "D": "Desbloqueio", "T": "Transferência", "E": "Exclusão",
    "H": "Histórico/desmarcação", "AB": "Abertura", "R": "Reagendamento",
    "RP": "Reagendamento do paciente", "CF": "Confirmação", "RF": "Reagend. por falta",
    "AA": "Alteração",
}
