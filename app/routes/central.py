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
from urllib.parse import urlencode
from datetime import date, datetime, timedelta

from flask import Blueprint, jsonify, render_template, request, session

from app.utils.decorators import login_required, perfil_required
from app.utils import mv_central, mv_cirurgia_mapa

bp = Blueprint("central", __name__)

MAX_DIAS = 62   # dois meses: além disso o mapa vira uma parede de células


def _recursos(nome):
    """Vários códigos da URL (?sala=1&sala=3): filtros de seleção múltipla."""
    return [v.strip() for v in request.args.getlist(nome) if (v or "").strip().isdigit()]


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
@perfil_required("Central")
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
@perfil_required("Central")
def escala_itens(cd_escala):
    """Exames aceitos por uma escala, com o tempo de máquina de cada um."""
    return jsonify({"itens": mv_central.itens_da_escala(cd_escala)})


@bp.route("/central/mapa")
@login_required
@perfil_required("Central")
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
@perfil_required("Central")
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
@perfil_required("Central")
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
@perfil_required("MapaCirurgico")
def cirurgia():
    """Mapa cirúrgico: salas no eixo X, horário no Y, um quadro por dia.

    Diferente do mapa de exames, aqui não há grade de posições: a cirurgia tem
    hora de início e DURAÇÃO PREVISTA, então cada aviso vira um bloco que ocupa
    várias faixas. E cirurgias da mesma sala se sobrepõem de verdade neste
    hospital, então a sala se divide em subcolunas (ver montar_grade).
    """
    # Filtros de seleção múltipla: ?centro=1&centro=2, ?sala=…, ?esp=…, ?prestador=…
    centro = _recursos("centro")
    sala = _recursos("sala")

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
    # Salas escondidas em Configurações › Salas do mapa saem da grade, do
    # filtro e da contagem. Falha na leitura não esconde nada.
    ocultas = set()
    try:
        from app.utils import mapa_salas
        from app.utils.database import get_mysql_connection
        _c = get_mysql_connection(); _cur = _c.cursor()
        try:
            ocultas = mapa_salas.ocultas(_cur)
            _c.commit()
        finally:
            _cur.close(); _c.close()
    except Exception as e:
        print(f"[MAPA] salas ocultas não lidas: {e}")
    salas = [s for s in salas if int(s["COD"]) not in ocultas]
    sala = [x for x in sala if any(str(s["COD"]) == x for s in salas)]

    especialidades = mv_cirurgia_mapa.especialidades(de, ate, centro, sala)
    esp = [x for x in _recursos("esp") if any(str(e["COD"]) == x for e in especialidades)]

    medicos = mv_cirurgia_mapa.cirurgioes(de, ate, centro, sala, especialidade=esp)
    prestador = [x for x in _recursos("prestador") if any(str(m["COD"]) == x for m in medicos)]

    situacoes = request.args.getlist("situacao") or list(
        mv_cirurgia_mapa.SITUACOES_PADRAO)
    situacoes = [s for s in situacoes if s in mv_cirurgia_mapa.SITUACOES]

    linhas = mv_cirurgia_mapa.avisos(de, ate, centro=centro, sala=sala,
                                     prestador=prestador, situacoes=situacoes,
                                     especialidade=esp)
    linhas = [r for r in linhas if r.get("SALA") is None or int(r["SALA"]) not in ocultas]

    # Etapa do SGC (cor da borda) e OPME, quando a cirurgia tem solicitação.
    fases = fases_sgc(linhas)
    for r in linhas:
        f = fases.get(r["COD"])
        r["FASE"] = f
        if f and f["opme"] and "opme" not in r["ALERTAS"]:
            r["ALERTAS"].append("opme")
        r["ALERTAS_TXT"] = [mv_cirurgia_mapa.ALERTAS[a][0] for a in r["ALERTAS"]]

    # Horários bloqueados (fora do funcionamento da sala e interdições).
    func = mv_cirurgia_mapa.funcionamento(de, ate)
    interd = mv_cirurgia_mapa.interdicoes(de, ate)
    cods = [int(s["COD"]) for s in salas]
    bloqueios, d_ = {}, de
    while d_ <= ate:
        bloqueios[d_] = mv_cirurgia_mapa.bloqueios_do_dia(d_, cods, func, interd)
        d_ += timedelta(days=1)
    # Salas escolhidas: a grade fica só com elas.
    salas_grade = [s for s in salas if str(s["COD"]) in sala] if sala else salas
    dias = mv_cirurgia_mapa.montar_grade(linhas, salas_grade, todas_salas=not (sala or prestador or esp),
                                         bloqueios=bloqueios)
    visao = "linha" if request.args.get("visao") == "linha" else "grade"
    fases_legenda = {}
    for r in linhas:
        if r.get("FASE"):
            fases_legenda[r["FASE"]["status"]] = r["FASE"]["cor"]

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
        especialidades=especialidades,
        # Opções dos filtros de várias escolhas: (código, texto).
        opc={"esp": [(str(e["COD"]), f'{(e["NOME"] or "").title()} ({e["QT"]})') for e in especialidades],
             "centro": [(str(c["COD"]), c["NOME"]) for c in mv_cirurgia_mapa.centros()],
             "sala": [(str(x["COD"]), x["NOME"]) for x in salas],
             "prestador": [(str(m["COD"]), m["NOME"]) for m in medicos]},
        situacoes_todas=mv_cirurgia_mapa.SITUACOES, por_situacao=por_situacao,
        duracao=mv_cirurgia_mapa.duracao,
        filtros={"centro": centro, "sala": sala,
                 "prestador": prestador, "esp": esp, "situacao": situacoes,
                 "de": de.isoformat(), "ate": ate.isoformat(),
                 # Os filtros escolhidos, prontos para os links (navegação de dia,
                 # visão, calendário, painel): ?centro=1&centro=2&sala=…
                 "fq": urlencode([(k, v) for k, vs in (("centro", centro), ("sala", sala),
                                                       ("esp", esp), ("prestador", prestador))
                                  for v in vs])},
        hoje=hoje, total=len(linhas), ocupacao=ocupacao,
        minutos=sum(r["MINUTOS"] for r in linhas),
        periodo=_data_extenso(de) if de == ate
                else f"{_data_extenso(de)} a {_data_extenso(ate)}",
        visao=visao, resumo=mv_cirurgia_mapa.resumo(linhas), alertas_def=mv_cirurgia_mapa.ALERTAS,
        fases_legenda=fases_legenda, pode_mv=_pode_acoes_mv(),
        pode_sga=_pode_mexer_sga(), pode_historico=_tem_modulo("Historico"),
        dia_ant=(de - timedelta(days=1)).isoformat(),
        dia_pos=(de + timedelta(days=1)).isoformat(),
    )


