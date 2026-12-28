"""Painel (dashboard) e Painel por etapa.

Traduzido de handoff_painel/routes/painel.py, que vinha como esqueleto: as
funções de dados (carregar_painel, resumir_por_etapa, listar_blocos…) não
existiam. Aqui elas foram escritas contra o banco real.

O que o handoff pede e este arquivo cumpre:
  - alternador de escopo cirurgia|exames, guardado no cookie sga_escopo, que
    troca TODOS os dados da tela;
  - percentuais, faixas de idade e deltas calculados no servidor, para os cards
    e o CSV mostrarem exatamente os mesmos números.

O que foi adaptado, e por quê:
  - As ETAPAS não são uma lista fixa no código. Vêm de status_etapas_tela, que é
    o que a tela de Configurações edita — uma lista fixa aqui passaria a mentir
    no dia em que alguém mudasse o fluxo.
  - Os filtros são médico, convênio, empresa e marca. O handoff pede também
    bloco, especialidade e caráter do atendimento; nenhum dos três existe neste
    banco (ver solicitacoes / solicitacoes_exames), e um select vazio só ocupa
    espaço.
"""
import csv
import io
from datetime import date, datetime, timedelta

from flask import (Blueprint, render_template, request, redirect, url_for,
                   Response, session, flash, jsonify)

from app.utils.database import get_mysql_connection
from app.utils.convenios import filtro_sql as filtro_convenios
from app.utils.decorators import login_required, perfil_required

bp = Blueprint("painel", __name__, url_prefix="/painel")

# Os dois escopos existem como conceito (modo de trabalho), mas quem desenha o
# alternador é o menu lateral — o painel só lê o modo ativo.
ESCOPOS = [("cirurgia", "Cirurgias"), ("exames", "Exames")]
PERIODOS = [("hoje", "Hoje"), ("semana", "Semana"), ("mes", "Mês")]
PRESETS = [("hoje", "Hoje"), ("semana", "Esta semana"),
           ("mes", "Este mês"), ("trimestre", "Trimestre")]

# Faixas de idade: slug, rótulo, teto em dias (None = sem teto).
FAIXAS = [("d5", "< 5d", 5), ("d10", "< 10d", 10), ("d20", "< 20d", 20), ("d20p", "> 20d", None)]

# Telas cujas etapas compõem cada escopo. A união cobre o caminho inteiro da
# solicitação até a cirurgia.
TELAS_POR_ESCOPO = {
    "cirurgia": ("autorizacao", "autorizacao_orientador"),
    "exames": ("exames",),
}

MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]


# =============================================================================
# Apoio
# =============================================================================
def _escopo():
    """O escopo do painel É o modo de trabalho — o painel só lê, nunca troca.

    A troca acontece no menu (core.trocar_modo). Antes havia um alternador aqui
    dentro, com cookie próprio (sga_escopo): dava para ficar com o menu em
    Cirurgias e o painel em Exames ao mesmo tempo. Um ?escopo= na URL é ignorado
    de propósito — ele mudaria a tela sem mudar o menu, que é justamente o
    descompasso que se quis eliminar.
    """
    from app.utils import modo as modo_util

    return modo_util.modo_atual()


def _dur(horas):
    """Horas -> "3d 4h". Igual ao _dur do handoff."""
    if not horas:
        return "—"
    d, h = divmod(int(horas), 24)
    return (f"{d}d " if d else "") + f"{h}h"


def _pct(parte, total):
    return (parte / total * 100) if total else 0


def _marcas():
    """Marcas do usuário. Toda consulta do painel é limitada a elas."""
    return session.get("marcas_permitidas") or []



def _etapas_do_escopo(cur, escopo):
    """Etapas do escopo: as configuradas nas telas MAIS as que existem nos dados.

    Só as configuradas não bastam. "Solicitação Recebida" (StatusID 1) não está
    em status_etapas_tela para nenhuma tela — ela é o estado inicial, anterior à
    autorização —, e sem ela o painel contava 19 solicitações no período e
    mostrava 20 cards zerados. Um painel precisa fechar: a soma dos cards tem de
    ser o total que o cabeçalho anuncia.
    """
    telas = TELAS_POR_ESCOPO[escopo]
    ph = ",".join(["%s"] * len(telas))
    cur.execute(f"""
        SELECT s.StatusID, s.StatusNome, MIN(e.Ordem) AS Ordem
          FROM status_etapas_tela e
          JOIN statusautorizacao s ON s.StatusID = e.StatusID
         WHERE e.Tela IN ({ph})
         GROUP BY s.StatusID, s.StatusNome
    """, telas)
    configuradas = {r["StatusID"]: r["StatusNome"] for r in cur.fetchall()}

    if escopo == "exames":
        cur.execute("""SELECT DISTINCT se.StatusID, sa.StatusNome
                         FROM solicitacoes_exames se
                         JOIN statusautorizacao sa ON sa.StatusID = se.StatusID""")
    else:
        cur.execute("""SELECT DISTINCT h.StatusID, sa.StatusNome
                         FROM autorizacaostatushistorico h
                         JOIN statusautorizacao sa ON sa.StatusID = h.StatusID""")
    for r in cur.fetchall():
        configuradas.setdefault(r["StatusID"], r["StatusNome"])

    # Ordem por StatusID: é a sequência em que as etapas foram criadas, e
    # coincide com o caminho da solicitação (1 recebida … 15 realizada).
    return [{"id": sid, "nome": nome} for sid, nome in sorted(configuradas.items())]


def intervalo_do_preset(preset, de=None, ate=None):
    hoje = date.today()
    if de and ate:
        try:
            return date.fromisoformat(de), date.fromisoformat(ate)
        except ValueError:
            pass
    if preset == "hoje":
        return hoje, hoje
    if preset == "semana":
        ini = hoje - timedelta(days=hoje.weekday())
        return ini, ini + timedelta(days=6)
    if preset == "trimestre":
        return hoje - timedelta(days=90), hoje
    ini = hoje.replace(day=1)
    prox = (ini + timedelta(days=32)).replace(day=1)
    return ini, prox - timedelta(days=1)


def resolver_periodo():
    """Decide o intervalo a partir da querystring — e quem manda quando há os dois.

    O atalho de período (Hoje / Esta semana / Este mês / Trimestre) NÃO estava
    filtrando: os campos de data do formulário vão sempre preenchidos, e
    intervalo_do_preset dava preferência a eles. Clicar em "Trimestre" enviava
    preset=trimestre junto com de=01/09 e ate=30/09, e o intervalo continuava o
    mês. Agora o atalho vence: quem clica nele está justamente dizendo que quer
    outro intervalo.

    Quando as datas vêm sem atalho, o atalho equivalente é marcado se as duas
    pontas baterem — senão nenhum fica aceso, que é a verdade.
    """
    preset = (request.args.get("preset") or "").strip().lower()
    de_arg = request.args.get("de")
    ate_arg = request.args.get("ate")

    if preset in dict(PRESETS):
        de, ate = intervalo_do_preset(preset)
        return preset, de, ate

    if de_arg and ate_arg:
        de, ate = intervalo_do_preset("mes", de_arg, ate_arg)
        for slug, _rotulo in PRESETS:
            if intervalo_do_preset(slug) == (de, ate):
                return slug, de, ate
        return "", de, ate

    de, ate = intervalo_do_preset("mes")
    return "mes", de, ate


def _inicio_do_periodo(periodo):
    hoje = date.today()
    if periodo == "semana":
        return hoje - timedelta(days=hoje.weekday())
    if periodo == "mes":
        return hoje.replace(day=1)
    return hoje


# =============================================================================
# Camada de dados — Painel por etapa
# =============================================================================
def _filtros_da_query():
    # Listas: o filtro é de múltipla escolha (?medico=A&medico=B).
    return {k: ([v.strip() for v in request.args.getlist(k) if v.strip()] or None)
            for k in ("medico", "convenio", "empresa", "marca")}


def resumir_por_etapa(cur, escopo, de, ate, campo_data, filtros):
    """Totais, faixas de idade e tempos por etapa.

    A idade é o tempo NA ETAPA ATUAL, não desde a criação: é isso que o painel
    precisa mostrar ("parado há mais de 20 dias"), e é o mesmo número que a
    tela de Autorização usa no chip de espera.

    Devolve {status_id: {total, faixas, tempo_medio, media_historica}}.
    """
    marcas = _marcas()
    if not marcas:
        return {}

    if escopo == "exames":
        return _resumo_exames(cur, de, ate, filtros)
    return _resumo_cirurgia(cur, de, ate, campo_data, filtros)


def _faixa_do_dia(dias):
    for slug, _rotulo, teto in FAIXAS:
        if teto is not None and dias < teto:
            return slug
    return "d20p"


def _acumular(resumo, status_id, dias, horas):
    r = resumo.setdefault(status_id, {"total": 0, "faixas": {}, "_horas": [],
                                      "tempo_medio": 0, "media_historica": 0})
    r["total"] += 1
    slug = _faixa_do_dia(dias)
    r["faixas"][slug] = r["faixas"].get(slug, 0) + 1
    r["_horas"].append(horas or 0)


