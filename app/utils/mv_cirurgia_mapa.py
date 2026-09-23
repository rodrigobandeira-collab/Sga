"""Mapa cirúrgico — leitura do centro cirúrgico do MV (AVISO_CIRURGIA).

SOMENTE LEITURA. Quem grava aviso é app/utils/mv_aviso_cirurgia.py, atrás do
gate SGC_AVISO_CIRURGIA_MV.

Como o MV guarda a cirurgia agendada, verificado neste banco:

  AVISO_CIRURGIA      um aviso por cirurgia. DT_AGENDAMENTO é o início (data e
                      hora juntas) e VL_TEMPO_PREVISTO é a DURAÇÃO gravada como
                      hora dentro de um DATE — 03:00 quer dizer "três horas",
                      não "três da manhã". Mesmo truque de HR_REALIZACAO nos
                      itens de agendamento.
  SAL_CIR / CEN_CIR   sala e centro cirúrgico. Aqui são 12 salas em 2 centros.
  PRESTADOR_AVISO     a equipe. CD_ATI_MED '01' é o cirurgião e '06' o
                      anestesista.
  CIRURGIA_AVISO      um registro por procedimento do aviso, com o convênio.

TP_SITUACAO não tem check constraint no banco; os significados abaixo saem do
comportamento dos dados (120 dias): 'R' sempre tem DT_REALIZACAO e
DT_INICIO_CIRURGIA, 'C' sempre tem DT_CANCELAMENTO, 'G' e 'P' não têm nenhum
dos dois.
"""
from datetime import date, datetime, timedelta

SITUACOES = {"G": "Agendada", "P": "Pendente", "R": "Realizada", "C": "Cancelada"}
# Eletiva/urgência, como a tela de aviso do MV usa.
NATUREZAS = {"L": "Eletiva", "U": "Urgência", "E": "Emergência"}
# Situações que ocupam sala. Cancelada fica fora por padrão: ela não é bloco.
SITUACOES_PADRAO = ("G", "P", "R")

PASSO_MIN = 15          # granularidade da grade, em minutos
HORA_INICIO_MIN = 6     # a grade nunca começa depois das 06:00…
HORA_FIM_MIN = 19       # …nem termina antes das 19:00, mesmo com o dia vazio
HORA_ENCAIXE = 20       # horário de agenda a partir daqui é tratado como encaixe


def _fetch(sql, params=None):
    try:
        from conexao_mv import fetch_all
        return fetch_all(sql, params or {})
    except Exception as e:
        print(f"[MV_CIRURGIA_MAPA] {str(e).splitlines()[0]}")
        return []


def centros():
    return _fetch("""SELECT CD_CEN_CIR COD, DS_CEN_CIR NOME
                       FROM DBAMV.CEN_CIR ORDER BY DS_CEN_CIR""")


def salas(centro=None):
    onde, p = "1 = 1", {}
    if centro:
        onde, p = "s.CD_CEN_CIR = :cen", {"cen": int(centro)}
    return _fetch(f"""
        SELECT s.CD_SAL_CIR COD, s.DS_SAL_CIR NOME, s.CD_CEN_CIR CENTRO,
               c.DS_CEN_CIR CENTRO_NOME
          FROM DBAMV.SAL_CIR s
          LEFT JOIN DBAMV.CEN_CIR c ON c.CD_CEN_CIR = s.CD_CEN_CIR
         WHERE {onde}
         ORDER BY s.CD_CEN_CIR, s.CD_SAL_CIR
    """, p)


def cirurgioes(de, ate, centro=None, sala=None):
    """Cirurgiões com aviso no período — é a lista do filtro.

    Sai dos avisos do recorte, e não da tabela PRESTADOR: assim escolher o
    centro ou a sala já reduz a lista de médicos, como na Central."""
    onde = ["pa.CD_ATI_MED = '01'", "a.DT_AGENDAMENTO >= :de",
            "a.DT_AGENDAMENTO < :ate + 1"]
    p = {"de": de, "ate": ate}
    if centro:
        onde.append("a.CD_CEN_CIR = :cen")
        p["cen"] = int(centro)
    if sala:
        onde.append("a.CD_SAL_CIR = :sala")
        p["sala"] = int(sala)
    return _fetch(f"""
        SELECT pa.CD_PRESTADOR COD, MAX(pa.NM_PRESTADOR) NOME, COUNT(*) QT
          FROM DBAMV.PRESTADOR_AVISO pa
          JOIN DBAMV.AVISO_CIRURGIA a ON a.CD_AVISO_CIRURGIA = pa.CD_AVISO_CIRURGIA
         WHERE {' AND '.join(onde)}
         GROUP BY pa.CD_PRESTADOR
         ORDER BY 2
    """, p)


