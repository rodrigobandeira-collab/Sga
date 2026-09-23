# ======================================================
# 🔁 DUPLICAÇÃO E ADIÇÃO DE PROCEDIMENTOS
# ======================================================
# Estas rotas duplicavam a solicitação criando registros no NAJA (SQL Server) e
# aguardavam a sincronização de volta para o SGC. O NAJA saiu de operação e o
# sistema passou a operar sobre o MV, que não tem esse mesmo fluxo de escrita.
#
# Sem o NAJA, a duplicação por esse caminho não tem onde gravar. As rotas ficam
# como stubs que respondem "indisponível", em vez de tentar conectar a um banco
# que não existe mais. Se a duplicação voltar a ser necessária, ela deve ser
# reescrita para criar os registros diretamente no MySQL do SGC (novo
# SolicitacaoID, procedimentos e histórico), sem depender de sincronização.

from flask import Blueprint, jsonify
from flask_login import login_required

bp = Blueprint("duplicar", __name__)

_MSG = ("Duplicação indisponível: dependia do NAJA (SQL Server), que foi "
        "desativado. Ainda não há equivalente no MV.")


@bp.route("/duplicar/<int:solicitacao_id>", methods=["POST"])
@login_required
def duplicar_solicitacao(solicitacao_id):
    return jsonify({"status": "erro", "error": _MSG}), 503


@bp.route("/adicionar_procedimento/<int:solicitacao_id>", methods=["POST"])
@login_required
def adicionar_procedimento(solicitacao_id):
    return jsonify({"status": "erro", "error": _MSG}), 503
