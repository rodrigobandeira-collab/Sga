"""Relatórios do mapa cirúrgico (portal de relatórios), lidos do MV.

SOMENTE LEITURA. Cada relatório devolve o mesmo formato, para a tela e a
exportação serem uma só:

    {"titulo", "descricao", "resumo": [(rótulo, valor)], "colunas": [...],
     "linhas": [[...]], "alinhar": {índice_coluna: "num"}}

O horário e a sala de cada cirurgia vêm da agenda (AGE_CIR) quando ela existe
— é o que a transferência do MV muda (ver mv_cirurgia_mapa.avisos).
"""
from datetime import timedelta

from app.utils import mv_cirurgia_mapa as mapa

RELATORIOS = [
    ("ocupacao", "Ocupação e ociosidade de sala",
     "Horas disponíveis (horário de funcionamento de cada sala cadastrado no MV, menos interdições), "
     "horas agendadas e o que ficou ocioso, por sala. Canceladas e suspensas não ocupam sala."),
    ("cancelamentos", "Cirurgias canceladas",
     "Cancelamentos registrados no período, com motivo e quem cancelou."),
    ("suspensoes", "Cirurgias suspensas",
     "Suspensões registradas no período, com motivo."),
    ("transferencias", "Cirurgias transferidas",
     "Trocas de horário ou sala registradas no MV, com o motivo."),
    ("pontualidade", "Pontualidade e duração",
     "Início real contra o agendado e duração real contra a prevista, nas cirurgias realizadas."),
    ("cirurgioes", "Produtividade por cirurgião",
     "Cirurgias agendadas, realizadas e canceladas por cirurgião, com horas de sala."),
    ("convenios", "Cirurgias por convênio",
     "Quantidade e horas de sala por convênio."),
]
NOMES = {k: n for k, n, _d in RELATORIOS}

_INI = "NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO)"


def _fetch(sql, p):
    return mapa._fetch(sql, p)


def _horas(minutos):
    minutos = int(round(minutos or 0))
    return f"{minutos // 60}h{minutos % 60:02d}"


def _pct(a, b):
    return f"{round(100 * a / b)}%" if b else "—"


def _dt(v, fmt="%d/%m/%Y %H:%M"):
    return v.strftime(fmt) if v else ""


def _filtro_centro(centro, p, alias="a"):
    if centro:
        p["cen"] = int(centro)
        return f" AND {alias}.CD_CEN_CIR = :cen"
    return ""


# ---------------------------------------------------------------------------
def ocupacao(de, ate, centro=None, ocultas=()):
    salas = [s for s in mapa.salas(centro) if int(s["COD"]) not in ocultas]
    func = mapa.funcionamento(de, ate)
    interd = mapa.interdicoes(de, ate)
    linhas_av = mapa.avisos(de, ate, centro=centro, situacoes=("G", "P", "R"))
    linhas, tot = [], {"disp": 0, "ag": 0, "real": 0, "n": 0}
    for s in salas:
        cod = int(s["COD"])
        disp = ag = 0
        n = 0
        d = de
        while d <= ate:
            bloq = mapa.bloqueios_do_dia(d, [cod], func, interd)[cod]
            # Minutos abertos = 24h menos a união das faixas bloqueadas.
            faixas = sorted((a, b) for a, b, _m in bloq)
            fechado = mapa._uniao(faixas, 24 * 60)
            disp += 24 * 60 - fechado
            ocup = sorted((mapa._minuto(r["HORA"]), mapa._minuto(r["HORA"]) + r["MINUTOS"])
                          for r in linhas_av
                          if r["DIA"] == d and r.get("SALA") is not None and int(r["SALA"]) == cod
                          and not r["SEM_HORA"] and r["SITUACAO"] != "P")
            ag += mapa._uniao(ocup, 24 * 60)
            n += len(ocup)
            d += timedelta(days=1)
        linhas.append([s["NOME"], n, _horas(disp), _horas(ag), _pct(ag, disp), _horas(max(0, disp - ag)),
                       _pct(max(0, disp - ag), disp)])
        tot["disp"] += disp; tot["ag"] += ag; tot["n"] += n
    linhas.sort(key=lambda l: l[0])
    return {
        "colunas": ["Sala", "Cirurgias", "Horas disponíveis", "Horas agendadas", "Ocupação",
                    "Horas ociosas", "Ociosidade"],
        "linhas": linhas, "alinhar": {1: "num", 2: "num", 3: "num", 4: "num", 5: "num", 6: "num"},
        "resumo": [("Cirurgias", tot["n"]), ("Horas disponíveis", _horas(tot["disp"])),
                   ("Horas agendadas", _horas(tot["ag"])), ("Ocupação", _pct(tot["ag"], tot["disp"])),
                   ("Horas ociosas", _horas(max(0, tot["disp"] - tot["ag"])))],
    }


