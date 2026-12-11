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

SITUACOES = {"G": "Agendada", "P": "Pendente", "S": "Suspensa", "R": "Realizada",
             "C": "Cancelada"}
# Eletiva/urgência, como a tela de aviso do MV usa.
NATUREZAS = {"L": "Eletiva", "U": "Urgência", "E": "Emergência"}  # derivado de TP_PRIORIDADE
# Situações que ocupam sala. Cancelada e Suspensa ficam fora por padrão: não
# são bloco. "S" não existe no MV: suspensa é TP_SITUACAO 'P' com SN_SUSPENSAO
# 'S' (sem AGE_CIR, fica só a data do aviso). Separar as duas é o que tira do
# "Sem horário marcado" o aviso suspenso, que parecia esperando horário.
SITUACOES_PADRAO = ("G", "P", "R")


def _filtro_situacao(sits, p):
    """Cláusula de situação para o SQL, traduzindo a Suspensa ('S')."""
    partes = []
    reais = [x for x in sits if x not in ("P", "S")]
    if reais:
        marcas = ", ".join(f":s{i}" for i in range(len(reais)))
        p.update({f"s{i}": v for i, v in enumerate(reais)})
        partes.append(f"a.TP_SITUACAO IN ({marcas})")
    if "P" in sits:
        partes.append("(a.TP_SITUACAO = 'P' AND NVL(a.SN_SUSPENSAO, 'N') <> 'S')")
    if "S" in sits:
        partes.append("(a.TP_SITUACAO = 'P' AND a.SN_SUSPENSAO = 'S')")
    return "(" + " OR ".join(partes) + ")" if partes else "1 = 0"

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


def _lista(v):
    """Um valor ou vários (lista) → lista de inteiros; vazio → []."""
    if v in (None, "", [], ()):
        return []
    vals = v if isinstance(v, (list, tuple, set)) else [v]
    return [int(x) for x in vals if str(x).strip().lstrip("-").isdigit()]


def _em(coluna, valores, p, nome):
    """`coluna IN (:nome0, :nome1…)` para um ou mais valores (filtros de seleção múltipla)."""
    vals = _lista(valores)
    for i, v in enumerate(vals):
        p[f"{nome}{i}"] = v
    return f"{coluna} IN ({', '.join(f':{nome}{i}' for i in range(len(vals)))})"


def salas(centro=None):
    onde, p = "1 = 1", {}
    if _lista(centro):
        onde = _em("s.CD_CEN_CIR", centro, p, "cen")
    return _fetch(f"""
        SELECT s.CD_SAL_CIR COD, s.DS_SAL_CIR NOME, s.CD_CEN_CIR CENTRO,
               c.DS_CEN_CIR CENTRO_NOME
          FROM DBAMV.SAL_CIR s
          LEFT JOIN DBAMV.CEN_CIR c ON c.CD_CEN_CIR = s.CD_CEN_CIR
         WHERE {onde}
         ORDER BY s.CD_CEN_CIR, s.CD_SAL_CIR
    """, p)


# Especialidade do CIRURGIÃO (ESP_MED, a principal), não a do procedimento:
# é "os pacientes dos oftalmologistas" que a equipe quer ver. As duas quase
# coincidem (60 dias: 466 avisos de oftalmologista, 461 com procedimento de
# oftalmologia), mas o médico é o que a pessoa reconhece no mapa.
def _filtro_especialidade(p, especialidade):
    return f"""EXISTS (SELECT 1 FROM DBAMV.PRESTADOR_AVISO xe
                        JOIN DBAMV.ESP_MED em ON em.CD_PRESTADOR = xe.CD_PRESTADOR
                       WHERE xe.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                         AND xe.CD_ATI_MED = '01'
                         AND em.SN_ESPECIAL_PRINCIPAL = 'S'
                         AND {_em("em.CD_ESPECIALID", especialidade, p, "esp")})"""


def especialidades(de, ate, centro=None, sala=None):
    """Especialidades dos cirurgiões com aviso no período — a lista do filtro,
    com quantos avisos cada uma tem (a mais comum primeiro)."""
    onde = ["pa.CD_ATI_MED = '01'", "em.SN_ESPECIAL_PRINCIPAL = 'S'",
            "a.DT_AGENDAMENTO >= :de", "a.DT_AGENDAMENTO < :ate + 1"]
    p = {"de": de, "ate": ate}
    if _lista(centro):
        onde.append(_em("a.CD_CEN_CIR", centro, p, "cen"))
    if _lista(sala):
        onde.append(_em("a.CD_SAL_CIR", sala, p, "sala"))
    return _fetch(f"""
        SELECT es.CD_ESPECIALID COD, es.DS_ESPECIALID NOME,
               COUNT(DISTINCT a.CD_AVISO_CIRURGIA) QT
          FROM DBAMV.AVISO_CIRURGIA a
          JOIN DBAMV.PRESTADOR_AVISO pa ON pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
          JOIN DBAMV.ESP_MED em ON em.CD_PRESTADOR = pa.CD_PRESTADOR
          JOIN DBAMV.ESPECIALID es ON es.CD_ESPECIALID = em.CD_ESPECIALID
         WHERE {' AND '.join(onde)}
         GROUP BY es.CD_ESPECIALID, es.DS_ESPECIALID
         ORDER BY 3 DESC, 2
    """, p)


