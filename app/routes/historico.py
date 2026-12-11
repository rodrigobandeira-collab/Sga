from flask import Blueprint, render_template, jsonify, redirect, request, flash, url_for, session, abort
from app.utils.decorators import login_required, perfil_required
from app.utils import modo_medico
from app.utils.database import get_mysql_connection
from app.utils.fluxo import nome_no_modo
from app.utils.sus import adicionar_filtro_sus_where_clause
from urllib.parse import urlencode
from datetime import datetime, date, timedelta
import unicodedata
import re
import math # ✅ NOVA IMPORTAÇÃO para cálculo de paginação

bp = Blueprint("historico", __name__)

# Etapas em que a solicitação terminou: não contam como "parada".
# 11 Negada · 15 Cirurgia Realizada · 16 Cirurgia Cancelada · 17 Não Realizará
# 18 Faltou · 24 Desistência · 27 Exame Realizado · 36 Exame Não Realizado
# 37 Tratando por outro sistema (scripts/criar_status_outro_sistema.py)
STATUS_FINAIS = (11, 15, 16, 17, 18, 24, 27, 36, 37)
STATUS_CIRURGIA_REALIZADA = 15

# Tom da etapa na tela: andamento, espera, ok, alerta ou encerrada.
_TOM_ETAPA = {
    "ok": (9, 12, 15, 19, 20, 21, 27, 32),
    "espera": (4, 6, 7, 13, 22, 23, 25, 26, 28, 30, 31, 33, 34, 35, 38, 39),
    "alerta": (8, 10, 11, 18, 36, 40),
    "encerrada": (16, 17, 24, 37),
}


def tom_da_etapa(status_id):
    for tom, ids in _TOM_ETAPA.items():
        if status_id in ids:
            return tom
    return "andamento"


PERIODOS_RAPIDOS = {"mesant": "Mês anterior", "mes": "Mês atual", "ano": "Ano atual", "tudo": "Tudo"}


def _datas_do_periodo(chave):
    """'mes' → ('2026-09-01', '2026-09-23'); 'tudo' → ('', '')."""
    hoje = date.today()
    if chave == "mes":
        return hoje.replace(day=1).isoformat(), hoje.isoformat()
    if chave == "mesant":
        fim = hoje.replace(day=1) - timedelta(days=1)
        return fim.replace(day=1).isoformat(), fim.isoformat()
    if chave == "ano":
        return hoje.replace(month=1, day=1).isoformat(), hoje.isoformat()
    return "", ""

# ===========================
# Utilitários
# ===========================
def parse_datetime_safe(value):
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
    return None


def formatar_duracao(segundos):
    if segundos is None or segundos < 0:
        return "-"
    segundos = int(segundos)
    dias = segundos // 86400
    segundos %= 86400
    horas = segundos // 3600
    segundos %= 3600
    minutos = segundos // 60
    if dias > 0:
        return f"{dias}d {horas}h"
    elif horas > 0:
        return f"{horas}h {minutos}min"
    elif minutos > 0:
        return f"{minutos}min"
    else:
        return f"{segundos}s"


def formatar_data_br(data):
    if not data:
        return "--"
    if isinstance(data, datetime):
        return data.strftime("%d/%m/%Y %H:%M:%S")
    return str(data)


def formatar_data_br_somente_dia(data):
    if not data:
        return "--"
    if isinstance(data, datetime):
        return data.strftime("%d/%m/%Y")
    return str(data)


def slugify(text):
    """Remove acentos e espaços para gerar slug do status (ex: 'Pré Autorização' -> 'pre-autorizacao')."""
    if not text:
        return "---"
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("utf-8")
    text = re.sub(r"[^a-zA-Z0-9\-]+", "-", text.lower())
    return text.strip("-")


# ===========================
# Rota principal (Ajustada)
# ===========================
from app.utils.lateralidade import ROTULOS as OLHOS  # olho ou lado (cirurgia geral)


def _olhos(lateralidade):
    """'OE / OD' → [{"sigla": "OD", "nome": "olho direito"}, ...] (sem repetir)."""
    saida = []
    for parte in (lateralidade or "").replace(",", "/").split("/"):
        sigla = parte.strip().upper()
        if sigla and sigla not in [o["sigla"] for o in saida]:
            saida.append({"sigla": sigla, "nome": OLHOS.get(sigla, sigla)})
    return saida


def _cirurgia_mv(d, aviso):
    """Data, hora e sala da cirurgia na agenda do MV, prontas para a tela."""
    if not d or not d.get("inicio"):
        return None
    ini = d["inicio"]
    dias = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
    sem_hora = (ini.hour, ini.minute) == (0, 0)
    return {"dia": f"{dias[ini.weekday()]} {ini.strftime('%d/%m/%Y')}",
            "hora": "" if sem_hora else ini.strftime("%H:%M"),
            "sala": d.get("sala") or "", "situacao": d.get("situacao") or "",
            "atendimento": d.get("atendimento") or "", "aviso": aviso,
            "futura": ini.date() >= datetime.now().date()}


