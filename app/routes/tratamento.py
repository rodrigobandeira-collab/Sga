# ======================================================
# 🔹 Módulo de Tratamento de Autorizações (Blueprint)
# ======================================================

from flask import Blueprint, request, jsonify, session
from app.utils.database import get_mysql_connection
from datetime import datetime
import json
from app.utils.decorators import login_required

bp = Blueprint("tratamento", __name__)

# ======================================================
# 🔹 Função: Registrar Tratamento
# ======================================================
def registrar_tratamento(autorizacao_id, usuario_id, usuario_nome, mensagem, status_id):
    """
    Insere um novo tratamento na tabela tratamentoautorizacoes.
    """
    try:
        conn = get_mysql_connection()
        cur = conn.cursor()

        cur.execute(
            """
            INSERT INTO tratamentoautorizacoes
            (AutorizacaoID, UsuarioID, UsuarioNome, Mensagem, StatusID, DataTratamento)
            VALUES (%s, %s, %s, %s, %s, NOW())
            """,
            (autorizacao_id, usuario_id, usuario_nome, mensagem, status_id)
        )

        conn.commit()
        print(f"[COMENTARIO] Tratamento registrado para Autorização {autorizacao_id} por {usuario_nome}")
    except Exception as e:
        print(f"[ERRO] Erro ao registrar tratamento: {e}")
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass


# ======================================================
# 🔹 Rota — Registrar Tratamento (via POST)
# ======================================================
@bp.route("/autorizacoes/tratar", methods=["POST"])
@login_required
def tratar_autorizacao():
    """
    Rota chamada pelo front-end para registrar um tratamento de autorização.
    """
    try:
        data = request.get_json()
        autorizacao_id = data.get("autorizacao_id")
        mensagem = (data.get("mensagem") or "").strip()
        status_id = data.get("status_id")

        usuario_id = (
            session.get("usuario_id")
            or session.get("UsuarioID")
            or (session.get("user") or {}).get("UsuarioID")
        )

        usuario_nome = (
            session.get("UsuarioNome")
            or (session.get("user") or {}).get("Nome")
            or "Usuário Desconhecido"
        )

        if not autorizacao_id or not mensagem:
            return jsonify({"status": "erro", "msg": "Dados incompletos."}), 400

        registrar_tratamento(autorizacao_id, usuario_id, usuario_nome, mensagem, status_id)
        return jsonify({"status": "ok", "msg": "Tratamento registrado com sucesso."})

    except Exception as e:
        print(f"[ERRO] Erro na rota /autorizacoes/tratar: {e}")
        return jsonify({"status": "erro", "msg": str(e)}), 500


# ======================================================
# 🔹 Rota — Listar Tratamentos por Autorização
# ======================================================
@bp.route("/tratamentos/<int:autorizacao_id>")
@login_required
def listar_tratamentos(autorizacao_id):
    """
    Retorna o histórico de tratamentos para uma autorização.
    """
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)

        cur.execute(
            """
            SELECT 
                t.TratamentoID,
                t.AutorizacaoID,
                t.UsuarioID,
                t.UsuarioNome,
                t.Mensagem,
                t.StatusID,
                t.DataTratamento
            FROM tratamentoautorizacoes t
            WHERE t.AutorizacaoID = %s
            ORDER BY t.DataTratamento DESC
            """,
            (autorizacao_id,)
        )

        dados = cur.fetchall()

        for r in dados:
            if isinstance(r.get("DataTratamento"), datetime):
                r["DataTratamento"] = r["DataTratamento"].strftime("%Y-%m-%d %H:%M:%S")

        return jsonify({"status": "ok", "tratamentos": dados})
    except Exception as e:
        print(f"[ERRO] Erro ao listar tratamentos: {e}")
        return jsonify({"status": "erro", "msg": str(e)}), 500
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass


# ======================================================
# 🔹 Rota — Salvar Configuração de Tratamento
# ======================================================
@bp.route("/config_tratamento", methods=["POST"])
@login_required
def salvar_config_tratamento():
    """
    Salva a configuração personalizada de tratamento para o usuário logado.
    """
    try:
        data = request.get_json()
        dias_limite = data.get("dias_limite", 2)
        tempos_por_status = data.get("tempos_por_status", {})

        usuario_id = (
            session.get("usuario_id")
            or session.get("UsuarioID")
            or (session.get("user") or {}).get("UsuarioID")
        )

        usuario_nome = (
            session.get("UsuarioNome")
            or (session.get("user") or {}).get("Nome")
            or "Usuário Desconhecido"
        )

        conn = get_mysql_connection()
        cur = conn.cursor()

        # Remove configs antigas
        cur.execute("DELETE FROM config_tratamento WHERE UsuarioID = %s", (usuario_id,))
        cur.execute(
            """
            INSERT INTO config_tratamento (UsuarioID, UsuarioNome, DiasPadrao, DataConfig)
            VALUES (%s, %s, %s, NOW())
            """,
            (usuario_id, usuario_nome, dias_limite)
        )

        for status_id, dias in tempos_por_status.items():
            cur.execute(
                """
                INSERT INTO config_tratamento_status (UsuarioID, StatusID, DiasLimite)
                VALUES (%s, %s, %s)
                """,
                (usuario_id, status_id, dias)
            )

        conn.commit()
        print(f"[CONFIG] Configuração de tratamento salva por {usuario_nome}")
        return jsonify({"status": "ok", "msg": "Configuração salva com sucesso."})
    except Exception as e:
        print(f"[ERRO] Erro ao salvar configuração de tratamento: {e}")
        return jsonify({"status": "erro", "msg": str(e)}), 500
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass


