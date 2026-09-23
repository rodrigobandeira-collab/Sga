"""
Modo Exames — solicitações de exame vindas do PEP do MV.

Duas telas:
    /exames            fila das solicitações que exigem autorização
    /exames/catalogo   onde a equipe marca quais exames exigem autorização

O catálogo é espelho do MV (código, nome, quantas vezes foi pedido); a única coluna
que o SGC escreve é RequerAutorizacao. É essa marcação que decide o que o
sincronizador traz — sem ela, seriam ~11 mil itens por ano.
"""
from datetime import date, datetime, timedelta

from flask import (Blueprint, render_template, request, jsonify, session,
                   redirect, url_for, make_response)

from app.utils.database import get_mysql_connection
from app.utils.convenios import filtro_sql as filtro_convenios
from app.utils.decorators import login_required, perfil_required
from app.services.helpers import formatar_espera
from app.utils import mv_agenda_exame

# Etapas em que o exame pode ser agendado no MV, e para onde vai depois.
# Duas rotinas: exame que exige autorização chega em "Liberada" (12); exame que
# NÃO exige entra na fila de agendamento em "Para Agendar" (35). Nas duas, o botão
# "Agendar no MV" aparece e, ao agendar, move para "Agendada" (2).
STATUS_LIBERADA = 12          # "Liberada" (fim do fluxo de autorização)
STATUS_PARA_AGENDAR = 35      # "Para Agendar" (fila de agendamento, sem autorização)
STATUS_AGENDADA = 2           # "Solicitação Agendada"
STATUS_AGENDAVEIS = (STATUS_LIBERADA, STATUS_PARA_AGENDAR)

bp = Blueprint("exames", __name__)

STATUS_PADRAO = 1

# Uma página por rolagem. O mesmo número da Autorização, para as duas telas
# carregarem no mesmo ritmo.
PAGE_SIZE = 20

# Preferência de visualização, por tela. O handoff pede um cookie próprio: quem
# usa cards na fila de exames não necessariamente usa cards na autorização.
COOKIE_VIEW = "sga_view_exames"
# "Todas as solicitações" tem cookie próprio pelo mesmo motivo da fila: são
# listas com volumes diferentes, e quem usa cards numa pode querer tabela na outra.
COOKIE_VIEW_DEMANDA = "sga_view_demanda"


def _view_escolhida(cookie=COOKIE_VIEW):
    """cards | table — querystring, depois cookie, e cards como padrão."""
    view = (request.args.get("view") or "").strip().lower()
    if view in ("cards", "table"):
        return view
    return request.cookies.get(cookie) or "cards"


def _tipo_slug(tipo):
    """IMAGEM -> imagem. As classes de cor da etiqueta usam o slug."""
    return (tipo or "").strip().lower()


def chave_pedido(tipo_exame, pedido_id):
    """Identificador do pedido de exame para as tabelas auxiliares.

    Anexos, lembretes e pendências guardam o vínculo numa coluna
    `SolicitacaoID varchar(20)`. Exames não têm SolicitacaoID: a identidade é o
    par (TipoExame, PedidoID). Este par vira uma chave curta e sem hífen —
    "EXI3097", "EXL412" — por dois motivos:

      - sem hífen porque o id do anexo é montado como "<chave>-<ts>-<i>" e a
        contagem por solicitação corta no primeiro hífen (SUBSTRING_INDEX);
      - com prefixo EX porque SolicitacaoID de cirurgia começa com "M", então
        as duas famílias nunca colidem na mesma coluna.
    """
    inicial = (str(tipo_exame or "")[:1] or "X").upper()
    return f"EX{inicial}{pedido_id}"


def _telefone_fmt(valor):
    d = "".join(ch for ch in str(valor or "") if ch.isdigit())
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return valor or "—"


@bp.route("/exames/entrar")
@login_required
@perfil_required("Exames")
def entrar_modo():
    """Entra no Modo Exames — troca o contexto da interface inteira.

    Mantida por causa de links antigos; a troca de verdade é core.trocar_modo,
    que também recusa um modo ao qual o usuário não tem acesso.
    """
    from app.utils import modo as modo_util

    modo_util.definir_modo("exames")
    return redirect(url_for("exames.fila"))


@bp.route("/exames/sair")
@login_required
def sair_modo():
    """Volta ao modo Cirurgias."""
    from app.utils import modo as modo_util

    modo_util.definir_modo("cirurgia")
    return redirect(url_for("painel.index"))


def _etapas(cur, tela="exames"):
    """Etapas de uma tela de exames, na ordem configurada em status_etapas_tela.
    tela='exames' é a fila de autorização; 'exames_agendamento' é a de agendar."""
    cur.execute("""
        SELECT s.StatusID, s.StatusNome
          FROM status_etapas_tela e
          JOIN statusautorizacao s ON s.StatusID = e.StatusID
         WHERE e.Tela = %s
         ORDER BY e.Ordem
    """, (tela,))
    return cur.fetchall()


def _transicoes(cur):
    """Para onde cada etapa pode enviar, conforme status_transicao."""
    cur.execute("""
        SELECT t.StatusOrigemID, t.StatusDestinoID, s.StatusNome
          FROM status_transicao t
          JOIN statusautorizacao s ON s.StatusID = t.StatusDestinoID
         WHERE t.StatusOrigemID IN (SELECT StatusID FROM status_etapas_tela WHERE Tela = 'exames')
         ORDER BY t.StatusOrigemID, s.StatusNome
    """)
    destinos = {}
    for r in cur.fetchall():
        destinos.setdefault(r["StatusOrigemID"], []).append(
            {"StatusID": r["StatusDestinoID"], "StatusNome": r["StatusNome"]}
        )
    return destinos


@bp.route("/exames")
@login_required
@perfil_required("Exames")
def fila():
    """Fila de exames que EXIGEM autorização (rotina de autorização)."""
    return _fila("exames", "exames.fila", "Fila de Exames",
                 "Solicitações de exame vindas do PEP do MV que exigem autorização.")


@bp.route("/exames/agendamento")
@login_required
@perfil_required("Exames")
def fila_agendamento():
    """Fila de exames que NÃO exigem autorização (rotina de agendamento)."""
    return _fila("exames_agendamento", "exames.fila_agendamento", "Agendar exames",
                 "Exames sem autorização prévia, prontos para agendar no MV.")


