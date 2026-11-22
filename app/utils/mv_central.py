"""Central de Agendamento — leitura das escalas e do mapa de agenda do MV.

SOMENTE LEITURA. Nada aqui grava no Oracle: a geração de agenda continua sendo
feita pela rotina oficial (PKG_SCMA_M_GERA_AGENDA), que leva ~35 s por escala e
por isso não cabe dentro de uma requisição HTTP.

Os três conceitos do MV, para quem for mexer nisto depois:

  RECURSO_CENTRAL   o aparelho, a sala ou o consultório onde o exame é feito.
  ESCALA_CENTRAL    a regra semanal: "este recurso atende terça, das 08:00 às
                    12:00, com 30 posições". Uma linha por DIA DA SEMANA e por
                    FAIXA — o intervalo de almoço é justamente a ausência de
                    faixa entre as duas. TP_DIA_SEMANA segue TO_CHAR(data,'D'),
                    1=domingo a 7=sábado.
  AGENDA_CENTRAL    a escala já materializada num DIA do calendário. Os horários
                    são linhas de IT_AGENDA_CENTRAL; as sem CD_PACIENTE estão
                    livres.
"""
from datetime import date, timedelta

DIAS = {1: "Domingo", 2: "Segunda", 3: "Terça", 4: "Quarta",
        5: "Quinta", 6: "Sexta", 7: "Sábado"}
DIAS_CURTO = {1: "Dom", 2: "Seg", 3: "Ter", 4: "Qua", 5: "Qui", 6: "Sex", 7: "Sáb"}


def _fetch(sql, params=None):
    try:
        from conexao_mv import fetch_all
        return fetch_all(sql, params or {})
    except Exception as e:
        print(f"[MV_CENTRAL] {str(e).splitlines()[0]}")
        return []


def recursos(somente_com_escala=False):
    """Recursos ativos, com quantas escalas e quantas agendas futuras têm."""
    sql = """
        SELECT r.CD_RECURSO_CENTRAL COD, r.DS_RECURSO_CENTRAL NOME, r.TP_RECURSO TIPO,
               NVL(esc.QT, 0) QT_ESCALAS, NVL(agd.QT, 0) QT_AGENDAS
          FROM DBAMV.RECURSO_CENTRAL r
          -- Contagens AGRUPADAS, e não duas subconsultas por recurso. Eram 27
          -- recursos x 2 = 54 varreduras, uma delas na AGENDA_CENTRAL, que é a
          -- tabela de vagas do hospital inteiro: 3.635 ms. Agrupando, cada
          -- tabela é lida UMA vez e o mesmo resultado sai em 77 ms.
          LEFT JOIN (SELECT CD_RECURSO_CENTRAL, COUNT(*) QT
                       FROM DBAMV.ESCALA_CENTRAL WHERE SN_ATIVO = 'S'
                      GROUP BY CD_RECURSO_CENTRAL) esc
                 ON esc.CD_RECURSO_CENTRAL = r.CD_RECURSO_CENTRAL
          LEFT JOIN (SELECT CD_RECURSO_CENTRAL, COUNT(*) QT
                       FROM DBAMV.AGENDA_CENTRAL WHERE DT_AGENDA >= TRUNC(SYSDATE)
                      GROUP BY CD_RECURSO_CENTRAL) agd
                 ON agd.CD_RECURSO_CENTRAL = r.CD_RECURSO_CENTRAL
         WHERE r.SN_ATIVO = 'S'
         ORDER BY r.DS_RECURSO_CENTRAL
    """
    linhas = _fetch(sql)
    if somente_com_escala:
        linhas = [r for r in linhas if (r["QT_ESCALAS"] or 0) > 0]
    return linhas


# TP_RECURSO do MV. 'E' é o caso dos aparelhos de oftalmo que cadastramos.
TIPO_RECURSO = {"E": "Equipamento", "S": "Sala", "P": "Prestador", "O": "Outros"}