@bp.route("/historico")
@login_required
@perfil_required("Historico")
def historico_geral():
    """Histórico do modo ativo (cirurgias; exames têm tela própria).

    O recorte, os filtros dinâmicos e os indicadores ficam em
    app/utils/historico_recorte.py: a rota só resolve QUEM pode ver o quê
    (marcas, SUS, modo médico), lê os filtros da URL e monta a página.
    """
    from app.utils import modo as modo_util
    from app.utils import historico_recorte as R

    if modo_util.em_exames():
        return redirect(url_for("historico.historico_exames", **request.args))

    def _lista(nome):
        # Sem os vazios: o formulário manda "medico=" quando está em "Todos".
        return [v.strip() for v in request.args.getlist(nome) if v and v.strip()]

    f = {k: _lista(k) for k, _r, _c in R.FACETAS}
    f["busca"] = request.args.get("busca", "").strip()
    f["grupo"] = [g for g in _lista("grupo") if g in R.NOME_GRUPO]
    f["parada"] = request.args.get("parada") == "1"
    f["data_ini"] = request.args.get("data_ini", "").strip()
    f["data_fim"] = request.args.get("data_fim", "").strip()
    ordem = request.args.get("ordem") if request.args.get("ordem") in R.ORDENS else "recentes"
    periodo = request.args.get("periodo", "").strip() or ("custom" if (f["data_ini"] or f["data_fim"]) else "tudo")
    if not (f["data_ini"] or f["data_fim"]) and periodo in PERIODOS_RAPIDOS:
        f["data_ini"], f["data_fim"] = _datas_do_periodo(periodo)
    elif periodo in PERIODOS_RAPIDOS and (f["data_ini"], f["data_fim"]) != _datas_do_periodo(periodo):
        periodo = "custom"  # datas digitadas mandam sobre o atalho
    elif periodo == "custom" and not (f["data_ini"] or f["data_fim"]):
        periodo = "tudo"

    marcas_permitidas = session.get("marcas_permitidas", [])
    if not marcas_permitidas:
        flash("Usuário sem marcas associadas.", "error")
        return redirect(url_for("auth.logout"))

    # ---- Quem pode ver o quê (SQL): marcas, SUS e modo médico.
    from app.utils.sus import usuario_tem_acesso_sus, usuario_tem_apenas_sus, usuario_tem_perfil_sus
    tem_perfil_sus, tem_acesso_sus, tem_apenas_sus = (usuario_tem_perfil_sus(), usuario_tem_acesso_sus(),
                                                      usuario_tem_apenas_sus())
    marca_calc = "CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END"
    if tem_perfil_sus or (tem_acesso_sus and not tem_apenas_sus):
        marcas = ["SUS"] + [m for m in marcas_permitidas if str(m).upper() != "SUS"]
    elif tem_acesso_sus and tem_apenas_sus:
        marcas = ["SUS"]
    else:
        marcas = [str(m).strip() for m in marcas_permitidas]
    onde = [f"({marca_calc}) IN ({','.join(['%s'] * len(marcas))})"]
    params = list(marcas)
    ctx_medico = modo_medico.contexto_medico()
    tipo_usuario = "comum"
    if ctx_medico is not None:
        tipo_usuario = "medico"
        sql_med, par_med = modo_medico.filtro_sql(ctx_medico, "s")
        onde.append(sql_med); params += list(par_med)
        if not modo_medico.medicos_do_ctx(ctx_medico):
            flash("Seu usuário não está vinculado a um médico. Peça o vínculo em Configurações.", "error")
    medicos_do_usuario = modo_medico.nomes_do_ctx(ctx_medico)

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)
    try:
        linhas = R.carregar(cursor, "WHERE " + " AND ".join(onde), params)
    finally:
        cursor.close(); conn.close()

    preds = R.predicados(f)
    recorte = R.ordenar(R.aplicar(linhas, preds), ordem)
    kpis = R.indicadores(linhas, preds, f, periodo)
    opcoes = R.facetas(linhas, preds, f)
    if tipo_usuario == "medico" and len(medicos_do_usuario) <= 1:
        opcoes.pop("medico", None)  # o médico só vê as próprias: o filtro não serve

    exportar = request.args.get("exportar")
    if exportar in ("xlsx", "pdf"):
        return _exportar_historico(exportar, recorte, f, periodo)

    per_page = 20
    total = len(recorte)
    total_paginas = max(1, math.ceil(total / per_page))
    try:
        pagina_atual = max(1, int(request.args.get("page", 1)))
    except ValueError:
        pagina_atual = 1
    pagina_atual = min(pagina_atual, total_paginas)
    pagina = recorte[(pagina_atual - 1) * per_page: pagina_atual * per_page]

    # Detalhe só das linhas da página: agenda do MV e orçamentos.
    try:
        from app.utils import mv_cirurgia_mapa
        mv = mv_cirurgia_mapa.dados_avisos([g["aviso"] for g in pagina])
    except Exception as e:
        print(f"[HISTORICO] avisos do MV: {e}")
        mv = {}
    try:
        from app.utils import orcamento_credito
        orcs = orcamento_credito.orcamentos_das_solicitacoes([g["id"] for g in pagina])
    except Exception as e:
        print(f"[HISTORICO] orçamentos da lista: {e}")
        orcs = {}
    solicitacoes = []
    for g in pagina:
        aviso = int(g["aviso"]) if str(g.get("aviso") or "").strip().isdigit() else None
        solicitacoes.append({
            "SolicitacaoID": g["id"], "PacienteID": g["pront"], "PacienteNome": g["paciente"],
            "MedicoNome": g["medico"], "ConvenioNome": g["convenio"],
            "DataSolicitacao": g["dia"].strftime("%d/%m/%Y") if g["dia"] else "",
            "Procedimentos": g["procedimentos"], "Olhos": _olhos(" / ".join(g["lados"])),
            "UltimoStatus": g["etapa"], "StatusID": g["status"], "Tom": tom_da_etapa(g["status"]),
            "Grupo": g["grupo"], "DuracaoAtual": formatar_duracao(g["segundos"]) if g["segundos"] else "-",
            "DiasEtapa": g["dias_etapa"], "Parada": g["parada"], "Finalizada": g["finalizada"],
            "Cirurgia": _cirurgia_mv(mv.get(aviso) if aviso else None, aviso),
            "Orcamentos": [o["NumeroMV"] for o in orcs.get(g["id"], []) if o.get("Status") != "Cancelado"],
        })

    args = request.args.copy()
    args.pop("page", None)
    args.pop("exportar", None)

    def hs_url(sem=None, com=None, limpar=()):
        """Link que muda só um pedaço do recorte (chips, cartões, situação, período)."""
        a = request.args.copy()
        for k in ("page", "exportar", *limpar):
            a.poplist(k)
        if sem:
            k, v = sem
            a.setlist(k, [x for x in a.getlist(k) if x != v])
        for k, v in (com or {}).items():
            a.setlist(k, list(v) if isinstance(v, (list, tuple)) else [v])
        return url_for("historico.historico_geral") + "?" + urlencode([(k, v) for k, v in a.items(multi=True) if v != ""])

    context = {
        "solicitacoes": solicitacoes, "pagina_atual": pagina_atual, "total_paginas": total_paginas,
        "query_string": urlencode(list(args.items(multi=True))), "total_solicitacoes": total,
        "kpis": kpis, "periodo": periodo, "ordem": ordem, "ordens": R.ORDENS, "tipo_usuario": tipo_usuario,
        "filtros": f, "opcoes": opcoes, "chips": R.chips(f, PERIODOS_RAPIDOS, periodo),
        "nome_grupo": R.NOME_GRUPO, "somente_leitura": ctx_medico is not None,
        "mostrar_marca": len(opcoes.get("marca", {}).get("opcoes", [])) > 1 or bool(f["marca"]),
        "hs_url": hs_url, "periodos": PERIODOS_RAPIDOS,
    }
    return render_template("historico_lista.html", **context)