def _fila(tela, endpoint, titulo, lead):
    """Fila de pedidos de exame, em abas por etapa.

    Duas visualizações (cards / tabela densa) e scroll infinito, como as telas
    de Autorização: a resposta a X-Partial traz só os itens de _lista_fila.html
    e a próxima URL vai no cabeçalho X-Next-Url.
    """
    busca = (request.args.get("q") or request.args.get("busca") or "").strip()
    status_id = request.args.get("status") or ""
    tipo = request.args.get("tipo") or ""
    medico = request.args.get("medico") or ""
    view = _view_escolhida()
    is_partial = request.headers.get("X-Partial") == "1"
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1

    # Convênios desmarcados em Configurações › Convênios não aparecem na fila.
    # Sai como SQL pronto (sem %s) porque o mesmo trecho é colado em consultas
    # com listas de parâmetros diferentes — ver app/utils/convenios.py.
    where = ["1=1" + filtro_convenios("se")]
    params = []
    if busca:
        where.append("(se.PacienteNome LIKE %s OR se.NomeExame LIKE %s "
                     "OR se.MedicoNome LIKE %s OR se.PedidoID = %s)")
        curinga = f"%{busca}%"
        params += [curinga, curinga, curinga, busca]
    if medico:
        where.append("se.MedicoCod = %s")
        params.append(medico)
    # O contador por tipo é o próprio seletor de tipo: se ele já viesse filtrado
    # por tipo, "laboratório" mostraria zero justamente quando se está em imagem.
    # Por isso a condição do tipo entra depois da cópia.
    where_sem_tipo = list(where)
    params_sem_tipo = list(params)
    if tipo:
        where.append("se.TipoExame = %s")
        params.append(tipo)

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        etapas = _etapas(cur, tela)
        transicoes = _transicoes(cur)

        # Sem etapa escolhida, abre na primeira configurada — como as telas de autorização.
        if not status_id and etapas:
            status_id = str(etapas[0]["StatusID"])
        # Guardado ANTES da etapa entrar: as abas e os contadores por tipo têm de
        # responder "onde estão os pedidos deste médico", e não repetir o total
        # geral. Enquanto contavam tudo, escolher um médico deixava a aba com 418
        # e a lista com 4 — parecia filtro quebrado.
        where_sem_status = list(where)
        params_sem_status = list(params)
        if status_id:
            where.append("se.StatusID = %s")
            params.append(status_id)

        filtro_sql = " AND ".join(where)

        # Pagina por PEDIDO, e não por item: o card é o pedido, com os exames
        # listados dentro. Paginar por item cortaria um pedido ao meio.
        cur.execute(f"""
            SELECT COUNT(*) AS Total FROM (
                SELECT se.TipoExame, se.PedidoID
                  FROM solicitacoes_exames se
                 WHERE {filtro_sql}
                 GROUP BY se.TipoExame, se.PedidoID
            ) x
        """, params)
        status_total = (cur.fetchone() or {}).get("Total", 0)

        cur.execute(f"""
            SELECT se.TipoExame, se.PedidoID, MAX(se.DataSolicitacao) AS Ordem
              FROM solicitacoes_exames se
             WHERE {filtro_sql}
             GROUP BY se.TipoExame, se.PedidoID
             ORDER BY Ordem DESC, se.PedidoID DESC
             LIMIT %s OFFSET %s
        """, params + [PAGE_SIZE, (page - 1) * PAGE_SIZE])
        chaves = [(r["TipoExame"], r["PedidoID"]) for r in cur.fetchall()]

        pedidos = []
        if chaves:
            cond = " OR ".join(["(se.TipoExame = %s AND se.PedidoID = %s)"] * len(chaves))
            achatado = [v for par in chaves for v in par]
            cur.execute(f"""
                SELECT se.*, sa.StatusNome
                  FROM solicitacoes_exames se
                  LEFT JOIN statusautorizacao sa ON sa.StatusID = se.StatusID
                 WHERE {cond}
                 ORDER BY se.DataSolicitacao DESC, se.PedidoID, se.SolicitacaoExameID
            """, achatado)
            itens = cur.fetchall()

            indice = {}
            for it in itens:
                chave = (it["TipoExame"], it["PedidoID"])
                card = indice.get(chave)
                if card is None:
                    data = it.get("DataSolicitacao")
                    card = dict(it)
                    card["Exames"] = []
                    card["TipoSlug"] = _tipo_slug(it.get("TipoExame"))
                    card["DataFmt"] = data.strftime("%d/%m/%Y") if hasattr(data, "strftime") else "—"
                    card["TelefoneFmt"] = _telefone_fmt(it.get("PacienteTelefone"))
                    card["Destinos"] = transicoes.get(it.get("StatusID"), [])
                    card["Chave"] = chave_pedido(it.get("TipoExame"), it.get("PedidoID"))
                    indice[chave] = card
                    pedidos.append(card)
                card["Exames"].append({
                    "SolicitacaoExameID": it["SolicitacaoExameID"],
                    "CodigoExame": it["CodigoExame"],
                    "NomeExame": it["NomeExame"],
                    "Lateralidade": it["Lateralidade"],
                    "Realizado": it["Realizado"],
                })
            # A ordem do GROUP BY é a que vale; o dicionário só agrupa.
            ordem = {c: i for i, c in enumerate(chaves)}
            pedidos.sort(key=lambda c: ordem.get((c["TipoExame"], c["PedidoID"]), 0))

        _anexar_extras(cur, pedidos)
        _tempo_na_etapa(cur, pedidos)
        for card in pedidos:
            # A tabela densa corta a lista de exames de um pedido; o botão
            # "ver N exames" abre o mesmo modal de Todas as solicitações.
            card["EtapaFmt"] = card.get("StatusNome")
            card["Situacao"] = {"classe": "ok", "texto": card.get("StatusNome") or "Na fila",
                                "detalhe": "Etapa atual do pedido"}
            card["Detalhe"] = _detalhe_pedido(card)

        cur.execute("""
            SELECT TipoExame, COUNT(DISTINCT PedidoID) AS Total
              FROM solicitacoes_exames se
             WHERE """ + " AND ".join(where_sem_tipo) + """
             GROUP BY TipoExame
        """, params_sem_tipo)
        por_tipo = {r["TipoExame"]: r["Total"] for r in cur.fetchall()}

        # Contagem por etapa para as abas — conta pedidos, não itens, para bater
        # com o número de cards mostrados, e já com busca, tipo e médico
        # aplicados, que é o que a aba precisa dizer.
        cur.execute("""
            SELECT StatusID, COUNT(DISTINCT CONCAT(TipoExame, '-', PedidoID)) AS Total
              FROM solicitacoes_exames se
             WHERE """ + " AND ".join(where_sem_status) + """
             GROUP BY StatusID
        """, params_sem_status)
        contadores = {r["StatusID"]: r["Total"] for r in cur.fetchall()}

        cur.execute("SELECT COUNT(*) AS Total FROM exames_catalogo WHERE RequerAutorizacao = 1")
        marcados = (cur.fetchone() or {}).get("Total", 0)

        # Só os médicos com pedido NAS ETAPAS DESTA TELA. Listar todos deixava
        # no select médicos cujos pedidos só existem na outra rotina: escolher um
        # deles esvaziava a lista e parecia que o filtro não funcionava.
        ids_etapas = [e["StatusID"] for e in etapas]
        if ids_etapas:
            ph = ", ".join(["%s"] * len(ids_etapas))
            cur.execute(f"""
                SELECT se.MedicoCod,
                       COALESCE(MAX(se.MedicoNome), CONCAT('Médico ', se.MedicoCod)) AS MedicoNome
                  FROM solicitacoes_exames se
                 WHERE se.MedicoCod IS NOT NULL
                   AND se.StatusID IN ({ph}){filtro_convenios("se")}
                 GROUP BY se.MedicoCod
                 ORDER BY MedicoNome
            """, ids_etapas)
            medicos = cur.fetchall()
        else:
            medicos = []
    finally:
        cur.close()
        conn.close()

    filtros = {"q": busca, "status": status_id, "tipo": tipo, "medico": medico}
    # Jinja não tem dict comprehension: o dicionário dos parâmetros ativos sai
    # pronto daqui, para o template só fazer dict(query, view='cards').
    query = {k: v for k, v in filtros.items() if v}
    carregados = (page - 1) * PAGE_SIZE + len(pedidos)
    proxima = None
    if carregados < status_total:
        proxima = url_for(endpoint, page=page + 1, view=view, **query)

    if is_partial:
        # Só os itens; o JS concatena em #lista e lê a próxima URL do cabeçalho.
        html = render_template("exames/_lista_fila.html", pedidos=pedidos, view=view,
                               endpoint=endpoint)
        resposta = make_response(html)
        if proxima:
            resposta.headers["X-Next-Url"] = proxima
        return resposta

    from app.utils.sync_info import info_sincronizacao
    resposta = make_response(render_template(
        "exames/fila.html",
        pedidos=pedidos, etapas=etapas, transicoes=transicoes, query=query, medicos=medicos,
        contadores=contadores, etapa_atual=int(status_id) if status_id else None,
        por_tipo=por_tipo, marcados=marcados, filtros=filtros, view=view,
        status_total=status_total, next_url=proxima,
        sync=info_sincronizacao("exames"),
        endpoint=endpoint, titulo=titulo, lead=lead,
    ))
    resposta.set_cookie(COOKIE_VIEW, view, max_age=60 * 60 * 24 * 365, samesite="Lax")
    return resposta


# A rota antiga apontava para o endpoint `exames.exames`; manter o apelido evita
# quebrar url_for espalhados por templates e favoritos já salvos.
bp.add_url_rule("/exames/fila", endpoint="exames", view_func=fila)


def _filtro_catalogo(busca, tipo, apenas_marcados, grupo=None):
    """WHERE e parâmetros do catálogo — usado pela tela e pela ação em massa.

    Uma função só para os dois: se a tela filtrasse de um jeito e o "marcar
    todos" de outro, o botão agiria sobre um conjunto diferente do que está na
    frente do usuário.
    """
    where = ["1=1"]
    params = []
    if busca:
        where.append("(NomeExame LIKE %s OR CodigoExame = %s)")
        params += [f"%{busca}%", busca]
    if tipo:
        where.append("TipoExame = %s")
        params.append(tipo)
    if apenas_marcados:
        where.append("RequerAutorizacao = 1")
    if grupo:
        # "(sem grupo)" é uma opção de verdade: há exame cujo código de
        # faturamento não casa com nenhum item da PRO_FAT.
        if grupo == "__sem__":
            where.append("(GrupoNome IS NULL OR GrupoNome = '')")
        else:
            where.append("GrupoNome = %s")
            params.append(grupo)
    return " AND ".join(where), params