def cirurgioes(de, ate, centro=None, sala=None, especialidade=None):
    """Cirurgiões com aviso no período — é a lista do filtro.

    Sai dos avisos do recorte, e não da tabela PRESTADOR: assim escolher o
    centro ou a sala já reduz a lista de médicos, como na Central."""
    onde = ["pa.CD_ATI_MED = '01'", "a.DT_AGENDAMENTO >= :de",
            "a.DT_AGENDAMENTO < :ate + 1"]
    p = {"de": de, "ate": ate}
    if _lista(centro):
        onde.append(_em("a.CD_CEN_CIR", centro, p, "cen"))
    if _lista(sala):
        onde.append(_em("a.CD_SAL_CIR", sala, p, "sala"))
    if _lista(especialidade):
        # Escolhida a especialidade, a lista de cirurgiões fica só com os dela.
        onde.append(_filtro_especialidade(p, especialidade))
    return _fetch(f"""
        SELECT pa.CD_PRESTADOR COD, MAX(pa.NM_PRESTADOR) NOME, COUNT(*) QT
          FROM DBAMV.PRESTADOR_AVISO pa
          JOIN DBAMV.AVISO_CIRURGIA a ON a.CD_AVISO_CIRURGIA = pa.CD_AVISO_CIRURGIA
         WHERE {' AND '.join(onde)}
         GROUP BY pa.CD_PRESTADOR
         ORDER BY 2
    """, p)