def _exportar_historico(formato, recorte, f, periodo):
    from app.utils import exportar_lista as X
    from app.utils.historico_recorte import NOME_GRUPO
    colunas = [
        ("Solicitação", "id", 18), ("Paciente", "paciente", 45), ("Prontuário", "pront", 18),
        ("Solicitada em", "dia", 20), ("Médico", "medico", 40), ("Convênio", "convenio", 30),
        ("Procedimentos", "procedimentos", 60), ("Lateralidade", "lados", 15),
        ("Etapa atual", "etapa", 30), ("Situação", lambda g: NOME_GRUPO.get(g["grupo"], ""), 20),
        ("Na etapa desde", "desde", 22), ("Dias na etapa", "dias_etapa", 12),
        ("Autorizada em", lambda g: g.get("autorizada_em"), 22), ("Realizada em", lambda g: g.get("realizada_em"), 22),
        ("Empresa", "empresa", 30), ("Marca", "marca", 25),
    ]
    colunas_pdf = [
        ("Paciente", lambda g: f"{g['paciente']}\n{g['id']} · pront. {g['pront']} · {g['dia'].strftime('%d/%m/%Y') if g['dia'] else ''}", 55, True),
        ("Médico / convênio", lambda g: f"{g['medico']}\n{g['convenio']}", 45, True),
        ("Procedimentos", lambda g: "\n".join(g["procedimentos"]) + (f"\n{' / '.join(g['lados'])}" if g["lados"] else ""), 70),
        ("Etapa atual", lambda g: f"{g['etapa']}\n{NOME_GRUPO.get(g['grupo'], '')} · {g['dias_etapa'] if g['dias_etapa'] is not None else '—'} dia(s) na etapa", 45, True),
        ("Autorizada / realizada", lambda g: "\n".join(x for x in (
            ("aut. " + g["autorizada_em"].strftime("%d/%m/%Y")) if g.get("autorizada_em") else "",
            ("real. " + g["realizada_em"].strftime("%d/%m/%Y")) if g.get("realizada_em") else "") if x) or "—", 30),
    ]
    sub = [PERIODOS_RAPIDOS.get(periodo, "")] if periodo in PERIODOS_RAPIDOS and periodo != "tudo" else []
    if f["data_ini"] or f["data_fim"]:
        def _br(v):
            try:
                return datetime.fromisoformat(v).strftime("%d/%m/%Y")
            except (TypeError, ValueError):
                return "…"
        sub.append(f"solicitadas de {_br(f['data_ini'])} a {_br(f['data_fim'])}")
    filtros_txt = X.descrever_filtros(request.args, {"busca": "Busca", "medico": "Médico", "convenio": "Convênio",
                                                     "etapa": "Etapa", "procedimento": "Procedimento",
                                                     "empresa": "Empresa", "marca": "Marca"})
    if filtros_txt:
        sub.append(filtros_txt)
    if f["grupo"]:
        sub.append("Situação: " + ", ".join(NOME_GRUPO.get(g, g) for g in f["grupo"]))
    if f["parada"]:
        sub.append("paradas há +7 dias")
    return X.resposta(formato, "historico-cirurgias", "Histórico de cirurgias", " · ".join(s for s in sub if s),
                      colunas, recorte, colunas_pdf=colunas_pdf)