@bp.route("/central/cirurgia/calendario")
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_calendario():
    """Cirurgias por dia de um mês (?mes=AAAA-MM), com os filtros do mapa —
    alimenta o calendário que abre ao clicar na data."""
    try:
        ano, mes = (int(x) for x in (request.args.get("mes") or "").split("-")[:2])
        ini = date(ano, mes, 1)
    except (ValueError, TypeError):
        hoje = date.today()
        ini = date(hoje.year, hoje.month, 1)
    fim = (ini.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)

    situacoes = [s for s in (request.args.getlist("situacao")
                             or list(mv_cirurgia_mapa.SITUACOES_PADRAO))
                 if s in mv_cirurgia_mapa.SITUACOES]
    ocultas = set()
    try:
        from app.utils import mapa_salas
        from app.utils.database import get_mysql_connection
        _c = get_mysql_connection(); _cur = _c.cursor()
        try:
            ocultas = mapa_salas.ocultas(_cur)
            _c.commit()
        finally:
            _cur.close(); _c.close()
    except Exception as e:
        print(f"[MAPA] salas ocultas não lidas: {e}")

    dias = mv_cirurgia_mapa.por_dia(
        ini, fim, centro=_recursos("centro"), sala=_recursos("sala"),
        prestador=_recursos("prestador"), situacoes=situacoes, ocultas=ocultas,
        especialidade=_recursos("esp"))
    return jsonify(mes=ini.strftime("%Y-%m"), dias=dias)


# Tela de card → módulo do perfil que a abre (o link só aparece para quem entra).
_MODULO_TELA = {"autorizacao": "Autorizacao", "autorizacao_sus": "Autorizacao",
                "autorizacao_orientador": "AutorizacaoOrientador",
                "autorizacao_sus_orientador": "AutorizacaoOrientador"}


@bp.route("/central/cirurgia/busca")
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_busca():
    """Cirurgias de um paciente (nome, prontuário ou nº do aviso) em qualquer
    data — a busca do mapa indica os dias fora do período aberto."""
    termo = (request.args.get("q") or "").strip()
    saida = []
    for r in mv_cirurgia_mapa.buscar_paciente(termo):
        ini = r["INICIO"]
        saida.append({
            "aviso": r["COD"], "dia": ini.date().isoformat(),
            "quando": f"{_DIAS_SEMANA[ini.weekday()]} {ini.strftime('%d/%m/%Y')}"
                      + ("" if (ini.hour, ini.minute) == (0, 0) else ini.strftime(" %H:%M")),
            "paciente": r.get("PACIENTE") or "", "cod": r.get("CD_PACIENTE") or "",
            "sala": r.get("SALA_NOME") or "", "medico": r.get("CIRURGIAO") or "",
            "situacao": r["SITUACAO"], "situacao_nome": r["SITUACAO_NOME"],
        })
    return jsonify({"termo": termo, "itens": saida,
                    "limite": len(saida) >= mv_cirurgia_mapa.BUSCA_LIMITE})


@bp.route("/central/cirurgia/aviso/<int:cd_aviso>/relacoes")
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_relacoes(cd_aviso):
    """O que está ligado a uma cirurgia do mapa, para a gaveta de detalhes.

    Só o que está ligado de verdade: a solicitação que tem este aviso
    (solicitacoes.CirurgiaISN) ou este atendimento do MV. O vínculo "pelo
    paciente" (qualquer solicitação do mesmo prontuário) saiu: quem via achava
    que o aviso era daquela solicitação, quando ele foi feito no MV.
    """
    from flask import session
    from app.utils.database import get_mysql_connection

    def _int(v):
        try:
            return int(str(v).strip())
        except (TypeError, ValueError):
            return None

    cd_paciente = _int(request.args.get("pac"))
    atendimento = _int(request.args.get("atend"))

    solicitacoes, modulos, bloqueadas = [], set(), set()
    try:
        db = get_mysql_connection()
        cur = db.cursor(dictionary=True)
        try:
            if session.get("perfil_id"):
                cur.execute("SELECT Modulo FROM perfil_modulo WHERE PerfilID=%s", (session["perfil_id"],))
                modulos = {r["Modulo"] for r in cur.fetchall()}
                try:
                    from app.utils.menus import telas_bloqueadas
                    bloqueadas = set(telas_bloqueadas(session["perfil_id"]))
                except Exception:
                    pass
            cur.execute("""
                SELECT s.SolicitacaoID,
                       MIN(s.DataSolicitacao) DataSolicitacao, MAX(s.DataCirurgia) DataCirurgia,
                       GROUP_CONCAT(DISTINCT s.ProcedimentoNome ORDER BY s.ProcedimentoNome SEPARATOR ' + ') Procedimentos,
                       MAX(s.MedicoNome) MedicoNome, MAX(s.ConvenioNome) ConvenioNome, MAX(s.PacienteID) PacienteID,
                       MAX(s.PacienteNome) PacienteNome,
                       MAX(CASE WHEN s.CirurgiaISN = %(av)s THEN 3
                                WHEN %(at)s IS NOT NULL AND s.Atendimento = %(at)s THEN 2
                                ELSE 1 END) Vinculo
                  FROM solicitacoes s
                 WHERE s.CirurgiaISN = %(av)s
                    OR (%(at)s IS NOT NULL AND s.Atendimento = %(at)s)
                 GROUP BY s.SolicitacaoID
                 ORDER BY Vinculo DESC, DataSolicitacao DESC
                 LIMIT 10""", {"av": cd_aviso, "at": atendimento})
            solicitacoes = cur.fetchall()
            for s in solicitacoes:
                sid = s["SolicitacaoID"]
                cur.execute("""SELECT a.AutorizacaoID, a.StatusID, st.StatusNome
                                 FROM autorizacao a LEFT JOIN statusautorizacao st ON st.StatusID = a.StatusID
                                WHERE a.SolicitacaoID = %s""", (sid,))
                aut = cur.fetchone() or {}
                cur.execute("SELECT COUNT(*) n FROM anexossolicitacao WHERE AnexoSolicitacaoID LIKE %s",
                            (f"{sid}-%",))
                n_anexos = cur.fetchone()["n"]
                cur.execute("""SELECT COUNT(*) n FROM pendencias_autorizacao
                                WHERE SolicitacaoID = %s AND (Concluido IS NULL OR Concluido = 0)""", (sid,))
                n_pend = cur.fetchone()["n"]
                cur.execute("""SELECT NumeroMV, ValorTotal, Status FROM orcamentos_gerados
                                WHERE SolicitacaoID = %s ORDER BY CriadoEm DESC LIMIT 1""", (sid,))
                orc = cur.fetchone()

                acoes = []
                if "Historico" in modulos:
                    acoes.append({"rotulo": "Abrir solicitação", "icone": "fa-folder-open",
                                  "url": f"/historico/{sid}",
                                  "dica": "Resumo, etapas, comentários, auditoria e anexos"})
                if modulos & {"Autorizacao", "AutorizacaoOrientador"}:
                    from app.routes.lembretes import _destino_do_card
                    url, _st, tela = _destino_do_card(cur, sid)
                    mod = _MODULO_TELA.get(tela, "Autorizacao")
                    if url and mod in modulos and (tela or "autorizacao") not in bloqueadas:
                        acoes.append({"rotulo": "Ver na etapa atual", "icone": "fa-list-check", "url": url,
                                      "dica": "Abre o card na tela de autorização em que ele está"})
                if modulos & {"Opme", "OpmeSetor"}:
                    acoes.append({"rotulo": "Pedir OPME", "icone": "fa-screwdriver-wrench",
                                  "url": f"/opme/novo?solicitacao={sid}&voltar=/central/cirurgia"})
                if "Orcamentos" in modulos and not orc:
                    acoes.append({"rotulo": "Gerar orçamento", "icone": "fa-file-invoice-dollar",
                                  "url": f"/orcamento/novo?solicitacao={sid}&voltar=/central/cirurgia"})
                s.update({
                    "Status": aut.get("StatusNome") or "",
                    "Anexos": int(n_anexos or 0), "Pendencias": int(n_pend or 0),
                    # Valor só para quem tem o módulo de orçamentos.
                    "Orcamento": ({"numero": orc["NumeroMV"], "valor": float(orc["ValorTotal"] or 0),
                                   "status": orc["Status"]} if orc and "Orcamentos" in modulos else None),
                    "VinculoNome": {3: "pelo aviso", 2: "pelo atendimento", 1: "pelo paciente"}[int(s["Vinculo"])],
                    "Acoes": acoes,
                })
                for k in ("DataSolicitacao", "DataCirurgia"):
                    s[k] = s[k].strftime("%d/%m/%Y") if s.get(k) else ""
        finally:
            cur.close()
            db.close()
    except Exception as e:
        print(f"[MAPA] relações do aviso {cd_aviso}: {e}")
        return jsonify({"erro": "Não foi possível ler as solicitações do SGI."}), 500

    outras = [{"aviso": r["COD"], "data": r["DATA"], "situacao": r["SITUACAO_NOME"],
               "sit": r["SITUACAO"], "sala": r.get("SALA_NOME") or "",
               "proc": r.get("PROCEDIMENTOS") or ""}
              for r in mv_cirurgia_mapa.outras_do_paciente(cd_paciente, excluir=cd_aviso)]
    return jsonify({"solicitacoes": solicitacoes, "outras_cirurgias": outras})