def escalas(recurso=None, setor=None, prestador=None):
    """Escalas ativas, uma linha por dia da semana e faixa.

    QT_GRADE é quantas posições a escala tem gravadas em ESCALA_CENTRAL_HORARIO:
    é essa grade que vira a agenda do dia. Escala com QT_GRADE = 0 foi criada
    pela metade e vai gerar agenda vazia — por isso a coluna aparece na tela.
    """
    onde = ["e.SN_ATIVO = 'S'"]
    p = {}
    if recurso:
        onde.append("e.CD_RECURSO_CENTRAL = :rec")
        p["rec"] = int(recurso)
    if setor:
        onde.append("e.CD_SETOR = :set")
        p["set"] = int(setor)
    if prestador:
        onde.append("e.CD_PRESTADOR = :pres")
        p["pres"] = int(prestador)
    # Os totais vêm de subconsultas AGRUPADAS e não de subselects correlacionados:
    # com um COUNT por linha, a tela sem filtro (213 escalas) levava 8 s.
    sql = f"""
        SELECT e.CD_ESCALA_CENTRAL COD, e.CD_RECURSO_CENTRAL RECURSO,
               r.DS_RECURSO_CENTRAL RECURSO_NOME, r.TP_RECURSO RECURSO_TIPO,
               e.TP_DIA_SEMANA DIA,
               TO_CHAR(e.HR_INICIO, 'HH24:MI') HR_INI,
               TO_CHAR(e.HR_FIM, 'HH24:MI') HR_FIM,
               e.QT_HORARIO, e.TP_HORARIO, e.SN_AGENDA_DINAMICA DINAMICA,
               e.CD_PRESTADOR PRESTADOR, pr.NM_PRESTADOR PRESTADOR_NOME,
               e.CD_SETOR SETOR, s.NM_SETOR SETOR_NOME,
               NVL(g.QT, 0) QT_GRADE, NVL(it.QT, 0) QT_ITENS,
               NVL(ag.QT_FUTURAS, 0) QT_AGENDAS,
               TO_CHAR(ag.ATE, 'DD/MM/YYYY') ATE_QUANDO
          FROM DBAMV.ESCALA_CENTRAL e
          JOIN DBAMV.RECURSO_CENTRAL r ON r.CD_RECURSO_CENTRAL = e.CD_RECURSO_CENTRAL
          LEFT JOIN DBAMV.PRESTADOR pr ON pr.CD_PRESTADOR = e.CD_PRESTADOR
          LEFT JOIN DBAMV.SETOR s ON s.CD_SETOR = e.CD_SETOR
          LEFT JOIN (SELECT CD_ESCALA_CENTRAL, COUNT(*) QT
                       FROM DBAMV.ESCALA_CENTRAL_HORARIO
                      GROUP BY CD_ESCALA_CENTRAL) g
                 ON g.CD_ESCALA_CENTRAL = e.CD_ESCALA_CENTRAL
          LEFT JOIN (SELECT CD_ESCALA_CENTRAL, COUNT(*) QT
                       FROM DBAMV.ESCALA_CENTRAL_ITEM_AGENDA
                      GROUP BY CD_ESCALA_CENTRAL) it
                 ON it.CD_ESCALA_CENTRAL = e.CD_ESCALA_CENTRAL
          LEFT JOIN (SELECT CD_ESCALA_CENTRAL,
                            COUNT(CASE WHEN DT_AGENDA >= TRUNC(SYSDATE) THEN 1 END) QT_FUTURAS,
                            MAX(DT_AGENDA) ATE
                       FROM DBAMV.AGENDA_CENTRAL
                      GROUP BY CD_ESCALA_CENTRAL) ag
                 ON ag.CD_ESCALA_CENTRAL = e.CD_ESCALA_CENTRAL
         WHERE {' AND '.join(onde)}
         ORDER BY r.DS_RECURSO_CENTRAL, e.TP_DIA_SEMANA, e.HR_INICIO
    """
    linhas = _fetch(sql, p)
    for r in linhas:
        r["DIA_NOME"] = DIAS.get(r["DIA"], "—")
        r["DIA_CURTO"] = DIAS_CURTO.get(r["DIA"], "—")
        r["TIPO_NOME"] = TIPO_RECURSO.get(r["RECURSO_TIPO"], r["RECURSO_TIPO"] or "")
        # 'C' = ordem de chegada (todos às 08:00 na prática), 'M' = hora marcada.
        r["MARCACAO"] = "Ordem de chegada" if r["TP_HORARIO"] == "C" else "Hora marcada"
        r["MINUTOS"] = _minutos_por_posicao(r["HR_INI"], r["HR_FIM"], r["QT_HORARIO"])
    return linhas