def avisos(de, ate, centro=None, sala=None, prestador=None, situacoes=None, especialidade=None):
    """Cirurgias agendadas no período, com sala, equipe e procedimentos.

    O horário e a sala vêm da AGENDA cirúrgica (AGE_CIR, uma por aviso) e não
    do aviso: a transferência do MV (FNC_TRANSFERE_AVISO_CIRURGIA) muda só a
    agenda. Em 90 dias, 147 de 484 avisos agendados tinham a agenda em outro
    horário (44 em outro DIA) — o mapa mostrava a cirurgia onde ela não está
    mais. Sem agenda (aviso suspenso, por exemplo), vale o do aviso.

    Os procedimentos e o cirurgião vêm por subconsulta agregada em vez de JOIN:
    um aviso tem vários procedimentos e vários prestadores, e o JOIN direto
    multiplicaria o aviso por equipe × procedimento — o mapa desenharia o mesmo
    bloco três vezes.
    """
    sits = tuple(situacoes or SITUACOES_PADRAO)
    ini_sql = "NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO)"
    sala_sql = "NVL(g.CD_SAL_CIR, a.CD_SAL_CIR)"
    onde = [f"{ini_sql} >= :de", f"{ini_sql} < :ate + 1",
            f"{sala_sql} IS NOT NULL"]
    p = {"de": de, "ate": ate}
    onde.append(_filtro_situacao(sits, p))
    if _lista(centro):
        onde.append(_em("a.CD_CEN_CIR", centro, p, "cen"))
    if _lista(sala):
        onde.append(_em(sala_sql, sala, p, "sala"))
    if _lista(prestador):
        onde.append(f"""EXISTS (SELECT 1 FROM DBAMV.PRESTADOR_AVISO x
                                WHERE x.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                                  AND x.CD_ATI_MED = '01'
                                  AND {_em("x.CD_PRESTADOR", prestador, p, "pres")})""")
    if _lista(especialidade):
        onde.append(_filtro_especialidade(p, especialidade))

    linhas = _fetch(f"""
        SELECT a.CD_AVISO_CIRURGIA COD, a.DT_AGENDAMENTO AVISO_INICIO,
               g.DT_INICIO_AGE_CIR AGENDA_INICIO, g.DT_FINAL_AGE_CIR AGENDA_FIM,
               TO_NUMBER(TO_CHAR(a.VL_TEMPO_PREVISTO, 'HH24')) * 60
                 + TO_NUMBER(TO_CHAR(a.VL_TEMPO_PREVISTO, 'MI')) MINUTOS,
               {sala_sql} SALA, s.DS_SAL_CIR SALA_NOME,
               a.CD_CEN_CIR CENTRO, c.DS_CEN_CIR CENTRO_NOME,
               a.TP_SITUACAO SITUACAO, a.TP_NATUREZA NATUREZA, a.TP_PRIORIDADE PRIORIDADE,
               a.NM_PACIENTE PACIENTE, a.CD_PACIENTE, a.CD_ATENDIMENTO ATENDIMENTO,
               a.DS_OBS_AVISO OBS, a.SN_UTI, a.SN_UTILIZA_SANGUE, a.SN_UTILIZA_CONGELACAO,
               a.SN_ROBOTICA, a.SN_AMBULATORIAL, a.SN_SUSPENSAO, a.CD_TIPO_INTERNACAO,
               (SELECT MIN(pa.NM_PRESTADOR) FROM DBAMV.PRESTADOR_AVISO pa
                 WHERE pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                   AND pa.CD_ATI_MED = '01') CIRURGIAO,
               (SELECT MIN(pr.DS_CODIGO_CONSELHO) FROM DBAMV.PRESTADOR_AVISO pa
                  JOIN DBAMV.PRESTADOR pr ON pr.CD_PRESTADOR = pa.CD_PRESTADOR
                 WHERE pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                   AND pa.CD_ATI_MED = '01') CRM,
               pac.DT_NASCIMENTO NASCIMENTO,
               (SELECT MIN(pa.NM_PRESTADOR) FROM DBAMV.PRESTADOR_AVISO pa
                 WHERE pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                   AND pa.CD_ATI_MED = '06') ANESTESISTA,
               (SELECT LISTAGG(cir.DS_CIRURGIA, ' + ' ON OVERFLOW TRUNCATE '…' WITHOUT COUNT)
                         WITHIN GROUP (ORDER BY cir.DS_CIRURGIA)
                  FROM DBAMV.CIRURGIA_AVISO ca
                  JOIN DBAMV.CIRURGIA cir ON cir.CD_CIRURGIA = ca.CD_CIRURGIA
                 WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) PROCEDIMENTOS,
               (SELECT MIN(cv.NM_CONVENIO)
                  FROM DBAMV.CIRURGIA_AVISO ca
                  JOIN DBAMV.CONVENIO cv ON cv.CD_CONVENIO = ca.CD_CONVENIO
                 WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) CONVENIO,
               (SELECT MAX(cv.TP_CONVENIO)
                  FROM DBAMV.CIRURGIA_AVISO ca
                  JOIN DBAMV.CONVENIO cv ON cv.CD_CONVENIO = ca.CD_CONVENIO
                 WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) TP_CONVENIO,
               (SELECT MAX(ca.CD_CONVENIO) FROM DBAMV.CIRURGIA_AVISO ca
                 WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) CD_CONVENIO,
               (SELECT MAX(ca.DS_OBSERVACAO) KEEP (DENSE_RANK FIRST ORDER BY
                         NVL2(ca.DS_OBSERVACAO, 0, 1), DECODE(ca.SN_PRINCIPAL, 'S', 0, 1),
                         ca.CD_CIRURGIA_AVISO)
                  FROM DBAMV.CIRURGIA_AVISO ca
                 WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) OBS_PROC
          FROM DBAMV.AVISO_CIRURGIA a
          LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
          LEFT JOIN DBAMV.SAL_CIR s ON s.CD_SAL_CIR = {sala_sql}
          LEFT JOIN DBAMV.CEN_CIR c ON c.CD_CEN_CIR = a.CD_CEN_CIR
          LEFT JOIN DBAMV.PACIENTE pac ON pac.CD_PACIENTE = a.CD_PACIENTE
         WHERE {' AND '.join(onde)}
         ORDER BY {ini_sql}, {sala_sql}
    """, p)

    from app.utils.mv_mapa_procedimentos import limpar_obs   # ele importa este módulo
    particular = _convenio_particular()
    for r in linhas:
        aviso_ini = r["AVISO_INICIO"]
        agenda = r.get("AGENDA_INICIO")
        ini = agenda or aviso_ini
        r["INICIO"] = ini
        r["DIA"] = ini.date()
        # Aviso à meia-noite em cheio não tem hora no aviso; o horário veio da
        # agenda (borda tracejada). Das 20h em diante esse horário é pouco
        # confiável: em 60 dias a agenda teve 23 horários de 20h a 23h, mas só
        # 3 cirurgias começaram depois das 20h — parece fila de encaixe.
        meia_noite_aviso = aviso_ini.hour == 0 and aviso_ini.minute == 0
        r["HORA_AGENDA"] = bool(meia_noite_aviso and agenda)
        r["ENCAIXE"] = r["HORA_AGENDA"] and agenda.hour >= HORA_ENCAIXE
        # Transferida: a agenda saiu do horário com que o aviso foi criado.
        r["TRANSFERIDA"] = bool(agenda and not meia_noite_aviso and agenda != aviso_ini)
        # Duração: a da agenda (que a transferência e o "alterar duração"
        # mudam). O MV grava o fim como hh:59 — um minuto antes da hora cheia.
        if agenda and r.get("AGENDA_FIM") and r["AGENDA_FIM"] > agenda:
            minutos = round((r["AGENDA_FIM"] - agenda).total_seconds() / 60)
            if r["AGENDA_FIM"].minute % 15 == 14:
                minutos += 1
            r["MINUTOS"] = minutos
        r["HORA"] = ini.strftime("%H:%M")
        r["MINUTOS"] = int(r["MINUTOS"] or 0) or 60
        r["FIM"] = (ini + timedelta(minutes=r["MINUTOS"])).strftime("%H:%M")
        if r["SITUACAO"] == "P" and r.get("SN_SUSPENSAO") == "S":
            r["SITUACAO"] = "S"
        r["SITUACAO_NOME"] = SITUACOES.get(r["SITUACAO"], r["SITUACAO"] or "")
        # Observação: a do procedimento, que é a que o MV mostra no aviso e o
        # mapa imprime (e a que "Alterar observação" edita). DS_OBS_AVISO, nos
        # avisos feitos no MV, só junta "Motivo: A PEDIDO DO CIRURGIAO".
        r["OBS"] = limpar_obs(r.get("OBS_PROC")) or limpar_obs(r.get("OBS"))
        # Caráter: TP_NATUREZA no MV é o potencial de contaminação (L/C/I/P),
        # não eletiva/urgência — quem diz a urgência é a prioridade (B/M/A).
        r["NATUREZA"] = {"A": "E", "M": "U"}.get(r.get("PRIORIDADE"), "L")
        r["NATUREZA_NOME"] = NATUREZAS.get(r["NATUREZA"], "")
        r["DURACAO"] = duracao(r["MINUTOS"])
        # Meia-noite em cheio não é cirurgia às 00:00: é aviso sem hora marcada.
        # Só fica "sem hora" o que também não tem agenda.
        r["SEM_HORA"] = meia_noite_aviso and not agenda
        nasc = r.get("NASCIMENTO")
        r["NASCIMENTO_TXT"] = nasc.strftime("%d/%m/%Y") if nasc else ""
        r["IDADE"] = _idade(nasc, ini) if nasc else None
        r["PARTICULAR"] = (r.get("TP_CONVENIO") == "P"
                           or (r.get("CD_CONVENIO") is not None and int(r["CD_CONVENIO"]) == particular))
        r["ALERTAS"] = alertas(r)
    return linhas


