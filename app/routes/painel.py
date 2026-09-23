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
                   Response, session)

from app.utils.database import get_mysql_connection
from app.utils.convenios import filtro_sql as filtro_convenios
from app.utils.decorators import login_required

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
    return {k: (request.args.get(k) or None)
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
            where.append(f"{coluna} = %s")
            params.append(filtros[campo])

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
            where.append(f"{coluna} = %s")
            params.append(filtros[campo])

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
    # para vigiar.
    cur.execute(f"""
        SELECT COUNT(*) n
          FROM (SELECT SolicitacaoID, MAX(StatusHistoricoID) Ultimo
                  FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.Ultimo
          JOIN (SELECT DISTINCT SolicitacaoID, Marca, ConvenioCod FROM solicitacoes) s
            ON s.SolicitacaoID = h.SolicitacaoID
         WHERE s.Marca IN ({ph}){filtro_convenios('s')} AND h.DataRegistro < NOW() - INTERVAL 20 DAY
    """, marcas)
    paradas = (cur.fetchone() or {}).get("n", 0)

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
         "hint": "na etapa atual"},
    ]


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

    cur.execute(f"SELECT COUNT(*) n {base} AND h.DataRegistro < NOW() - INTERVAL 20 DAY", marcas)
    n = (cur.fetchone() or {}).get("n", 0)
    if n:
        alertas.append({"titulo": "Paradas há mais de 20 dias", "total": n, "tom": "alert",
                        "hint": "sem mudança de etapa", "url": url_for("autorizacao.autorizacao")})

    cur.execute(f"SELECT COUNT(*) n {base} AND h.StatusID IN (7, 8)", marcas)
    n = (cur.fetchone() or {}).get("n", 0)
    if n:
        alertas.append({"titulo": "Com pendência ou exigência", "total": n, "tom": "warn",
                        "hint": "aguardando resposta", "url": url_for("autorizacao.autorizacao")})

    # Sem convênio, a guia não pode ser enviada para autorização — a tela de
    # Autorização já desabilita os botões dela.
    cur.execute(f"SELECT COUNT(*) n {base} AND (s.ConvenioCod IS NULL OR s.ConvenioCod = 0)", marcas)
    n = (cur.fetchone() or {}).get("n", 0)
    if n:
        alertas.append({"titulo": "Sem convênio informado", "total": n, "tom": "warn",
                        "hint": "não podem seguir para autorização",
                        "url": url_for("solicitacao.solicitacao")})

    cur.execute(f"SELECT COUNT(*) n {base} AND h.StatusID = 11", marcas)
    n = (cur.fetchone() or {}).get("n", 0)
    if n:
        alertas.append({"titulo": "Negadas", "total": n, "tom": "info",
                        "hint": "aguardando revalidação", "url": url_for("autorizacao.autorizacao")})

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
        realizados_mes=realizados_mes, realizados_delta="nos últimos 14 dias",
        titulo_hoje="Exames de hoje" if ex else "Cirurgias de hoje",
        titulo_serie="Pedidos recebidos" if ex else "Cirurgias realizadas",
        agendadas_label="pedidos" if ex else "agendadas",
    )


def _montar_cards(cur, escopo, de, ate, campo_data, filtros):
    """Cards de etapa prontos — mesma conta usada pelo CSV."""
    etapas = _etapas_do_escopo(cur, escopo)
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
            "url": url_for(destino, status=e["id"]) if escopo == "exames"
                   else url_for(destino, status_id=e["id"]),
        })
    return etapas, cards, total_geral


@bp.route("/etapas")
@login_required
def etapas():
    escopo = _escopo()
    ex = escopo == "exames"
    preset, de, ate = resolver_periodo()
    campo_data = request.args.get("campo_data") or "movimentacao"
    filtros = _filtros_da_query()

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _todas, cards, total_geral = _montar_cards(cur, escopo, de, ate, campo_data, filtros)
        opcoes = _opcoes_filtro(cur, escopo)
    finally:
        cur.close()
        conn.close()

    query = {k: v for k, v in {**filtros, "campo_data": campo_data,
                               "de": de.isoformat(), "ate": ate.isoformat()}.items() if v}

    return render_template(
        "painel/etapas.html",
        escopo=escopo,
        escopo_label="pedidos de exame" if ex else "movimentações de cirurgia",
        etapas=cards,
        presets=PRESETS, preset=preset, query=query,
        periodo_label=f"{de.strftime('%d/%m/%Y')} – {ate.strftime('%d/%m/%Y')}",
        total_geral=total_geral,
        total_atrasadas=sum(c["buckets"][3]["total"] for c in cards),
        medicos=opcoes["medicos"], convenios=opcoes["convenios"],
        empresas=opcoes["empresas"], marcas=opcoes["marcas"],
    )


@bp.route("/etapas.csv")
@login_required
def etapas_csv():
    """Mesmos números dos cards — por isso reusa _montar_cards."""
    escopo = _escopo()
    _preset, de, ate = resolver_periodo()
    campo_data = request.args.get("campo_data") or "movimentacao"

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _todas, cards, _total = _montar_cards(cur, escopo, de, ate,
                                              campo_data, _filtros_da_query())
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
                             f'attachment; filename="painel-etapas-{escopo}-{de}-{ate}.csv"'})


@bp.route("/exportar")
@login_required
def exportar():
    """O botão do dashboard leva ao CSV do painel por etapa, no mesmo escopo."""
    return redirect(url_for("painel.etapas_csv",
                            preset=request.args.get("periodo") or "mes"))