def cancelamentos(de, ate, centro=None, ocultas=()):
    p = {"de": de, "ate": ate}
    linhas = _fetch(f"""
        SELECT a.CD_AVISO_CIRURGIA COD, a.DT_CANCELAMENTO DT, {_INI} AGENDADA, a.NM_PACIENTE PAC,
               (SELECT MIN(pa.NM_PRESTADOR) FROM DBAMV.PRESTADOR_AVISO pa
                 WHERE pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA AND pa.CD_ATI_MED = '01') CIR,
               m.DS_MOT_CANC MOTIVO, m.TP_MOT_CANC TIPO, a.DS_MOTIVO_CANCELAMENTO DS, a.CD_USUARIO_CANCEL USU
          FROM DBAMV.AVISO_CIRURGIA a
          LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
          LEFT JOIN DBAMV.MOT_CANC m ON m.CD_MOT_CANC = a.CD_MOT_CANC
         WHERE a.TP_SITUACAO = 'C' AND a.DT_CANCELAMENTO >= :de AND a.DT_CANCELAMENTO < :ate + 1
               {_filtro_centro(centro, p)}
         ORDER BY a.DT_CANCELAMENTO DESC""", p)
    tipos = {"P": "Paciente", "A": "Hospital", "M": "Equipe médica"}
    por_motivo = {}
    for r in linhas:
        por_motivo[r["MOTIVO"] or "Sem motivo"] = por_motivo.get(r["MOTIVO"] or "Sem motivo", 0) + 1
    top = sorted(por_motivo.items(), key=lambda x: -x[1])[:4]
    return {
        "colunas": ["Cancelada em", "Era para", "Aviso", "Paciente", "Cirurgião", "Motivo", "Origem",
                    "Descrição", "Usuário"],
        "linhas": [[_dt(r["DT"]), _dt(r["AGENDADA"]), r["COD"], r["PAC"], r["CIR"] or "", r["MOTIVO"] or "",
                    tipos.get(r["TIPO"], ""), r["DS"] or "", r["USU"] or ""] for r in linhas],
        "alinhar": {2: "num"},
        "resumo": [("Cancelamentos", len(linhas))] + [(m, q) for m, q in top],
    }


def suspensoes(de, ate, centro=None, ocultas=()):
    p = {"de": de, "ate": ate}
    linhas = _fetch(f"""
        SELECT a.CD_AVISO_CIRURGIA COD, a.DT_HR_SUSPENSAO DT, a.DT_AGENDAMENTO AGENDADA, a.NM_PACIENTE PAC,
               (SELECT MIN(pa.NM_PRESTADOR) FROM DBAMV.PRESTADOR_AVISO pa
                 WHERE pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA AND pa.CD_ATI_MED = '01') CIR,
               m.DS_MOTIVO_SUSPENSAO MOTIVO, a.DS_OBS_MOTIVO_SUSPENSAO DS, a.CD_USUARIO_SUSPENSAO USU,
               a.TP_SITUACAO SIT
          FROM DBAMV.AVISO_CIRURGIA a
          LEFT JOIN DBAMV.MOTIVO_SUSPENSAO m ON m.CD_MOTIVO_SUSPENSAO = a.CD_MOTIVO_SUSPENSAO
         WHERE a.SN_SUSPENSAO = 'S' AND a.DT_HR_SUSPENSAO >= :de AND a.DT_HR_SUSPENSAO < :ate + 1
               {_filtro_centro(centro, p)}
         ORDER BY a.DT_HR_SUSPENSAO DESC""", p)
    por_motivo = {}
    for r in linhas:
        por_motivo[r["MOTIVO"] or "Sem motivo"] = por_motivo.get(r["MOTIVO"] or "Sem motivo", 0) + 1
    top = sorted(por_motivo.items(), key=lambda x: -x[1])[:4]
    return {
        "colunas": ["Suspensa em", "Era para", "Aviso", "Paciente", "Cirurgião", "Motivo", "Justificativa",
                    "Usuário", "Situação hoje"],
        "linhas": [[_dt(r["DT"]), _dt(r["AGENDADA"]), r["COD"], r["PAC"], r["CIR"] or "", r["MOTIVO"] or "",
                    r["DS"] or "", r["USU"] or "",
                    "Cancelada" if r["SIT"] == "C" else "Aguardando reagendamento"] for r in linhas],
        "alinhar": {2: "num"},
        "resumo": [("Suspensões", len(linhas))] + [(m, q) for m, q in top],
    }