# ==========================================================================
# Mapa cirúrgico — recursos portados do mapa do Intelectah
# ==========================================================================
def _ocultas():
    """Salas escondidas em Configurações › Salas do mapa (falha = nenhuma)."""
    try:
        from app.utils import mapa_salas
        from app.utils.database import get_mysql_connection
        c = get_mysql_connection(); cur = c.cursor()
        try:
            r = mapa_salas.ocultas(cur)
            c.commit()
            return r
        finally:
            cur.close(); c.close()
    except Exception as e:
        print(f"[MAPA] salas ocultas não lidas: {e}")
        return set()


def _pode_acoes_mv():
    """Quem pode gravar no MV pelo mapa: módulo próprio (só Administrador nasce com ele)."""
    return _tem_modulo("MapaCirurgicoAcoes")


def _pode_mexer_sga():
    """Quem cuida das solicitações mexe nelas pelo mapa (etapa, pendência, nota,
    pré-internação, agendar em horário vazio). Quem só tem o módulo do mapa, como
    o Anestesista, consulta tudo e não altera nada."""
    return any(_tem_modulo(m) for m in ("Solicitacao", "Autorizacao", "AutorizacaoOrientador"))


def _tem_modulo(modulo):
    """O perfil logado tem o módulo (para ações dentro de uma tela já liberada)."""
    from flask import session
    from app.utils.database import get_mysql_connection
    pid = session.get("perfil_id")
    if not pid:
        return False
    try:
        c = get_mysql_connection(); cur = c.cursor()
        try:
            cur.execute("SELECT 1 FROM perfil_modulo WHERE PerfilID=%s AND Modulo=%s", (pid, modulo))
            return cur.fetchone() is not None
        finally:
            cur.close(); c.close()
    except Exception:
        return False


# Cor de cada etapa do SGC no bloco (borda esquerda), como a "fase" do Intelectah.
CORES_FASE = {
    12: "#16a34a",  # Liberada
    14: "#15803d",  # Cirurgia Agendada
    20: "#166534",  # Cirurgia Confirmada
    15: "#86efac",  # Cirurgia Realizada
    9: "#111827", 10: "#374151",            # Autorizada (parcial)
    31: "#f59e0b", 32: "#6b7280",           # Na operadora / Autorizado Max Day Oftalmo
    28: "#9333ea", 29: "#a21caf",           # Em cotação / Cotação finalizada
    30: "#f97316",                          # Validação OPME
    6: "#2563eb", 22: "#1d4ed8",            # Em análise / Aguardando Unimed
    7: "#dc2626", 8: "#ea580c", 11: "#b91c1c",  # Pendente / Exigência / Negada
    16: "#9ca3af", 17: "#9ca3af", 18: "#9ca3af", 24: "#9ca3af",
}