@bp.route("/exames/catalogo")
@login_required
@perfil_required("Exames")
def catalogo():
    """Catálogo de exames, para marcar quais exigem autorização.

    Dois modos:
      - por exame (padrão): escolhe-se o exame e, nele, os convênios;
      - por convênio (?convenio=<cod>): escolhe-se o convênio e marcam-se os
        exames de uma vez. Era o que faltava para "no SASSEPE tudo precisa de
        autorização" sem abrir 376 exames um a um.
    """
    busca = (request.args.get("q") or request.args.get("busca") or "").strip()
    tipo = request.args.get("tipo") or ""
    apenas_marcados = request.args.get("marcados") == "1"
    grupo = request.args.get("grupo") or ""
    try:
        convenio_sel = int(request.args.get("convenio") or 0) or None
    except (TypeError, ValueError):
        convenio_sel = None

    filtro, params = _filtro_catalogo(busca, tipo, apenas_marcados, grupo)

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(f"""
            SELECT * FROM exames_catalogo
             WHERE {filtro}
             ORDER BY RequerAutorizacao DESC, QtdSolicitacoes DESC
             LIMIT 1000
        """, params)
        exames_lista = cur.fetchall()

        # Convênios de cada exame, numa consulta só. Fazer um SELECT por linha
        # seriam mil idas ao banco para render uma tela.
        ids = [e["ExameCatalogoID"] for e in exames_lista]
        vinculos = {}
        if ids:
            ph = ",".join(["%s"] * len(ids))
            cur.execute(f"""
                SELECT ec.ExameCatalogoID, ec.ConvenioCod,
                       COALESCE(c.ConvenioNome, CONCAT('Convênio ', ec.ConvenioCod)) AS ConvenioNome,
                       COALESCE(c.Ativo, 0) AS Ativo
                  FROM exames_catalogo_convenio ec
                  LEFT JOIN convenios c ON c.ConvenioCod = ec.ConvenioCod
                 WHERE ec.ExameCatalogoID IN ({ph})
                 ORDER BY ConvenioNome
            """, ids)
            for v in cur.fetchall():
                vinculos.setdefault(v["ExameCatalogoID"], []).append(v)
        for e in exames_lista:
            e["Convenios"] = vinculos.get(e["ExameCatalogoID"], [])

        # Lista para os checkboxes. Inativos entram só se já estiverem marcados
        # em algum exame — some da escolha, mas não apaga o que já existe.
        cur.execute("""
            SELECT ConvenioCod, ConvenioNome, Ativo FROM convenios
             WHERE (Ativo = 1 AND TrazerSolicitacoes = 1)
                OR ConvenioCod IN (SELECT ConvenioCod FROM exames_catalogo_convenio)
             ORDER BY ConvenioNome
        """)
        convenios = cur.fetchall()

        cur.execute("""
            SELECT COUNT(*) AS Total,
                   SUM(CASE WHEN RequerAutorizacao = 1 THEN 1 ELSE 0 END) AS Marcados
              FROM exames_catalogo
        """)
        totais = cur.fetchone() or {"Total": 0, "Marcados": 0}

        # Marcado sem convênio não exige autorização de ninguém: a tela precisa
        # dizer isso, senão a configuração parece pronta e não é.
        cur.execute("""
            SELECT COUNT(*) AS N FROM exames_catalogo e
             WHERE e.RequerAutorizacao = 1
               AND NOT EXISTS (SELECT 1 FROM exames_catalogo_convenio c
                                WHERE c.ExameCatalogoID = e.ExameCatalogoID)
        """)
        totais["SemConvenio"] = (cur.fetchone() or {}).get("N", 0)

        # Quantas regras (exame × convênio) existem ao todo, e quantos convênios
        # há para escolher — a coluna "Todos os convênios" depende do segundo.
        cur.execute("""SELECT GrupoNome, COUNT(*) AS N FROM exames_catalogo
                        WHERE GrupoNome IS NOT NULL AND GrupoNome <> ''
                        GROUP BY GrupoNome ORDER BY GrupoNome""")
        grupos = cur.fetchall()

        cur.execute("SELECT COUNT(*) AS N FROM exames_catalogo_convenio")
        totais["Regras"] = (cur.fetchone() or {}).get("N", 0)
        totais["TotalConvenios"] = len(convenios)
    finally:
        cur.close()
        conn.close()

    for e in exames_lista:
        e["TipoSlug"] = _tipo_slug(e.get("TipoExame"))
        e["NoConvenio"] = (convenio_sel is not None and
                           any(v["ConvenioCod"] == convenio_sel for v in e["Convenios"]))

    convenio_nome = next((c["ConvenioNome"] for c in convenios
                          if c["ConvenioCod"] == convenio_sel), None) if convenio_sel else None
    if convenio_sel:
        totais["NoConvenio"] = sum(1 for e in exames_lista if e["NoConvenio"])

    return render_template(
        "exames/catalogo.html",
        exames=exames_lista,
        convenios=convenios,
        totais=totais,
        convenio_sel=convenio_sel,
        convenio_nome=convenio_nome,
        grupos=grupos,
        filtros={"q": busca, "tipo": tipo, "marcados": apenas_marcados, "grupo": grupo},
    )


@bp.route("/exames/<int:exame_id>/convenios", methods=["GET", "POST"])
@login_required
@perfil_required("Exames")
def convenios_exame(exame_id):
    """Lê e grava a lista de convênios em que o exame exige autorização.

    GET  devolve TODOS os convênios com a marca de quais estão na regra — o
         painel precisa mostrar o que dá para escolher, não só o já escolhido.
    POST **substitui** a lista inteira (o handoff é explícito nisso) e ajusta a
         flag RequerAutorizacao junto: lista vazia significa que o exame deixou
         de exigir autorização, e deixar a flag ligada mostraria na tela uma
         regra que o sincronizador ignora.

    Abrir o painel não escreve nada. Era esse o principal defeito da versão
    anterior: clicar na linha já criava a regra.
    """
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT ExameCatalogoID, NomeExame, CodigoExame, CodigoFaturamento, "
                    "RequerAutorizacao, AgendaSetor, AgendaRecurso, AgendaNome "
                    "FROM exames_catalogo WHERE ExameCatalogoID = %s",
                    (exame_id,))
        exame = cur.fetchone()
        if not exame:
            return jsonify({"error": "Exame não encontrado."}), 404

        if request.method == "POST":
            dados = request.get_json(silent=True) or {}
            try:
                escolhidos = sorted({int(c) for c in (dados.get("convenios") or [])})
            except (TypeError, ValueError):
                return jsonify({"error": "Convênio inválido."}), 400

            usuario = (session.get("user") or {}).get("Nome") or session.get("usuario_id")
            antes = _convenios_do_exame(cur, exame_id)

            cur.execute("DELETE FROM exames_catalogo_convenio WHERE ExameCatalogoID = %s",
                        (exame_id,))
            if escolhidos:
                cur.executemany(
                    """INSERT INTO exames_catalogo_convenio
                           (ExameCatalogoID, ConvenioCod, NomeUsuario)
                       VALUES (%s, %s, %s)""",
                    [(exame_id, c, str(usuario)[:100] if usuario else None) for c in escolhidos])

            cur.execute("UPDATE exames_catalogo SET RequerAutorizacao = %s WHERE ExameCatalogoID = %s",
                        (1 if escolhidos else 0, exame_id))
            conn.commit()

            _auditar_regra(exame, antes, escolhidos)

        agenda = None
        if exame["AgendaSetor"] is not None and exame["AgendaRecurso"] is not None:
            agenda = {"setor": exame["AgendaSetor"], "recurso": exame["AgendaRecurso"],
                      "nome": exame["AgendaNome"]}
        return jsonify({
            "exame": {"id": exame_id, "nome": exame["NomeExame"],
                      "codigo": exame["CodigoExame"], "tuss": exame["CodigoFaturamento"]},
            "convenios": _listar_convenios(cur, exame_id),
            "agenda": agenda,
        })
    except Exception as e:
        conn.rollback()
        print(f"[EXAMES] Erro nos convênios do exame {exame_id}: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": "Não foi possível salvar os convênios."}), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/exames/agendas_mv")
@login_required
@perfil_required("Exames")
def agendas_mv():
    """Lista as agendas de exame do MV (setor/recurso), para vincular no catálogo."""
    return jsonify(mv_agenda_exame.listar_agendas_exame())


@bp.route("/exames/<int:exame_id>/agenda", methods=["POST"])
@login_required
@perfil_required("Exames")
def vincular_agenda_exame(exame_id):
    """Vincula (ou desvincula) uma agenda de exames ao procedimento. Quando
    vinculada, o agendamento oferece só essa agenda automaticamente.

    JSON: {setor, recurso, nome} para vincular; {} ou nulos para desvincular."""
    d = request.get_json(silent=True) or {}
    setor = d.get("setor")
    recurso = d.get("recurso")
    nome = (d.get("nome") or "")[:120] or None
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        if setor and recurso:
            cur.execute("""UPDATE exames_catalogo
                             SET AgendaSetor=%s, AgendaRecurso=%s, AgendaNome=%s
                           WHERE ExameCatalogoID=%s""",
                        (int(setor), int(recurso), nome, exame_id))
        else:
            cur.execute("""UPDATE exames_catalogo
                             SET AgendaSetor=NULL, AgendaRecurso=NULL, AgendaNome=NULL
                           WHERE ExameCatalogoID=%s""", (exame_id,))
        conn.commit()
        return jsonify({"ok": True, "vinculada": bool(setor and recurso)})
    except Exception as e:
        conn.rollback()
        print(f"[EXAMES] Erro ao vincular agenda do exame {exame_id}: {e}")
        return jsonify({"error": "Não foi possível salvar."}), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/exames/convenio/<int:convenio_cod>/aplicar", methods=["POST"])
@login_required
@perfil_required("Exames")
def aplicar_convenio(convenio_cod):
    """Marca ou desmarca UM convênio em TODOS os exames do filtro atual.

    É o caminho para "no SASSEPE tudo exige autorização": no modelo anterior
    seria abrir os 376 exames, um a um, e marcar o mesmo convênio em cada.

    O conjunto afetado é o mesmo que a tela está mostrando — busca, tipo e "só
    os que exigem autorização" entram na conta —, e não o catálogo inteiro. Um
    botão que age sobre algo diferente do que está na frente do usuário é uma
    armadilha.
    """
    dados = request.get_json(silent=True) or {}
    acao = (dados.get("acao") or "").lower()
    if acao not in ("marcar", "limpar"):
        return jsonify({"error": "Ação inválida."}), 400

    filtro, params = _filtro_catalogo(
        (dados.get("q") or "").strip(),
        dados.get("tipo") or "",
        bool(dados.get("marcados")),
        dados.get("grupo") or "",
    )
    usuario = (session.get("user") or {}).get("Nome") or session.get("usuario_id")

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT ConvenioNome FROM convenios WHERE ConvenioCod = %s", (convenio_cod,))
        convenio = cur.fetchone()
        if not convenio:
            return jsonify({"error": "Convênio não encontrado."}), 404

        cur.execute(f"SELECT ExameCatalogoID FROM exames_catalogo WHERE {filtro}", params)
        ids = [r["ExameCatalogoID"] for r in cur.fetchall()]
        if not ids:
            return jsonify({"ok": True, "afetados": 0})

        ph = ",".join(["%s"] * len(ids))
        if acao == "marcar":
            # INSERT IGNORE: reaplicar em cima do que já está marcado não pode
            # falhar por chave duplicada.
            cur.executemany(
                """INSERT IGNORE INTO exames_catalogo_convenio
                       (ExameCatalogoID, ConvenioCod, NomeUsuario)
                   VALUES (%s, %s, %s)""",
                [(i, convenio_cod, str(usuario)[:100] if usuario else None) for i in ids])
            cur.execute(f"""UPDATE exames_catalogo SET RequerAutorizacao = 1
                             WHERE ExameCatalogoID IN ({ph})""", ids)
        else:
            cur.execute(f"""DELETE FROM exames_catalogo_convenio
                             WHERE ConvenioCod = %s AND ExameCatalogoID IN ({ph})""",
                        [convenio_cod, *ids])
            # Exame que ficou sem convênio nenhum deixa de exigir autorização —
            # a flag ligada mostraria na tela uma regra que o sincronizador
            # ignora.
            cur.execute(f"""
                UPDATE exames_catalogo e SET e.RequerAutorizacao = 0
                 WHERE e.ExameCatalogoID IN ({ph})
                   AND NOT EXISTS (SELECT 1 FROM exames_catalogo_convenio c
                                    WHERE c.ExameCatalogoID = e.ExameCatalogoID)
            """, ids)
        conn.commit()

        _auditar_convenio_em_massa(convenio, acao, len(ids))
        return jsonify({"ok": True, "afetados": len(ids)})
    except Exception as e:
        conn.rollback()
        print(f"[EXAMES] Erro ao aplicar convênio {convenio_cod} em massa: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": "Não foi possível aplicar a marcação."}), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/exames/<int:exame_id>/convenio/<int:convenio_cod>", methods=["POST"])