def transferencias(de, ate, centro=None, ocultas=()):
    p = {"de": de, "ate": ate}
    linhas = _fetch(f"""
        SELECT t.CD_AVISO_CIRURGIA COD, t.DT_TRANSFERENCIA DT, t.DT_ANTERIOR_AGENDAMENTO ANTES,
               sa.DS_SAL_CIR SALA_ANTES, g.DT_INICIO_AGE_CIR AGORA, sg.DS_SAL_CIR SALA_AGORA,
               a.NM_PACIENTE PAC, m.DS_MOT_TRANSFERENCIA MOTIVO, t.NM_USUARIO USU
          FROM DBAMV.TRANSFERENCIA_CIRURGIA t
          JOIN DBAMV.AVISO_CIRURGIA a ON a.CD_AVISO_CIRURGIA = t.CD_AVISO_CIRURGIA
          LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
          LEFT JOIN DBAMV.SAL_CIR sa ON sa.CD_SAL_CIR = t.CD_SALA_ANTERIOR
          LEFT JOIN DBAMV.SAL_CIR sg ON sg.CD_SAL_CIR = g.CD_SAL_CIR
          LEFT JOIN DBAMV.MOT_TRANSFERENCIA m ON m.CD_MOT_TRANSFERENCIA = t.CD_MOT_TRANSFERENCIA
         WHERE t.DT_TRANSFERENCIA >= :de AND t.DT_TRANSFERENCIA < :ate + 1 {_filtro_centro(centro, p)}
         ORDER BY t.DT_TRANSFERENCIA DESC""", p)
    por_motivo = {}
    for r in linhas:
        por_motivo[r["MOTIVO"] or "Sem motivo"] = por_motivo.get(r["MOTIVO"] or "Sem motivo", 0) + 1
    top = sorted(por_motivo.items(), key=lambda x: -x[1])[:4]
    return {
        "colunas": ["Registrada em", "Aviso", "Paciente", "Antes", "Sala antes", "Agenda hoje", "Sala hoje",
                    "Motivo", "Usuário"],
        "linhas": [[_dt(r["DT"]), r["COD"], r["PAC"], _dt(r["ANTES"]), r["SALA_ANTES"] or "", _dt(r["AGORA"]),
                    r["SALA_AGORA"] or "", r["MOTIVO"] or "", r["USU"] or ""] for r in linhas],
        "alinhar": {1: "num"},
        "resumo": [("Transferências", len(linhas))] + [(m, q) for m, q in top],
    }


def pontualidade(de, ate, centro=None, ocultas=()):
    p = {"de": de, "ate": ate}
    linhas = _fetch(f"""
        SELECT a.CD_AVISO_CIRURGIA COD, g.DT_INICIO_AGE_CIR AG_INI, g.DT_FINAL_AGE_CIR AG_FIM,
               a.DT_INICIO_CIRURGIA R_INI, a.DT_FIM_CIRURGIA R_FIM, s.DS_SAL_CIR SALA, g.CD_SAL_CIR SALA_COD,
               a.NM_PACIENTE PAC,
               (SELECT MIN(pa.NM_PRESTADOR) FROM DBAMV.PRESTADOR_AVISO pa
                 WHERE pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA AND pa.CD_ATI_MED = '01') CIR
          FROM DBAMV.AVISO_CIRURGIA a
          JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
          LEFT JOIN DBAMV.SAL_CIR s ON s.CD_SAL_CIR = g.CD_SAL_CIR
         WHERE a.TP_SITUACAO = 'R' AND a.DT_INICIO_CIRURGIA IS NOT NULL
           AND g.DT_INICIO_AGE_CIR >= :de AND g.DT_INICIO_AGE_CIR < :ate + 1 {_filtro_centro(centro, p)}
         ORDER BY g.DT_INICIO_AGE_CIR""", p)
    linhas = [r for r in linhas if r["SALA_COD"] is None or int(r["SALA_COD"]) not in ocultas]
    out, atrasos, no_horario, difs = [], [], 0, []
    for r in linhas:
        atraso = round((r["R_INI"] - r["AG_INI"]).total_seconds() / 60)
        prev = round((r["AG_FIM"] - r["AG_INI"]).total_seconds() / 60) + 1 if r["AG_FIM"] else None
        real = round((r["R_FIM"] - r["R_INI"]).total_seconds() / 60) if r["R_FIM"] else None
        atrasos.append(atraso)
        if atraso <= 15:
            no_horario += 1
        if prev and real is not None:
            difs.append(real - prev)
        out.append([_dt(r["AG_INI"]), r["SALA"] or "", r["PAC"], r["CIR"] or "", _dt(r["R_INI"], "%H:%M"),
                    f"{atraso:+d} min", _horas(prev) if prev else "", _horas(real) if real is not None else "",
                    f"{(real - prev):+d} min" if prev and real is not None else ""])
    n = len(linhas)
    return {
        "colunas": ["Agendada", "Sala", "Paciente", "Cirurgião", "Início real", "Atraso", "Duração prevista",
                    "Duração real", "Diferença"],
        "linhas": out, "alinhar": {4: "num", 5: "num", 6: "num", 7: "num", 8: "num"},
        "resumo": [("Cirurgias realizadas", n),
                   ("Começaram até 15 min do horário", _pct(no_horario, n)),
                   ("Atraso médio", f"{round(sum(atrasos) / n)} min" if n else "—"),
                   ("Duração real − prevista (média)", f"{round(sum(difs) / len(difs)):+d} min" if difs else "—")],
    }