def avisos(de, ate, centro=None, sala=None, prestador=None, situacoes=None):
    """Cirurgias agendadas no período, com sala, equipe e procedimentos.

    Os procedimentos e o cirurgião vêm por subconsulta agregada em vez de JOIN:
    um aviso tem vários procedimentos e vários prestadores, e o JOIN direto
    multiplicaria o aviso por equipe × procedimento — o mapa desenharia o mesmo
    bloco três vezes.
    """
    sits = tuple(situacoes or SITUACOES_PADRAO)
    binds_sit = ", ".join(f":s{i}" for i in range(len(sits)))
    onde = ["a.DT_AGENDAMENTO >= :de", "a.DT_AGENDAMENTO < :ate + 1",
            "a.CD_SAL_CIR IS NOT NULL", f"a.TP_SITUACAO IN ({binds_sit})"]
    p = {"de": de, "ate": ate}
    p.update({f"s{i}": v for i, v in enumerate(sits)})
    if centro:
        onde.append("a.CD_CEN_CIR = :cen")
        p["cen"] = int(centro)
    if sala:
        onde.append("a.CD_SAL_CIR = :sala")
        p["sala"] = int(sala)
    if prestador:
        onde.append("""EXISTS (SELECT 1 FROM DBAMV.PRESTADOR_AVISO x
                                WHERE x.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                                  AND x.CD_ATI_MED = '01'
                                  AND x.CD_PRESTADOR = :pres)""")
        p["pres"] = int(prestador)

    linhas = _fetch(f"""
        SELECT a.CD_AVISO_CIRURGIA COD, a.DT_AGENDAMENTO INICIO,
               TO_NUMBER(TO_CHAR(a.VL_TEMPO_PREVISTO, 'HH24')) * 60
                 + TO_NUMBER(TO_CHAR(a.VL_TEMPO_PREVISTO, 'MI')) MINUTOS,
               a.CD_SAL_CIR SALA, s.DS_SAL_CIR SALA_NOME,
               a.CD_CEN_CIR CENTRO, c.DS_CEN_CIR CENTRO_NOME,
               a.TP_SITUACAO SITUACAO, a.TP_NATUREZA NATUREZA,
               a.NM_PACIENTE PACIENTE, a.CD_PACIENTE, a.CD_ATENDIMENTO ATENDIMENTO,
               a.DS_OBS_AVISO OBS,
               (SELECT MIN(pa.NM_PRESTADOR) FROM DBAMV.PRESTADOR_AVISO pa
                 WHERE pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                   AND pa.CD_ATI_MED = '01') CIRURGIAO,
               (SELECT MIN(pa.NM_PRESTADOR) FROM DBAMV.PRESTADOR_AVISO pa
                 WHERE pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                   AND pa.CD_ATI_MED = '06') ANESTESISTA,
               (SELECT LISTAGG(cir.DS_CIRURGIA, ' + ')
                         WITHIN GROUP (ORDER BY cir.DS_CIRURGIA)
                  FROM DBAMV.CIRURGIA_AVISO ca
                  JOIN DBAMV.CIRURGIA cir ON cir.CD_CIRURGIA = ca.CD_CIRURGIA
                 WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) PROCEDIMENTOS,
               -- Horário da agenda cirúrgica (AGE_CIR). Parte dos usuários do MV
               -- marca a hora só na agenda e deixa o aviso à meia-noite; só vale
               -- a do mesmo dia, porque há agenda apontando para outra data.
               (SELECT MIN(g.DT_INICIO_AGE_CIR) FROM DBAMV.AGE_CIR g
                 WHERE g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                   AND TRUNC(g.DT_INICIO_AGE_CIR) = TRUNC(a.DT_AGENDAMENTO)) AGENDA_INICIO,
               (SELECT MIN(cv.NM_CONVENIO)
                  FROM DBAMV.CIRURGIA_AVISO ca
                  JOIN DBAMV.CONVENIO cv ON cv.CD_CONVENIO = ca.CD_CONVENIO
                 WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) CONVENIO
          FROM DBAMV.AVISO_CIRURGIA a
          LEFT JOIN DBAMV.SAL_CIR s ON s.CD_SAL_CIR = a.CD_SAL_CIR
          LEFT JOIN DBAMV.CEN_CIR c ON c.CD_CEN_CIR = a.CD_CEN_CIR
         WHERE {' AND '.join(onde)}
         ORDER BY a.DT_AGENDAMENTO, a.CD_SAL_CIR
    """, p)

    for r in linhas:
        ini = r["INICIO"]
        r["DIA"] = ini.date()
        # Aviso à meia-noite em cheio não tem hora no aviso. Se a agenda
        # cirúrgica tem horário naquele dia, é ele que vale para o mapa.
        # Das 20h em diante esse horário é pouco confiável: em 60 dias a agenda
        # teve 23 horários de 20h a 23h, mas só 3 cirurgias começaram depois
        # das 20h. Parece fila de encaixe, então o bloco ganha esse selo. Entre
        # 18h e 20h é rotina (60 inícios reais no mesmo período).
        meia_noite = ini.hour == 0 and ini.minute == 0
        agenda = r.get("AGENDA_INICIO")
        r["HORA_AGENDA"] = bool(meia_noite and agenda)
        r["ENCAIXE"] = r["HORA_AGENDA"] and agenda.hour >= HORA_ENCAIXE
        if r["HORA_AGENDA"]:
            ini = agenda
        r["HORA"] = ini.strftime("%H:%M")
        r["MINUTOS"] = int(r["MINUTOS"] or 0) or 60
        r["FIM"] = (ini + timedelta(minutes=r["MINUTOS"])).strftime("%H:%M")
        r["SITUACAO_NOME"] = SITUACOES.get(r["SITUACAO"], r["SITUACAO"] or "")
        r["NATUREZA_NOME"] = NATUREZAS.get(r["NATUREZA"], "")
        r["DURACAO"] = duracao(r["MINUTOS"])
        # Meia-noite em cheio não é cirurgia às 00:00: é aviso sem hora marcada.
        # São 621 em 180 dias, e todos caíam na primeira faixa da grade, o que
        # fazia a sala parecer ter 18 cirurgias simultâneas. Só fica "sem hora"
        # o que também não tem agenda no dia.
        r["SEM_HORA"] = meia_noite and not agenda
    return linhas