def fases_sgc(linhas):
    """Etapa do SGC de cada aviso do mapa: {cd_aviso: {...}}.

    A ligação é pelo aviso (solicitacoes.CirurgiaISN) ou pelo atendimento do
    MV — como na gaveta de relações. Também diz se o pedido passou por OPME
    (Em cotação / Cotação finalizada / Validação OPME) para o ícone do bloco."""
    from app.utils.database import get_mysql_connection
    por_aviso, por_atend = {}, {}
    for r in linhas:
        por_aviso[str(r["COD"])] = r["COD"]
        if r.get("ATENDIMENTO"):
            por_atend[str(r["ATENDIMENTO"])] = r["COD"]
    if not linhas:
        return {}
    out = {}
    try:
        c = get_mysql_connection(); cur = c.cursor(dictionary=True)
        try:
            marc_av = ",".join(["%s"] * len(por_aviso))
            marc_at = ",".join(["%s"] * len(por_atend)) or "NULL"
            cur.execute(f"""
                SELECT s.SolicitacaoID, MAX(s.CirurgiaISN) ISN, MAX(s.Atendimento) ATEND,
                       a.StatusID, st.StatusNome,
                       MAX(h.StatusID IN (28, 29, 30)) OPME
                  FROM solicitacoes s
                  JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                  LEFT JOIN statusautorizacao st ON st.StatusID = a.StatusID
                  LEFT JOIN autorizacaostatushistorico h ON h.SolicitacaoID = s.SolicitacaoID
                 WHERE s.CirurgiaISN IN ({marc_av}) OR s.Atendimento IN ({marc_at})
                 GROUP BY s.SolicitacaoID, a.StatusID, st.StatusNome""",
                        (*por_aviso.keys(), *por_atend.keys()))
            for r in cur.fetchall():
                cod = por_aviso.get(str(r["ISN"] or "")) or por_atend.get(str(r["ATEND"] or ""))
                if cod is None or cod in out:
                    continue
                out[cod] = {"sid": r["SolicitacaoID"], "status_id": r["StatusID"],
                            "status": r["StatusNome"] or "", "opme": bool(r["OPME"]),
                            "cor": CORES_FASE.get(r["StatusID"], "#64748b")}
        finally:
            cur.close(); c.close()
    except Exception as e:
        print(f"[MAPA] etapas do SGC não lidas: {e}")
    return out


@bp.route("/central/cirurgia/livres")
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_livres():
    """Busca de horário livre (aba Filtros avançados do Intelectah)."""
    hoje = date.today()
    de = _data(request.args.get("de"), hoje)
    ate = _data(request.args.get("ate"), de + timedelta(days=6))
    if ate < de:
        ate = de
    ate = min(ate, de + timedelta(days=31))
    try:
        dur = int(request.args.get("duracao") or 60)
    except ValueError:
        dur = 60
    dur = max(15, min(dur, 12 * 60))
    periodos = [p for p in request.args.getlist("periodo") if p in mv_cirurgia_mapa.PERIODOS]
    dias = [int(d) for d in request.args.getlist("dia") if d.isdigit() and 1 <= int(d) <= 7]
    res = mv_cirurgia_mapa.horarios_livres(
        de, ate, dur, centro=_recurso(request.args.get("centro")),
        sala=_recurso(request.args.get("sala")), periodos=periodos or None,
        dias_semana=dias or None, ocultas=_ocultas())
    return jsonify(dias=res, duracao=dur)


@bp.route("/central/cirurgia/opcoes")
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_opcoes():
    """Listas das ações (motivos, salas, etapas) e se a pessoa pode gravar no MV."""
    from app.utils import mv_mapa_acoes
    from app.utils.database import get_mysql_connection
    etapas = []
    try:
        c = get_mysql_connection(); cur = c.cursor(dictionary=True)
        try:
            cur.execute("""SELECT StatusID, StatusNome FROM statusautorizacao
                            WHERE Ativo = 1 AND (StatusCategoria IS NULL OR StatusCategoria = ''
                                                 OR StatusCategoria = 'cirurgia')
                            ORDER BY StatusID""")
            etapas = cur.fetchall()
        finally:
            cur.close(); c.close()
    except Exception as e:
        print(f"[MAPA] etapas: {e}")
    return jsonify(motivos=mv_mapa_acoes.motivos(),
                   salas=[{"cod": s["COD"], "nome": s["NOME"], "centro": s["CENTRO"]}
                          for s in mv_cirurgia_mapa.salas() if int(s["COD"]) not in _ocultas()],
                   etapas=etapas, pode_mv=_pode_acoes_mv(),
                   gravacao_mv=mv_mapa_acoes.gravacao_habilitada())


def _resposta_acao(cd_aviso, nome, res, erro, detalhe):
    if erro:
        return jsonify(ok=False, erro=erro), 400
    if res.get("gravado"):
        try:
            from app.routes.auditoria import auditar_acao
            auditar_acao(modulo="Mapa cirúrgico", acao=nome.upper(),
                         descricao=f"{res['aviso']} {detalhe}".strip(), cirurgia_id=cd_aviso, origem="SGC")
        except Exception as e:
            print(f"[MAPA] auditoria de {nome}: {e}")
    return jsonify(ok=True, **res)


@bp.route("/central/cirurgia/aviso/<int:cd_aviso>/observacao", methods=["GET", "POST"])
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_observacao(cd_aviso):
    """Observação do aviso no MV: ler para editar e gravar (só se não realizada)."""
    from app.utils import mv_mapa_acoes as acoes
    if request.method == "GET":
        obs = acoes.observacao(cd_aviso)
        if obs is None:
            return jsonify(ok=False, erro="Aviso não encontrado no MV."), 404
        return jsonify(ok=True, **obs)
    if not _pode_acoes_mv():
        return jsonify(ok=False, erro="Seu perfil não pode alterar cirurgias no MV "
                                      "(módulo “Ações no mapa cirúrgico”)."), 403
    texto = ((request.get_json(silent=True) or {}).get("observacao") or "").strip()
    res, erro = acoes.alterar_observacao(cd_aviso, texto)
    return _resposta_acao(cd_aviso, "observacao", res or {}, erro, texto[:200])