def cirurgioes(de, ate, centro=None, ocultas=()):
    lin = [r for r in mapa.avisos(de, ate, centro=centro, situacoes=tuple(mapa.SITUACOES))
           if r.get("SALA") is None or int(r["SALA"]) not in ocultas]
    por = {}
    for r in lin:
        k = r.get("CIRURGIAO") or "Sem cirurgião no aviso"
        d = por.setdefault(k, {"crm": r.get("CRM") or "", "tot": 0, "G": 0, "R": 0, "C": 0, "P": 0, "min": 0})
        d["tot"] += 1
        d[r["SITUACAO"]] = d.get(r["SITUACAO"], 0) + 1
        if r["SITUACAO"] != "C":
            d["min"] += r["MINUTOS"]
    linhas = sorted(([k, v["crm"], v["tot"], v["G"], v["R"], v["P"] + v.get("S", 0), v["C"], _pct(v["C"], v["tot"]), _horas(v["min"])]
                     for k, v in por.items()), key=lambda l: -l[2])
    return {
        "colunas": ["Cirurgião", "CRM", "Total", "Agendadas", "Realizadas", "Pendentes/suspensas",
                    "Canceladas", "% canceladas", "Horas de sala"],
        "linhas": linhas, "alinhar": {2: "num", 3: "num", 4: "num", 5: "num", 6: "num", 7: "num", 8: "num"},
        "resumo": [("Cirurgiões", len(linhas)), ("Cirurgias", len(lin)),
                   ("Horas de sala", _horas(sum(v["min"] for v in por.values())))],
    }


def convenios(de, ate, centro=None, ocultas=()):
    lin = [r for r in mapa.avisos(de, ate, centro=centro, situacoes=tuple(mapa.SITUACOES))
           if r.get("SALA") is None or int(r["SALA"]) not in ocultas]
    por = {}
    for r in lin:
        k = r.get("CONVENIO") or "Sem convênio no aviso"
        d = por.setdefault(k, {"tot": 0, "R": 0, "C": 0, "min": 0})
        d["tot"] += 1
        d[r["SITUACAO"]] = d.get(r["SITUACAO"], 0) + 1
        if r["SITUACAO"] != "C":
            d["min"] += r["MINUTOS"]
    total = len(lin)
    linhas = sorted(([k, v["tot"], _pct(v["tot"], total), v["R"], v["C"], _horas(v["min"])]
                     for k, v in por.items()), key=lambda l: -l[1])
    return {
        "colunas": ["Convênio", "Cirurgias", "% do total", "Realizadas", "Canceladas", "Horas de sala"],
        "linhas": linhas, "alinhar": {1: "num", 2: "num", 3: "num", 4: "num", 5: "num"},
        "resumo": [("Convênios", len(linhas)), ("Cirurgias", total)],
    }


FUNCOES = {"ocupacao": ocupacao, "cancelamentos": cancelamentos, "suspensoes": suspensoes,
           "transferencias": transferencias, "pontualidade": pontualidade,
           "cirurgioes": cirurgioes, "convenios": convenios}


def gerar(chave, de, ate, centro=None, ocultas=()):
    r = FUNCOES[chave](de, ate, centro=centro, ocultas=ocultas)
    r["titulo"] = NOMES[chave]
    r["descricao"] = next(d for k, _n, d in RELATORIOS if k == chave)
    return r