def _minutos_por_posicao(hr_ini, hr_fim, qt):
    """Espaçamento da grade: a faixa dividida pelo número de posições."""
    try:
        h1, m1 = (int(x) for x in hr_ini.split(":"))
        h2, m2 = (int(x) for x in hr_fim.split(":"))
        total = (h2 * 60 + m2) - (h1 * 60 + m1)
        return round(total / int(qt)) if qt else None
    except (AttributeError, TypeError, ValueError, ZeroDivisionError):
        return None


def itens_da_escala(cd_escala):
    """Exames que a escala aceita, com o tempo de máquina de cada um.

    HR_REALIZACAO guarda a duração como HORA dentro de um DATE: 00:08 é
    "oito minutos", não "oito da manhã"."""
    return _fetch("""
        SELECT ia.CD_ITEM_AGENDAMENTO COD, ia.DS_ITEM_AGENDAMENTO NOME,
               TO_CHAR(ia.HR_REALIZACAO, 'HH24:MI') DURACAO
          FROM DBAMV.ESCALA_CENTRAL_ITEM_AGENDA ei
          JOIN DBAMV.ITEM_AGENDAMENTO ia
            ON ia.CD_ITEM_AGENDAMENTO = ei.CD_ITEM_AGENDAMENTO
         WHERE ei.CD_ESCALA_CENTRAL = :esc
         ORDER BY ia.DS_ITEM_AGENDAMENTO
    """, {"esc": int(cd_escala)})


def _onde_mapa(recurso, prestador):
    """WHERE e binds comuns ao mapa e às posições.

    O mapa aceita recurso, prestador ou os dois. No MV a agenda guarda os dois
    campos (o prestador é herdado da escala), então a mesma consulta serve à
    visão por aparelho e à visão por médico — muda só o recorte.
    """
    onde, p = ["a.DT_AGENDA BETWEEN :de AND :ate", "a.SN_ATIVO = 'S'"], {}
    if recurso:
        onde.append("a.CD_RECURSO_CENTRAL = :rec")
        p["rec"] = int(recurso)
    if prestador:
        onde.append("a.CD_PRESTADOR = :pres")
        p["pres"] = int(prestador)
    return " AND ".join(onde), p


def prestadores(de=None, ate=None, recurso=None):
    """Médicos com agenda no período — é a lista do filtro da visão por médico.

    Sai das agendas e não da tabela PRESTADOR inteira: um select com todos os
    prestadores do hospital não ajuda quem procura a agenda de hoje. Com
    `recurso`, devolve só quem tem agenda NAQUELE aparelho — escolher o recurso
    primeiro é o caminho normal na recepção.
    """
    onde = ["a.CD_PRESTADOR IS NOT NULL", "a.SN_ATIVO = 'S'"]
    p = {}
    if de and ate:
        onde.append("a.DT_AGENDA BETWEEN :de AND :ate")
        p.update({"de": de, "ate": ate})
    if recurso:
        onde.append("a.CD_RECURSO_CENTRAL = :rec")
        p["rec"] = int(recurso)
    return _fetch(f"""
        SELECT pr.CD_PRESTADOR COD, pr.NM_PRESTADOR NOME, COUNT(*) QT_AGENDAS
          FROM DBAMV.AGENDA_CENTRAL a
          JOIN DBAMV.PRESTADOR pr ON pr.CD_PRESTADOR = a.CD_PRESTADOR
         WHERE {' AND '.join(onde)}
         GROUP BY pr.CD_PRESTADOR, pr.NM_PRESTADOR
         ORDER BY pr.NM_PRESTADOR
    """, p)