@login_required
@perfil_required("Exames")
def alternar_convenio(exame_id, convenio_cod):
    """Liga ou desliga um convênio em UM exame, no modo por convênio."""
    marcar = bool((request.get_json(silent=True) or {}).get("marcar"))
    usuario = (session.get("user") or {}).get("Nome") or session.get("usuario_id")

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        if marcar:
            cur.execute("""INSERT IGNORE INTO exames_catalogo_convenio
                               (ExameCatalogoID, ConvenioCod, NomeUsuario)
                           VALUES (%s, %s, %s)""",
                        (exame_id, convenio_cod, str(usuario)[:100] if usuario else None))
        else:
            cur.execute("""DELETE FROM exames_catalogo_convenio
                            WHERE ExameCatalogoID = %s AND ConvenioCod = %s""",
                        (exame_id, convenio_cod))

        cur.execute("""SELECT COUNT(*) AS N FROM exames_catalogo_convenio
                        WHERE ExameCatalogoID = %s""", (exame_id,))
        restantes = (cur.fetchone() or {}).get("N", 0)
        cur.execute("UPDATE exames_catalogo SET RequerAutorizacao = %s WHERE ExameCatalogoID = %s",
                    (1 if restantes else 0, exame_id))
        conn.commit()
        return jsonify({"ok": True, "convenios": restantes})
    except Exception as e:
        conn.rollback()
        print(f"[EXAMES] Erro ao alternar convênio {convenio_cod} no exame {exame_id}: {e}")
        return jsonify({"error": "Não foi possível salvar."}), 500
    finally:
        cur.close()
        conn.close()


def _situacao_pedido(card):
    """Etiqueta única do pedido: {classe, texto, detalhe}.

    Os itens de um pedido quase sempre andam juntos — mesma etapa ou todos fora
    da fila. Quando divergem (parte do pedido é de exame marcado, parte não), a
    etiqueta diz o placar em vez de escolher um dos lados.
    """
    exames = card["Exames"]
    etapas = {e["StatusNome"] for e in exames if e["NaFila"]}
    if card["QtdFora"] == 0 and len(etapas) == 1:
        return {"classe": "ok", "texto": etapas.pop() or "Na fila",
                "detalhe": "Todos os exames do pedido chegaram ao SGC"}
    if card["QtdNaFila"] == 0:
        return {"classe": "fora", "texto": "Fora da fila",
                "detalhe": "Exame ou convênio não marcado no catálogo"}
    return {"classe": "misto",
            "texto": f"{card['QtdNaFila']} na fila · {card['QtdFora']} fora",
            "detalhe": "O pedido tem exames em situações diferentes"}


def _detalhe_pedido(card):
    """O que o modal "Ver detalhes" mostra, pronto para virar JSON no template."""
    return {
        "paciente": card.get("PacienteNome"),
        "pacienteId": card.get("PacienteID"),
        "telefone": card.get("TelefoneFmt"),
        "pedido": card.get("PedidoID"),
        "tipo": (card.get("TipoExame") or "").capitalize(),
        "data": card.get("DataFmt"),
        "medico": card.get("MedicoNome"),
        "medicoCod": card.get("MedicoCod"),
        "convenio": card.get("ConvenioNome"),
        "convenioCod": card.get("ConvenioCod"),
        "atendimento": card.get("Atendimento"),
        "etapa": card.get("EtapaFmt"),
        "situacao": card.get("Situacao"),
        # .get() e não [] : o mesmo modal serve à fila, cujos itens não têm as
        # colunas do espelho (grupo, senha, situação por item). O que falta sai
        # do modal em vez de quebrar a tela.
        "exames": [{
            "codigo": e.get("CodigoExame"),
            "nome": e.get("NomeExame"),
            "grupo": e.get("GrupoNome"),
            "lateralidade": e.get("Lateralidade"),
            "realizado": (e.get("Realizado") or "").upper() == "S",
            "senha": e.get("SenhaAutorizacao"),
            "naFila": e.get("NaFila", True),
            "etapa": e.get("StatusNome") or card.get("StatusNome"),
        } for e in card.get("Exames", [])],
    }