# ======================================
# 🔹 Rotas restantes (sem alterações)
# ======================================

@bp.route("/filtros_opcoes")
@login_required     # devolvia nomes de médicos, convênios e empresas sem login
def filtros_opcoes():
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)
    marcas_permitidas = session.get("marcas_permitidas", []) or []

    # ==========================
    # 🔹 Filtros recebidos
    # ==========================
    medico = request.args.get("medico", "").strip()
    convenio = request.args.get("convenio", "").strip()
    marca = request.args.get("marca", "").strip()
    empresa = request.args.get("empresa", "").strip()
    procedimento = request.args.get("procedimento", "").strip()
    etapa = request.args.get("etapa", "").strip()

    # ==========================
    # 🔹 Subquery com último status
    # ==========================
    base_from = """
        FROM solicitacoes s
        LEFT JOIN (
            SELECT 
                ash.SolicitacaoID,
                sa.StatusNome
            FROM autorizacaostatushistorico ash
            JOIN statusautorizacao sa ON sa.StatusID = ash.StatusID
            WHERE (ash.SolicitacaoID, ash.Posicao) IN (
                SELECT SolicitacaoID, MAX(Posicao)
                FROM autorizacaostatushistorico
                GROUP BY SolicitacaoID
            )
        ) last_ash ON last_ash.SolicitacaoID = s.SolicitacaoID
    """

    # ==========================
    # 🔹 WHERE dinâmico
    # ==========================
    filtros = []
    params = []

    ctx_medico = modo_medico.contexto_medico()
    if ctx_medico is not None:
        # Modo médico: as opções saem só das solicitações dele, e o ?medico=
        # da URL não troca de médico.
        trecho, extra = modo_medico.filtro_sql(ctx_medico, "s")
        filtros.append(trecho)
        params.extend(extra)
    elif medico:
        filtros.append("s.MedicoNome = %s")
        params.append(medico)
    if convenio:
        filtros.append("s.ConvenioNome = %s")
        params.append(convenio)
    if marca:
        # Usa CASE para tratar SUS como marca
        case_marca_filtro = "CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END"
        filtros.append(f"({case_marca_filtro}) = %s")
        params.append(marca)
    if empresa:
        filtros.append("s.EmpresaNome = %s")
        params.append(empresa)
    if procedimento:
        filtros.append("s.ProcedimentoNome = %s")
        params.append(procedimento)
    if etapa:
        filtros.append("last_ash.StatusNome = %s")
        params.append(etapa)

    where_clause = "WHERE " + " AND ".join(filtros) if filtros else ""

    # ==========================
    # 🔹 Consultas individuais
    # ==========================
    def query_lista(campo, alias=None):
        # Uma expressão (o CASE da marca) não tem nome depois do ponto: o alias
        # virava "Marca END", SQL inválido, e a rota inteira dava 500.
        campo_alias = alias or campo.split('.')[-1]  # remove o "s." se houver
        cursor.execute(f"""
            SELECT DISTINCT {campo} AS {campo_alias}
            {base_from}
            {where_clause}
            ORDER BY {campo};
        """, params)
        return [r[campo_alias] for r in cursor.fetchall() if r[campo_alias]]


    medicos = query_lista("s.MedicoNome")
    convenios = query_lista("s.ConvenioNome")
    # Usa CASE para tratar SUS como marca na query de marcas
    marcas_data = query_lista("CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END", "Marca")
    marcas = sorted(set(str(m) for m in marcas_permitidas) | set(str(m) for m in marcas_data))
    empresas = query_lista("s.EmpresaNome")
    procedimentos = query_lista("s.ProcedimentoNome")

    # ==========================
    # 🔹 Etapas (último status)
    # ==========================
    cursor.execute(f"""
        SELECT DISTINCT last_ash.StatusNome AS StatusNome
        {base_from}
        {where_clause}
        ORDER BY last_ash.StatusNome;
    """, params)
    etapas = [r["StatusNome"] for r in cursor.fetchall() if r["StatusNome"]]

    # ==========================
    # 🔹 Datas mínima e máxima
    # ==========================
    cursor.execute(f"""
        SELECT 
            MIN(DATE(s.DataSolicitacao)) AS DataMin,
            MAX(DATE(s.DataSolicitacao)) AS DataMax
        {base_from}
        {where_clause};
    """, params)
    datas = cursor.fetchone()
    data_min = datas["DataMin"].strftime("%Y-%m-%d") if datas["DataMin"] else None
    data_max = datas["DataMax"].strftime("%Y-%m-%d") if datas["DataMax"] else None

    conn.close()

    # ==========================
    # 🔹 Retorno JSON
    # ==========================
    return jsonify({
        "medicos": medicos,
        "convenios": convenios,
        "marcas": marcas,
        "empresas": empresas,
        "procedimentos": procedimentos,
        "etapas": etapas,
        "data_min": data_min,
        "data_max": data_max
    })


