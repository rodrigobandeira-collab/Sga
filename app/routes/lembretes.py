# ======================================================
# 🔹 Blueprint de Lembretes (Reutilizável e persistente até desativar)
# ======================================================
from flask import Blueprint, request, jsonify, session
from app.utils.database import get_mysql_connection
from flask_login import login_required, current_user
from datetime import datetime

bp = Blueprint("lembretes", __name__, url_prefix="/lembretes")

# ======================================================
# 🔹 Utilitário: garantir ID do usuário
# ======================================================
def _get_usuario_id():
    return (
        session.get("usuario_id")
        or session.get("UsuarioID")
        or getattr(current_user, "id", None)
        or getattr(current_user, "UsuarioID", None)
    )

# ======================================================
# 🔹 Registrar novo lembrete
# ======================================================
@bp.route("/registrar", methods=["POST"], endpoint="registrar")
@login_required
def registrar_lembrete():
    usuario_id = _get_usuario_id()
    solicitacao_id = request.form.get("SolicitacaoID")
    data_hora = request.form.get("DataHora")  # formato HTML5: 'YYYY-MM-DDTHH:MM'
    mensagem = request.form.get("Mensagem") or ""

    if not (usuario_id and solicitacao_id and data_hora):
        return jsonify({"error": "Dados insuficientes para registrar lembrete."}), 400

    # 🔧 Normaliza data para formato DATETIME MySQL
    data_hora = data_hora.strip().replace("T", " ")
    if len(data_hora) == 16:
        data_hora += ":00"

    conn = get_mysql_connection()
    cursor = conn.cursor()
    try:
        # 🔹 Desativa lembretes anteriores da mesma solicitação para o mesmo usuário
        cursor.execute(
            "UPDATE lembretes_autorizacao SET Concluido = 1 WHERE SolicitacaoID = %s AND UsuarioID = %s",
            (solicitacao_id, usuario_id)
        )

        # 🔹 Insere novo lembrete como ativo (Concluido = 0)
        cursor.execute(
            """
            INSERT INTO lembretes_autorizacao (UsuarioID, SolicitacaoID, DataHora, Mensagem, Concluido)
            VALUES (%s, %s, %s, %s, 0)
            """,
            (usuario_id, solicitacao_id, data_hora, mensagem),
        )
        conn.commit()

        return jsonify({
            "success": True,
            "mensagem": "Lembrete registrado com sucesso!",
            "LembreteID": cursor.lastrowid,
            "DataHora": data_hora
        })
    except Exception as e:
        conn.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        cursor.close()
        conn.close()

# ======================================================
# 🔹 Listar lembretes ativos — mantém alarme até desativar
# ======================================================
@bp.route("/ativos", methods=["GET"], endpoint="ativos")
@login_required
def listar_lembretes_ativos():
    usuario_id = _get_usuario_id()
    if not usuario_id:
        return jsonify({"success": True, "lembretes": []})

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        # ⚙️ Mantém lembretes ativos mesmo se DataHora já passou
        cursor.execute("""
            SELECT
                LembreteID,
                SolicitacaoID,
                DataHora,
                Mensagem,
                UNIX_TIMESTAMP(DataHora) AS ts
            FROM lembretes_autorizacao
            WHERE UsuarioID = %s
              AND (Concluido = 0 OR Concluido IS NULL)
            ORDER BY DataHora ASC
        """, (usuario_id,))
        lembretes = cursor.fetchall()
        return jsonify({"success": True, "lembretes": lembretes})
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        cursor.close()
        conn.close()

# ======================================================
# 🔹 Finalizar (desativar) ou reagendar lembrete
# ======================================================
@bp.route("/finalizar", methods=["POST"], endpoint="finalizar")
@login_required
def finalizar_lembrete():
    usuario_id = _get_usuario_id()
    lembrete_id = request.form.get("LembreteID")
    nova_data = request.form.get("NovaDataHora")

    if not usuario_id:
        return jsonify({"error": "Usuário não autenticado."}), 401

    if not lembrete_id:
        return jsonify({"error": "LembreteID não informado."}), 400

    if nova_data:
        nova_data = nova_data.strip().replace("T", " ")
        # Aceita tanto formato com espaço quanto com T
        if "T" in nova_data:
            nova_data = nova_data.replace("T", " ")
        if len(nova_data) == 16:
            nova_data += ":00"

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        # Verifica se o lembrete pertence ao usuário logado
        cursor.execute("""
            SELECT UsuarioID FROM lembretes_autorizacao 
            WHERE LembreteID = %s
        """, (lembrete_id,))
        lembrete = cursor.fetchone()
        
        if not lembrete:
            return jsonify({"error": "Lembrete não encontrado."}), 404
        
        if lembrete["UsuarioID"] != usuario_id:
            return jsonify({"error": "Você não tem permissão para modificar este lembrete."}), 403

        cursor = conn.cursor()  # Volta para cursor normal para UPDATE
        if nova_data:
            # Reagendar — mantém ativo
            cursor.execute("""
                UPDATE lembretes_autorizacao
                SET DataHora = %s, Concluido = 0
                WHERE LembreteID = %s AND UsuarioID = %s
            """, (nova_data, lembrete_id, usuario_id))
            msg = "Lembrete reagendado com sucesso!"
        else:
            # Desativar — para de tocar
            cursor.execute("""
                UPDATE lembretes_autorizacao
                SET Concluido = 1
                WHERE LembreteID = %s AND UsuarioID = %s
            """, (lembrete_id, usuario_id))
            msg = "Lembrete desativado com sucesso!"

        conn.commit()
        return jsonify({"success": True, "mensagem": msg})
    except Exception as e:
        conn.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        cursor.close()
        conn.close()

# ======================================================
# 🔹 (Debug opcional)
# ======================================================
@bp.route("/debug", methods=["GET"], endpoint="debug")
@login_required
def debug_lembretes():
    usuario_id = _get_usuario_id()
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT
                LembreteID, UsuarioID, SolicitacaoID, DataHora, Mensagem,
                Concluido,
                UNIX_TIMESTAMP(DataHora) AS ts,
                UNIX_TIMESTAMP() AS now_ts
            FROM lembretes_autorizacao
            WHERE UsuarioID = %s
            ORDER BY LembreteID DESC
            LIMIT 20
        """, (usuario_id,))
        rows = cursor.fetchall()
        return jsonify({"usuario_id": usuario_id, "rows": rows})
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        cursor.close()
        conn.close()