@bp.route("/exames/demanda")
@login_required
@perfil_required("Exames")
def demanda():
    """Todas as solicitações de exame do PEP, paciente a paciente.

    Lê `exames_demanda_itens`, o espelho cru do PEP: entra o que o SGC importa
    e também o que fica de fora por falta de marcação do exame ou do convênio.
    A fila (`solicitacoes_exames`) entra por LEFT JOIN só para dizer, em cada
    item, se ele chegou ao SGC e em que etapa está.

    Sem filtro nenhum a tela mostra tudo o que foi sincronizado — o recorte por
    período é opcional, ao contrário do resumo por exame, que sempre tem janela.

    Os mesmos filtros e a mesma busca da fila de exames, e as duas visualizações
    (cards / tabela densa) com scroll infinito: é a mesma pergunta feita sobre
    um conjunto maior, então não faz sentido operar diferente.
    """
    busca = (request.args.get("q") or request.args.get("busca") or "").strip()
    tipo = request.args.get("tipo") or ""
    grupo = request.args.get("grupo") or ""
    medico = request.args.get("medico") or ""
    # "" = tudo; fila = já importado pelo SGC; fora = não importado.
    situacao = request.args.get("situacao") or ""
    de = (request.args.get("de") or "").strip()
    ate = (request.args.get("ate") or "").strip()
    view = _view_escolhida(COOKIE_VIEW_DEMANDA)
    is_partial = request.headers.get("X-Partial") == "1"
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1

    where = ["1=1"]
    params = []
    if busca:
        where.append("(d.PacienteNome LIKE %s OR d.NomeExame LIKE %s "
                     "OR d.MedicoNome LIKE %s OR d.PedidoID = %s OR d.PacienteID = %s)")
        curinga = f"%{busca}%"
        params += [curinga, curinga, curinga, busca, busca]
    if tipo:
        where.append("d.TipoExame = %s")
        params.append(tipo)
    if medico:
        where.append("d.MedicoCod = %s")
        params.append(medico)
    if de:
        where.append("d.DataSolicitacao >= %s")
        params.append(f"{de} 00:00:00")
    if ate:
        where.append("d.DataSolicitacao <= %s")
        params.append(f"{ate} 23:59:59")
    if grupo:
        if grupo == "__sem__":
            where.append("(c.GrupoNome IS NULL OR c.GrupoNome = '')")
        else:
            where.append("c.GrupoNome = %s")
            params.append(grupo)
    if situacao == "fila":
        where.append("se.SolicitacaoExameID IS NOT NULL")
    elif situacao == "fora":
        where.append("se.SolicitacaoExameID IS NULL")

    # Os dois JOINs são fixos: o grupo do exame e a situação na fila são
    # colunas da tela, não só filtros, então já vêm na mesma varredura.
    origem = """
          FROM exames_demanda_itens d
          LEFT JOIN exames_catalogo c
                 ON c.TipoExame = d.TipoExame AND c.CodigoExame = d.CodigoExame
          LEFT JOIN solicitacoes_exames se
                 ON se.TipoExame = d.TipoExame AND se.PedidoItemID = d.PedidoItemID
    """
    filtro_sql = " AND ".join(where)

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        # Pagina por PEDIDO, como a fila: o card é o pedido do paciente, com os
        # exames dentro. Paginar por item cortaria um pedido ao meio.
        cur.execute(f"""
            SELECT COUNT(*) AS Pedidos, SUM(Itens) AS Itens,
                   SUM(NaFila) AS NaFila, SUM(Fora) AS Fora
              FROM (SELECT COUNT(*) AS Itens,
                           SUM(se.SolicitacaoExameID IS NOT NULL) AS NaFila,
                           SUM(se.SolicitacaoExameID IS NULL) AS Fora
                    {origem}
                   WHERE {filtro_sql}
                   GROUP BY d.TipoExame, d.PedidoID) x
        """, params)
        totais = cur.fetchone() or {}
        status_total = int(totais.get("Pedidos") or 0)

        cur.execute(f"""
            SELECT d.TipoExame, d.PedidoID, MAX(d.DataSolicitacao) AS Ordem
            {origem}
             WHERE {filtro_sql}
             GROUP BY d.TipoExame, d.PedidoID
             ORDER BY Ordem DESC, d.PedidoID DESC
             LIMIT %s OFFSET %s
        """, params + [PAGE_SIZE, (page - 1) * PAGE_SIZE])
        chaves = [(r["TipoExame"], r["PedidoID"]) for r in cur.fetchall()]

        pedidos = []
        if chaves:
            cond = " OR ".join(["(d.TipoExame = %s AND d.PedidoID = %s)"] * len(chaves))
            achatado = [v for par in chaves for v in par]
            # O pedido vem inteiro, mesmo que o filtro tenha casado só com um
            # item dele: o card mostra a solicitação como ela foi feita.
            cur.execute(f"""
                SELECT d.*, c.GrupoNome, se.SolicitacaoExameID, se.StatusID, sa.StatusNome
                  FROM exames_demanda_itens d
                  LEFT JOIN exames_catalogo c
                         ON c.TipoExame = d.TipoExame AND c.CodigoExame = d.CodigoExame
                  LEFT JOIN solicitacoes_exames se
                         ON se.TipoExame = d.TipoExame AND se.PedidoItemID = d.PedidoItemID
                  LEFT JOIN statusautorizacao sa ON sa.StatusID = se.StatusID
                 WHERE {cond}
                 ORDER BY d.DataSolicitacao DESC, d.PedidoID, d.PedidoItemID
            """, achatado)
            itens = cur.fetchall()

            indice = {}
            for it in itens:
                chave = (it["TipoExame"], it["PedidoID"])
                card = indice.get(chave)
                if card is None:
                    data = it.get("DataSolicitacao")
                    card = dict(it)
                    card["Exames"] = []
                    card["TipoSlug"] = _tipo_slug(it.get("TipoExame"))
                    card["DataFmt"] = data.strftime("%d/%m/%Y %H:%M") if hasattr(data, "strftime") else "—"
                    card["TelefoneFmt"] = _telefone_fmt(it.get("PacienteTelefone"))
                    card["Chave"] = chave_pedido(it.get("TipoExame"), it.get("PedidoID"))
                    indice[chave] = card
                    pedidos.append(card)
                card["Exames"].append({
                    "SolicitacaoExameID": it["SolicitacaoExameID"],
                    "PedidoItemID": it["PedidoItemID"],
                    "CodigoExame": it["CodigoExame"],
                    "NomeExame": it["NomeExame"],
                    "GrupoNome": it["GrupoNome"],
                    "Lateralidade": it["Lateralidade"],
                    "Realizado": it["Realizado"],
                    "SenhaAutorizacao": it["SenhaAutorizacao"],
                    "NaFila": it["StatusID"] is not None,
                    "StatusNome": it["StatusNome"],
                })
            for card in pedidos:
                card["QtdNaFila"] = sum(1 for e in card["Exames"] if e["NaFila"])
                card["QtdFora"] = len(card["Exames"]) - card["QtdNaFila"]
                # A etapa do pedido é a do primeiro item que chegou ao SGC; os
                # itens de um mesmo pedido andam juntos no fluxo.
                card["EtapaFmt"] = next((e["StatusNome"] for e in card["Exames"]
                                         if e["NaFila"] and e["StatusNome"]), None)
                # Uma etiqueta por pedido, e não por exame: repetir "Solicitação
                # Recebida" em cada linha enchia o card sem dizer nada novo. Só
                # quando os itens divergem é que a etiqueta vira um resumo.
                card["Situacao"] = _situacao_pedido(card)
                card["Detalhe"] = _detalhe_pedido(card)
                # O botão de agendar age sobre os itens que existem na fila: um
                # pedido pode ter parte importada e parte fora.
                card["ExamesNaFila"] = [e for e in card["Exames"] if e["NaFila"]]
            ordem = {c: i for i, c in enumerate(chaves)}
            pedidos.sort(key=lambda c: ordem.get((c["TipoExame"], c["PedidoID"]), 0))

            # Só o relógio: o card desta tela tem uma ação só (Agendar), então
            # contar anexos, comentários e lembretes seriam três consultas para
            # números que ninguém mostra.
            _tempo_na_etapa(cur, pedidos)

        cur.execute("""SELECT GrupoNome, COUNT(*) AS N FROM exames_catalogo
                        WHERE GrupoNome IS NOT NULL AND GrupoNome <> ''
                        GROUP BY GrupoNome ORDER BY GrupoNome""")
        grupos = cur.fetchall()

        # A lista sai do próprio espelho: são os médicos que realmente pediram
        # exame, e não o cadastro inteiro de prestadores do MV.
        # COALESCE porque há pedido gravado no MV sem o nome do prestador: sem
        # ele a opção aparecia vazia na lista e não dava para escolher.
        cur.execute("""SELECT MedicoCod,
                              COALESCE(MAX(MedicoNome), CONCAT('Médico ', MedicoCod)) AS MedicoNome
                         FROM exames_demanda_itens
                        WHERE MedicoCod IS NOT NULL
                        GROUP BY MedicoCod ORDER BY MedicoNome""")
        medicos = cur.fetchall()

    finally:
        cur.close()
        conn.close()

    filtros = {"q": busca, "tipo": tipo, "grupo": grupo, "situacao": situacao,
               "medico": medico, "de": de, "ate": ate}
    query = {k: v for k, v in filtros.items() if v}
    carregados = (page - 1) * PAGE_SIZE + len(pedidos)
    proxima = None
    if carregados < status_total:
        proxima = url_for("exames.demanda", page=page + 1, view=view, **query)

    if is_partial:
        html = render_template("exames/_lista_demanda.html", pedidos=pedidos, view=view)
        resposta = make_response(html)
        if proxima:
            resposta.headers["X-Next-Url"] = proxima
        return resposta

    resposta = make_response(render_template(
        "exames/demanda.html",
        pedidos=pedidos, grupos=grupos, medicos=medicos, filtros=filtros, query=query, view=view,
        status_total=status_total, next_url=proxima,
        total_itens=int(totais.get("Itens") or 0),
        total_na_fila=int(totais.get("NaFila") or 0),
        total_fora=int(totais.get("Fora") or 0),
    ))
    resposta.set_cookie(COOKIE_VIEW_DEMANDA, view, max_age=60 * 60 * 24 * 365, samesite="Lax")
    return resposta


@bp.route("/exames/demanda/resumo")
@login_required
@perfil_required("Exames")
def demanda_resumo():
    """Resumo da demanda por exame, no período.

    Antes a tela só mostrava o que NÃO entra na fila. Passou a mostrar tudo,
    com a quebra por linha: quanto daquele exame já é trazido e quanto está
    fora. Ver o total ao lado da parte coberta responde à pergunta inteira —
    "quanto se pede" e "quanto disso eu enxergo" — em vez de só metade dela.

    O recorte antigo continua disponível no filtro "Só o que está fora da fila".

    Um pedido só é importado se o exame estiver marcado E o convênio do pedido
    estiver entre os escolhidos para ele; por isso a conta é por par
    (exame, convênio), e não pela marcação do exame.

    Lê exames_demanda, alimentada por sincronizar_exames_mv.py --demanda. O
    serviço web não fala com o MV (o Instant Client precisa do LD_LIBRARY_PATH
    definido antes do processo iniciar, o que só o systemd resolve), então o
    dado tem a idade da última sincronização — mostrada no rodapé.
    """
    hoje = date.today()
    de = (request.args.get("de") or "").strip() or (hoje - timedelta(days=30)).isoformat()
    ate = (request.args.get("ate") or "").strip() or hoje.isoformat()
    tipo = request.args.get("tipo") or ""
    grupo = request.args.get("grupo") or ""
    so_fora = request.args.get("fora") == "1"
    try:
        minimo = max(0, int(request.args.get("min") or 0))
    except (TypeError, ValueError):
        minimo = 0

    where = ["d.DataPedido BETWEEN %s AND %s"]
    params = [de, ate]
    if tipo:
        where.append("d.TipoExame = %s")
        params.append(tipo)
    if grupo:
        if grupo == "__sem__":
            where.append("(c.GrupoNome IS NULL OR c.GrupoNome = '')")
        else:
            where.append("c.GrupoNome = %s")
            params.append(grupo)

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        # A soma condicional separa, na mesma varredura, o que é trazido do que
        # fica de fora — duas consultas dariam dois totais que poderiam não
        # fechar com o total geral.
        cur.execute(f"""
            SELECT d.TipoExame, d.CodigoExame,
                   COALESCE(c.NomeExame, CONCAT('Exame ', d.CodigoExame)) AS NomeExame,
                   c.GrupoNome, c.ExameCatalogoID,
                   SUM(d.Qtd) AS Qtd,
                   SUM(CASE WHEN EXISTS (SELECT 1 FROM exames_catalogo_convenio r
                                          JOIN convenios cv ON cv.ConvenioCod = r.ConvenioCod
                                                           AND cv.TrazerSolicitacoes = 1
                                          WHERE r.ExameCatalogoID = c.ExameCatalogoID
                                            AND r.ConvenioCod = d.ConvenioCod)
                            THEN d.Qtd ELSE 0 END) AS QtdTrazida,
                   COUNT(DISTINCT d.ConvenioCod) AS Convenios,
                   MAX(d.DataPedido) AS UltimoPedido
              FROM exames_demanda d
              LEFT JOIN exames_catalogo c
                     ON c.TipoExame = d.TipoExame AND c.CodigoExame = d.CodigoExame
             WHERE {' AND '.join(where)}
             GROUP BY d.TipoExame, d.CodigoExame, c.NomeExame, c.GrupoNome, c.ExameCatalogoID
            HAVING SUM(d.Qtd) >= %s {'AND SUM(d.Qtd) > SUM(CASE WHEN EXISTS (SELECT 1 FROM exames_catalogo_convenio r JOIN convenios cv ON cv.ConvenioCod = r.ConvenioCod AND cv.TrazerSolicitacoes = 1 WHERE r.ExameCatalogoID = c.ExameCatalogoID AND r.ConvenioCod = d.ConvenioCod) THEN d.Qtd ELSE 0 END)' if so_fora else ''}
             ORDER BY Qtd DESC
             LIMIT 500
        """, params + [minimo])
        itens = cur.fetchall()

        cur.execute("""SELECT GrupoNome, COUNT(*) AS N FROM exames_catalogo
                        WHERE GrupoNome IS NOT NULL AND GrupoNome <> ''
                        GROUP BY GrupoNome ORDER BY GrupoNome""")
        grupos = cur.fetchall()

        cur.execute("SELECT MAX(DataPedido) AS Ate, COUNT(*) AS N FROM exames_demanda")
        sincronizacao = cur.fetchone() or {}
    finally:
        cur.close()
        conn.close()

    for i in itens:
        i["TipoSlug"] = _tipo_slug(i.get("TipoExame"))
        d = i.get("UltimoPedido")
        i["UltimoFmt"] = d.strftime("%d/%m/%Y") if hasattr(d, "strftime") else "—"
        total = int(i["Qtd"] or 0)
        trazida = int(i["QtdTrazida"] or 0)
        i["Qtd"], i["QtdTrazida"] = total, trazida
        i["QtdFora"] = total - trazida
        i["PctTrazida"] = round(trazida / total * 100) if total else 0

    total_pedidos = sum(i["Qtd"] for i in itens)
    total_trazido = sum(i["QtdTrazida"] for i in itens)

    return render_template(
        "exames/demanda_resumo.html",
        itens=itens, grupos=grupos,
        total_pedidos=total_pedidos,
        total_trazido=total_trazido,
        total_fora=total_pedidos - total_trazido,
        sincronizacao=sincronizacao,
        filtros={"de": de, "ate": ate, "tipo": tipo, "grupo": grupo,
                 "min": minimo or "", "fora": so_fora},
    )