def prestadores_escala(recurso=None):
    """Médicos que aparecem nas ESCALAS — a lista do filtro da tela de Escalas.

    Tem de sair daqui, e não das agendas: o filtro daquela tela compara com
    ESCALA_CENTRAL.CD_PRESTADOR, então uma lista tirada das agendas ofereceria
    médicos que devolvem tela vazia.
    """
    onde = ["e.CD_PRESTADOR IS NOT NULL", "e.SN_ATIVO = 'S'"]
    p = {}
    if recurso:
        onde.append("e.CD_RECURSO_CENTRAL = :rec")
        p["rec"] = int(recurso)
    return _fetch(f"""
        SELECT pr.CD_PRESTADOR COD, pr.NM_PRESTADOR NOME, COUNT(*) QT_ESCALAS
          FROM DBAMV.ESCALA_CENTRAL e
          JOIN DBAMV.PRESTADOR pr ON pr.CD_PRESTADOR = e.CD_PRESTADOR
         WHERE {' AND '.join(onde)}
         GROUP BY pr.CD_PRESTADOR, pr.NM_PRESTADOR
         ORDER BY pr.NM_PRESTADOR
    """, p)


def mapa(recurso=None, prestador=None, de=None, ate=None):
    """Um registro por agenda (dia + faixa) no período, com ocupação.

    Conta numa passada só: sem isto, a tela faria uma consulta por dia e o mapa
    de um mês viraria 30 idas ao Oracle.
    """
    onde, p = _onde_mapa(recurso, prestador)
    p.update({"de": de, "ate": ate})
    return _fetch(f"""
        SELECT a.CD_AGENDA_CENTRAL COD, a.DT_AGENDA DATA,
               TO_CHAR(a.DT_AGENDA, 'DD/MM') DIA_MES,
               TO_CHAR(a.DT_AGENDA, 'D') DIA_SEMANA,
               TO_CHAR(a.HR_INICIO, 'HH24:MI') HR_INI,
               TO_CHAR(a.HR_FIM, 'HH24:MI') HR_FIM,
               a.CD_ESCALA_CENTRAL ESCALA, a.TP_HORARIO,
               a.CD_PRESTADOR PRESTADOR, pr.NM_PRESTADOR PRESTADOR_NOME,
               a.CD_RECURSO_CENTRAL RECURSO, r.DS_RECURSO_CENTRAL RECURSO_NOME,
               COUNT(i.CD_IT_AGENDA_CENTRAL) QT_POSICOES,
               SUM(CASE WHEN i.CD_PACIENTE IS NOT NULL THEN 1 ELSE 0 END) QT_OCUPADOS,
               SUM(CASE WHEN i.SN_BLOQUEADO = 'S' THEN 1 ELSE 0 END) QT_BLOQUEADOS
          FROM DBAMV.AGENDA_CENTRAL a
          LEFT JOIN DBAMV.IT_AGENDA_CENTRAL i ON i.CD_AGENDA_CENTRAL = a.CD_AGENDA_CENTRAL
          LEFT JOIN DBAMV.PRESTADOR pr ON pr.CD_PRESTADOR = a.CD_PRESTADOR
          LEFT JOIN DBAMV.RECURSO_CENTRAL r ON r.CD_RECURSO_CENTRAL = a.CD_RECURSO_CENTRAL
         WHERE {onde}
         GROUP BY a.CD_AGENDA_CENTRAL, a.DT_AGENDA, a.HR_INICIO, a.HR_FIM,
                  a.CD_ESCALA_CENTRAL, a.TP_HORARIO, a.CD_PRESTADOR, pr.NM_PRESTADOR,
                  a.CD_RECURSO_CENTRAL, r.DS_RECURSO_CENTRAL
         ORDER BY a.DT_AGENDA, a.HR_INICIO
    """, p)