def _fechar_medias(resumo, historicas):
    for sid, r in resumo.items():
        r["tempo_medio"] = int(sum(r["_horas"]) / len(r["_horas"])) if r["_horas"] else 0
        r["media_historica"] = int(historicas.get(sid, 0))
        r.pop("_horas", None)
    return resumo


def _resumo_cirurgia(cur, de, ate, campo_data, filtros):
    """Uma linha por MOVIMENTAÇÃO para a etapa dentro do período.

    Antes contava a etapa ATUAL de cada solicitação e usava o período só para
    escolher quais solicitações entravam na conta. O efeito era um painel que
    parecia não filtrar: todas as solicitações estão hoje em "Solicitação
    Recebida", então mudar o intervalo mexia num número só e deixava as outras
    vinte etapas zeradas em qualquer período.

    O que o painel precisa responder é "o que foi movido para cada etapa neste
    período". Isso é o histórico, não o estado: cada linha de
    autorizacaostatushistorico com DataRegistro dentro do intervalo é uma
    entrada naquela etapa. Uma solicitação que passou por três etapas no mês
    aparece nas três, que é o certo — foram três movimentações.

    O tempo medido é a duração daquela passagem: do momento em que entrou até o
    momento em que saiu, ou até agora se ainda estiver lá.
    """
    marcas = _marcas()
    ph = ",".join(["%s"] * len(marcas))

    # Qual data delimita o período. O padrão é a própria movimentação — é dela
    # que a tela fala. Inclusão e cirurgia continuam disponíveis para quem quer
    # recortar por safra de solicitação.
    coluna_data = {"inclusao": "s.DataSolicitacao",
                   "cirurgia": "s.DataCirurgia"}.get(campo_data, "h.DataRegistro")

    where = [f"s.Marca IN ({ph}){filtro_convenios('s')}", f"DATE({coluna_data}) BETWEEN %s AND %s"]
    params = [*marcas, de, ate]
    for campo, coluna in (("medico", "s.MedicoNome"), ("convenio", "s.ConvenioNome"),
                          ("empresa", "s.EmpresaNome"), ("marca", "s.Marca")):
        if filtros.get(campo):
            where.append(f"{coluna} IN ({', '.join(['%s'] * len(filtros[campo]))})")
            params.extend(filtros[campo])

    cur.execute(f"""
        SELECT h.StatusID,
               TIMESTAMPDIFF(HOUR, h.DataRegistro, COALESCE(prox.DataRegistro, NOW())) AS Horas,
               TIMESTAMPDIFF(DAY,  h.DataRegistro, COALESCE(prox.DataRegistro, NOW())) AS Dias
          FROM autorizacaostatushistorico h
          LEFT JOIN autorizacaostatushistorico prox
            ON prox.StatusHistoricoID = (SELECT MIN(x.StatusHistoricoID)
                                           FROM autorizacaostatushistorico x
                                          WHERE x.SolicitacaoID = h.SolicitacaoID
                                            AND x.StatusHistoricoID > h.StatusHistoricoID)
          JOIN (SELECT DISTINCT SolicitacaoID, Marca, MedicoNome, ConvenioNome, ConvenioCod,
                       EmpresaNome, DataSolicitacao, DataCirurgia
                  FROM solicitacoes) s ON s.SolicitacaoID = h.SolicitacaoID
         WHERE {' AND '.join(where)}
    """, params)

    resumo = {}
    for r in cur.fetchall():
        _acumular(resumo, r["StatusID"], r["Dias"] or 0, r["Horas"] or 0)

    # Média histórica: a mesma medida, sobre TODAS as passagens já encerradas —
    # a régua contra a qual o tempo do período é comparado.
    cur.execute("""
        SELECT h.StatusID, AVG(TIMESTAMPDIFF(HOUR, h.DataRegistro, prox.DataRegistro)) AS Media
          FROM autorizacaostatushistorico h
          JOIN autorizacaostatushistorico prox
            ON prox.StatusHistoricoID = (SELECT MIN(x.StatusHistoricoID)
                                           FROM autorizacaostatushistorico x
                                          WHERE x.SolicitacaoID = h.SolicitacaoID
                                            AND x.StatusHistoricoID > h.StatusHistoricoID)
         GROUP BY h.StatusID
    """)
    historicas = {r["StatusID"]: r["Media"] or 0 for r in cur.fetchall()}
    return _fechar_medias(resumo, historicas)


def _resumo_exames(cur, de, ate, filtros):
    """Movimentações de pedidos de exame para cada etapa, no período.

    A entrada na etapa inicial é a própria criação do pedido — isso está em
    solicitacoes_exames.DataSolicitacao e vale para todo o histórico.

    As trocas de etapa seguintes não tinham registro nenhum: exames não têm
    tabela de histórico nem gatilho de auditoria. Passaram a ser gravadas em
    auditoria (Modulo 'ExameStatus') por exames.alterar_status, e são lidas
    daqui. O que aconteceu ANTES dessa mudança não existe em lugar algum e por
    isso não aparece — melhor um card vazio do que um número inventado.
    """
    marcas = _marcas()
    if not marcas:
        return {}
    ph = ",".join(["%s"] * len(marcas))

    where = [f"se.Marca IN ({ph}){filtro_convenios('se')}", "DATE(se.DataSolicitacao) BETWEEN %s AND %s"]
    params = [*marcas, de, ate]
    for campo, coluna in (("medico", "se.MedicoNome"), ("convenio", "se.ConvenioNome"),
                          ("marca", "se.Marca")):
        if filtros.get(campo):
            where.append(f"{coluna} IN ({', '.join(['%s'] * len(filtros[campo]))})")
            params.extend(filtros[campo])

    # 1) Entradas na etapa inicial = pedidos criados no período.
    cur.execute(f"""
        SELECT MIN(se.StatusID) AS StatusID,
               TIMESTAMPDIFF(HOUR, MAX(se.DataSolicitacao), NOW()) AS Horas,
               TIMESTAMPDIFF(DAY,  MAX(se.DataSolicitacao), NOW()) AS Dias
          FROM solicitacoes_exames se
         WHERE {' AND '.join(where)}
         GROUP BY se.TipoExame, se.PedidoID
    """, params)

    resumo = {}
    for r in cur.fetchall():
        _acumular(resumo, r["StatusID"], r["Dias"] or 0, r["Horas"] or 0)

    # 2) Trocas de etapa registradas na auditoria.
    cur.execute("""
        SELECT JSON_EXTRACT(CamposAlterados, '$.Para') AS StatusID,
               TIMESTAMPDIFF(HOUR, DataHora, NOW()) AS Horas,
               TIMESTAMPDIFF(DAY,  DataHora, NOW()) AS Dias
          FROM auditoria
         WHERE Modulo = 'ExameStatus' AND Acao = 'MOVER'
           AND DATE(DataHora) BETWEEN %s AND %s
    """, (de, ate))
    for r in cur.fetchall():
        try:
            sid = int(r["StatusID"])
        except (TypeError, ValueError):
            continue
        _acumular(resumo, sid, r["Dias"] or 0, r["Horas"] or 0)

    # Sem histórico anterior, não há régua histórica para comparar.
    return _fechar_medias(resumo, {})


def _filtros_where(alias, filtros, com_empresa=True):
    campos = [("medico", "MedicoNome"), ("convenio", "ConvenioNome"), ("marca", "Marca")]
    if com_empresa:
        campos.insert(2, ("empresa", "EmpresaNome"))
    where, params = [], []
    for campo, coluna in campos:
        if filtros.get(campo):
            where.append(f"{alias}.{coluna} IN ({', '.join(['%s'] * len(filtros[campo]))})")
            params.extend(filtros[campo])
    return where, params


def resumir_status_atual(cur, escopo, filtros):
    """Onde cada solicitação ESTÁ agora, e há quanto tempo está lá.

    É a outra pergunta do painel: em vez de "o que entrou em cada etapa no
    período" (resumir_por_etapa), "o que está em cada etapa hoje". Sem período —
    é uma fotografia. Cada solicitação conta uma vez, na etapa atual (a de
    maior Posicao no histórico, o mesmo critério da Autorização), e o tempo é
    desde a entrada nessa etapa até agora.
    """
    if not _marcas():
        return {}
    if escopo == "exames":
        return _atual_exames(cur, filtros)
    return _atual_cirurgia(cur, filtros)


# Cards à parte do status atual, para "Solicitação Recebida" bater com a tela
# de Solicitações — que esconde a quimio (menu próprio) e quem já está na agenda.
QUIMIO = "quimio"
NA_AGENDA = "na_agenda"
NOMES_STATUS_ATUAL = {2: "Agendada com Orientador"}
CARDS_EXTRAS = {QUIMIO: "Solicitação Recebida · Quimio Ocular",
                NA_AGENDA: "Solicitação Recebida · na agenda do orientador"}