@bp.route("/exames/demanda/<tipo_exame>/<codigo_exame>/convenios")
@login_required
@perfil_required("Exames")
def demanda_convenios(tipo_exame, codigo_exame):
    """Convênios que pediram aquele exame no período, e quanto cada um pediu."""
    hoje = date.today()
    de = (request.args.get("de") or "").strip() or (hoje - timedelta(days=30)).isoformat()
    ate = (request.args.get("ate") or "").strip() or hoje.isoformat()

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT d.ConvenioCod,
                   COALESCE(cv.ConvenioNome, CONCAT('Convênio ', d.ConvenioCod)) AS ConvenioNome,
                   SUM(d.Qtd) AS Qtd,
                   EXISTS (SELECT 1
                             FROM exames_catalogo c
                             JOIN exames_catalogo_convenio r
                               ON r.ExameCatalogoID = c.ExameCatalogoID
                              AND r.ConvenioCod = d.ConvenioCod
                             JOIN convenios cvx
                               ON cvx.ConvenioCod = d.ConvenioCod
                              AND cvx.TrazerSolicitacoes = 1
                            WHERE c.TipoExame = d.TipoExame
                              AND c.CodigoExame = d.CodigoExame) AS JaTrazido
              FROM exames_demanda d
              LEFT JOIN convenios cv ON cv.ConvenioCod = d.ConvenioCod
             WHERE d.TipoExame = %s AND d.CodigoExame = %s
               AND d.DataPedido BETWEEN %s AND %s
             GROUP BY d.ConvenioCod, cv.ConvenioNome, d.TipoExame, d.CodigoExame
             ORDER BY Qtd DESC
        """, (tipo_exame, codigo_exame, de, ate))
        linhas = cur.fetchall()
    finally:
        cur.close()
        conn.close()

    return jsonify({"convenios": [
        {"cod": r["ConvenioCod"], "nome": r["ConvenioNome"],
         "qtd": int(r["Qtd"] or 0), "trazido": bool(r["JaTrazido"])}
        for r in linhas]})


def _auditar_convenio_em_massa(convenio, acao, total):
    try:
        from app.routes.auditoria import registrar_auditoria

        registrar_auditoria(
            usuario_id=session.get("usuario_id"),
            modulo="ExameRegra",
            acao="MASSA",
            descricao=(f'Convênio "{convenio["ConvenioNome"]}" '
                       f'{"marcado em" if acao == "marcar" else "removido de"} {total} exames'),
            campos={"ConvenioNome": convenio["ConvenioNome"], "Acao": acao, "Exames": total},
        )
    except Exception as e:
        print(f"[EXAMES] Falha ao auditar marcação em massa: {e}")


def _convenios_do_exame(cur, exame_id):
    cur.execute("SELECT ConvenioCod FROM exames_catalogo_convenio WHERE ExameCatalogoID = %s",
                (exame_id,))
    return sorted(r["ConvenioCod"] for r in cur.fetchall())


def _listar_convenios(cur, exame_id):
    """Todos os convênios disponíveis, marcando os que estão na regra.

    Inativos entram só se já estiverem na regra: somem da escolha, mas não
    desaparecem de uma configuração que já existe.
    """
    cur.execute("""
        SELECT c.ConvenioCod, c.ConvenioNome, c.Ativo,
               (SELECT COUNT(*) FROM solicitacoes_exames se
                 WHERE se.ConvenioCod = c.ConvenioCod) AS Pedidos,
               EXISTS (SELECT 1 FROM exames_catalogo_convenio ec
                        WHERE ec.ExameCatalogoID = %s
                          AND ec.ConvenioCod = c.ConvenioCod) AS Marcado
          FROM convenios c
         WHERE (c.Ativo = 1 AND c.TrazerSolicitacoes = 1)
            OR c.ConvenioCod IN (SELECT ConvenioCod FROM exames_catalogo_convenio
                                  WHERE ExameCatalogoID = %s)
         ORDER BY c.ConvenioNome
    """, (exame_id, exame_id))
    return [{"id": r["ConvenioCod"], "nome": r["ConvenioNome"],
             "pedidos": r["Pedidos"] or 0, "marcado": bool(r["Marcado"]),
             "ativo": bool(r["Ativo"])}
            for r in cur.fetchall()]


def _auditar_regra(exame, antes, depois):
    """Registra a mudança da regra — o handoff pede quem mudou e de quê para quê."""
    if sorted(antes) == sorted(depois):
        return
    try:
        from app.routes.auditoria import registrar_auditoria
        registrar_auditoria(
            usuario_id=session.get("usuario_id"),
            modulo="ExameRegra",
            acao="ATUALIZAR",
            descricao=(f'Convênios de "{exame["NomeExame"]}" '
                       f"({len(antes)} para {len(depois)})"),
            campos={"ExameCatalogoID": exame["ExameCatalogoID"],
                    "De": antes, "Para": depois},
        )
    except Exception as e:
        # Auditoria não pode derrubar a gravação da regra.
        print(f"[EXAMES] Falha ao auditar regra do exame: {e}")


@bp.route("/exames/catalogo/marcar", methods=["POST"])
@login_required
@perfil_required("Exames")
def marcar_exame():
    """Define se o exame exige autorização e em quais convênios.

    A flag e os convênios são gravados na mesma transação: um exame marcado sem
    convênio não exige autorização de ninguém, então deixar os dois saírem de
    sincronia produziria uma regra que a tela mostra e o sincronizador ignora.
    """
    dados = request.get_json(silent=True) or {}
    catalogo_id = dados.get("id")
    requer = 1 if dados.get("requer") else 0
    convenios_brutos = dados.get("convenios") or []

    if not catalogo_id:
        return jsonify({"error": "Exame não informado."}), 400

    try:
        catalogo_id = int(catalogo_id)
        convenios = sorted({int(c) for c in convenios_brutos})
    except (TypeError, ValueError):
        return jsonify({"error": "Exame ou convênio inválido."}), 400

    # Desmarcar o exame limpa os convênios: manter vínculos de um exame que não
    # exige mais autorização deixaria lixo que volta a valer sozinho se alguém
    # remarcar a flag depois.
    if not requer:
        convenios = []

    usuario = (session.get("user") or {}).get("Nome") or session.get("usuario_id")

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM exames_catalogo WHERE ExameCatalogoID = %s", (catalogo_id,))
        if not cur.fetchone():
            return jsonify({"error": "Exame não encontrado."}), 404

        cur.execute("UPDATE exames_catalogo SET RequerAutorizacao = %s WHERE ExameCatalogoID = %s",
                    (requer, catalogo_id))

        # Regrava o conjunto inteiro: a tela sempre manda a lista completa, e
        # calcular o diff aqui só criaria oportunidade de divergir dela.
        cur.execute("DELETE FROM exames_catalogo_convenio WHERE ExameCatalogoID = %s",
                    (catalogo_id,))
        if convenios:
            cur.executemany(
                """INSERT INTO exames_catalogo_convenio
                       (ExameCatalogoID, ConvenioCod, NomeUsuario)
                   VALUES (%s, %s, %s)""",
                [(catalogo_id, c, str(usuario)[:100] if usuario else None) for c in convenios])

        conn.commit()
        return jsonify({"ok": True, "requer": bool(requer), "convenios": convenios})
    except Exception as e:
        conn.rollback()
        print(f"[EXAMES] Erro ao marcar exame {catalogo_id}: {e}")
        return jsonify({"error": "Não foi possível salvar a marcação."}), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/exames/status", methods=["POST"])
@login_required
@perfil_required("Exames")
def alterar_status():
    """Move uma solicitação de exame para outro status do fluxo de autorização."""
    dados = request.get_json(silent=True) or {}
    solicitacao_id = dados.get("id")
    status_id = dados.get("status_id")

    if not solicitacao_id or not status_id:
        return jsonify({"error": "Solicitação e status são obrigatórios."}), 400

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        # O destino precisa ser permitido a partir da etapa atual — sem isso a tela
        # conseguiria pular etapas que o fluxo não prevê.
        cur.execute("SELECT StatusID, TipoExame, PedidoID FROM solicitacoes_exames WHERE SolicitacaoExameID = %s",
                    (solicitacao_id,))
        atual = cur.fetchone()
        if not atual:
            return jsonify({"error": "Solicitação não encontrada."}), 404

        cur.execute("SELECT 1 FROM status_transicao WHERE StatusOrigemID = %s AND StatusDestinoID = %s",
                    (atual["StatusID"], status_id))
        if not cur.fetchone():
            return jsonify({"error": "Essa etapa não pode enviar para o destino escolhido."}), 400

        # Deixa o trigger de auditoria saber quem fez a mudança.
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        # O card é o pedido inteiro, então a etapa move todos os exames dele.
        cur.execute("""UPDATE solicitacoes_exames SET StatusID = %s
                        WHERE TipoExame = %s AND PedidoID = %s""",
                    (status_id, atual["TipoExame"], atual["PedidoID"]))
        conn.commit()
        if not cur.rowcount:
            return jsonify({"error": "Solicitação não encontrada."}), 404

        _auditar_movimentacao(atual, status_id)
        return jsonify({"ok": True})
    except Exception as e:
        conn.rollback()
        print(f"[EXAMES] Erro ao alterar status de {solicitacao_id}: {e}")
        return jsonify({"error": "Não foi possível alterar o status."}), 500
    finally:
        cur.close()
        conn.close()


# ==========================================================================
# Agendar exame no MV (AGENDA_CENTRAL) — a partir da etapa "Liberada"
# ==========================================================================
@bp.route("/exames/agendar_mv/horarios")
@login_required
@perfil_required("Exames")
def agendar_mv_horarios():
    """Horários livres no MV para um exame (tipo + código)."""
    tipo = (request.args.get("tipo") or "").strip()
    codigo = (request.args.get("codigo") or "").strip()
    if not tipo or not codigo:
        return jsonify({"error": "Tipo e código do exame são obrigatórios."}), 400
    return jsonify(mv_agenda_exame.agendas_livres(tipo, codigo))


@bp.route("/exames/agendar_mv", methods=["POST"])
@login_required
@perfil_required("Exames")
def agendar_mv():
    """Agenda no MV os exames escolhidos de um pedido e, se todos entrarem,
    move o pedido de 'Liberada' para 'Agendada'.

    Corpo JSON: {pedido_id, tipo_exame, cd_paciente,
                 agendamentos:[{solicitacao_exame_id, codigo, cd_item_agendamento,
                                tp_item, agenda_central, slot_id}]}"""
    dados = request.get_json(silent=True) or {}
    pedido_id = dados.get("pedido_id")
    tipo_exame = dados.get("tipo_exame")
    cd_paciente = dados.get("cd_paciente")
    itens = dados.get("agendamentos") or []
    if not pedido_id or not tipo_exame or not cd_paciente or not itens:
        return jsonify({"error": "Dados incompletos para agendar."}), 400

    # Médico solicitante do pedido — grava como CD_PRESTADOR_SOLICITANTE no slot.
    medico_solicitante = None
    try:
        conn0 = get_mysql_connection(); cur0 = conn0.cursor(dictionary=True)
        cur0.execute("""SELECT MedicoCod FROM solicitacoes_exames
                         WHERE TipoExame=%s AND PedidoID=%s AND MedicoCod IS NOT NULL
                         LIMIT 1""", (tipo_exame, pedido_id))
        r0 = cur0.fetchone()
        medico_solicitante = r0["MedicoCod"] if r0 else None
        cur0.close(); conn0.close()
    except Exception:
        medico_solicitante = None

    resultados = []
    todos_ok = True
    for it in itens:
        ok, msg = mv_agenda_exame.agendar(
            cd_paciente=cd_paciente,
            cd_item_agendamento=it.get("cd_item_agendamento"),
            tp_item=it.get("tp_item"),
            cd_agenda_central=it.get("agenda_central"),
            slot_id=it.get("slot_id"),
            cd_prestador_solicitante=medico_solicitante,
        )
        todos_ok = todos_ok and ok
        resultados.append({"solicitacao_exame_id": it.get("solicitacao_exame_id"),
                           "codigo": it.get("codigo"), "ok": ok, "msg": msg})

    moveu = False
    if todos_ok:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
            cur.execute("""UPDATE solicitacoes_exames SET StatusID = %s
                            WHERE TipoExame = %s AND PedidoID = %s AND StatusID IN (%s, %s)""",
                        (STATUS_AGENDADA, tipo_exame, pedido_id,
                         STATUS_LIBERADA, STATUS_PARA_AGENDAR))
            conn.commit()
            moveu = cur.rowcount > 0
        except Exception as e:
            conn.rollback()
            print(f"[EXAMES] agendou no MV mas falhou ao mover status: {e}")
        finally:
            cur.close(); conn.close()

    return jsonify({"ok": todos_ok, "moveu_status": moveu, "resultados": resultados})


# ==========================================================================
# Agendamento AVULSO — paciente ligou; a solicitação não veio do MV.
#   exige autorização (convênio)  -> fluxo de autorização (status inicial)
#   não exige                     -> agenda no MV na hora (status Agendada);
#                                    se a gravação estiver desligada, entra na
#                                    fila de agendamento (Para Agendar).
# ==========================================================================
STATUS_AUTORIZACAO = 1


def _exige_autorizacao(cur, tipo_exame, codigo_exame, convenio_cod):
    """True se o exame exige autorização naquele convênio (mesma regra do sync)."""
    cur.execute("""
        SELECT 1 FROM exames_catalogo e
          JOIN exames_catalogo_convenio ec ON ec.ExameCatalogoID = e.ExameCatalogoID
         WHERE e.TipoExame = %s AND e.CodigoExame = %s AND ec.ConvenioCod = %s
           AND e.RequerAutorizacao = 1
         LIMIT 1
    """, (tipo_exame, str(codigo_exame), int(convenio_cod)))
    return cur.fetchone() is not None


@bp.route("/exames/buscar_exame")
@login_required
@perfil_required("Exames")
def buscar_exame():
    """Autocomplete de exame no catálogo local (nome ou código)."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify([])
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        palavras = [p for p in q.split() if p]
        nome_where = " AND ".join(["NomeExame LIKE %s"] * len(palavras)) or "1=1"
        args = [f"%{p}%" for p in palavras]
        cur.execute(f"""
            SELECT TipoExame, CodigoExame, NomeExame FROM exames_catalogo
             WHERE ({nome_where}) OR CodigoExame = %s
             ORDER BY NomeExame LIMIT 20
        """, tuple(args + [q]))
        return jsonify([{"tipo": r["TipoExame"], "codigo": r["CodigoExame"],
                         "nome": r["NomeExame"]} for r in cur.fetchall()])
    finally:
        cur.close(); conn.close()