def horarios(cd_agenda):
    """As posições de um dia de agenda, livres e ocupadas, em ordem de hora."""
    linhas = _fetch("""
        SELECT i.CD_IT_AGENDA_CENTRAL COD,
               TO_CHAR(i.HR_AGENDA, 'HH24:MI') HORA,
               i.CD_PACIENTE PACIENTE, i.NM_PACIENTE PACIENTE_NOME,
               i.CD_ATENDIMENTO ATENDIMENTO, i.SN_BLOQUEADO BLOQUEADO,
               i.TP_SITUACAO SITUACAO, i.SN_ENCAIXE ENCAIXE,
               ia.DS_ITEM_AGENDAMENTO ITEM, cv.NM_CONVENIO CONVENIO
          FROM DBAMV.IT_AGENDA_CENTRAL i
          LEFT JOIN DBAMV.ITEM_AGENDAMENTO ia
            ON ia.CD_ITEM_AGENDAMENTO = i.CD_ITEM_AGENDAMENTO
          LEFT JOIN DBAMV.CONVENIO cv ON cv.CD_CONVENIO = i.CD_CONVENIO
         WHERE i.CD_AGENDA_CENTRAL = :ag
         ORDER BY i.HR_AGENDA, i.CD_IT_AGENDA_CENTRAL
    """, {"ag": int(cd_agenda)})
    for r in linhas:
        r["LIVRE"] = not r["PACIENTE"] and r["BLOQUEADO"] != "S"
    return linhas


def horarios_periodo(recurso=None, prestador=None, de=None, ate=None):
    """Todas as posições do recorte no período, numa consulta só.

    O mapa precisa de cada célula da grade; pedir por dia faria uma ida ao
    Oracle por agenda (12 num período de uma semana, 60 num mês).
    """
    onde, p = _onde_mapa(recurso, prestador)
    p.update({"de": de, "ate": ate})
    linhas = _fetch(f"""
        SELECT a.CD_AGENDA_CENTRAL AGENDA, a.DT_AGENDA DATA,
               a.CD_RECURSO_CENTRAL RECURSO, r.DS_RECURSO_CENTRAL RECURSO_NOME,
               a.CD_PRESTADOR PRESTADOR, pr.NM_PRESTADOR PRESTADOR_NOME,
               i.CD_IT_AGENDA_CENTRAL COD,
               TO_CHAR(i.HR_AGENDA, 'HH24:MI') HORA,
               i.CD_PACIENTE PACIENTE, i.NM_PACIENTE PACIENTE_NOME,
               i.CD_ATENDIMENTO ATENDIMENTO, i.SN_BLOQUEADO BLOQUEADO,
               i.TP_SITUACAO SITUACAO, i.SN_ENCAIXE ENCAIXE,
               ia.DS_ITEM_AGENDAMENTO ITEM, cv.NM_CONVENIO CONVENIO
          FROM DBAMV.AGENDA_CENTRAL a
          JOIN DBAMV.IT_AGENDA_CENTRAL i ON i.CD_AGENDA_CENTRAL = a.CD_AGENDA_CENTRAL
          LEFT JOIN DBAMV.ITEM_AGENDAMENTO ia
            ON ia.CD_ITEM_AGENDAMENTO = i.CD_ITEM_AGENDAMENTO
          LEFT JOIN DBAMV.CONVENIO cv ON cv.CD_CONVENIO = i.CD_CONVENIO
          LEFT JOIN DBAMV.RECURSO_CENTRAL r ON r.CD_RECURSO_CENTRAL = a.CD_RECURSO_CENTRAL
          LEFT JOIN DBAMV.PRESTADOR pr ON pr.CD_PRESTADOR = a.CD_PRESTADOR
         WHERE {onde}
         ORDER BY a.DT_AGENDA, i.HR_AGENDA
    """, p)
    for r in linhas:
        r["LIVRE"] = not r["PACIENTE"] and r["BLOQUEADO"] != "S"
    return linhas