def montar_grade(linhas, salas_lista):
    """Transforma os avisos em grade desenhável: um dia por vez.

    Duas decisões que a tela depende:

    1. A grade é de 15 minutos porque existe cirurgia de 00:30 e início em :15;
       com passo de 30 min os blocos cairiam fora da linha.
    2. Cirurgias da MESMA sala se sobrepõem de verdade neste hospital (1.534
       pares em 60 dias). Em vez de deixar um bloco por cima do outro, a sala se
       divide em subcolunas: cada bloco entra na primeira subcoluna livre
       naquele horário — é a coloração gulosa de intervalos, e o número de
       subcolunas acaba sendo a maior sobreposição do dia.
    """
    dias, sem_hora = {}, {}
    for r in linhas:
        if r["SEM_HORA"]:
            sem_hora.setdefault(r["DIA"], []).append(r)
        else:
            dias.setdefault(r["DIA"], []).append(r)

    resultado = []
    for dia in sorted(set(dias) | set(sem_hora)):
        avisos_dia = dias.get(dia) or []
        soltos = sem_hora.get(dia) or []
        if not avisos_dia:
            resultado.append({"dia": dia, "horas": [], "colunas": [], "blocos": [],
                              "total_colunas": 0, "sem_hora": soltos,
                              "ini_min": 0, "ocupacao": 0,
                              "qt": len(soltos),
                              "minutos": sum(a["MINUTOS"] for a in soltos)})
            continue
        ini_min = min(_minuto(a["HORA"]) for a in avisos_dia)
        fim_min = max(_minuto(a["HORA"]) + a["MINUTOS"] for a in avisos_dia)
        ini_min = min(ini_min, HORA_INICIO_MIN * 60) // PASSO_MIN * PASSO_MIN
        fim_min = max(fim_min, HORA_FIM_MIN * 60)
        fim_min = -(-fim_min // PASSO_MIN) * PASSO_MIN

        horas = [_hhmm(m) for m in range(ini_min, fim_min, PASSO_MIN)]

        # Só as salas que têm cirurgia no dia: o mapa das 12 salas com 3 usadas
        # é uma parede de vazio.
        usadas = {a["SALA"] for a in avisos_dia}
        colunas = [s for s in salas_lista if s["COD"] in usadas]

        blocos, col_inicial, total_col = [], {}, 0
        for s in colunas:
            da_sala = sorted((a for a in avisos_dia if a["SALA"] == s["COD"]),
                             key=lambda a: _minuto(a["HORA"]))
            fim_das_sub = []          # minuto em que cada subcoluna se libera
            for a in da_sala:
                comeco = _minuto(a["HORA"])
                sub = next((i for i, f in enumerate(fim_das_sub) if f <= comeco), None)
                if sub is None:
                    fim_das_sub.append(0)
                    sub = len(fim_das_sub) - 1
                fim_das_sub[sub] = comeco + a["MINUTOS"]
                blocos.append(dict(
                    a,
                    _sub=sub,
                    linha=(comeco - ini_min) // PASSO_MIN + 2,   # +1 cabeçalho, +1 base 1
                    span=max(1, -(-a["MINUTOS"] // PASSO_MIN)),
                ))
            col_inicial[s["COD"]] = total_col
            s = dict(s, subcolunas=max(1, len(fim_das_sub)))
            total_col += s["subcolunas"]
            colunas[colunas.index(next(c for c in colunas if c["COD"] == s["COD"]))] = s

        for b in blocos:
            b["coluna"] = col_inicial[b["SALA"]] + b["_sub"] + 2   # +1 col. das horas, +1 base 1

        # Ocupação = minutos de sala tomados por cirurgia não cancelada, dentro
        # da janela desenhada. Sobreposição conta uma vez só: duas cirurgias
        # simultâneas na mesma sala não fazem a sala ficar 200% ocupada.
        janela = fim_min - ini_min
        tomados_total = 0
        for i, s in enumerate(colunas):
            faixas = sorted(
                (_minuto(a["HORA"]) - ini_min, _minuto(a["HORA"]) - ini_min + a["MINUTOS"])
                for a in avisos_dia if a["SALA"] == s["COD"] and a["SITUACAO"] != "C")
            tomados = _uniao(faixas, janela)
            tomados_total += tomados
            colunas[i] = dict(s, ocupacao=round(100 * tomados / janela) if janela else 0)

        resultado.append({
            "dia": dia, "horas": horas, "colunas": colunas, "blocos": blocos,
            "total_colunas": total_col, "sem_hora": soltos,
            "ini_min": ini_min,
            "ocupacao": (round(100 * tomados_total / (janela * len(colunas)))
                         if janela and colunas else 0),
            "qt": len(avisos_dia) + len(soltos),
            "minutos": sum(a["MINUTOS"] for a in avisos_dia + soltos),
        })
    return resultado


def duracao(minutos):
    """45 → '45 min', 90 → '1h30', 120 → '2h'."""
    if minutos < 60:
        return f"{minutos} min"
    h, m = divmod(minutos, 60)
    return f"{h}h{m:02d}" if m else f"{h}h"


def _uniao(faixas, limite):
    """Total coberto por intervalos (início, fim) já ordenados, cortado em [0, limite]."""
    total, ate = 0, 0
    for ini, fim in faixas:
        ini, fim = max(ini, ate, 0), min(fim, limite)
        if fim > ini:
            total += fim - ini
            ate = fim
    return total


def _minuto(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _hhmm(minutos):
    return f"{minutos // 60:02d}:{minutos % 60:02d}"