def _orcamentos_painel(solicitacao_id):
    """Orçamentos da solicitação para a gaveta (falha = lista vazia)."""
    try:
        from app.utils import orcamento_credito
        lista = orcamento_credito.orcamentos_das_solicitacoes([solicitacao_id]).get(solicitacao_id, [])
    except Exception as e:
        print(f"[HISTORICO] orçamentos do painel: {e}")
        return []
    return [{"numero": o["NumeroMV"],
             "valor": f"R$ {float(o['ValorTotal'] or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
             "status": o.get("Status") or "Ativo",
             "data": o["CriadoEm"].strftime("%d/%m/%Y") if o.get("CriadoEm") else "",
             "por": o.get("CriadoPor") or ""} for o in lista]


@bp.route("/historico/<string:solicitacao_id>/painel")
@login_required
@perfil_required("Historico")
def historico_painel(solicitacao_id):
    """Tudo o que a gaveta de detalhe do Histórico mostra, em JSON.

    Resumo, etapas com duração e todos os comentários da solicitação numa ida
    só. A auditoria não vem aqui: a aba dela usa a rota /auditoria/<id>/modal,
    a mesma do modal das telas de Autorização.
    """
    from app.routes.comentarios import _quando, _iniciais, _cor_avatar
    # Modo médico: solicitação de outro médico responde como inexistente — um
    # 403 confirmaria que o id existe.
    if modo_medico.solicitacao_alheia(solicitacao_id):
        return jsonify({"erro": "Solicitação não encontrada"}), 404
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("""
            SELECT s.SolicitacaoID, s.PacienteNome, s.PacienteID, s.MedicoNome,
                   s.ConvenioNome, s.EmpresaNome, s.Marca, s.DataSolicitacao,
                   s.PacienteTelefone AS Telefone,
                   GROUP_CONCAT(DISTINCT s.Lateralidade SEPARATOR ' / ') AS Lateralidade,
                   MAX(s.CirurgiaISN) AS CirurgiaISN,
                   GROUP_CONCAT(DISTINCT CONCAT(s.ProcedimentoNome, '##', COALESCE(s.ProcedimentoID, ''))
                                SEPARATOR '||') AS Procedimentos
              FROM solicitacoes s WHERE s.SolicitacaoID = %s GROUP BY s.SolicitacaoID
        """, (solicitacao_id,))
        info = cur.fetchone()
        if not info:
            return jsonify({"erro": "Solicitação não encontrada"}), 404

        procs = []
        for item in (info.get("Procedimentos") or "").split("||"):
            if item:
                nome, _, cod = item.partition("##")
                procs.append({"nome": nome, "cod": cod})

        cur.execute("""
            SELECT a.DataAgendamento, o.OrientadorNome
              FROM agendamentos a LEFT JOIN orientadores o ON o.OrientadorID = a.OrientadorID
             WHERE a.SolicitacaoID = %s AND a.StatusAgendamento <> 'Cancelado'
             ORDER BY a.DataAgendamento DESC LIMIT 1
        """, (solicitacao_id,))
        ag = cur.fetchone()

        cur.execute("""
            SELECT ash.StatusHistoricoID, ash.StatusID, sa.StatusNome, ash.DataRegistro,
                   (SELECT COUNT(*) FROM statuscomentario c
                     WHERE c.StatusHistoricoID = ash.StatusHistoricoID
                       AND c.ComentarioTexto IS NOT NULL AND c.ComentarioTexto <> '') AS Comentarios
              FROM autorizacaostatushistorico ash
              JOIN statusautorizacao sa ON sa.StatusID = ash.StatusID
             WHERE ash.SolicitacaoID = %s
             ORDER BY ash.Posicao ASC, ash.StatusHistoricoID ASC
        """, (solicitacao_id,))
        etapas_raw = cur.fetchall()

        cur.execute("""
            SELECT sa.StatusNome, sa.StatusID, c.ComentarioTexto, c.DataRegistro, u.Nome AS Autor
              FROM statuscomentario c
              JOIN autorizacaostatushistorico ash ON ash.StatusHistoricoID = c.StatusHistoricoID
              JOIN statusautorizacao sa ON sa.StatusID = ash.StatusID
              LEFT JOIN usuarios u ON u.UsuarioID = c.UsuarioID
             WHERE ash.SolicitacaoID = %s
               AND c.ComentarioTexto IS NOT NULL AND c.ComentarioTexto <> ''
             ORDER BY c.DataRegistro ASC
        """, (solicitacao_id,))
        coms = cur.fetchall()
    finally:
        cur.close()
        conn.close()

    cirurgia = None
    if info.get("CirurgiaISN"):
        try:
            from app.utils import mv_cirurgia_mapa
            aviso = int(info["CirurgiaISN"])
            cirurgia = _cirurgia_mv(mv_cirurgia_mapa.dados_avisos([aviso]).get(aviso), aviso)
        except Exception as e:
            print(f"[HISTORICO] aviso do MV: {e}")

    agora = datetime.now()
    etapas = []
    for i, e in enumerate(etapas_raw):
        ini = parse_datetime_safe(e["DataRegistro"])
        fim = parse_datetime_safe(etapas_raw[i + 1]["DataRegistro"]) if i + 1 < len(etapas_raw) else agora
        atual = i == len(etapas_raw) - 1
        segundos = (fim - ini).total_seconds() if ini and fim else 0
        etapas.append({
            "id": e["StatusHistoricoID"], "nome": nome_no_modo(e["StatusID"], e["StatusNome"]), "tom": tom_da_etapa(e["StatusID"]),
            "data": formatar_data_br(ini), "duracao": formatar_duracao(segundos) if segundos else "—",
            "comentarios": int(e["Comentarios"] or 0), "atual": atual,
            "parada": atual and segundos > 7 * 86400 and e["StatusID"] not in STATUS_FINAIS,
        })

    primeira = parse_datetime_safe(etapas_raw[0]["DataRegistro"]) if etapas_raw else None
    ultima = etapas[-1] if etapas else None
    dias_atual = 0
    if etapas_raw:
        ini_atual = parse_datetime_safe(etapas_raw[-1]["DataRegistro"])
        dias_atual = (agora - ini_atual).days if ini_atual else 0
    return jsonify({
        "id": info["SolicitacaoID"], "paciente": info.get("PacienteNome") or "",
        "prontuario": info.get("PacienteID") or "", "medico": info.get("MedicoNome") or "",
        "convenio": info.get("ConvenioNome") or "", "empresa": info.get("EmpresaNome") or "",
        "marca": info.get("Marca") or "", "telefone": info.get("Telefone") or "",
        "lateralidade": " / ".join(f"{o['sigla']} ({o['nome']})" for o in _olhos(info.get("Lateralidade"))),
        "cirurgia": cirurgia,
        "data": formatar_data_br_somente_dia(parse_datetime_safe(info.get("DataSolicitacao"))),
        "agendamento": (formatar_data_br_somente_dia(parse_datetime_safe(ag["DataAgendamento"]))
                        + (f" · {ag['OrientadorNome']}" if ag.get("OrientadorNome") else "")) if ag else "",
        "procedimentos": procs,
        "etapas": etapas,
        "etapa_atual": ultima["nome"] if ultima else "", "tom_atual": ultima["tom"] if ultima else "",
        "etapa_atual_id": ultima["id"] if ultima else None,
        "duracao_atual": formatar_duracao((agora - parse_datetime_safe(etapas_raw[-1]["DataRegistro"])).total_seconds()) if etapas_raw else "—",
        "parada": bool(ultima and ultima["parada"]), "dias_atual": dias_atual,
        "tempo_total": formatar_duracao((agora - primeira).total_seconds()) if primeira else "—",
        "orcamentos": _orcamentos_painel(info["SolicitacaoID"]),
        "comentarios": [{
            "etapa": nome_no_modo(c["StatusID"], c["StatusNome"]), "tom": tom_da_etapa(c["StatusID"]),
            "autor": c.get("Autor") or "Sistema", "iniciais": _iniciais(c.get("Autor") or "Sistema"),
            "cor": _cor_avatar(c.get("Autor") or "Sistema"), "quando": _quando(c["DataRegistro"]),
            "texto": (c["ComentarioTexto"] or "").strip(),
        } for c in coms],
    })