# Ícones de alerta do bloco (como a legenda do mapa do Intelectah), só com o
# que o MV registra de fato no aviso. chave -> (rótulo, ícone Font Awesome)
ALERTAS = {
    "urgencia": ("Cirurgia de urgência", "fa-triangle-exclamation"),
    "uti": ("Reserva de UTI", "fa-bed-pulse"),
    "sangue": ("Reserva de sangue", "fa-droplet"),
    "congelacao": ("Congelação", "fa-snowflake"),
    "robotica": ("Robótica", "fa-robot"),
    "infantil": ("Cirurgia infantil", "fa-child"),
    "particular": ("Particular", "fa-hand-holding-dollar"),
    "transferida": ("Transferida de horário", "fa-right-left"),
    "opme": ("OPME", "fa-screwdriver-wrench"),
}


def alertas(r):
    out = []
    if r.get("NATUREZA") in ("U", "E"):
        out.append("urgencia")
    if r.get("SN_UTI") == "S":
        out.append("uti")
    if r.get("SN_UTILIZA_SANGUE") == "S":
        out.append("sangue")
    if r.get("SN_UTILIZA_CONGELACAO") == "S":
        out.append("congelacao")
    if r.get("SN_ROBOTICA") == "S":
        out.append("robotica")
    if r.get("IDADE") is not None and r["IDADE"] < 12:
        out.append("infantil")
    if r.get("PARTICULAR"):
        out.append("particular")
    if r.get("TRANSFERIDA"):
        out.append("transferida")
    return out


def _convenio_particular():
    import os
    try:
        return int(os.getenv("SGC_AVISO_CONVENIO_PARTICULAR", "3"))
    except ValueError:
        return 3


def resumo(linhas):
    """Totais do rodapé (como o do Intelectah): regime e tipo de procedimento.
    Cancelada não entra — não ocupa sala nem vai acontecer."""
    vivas = [r for r in linhas if r["SITUACAO"] != "C"]
    amb = sum(1 for r in vivas if r.get("SN_AMBULATORIAL") == "S")
    return {
        "regime": [("Ambulatorial", amb), ("Internação / hospital-dia", len(vivas) - amb)],
        "procedimento": [
            ("Particular", sum(1 for r in vivas if r.get("PARTICULAR"))),
            ("Urgência", sum(1 for r in vivas if r.get("NATUREZA") in ("U", "E"))),
            ("Eletiva", sum(1 for r in vivas if r.get("NATUREZA") == "L")),
            ("Possui OPME", sum(1 for r in vivas if "opme" in r.get("ALERTAS", []))),
            ("Reserva de UTI", sum(1 for r in vivas if r.get("SN_UTI") == "S")),
        ],
        "total": len(vivas),
    }


