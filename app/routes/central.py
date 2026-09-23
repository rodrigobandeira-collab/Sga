"""Central de Agendamento — escalas e mapa de agenda do MV, dentro do SGA.

Reproduz as duas visões da central do MV que a recepção usa no dia a dia:

  /central/escalas  a regra semanal de cada recurso (o que o aparelho atende,
                    em que dia, em que faixa e com quantas vagas);
  /central/mapa     a agenda materializada: dias × horários, livre e ocupado.

Tudo aqui é LEITURA. A geração de agenda continua fora da tela de propósito: a
rotina oficial do MV (PKG_SCMA_M_GERA_AGENDA) leva por volta de 35 s por escala
— são 9 triggers de linha, 26 FKs e 36 índices em IT_AGENDA_CENTRAL a cada
posição inserida. Isso não cabe num clique; quando virar botão, terá de ser
trabalho em segundo plano, com a tela acompanhando o andamento.
"""
from datetime import date, datetime, timedelta

from flask import Blueprint, jsonify, render_template, request

from app.utils.decorators import login_required, perfil_required
from app.utils import mv_central, mv_cirurgia_mapa

bp = Blueprint("central", __name__)

MAX_DIAS = 62   # dois meses: além disso o mapa vira uma parede de células


def _recurso(valor):
    """Código do recurso vindo da URL, ou None. Sem isto, ?recurso=abc virava
    ValueError no int() lá embaixo e a tela respondia 500."""
    valor = (valor or "").strip()
    return valor if valor.isdigit() else None