@bp.route("/historico/<string:solicitacao_id>")
@login_required     # dados de paciente: sem isto a rota respondia sem login
def historico_detalhe(solicitacao_id):
    # Modo médico: só as solicitações do próprio médico (ver historico_painel).
    if modo_medico.solicitacao_alheia(solicitacao_id):
        abort(404)
    # A página é a gaveta da lista aberta como página (historico/detalhe.html):
    # os dados vêm de /historico/<id>/painel, como na gaveta. Antes era o
    # historico.html antigo, montado aqui.
    return render_template("historico/detalhe.html", solicitacao_id=solicitacao_id,
                           somente_leitura=modo_medico.contexto_medico() is not None)


@bp.route("/historico_comentarios/<int:status_id>")
@login_required     # comentários de paciente: sem isto a rota respondia sem login
def historico_comentarios(status_id):
    # Modo médico: etapa de solicitação de outro médico não existe para ele.
    if modo_medico.etapa_alheia(status_id):
        abort(404)
    from flask import render_template
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute("""
            SELECT 
                sc.ComentarioID,
                sc.ComentarioTexto,
                sc.DataRegistro,
                sc.UsuarioID,
                COALESCE(u.Nome, 'Usuário') AS UsuarioNome
            FROM statuscomentario sc
            LEFT JOIN usuarios u ON sc.UsuarioID = u.UsuarioID
            WHERE sc.StatusHistoricoID = %s
              AND sc.ComentarioTexto IS NOT NULL
              AND TRIM(sc.ComentarioTexto) != ''
            ORDER BY sc.DataRegistro DESC
        """, (status_id,))
        comentarios = cur.fetchall()

        return render_template("partials/modal_comentarios.html", comentarios=comentarios)

    except Exception as e:
        print(f"[ERRO] Erro ao carregar comentários: {e}")
        return f"<p style='color:red'><b>Erro interno: {e}</b></p>", 500
    finally:
        cur.close()
        conn.close()

# =============================================================================
# Histórico do modo Exames
# =============================================================================
# O histórico de cirurgias lê solicitacoes + autorizacaostatushistorico. Exames
# não têm nada disso: a fila vive em solicitacoes_exames, e as trocas de etapa
# passaram a ser gravadas na auditoria (Modulo 'ExameStatus') por
# exames.alterar_status. Por isso a tela é própria, e não um filtro da outra.
HISTORICO_EXAMES_POR_PAGINA = 30


def _hs_url_de(endpoint):
    """Link que muda só um pedaço do recorte (chips, cartões, situação, período)."""
    def hs_url(sem=None, com=None, limpar=()):
        a = request.args.copy()
        for k in ("page", "exportar", *limpar):
            a.poplist(k)
        if sem:
            k, v = sem
            a.setlist(k, [x for x in a.getlist(k) if x != v])
        for k, v in (com or {}).items():
            a.setlist(k, list(v) if isinstance(v, (list, tuple)) else [v])
        return url_for(endpoint) + "?" + urlencode([(k, v) for k, v in a.items(multi=True) if v != ""])
    return hs_url


