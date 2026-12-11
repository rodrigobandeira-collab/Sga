"""Secretária de médico: as solicitações dos médicos dela, por etapa.

A secretária é o modo médico com um ou mais médicos (usuario_medico pode ter
várias linhas para ela — ver app/utils/modo_medico.py). Como o médico, ela só
consulta: o before_request de app/__init__.py barra qualquer gravação.

A tela é a mesma listagem da Autorização, com uma aba por etapa — a mesma que
o Painel por etapa abre (painel.etapas_fila). O recorte pelos médicos do
vínculo é aplicado dentro da própria listagem (autorizacao._filtro_modo_medico),
de modo que nenhum parâmetro da URL o tira.
"""
import inspect
from urllib.parse import urlparse

from flask import Blueprint, g, url_for

from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required, perfil_required

bp = Blueprint("secretaria", __name__, url_prefix="/secretaria")


def _preparar():
    from app.routes.painel import _abas_todas_etapas
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        g.aut_status_list = _abas_todas_etapas(cur)
    finally:
        cur.close()
        conn.close()
    g.aut_titulo = "Solicitações"
    g.aut_menu = "solicitacoes_medico"
    g.aut_rota = "secretaria.solicitacoes"
    g.aut_rota_contadores = "secretaria.solicitacoes_contadores"
    g.aut_somente_leitura = True
    # Nova solicitação: o médico já vem do vínculo (um só = preenchido e
    # travado; vários = escolhe entre os dela). A rota de inserir confere.
    from app.utils import modo_medico
    ctx = modo_medico.contexto_medico()
    if ctx is not None and ctx.get("secretaria"):
        g.aut_pode_inserir = True
        g.aut_medicos_insercao = modo_medico.medicos_para_inserir(ctx)


@bp.route("/solicitacoes", methods=["GET"])
@login_required
@perfil_required("SolicitacoesMedico")
def solicitacoes():
    from flask import redirect, request, session
    from app.routes import autorizacao as aut
    from app.utils import fluxo_geral as fg
    # Secretária do Geral trabalha no Fluxo Geral (mesmas fases do NEOH), só consulta + nova solicitação.
    # A do Oftalmo, no Fluxo de Autorização (somente leitura + nova solicitação).
    qs = f"?{request.query_string.decode()}" if request.query_string else ""
    if fg.MARCA in (session.get("marcas_permitidas") or []):
        return redirect(url_for("autorizacao.fluxo_geral") + qs)
    return redirect(url_for("autorizacao.fluxo_autorizacao") + qs)
    _preparar()
    resposta = inspect.unwrap(aut.autorizacao)()
    # A listagem redireciona para si mesma em alguns desvios; aqui a pessoa
    # fica nesta tela.
    if getattr(resposta, "status_code", 200) in (301, 302, 303):
        destino = urlparse(resposta.headers.get("Location") or "")
        if destino.path.rstrip("/").endswith("/autorizacao"):
            resposta.headers["Location"] = url_for("secretaria.solicitacoes") + (
                f"?{destino.query}" if destino.query else "")
    return resposta


@bp.route("/solicitacoes/contadores", methods=["GET"])
@login_required
@perfil_required("SolicitacoesMedico")
def solicitacoes_contadores():
    from app.routes import autorizacao as aut
    return inspect.unwrap(aut.autorizacao_contadores)()