@bp.route("/exames/avulso/verificar")
@login_required
@perfil_required("Exames")
def avulso_verificar():
    """Diz se um exame exige autorização no convênio — o modal usa para decidir
    se mostra o agendamento (não exige) ou só confirma (exige)."""
    tipo = (request.args.get("tipo") or "").strip()
    codigo = (request.args.get("codigo") or "").strip()
    convenio = request.args.get("convenio")
    if not tipo or not codigo or not convenio:
        return jsonify({"error": "Informe exame e convênio."}), 400
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        return jsonify({"requer_autorizacao": _exige_autorizacao(cur, tipo, codigo, convenio)})
    finally:
        cur.close(); conn.close()


@bp.route("/exames/avulso", methods=["POST"])
@login_required
@perfil_required("Exames")
def avulso():
    """Cria uma solicitação de exame avulsa (paciente ligou) e a encaminha:
    exige autorização -> fluxo de autorização; senão -> agenda no MV na hora.

    JSON: {cd_paciente, paciente_nome, telefone, tipo_exame, codigo_exame,
           nome_exame, convenio_cod, convenio_nome, lateralidade, medico_cod,
           medico_nome, agendamento:{cd_item_agendamento, tp_item, agenda_central,
           slot_id}}  (agendamento só quando não exige autorização)"""
    d = request.get_json(silent=True) or {}
    tipo = (d.get("tipo_exame") or "").strip()
    codigo = (d.get("codigo_exame") or "").strip()
    nome_exame = (d.get("nome_exame") or "").strip()
    convenio_cod = d.get("convenio_cod")
    nome = (d.get("paciente_nome") or "").strip()
    cd_paciente = d.get("cd_paciente")
    if not tipo or not codigo or not convenio_cod or not nome:
        return jsonify({"error": "Informe paciente, exame e convênio."}), 400

    from datetime import datetime as _dt
    pedido_id = "AV" + _dt.now().strftime("%y%m%d%H%M%S%f")[:16]

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        requer = _exige_autorizacao(cur, tipo, codigo, convenio_cod)

        agendado = False
        agendar_msg = None
        if requer:
            status = STATUS_AUTORIZACAO
            fluxo = "autorizacao"
        else:
            # Não exige: tenta agendar no MV na hora (avulso = paciente ligando).
            ag = d.get("agendamento") or {}
            if ag.get("agenda_central") and ag.get("slot_id") and cd_paciente:
                ok, agendar_msg = mv_agenda_exame.agendar(
                    cd_paciente=cd_paciente,
                    cd_item_agendamento=ag.get("cd_item_agendamento"),
                    tp_item=ag.get("tp_item"),
                    cd_agenda_central=ag.get("agenda_central"),
                    slot_id=ag.get("slot_id"),
                    cd_prestador_solicitante=d.get("medico_cod"),
                )
                agendado = ok
            # Agendou -> "Agendada"; não agendou (flag off/sem slot) -> fila "Para Agendar".
            status = STATUS_AGENDADA if agendado else STATUS_PARA_AGENDAR
            fluxo = "agendamento"

        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        cur.execute("""
            INSERT INTO solicitacoes_exames
                (TipoExame, PedidoID, PedidoItemID, DataSolicitacao, PacienteID,
                 PacienteNome, PacienteTelefone, CodigoExame, NomeExame, Lateralidade,
                 MedicoCod, MedicoNome, ConvenioCod, ConvenioNome, Realizado,
                 StatusID, Marca, Origem)
            VALUES (%s, %s, '1', NOW(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'N',
                    %s, 'MAX DAY OFTALMO', 'Avulso')
        """, (tipo, pedido_id, str(cd_paciente) if cd_paciente else None,
              nome[:255], (d.get("telefone") or "")[:50] or None, str(codigo),
              nome_exame[:255], (d.get("lateralidade") or "")[:30] or None,
              d.get("medico_cod"), (d.get("medico_nome") or "")[:255] or None,
              int(convenio_cod), (d.get("convenio_nome") or "")[:255] or None, status))
        conn.commit()
        return jsonify({"ok": True, "fluxo": fluxo, "requer_autorizacao": requer,
                        "agendado": agendado, "agendar_msg": agendar_msg,
                        "pedido_id": pedido_id})
    except Exception as e:
        conn.rollback()
        print(f"[EXAMES] Erro no agendamento avulso: {e}")
        return jsonify({"error": f"Não foi possível criar: {e}"}), 500
    finally:
        cur.close(); conn.close()