def _filtros_da_url(facetas, R):
    """Filtros e período da URL, no formato de historico_recorte."""
    def _lista(nome):
        return [v.strip() for v in request.args.getlist(nome) if v and v.strip()]

    f = {k: _lista(k) for k, _r, _c in facetas}
    f["busca"] = request.args.get("busca", "").strip()
    f["grupo"] = [g for g in _lista("grupo") if g in R.NOME_GRUPO]
    f["parada"] = request.args.get("parada") == "1"
    f["data_ini"] = request.args.get("data_ini", "").strip()
    f["data_fim"] = request.args.get("data_fim", "").strip()
    ordem = request.args.get("ordem") if request.args.get("ordem") in R.ORDENS else "recentes"
    periodo = request.args.get("periodo", "").strip() or ("custom" if (f["data_ini"] or f["data_fim"]) else "tudo")
    if not (f["data_ini"] or f["data_fim"]) and periodo in PERIODOS_RAPIDOS:
        f["data_ini"], f["data_fim"] = _datas_do_periodo(periodo)
    elif periodo in PERIODOS_RAPIDOS and (f["data_ini"], f["data_fim"]) != _datas_do_periodo(periodo):
        periodo = "custom"
    elif periodo == "custom" and not (f["data_ini"] or f["data_fim"]):
        periodo = "tudo"
    return f, ordem, periodo


@bp.route("/historico/exames")
@login_required
@perfil_required("Historico")
def historico_exames():
    """Pedidos de exame: mesmos indicadores, situação e filtros dinâmicos do
    histórico de cirurgias (app/utils/historico_recorte.py), um pedido por linha."""
    from app.utils import historico_recorte as R

    f, ordem, periodo = _filtros_da_url(R.FACETAS_EXAMES, R)
    marcas = session.get("marcas_permitidas") or []
    if not marcas:
        flash("Usuário sem marcas associadas.", "error")
        return redirect(url_for("auth.logout"))

    onde = [f"se.Marca IN ({','.join(['%s'] * len(marcas))})"]
    params = list(marcas)
    # Modo médico: só os pedidos do médico vinculado. Nenhum parâmetro da URL tira este filtro.
    ctx_medico = modo_medico.contexto_medico()
    if ctx_medico is not None:
        sql_med, par_med = modo_medico.filtro_sql(ctx_medico, "se")
        onde.append(sql_med); params += list(par_med)
    medicos_do_usuario = modo_medico.nomes_do_ctx(ctx_medico)

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)
    try:
        linhas = R.carregar_exames(cursor, "WHERE " + " AND ".join(onde), params)
        preds = R.predicados(f, R.FACETAS_EXAMES)
        recorte = R.ordenar(R.aplicar(linhas, preds), ordem)
        kpis = R.indicadores(linhas, preds, f, periodo)
        opcoes = R.facetas(linhas, preds, f, R.FACETAS_EXAMES)
        if ctx_medico is not None and len(medicos_do_usuario) <= 1:
            opcoes.pop("medico", None)

        exportar = request.args.get("exportar")
        if exportar in ("xlsx", "pdf"):
            return _exportar_historico_exames(exportar, recorte, f, periodo)

        por = HISTORICO_EXAMES_POR_PAGINA
        total = len(recorte)
        total_paginas = max(1, math.ceil(total / por))
        try:
            pagina_atual = max(1, int(request.args.get("page", 1)))
        except ValueError:
            pagina_atual = 1
        pagina_atual = min(pagina_atual, total_paginas)
        pedidos = []
        for g in recorte[(pagina_atual - 1) * por: pagina_atual * por]:
            pedidos.append({
                "TipoExame": g["tipo"], "PedidoID": g["pedido"], "TipoSlug": g["tipo"].lower(),
                "PacienteID": g["pront"], "PacienteNome": g["paciente"], "MedicoNome": g["medico"],
                "ConvenioNome": g["convenio"], "Exames": g["procedimentos"], "Lados": g["lados"],
                "DataFmt": g["data"].strftime("%d/%m/%Y %H:%M") if hasattr(g["data"], "strftime") else "—",
                "StatusNome": g["etapa"], "Tom": tom_da_etapa(g["status"]), "Finalizada": g["finalizada"],
                "Parada": g["parada"], "DuracaoAtual": formatar_duracao(g["segundos"]) if g["segundos"] else "",
                "RealizadaEm": g["realizada_em"],
            })
        _anexar_movimentacoes(cursor, pedidos)
    finally:
        cursor.close()
        conn.close()

    args = request.args.copy()
    args.poplist("page"); args.poplist("exportar")
    return render_template(
        "historico_exames.html",
        pedidos=pedidos, pagina_atual=pagina_atual, total_paginas=total_paginas, por_pagina=por,
        query_string=urlencode(list(args.items(multi=True))), total=total,
        kpis=kpis, periodo=periodo, ordem=ordem, ordens=R.ORDENS, filtros=f, opcoes=opcoes,
        chips=R.chips(f, PERIODOS_RAPIDOS, periodo, R.FACETAS_EXAMES), nome_grupo=R.NOME_GRUPO,
        hs_url=_hs_url_de("historico.historico_exames"), periodos=PERIODOS_RAPIDOS,
    )