def _atual_cirurgia(cur, filtros):
    """Etapa atual com os critérios das próprias telas, para os números baterem:

    - etapa atual = a última linha do histórico (MAX StatusHistoricoID), como
      na Autorização; sem histórico, "Solicitação Recebida" desde a inclusão;
    - SUS fica de fora (tem as telas SUS) e os convênios ocultos também;
    - em "Solicitação Recebida", a quimio e quem tem agendamento ativo saem do
      card da etapa — a tela de Solicitações não os mostra — e ganham cards
      próprios, para o total continuar fechando.
    """
    marcas = _marcas()
    ph = ",".join(["%s"] * len(marcas))
    extra, params_extra = _filtros_where("s", filtros)
    where = " AND ".join([f"s.Marca IN ({ph})",
                          "(s.ConvenioCod IS NULL OR s.ConvenioCod NOT IN (129, 130, 131, 132))"
                          + filtro_convenios("s"), *extra])
    from app.utils import quimio
    try:
        cods_quimio = {str(c) for c in quimio.codigos_catalogo(cur)}
    except Exception as e:
        print(f"[PAINEL] catálogo de quimio indisponível: {e}")
        cods_quimio = set()
    cur.execute(f"""
        SELECT COALESCE(h.StatusID, 1) AS StatusID, s.Procs,
               EXISTS (SELECT 1 FROM agendamentos ag WHERE ag.SolicitacaoID = s.SolicitacaoID
                          AND ag.StatusAgendamento <> 'Cancelado') AS NaAgenda,
               TIMESTAMPDIFF(HOUR, COALESCE(h.DataRegistro, s.DataSolicitacao), NOW()) AS Horas,
               TIMESTAMPDIFF(DAY,  COALESCE(h.DataRegistro, s.DataSolicitacao), NOW()) AS Dias
          FROM (SELECT SolicitacaoID, MAX(Marca) Marca, MAX(MedicoNome) MedicoNome,
                       MAX(ConvenioNome) ConvenioNome, MAX(ConvenioCod) ConvenioCod,
                       MAX(EmpresaNome) EmpresaNome, MIN(DataSolicitacao) DataSolicitacao,
                       GROUP_CONCAT(DISTINCT ProcedimentoID) Procs
                  FROM solicitacoes GROUP BY SolicitacaoID) s
          LEFT JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico
                      GROUP BY SolicitacaoID) u ON u.SolicitacaoID = s.SolicitacaoID
          LEFT JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
         WHERE {where}
    """, [*marcas, *params_extra])
    resumo = {}
    for r in cur.fetchall():
        chave = r["StatusID"]
        if chave == 1:
            if cods_quimio & set((r["Procs"] or "").split(",")):
                chave = QUIMIO
            elif r["NaAgenda"]:
                chave = NA_AGENDA
        _acumular(resumo, chave, r["Dias"] or 0, r["Horas"] or 0)
    # A régua histórica é a mesma do modo período: passagens já encerradas.
    cur.execute("""
        SELECT h.StatusID, AVG(TIMESTAMPDIFF(HOUR, h.DataRegistro, prox.DataRegistro)) AS Media
          FROM autorizacaostatushistorico h
          JOIN autorizacaostatushistorico prox
            ON prox.StatusHistoricoID = (SELECT MIN(x.StatusHistoricoID)
                                           FROM autorizacaostatushistorico x
                                          WHERE x.SolicitacaoID = h.SolicitacaoID
                                            AND x.StatusHistoricoID > h.StatusHistoricoID)
         GROUP BY h.StatusID
    """)
    historicas = {r["StatusID"]: r["Media"] or 0 for r in cur.fetchall()}
    return _fechar_medias(resumo, historicas)