@bp.route("/exames/desfazer", methods=["POST"])
@login_required
@perfil_required("Exames")
def desfazer_status():
    """Volta o pedido para a etapa anterior.

    Cirurgias desfazem consultando autorizacaostatushistorico. Exames não têm
    essa tabela — a FK de SolicitacaoID aponta para `solicitacoes`, e um pedido
    de exame não existe lá. A etapa anterior vem do último registro de
    movimentação na auditoria, que é onde exames.alterar_status grava.

    Sem movimentação registrada não há para onde voltar: o pedido está na etapa
    em que entrou, e dizer isso é melhor do que adivinhar uma etapa inicial.
    """
    dados = request.get_json(silent=True) or {}
    solicitacao_id = dados.get("id")
    if not solicitacao_id:
        return jsonify({"error": "Pedido não informado."}), 400

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""SELECT TipoExame, PedidoID, StatusID FROM solicitacoes_exames
                        WHERE SolicitacaoExameID = %s""", (solicitacao_id,))
        atual = cur.fetchone()
        if not atual:
            return jsonify({"error": "Pedido não encontrado."}), 404

        cur.execute("""
            SELECT JSON_EXTRACT(CamposAlterados, '$.De') AS De, DataHora
              FROM auditoria
             WHERE Modulo = 'ExameStatus' AND Acao = 'MOVER'
               AND JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.TipoExame')) = %s
               AND JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.PedidoID'))  = %s
               AND JSON_EXTRACT(CamposAlterados, '$.Para') = %s
             ORDER BY AuditoriaID DESC LIMIT 1
        """, (atual["TipoExame"], str(atual["PedidoID"]), atual["StatusID"]))
        ultimo = cur.fetchone()
        if not ultimo:
            return jsonify({"error": "Não há movimentação registrada para desfazer."}), 400

        try:
            anterior = int(ultimo["De"])
        except (TypeError, ValueError):
            return jsonify({"error": "Movimentação anterior inválida."}), 400

        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        cur.execute("""UPDATE solicitacoes_exames SET StatusID = %s
                        WHERE TipoExame = %s AND PedidoID = %s""",
                    (anterior, atual["TipoExame"], atual["PedidoID"]))
        conn.commit()

        # O desfazer também é uma movimentação: sem registrá-lo, a linha do
        # tempo mostraria só a ida e o painel contaria uma entrada que já não é
        # verdade.
        _auditar_movimentacao(atual, anterior, acao="DESFAZER")
        return jsonify({"ok": True, "status_id": anterior})
    except Exception as e:
        conn.rollback()
        print(f"[EXAMES] Erro ao desfazer {solicitacao_id}: {e}")
        return jsonify({"error": "Não foi possível desfazer."}), 500
    finally:
        cur.close()
        conn.close()


def _auditar_movimentacao(atual, status_id, acao="MOVER"):
    """Registra a troca de etapa do pedido de exame.

    Cirurgias têm autorizacaostatushistorico, alimentada por trigger; exames
    não têm tabela de histórico nem gatilho — `SET @usuario_id` acima não era
    consumido por ninguém. Sem registro, o painel por etapa não tem como dizer
    "o que foi movido para cada etapa no período", que é justamente o que ele
    existe para mostrar.

    A auditoria já é uma tabela de eventos imutável, então a movimentação entra
    ali, com a etapa de origem e a de destino. Vale a partir de agora: o que
    aconteceu antes desta mudança não foi gravado em lugar nenhum.
    """
    try:
        from app.routes.auditoria import registrar_auditoria

        registrar_auditoria(
            usuario_id=session.get("usuario_id"),
            modulo="ExameStatus",
            acao=acao,
            descricao=(f"Pedido {atual['PedidoID']} ({atual['TipoExame']}) "
                       f"{'devolvido' if acao == 'DESFAZER' else 'movido'} "
                       f"para a etapa {status_id}"),
            campos={"TipoExame": atual["TipoExame"], "PedidoID": atual["PedidoID"],
                    "De": atual["StatusID"], "Para": int(status_id)},
        )
    except Exception as e:
        # Auditoria não pode desfazer uma movimentação já gravada.
        print(f"[EXAMES] Falha ao auditar movimentação: {e}")


def _tempo_na_etapa(cur, pedidos):
    """Há quanto tempo cada pedido está na etapa em que está.

    Exames não têm tabela de histórico (ver _auditar_movimentacao): o marco é o
    último evento de movimentação na auditoria. Quem nunca se moveu está na
    etapa desde que foi solicitado, então o relógio começa na DataSolicitacao —
    é o que a fila entende por "parado há tanto tempo".

    Uma consulta só para a página inteira, pelo mesmo motivo de _anexar_extras.
    """
    if not pedidos:
        return
    chaves = [(p["TipoExame"], str(p["PedidoID"])) for p in pedidos]
    cond = " OR ".join(["(JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.TipoExame')) = %s "
                        "AND JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.PedidoID')) = %s)"] * len(chaves))
    cur.execute(f"""
        SELECT JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.TipoExame')) AS TipoExame,
               JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.PedidoID')) AS PedidoID,
               MAX(DataHora) AS Ultima
          FROM auditoria
         WHERE Modulo = 'ExameStatus' AND Acao IN ('MOVER', 'DESFAZER')
           AND ({cond})
         GROUP BY TipoExame, PedidoID
    """, [v for par in chaves for v in par])
    ultimas = {(r["TipoExame"], r["PedidoID"]): r["Ultima"] for r in cur.fetchall()}

    agora = datetime.now()
    for p in pedidos:
        desde = ultimas.get((p["TipoExame"], str(p["PedidoID"]))) or p.get("DataSolicitacao")
        p["MoveuDeEtapa"] = (p["TipoExame"], str(p["PedidoID"])) in ultimas
        if not hasattr(desde, "timestamp"):
            p["EtapaDesde"], p["EsperaFmt"] = None, "—"
            continue
        p["EtapaDesde"] = desde
        p["EtapaDesdeFmt"] = desde.strftime("%d/%m/%Y %H:%M")
        p["EsperaSegundos"] = max(0, int((agora - desde).total_seconds()))
        p["EsperaFmt"] = formatar_espera(p["EsperaSegundos"])
        # Uma semana parado na mesma etapa é o ponto em que a fila começa a
        # doer; abaixo disso o chip não precisa gritar.
        p["EsperaAlerta"] = p["EsperaSegundos"] >= 7 * 86400


def _anexar_extras(cur, pedidos):
    """Contagem de anexos e lembrete ativo de cada card, em duas consultas.

    Uma consulta por card seriam quarenta idas ao banco para desenhar uma
    página — o mesmo motivo que levou a tela de Autorização a agrupar isto.
    """
    if not pedidos:
        return
    chaves = [p["Chave"] for p in pedidos]
    ph = ",".join(["%s"] * len(chaves))

    cur.execute(f"""
        SELECT SUBSTRING_INDEX(AnexoSolicitacaoID, '-', 1) AS Chave, COUNT(*) AS Total
          FROM anexossolicitacao
         WHERE SUBSTRING_INDEX(AnexoSolicitacaoID, '-', 1) IN ({ph})
         GROUP BY Chave
    """, chaves)
    anexos = {r["Chave"]: r["Total"] for r in cur.fetchall()}

    cur.execute(f"""
        SELECT PedidoChave AS Chave, COUNT(*) AS Total
          FROM statuscomentario
         WHERE PedidoChave IN ({ph})
           AND ComentarioTexto IS NOT NULL AND TRIM(ComentarioTexto) <> ''
         GROUP BY PedidoChave
    """, chaves)
    comentarios = {r["Chave"]: r["Total"] for r in cur.fetchall()}

    cur.execute(f"""
        SELECT SolicitacaoID AS Chave, LembreteID, DataHora, Mensagem
          FROM lembretes_autorizacao
         WHERE SolicitacaoID IN ({ph}) AND Concluido = 0
         ORDER BY DataHora
    """, chaves)
    lembretes = {}
    for r in cur.fetchall():
        lembretes.setdefault(r["Chave"], r)

    for p in pedidos:
        p["AnexosCount"] = anexos.get(p["Chave"], 0)
        p["ComentariosCount"] = comentarios.get(p["Chave"], 0)
        lem = lembretes.get(p["Chave"])
        p["LembreteID"] = lem["LembreteID"] if lem else None
        p["LembreteDataHora"] = (lem["DataHora"].strftime("%Y-%m-%d %H:%M")
                                 if lem and lem["DataHora"] else "")
        p["LembreteMensagem"] = (lem["Mensagem"] or "") if lem else ""