def _exportar_historico_exames(formato, recorte, f, periodo):
    from app.utils import exportar_lista as X
    from app.utils.historico_recorte import NOME_GRUPO
    colunas = [
        ("Pedido", "pedido", 16), ("Tipo", "tipo", 14), ("Paciente", "paciente", 45), ("Prontuário", "pront", 18),
        ("Solicitado em", "data", 20), ("Médico", "medico", 40), ("Convênio", "convenio", 30),
        ("Exames", "procedimentos", 60), ("Lateralidade", "lados", 15),
        ("Etapa atual", "etapa", 30), ("Situação", lambda g: NOME_GRUPO.get(g["grupo"], ""), 20),
        ("Na etapa desde", "desde", 22), ("Dias na etapa", "dias_etapa", 12),
        ("Autorizado em", lambda g: g.get("autorizada_em"), 22), ("Realizado em", lambda g: g.get("realizada_em"), 22),
        ("Marca", "marca", 25),
    ]
    colunas_pdf = [
        ("Paciente", lambda g: f"{g['paciente']}\n{g['tipo']} {g['pedido']} · pront. {g['pront']} · {g['dia'].strftime('%d/%m/%Y') if g['dia'] else ''}", 55, True),
        ("Médico / convênio", lambda g: f"{g['medico']}\n{g['convenio']}", 45, True),
        ("Exames", lambda g: "\n".join(g["procedimentos"]) + (f"\n{' / '.join(g['lados'])}" if g["lados"] else ""), 70),
        ("Etapa atual", lambda g: f"{g['etapa']}\n{NOME_GRUPO.get(g['grupo'], '')} · {g['dias_etapa'] if g['dias_etapa'] is not None else '—'} dia(s) na etapa", 45, True),
        ("Autorizado / realizado", lambda g: "\n".join(x for x in (
            ("aut. " + g["autorizada_em"].strftime("%d/%m/%Y")) if g.get("autorizada_em") else "",
            ("real. " + g["realizada_em"].strftime("%d/%m/%Y")) if g.get("realizada_em") else "") if x) or "—", 30),
    ]
    sub = [PERIODOS_RAPIDOS.get(periodo, "")] if periodo in PERIODOS_RAPIDOS and periodo != "tudo" else []
    if periodo == "custom" and (f["data_ini"] or f["data_fim"]):
        sub.append(f"solicitados de {f['data_ini'] or '…'} a {f['data_fim'] or '…'}")
    filtros_txt = X.descrever_filtros(request.args, {"busca": "Busca", "tipo": "Tipo", "medico": "Médico",
                                                     "convenio": "Convênio", "etapa": "Etapa", "exame": "Exame"})
    if filtros_txt:
        sub.append(filtros_txt)
    if f["grupo"]:
        sub.append("Situação: " + ", ".join(NOME_GRUPO.get(g, g) for g in f["grupo"]))
    if f["parada"]:
        sub.append("paradas há +7 dias")
    return X.resposta(formato, "historico-exames", "Histórico de exames", " · ".join(s for s in sub if s),
                      colunas, recorte, colunas_pdf=colunas_pdf)


def _anexar_movimentacoes(cursor, pedidos):
    """Linha do tempo de cada pedido, em uma consulta só.

    As movimentações estão na auditoria, com TipoExame e PedidoID dentro do
    JSON de CamposAlterados — é assim que exames.alterar_status grava. Uma
    consulta por pedido seriam trinta idas ao banco para desenhar uma página.
    """
    if not pedidos:
        return
    chaves = {f"{p['TipoExame']}|{p['PedidoID']}" for p in pedidos}

    cursor.execute("""
        SELECT a.DataHora, u.Nome AS Autor,
               JSON_UNQUOTE(JSON_EXTRACT(a.CamposAlterados, '$.TipoExame')) AS TipoExame,
               JSON_UNQUOTE(JSON_EXTRACT(a.CamposAlterados, '$.PedidoID'))  AS PedidoID,
               JSON_EXTRACT(a.CamposAlterados, '$.De')   AS De,
               JSON_EXTRACT(a.CamposAlterados, '$.Para') AS Para
          FROM auditoria a
          LEFT JOIN usuarios u ON u.UsuarioID = a.UsuarioID
         WHERE a.Modulo = 'ExameStatus' AND a.Acao = 'MOVER'
         ORDER BY a.DataHora
    """)
    linhas = cursor.fetchall()

    cursor.execute("SELECT StatusID, StatusNome FROM statusautorizacao")
    nomes = {r["StatusID"]: r["StatusNome"] for r in cursor.fetchall()}

    por_pedido = {}
    for r in linhas:
        chave = f"{r['TipoExame']}|{r['PedidoID']}"
        if chave not in chaves:
            continue
        try:
            de, para = int(r["De"]), int(r["Para"])
        except (TypeError, ValueError):
            continue
        por_pedido.setdefault(chave, []).append({
            "quando": r["DataHora"].strftime("%d/%m/%Y %H:%M") if r["DataHora"] else "—",
            "de": nomes.get(de, f"Etapa {de}"),
            "para": nomes.get(para, f"Etapa {para}"),
            "autor": r["Autor"] or "Sistema",
        })

    for p in pedidos:
        p["Movimentacoes"] = por_pedido.get(f"{p['TipoExame']}|{p['PedidoID']}", [])