def _atual_exames(cur, filtros):
    """Pedido de exame na etapa atual; a entrada nela vem da auditoria
    (ExameStatus/MOVER) e, sem movimentação registrada, da criação do pedido."""
    marcas = _marcas()
    ph = ",".join(["%s"] * len(marcas))
    extra, params_extra = _filtros_where("se", filtros, com_empresa=False)
    where = " AND ".join([f"se.Marca IN ({ph}){filtro_convenios('se')}", *extra])
    cur.execute(f"""
        SELECT se.TipoExame, se.PedidoID, se.StatusID, MAX(se.DataSolicitacao) AS Criado
          FROM solicitacoes_exames se
         WHERE {where}
         GROUP BY se.TipoExame, se.PedidoID, se.StatusID
    """, [*marcas, *params_extra])
    linhas = cur.fetchall()
    cur.execute("""
        SELECT JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.TipoExame')) AS TipoExame,
               JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.PedidoID')) AS PedidoID,
               JSON_EXTRACT(CamposAlterados, '$.Para') AS Para, MAX(DataHora) AS Quando
          FROM auditoria
         WHERE Modulo = 'ExameStatus' AND Acao IN ('MOVER', 'DESFAZER')
         GROUP BY 1, 2, 3
    """)
    entrada = {}
    for r in cur.fetchall():
        try:
            entrada[(r["TipoExame"], str(r["PedidoID"]), int(r["Para"]))] = r["Quando"]
        except (TypeError, ValueError):
            continue
    agora = datetime.now()
    resumo = {}
    for r in linhas:
        desde = entrada.get((r["TipoExame"], str(r["PedidoID"]), r["StatusID"])) or r["Criado"]
        horas = (agora - desde).total_seconds() / 3600 if desde else 0
        _acumular(resumo, r["StatusID"], int(horas // 24), int(horas))
    return _fechar_medias(resumo, {})


# =============================================================================
# Camada de dados — Dashboard
# =============================================================================
def _opcoes_filtro(cur, escopo):
    """Valores distintos para os selects. Sem id próprio: o nome é a chave."""
    marcas = _marcas()
    if not marcas:
        return {"medicos": [], "convenios": [], "empresas": [], "marcas": []}
    ph = ",".join(["%s"] * len(marcas))
    tabela = "solicitacoes_exames" if escopo == "exames" else "solicitacoes"
    campos = {"medicos": "MedicoNome", "convenios": "ConvenioNome", "marcas": "Marca"}
    if escopo != "exames":
        campos["empresas"] = "EmpresaNome"

    saida = {"empresas": []}
    for chave, coluna in campos.items():
        cur.execute(f"""SELECT DISTINCT {coluna} AS v FROM {tabela}
                         WHERE Marca IN ({ph}){filtro_convenios('')} AND {coluna} IS NOT NULL AND {coluna} <> ''
                         ORDER BY v""", marcas)
        saida[chave] = [{"id": r["v"], "nome": r["v"]} for r in cur.fetchall()]
    return saida


def _kpis(cur, escopo, inicio, hoje):
    marcas = _marcas()
    ph = ",".join(["%s"] * len(marcas))
    ex = escopo == "exames"

    if ex:
        cur.execute(f"""SELECT COUNT(DISTINCT CONCAT(TipoExame,'-',PedidoID)) n
                          FROM solicitacoes_exames
                         WHERE Marca IN ({ph}){filtro_convenios('')} AND DATE(DataSolicitacao) BETWEEN %s AND %s""",
                    [*marcas, inicio, hoje])
        novos = (cur.fetchone() or {}).get("n", 0)
        cur.execute(f"""SELECT COUNT(DISTINCT CONCAT(TipoExame,'-',PedidoID)) n
                          FROM solicitacoes_exames WHERE Marca IN ({ph}){filtro_convenios('')}""", marcas)
        fila = (cur.fetchone() or {}).get("n", 0)
        return [
            {"label": "Pedidos no período", "valor": novos, "delta": "", "melhor": True,
             "hint": "vindos do PEP do MV"},
            {"label": "Na fila", "valor": fila, "delta": "", "melhor": True,
             "hint": "aguardando tratamento"},
        ]

    cur.execute(f"""SELECT COUNT(DISTINCT SolicitacaoID) n FROM solicitacoes
                     WHERE Marca IN ({ph}){filtro_convenios('')} AND DATE(DataSolicitacao) BETWEEN %s AND %s""",
                [*marcas, inicio, hoje])
    novas = (cur.fetchone() or {}).get("n", 0)

    cur.execute(f"""SELECT COUNT(DISTINCT SolicitacaoID) n FROM solicitacoes
                     WHERE Marca IN ({ph}){filtro_convenios('')} AND DATE(DataCirurgia) = %s""", [*marcas, hoje])
    hoje_cir = (cur.fetchone() or {}).get("n", 0)

    # Paradas há mais de 20 dias na etapa atual — o número que o painel existe
    # para vigiar. Só etapas em andamento (ver _paradas).
    paradas = len(_paradas(cur))

    cur.execute(f"""
        SELECT COUNT(*) n
          FROM (SELECT SolicitacaoID, MAX(StatusHistoricoID) Ultimo
                  FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.Ultimo
          JOIN (SELECT DISTINCT SolicitacaoID, Marca, ConvenioCod FROM solicitacoes) s
            ON s.SolicitacaoID = h.SolicitacaoID
         WHERE s.Marca IN ({ph}){filtro_convenios('s')} AND h.StatusID IN (9, 10, 12)
           AND DATE(h.DataRegistro) BETWEEN %s AND %s
    """, [*marcas, inicio, hoje])
    autorizadas = (cur.fetchone() or {}).get("n", 0)

    return [
        {"label": "Novas solicitações", "valor": novas, "delta": "", "melhor": True,
         "hint": "no período escolhido"},
        {"label": "Cirurgias hoje", "valor": hoje_cir, "delta": "", "melhor": True,
         "hint": date.today().strftime("%d/%m/%Y")},
        {"label": "Autorizadas no período", "valor": autorizadas, "delta": "", "melhor": True,
         "hint": "autorizada, parcial ou liberada"},
        {"label": "Paradas há +20 dias", "valor": paradas, "delta": "", "melhor": paradas == 0,
         "hint": "na etapa atual · ver lista", "url": url_for("painel.paradas")},
    ]


DIAS_PARADA = 20


def _etapas_encerradas():
    """Etapas em que a guia terminou: as da fase "Encerradas" do Fluxo de
    Autorização (Realizada, Não realizará, Tratando por outro sistema…)."""
    try:
        from app.routes.autorizacao import FASES_FLUXO
        return next(ids for slug, _n, ids in FASES_FLUXO if slug == "encerradas")
    except Exception as e:
        print(f"[PAINEL] etapas encerradas: {e}")
        return (15, 16, 17, 11, 24, 37)


# Listas do "Precisa de você": cada cartão abre a sua (/painel/paradas?tipo=).
LISTAS_ALERTA = {
    "paradas": {"titulo": f"Paradas há mais de {DIAS_PARADA} dias",
                "sub": "guias sem mudar de etapa · etapas encerradas ficam de fora"},
    "pendencia": {"titulo": "Com pendência ou exigência", "etapas": (7, 8),
                  "sub": "aguardando resposta"},
    "negadas": {"titulo": "Negadas", "etapas": (11,), "sub": "aguardando revalidação"},
}


def _guias_nas_etapas(cur, etapas):
    """Guias cuja etapa atual está em `etapas`, uma por linha (mesmo formato
    de _paradas)."""
    return _paradas(cur, dias=None, so_etapas=etapas)


def _paradas(cur, dias=DIAS_PARADA, so_etapas=None):
    """Guias há mais de `dias` sem mudar de etapa, uma por linha.

    Fica de fora quem já terminou (fase Encerradas): guia realizada, "não
    realizará" ou tratada por outro sistema não está parada, está concluída.
    Antes elas entravam e o painel mostrava 137, dos quais 110 eram
    encerradas (68 em "Tratando por outro sistema", 26 realizadas…).
    """
    marcas = _marcas()
    if not marcas:
        return []
    ph = ",".join(["%s"] * len(marcas))
    fim = _etapas_encerradas()
    if so_etapas:
        cond = f"h.StatusID IN ({','.join(['%s'] * len(so_etapas))})"
        params = [*marcas, *so_etapas]
    else:
        cond = (f"h.DataRegistro < NOW() - INTERVAL %s DAY "
                f"AND h.StatusID NOT IN ({','.join(['%s'] * len(fim))})")
        params = [*marcas, int(dias), *fim]
    cur.execute(f"""
        SELECT h.SolicitacaoID, h.StatusID, st.StatusNome, h.DataRegistro,
               TIMESTAMPDIFF(DAY, h.DataRegistro, NOW()) AS Dias,
               s.PacienteNome, s.PacienteID, s.MedicoNome, s.ConvenioNome, s.Procedimentos
          FROM (SELECT SolicitacaoID, MAX(StatusHistoricoID) Ultimo
                  FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.Ultimo
          LEFT JOIN statusautorizacao st ON st.StatusID = h.StatusID
          JOIN (SELECT SolicitacaoID, MAX(Marca) Marca, MAX(ConvenioCod) ConvenioCod,
                       MAX(PacienteNome) PacienteNome, MAX(PacienteID) PacienteID,
                       MAX(MedicoNome) MedicoNome, MAX(ConvenioNome) ConvenioNome,
                       GROUP_CONCAT(DISTINCT ProcedimentoNome SEPARATOR ' + ') Procedimentos
                  FROM solicitacoes GROUP BY SolicitacaoID) s
            ON s.SolicitacaoID = h.SolicitacaoID
         WHERE s.Marca IN ({ph}){filtro_convenios('s')} AND {cond}
         ORDER BY h.DataRegistro
    """, params)
    return cur.fetchall()


@bp.route("/paradas")
@login_required
@perfil_required("Painel")
def paradas():
    """Listas do "Precisa de você" (?tipo=paradas|pendencia|negadas): guia,
    etapa e há quanto tempo, com o link para abrir o card no Fluxo de
    Autorização."""
    tipo = request.args.get("tipo") or "paradas"
    if tipo not in LISTAS_ALERTA:
        tipo = "paradas"
    conf = LISTAS_ALERTA[tipo]
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        lista = _guias_nas_etapas(cur, conf["etapas"]) if conf.get("etapas") else _paradas(cur)
    finally:
        cur.close()
        conn.close()
    etapas = sorted({(g["StatusID"], g["StatusNome"] or str(g["StatusID"])) for g in lista},
                    key=lambda x: x[1])
    por_etapa = {}
    for g in lista:
        por_etapa[g["StatusID"]] = por_etapa.get(g["StatusID"], 0) + 1
    etapa = request.args.get("etapa", type=int)
    if etapa:
        lista = [g for g in lista if g["StatusID"] == etapa]
    for g in lista:
        g["Link"] = url_for("autorizacao.fluxo_autorizacao", status_id=g["StatusID"],
                            busca=g["SolicitacaoID"])
    return render_template("painel/paradas.html", lista=lista, etapas=etapas,
                           por_etapa=por_etapa, etapa=etapa, dias=DIAS_PARADA,
                           tipo=tipo, titulo=conf["titulo"], sub=conf["sub"],
                           listas=LISTAS_ALERTA)


@bp.route("/pendencia/<solicitacao_id>")
@login_required
@perfil_required("Painel")
def pendencia_da_guia(solicitacao_id):
    """Pendências da guia, só para LER (botão "Ver pendência" das listas do
    painel): a mais recente primeiro, com quem registrou e quando. Registrar,
    resolver e confirmar continuam no card do Fluxo de Autorização."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT p.Descricao, p.DataHora, p.Concluido, p.Confirmada,
                   p.DataConclusao, p.DataConfirmacao, u.Nome AS Usuario
              FROM pendencias_autorizacao p
              LEFT JOIN usuarios u ON u.UsuarioID = p.UsuarioID
             WHERE p.SolicitacaoID = %s
             ORDER BY p.DataHora DESC, p.PendenciaID DESC
        """, (solicitacao_id,))
        linhas = cur.fetchall()
        # 18 das 21 guias em Pendente chegaram lá pelo "Enviar para", com o
        # motivo num comentário, e não pelo botão Pendência (que grava em
        # pendencias_autorizacao). Sem registro formal, o que diz a pendência
        # é o comentário da etapa atual.
        comentarios = [] if linhas else _comentarios_etapa_atual(cur, solicitacao_id)
    finally:
        cur.close()
        conn.close()
    if comentarios:
        return jsonify([{"descricao": c["texto"], "registrada": c["quando"], "usuario": c["usuario"],
                         "situacao": f"Comentário na etapa {c['etapa']}".strip(),
                         "resolvida": "", "confirmada": ""} for c in comentarios])

    def quando(d):
        return d.strftime("%d/%m/%Y %H:%M") if d else ""

    return jsonify([{
        "descricao": (r["Descricao"] or "").strip(),
        "registrada": quando(r["DataHora"]),
        "usuario": r["Usuario"] or "",
        "situacao": ("Resolução confirmada" if r["Confirmada"] else
                     "Resolvida, aguardando confirmação" if r["Concluido"] else "Em aberto"),
        "resolvida": quando(r["DataConclusao"]),
        "confirmada": quando(r["DataConfirmacao"]),
    } for r in linhas])


def _comentarios_etapa_atual(cur, solicitacao_id, limite=10):
    """Comentários feitos na etapa em que a guia está AGORA (na entrada atual
    do histórico), do mais recente ao mais antigo."""
    cur.execute("""
        SELECT sc.ComentarioTexto, sc.DataRegistro, u.Nome AS Usuario, st.StatusNome
          FROM (SELECT MAX(StatusHistoricoID) Ultimo FROM autorizacaostatushistorico
                 WHERE SolicitacaoID = %s) u0
          JOIN autorizacaostatushistorico ash ON ash.StatusHistoricoID = u0.Ultimo
          JOIN statuscomentario sc ON sc.StatusHistoricoID = ash.StatusHistoricoID
          LEFT JOIN statusautorizacao st ON st.StatusID = ash.StatusID
          LEFT JOIN usuarios u ON u.UsuarioID = sc.UsuarioID
         ORDER BY sc.DataRegistro DESC, sc.ComentarioID DESC
         LIMIT %s
    """, (solicitacao_id, int(limite)))
    return [{
        "texto": (r["ComentarioTexto"] or "").strip(),
        "quando": r["DataRegistro"].strftime("%d/%m/%Y %H:%M") if r["DataRegistro"] else "",
        "usuario": r["Usuario"] or "",
        "etapa": r["StatusNome"] or "",
    } for r in cur.fetchall() if (r["ComentarioTexto"] or "").strip()]


@bp.route("/comentarios/<solicitacao_id>")
@login_required
@perfil_required("Painel")
def comentarios_da_guia(solicitacao_id):
    """Últimos comentários da guia NA ETAPA ATUAL, só para LER (botão
    "Comentários" das listas do painel)."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        return jsonify(_comentarios_etapa_atual(cur, solicitacao_id))
    finally:
        cur.close()
        conn.close()


def _alertas(cur, escopo):
    """"Precisa de você": o que está travado, ordenado por urgência."""
    marcas = _marcas()
    if not marcas:
        return []
    ph = ",".join(["%s"] * len(marcas))
    if escopo == "exames":
        cur.execute(f"""SELECT COUNT(DISTINCT CONCAT(TipoExame,'-',PedidoID)) n
                          FROM solicitacoes_exames
                         WHERE Marca IN ({ph}){filtro_convenios('')} AND DataSolicitacao < NOW() - INTERVAL 20 DAY""",
                    marcas)
        antigos = (cur.fetchone() or {}).get("n", 0)
        cur.execute("SELECT COUNT(*) n FROM exames_catalogo WHERE RequerAutorizacao = 1")
        marcados = (cur.fetchone() or {}).get("n", 0)
        alertas = []
        if antigos:
            alertas.append({"titulo": "Pedidos parados há mais de 20 dias", "total": antigos,
                            "tom": "alert", "hint": "sem mudança de etapa",
                            "url": url_for("exames.fila")})
        if not marcados:
            alertas.append({"titulo": "Nenhum exame exige autorização", "total": 0,
                            "tom": "warn", "hint": "nada é importado do MV",
                            "url": url_for("exames.catalogo")})
        return alertas

    base = f"""
          FROM (SELECT SolicitacaoID, MAX(StatusHistoricoID) Ultimo
                  FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.Ultimo
          JOIN (SELECT DISTINCT SolicitacaoID, Marca, ConvenioCod FROM solicitacoes) s
            ON s.SolicitacaoID = h.SolicitacaoID
         WHERE s.Marca IN ({ph}){filtro_convenios('s')}
    """
    alertas = []

    n = len(_paradas(cur))
    if n:
        alertas.append({"titulo": "Paradas há mais de 20 dias", "total": n, "tom": "alert",
                        "hint": "sem mudança de etapa", "url": url_for("painel.paradas", tipo="paradas")})

    n = len(_guias_nas_etapas(cur, LISTAS_ALERTA["pendencia"]["etapas"]))
    if n:
        alertas.append({"titulo": "Com pendência ou exigência", "total": n, "tom": "warn",
                        "hint": "aguardando resposta", "url": url_for("painel.paradas", tipo="pendencia")})

    # Sem convênio, a guia não pode ser enviada para autorização — a tela de
    # Autorização já desabilita os botões dela.
    cur.execute(f"SELECT COUNT(*) n {base} AND (s.ConvenioCod IS NULL OR s.ConvenioCod = 0)", marcas)
    n = (cur.fetchone() or {}).get("n", 0)
    if n:
        alertas.append({"titulo": "Sem convênio informado", "total": n, "tom": "warn",
                        "hint": "não podem seguir para autorização",
                        "url": url_for("solicitacao.solicitacao")})

    n = len(_guias_nas_etapas(cur, LISTAS_ALERTA["negadas"]["etapas"]))
    if n:
        alertas.append({"titulo": "Negadas", "total": n, "tom": "info",
                        "hint": "aguardando revalidação", "url": url_for("painel.paradas", tipo="negadas")})

    return alertas


def _funil(cur, escopo, inicio, hoje, etapas):
    """Quantas solicitações estão em cada etapa hoje, da primeira à última."""
    marcas = _marcas()
    if not marcas:
        return []
    ph = ",".join(["%s"] * len(marcas))

    if escopo == "exames":
        cur.execute(f"""SELECT StatusID, COUNT(DISTINCT CONCAT(TipoExame,'-',PedidoID)) n
                          FROM solicitacoes_exames WHERE Marca IN ({ph}){filtro_convenios('')} GROUP BY StatusID""",
                    marcas)
    else:
        cur.execute(f"""
            SELECT h.StatusID, COUNT(*) n
              FROM (SELECT SolicitacaoID, MAX(StatusHistoricoID) Ultimo
                      FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
              JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.Ultimo
              JOIN (SELECT DISTINCT SolicitacaoID, Marca, ConvenioCod FROM solicitacoes) s
                ON s.SolicitacaoID = h.SolicitacaoID
             WHERE s.Marca IN ({ph}){filtro_convenios('s')}
             GROUP BY h.StatusID
        """, marcas)
    por_status = {r["StatusID"]: r["n"] for r in cur.fetchall()}

    # Só as etapas com alguém dentro: um funil de quinze barras zeradas não
    # informa nada.
    linhas = [(e["nome"], por_status.get(e["id"], 0)) for e in etapas]
    linhas = [l for l in linhas if l[1]]
    maior = max((n for _, n in linhas), default=0)
    return [{"label": nome, "total": n, "pct": round(_pct(n, maior), 1)} for nome, n in linhas]


def _agenda_hoje(cur, escopo):
    """Cirurgias (ou exames) marcados para hoje."""
    marcas = _marcas()
    if not marcas:
        return []
    ph = ",".join(["%s"] * len(marcas))
    hoje = date.today()

    if escopo == "exames":
        cur.execute(f"""
            SELECT MIN(se.DataSolicitacao) AS Quando, se.PacienteNome,
                   MIN(se.NomeExame) AS Item, MIN(se.MedicoNome) AS Medico,
                   MIN(sa.StatusNome) AS Status
              FROM solicitacoes_exames se
              LEFT JOIN statusautorizacao sa ON sa.StatusID = se.StatusID
             WHERE se.Marca IN ({ph}){filtro_convenios('se')} AND DATE(se.DataSolicitacao) = %s
             GROUP BY se.TipoExame, se.PedidoID, se.PacienteNome
             ORDER BY Quando
             LIMIT 40
        """, [*marcas, hoje])
    else:
        cur.execute(f"""
            SELECT MIN(s.CIR_HoraIni) AS Quando, s.PacienteNome,
                   MIN(s.ProcedimentoNome) AS Item, MIN(s.MedicoNome) AS Medico,
                   MIN(sa.StatusNome) AS Status
              FROM solicitacoes s
              LEFT JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) Ultimo
                           FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
                     ON u.SolicitacaoID = s.SolicitacaoID
              LEFT JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.Ultimo
              LEFT JOIN statusautorizacao sa ON sa.StatusID = h.StatusID
             WHERE s.Marca IN ({ph}){filtro_convenios('s')} AND DATE(s.DataCirurgia) = %s
             GROUP BY s.SolicitacaoID, s.PacienteNome
             ORDER BY Quando
             LIMIT 40
        """, [*marcas, hoje])

    def _hora(v):
        v = str(v or "").strip()
        return f"{v[:2]}:{v[2:]}" if len(v) == 4 and v.isdigit() else (v[:5] if v else "—")

    linhas = []
    for r in cur.fetchall():
        nome = (r.get("Status") or "").lower()
        tom = ("ok" if ("autorizad" in nome or "liberad" in nome or "confirmad" in nome)
               else "alert" if ("negad" in nome or "cancelad" in nome)
               else "warn" if ("pend" in nome or "exig" in nome) else "info")
        linhas.append({"hora": _hora(r.get("Quando")), "paciente": r["PacienteNome"],
                       "procedimento": r.get("Item") or "—", "medico": r.get("Medico") or "—",
                       "status": r.get("Status") or "—", "tom": tom})
    return linhas


# Etapas em que a guia espera uma data marcada (cirurgia agendada/confirmada):
# o tempo nelas é o da fila do centro cirúrgico, não atraso de quem orienta.
_ETAPAS_COM_DATA = (14, 20, 44)


# Status de agendamento que ainda estão na agenda do orientador: marcado e sem
# desfecho, ou o paciente faltou. "Enviado para Autorização" (e o que vem
# depois) já saiu da agenda — a solicitação está em análise/autorizada.
_AGENDA_PARADOS = ("agendado", "não compareceu", "nao compareceu", "faltou")


def _agenda_paradas(cur):
    """Agendamentos parados na Agenda (/agenda), um por linha.

    Parado = a data/hora do atendimento já passou e ele continua "Agendado"
    (sem desfecho) ou o paciente faltou. Reagendado (tem NovoAgendamentoID),
    realizado, cancelado e enviado para autorização ficam de fora. Limitado às
    marcas e convênios do usuário.
    """
    marcas = _marcas()
    if not marcas:
        return []
    ph = ",".join(["%s"] * len(marcas))
    ph_par = ",".join(["%s"] * len(_AGENDA_PARADOS))
    cur.execute(f"""
        SELECT a.AgendamentoID, a.SolicitacaoID, a.DataAgendamento, a.StatusAgendamento,
               a.OrientadorID, o.OrientadorNome,
               s.PacienteNome, s.ProcedimentoNome, s.ConvenioNome,
               TIMESTAMPDIFF(MINUTE, a.DataAgendamento, NOW()) / 60 AS Horas,
               h.StatusID, sa.StatusNome
          FROM agendamentos a
          JOIN (SELECT SolicitacaoID, MAX(Marca) Marca, MAX(ConvenioCod) ConvenioCod,
                       MAX(ConvenioNome) ConvenioNome, MAX(PacienteNome) PacienteNome,
                       MAX(ProcedimentoNome) ProcedimentoNome
                  FROM solicitacoes GROUP BY SolicitacaoID) s ON s.SolicitacaoID = a.SolicitacaoID
          LEFT JOIN orientadores o ON o.OrientadorID = a.OrientadorID
          LEFT JOIN (SELECT SolicitacaoID, MAX(Posicao) p FROM autorizacaostatushistorico
                      GROUP BY SolicitacaoID) u ON u.SolicitacaoID = a.SolicitacaoID
          LEFT JOIN autorizacaostatushistorico h ON h.SolicitacaoID = u.SolicitacaoID
                                                AND h.Posicao = u.p
          LEFT JOIN statusautorizacao sa ON sa.StatusID = h.StatusID
         WHERE s.Marca IN ({ph}){filtro_convenios('s')}
           AND a.DataAgendamento < NOW()
           AND a.NovoAgendamentoID IS NULL
           AND LOWER(TRIM(COALESCE(a.StatusAgendamento, ''))) IN ({ph_par})
         ORDER BY a.DataAgendamento
    """, [*marcas, *_AGENDA_PARADOS])
    return cur.fetchall()


def _paradas_por_orientador(cur, escopo):
    """Atendimentos parados na Agenda, somados por orientador (o do agendamento).

    Devolve (linhas, total). O critério de "parado" é o de _agenda_paradas.
    """
    if escopo == "exames":
        return [], 0
    por = {}
    for r in _agenda_paradas(cur):
        chave = (r["OrientadorID"], r["OrientadorNome"] or "Sem orientador")
        d = por.setdefault(chave, {"total": 0, "maior": 0})
        d["total"] += 1
        d["maior"] = max(d["maior"], float(r["Horas"] or 0))
    linhas = [{"nome": nome, "id": oid, "total": d["total"], "mais_antiga": _dur(d["maior"])}
              for (oid, nome), d in por.items()]
    # Orientadores primeiro (do mais carregado ao menos); "sem orientador" no fim.
    linhas.sort(key=lambda l: (l["id"] is None, -l["total"], l["nome"]))
    return linhas, sum(l["total"] for l in linhas)


def _convenios(cur, escopo):
    """Tempo médio de resposta por convênio, do envio até a decisão."""
    marcas = _marcas()
    if not marcas or escopo == "exames":
        return []
    ph = ",".join(["%s"] * len(marcas))
    cur.execute(f"""
        SELECT s.ConvenioNome AS Nome,
               AVG(TIMESTAMPDIFF(HOUR, env.DataRegistro, resp.DataRegistro)) AS Horas,
               COUNT(*) AS N
          FROM autorizacaostatushistorico env
          JOIN autorizacaostatushistorico resp
            ON resp.SolicitacaoID = env.SolicitacaoID
           AND resp.StatusHistoricoID > env.StatusHistoricoID
           AND resp.StatusID IN (9, 10, 11, 12)
          JOIN (SELECT DISTINCT SolicitacaoID, Marca, ConvenioNome, ConvenioCod FROM solicitacoes) s
            ON s.SolicitacaoID = env.SolicitacaoID
         WHERE s.Marca IN ({ph}){filtro_convenios('s')} AND env.StatusID = 6 AND s.ConvenioNome IS NOT NULL
         GROUP BY s.ConvenioNome
         HAVING N > 0
         ORDER BY Horas DESC
         LIMIT 8
    """, marcas)
    linhas = cur.fetchall()
    # Horas vem do banco como Decimal; converte para float para evitar
    # "unsupported operand *: Decimal and float" na comparação de 75%.
    maior = float(max((r["Horas"] or 0 for r in linhas), default=0))
    return [{"nome": r["Nome"], "tempo": _dur(r["Horas"]),
             "pct": round(_pct(float(r["Horas"] or 0), maior), 1),
             "lento": bool(maior and float(r["Horas"] or 0) >= maior * 0.75)}
            for r in linhas]


def _serie(cur, escopo, dias=14):
    """Série dos últimos N dias: realizados por dia."""
    marcas = _marcas()
    hoje = date.today()
    eixo = [hoje - timedelta(days=i) for i in range(dias - 1, -1, -1)]
    por_dia = {}

    if marcas:
        ph = ",".join(["%s"] * len(marcas))
        if escopo == "exames":
            cur.execute(f"""SELECT DATE(DataSolicitacao) d,
                                   COUNT(DISTINCT CONCAT(TipoExame,'-',PedidoID)) n
                              FROM solicitacoes_exames
                             WHERE Marca IN ({ph}){filtro_convenios('')} AND DATE(DataSolicitacao) >= %s
                             GROUP BY d""", [*marcas, eixo[0]])
        else:
            cur.execute(f"""
                SELECT DATE(h.DataRegistro) d, COUNT(*) n
                  FROM autorizacaostatushistorico h
                  JOIN (SELECT DISTINCT SolicitacaoID, Marca, ConvenioCod FROM solicitacoes) s
                    ON s.SolicitacaoID = h.SolicitacaoID
                 WHERE s.Marca IN ({ph}){filtro_convenios('s')} AND h.StatusID = 15 AND DATE(h.DataRegistro) >= %s
                 GROUP BY d
            """, [*marcas, eixo[0]])
        por_dia = {r["d"]: r["n"] for r in cur.fetchall()}

    maior = max(por_dia.values(), default=0)
    return [{"data": d.strftime("%d/%m"), "total": por_dia.get(d, 0),
             "pct": round(_pct(por_dia.get(d, 0), maior), 1) or 2}   # 2% para a barra existir
            for d in eixo]


# =============================================================================
# Rotas
# =============================================================================
@bp.route("/")
@login_required
@perfil_required("Painel")
def index():
    escopo = _escopo()
    periodo = request.args.get("periodo") or "hoje"
    if periodo not in dict(PERIODOS):
        periodo = "hoje"
    ex = escopo == "exames"
    hoje = date.today()
    inicio = _inicio_do_periodo(periodo)

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        etapas = _etapas_do_escopo(cur, escopo)
        kpis = _kpis(cur, escopo, inicio, hoje)
        alertas = _alertas(cur, escopo)
        funil = _funil(cur, escopo, inicio, hoje, etapas)
        agenda = _agenda_hoje(cur, escopo)
        convenios = _convenios(cur, escopo)
        serie = _serie(cur, escopo)
        paradas_orientador, paradas_orientador_total = _paradas_por_orientador(cur, escopo)
    finally:
        cur.close()
        conn.close()

    realizados_mes = sum(d["total"] for d in serie)

    return render_template(
        "painel/index.html",
        escopo=escopo, periodo=periodo, periodos=PERIODOS,
        hoje_extenso=f"{hoje.day} de {MESES[hoje.month - 1]} de {hoje.year}",
        atualizado_em=datetime.now().strftime("%H:%M"),
        kpis=kpis, alertas=alertas, funil=funil, agenda_hoje=agenda,
        convenios=convenios, serie=serie,
        paradas_orientador=paradas_orientador, paradas_orientador_total=paradas_orientador_total,
        realizados_mes=realizados_mes, realizados_delta="nos últimos 14 dias",
        titulo_hoje="Exames de hoje" if ex else "Cirurgias de hoje",
        titulo_serie="Pedidos recebidos" if ex else "Cirurgias realizadas",
        agendadas_label="pedidos" if ex else "agendadas",
    )


def _montar_cards(cur, escopo, de, ate, campo_data, filtros, visao="periodo"):
    """Cards de etapa prontos — mesma conta usada pelo CSV.

    visao="atual": o que está em cada etapa agora (resumir_status_atual), sem
    período; "periodo": o que entrou em cada etapa no período (o histórico).
    """
    etapas = _etapas_do_escopo(cur, escopo)
    if visao == "atual":
        resumo = resumir_status_atual(cur, escopo, filtros)
        # Os cards à parte entram logo depois de "Solicitação Recebida".
        extras = [{"id": k, "nome": n} for k, n in CARDS_EXTRAS.items() if k in resumo]
        pos = next((i + 1 for i, e in enumerate(etapas) if e["id"] == 1), 0)
        etapas = etapas[:pos] + extras + etapas[pos:]
        # No status atual, "Solicitação Agendada" (2) é quem está na agenda do
        # orientador — o nome diz onde a pessoa está agora.
        etapas = [{**e, "nome": NOMES_STATUS_ATUAL.get(e["id"], e["nome"])} for e in etapas]
    else:
        resumo = resumir_por_etapa(cur, escopo, de, ate, campo_data, filtros)
    total_geral = sum(r["total"] for r in resumo.values())

    destino = "exames.fila" if escopo == "exames" else "autorizacao.autorizacao"

    cards = []
    for e in etapas:
        r = resumo.get(e["id"], {"total": 0, "faixas": {}, "tempo_medio": 0, "media_historica": 0})
        total = r["total"]
        buckets = [{"slug": slug, "label": rotulo,
                    "total": r["faixas"].get(slug, 0),
                    "pct": round(_pct(r["faixas"].get(slug, 0), total), 2)}
                   for slug, rotulo, _lim in FAIXAS]
        melhor = bool(r["media_historica"] and r["tempo_medio"]
                      and r["tempo_medio"] < r["media_historica"])
        cards.append({
            "slug": e["id"], "nome": e["nome"], "total": total,
            "pct": (f"{_pct(total, total_geral):.1f}".replace(".", ",") + "%") if total_geral else "0%",
            "buckets": buckets,
            "tempo_medio": _dur(r["tempo_medio"]),
            "media_historica": _dur(r["media_historica"]),
            "delta": ("abaixo da média" if melhor else "acima da média")
                     if (r["media_historica"] and r["tempo_medio"]) else "",
            "melhor": melhor,
            "url": url_for("quimio.index") if e["id"] == QUIMIO
                   else url_for("painel.agenda_paradas") if e["id"] == NA_AGENDA
                   else url_for(destino, status=e["id"]) if escopo == "exames"
                   else url_for("painel.etapas_fila", status_id=e["id"]),
        })
    return etapas, cards, total_geral


def _dados_etapas(cur, com_opcoes=True):
    """Tudo que as duas rotas do painel por etapa precisam.

    Extraído porque /etapas e /etapas/cards têm de mostrar EXATAMENTE os mesmos
    números — a segunda existe só para a tela cheia se atualizar sozinha, e dois
    cálculos paralelos acabariam divergindo no primeiro ajuste de filtro.

    com_opcoes=False pula _opcoes_filtro (quatro lookups de médico, convênio,
    empresa e marca): na atualização automática os selects nem estão na tela, e
    essa é a parte cara da rota.
    """
    escopo = _escopo()
    preset, de, ate = resolver_periodo()
    campo_data = request.args.get("campo_data") or "movimentacao"
    filtros = _filtros_da_query()

    visao = "periodo" if request.args.get("visao") == "periodo" else "atual"   # padrão: status atual

    _todas, cards, total_geral = _montar_cards(cur, escopo, de, ate, campo_data, filtros, visao)

    query = {k: v for k, v in {**filtros, "campo_data": campo_data,
                               "de": de.isoformat(), "ate": ate.isoformat(),
                               "visao": "periodo" if visao == "periodo" else None}.items() if v}
    if visao == "atual":
        escopo_label = "pedidos de exame" if escopo == "exames" else "solicitações"
        periodo_label = "Status atual · agora"
    else:
        escopo_label = "pedidos de exame" if escopo == "exames" else "movimentações de cirurgia"
        periodo_label = f"{de.strftime('%d/%m/%Y')} – {ate.strftime('%d/%m/%Y')}"
    # Links do alternador: a mesma query, só trocando a visão.
    base = {k: v for k, v in query.items() if k != "visao"}

    ctx = dict(
        escopo=escopo,
        escopo_label=escopo_label,
        visao=visao,
        url_visao_periodo=url_for("painel.etapas", **base, visao="periodo"),
        url_visao_atual=url_for("painel.etapas", **base),
        etapas=cards,
        presets=PRESETS, preset=preset, query=query,
        periodo_label=periodo_label,
        total_geral=total_geral,
        total_atrasadas=sum(c["buckets"][3]["total"] for c in cards),
        atualizado_em=datetime.now().strftime("%H:%M"),
    )
    if com_opcoes:
        opcoes = _opcoes_filtro(cur, escopo)
        ctx.update(medicos=opcoes["medicos"], convenios=opcoes["convenios"],
                   empresas=opcoes["empresas"], marcas=opcoes["marcas"])
    return ctx


@bp.route("/etapas")
@login_required
@perfil_required("Painel")
def etapas():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        ctx = _dados_etapas(cur)
    finally:
        cur.close()
        conn.close()
    return render_template("painel/etapas.html", **ctx)


@bp.route("/etapas/cards")
@login_required
@perfil_required("Painel")
def etapas_cards():
    """Só o miolo do painel — é o que a tela cheia recarrega sozinha.

    Devolve o mesmo pedaço de HTML que a página inteira usa, com os mesmos
    filtros da query. O front troca o conteúdo de #etapas no lugar de recarregar
    a página, porque recarregar sairia do fullscreen e o navegador só o devolve
    mediante um clique — que num painel de parede não vem.
    """
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        ctx = _dados_etapas(cur, com_opcoes=False)
    finally:
        cur.close()
        conn.close()
    return render_template("painel/_etapas_conteudo.html", **ctx)


@bp.route("/etapas.csv")
@login_required
@perfil_required("Painel")
def etapas_csv():
    """Mesmos números dos cards — por isso reusa _montar_cards."""
    escopo = _escopo()
    _preset, de, ate = resolver_periodo()
    campo_data = request.args.get("campo_data") or "movimentacao"

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        visao = "periodo" if request.args.get("visao") == "periodo" else "atual"   # padrão: status atual
        _todas, cards, _total = _montar_cards(cur, escopo, de, ate,
                                              campo_data, _filtros_da_query(), visao)
    finally:
        cur.close()
        conn.close()

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Etapa", "Total", "% do total", "< 5d", "< 10d", "< 20d", "> 20d",
                "Tempo médio", "Média histórica"])
    for c in cards:
        w.writerow([c["nome"], c["total"], c["pct"],
                    *[b["total"] for b in c["buckets"]],
                    c["tempo_medio"], c["media_historica"]])

    # utf-8-sig para o Excel abrir os acentos sem perguntar nada.
    return Response(buf.getvalue().encode("utf-8-sig"), mimetype="text/csv",
                    headers={"Content-Disposition":
                             (f'attachment; filename="painel-etapas-{escopo}-atual-{date.today()}.csv"'
                              if visao == "atual" else
                              f'attachment; filename="painel-etapas-{escopo}-{de}-{ate}.csv"')})


@bp.route("/exportar")
@login_required
@perfil_required("Painel")
def exportar():
    """O botão do dashboard leva ao CSV do painel por etapa, no mesmo escopo."""
    return redirect(url_for("painel.etapas_csv",
                            preset=request.args.get("periodo") or "mes"))




# ==============================================================
# 🔹 Painel de atrasos — a régua de escalonamento (app/utils/regua.py)
# ==============================================================
@bp.route("/atrasos")
@login_required
@perfil_required("PainelAtrasos")
def atrasos():
    """Guias paradas além do prazo da etapa, com o nível da régua atingido."""
    from app.utils import regua
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        lista = regua.atrasadas(cur)
        # Quimio ocular não aparece em Solicitações: o card vive na tela da
        # Quimio. Sem a marca, quem procurava a guia em "Solicitação Recebida"
        # concluía que ela não existia.
        try:
            from app.utils import quimio
            codigos = set(quimio.codigos_catalogo(cur))
        except Exception as e:
            print(f"[ATRASOS] catálogo da quimio: {e}")
            codigos = set()
        for g in lista:
            g["Quimio"] = any(p.strip() in codigos for p in (g.get("ProcedimentoIDs") or "").split(","))
        conn.commit()
    finally:
        cur.close()
        conn.close()

    # Quem tem de agir: o orientador responsável pela guia (vínculo ativo).
    try:
        ids = list({g["SolicitacaoID"] for g in lista if g.get("SolicitacaoID")})
        donos = {}
        if ids:
            c2 = get_mysql_connection(); k2 = c2.cursor(dictionary=True)
            try:
                for i in range(0, len(ids), 500):
                    bloco = ids[i:i + 500]
                    k2.execute(f"""SELECT v.SolicitacaoID, o.OrientadorID, o.OrientadorNome
                                     FROM solicitacao_vinculos v
                                     JOIN orientadores o ON o.OrientadorID = v.OrientadorID
                                    WHERE v.Tipo = 'orientador' AND v.Ativo = 1
                                      AND v.SolicitacaoID IN ({", ".join(["%s"] * len(bloco))})""", bloco)
                    for r in k2.fetchall():
                        donos[r["SolicitacaoID"]] = (r["OrientadorID"], r["OrientadorNome"])
            finally:
                k2.close(); c2.close()
        for g in lista:
            g["OrientadorID"], g["OrientadorNome"] = donos.get(g.get("SolicitacaoID"), (0, ""))
    except Exception as e:
        print(f"[ATRASOS] orientador das guias: {e}")
        for g in lista:
            g.setdefault("OrientadorID", 0); g.setdefault("OrientadorNome", "")

    # Onde está parado (antes dos filtros): as etapas com mais guias vencidas.
    gargalos = {}
    for g in lista:
        chave = (g["StatusID"], g["StatusNome"] or str(g["StatusID"]))
        gargalos[chave] = gargalos.get(chave, 0) + 1
    gargalos = sorted(gargalos.items(), key=lambda x: -x[1])
    orientadores = sorted({(g["OrientadorID"] or 0, g["OrientadorNome"] or "Sem orientador") for g in lista},
                          key=lambda x: (x[0] == 0, x[1]))

    # Etapa, convênio e orientador: vários de uma vez (filtro de múltipla escolha).
    orient_sel = [int(v) for v in request.args.getlist("orientador") if v.strip().isdigit()]
    if orient_sel:
        lista = [g for g in lista if (g["OrientadorID"] or 0) in orient_sel]
    etapa = [int(v) for v in request.args.getlist("etapa") if v.strip().isdigit()]
    convenio = [int(v) for v in request.args.getlist("convenio") if v.strip().isdigit()]
    nivel = request.args.get("nivel", type=int)
    etapas = sorted({(g["StatusID"], g["StatusNome"] or str(g["StatusID"])) for g in lista},
                    key=lambda x: x[1])
    convenios = sorted({(g["ConvenioCod"], g["ConvenioNome"] or "—") for g in lista
                        if g["ConvenioCod"]}, key=lambda x: x[1])
    if etapa:
        lista = [g for g in lista if g["StatusID"] in etapa]
    if convenio:
        lista = [g for g in lista if g["ConvenioCod"] in convenio]
    if nivel is not None:
        lista = [g for g in lista if g["NivelAtual"] == nivel]

    def txt(h):
        h = int(h)
        return f"{h // 24}d {h % 24}h" if h >= 24 else f"{h}h"

    for g in lista:
        g["ParadoTxt"], g["PrazoTxt"], g["AtrasoTxt"] = txt(g["HorasParado"]), txt(g["Prazo"]), txt(g["HorasAtraso"])
        p = g.get("Proxima")
        g["ProximaTxt"] = (f"nível {p['Nivel']} em {txt(p['HorasAposPrazo'] - g['HorasAtraso'])}"
                           if p else "")
    por_nivel = {}
    for g in lista:
        por_nivel[g["NivelAtual"]] = por_nivel.get(g["NivelAtual"], 0) + 1
    return render_template("painel/atrasos.html", lista=lista, etapas=etapas,
                           convenios=convenios, por_nivel=por_nivel,
                           gargalos=gargalos, orientadores=orientadores,
                           filtros={"etapa": etapa, "convenio": convenio, "nivel": nivel,
                                    "orientador": orient_sel})


# ==============================================================
# 🔹 Paradas na Agenda — lista por orientador, com "mover de etapa"
# ==============================================================
@bp.route("/agenda-paradas")
@login_required
@perfil_required("Painel")
def agenda_paradas():
    """Os atendimentos do quadro "Paradas por orientador", agrupados."""
    from app.utils import tempos
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        linhas = _agenda_paradas(cur)
        destino_padrao = tempos.destinos(cur)["concluido"]
        cur.execute("""SELECT StatusID, StatusNome FROM statusautorizacao
                        WHERE Ativo = 1 ORDER BY StatusNome""")
        etapas = cur.fetchall()
    finally:
        cur.close()
        conn.close()

    grupos = {}
    for r in linhas:
        r["DataTxt"] = r["DataAgendamento"].strftime("%d/%m/%Y %H:%M")
        r["ParadaTxt"] = _dur(float(r["Horas"] or 0))
        chave = (r["OrientadorID"], r["OrientadorNome"] or "Sem orientador")
        grupos.setdefault(chave, []).append(r)
    grupos = [{"id": oid, "nome": nome, "itens": itens}
              for (oid, nome), itens in grupos.items()]
    grupos.sort(key=lambda g: (g["id"] is None, -len(g["itens"]), g["nome"]))
    foco = request.args.get("orientador", type=int)
    return render_template("painel/agenda_paradas.html", grupos=grupos, total=len(linhas),
                           etapas=etapas, destino_padrao=destino_padrao, foco=foco)


@bp.route("/agenda-paradas/mover", methods=["POST"])
@login_required
@perfil_required("Painel")
def agenda_paradas_mover():
    """Conclui os atendimentos marcados e move a solicitação para a etapa escolhida.

    O agendamento vira "Realizado" (sai da lista e a Agenda o mostra como
    concluído) e recebe o carimbo DevolvidoEm: sem ele, retorno_agenda veria um
    "Realizado" novo e moveria a solicitação de novo para o destino padrão,
    por cima da etapa escolhida aqui. Solicitação que já está na etapa de
    destino não ganha linha repetida no histórico.
    """
    from app.routes.auditoria import auditar_acao
    from app.utils.retorno_agenda import _mover
    ids = [int(x) for x in request.form.getlist("ag") if x.isdigit()]
    destino = request.form.get("destino", type=int)
    volta = request.form.get("volta") or url_for("painel.agenda_paradas")
    if not ids or not destino:
        flash("Selecione ao menos um paciente e a etapa de destino.", "warning")
        return redirect(volta)

    usuario = (session.get("UsuarioNome") or session.get("Nome")
               or session.get("nome_usuario") or session.get("nome")
               or (session.get("user") or {}).get("Nome") or "Usuário")
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    movidos, feitos = 0, []
    try:
        cur.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (destino,))
        etapa = cur.fetchone()
        if not etapa:
            flash("Etapa de destino inválida.", "danger")
            return redirect(volta)
        nome_etapa = etapa["StatusNome"]
        # Só os que ainda estão parados e dentro das marcas do usuário: um POST
        # de uma tela antiga não pode mexer em atendimento já resolvido.
        validos = {r["AgendamentoID"]: r for r in _agenda_paradas(cur)}
        for ag in ids:
            r = validos.get(ag)
            if not r:
                continue
            quando = r["DataAgendamento"].strftime("%d/%m/%Y %H:%M")
            texto = (f"Atendimento de {quando} concluído pelo painel (paradas na agenda) "
                     f"por {usuario}; movido para {nome_etapa}.")
            cur.execute("""UPDATE agendamentos
                              SET StatusAgendamento = 'Realizado',
                                  DevolvidoEm = NOW(), DevolvidoMotivo = 'concluido'
                            WHERE AgendamentoID = %s""", (ag,))
            cur.execute("""SELECT h.StatusID FROM autorizacaostatushistorico h
                            WHERE h.SolicitacaoID = %s ORDER BY h.Posicao DESC LIMIT 1""",
                        (r["SolicitacaoID"],))
            atual = (cur.fetchone() or {}).get("StatusID")
            if atual != destino:
                _mover(cur, r["SolicitacaoID"], destino, texto)
                movidos += 1
            conn.commit()
            feitos.append((r, atual))
    except Exception as e:
        conn.rollback()
        flash(f"Erro ao mover: {e}", "danger")
        return redirect(volta)
    finally:
        cur.close()
        conn.close()

    for r, atual in feitos:
        try:
            auditar_acao(modulo="Agenda", acao="STATUS_AGENDA",
                         descricao=f"Atendimento concluído e solicitação movida para "
                                   f"'{nome_etapa}' pelo painel por {usuario}.",
                         solicitacao_id=r["SolicitacaoID"],
                         campos={"StatusAgendamento": [r["StatusAgendamento"] or "", "Realizado"],
                                 "StatusID": [atual or "", destino]}, origem="SGC")
        except Exception as e:
            print(f"[PAINEL] auditoria paradas {r['SolicitacaoID']}: {e}")
    flash(f"{len(feitos)} atendimento(s) concluído(s); {movidos} solicitação(ões) "
          f"movida(s) para {nome_etapa}.")
    return redirect(volta)


# ==============================================================
# 🔹 Etapas — a listagem da Autorização com TODAS as etapas nas abas
# ==============================================================
def _abas_todas_etapas(cur):
    """Todas as etapas de cirurgia, na ordem do painel, no formato das abas."""
    return [{"StatusID": e["id"], "StatusNome": e["nome"]}
            for e in _etapas_do_escopo(cur, "cirurgia")]


@bp.route("/etapas/fila", methods=["GET", "POST"])
@login_required
@perfil_required("Painel")
def etapas_fila():
    """A mesma tela de Autorização, com uma aba por etapa — o destino do clique
    nos cards do Painel por etapa.

    A Autorização e a Autorização Orientador mostram só as etapas do próprio
    menu, e o card de "Solicitação Recebida" ou "Tratando por outro sistema"
    levava a uma aba que não existe lá. Aqui as abas são todas as etapas, e o
    acesso é pelo módulo Painel. A listagem, os cards e o "Enviar para" são os
    da Autorização (autorizacao.autorizacao), chamada sem as travas de menu dela.
    """
    import inspect
    from flask import g
    from app.routes import autorizacao as aut
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        g.aut_status_list = _abas_todas_etapas(cur)
    finally:
        cur.close()
        conn.close()
    g.aut_titulo = "Etapas"
    g.aut_com_quimio = True   # mesmas guias que o card do Painel conta (ver autorizacao._fora_quimio)
    g.aut_menu = "painel_etapas"
    g.aut_rota = "painel.etapas_fila"
    g.aut_rota_contadores = "painel.etapas_fila_contadores"
    resposta = inspect.unwrap(aut.autorizacao)()
    # Depois de mover a etapa a Autorização redireciona para si mesma; aqui a
    # pessoa volta para esta tela, na aba de destino.
    if getattr(resposta, "status_code", 200) in (301, 302, 303):
        from urllib.parse import urlparse
        destino = urlparse(resposta.headers.get("Location") or "")
        if destino.path.rstrip("/").endswith("/autorizacao"):
            resposta.headers["Location"] = url_for("painel.etapas_fila") + (
                f"?{destino.query}" if destino.query else "")
    return resposta


@bp.route("/etapas/fila/contadores")
@login_required
@perfil_required("Painel")
def etapas_fila_contadores():
    import inspect
    from flask import g
    from app.routes import autorizacao as aut
    g.aut_com_quimio = True
    return inspect.unwrap(aut.autorizacao_contadores)()