# ======================================================
# 🔹 Rota — Consultar Configuração Atual do Usuário
# ======================================================
@bp.route("/config_tratamento", methods=["GET"])
@login_required
def obter_config_tratamento():
    """
    Retorna as configurações atuais do modo de tratamento do usuário logado.
    """
    try:
        usuario_id = (
            session.get("usuario_id")
            or session.get("UsuarioID")
            or (session.get("user") or {}).get("UsuarioID")
        )

        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)

        # Config geral
        cur.execute(
            "SELECT DiasPadrao, DataConfig FROM config_tratamento WHERE UsuarioID = %s",
            (usuario_id,)
        )
        config_geral = cur.fetchone() or {"DiasPadrao": 2, "DataConfig": None}

        # Config específica por status
        cur.execute(
            """
            SELECT cts.StatusID, s.StatusNome, cts.DiasLimite
            FROM config_tratamento_status cts
            JOIN statusautorizacao s ON s.StatusID = cts.StatusID
            WHERE cts.UsuarioID = %s
            """,
            (usuario_id,)
        )
        config_status = cur.fetchall()

        return jsonify({
            "status": "ok",
            "config_geral": config_geral,
            "config_status": config_status
        })
    except Exception as e:
        print(f"[ERRO] Erro ao obter configuração de tratamento: {e}")
        return jsonify({"status": "erro", "msg": str(e)}), 500
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass


# ======================================================
# 🔹 Rota — Obter Último Tratamento
# ======================================================
@bp.route("/tratamentos/ultimo/<int:autorizacao_id>")
@login_required
def obter_ultimo_tratamento(autorizacao_id):
    """Retorna o último tratamento registrado para uma autorização."""
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)

        cur.execute("""
            SELECT Mensagem, DataTratamento, UsuarioNome
            FROM tratamentoautorizacoes
            WHERE AutorizacaoID = %s
            ORDER BY DataTratamento DESC
            LIMIT 1
        """, (autorizacao_id,))
        dado = cur.fetchone()

        if not dado:
            return jsonify({"status": "vazio", "mensagem": "", "data": None})

        dado["DataTratamento"] = dado["DataTratamento"].strftime("%Y-%m-%d %H:%M:%S")
        return jsonify({"status": "ok", "tratamento": dado})
    except Exception as e:
        print(f"[ERRO] Erro ao obter último tratamento: {e}")
        return jsonify({"status": "erro", "msg": str(e)}), 500
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass


# ======================================================
# 🔹 Rota — Pendentes e Tratados
# ======================================================
@bp.route("/autorizacoes/pendentes_tratamento")
@login_required
def listar_autorizacoes_pendentes():
    """
    Retorna autorizações que precisam de tratamento
    (sem tratamento ou com último tratamento fora do período configurado)
    """
    try:
        usuario_id = session.get("UsuarioID")
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)

        # Config padrão
        cur.execute("SELECT DiasPadrao FROM config_tratamento WHERE UsuarioID=%s", (usuario_id,))
        conf = cur.fetchone()
        dias_limite = conf["DiasPadrao"] if conf else 2

        # Config por status
        cur.execute("""
            SELECT StatusID, DiasLimite
            FROM config_tratamento_status
            WHERE UsuarioID=%s
        """, (usuario_id,))
        config_status = {str(r["StatusID"]): r["DiasLimite"] for r in cur.fetchall()}

        # Autorizações e último tratamento
        cur.execute("""
            SELECT 
                a.AutorizacaoID,
                a.SolicitacaoID,
                a.StatusID,
                s.StatusNome,
                p.PacienteNome,
                MAX(t.DataTratamento) AS UltimoTratamento
            FROM autorizacao a
            JOIN solicitacoes p ON p.SolicitacaoID = a.SolicitacaoID
            JOIN statusautorizacao s ON s.StatusID = a.StatusID
            LEFT JOIN tratamentoautorizacoes t ON t.AutorizacaoID = a.AutorizacaoID
            GROUP BY a.AutorizacaoID
        """)
        registros = cur.fetchall()

        pendentes, tratados = [], []
        for r in registros:
            limite = config_status.get(str(r["StatusID"]), dias_limite)
            if not r["UltimoTratamento"]:
                pendentes.append(r)
            else:
                diff = (datetime.now() - r["UltimoTratamento"]).days
                if diff >= limite:
                    pendentes.append(r)
                else:
                    tratados.append(r)

        return jsonify({"pendentes": pendentes, "tratados": tratados})
    except Exception as e:
        print(f"[ERRO] Erro ao listar pendentes: {e}")
        return jsonify({"status": "erro", "msg": str(e)}), 500
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass


# ======================================================
# 🔹 Rota — Histórico de Tratamento (chat)
# ======================================================
@bp.route("/tratamentos/historico/<int:autorizacao_id>")
@login_required
def listar_historico_tratamento(autorizacao_id):
    """Retorna o histórico completo de tratamentos da autorização."""
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT UsuarioNome, Mensagem, DataTratamento
            FROM tratamentoautorizacoes
            WHERE AutorizacaoID = %s
            ORDER BY DataTratamento DESC
        """, (autorizacao_id,))
        dados = cur.fetchall()
        for d in dados:
            d["DataTratamento"] = d["DataTratamento"].strftime("%d/%m/%Y %H:%M")
        return jsonify({"status": "ok", "historico": dados})
    except Exception as e:
        print(f"[ERRO] Erro ao listar histórico de tratamento: {e}")
        return jsonify({"status": "erro", "msg": str(e)}), 500
    finally:
        try:
            cur.close()
            conn.close()
        except Exception:
            pass