def por_dia(de, ate, centro=None, sala=None, prestador=None, situacoes=None,
            ocultas=(), especialidade=None):
    """Quantas cirurgias e quantos minutos de sala por dia — para o calendário
    do mês. Mesmos filtros de `avisos`, mas só agrega: um mês inteiro de
    avisos com subconsultas seria pesado só para pintar 30 quadradinhos.

    Dia, sala e duração vêm da AGENDA (AGE_CIR), como em `avisos`. Antes
    vinham do aviso: cirurgia transferida contava no dia de origem, e o
    calendário mostrava "1" num dia em que o mapa não tinha nada.
    """
    sits = tuple(situacoes or SITUACOES_PADRAO)
    ini_sql = "NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO)"
    sala_sql = "NVL(g.CD_SAL_CIR, a.CD_SAL_CIR)"
    onde = [f"{ini_sql} >= :de", f"{ini_sql} < :ate + 1",
            f"{sala_sql} IS NOT NULL"]
    p = {"de": de, "ate": ate}
    onde.append(_filtro_situacao(sits, p))
    if _lista(centro):
        onde.append(_em("a.CD_CEN_CIR", centro, p, "cen"))
    if _lista(sala):
        onde.append(_em(sala_sql, sala, p, "sala"))
    if _lista(prestador):
        onde.append(f"""EXISTS (SELECT 1 FROM DBAMV.PRESTADOR_AVISO x
                                WHERE x.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                                  AND x.CD_ATI_MED = '01'
                                  AND {_em("x.CD_PRESTADOR", prestador, p, "pres")})""")
    if _lista(especialidade):
        onde.append(_filtro_especialidade(p, especialidade))
    # Minutos: os da agenda quando há (a transferência e o "alterar duração"
    # mudam só ela; o MV grava o fim como hh:59, daí o arredondamento), senão
    # o tempo previsto do aviso.
    linhas = _fetch(f"""
        SELECT TRUNC({ini_sql}) DIA, {sala_sql} SALA, COUNT(*) QT,
               SUM(CASE WHEN g.DT_FINAL_AGE_CIR > g.DT_INICIO_AGE_CIR
                        THEN ROUND((g.DT_FINAL_AGE_CIR - g.DT_INICIO_AGE_CIR) * 1440 / 15) * 15
                        ELSE NVL(TO_NUMBER(TO_CHAR(a.VL_TEMPO_PREVISTO, 'HH24')) * 60
                               + TO_NUMBER(TO_CHAR(a.VL_TEMPO_PREVISTO, 'MI')), 0) END) MINUTOS
          FROM DBAMV.AVISO_CIRURGIA a
          LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
         WHERE {' AND '.join(onde)}
         GROUP BY TRUNC({ini_sql}), {sala_sql}
    """, p)
    dias = {}
    for r in linhas:
        if r["SALA"] is not None and int(r["SALA"]) in ocultas:
            continue
        k = r["DIA"].date().isoformat()
        d = dias.setdefault(k, {"qt": 0, "minutos": 0})
        d["qt"] += int(r["QT"] or 0)
        d["minutos"] += int(r["MINUTOS"] or 0)
    return dias


# ---------------------------------------------------------------------------
# Funcionamento das salas, interdições e horários livres
# ---------------------------------------------------------------------------
def _dia_semana_mv(d):
    """date -> TP_DIA_SEMANA do MV (1 = domingo … 7 = sábado)."""
    return (d.weekday() + 1) % 7 + 1


def funcionamento(de, ate):
    """{(sala, date): (ini_min, fim_min)} de cada dia do período, pelo
    HR_SAL_CIR vigente naquele dia. Sala sem linha para o dia da semana está
    FECHADA naquele dia (não entra no dicionário).

    Há mais de uma linha por sala e dia da semana, de vigências diferentes
    (DT_VIGENCIA_INI): vale a mais recente que já começou; sem vigência conta
    como a mais antiga."""
    linhas = _fetch("""SELECT CD_SAL_CIR, TP_DIA_SEMANA, HR_INICIAL, HR_FINAL, DT_VIGENCIA_INI
                         FROM DBAMV.HR_SAL_CIR""")
    por_chave = {}
    for r in linhas:
        por_chave.setdefault((int(r["CD_SAL_CIR"]), int(r["TP_DIA_SEMANA"])), []).append(r)
    out = {}
    d = de
    while d <= ate:
        tp = _dia_semana_mv(d)
        for (sala, dia_sem), regs in por_chave.items():
            if dia_sem != tp:
                continue
            validas = [x for x in regs if not x["DT_VIGENCIA_INI"] or x["DT_VIGENCIA_INI"].date() <= d]
            if not validas:
                continue
            r = max(validas, key=lambda x: x["DT_VIGENCIA_INI"] or datetime(1900, 1, 1))
            ini = r["HR_INICIAL"].hour * 60 + r["HR_INICIAL"].minute
            fim = r["HR_FINAL"].hour * 60 + r["HR_FINAL"].minute
            if fim % 15 == 14:          # 23:59 -> 24:00, 21:59 -> 22:00
                fim += 1
            out[(sala, d)] = (ini, fim)
        d += timedelta(days=1)
    return out