BUSCA_DIAS_ANTES = 30     # a busca de paciente olha um mês para trás…
BUSCA_DIAS_DEPOIS = 120   # …e quatro meses para frente
BUSCA_LIMITE = 60


def buscar_paciente(termo):
    """Horários agendados de um paciente, em QUALQUER recurso.

    Quem liga para a recepção quer saber "quando é o meu exame", sem dizer em
    que aparelho — por isso a busca não se prende ao recurso nem à semana do
    mapa. Só dígitos: código do paciente (CD_PACIENTE); senão, parte do nome.
    """
    termo = (termo or "").strip()
    if len(termo) < 3:
        return []
    hoje = date.today()
    p = {"de": hoje - timedelta(days=BUSCA_DIAS_ANTES),
         "ate": hoje + timedelta(days=BUSCA_DIAS_DEPOIS)}
    if termo.isdigit():
        filtro = "i.CD_PACIENTE = :cod"
        p["cod"] = int(termo)
    else:
        filtro = "UPPER(i.NM_PACIENTE) LIKE :nome"
        p["nome"] = "%" + termo.upper() + "%"
    return _fetch(f"""
        SELECT * FROM (
            SELECT a.DT_AGENDA DATA, TO_CHAR(i.HR_AGENDA, 'HH24:MI') HORA,
                   i.CD_IT_AGENDA_CENTRAL COD,
                   a.CD_RECURSO_CENTRAL RECURSO, r.DS_RECURSO_CENTRAL RECURSO_NOME,
                   pr.NM_PRESTADOR PRESTADOR_NOME,
                   i.CD_PACIENTE PACIENTE, i.NM_PACIENTE PACIENTE_NOME,
                   ia.DS_ITEM_AGENDAMENTO ITEM
              FROM DBAMV.AGENDA_CENTRAL a
              JOIN DBAMV.IT_AGENDA_CENTRAL i ON i.CD_AGENDA_CENTRAL = a.CD_AGENDA_CENTRAL
              LEFT JOIN DBAMV.ITEM_AGENDAMENTO ia
                ON ia.CD_ITEM_AGENDAMENTO = i.CD_ITEM_AGENDAMENTO
              LEFT JOIN DBAMV.RECURSO_CENTRAL r ON r.CD_RECURSO_CENTRAL = a.CD_RECURSO_CENTRAL
              LEFT JOIN DBAMV.PRESTADOR pr ON pr.CD_PRESTADOR = a.CD_PRESTADOR
             WHERE a.DT_AGENDA BETWEEN :de AND :ate AND a.SN_ATIVO = 'S'
               AND i.CD_PACIENTE IS NOT NULL AND {filtro}
             -- Próximos primeiro (do mais perto ao mais longe), depois os que
             -- já passaram: com nome comum o limite corta, e o que a recepção
             -- procura é o que ainda vai acontecer.
             ORDER BY CASE WHEN a.DT_AGENDA >= TRUNC(SYSDATE) THEN 0 ELSE 1 END,
                      CASE WHEN a.DT_AGENDA >= TRUNC(SYSDATE) THEN a.DT_AGENDA END,
                      a.DT_AGENDA DESC, i.HR_AGENDA
        ) WHERE ROWNUM <= {BUSCA_LIMITE}
    """, p)


def semana_de(d):
    """Segunda a domingo da semana que contém a data."""
    inicio = d - timedelta(days=d.weekday())
    return inicio, inicio + timedelta(days=6)


def periodo_padrao():
    """Semana corrente — é o recorte com que a recepção trabalha."""
    return semana_de(date.today())
