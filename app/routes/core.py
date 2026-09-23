"""
Blueprint de rotas principais (index, painel, configurações)
"""
from datetime import datetime, date
from flask import Blueprint, render_template, request, jsonify, url_for, redirect, session
from app.utils.decorators import login_required, perfil_required, bloquear_perfil_sus
from app.utils.database import get_mysql_connection
from app.utils.sus import aplicar_filtro_sus

bp = Blueprint('core', __name__)


# ================= Página Principal =================
@bp.route("/")
@login_required
@bloquear_perfil_sus  # Perfil SUS → redireciona para Autorização SUS
def index():
    """Tela inicial.

    Era um painel próprio (templates/index.html) com quatro cartões de contador.
    Passou a ser o painel do handoff, que mostra os mesmos números e muito mais.

    O que fica aqui é só o que não é do painel: quem ainda não tem perfil
    atribuído não vê tela nenhuma do sistema.
    """
    perfil_id = session.get("perfil_id")
    if not perfil_id or int(perfil_id) == 0:
        return render_template("sem_perfil.html", usuario=session.get("user"))
    return redirect(url_for("painel.index"))


# ================= Verificar Perfil =================
@bp.route("/verificar_perfil", methods=["GET"])
@login_required
def verificar_perfil():
    usuario = session.get("user")

    if not usuario:
        return jsonify({"status": "erro", "msg": "Usuário não encontrado na sessão"}), 400

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    # busca o módulo do perfil também
    cursor.execute("""
        SELECT u.PerfilID, p.Modulo
        FROM usuarios u
        LEFT JOIN perfis p ON u.PerfilID = p.PerfilID
        WHERE u.UsuarioID = %s
    """, (usuario["UsuarioID"],))
    row = cursor.fetchone()
    cursor.close()
    conn.close()

    if not row:
        return jsonify({"status": "erro", "msg": "Usuário não encontrado no banco"}), 404

    novo_perfil = row["PerfilID"]
    modulo = row.get("Modulo", "")

    # 🔹 Atualiza sessão
    session["perfil_id"] = novo_perfil
    session["perfil_modulo"] = modulo  # ✅ agora será salvo corretamente
    session.modified = True

    print(f"[OK] Perfil atualizado: {novo_perfil} | Módulo: {modulo}")

    # Se perfil liberado → redireciona para a home
    if novo_perfil and int(novo_perfil) > 0:
        return jsonify({
            "status": "ok",
            "perfil_id": int(novo_perfil),
            "perfil_modulo": modulo,
            "redirect": url_for('core.index')
        })
    else:
        return jsonify({"status": "pendente", "perfil_id": 0})


@bp.app_template_filter('datetimeformat')
def datetimeformat(value):
    """Formata datetime ou string para DD/MM/AAAA HH:MM"""
    if not value:
        return ''
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except Exception:
            return value
    return value.strftime('%d/%m/%Y %H:%M')


# -------------------------
# Página de Configurações → redireciona para o blueprint (usuários, orientadores, vínculos)
# -------------------------
@bp.route('/configuracoes')
@login_required
@perfil_required("Configuracoes")
def configuracoes():
    return redirect(url_for('configuracoes.pagina_configuracoes'))


@bp.route("/modo/<modo>")
@login_required
def trocar_modo(modo):
    """Alterna entre o modo Cirurgias e o modo Exames.

    Um modo, não uma tela: o menu, o painel e o painel por etapa passam a
    mostrar os dados daquele contexto. Quem não tem os dois módulos não vê o
    alternador, e definir_modo ignora um slug ao qual o usuário não tem acesso.
    """
    from app.utils import modo as modo_util

    atual = modo_util.definir_modo(modo)
    destino = request.args.get("next")
    if destino and destino.startswith("/"):     # só caminhos internos
        return redirect(destino)
    return redirect(url_for("exames.fila" if atual == "exames" else "painel.index"))


# ---------------------------------------------------------
# 🔹 Painel
# ---------------------------------------------------------
# A rota /painel renderizava "painel.html", template que não existe neste
# projeto — qualquer acesso quebrava. O painel de verdade agora é o blueprint
# painel (handoff_painel); aqui fica só o redirecionamento, para links e
# favoritos antigos continuarem chegando ao lugar certo.
@bp.route("/painel")
@login_required
def painel():
    return redirect(url_for("painel.index"))
