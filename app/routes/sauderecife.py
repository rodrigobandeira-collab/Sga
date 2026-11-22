"""Saúde Recife: rodar agora o ciclo da automação do portal e ver o que ela fez numa guia (app/utils/sauderecife_auto.py)."""
import threading

from flask import Blueprint, jsonify, session
from flask_login import login_required

from app.utils.database import get_mysql_connection

bp = Blueprint("sauderecife", __name__, url_prefix="/sauderecife")
_rodando = threading.Event()


@bp.route("/ciclo", methods=["POST"])
@login_required
def ciclo():
    """Roda um ciclo agora, em segundo plano (administrador e gestor)."""
    if session.get("perfil_id") not in (1, 2):
        return jsonify(ok=False, erro="Só administrador ou gestor."), 403
    if _rodando.is_set():
        return jsonify(ok=False, erro="Já tem um ciclo rodando.")
    from app.utils import sauderecife_auto

    def rodar():
        _rodando.set()
        try:
            sauderecife_auto.rodar_uma_vez()
        finally:
            _rodando.clear()
    threading.Thread(target=rodar, name="sr-portal-manual", daemon=True).start()
    return jsonify(ok=True, mensagem="Ciclo do portal Saúde Recife iniciado. Os cards se atualizam ao terminar.")


@bp.route("/estado/<solicitacao_id>")
@login_required
def estado(solicitacao_id):
    from app.utils import sauderecife_auto
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        sauderecife_auto.garantir(cur)
        cur.execute("SELECT * FROM sr_portal WHERE SolicitacaoID = %s", (solicitacao_id,))
        r = cur.fetchone()
        return jsonify(ok=True, estado=r)
    finally:
        cur.close()
        conn.close()