def _data(valor, padrao):
    try:
        return datetime.strptime((valor or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return padrao


@bp.route("/central/escalas")
@login_required
@perfil_required("Exames")
def escalas():
    """Regra semanal dos recursos: uma linha por dia e faixa."""
    recurso = _recurso(request.args.get("recurso"))
    prestador = _recurso(request.args.get("prestador"))
    lista = mv_central.escalas(recurso=recurso, prestador=prestador)

    # Agrupa por recurso para a tela desenhar um quadro por aparelho, e não uma
    # tabela corrida de 120 linhas em que ninguém acha a terça-feira.
    grupos = {}
    for e in lista:
        g = grupos.setdefault(e["RECURSO"], {
            "cod": e["RECURSO"], "nome": e["RECURSO_NOME"], "tipo": e["TIPO_NOME"],
            "setor": e["SETOR_NOME"], "escalas": [], "dias": {}, "vagas": 0,
        })
        g["escalas"].append(e)
        g["dias"].setdefault(e["DIA"], []).append(e)
        g["vagas"] += e["QT_HORARIO"] or 0

    for g in grupos.values():
        g["dias"] = [(d, mv_central.DIAS_CURTO.get(d, "?"), faixas)
                     for d, faixas in sorted(g["dias"].items())]
        # Sem grade de horários a escala gera agenda vazia — a tela avisa.
        g["incompletas"] = sum(1 for e in g["escalas"] if not e["QT_GRADE"])
        g["sem_agenda"] = sum(1 for e in g["escalas"] if not e["QT_AGENDAS"])

    return render_template(
        "central/escalas.html",
        grupos=sorted(grupos.values(), key=lambda g: g["nome"] or ""),
        recursos=mv_central.recursos(somente_com_escala=True),
        prestadores=mv_central.prestadores_escala(recurso),
        filtros={"recurso": recurso or "", "prestador": prestador or ""},
        total_escalas=len(lista),
    )


@bp.route("/central/escalas/<int:cd_escala>/itens")
@login_required
@perfil_required("Exames")
def escala_itens(cd_escala):
    """Exames aceitos por uma escala, com o tempo de máquina de cada um."""
    return jsonify({"itens": mv_central.itens_da_escala(cd_escala)})


@bp.route("/central/mapa")
@login_required
@perfil_required("Exames")
def mapa():
    """Mapa de agendamento: dias no eixo X, horários no Y.

    Duas visões sobre os mesmos dados, porque a agenda do MV guarda recurso e
    prestador na mesma linha:
      por RECURSO   o aparelho ou a sala — é onde o exame é feito;
      por MÉDICO    o prestador herdado da escala — mostra o dia dele mesmo
                    quando ele atende em mais de um aparelho.
    Os dois filtros podem ser combinados: médico X naquele aparelho.
    """
    recursos = mv_central.recursos(somente_com_escala=True)

    hoje = date.today()
    ini_padrao, fim_padrao = mv_central.periodo_padrao()
    de = _data(request.args.get("de"), ini_padrao)
    ate = _data(request.args.get("ate"), fim_padrao)
    if ate < de:
        ate = de
    if (ate - de).days > MAX_DIAS:
        ate = de + timedelta(days=MAX_DIAS)

    visao = "medico" if (request.args.get("visao") == "medico") else "recurso"
    prestador = _recurso(request.args.get("prestador"))
    escolhido = _recurso(request.args.get("recurso"))
    if visao != "medico" and not escolhido and recursos:
        escolhido = str(recursos[0]["COD"])

    # A lista de médicos é a dos que têm agenda NESTE recurso e NESTE período:
    # sem os dois recortes o select ofereceria nomes que não desenham nada.
    medicos = mv_central.prestadores(de, ate, recurso=escolhido)

    if visao == "medico":
        # O eixo é o prestador, então ele não pode ficar vazio. Trocar de
        # recurso costuma deixar para trás um médico que não atende no novo —
        # nesse caso vale o primeiro da lista nova, e não um filtro que não
        # casa com nada.
        codigos = {str(m["COD"]) for m in medicos}
        if (not prestador or prestador not in codigos) and medicos:
            prestador = str(medicos[0]["COD"])

    agendas = mv_central.mapa(recurso=escolhido, prestador=prestador, de=de, ate=ate)
    # O Oracle devolve DATE como datetime; o mapa compara com date (hoje) e usa
    # a data como chave das células. Normalizar aqui evita dois tipos no mesmo
    # dicionário, que faria toda célula cair no "fora da escala".
    for a in agendas:
        a["DATA"] = a["DATA"].date() if hasattr(a["DATA"], "date") else a["DATA"]

    # Eixo Y: UMA LINHA POR HORA, e dentro dela os horários do dia como
    # etiquetas. Antes cada linha era um horário exato, e o eixo era a união
    # dos horários do período — como cada médico e cada dia usam um passo
    # diferente (8, 15, 20, 30 min), o Consultório 01 - L2 chegava a 163
    # linhas para 240 posições, quase todas "fora da escala".
    dias = {}
    for a in agendas:
        d = dias.get(a["DATA"])
        if d is None:
            d = dias[a["DATA"]] = {
                "data": a["DATA"], "rotulo": a["DIA_MES"],
                "dia": mv_central.DIAS_CURTO.get(int(a["DIA_SEMANA"]), ""),
                "faixas": [], "posicoes": 0, "livres": 0, "ocupados": 0, "bloqueados": 0}
        # Na visão por médico, o que distingue as faixas é o aparelho.
        d["faixas"].append({
            "hr": f"{a['HR_INI']}–{a['HR_FIM']}",
            "quem": (a.get("RECURSO_NOME") if visao == "medico"
                     else a.get("PRESTADOR_NOME")) or "—"})

    horas, celulas = set(), {}
    for h in mv_central.horarios_periodo(recurso=escolhido, prestador=prestador,
                                         de=de, ate=ate):
        dia = h["DATA"].date() if hasattr(h["DATA"], "date") else h["DATA"]
        d = dias.get(dia)
        if d is None:
            continue
        tipo = "B" if h["BLOQUEADO"] == "S" else ("L" if h["LIVRE"] else "O")
        d["posicoes"] += 1
        d[{"L": "livres", "O": "ocupados", "B": "bloqueados"}[tipo]] += 1
        hora = int(h["HORA"][:2])
        horas.add(hora)
        nome = (h.get("PACIENTE_NOME") or "").strip()
        celulas.setdefault((dia, hora), []).append({
            "hora": h["HORA"], "tipo": tipo,
            "curto": _nome_curto(nome),
            "busca": f"{nome.lower()} {h.get('PACIENTE') or ''}".strip(),
            "info": {
                "hora": h["HORA"], "tipo": tipo,
                "quando": f"{d['dia']}, {d['rotulo']} às {h['HORA']}",
                "paciente": nome, "cod": h.get("PACIENTE") or "",
                "atendimento": h.get("ATENDIMENTO") or "",
                "medico": h.get("PRESTADOR_NOME") or "",
                "recurso": h.get("RECURSO_NOME") or "",
                "item": h.get("ITEM") or "", "convenio": h.get("CONVENIO") or "",
                "encaixe": h.get("ENCAIXE") == "S"}})

    colunas = [dias[k] for k in sorted(dias)]
    for c in colunas:
        c["ocupacao"] = round(100 * c["ocupados"] / c["posicoes"]) if c["posicoes"] else 0

    total_pos = sum(c["posicoes"] for c in colunas)
    total_ocu = sum(c["ocupados"] for c in colunas)
    total_liv = sum(c["livres"] for c in colunas)
    base = {"visao": visao, "recurso": escolhido or "", "prestador": prestador or ""}
    return render_template(
        # Template novo em arquivo próprio: templates recarregam do disco e a
        # rota só depois do restart — reusar o nome faria o processo antigo
        # renderizar o layout novo com os dados velhos.
        "central/mapa_semana.html",
        recursos=recursos, medicos=medicos, visao=visao,
        colunas=colunas, horas=sorted(horas), celulas=celulas,
        filtros=dict(base, de=de.isoformat(), ate=ate.isoformat()),
        busca=(request.args.get("q") or "").strip(),
        hoje=hoje, total_posicoes=total_pos, total_ocupados=total_ocu,
        total_livres=total_liv,
        ocupacao=round(100 * total_ocu / total_pos) if total_pos else 0,
        periodo=_periodo_extenso(de, ate),
        recurso_nome=next((r["NOME"] for r in recursos
                           if str(r["COD"]) == str(escolhido)), ""),
        prestador_nome=next((m["NOME"] for m in medicos
                             if str(m["COD"]) == str(prestador)), ""),
        semana_ant=(de - timedelta(days=7)).isoformat(),
        semana_pos=(de + timedelta(days=7)).isoformat(),
        semana_atual=mv_central.semana_de(hoje)[0].isoformat(),
        dias_periodo=(ate - de).days + 1,
    )


def _nome_curto(nome):
    """'MARIA DA SILVA LIMA' → 'Maria L.': cabe na etiqueta do horário."""
    partes = (nome or "").split()
    if not partes:
        return ""
    primeiro = partes[0].capitalize()
    return f"{primeiro} {partes[-1][0].upper()}." if len(partes) > 1 else primeiro


_MESES_EXT = ("jan", "fev", "mar", "abr", "mai", "jun",
              "jul", "ago", "set", "out", "nov", "dez")


def _periodo_extenso(de, ate):
    """21 a 27 set 2026 · 28 set a 4 out 2026 · 29 dez 2026 a 4 jan 2027."""
    if de == ate:
        return f"{de.day} {_MESES_EXT[de.month - 1]} {de.year}"
    if de.year != ate.year:
        return (f"{de.day} {_MESES_EXT[de.month - 1]} {de.year} a "
                f"{ate.day} {_MESES_EXT[ate.month - 1]} {ate.year}")
    if de.month != ate.month:
        return f"{de.day} {_MESES_EXT[de.month - 1]} a {ate.day} {_MESES_EXT[ate.month - 1]} {ate.year}"
    return f"{de.day} a {ate.day} {_MESES_EXT[de.month - 1]} {de.year}"


@bp.route("/central/mapa/busca")
@login_required
@perfil_required("Exames")
def mapa_busca():
    """Agendamentos de um paciente (nome ou código) em qualquer recurso.

    Cada resultado leva o link do mapa daquele recurso naquela semana, com a
    busca já aplicada — o horário aparece destacado ao abrir.
    """
    termo = (request.args.get("q") or "").strip()
    saida = []
    for r in mv_central.buscar_paciente(termo):
        dia = r["DATA"].date() if hasattr(r["DATA"], "date") else r["DATA"]
        seg = mv_central.semana_de(dia)[0]
        saida.append({
            "quando": f"{mv_central.DIAS_CURTO.get(dia.isoweekday() % 7 + 1, '')} "
                      f"{dia.strftime('%d/%m')} {r['HORA']}",
            "paciente": r.get("PACIENTE_NOME") or "", "cod": r.get("PACIENTE") or "",
            "recurso": r.get("RECURSO_NOME") or "", "recurso_cod": r.get("RECURSO"),
            "medico": r.get("PRESTADOR_NOME") or "", "item": r.get("ITEM") or "",
            "semana": seg.isoformat(), "slot": r.get("COD"),
        })
    return jsonify({"termo": termo, "itens": saida,
                    "limite": len(saida) >= mv_central.BUSCA_LIMITE})


@bp.route("/central/mapa/dia/<int:cd_agenda>")
@login_required
@perfil_required("Exames")
def mapa_dia(cd_agenda):
    """Posições de um dia de agenda — abre no painel lateral do mapa."""
    return jsonify({"horarios": mv_central.horarios(cd_agenda)})


# ==========================================================================
# Mapa cirúrgico — centro cirúrgico do MV (AVISO_CIRURGIA)
_DIAS_SEMANA = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
_MESES = ("jan", "fev", "mar", "abr", "mai", "jun",
          "jul", "ago", "set", "out", "nov", "dez")


def _data_extenso(d):
    """date(2026, 9, 23) → 'qua, 23 set 2026' — sem depender do locale do servidor."""
    return f"{_DIAS_SEMANA[d.weekday()]}, {d.day} {_MESES[d.month - 1]} {d.year}"


# ==========================================================================
MAX_DIAS_CIRURGIA = 14   # cada dia é uma grade inteira; além disso a página pesa


@bp.route("/central/cirurgia")
@login_required
@perfil_required("Solicitacao")
def cirurgia():
    """Mapa cirúrgico: salas no eixo X, horário no Y, um quadro por dia.

    Diferente do mapa de exames, aqui não há grade de posições: a cirurgia tem
    hora de início e DURAÇÃO PREVISTA, então cada aviso vira um bloco que ocupa
    várias faixas. E cirurgias da mesma sala se sobrepõem de verdade neste
    hospital, então a sala se divide em subcolunas (ver montar_grade).
    """
    centro = _recurso(request.args.get("centro"))
    sala = _recurso(request.args.get("sala"))

    hoje = date.today()
    de = _data(request.args.get("de"), hoje)
    ate = _data(request.args.get("ate"), de)
    if ate < de:
        ate = de
    if (ate - de).days > MAX_DIAS_CIRURGIA:
        ate = de + timedelta(days=MAX_DIAS_CIRURGIA)

    # A sala manda no centro: escolher "SALA OP 03" e deixar o centro em outro
    # valor daria tela vazia sem explicar por quê.
    salas = mv_cirurgia_mapa.salas(centro)
    if sala and not any(str(s["COD"]) == sala for s in salas):
        sala = None

    prestador = _recurso(request.args.get("prestador"))
    medicos = mv_cirurgia_mapa.cirurgioes(de, ate, centro, sala)
    if prestador and not any(str(m["COD"]) == prestador for m in medicos):
        prestador = None

    situacoes = request.args.getlist("situacao") or list(
        mv_cirurgia_mapa.SITUACOES_PADRAO)
    situacoes = [s for s in situacoes if s in mv_cirurgia_mapa.SITUACOES]

    linhas = mv_cirurgia_mapa.avisos(de, ate, centro=centro, sala=sala,
                                     prestador=prestador, situacoes=situacoes)
    dias = mv_cirurgia_mapa.montar_grade(linhas, salas)

    por_situacao = {}
    for r in linhas:
        por_situacao[r["SITUACAO"]] = por_situacao.get(r["SITUACAO"], 0) + 1

    # Ocupação do período: média dos dias que têm grade (dia só com avisos sem
    # hora não tem janela, e puxaria a média para zero sem motivo).
    com_grade = [d["ocupacao"] for d in dias if d["colunas"]]
    ocupacao = round(sum(com_grade) / len(com_grade)) if com_grade else None

    return render_template(
        "central/cirurgia.html",
        dias=dias, centros=mv_cirurgia_mapa.centros(), salas=salas, medicos=medicos,
        situacoes_todas=mv_cirurgia_mapa.SITUACOES, por_situacao=por_situacao,
        duracao=mv_cirurgia_mapa.duracao,
        filtros={"centro": centro or "", "sala": sala or "",
                 "prestador": prestador or "", "situacao": situacoes,
                 "de": de.isoformat(), "ate": ate.isoformat()},
        hoje=hoje, total=len(linhas), ocupacao=ocupacao,
        minutos=sum(r["MINUTOS"] for r in linhas),
        periodo=_data_extenso(de) if de == ate
                else f"{_data_extenso(de)} a {_data_extenso(ate)}",
        dia_ant=(de - timedelta(days=1)).isoformat(),
        dia_pos=(de + timedelta(days=1)).isoformat(),
    )