@bp.route("/central/cirurgia/aviso/<int:cd_aviso>/<acao>", methods=["POST"])
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_acao_mv(cd_aviso, acao):
    """Trocar horário/sala, alterar duração, suspender ou cancelar no MV."""
    from app.utils import mv_mapa_acoes as acoes
    if acao not in ("transferir", "duracao", "suspender", "cancelar"):
        return jsonify(ok=False, erro="Ação desconhecida."), 404
    if not _pode_acoes_mv():
        return jsonify(ok=False, erro="Seu perfil não pode alterar cirurgias no MV "
                                      "(módulo “Ações no mapa cirúrgico”)."), 403
    d = request.get_json(silent=True) or {}
    obs = (d.get("observacao") or "").strip()
    if acao == "transferir":
        try:
            inicio = datetime.strptime(f"{d.get('data')} {d.get('hora')}", "%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            return jsonify(ok=False, erro="Informe data e hora."), 400
        res, erro = acoes.transferir(cd_aviso, inicio, d.get("minutos"), d.get("sala"),
                                     d.get("motivo"), ignorar_conflito=bool(d.get("confirmado")))
    elif acao == "duracao":
        res, erro = acoes.alterar_duracao(cd_aviso, d.get("minutos"), d.get("motivo"))
    elif acao == "suspender":
        res, erro = acoes.suspender(cd_aviso, d.get("motivo"), obs)
        if not erro and (res or {}).get("gravado"):
            # Suspensa no MV: a guia do aviso vai para Cirurgia Suspensa (40) no SGI.
            from app.utils import mv_status_cirurgia
            motivo = next((m["nome"] for m in acoes.motivos().get("suspensao", [])
                           if str(m["cod"]) == str(d.get("motivo"))), "")
            usuario = session.get("user") or {}
            try:
                movidas = mv_status_cirurgia.suspender_guias(
                    cd_aviso, motivo, obs, session.get("usuario_id") or usuario.get("UsuarioID"),
                    usuario.get("Nome") or "")
                res["guias"] = movidas
                if movidas:
                    res["aviso"] += f" Guia {', '.join(movidas)} em Cirurgia Suspensa no SGI."
                else:
                    res["aviso"] += " Nenhuma guia do SGI ligada a este aviso para mover."
            except Exception as e:
                print(f"[MAPA] suspender {cd_aviso}: guia não movida: {e}")
                res["aviso"] += (f" ATENÇÃO: suspensa no MV, mas a guia não foi para Cirurgia Suspensa"
                                 f" no SGI ({e}). Mova manualmente.")
    else:
        res, erro = acoes.cancelar(cd_aviso, d.get("motivo"), obs)
    return _resposta_acao(cd_aviso, acao, res or {}, erro, obs)


@bp.route("/central/cirurgia/rastreio/<solicitacao_id>")
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_rastreio(solicitacao_id):
    """Linha do tempo das etapas da solicitação ("Rastrear pedido")."""
    from app.utils.database import get_mysql_connection
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        cur.execute("""SELECT h.StatusHistoricoID, h.StatusID, st.StatusNome, h.DataRegistro, h.Comentario
                         FROM autorizacaostatushistorico h
                         LEFT JOIN statusautorizacao st ON st.StatusID = h.StatusID
                        WHERE h.SolicitacaoID = %s
                        ORDER BY h.Posicao, h.DataRegistro""", (solicitacao_id,))
        etapas = [{"id": r["StatusHistoricoID"], "status_id": r["StatusID"], "status": r["StatusNome"] or "",
                   "data": r["DataRegistro"].strftime("%d/%m/%Y %H:%M") if r["DataRegistro"] else "",
                   "comentario": r["Comentario"] or ""} for r in cur.fetchall()]
        cur.execute("""SELECT MAX(PacienteNome) p, GROUP_CONCAT(DISTINCT ProcedimentoNome SEPARATOR ' + ') pr,
                              MAX(MedicoNome) m FROM solicitacoes WHERE SolicitacaoID=%s""", (solicitacao_id,))
        cab = cur.fetchone() or {}
    finally:
        cur.close(); c.close()
    return jsonify(etapas=etapas, paciente=cab.get("p") or "", procedimento=cab.get("pr") or "",
                   medico=cab.get("m") or "")


def _ensure_pre_internacao(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS mapa_pre_internacao (
            CdAviso INT NOT NULL PRIMARY KEY,
            Anestesista VARCHAR(120) NULL,
            Instrumentador VARCHAR(120) NULL,
            FornecedorOpme VARCHAR(120) NULL,
            Circulante VARCHAR(120) NULL,
            Quarto VARCHAR(30) NULL,
            TipoLeito VARCHAR(60) NULL,
            Observacoes VARCHAR(500) NULL,
            AtualizadoPor VARCHAR(120) NULL,
            AtualizadoEm DATETIME NULL
        ) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")


_CAMPOS_PRE = ("Anestesista", "Instrumentador", "FornecedorOpme", "Circulante", "Quarto",
               "TipoLeito", "Observacoes")


@bp.route("/central/cirurgia/aviso/<int:cd_aviso>/pre_internacao", methods=["GET", "POST"])
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_pre_internacao(cd_aviso):
    """Pré-internação (equipe de sala, OPME, quarto). Fica no SGC: o MV não
    tem onde guardar instrumentador/circulante no aviso."""
    from flask import session
    from app.utils.database import get_mysql_connection
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        _ensure_pre_internacao(cur)
        if request.method == "POST":
            if not _pode_mexer_sga():
                return jsonify(ok=False, erro="Seu perfil só consulta o mapa."), 403
            d = request.get_json(silent=True) or {}
            vals = [str(d.get(k) or "").strip()[:500 if k == "Observacoes" else 120] or None for k in _CAMPOS_PRE]
            u = session.get("user")
            quem = session.get("UsuarioNome") or (u.get("Nome") if isinstance(u, dict) else u) or ""
            cur.execute(f"""
                INSERT INTO mapa_pre_internacao (CdAviso, {", ".join(_CAMPOS_PRE)}, AtualizadoPor, AtualizadoEm)
                VALUES (%s, {", ".join(["%s"] * len(_CAMPOS_PRE))}, %s, NOW())
                ON DUPLICATE KEY UPDATE {", ".join(f"{k}=VALUES({k})" for k in _CAMPOS_PRE)},
                                        AtualizadoPor=VALUES(AtualizadoPor), AtualizadoEm=NOW()""",
                        (cd_aviso, *vals, str(quem)[:120]))
            c.commit()
        cur.execute("SELECT * FROM mapa_pre_internacao WHERE CdAviso=%s", (cd_aviso,))
        r = cur.fetchone() or {}
        c.commit()
    finally:
        cur.close(); c.close()
    if r.get("AtualizadoEm"):
        r["AtualizadoEm"] = r["AtualizadoEm"].strftime("%d/%m/%Y %H:%M")
    return jsonify(ok=True, dados=r)


@bp.route("/central/cirurgia/liberadas")
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_liberadas():
    """Solicitações na etapa Liberada (12) ou Cirurgia Suspensa (40, reagendar),
    prontas para virar aviso — para agendar clicando num horário vazio do mapa."""
    if not _pode_mexer_sga():
        return jsonify(ok=False, erro="Seu perfil só consulta o mapa.", itens=[]), 403
    from app.utils.database import get_mysql_connection
    q = (request.args.get("q") or "").strip()
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        sql = """SELECT s.SolicitacaoID, MAX(s.PacienteNome) Paciente, MAX(s.MedicoNome) Medico,
                        MAX(s.ConvenioNome) Convenio,
                        GROUP_CONCAT(DISTINCT s.ProcedimentoNome SEPARATOR ' + ') Procedimentos
                   FROM solicitacoes s JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                  WHERE a.StatusID IN (12, 40)
                    AND COALESCE(s.Marca, '') <> 'NEOH STAND BY'"""
        p = []
        if q:
            sql += " AND (s.PacienteNome LIKE %s OR s.MedicoNome LIKE %s OR s.SolicitacaoID LIKE %s)"
            p = [f"%{q}%"] * 3
        sql += " GROUP BY s.SolicitacaoID ORDER BY MAX(s.DataSolicitacao) LIMIT 50"
        cur.execute(sql, p)
        return jsonify(itens=cur.fetchall())
    finally:
        cur.close(); c.close()


@bp.route("/central/cirurgia/aviso/<int:cd_aviso>/resumo")
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_resumo(cd_aviso):
    """Resumo imprimível da cirurgia ("Imprimir resumo")."""
    dia = _data(request.args.get("dia"), date.today())
    linhas = [r for r in mv_cirurgia_mapa.avisos(dia, dia, situacoes=tuple(mv_cirurgia_mapa.SITUACOES))
              if int(r["COD"]) == cd_aviso]
    if not linhas:
        return render_template("central/cirurgia_resumo.html", c=None, cd_aviso=cd_aviso)
    r = linhas[0]
    fase = fases_sgc([r]).get(r["COD"])
    pre = {}
    try:
        from app.utils.database import get_mysql_connection
        c = get_mysql_connection(); cur = c.cursor(dictionary=True)
        try:
            _ensure_pre_internacao(cur)
            cur.execute("SELECT * FROM mapa_pre_internacao WHERE CdAviso=%s", (cd_aviso,))
            pre = cur.fetchone() or {}
            c.commit()
        finally:
            cur.close(); c.close()
    except Exception as e:
        print(f"[MAPA] pré-internação no resumo: {e}")
    return render_template("central/cirurgia_resumo.html", c=r, fase=fase, pre=pre, cd_aviso=cd_aviso,
                           alertas=[mv_cirurgia_mapa.ALERTAS[a][0] for a in r["ALERTAS"]],
                           agora=datetime.now())


@bp.route("/central/cirurgia/relatorios")
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_relatorios():
    """Portal de relatórios do mapa cirúrgico (como o do Intelectah), do MV."""
    from app.utils import mv_mapa_relatorios as rel
    hoje = date.today()
    de = _data(request.args.get("de"), hoje.replace(day=1))
    ate = _data(request.args.get("ate"), hoje)
    if ate < de:
        ate = de
    ate = min(ate, de + timedelta(days=186))      # meio ano basta e segura o MV
    chave = request.args.get("r") or "ocupacao"
    if chave not in rel.FUNCOES:
        chave = "ocupacao"
    centro = _recurso(request.args.get("centro"))
    dados = rel.gerar(chave, de, ate, centro=centro, ocultas=_ocultas())

    if request.args.get("formato") == "csv":
        import csv, io
        from flask import Response
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow([dados["titulo"], f"{de:%d/%m/%Y} a {ate:%d/%m/%Y}"])
        w.writerow([])
        w.writerow(dados["colunas"])
        w.writerows(dados["linhas"])
        nome = f"mapa-{chave}-{de:%Y%m%d}-{ate:%Y%m%d}.csv"
        # BOM: o Excel em português só reconhece o UTF-8 (acentos) com ele.
        return Response("﻿" + buf.getvalue(), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{nome}"'})

    return render_template("central/cirurgia_relatorios.html", rel=dados, chave=chave,
                           relatorios=rel.RELATORIOS, centros=mv_cirurgia_mapa.centros(),
                           filtros={"de": de.isoformat(), "ate": ate.isoformat(), "centro": centro or ""},
                           periodo=f"{de:%d/%m/%Y} a {ate:%d/%m/%Y}")


@bp.route("/central/cirurgia/painel")
@login_required
@perfil_required("MapaCirurgico")
def cirurgia_painel():
    """Painel: cirurgias agendadas × realizadas no período, por especialidade,
    e quantas delas o SGA agendou (app/utils/painel_cirurgias.py)."""
    from app.utils import painel_cirurgias
    hoje = date.today()
    de = _data(request.args.get("de"), hoje.replace(day=1))
    ate = _data(request.args.get("ate"), (hoje.replace(day=28) + timedelta(days=4)).replace(day=1)
                - timedelta(days=1))
    if ate < de:
        ate = de
    ate = min(ate, de + timedelta(days=186))      # meio ano basta e segura o MV
    centro = _recurso(request.args.get("centro"))
    especialidades = mv_cirurgia_mapa.especialidades(de, ate, centro)
    esp = _recurso(request.args.get("esp"))
    if esp and not any(str(e["COD"]) == esp for e in especialidades):
        esp = None
    d = painel_cirurgias.dados(de, ate, especialidade=esp, centro=centro, ocultas=_ocultas())
    maior = max([v["agendadas"] for _k, v in d["por_dia"]] + [1])
    return render_template(
        "central/cirurgia_painel.html", d=d, maior=maior, hoje=hoje,
        centros=mv_cirurgia_mapa.centros(), especialidades=especialidades,
        esp_nome=next((e["NOME"] for e in especialidades if str(e["COD"]) == esp), None),
        filtros={"de": de.isoformat(), "ate": ate.isoformat(), "centro": centro or "", "esp": esp or ""},
        periodo=f"{de:%d/%m/%Y} a {ate:%d/%m/%Y}")


# ==========================================================================
# Centro cirúrgico do dia: admitir, vincular, confirmar e realizar pelo SGA
# (app/utils/mv_centro_cirurgico.py tem o mapa do que o MV exige em cada passo)
# ==========================================================================
def _recepcionista_logado():
    """O recepcionista (usuário do SGA + matrícula do MV) de quem está logado."""
    from flask import session
    from app.utils import recepcionistas
    from app.utils.database import get_mysql_connection
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        r = recepcionistas.do_usuario(cur, session.get("usuario_id") or session.get("UsuarioID"))
        c.commit()
        return r
    finally:
        cur.close(); c.close()


@bp.route("/central/cirurgia/dia")
@login_required
@perfil_required("CentroCirurgico")
def cirurgia_dia():
    """Cirurgias de oftalmologia do dia por horário, com tudo do paciente e os
    botões do fluxo (admitir, vincular aviso, confirmar e realizar).

    Menu próprio (módulo CentroCirurgico). Os botões gravam no MV em nome do
    recepcionista logado (Configurações › Recepcionistas)."""
    from app.utils import mv_centro_cirurgico as cc, recepcionistas
    from app.utils.database import get_mysql_connection
    dia = _data(request.args.get("data"), date.today())
    esp = request.args.get("esp", type=int) or cc.ESPECIALIDADE_OFTALMO
    try:
        cirurgias = cc.dia(dia, esp)
        erro = None
    except Exception as e:
        cirurgias, erro = [], f"Não foi possível ler o MV: {str(e).splitlines()[0]}"
    contagem = {"aguardando": 0, "admitido": 0, "centro": 0, "realizada": 0}
    for x in cirurgias:
        if x["situacao"] == "R":
            x["etapa"] = "realizada"
        elif x["atendimento"] and (x["mov_status"] or 0) >= cc.STATUS_NO_CENTRO:
            x["etapa"] = "centro"
        else:
            x["etapa"] = "admitido" if x["atendimento"] else "aguardando"
        contagem[x["etapa"]] += 1
    # Documentos do MV para imprimir depois da admissão (ficha, termos e descrição cirúrgica)
    from app.utils import mv_documentos
    try:
        docs = mv_documentos.documentos() if cirurgias else []
    except Exception as e:
        print(f"[CENTRO_CIRURGICO] documentos do MV: {e}")
        docs = []
    for x in cirurgias:
        x["descricao"] = mv_documentos.descricao_sugerida(docs, [p["nome"] for p in x["procedimentos"]])
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        historico = recepcionistas.acoes_dos_avisos(cur, [x["aviso"] for x in cirurgias])
        c.commit()
    finally:
        cur.close(); c.close()
    return render_template("central/cirurgia_dia.html", cirurgias=cirurgias, erro=erro,
                           dia=dia, dia_extenso=_data_extenso(dia), contagem=contagem,
                           rotulo_etapa={"aguardando": "Aguardando admissão", "admitido": "Admitido",
                                         "centro": "No centro cirúrgico", "realizada": "Realizada"},
                           anterior=(dia - timedelta(days=1)).isoformat(),
                           seguinte=(dia + timedelta(days=1)).isoformat(),
                           hoje=date.today().isoformat(), historico=historico,
                           recepcionista=_recepcionista_logado(),
                           gravacao=cc.gravacao_habilitada(), agora=datetime.now(),
                           doc_ficha=next((d for d in docs if d["tipo"] == "ficha"), None),
                           doc_termos=[d for d in docs if d["tipo"] == "termo"],
                           doc_descricoes=[d for d in docs if d["tipo"] == "descricao"],
                           pode_editar_doc=_tem_modulo("EditarDocumentosMV"),
                           pode_desfazer=_tem_modulo("DesfazerAdmissao"))


@bp.route("/central/cirurgia/dia/<int:cd_aviso>/<acao>", methods=["POST"])
@login_required
@perfil_required("CentroCirurgico")
def cirurgia_dia_acao(cd_aviso, acao):
    """Admitir, vincular, confirmar ou realizar — sempre em nome do recepcionista,
    e sempre registrado em centro_cirurgico_acoes (gravado, simulado ou recusado)."""
    from app.utils import mv_centro_cirurgico as cc, recepcionistas
    from app.utils.database import get_mysql_connection
    if acao not in ("admitir", "vincular", "confirmar", "realizar", "paciente"):
        return jsonify(ok=False, erro="Ação desconhecida."), 404
    recep = _recepcionista_logado()
    if not recep:
        return jsonify(ok=False, erro="Você não está cadastrado como recepcionista "
                                      "(Configurações › Recepcionistas), com o seu usuário do MV."), 403
    d = request.get_json(silent=True) or {}
    umv = recep["UsuarioMV"]
    if acao == "admitir":
        # Carteira, validade, guia e senha digitados no card (opcionais).
        extra = {k: " ".join(str(d.get(k) or "").split()) or None
                 for k in ("carteira", "guia_nr", "senha")}
        for k, limite, nome in (("carteira", 25, "Carteira"), ("guia_nr", 20, "Nº da guia"),
                                ("senha", 20, "Senha")):
            if extra[k] and len(extra[k]) > limite:
                return jsonify(ok=False, erro=f"{nome} com mais de {limite} caracteres."), 400
        extra["validade"] = None
        if d.get("validade"):
            try:
                extra["validade"] = datetime.strptime(d["validade"], "%Y-%m-%d")
            except ValueError:
                return jsonify(ok=False, erro="Validade da carteira inválida."), 400
        extra["cd_paciente"] = int(d["cd_paciente"]) if str(d.get("cd_paciente") or "").isdigit() else None
        res, erro = cc.admitir(cd_aviso, umv, extra)
    elif acao == "paciente":
        if not str(d.get("cd_paciente") or "").isdigit():
            return jsonify(ok=False, erro="Escolha o cadastro do paciente."), 400
        res, erro = cc.vincular_paciente(cd_aviso, int(d["cd_paciente"]), umv)
    elif acao == "vincular":
        if not str(d.get("atendimento") or "").isdigit():
            return jsonify(ok=False, erro="Escolha o atendimento."), 400
        res, erro = cc.vincular(cd_aviso, int(d["atendimento"]), umv)
    elif acao == "confirmar":
        res, erro = cc.confirmar(cd_aviso, umv)
    else:
        ini = fim = None
        try:
            base = datetime.strptime(d.get("data") or "", "%Y-%m-%d")
            if d.get("inicio"):
                ini = datetime.combine(base.date(), datetime.strptime(d["inicio"], "%H:%M").time())
            if d.get("fim"):
                fim = datetime.combine(base.date(), datetime.strptime(d["fim"], "%H:%M").time())
        except ValueError:
            return jsonify(ok=False, erro="Horário inválido."), 400
        res, erro = cc.realizar(cd_aviso, umv, ini, fim)

    gravado = bool(res and res.get("gravado"))
    if gravado and acao in ("paciente", "admitir"):
        # Guia de cirurgia geral feita sem cadastro: o prontuário ligado agora entra na guia já.
        try:
            from app.utils import paciente_sem_cadastro
            paciente_sem_cadastro.sincronizar()
        except Exception as e:
            print(f"[CENTRO_CIRURGICO] vínculo do paciente sem cadastro: {e}")
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        recepcionistas.registrar_acao(cur, recep, acao, cd_aviso, d.get("paciente"), gravado,
                                      (res or {}).get("texto"), erro)
        c.commit()
    except Exception as e:
        print(f"[CENTRO_CIRURGICO] registro da ação {acao}: {e}")
    finally:
        cur.close(); c.close()
    if erro:
        return jsonify(ok=False, erro=erro), 400
    if gravado:
        try:
            from app.routes.auditoria import auditar_acao
            auditar_acao(modulo="Centro cirúrgico", acao=acao.upper(),
                         descricao=f"{res['texto']} (MV: {umv})", cirurgia_id=cd_aviso, origem="SGC")
        except Exception as e:
            print(f"[CENTRO_CIRURGICO] auditoria de {acao}: {e}")
    return jsonify(ok=True, **res)


@bp.route("/central/cirurgia/dia/<int:cd_aviso>/desfazer", methods=["POST"])
@login_required
@perfil_required("CentroCirurgico")
def cirurgia_dia_desfazer(cd_aviso):
    """Desfaz a admissão (paciente errado, admissão por engano): exclui o
    atendimento gerado pelo SGA e volta o aviso para "aguardando admissão".
    Só com o módulo DesfazerAdmissao (Administrador), motivo obrigatório."""
    from flask import session
    from app.utils import mv_centro_cirurgico as cc, recepcionistas
    from app.utils.database import get_mysql_connection
    if not _tem_modulo("DesfazerAdmissao"):
        return jsonify(ok=False, erro="Só o administrador pode desfazer uma admissão."), 403
    d = request.get_json(silent=True) or {}
    motivo = " ".join(str(d.get("motivo") or "").split())
    if len(motivo) < 10:
        return jsonify(ok=False, erro="Explique o motivo (pelo menos 10 caracteres)."), 400
    recep = _recepcionista_logado()
    if recep:
        quem = recep
    else:
        try:
            from app.utils import mv_usuario
            umv = mv_usuario.do_usuario_logado()
        except Exception:
            umv = None
        u = session.get("user") or {}
        quem = {"UsuarioID": session.get("usuario_id"), "Nome": u.get("Nome") if isinstance(u, dict) else str(u),
                "UsuarioMV": umv}
    if not (quem.get("UsuarioMV") or "").strip():
        return jsonify(ok=False, erro="Seu usuário não tem matrícula do MV vinculada (Configurações › Usuários)."), 403
    res, erro = cc.desfazer_admissao(cd_aviso, quem["UsuarioMV"], motivo[:300])
    gravado = bool(res and res.get("gravado"))
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        recepcionistas.registrar_acao(cur, quem, "desfazer", cd_aviso, d.get("paciente"), gravado,
                                      (res or {}).get("texto"), erro)
        c.commit()
    except Exception as e:
        print(f"[CENTRO_CIRURGICO] registro do desfazer: {e}")
    finally:
        cur.close(); c.close()
    if gravado:
        try:
            from app.routes.auditoria import auditar_acao
            auditar_acao(modulo="Centro cirúrgico", acao="DESFAZER_ADMISSAO",
                         descricao=f"{res['texto']} (MV: {quem['UsuarioMV']})", cirurgia_id=cd_aviso, origem="SGC")
        except Exception as e:
            print(f"[CENTRO_CIRURGICO] auditoria do desfazer: {e}")
    if erro:
        return jsonify(ok=False, erro=erro), 400
    return jsonify(ok=True, **res)


@bp.route("/central/cirurgia/dia/pacientes")
@login_required
@perfil_required("CentroCirurgico")
def cirurgia_dia_pacientes():
    """Busca de cadastro no MV para vincular ao aviso (nome, prontuário ou CPF)."""
    from app.utils import mv_centro_cirurgico as cc
    q = (request.args.get("q") or "").strip()
    if len(q) < 3:
        return jsonify([])
    conv = request.args.get("convenio")
    try:
        return jsonify(cc.buscar_pacientes(q, int(conv) if str(conv or "").isdigit() else None))
    except Exception as e:
        print(f"[CENTRO_CIRURGICO] busca de paciente: {e}")
        return jsonify({"erro": "Falha ao consultar o MV."}), 502


@bp.route("/central/cirurgia/dia/atendimento/<int:cd_atendimento>/documento/<int:cd_repo_ate>")
@login_required
@perfil_required("CentroCirurgico")
def cirurgia_dia_documento(cd_atendimento, cd_repo_ate):
    """Ficha de atendimento / termos de consentimento / descrição cirúrgica do
    MV (REPO_ATE), prontos para imprimir — mesmo SQL e textos do relatório do
    MV (app/utils/mv_documentos.py)."""
    from app.utils import mv_documentos
    try:
        d, erro = mv_documentos.montar(cd_repo_ate, cd_atendimento)
    except Exception as e:
        d, erro = None, f"Não foi possível ler o MV: {str(e).splitlines()[0]}"
    if erro:
        return erro, 404
    modelo = "documento_livre.html" if d["layout"] == "livre" else "documento_atendimento.html"
    # Edição do texto antes de imprimir só com o módulo EditarDocumentosMV.
    pode_editar = _tem_modulo("EditarDocumentosMV")
    return render_template("central/" + modelo, d=d, pode_editar=pode_editar,
                           imprimir=request.args.get("imprimir") == "1",
                           editar=pode_editar and request.args.get("editar") == "1")


@bp.route("/central/cirurgia/dia/calendario")
@login_required
@perfil_required("CentroCirurgico")
def cirurgia_dia_calendario():
    """Cirurgias de oftalmologia (agendadas e realizadas) por dia do mês — o
    calendário da tela Centro cirúrgico do dia, igual ao do mapa."""
    from app.utils import mv_centro_cirurgico as cc
    try:
        ano, mes = (int(x) for x in (request.args.get("mes") or "").split("-")[:2])
        ini = date(ano, mes, 1)
    except (ValueError, TypeError):
        hoje = date.today()
        ini = date(hoje.year, hoje.month, 1)
    fim = (ini.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    esp = request.args.get("esp", type=int) or cc.ESPECIALIDADE_OFTALMO
    dias = mv_cirurgia_mapa.por_dia(ini, fim, situacoes=["G", "R"], especialidade=esp)
    return jsonify(mes=ini.strftime("%Y-%m"), dias=dias)