def interdicoes(de, ate):
    """Interdições de sala (INTERDICAO_SAL_CIR) que encostam no período."""
    linhas = _fetch("""
        SELECT i.CD_SAL_CIR SALA, i.DT_INICIAL INI, i.DT_FINAL FIM, i.DS_INTERDICAO DS,
               m.DS_MOT_INTERDICAO_SAL_CIR MOTIVO
          FROM DBAMV.INTERDICAO_SAL_CIR i
          LEFT JOIN DBAMV.MOT_INTERDICAO_SAL_CIR m
                 ON m.CD_MOT_INTERDICAO_SAL_CIR = i.CD_MOT_INTERDICAO_SAL_CIR
         WHERE i.DT_INICIAL < :ate + 1 AND NVL(i.DT_FINAL, :ate + 1) > :de""",
                    {"de": de, "ate": ate})
    for r in linhas:
        r["SALA"] = int(r["SALA"]) if r["SALA"] is not None else None
        r["TEXTO"] = (r.get("MOTIVO") or r.get("DS") or "Sala interditada").strip().capitalize()
    return linhas


def bloqueios_do_dia(dia, salas_cod, func=None, interd=None):
    """{sala: [(ini_min, fim_min, motivo), ...]} — o que NÃO se pode agendar
    na sala naquele dia: fora do funcionamento e interditado."""
    func = func if func is not None else funcionamento(dia, dia)
    interd = interd if interd is not None else interdicoes(dia, dia)
    ini_dia = datetime.combine(dia, datetime.min.time())
    out = {}
    for sala in salas_cod:
        faixas = []
        h = func.get((sala, dia))
        if h is None:
            faixas.append((0, 24 * 60, "Sala fechada neste dia"))
        else:
            if h[0] > 0:
                faixas.append((0, h[0], "Fora do horário da sala"))
            if h[1] < 24 * 60:
                faixas.append((h[1], 24 * 60, "Fora do horário da sala"))
        for it in interd:
            if it["SALA"] != sala:
                continue
            a = max(0, int((it["INI"] - ini_dia).total_seconds() // 60))
            fim = it["FIM"] or (ini_dia + timedelta(days=1))
            b = min(24 * 60, int((fim - ini_dia).total_seconds() // 60) + (1 if fim.minute % 15 == 14 else 0))
            if b > a:
                faixas.append((a, b, it["TEXTO"]))
        out[sala] = faixas
    return out


# Períodos da busca de horário livre (minutos do dia).
PERIODOS = {"primeiro": (0, 8 * 60), "manha": (0, 12 * 60),
            "tarde": (12 * 60, 18 * 60), "noite": (18 * 60, 24 * 60)}


def horarios_livres(de, ate, duracao_min, centro=None, sala=None, periodos=None,
                    dias_semana=None, ocultas=(), passo=30):
    """Janelas em que cabe uma cirurgia de `duracao_min`, sala a sala, dia a dia.

    Livre = dentro do funcionamento da sala, fora de interdição e sem cirurgia
    agendada (canceladas e suspensas não ocupam). Devolve, por dia, a lista de
    (sala, início) possíveis — o primeiro horário de cada janela livre e os
    seguintes de `passo` em `passo` minutos, como o "Horários disponíveis" do
    Intelectah. dias_semana usa 1=domingo … 7=sábado."""
    salas_l = [s for s in salas(centro) if int(s["COD"]) not in ocultas
               and (not sala or str(s["COD"]) == str(sala))]
    func = funcionamento(de, ate)
    interd = interdicoes(de, ate)
    ocupados = avisos(de, ate, centro=centro, sala=sala, situacoes=("G", "R"))
    agora = datetime.now()
    resultado = []
    d = de
    while d <= ate:
        if dias_semana and _dia_semana_mv(d) not in dias_semana:
            d += timedelta(days=1)
            continue
        bloq = bloqueios_do_dia(d, [int(s["COD"]) for s in salas_l], func, interd)
        opcoes = []
        for s in salas_l:
            cod = int(s["COD"])
            tomadas = [(a, b) for a, b, _m in bloq.get(cod, [])]
            for r in ocupados:
                if r["DIA"] == d and r.get("SALA") is not None and int(r["SALA"]) == cod and not r["SEM_HORA"]:
                    a = _minuto(r["HORA"])
                    tomadas.append((a, a + r["MINUTOS"]))
            tomadas.sort()
            livres, cursor_m = [], 0
            for a, b in tomadas:
                if a > cursor_m:
                    livres.append((cursor_m, a))
                cursor_m = max(cursor_m, b)
            if cursor_m < 24 * 60:
                livres.append((cursor_m, 24 * 60))
            # Uma opção por janela livre (como o Intelectah lista os dias e o
            # mapa mostra o vão): começa no primeiro horário possível e vai
            # até o fim da janela. Período e "agora" recortam a janela.
            faixas = [PERIODOS[p_] for p_ in periodos] if periodos else [(0, 24 * 60)]
            for a, b in livres:
                for pa, pb in faixas:
                    ini_j, fim_j = max(a, pa), min(b, pb if periodos else b)
                    if d == agora.date():
                        ini_j = max(ini_j, agora.hour * 60 + agora.minute)
                    ini_j = -(-ini_j // 15) * 15
                    # Período limita o INÍCIO; a cirurgia pode terminar depois dele.
                    if ini_j >= fim_j or ini_j + duracao_min > b:
                        continue
                    opcoes.append({"sala": cod, "sala_nome": s["NOME"], "hora": _hhmm(ini_j),
                                   "fim": _hhmm(b), "ate": _hhmm(b)})
        if opcoes:
            opcoes.sort(key=lambda o: (o["hora"], o["sala_nome"]))
            resultado.append({"dia": d.isoformat(), "opcoes": opcoes})
        d += timedelta(days=1)
    return resultado


def _idade(nasc, na_data):
    """Idade em anos completos na data da cirurgia."""
    return na_data.year - nasc.year - ((na_data.month, na_data.day) < (nasc.month, nasc.day))


def montar_grade(linhas, salas_lista, todas_salas=False, bloqueios=None):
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
            resultado.append({"dia": dia, "horas": [], "colunas": [], "blocos": [], "bloqueios": [],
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

        # Sem filtro de sala ou cirurgião (todas_salas), o mapa mostra todas as
        # salas dos centros que operam no dia, como o mapa do MV: sala vazia
        # também é informação (dá para encaixar ali). Centro sem cirurgia no
        # dia fica de fora — a EDA da endoscopia não entra num dia só de
        # centro cirúrgico. Com filtro, só as salas que têm cirurgia.
        usadas = {a["SALA"] for a in avisos_dia}
        if todas_salas:
            centros_dia = {a["CENTRO"] for a in avisos_dia}
            colunas = [s for s in salas_lista if s["COD"] in usadas or s["CENTRO"] in centros_dia]
        else:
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
            colunas[i] = dict(s, ocupacao=round(100 * tomados / janela) if janela else 0,
                              vazia=s["COD"] not in usadas)

        # Faixas bloqueadas (fora do horário da sala, sala fechada, interdição)
        # recortadas à janela desenhada, em linhas da grade.
        faixas_bloq = []
        bloq_dia = (bloqueios or {}).get(dia) or {}
        for s in colunas:
            for a, b, motivo in bloq_dia.get(int(s["COD"]), []):
                a, b = max(a, ini_min), min(b, fim_min)
                if b <= a:
                    continue
                faixas_bloq.append({
                    "linha": (a - ini_min) // PASSO_MIN + 2,
                    "span": max(1, -(-(b - a) // PASSO_MIN)),
                    "coluna": col_inicial.get(s["COD"], 0) + 2,
                    "largura": s.get("subcolunas", 1),
                    "motivo": motivo, "faixa": f"{_hhmm(a)}–{_hhmm(b)}",
                })

        resultado.append({
            "bloqueios": faixas_bloq,
            "dia": dia, "horas": horas, "colunas": colunas, "blocos": blocos,
            "total_colunas": total_col, "sem_hora": soltos,
            "ini_min": ini_min,
            # A média do dia considera só as salas que operaram: as vazias que
            # agora aparecem na grade não podem derrubar o número de sempre.
            "ocupacao": (round(100 * tomados_total / (janela * len(usadas)))
                         if janela and usadas else 0),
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


BUSCA_DIAS_ANTES = 30
BUSCA_DIAS_DEPOIS = 180
BUSCA_LIMITE = 30


def buscar_paciente(termo):
    """Cirurgias de um paciente em QUALQUER data, para a busca do mapa.

    A busca do mapa só apagava os blocos dos dias abertos; quem procura um
    paciente quer saber em que dia ele está. Só dígitos: prontuário
    (CD_PACIENTE) ou nº do aviso; senão, parte do nome (sem acento). O dia é o
    da agenda (AGE_CIR), como o mapa. Próximas primeiro, depois as que passaram.
    """
    termo = (termo or "").strip()
    if len(termo) < 3:
        return []
    hoje = date.today()
    ini_sql = "NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO)"
    p = {"de": hoje - timedelta(days=BUSCA_DIAS_ANTES), "ate": hoje + timedelta(days=BUSCA_DIAS_DEPOIS)}
    if termo.isdigit():
        filtro = "(a.CD_PACIENTE = :cod OR a.CD_AVISO_CIRURGIA = :cod)"
        p["cod"] = int(termo)
    else:
        # Sem acento dos dois lados: "joao" acha "JOÃO".
        de_ = "ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ"
        para = "AAAAAEEEEIIIIOOOOOUUUUC"
        filtro = f"TRANSLATE(UPPER(a.NM_PACIENTE), '{de_}', '{para}') LIKE :nome"
        import unicodedata
        nome = "".join(c for c in unicodedata.normalize("NFD", termo.upper()) if unicodedata.category(c) != "Mn")
        p["nome"] = "%" + nome + "%"
    linhas = _fetch(f"""
        SELECT * FROM (
          SELECT a.CD_AVISO_CIRURGIA COD, {ini_sql} INICIO, a.NM_PACIENTE PACIENTE, a.CD_PACIENTE,
                 CASE WHEN a.TP_SITUACAO = 'P' AND a.SN_SUSPENSAO = 'S' THEN 'S'
                      ELSE a.TP_SITUACAO END SITUACAO,
                 s.DS_SAL_CIR SALA_NOME,
                 (SELECT MIN(pa.NM_PRESTADOR) FROM DBAMV.PRESTADOR_AVISO pa
                   WHERE pa.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA AND pa.CD_ATI_MED = '01') CIRURGIAO
            FROM DBAMV.AVISO_CIRURGIA a
            LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
            LEFT JOIN DBAMV.SAL_CIR s ON s.CD_SAL_CIR = NVL(g.CD_SAL_CIR, a.CD_SAL_CIR)
           WHERE {ini_sql} >= :de AND {ini_sql} < :ate + 1 AND {filtro}
           ORDER BY CASE WHEN {ini_sql} >= TRUNC(SYSDATE) THEN 0 ELSE 1 END,
                    CASE WHEN {ini_sql} >= TRUNC(SYSDATE) THEN {ini_sql} END,
                    {ini_sql} DESC
        ) WHERE ROWNUM <= {BUSCA_LIMITE}""", p)
    for r in linhas:
        r["SITUACAO_NOME"] = SITUACOES.get(r["SITUACAO"], r["SITUACAO"] or "")
    return linhas


def outras_do_paciente(cd_paciente, excluir=None, limite=8):
    """Outros avisos do mesmo paciente (qualquer situação), mais recentes
    primeiro — para a gaveta do mapa mostrar o histórico cirúrgico dele."""
    if not cd_paciente:
        return []
    linhas = _fetch("""
        SELECT * FROM (
          SELECT a.CD_AVISO_CIRURGIA COD, a.DT_AGENDAMENTO INICIO,
                 CASE WHEN a.TP_SITUACAO = 'P' AND a.SN_SUSPENSAO = 'S' THEN 'S'
                      ELSE a.TP_SITUACAO END SITUACAO,
                 s.DS_SAL_CIR SALA_NOME,
                 (SELECT LISTAGG(cir.DS_CIRURGIA, ' + ' ON OVERFLOW TRUNCATE '…' WITHOUT COUNT)
                           WITHIN GROUP (ORDER BY cir.DS_CIRURGIA)
                    FROM DBAMV.CIRURGIA_AVISO ca
                    JOIN DBAMV.CIRURGIA cir ON cir.CD_CIRURGIA = ca.CD_CIRURGIA
                   WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) PROCEDIMENTOS
            FROM DBAMV.AVISO_CIRURGIA a
            LEFT JOIN DBAMV.SAL_CIR s ON s.CD_SAL_CIR = a.CD_SAL_CIR
           WHERE a.CD_PACIENTE = :pac AND a.CD_AVISO_CIRURGIA <> :exc
           ORDER BY a.DT_AGENDAMENTO DESC
        ) WHERE ROWNUM <= :lim""", {"pac": int(cd_paciente), "exc": int(excluir or 0), "lim": int(limite)})
    for r in linhas:
        ini = r["INICIO"]
        r["DATA"] = ini.strftime("%d/%m/%Y") + ("" if (ini.hour, ini.minute) == (0, 0) else ini.strftime(" %H:%M"))
        r["SITUACAO_NOME"] = SITUACOES.get(r["SITUACAO"], r["SITUACAO"] or "")
    return linhas


def dados_avisos(cods):
    """{cd_aviso: {"inicio", "atendimento", "sala", "situacao"}} de avisos do MV — para
    o card da guia mostrar o que foi agendado lá.

    O horário e a sala vêm da agenda (AGE_CIR) quando há, pelo mesmo motivo de
    `avisos`: a transferência no MV muda só a agenda. O atendimento é o do
    aviso (a internação/hospital-dia da cirurgia), que só existe depois que o
    paciente é admitido — não o da consulta que gerou a solicitação.
    """
    cods = sorted({int(c) for c in cods if c})
    if not cods:
        return {}
    fora = {}
    for i in range(0, len(cods), 500):
        parte = cods[i:i + 500]
        binds = {f"a{j}": c for j, c in enumerate(parte)}
        for r in _fetch(f"""
                SELECT a.CD_AVISO_CIRURGIA COD,
                       NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO) INICIO,
                       a.CD_ATENDIMENTO ATENDIMENTO, a.TP_SITUACAO SITUACAO,
                       a.SN_SUSPENSAO, s.DS_SAL_CIR SALA_NOME
                  FROM DBAMV.AVISO_CIRURGIA a
                  LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                  LEFT JOIN DBAMV.SAL_CIR s ON s.CD_SAL_CIR = NVL(g.CD_SAL_CIR, a.CD_SAL_CIR)
                 WHERE a.CD_AVISO_CIRURGIA IN ({', '.join(':' + k for k in binds)})""", binds):
            sit = r["SITUACAO"]
            if sit == "P" and r.get("SN_SUSPENSAO") == "S":
                sit = "S"
            fora[int(r["COD"])] = {"inicio": r["INICIO"], "atendimento": r["ATENDIMENTO"],
                                   "sala": (r.get("SALA_NOME") or "").strip(),
                                   "situacao": SITUACOES.get(sit, sit or "")}
    return fora
