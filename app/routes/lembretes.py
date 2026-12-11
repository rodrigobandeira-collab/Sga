import re
from urllib.parse import urlencode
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


# ======================================================
# 🔹 Lembretes VENCIDOS + para onde ir (alerta ao entrar no sistema)
# ======================================================
# Telas que mostram cards de solicitação, na ordem de preferência, com a rota
# de cada uma. A escolha é pela etapa atual da solicitação: `status_etapas_tela`
# diz quais etapas cada tela exibe, e é a mesma tabela que monta as abas — então
# o alerta leva para a aba onde o card REALMENTE está, e não para um palpite.
TELAS_CARD = [
    ("autorizacao_orientador", "/autorizacao_orientador"),
    ("autorizacao", "/autorizacao"),
    ("autorizacao_sus_orientador", "/autorizacao_sus_orientador"),
    ("autorizacao_sus", "/autorizacao_sus"),
]


SUS = (129, 130, 131, 132)


def _destino_exame(cursor, chave):
    """Lembrete de pedido de exame (chave EX + inicial do tipo + PedidoID,
    p.ex. EXIAV261111134222266): leva à fila de exames, na etapa do pedido e
    já filtrada por ele. Devolve (url, status_id, tela, paciente)."""
    cursor.execute("""SELECT TipoExame, PedidoID, MAX(StatusID) AS StatusID,
                             MAX(PacienteNome) AS PacienteNome
                        FROM solicitacoes_exames
                       WHERE CONCAT('EX', UPPER(LEFT(TipoExame, 1)), PedidoID) = %s
                       GROUP BY TipoExame, PedidoID LIMIT 1""", (chave,))
    p = cursor.fetchone()
    if not p:
        return None, None, None, None
    status_id = p["StatusID"]
    cursor.execute("SELECT Tela FROM status_etapas_tela WHERE StatusID = %s", (status_id,))
    telas = {r["Tela"] for r in cursor.fetchall()}
    rota = "/exames" if "exames" in telas or "exames_agendamento" not in telas else "/exames/agendamento"
    q = urlencode({"status": status_id, "tipo": p["TipoExame"], "busca": p["PedidoID"],
                   "foco": p["PedidoID"]})
    return f"{rota}?{q}", status_id, rota.strip("/"), p["PacienteNome"]


def _destino_do_card(cursor, solicitacao_id):
    """(url, status_id, tela) de onde o card está agora.

    O alerta levava à tela pela etapa, mas errava o lugar em três casos:
      - lembrete de PEDIDO DE EXAME (todos os vencidos hoje) não existe em
        `autorizacao`: saía sem link nenhum (href="#");
      - Autorização e Orientador viraram o Fluxo de Autorização, e o link ia
        para as telas antigas;
      - sem a busca, o card só aparecia se estivesse na primeira página da
        aba (a lista carrega aos poucos) — o destaque não achava nada.
    Agora vai à tela certa, na etapa atual, já filtrada pelo número da guia.
    """
    sid = str(solicitacao_id or "").strip()
    if re.fullmatch(r"EX[A-Z].+", sid.upper()):
        url, status_id, tela, _pac = _destino_exame(cursor, sid)
        return url, status_id, tela

    cursor.execute("SELECT StatusID FROM autorizacao WHERE SolicitacaoID = %s", (sid,))
    linha = cursor.fetchone()
    status_id = linha.get("StatusID") if linha else None
    if not status_id:
        # Solicitação Recebida ainda não tem linha em `autorizacao`: a etapa
        # mora só no histórico.
        cursor.execute("""SELECT StatusID FROM autorizacaostatushistorico
                           WHERE SolicitacaoID = %s
                           ORDER BY StatusHistoricoID DESC LIMIT 1""", (sid,))
        h = cursor.fetchone()
        status_id = h.get("StatusID") if h else None
    if not status_id:
        return None, None, None

    cursor.execute("""SELECT MAX(ConvenioCod) AS Conv,
                             GROUP_CONCAT(DISTINCT ProcedimentoID) AS Procs
                        FROM solicitacoes WHERE SolicitacaoID = %s""", (sid,))
    info = cursor.fetchone() or {}
    foco = urlencode({"status_id": status_id, "busca": sid, "foco": sid})

    # Quimio ocular: o card vive na tela da Quimio.
    try:
        from app.utils import quimio
        codigos = set(quimio.codigos_catalogo(cursor))
        if any(p.strip() in codigos for p in (info.get("Procs") or "").split(",")):
            return f"/quimio?{urlencode({'etapa': status_id, 'foco': sid})}", status_id, "quimio"
    except Exception as e:
        print(f"[LEMBRETES] quimio: {e}")

    cursor.execute("SELECT Tela FROM status_etapas_tela WHERE StatusID = %s", (status_id,))
    telas = {r["Tela"] for r in cursor.fetchall()}
    if info.get("Conv") in SUS:
        for nome in ("autorizacao_sus_orientador", "autorizacao_sus"):
            if nome in telas:
                return f"/{nome}?{foco}", status_id, nome
    return f"/fluxo_autorizacao?{foco}", status_id, "fluxo_autorizacao"


@bp.route("/pendentes", methods=["GET"], endpoint="pendentes")
@login_required
def lembretes_pendentes():
    """Lembretes do usuário cuja hora já chegou, com o caminho até o card.

    É o que o alerta de entrada no sistema consome. Só os vencidos: lembrete
    marcado para amanhã não tem por que incomodar hoje.
    """
    usuario_id = _get_usuario_id()
    if not usuario_id:
        return jsonify({"success": True, "lembretes": []})

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT l.LembreteID, l.SolicitacaoID, l.Mensagem, l.DataHora,
                   UNIX_TIMESTAMP(l.DataHora) AS ts,
                   (SELECT MAX(s.PacienteNome) FROM solicitacoes s
                     WHERE s.SolicitacaoID = l.SolicitacaoID) AS PacienteNome
              FROM lembretes_autorizacao l
             WHERE l.UsuarioID = %s
               AND (l.Concluido = 0 OR l.Concluido IS NULL)
               AND l.DataHora <= NOW()
             ORDER BY l.DataHora ASC
             LIMIT 50
        """, (usuario_id,))
        lembretes = cursor.fetchall()

        for l in lembretes:
            # Data formatada em Python: DATE_FORMAT com %% no meio de uma query
            # parametrizada sai literal ("%d/%m/%Y" virava texto na tela).
            quando = l.pop("DataHora", None)
            l["Quando"] = quando.strftime("%d/%m/%Y %H:%M") if quando else ""
            url, status_id, tela = _destino_do_card(cursor, l["SolicitacaoID"])
            if not l.get("PacienteNome") and str(l["SolicitacaoID"]).upper().startswith("EX"):
                l["PacienteNome"] = _destino_exame(cursor, l["SolicitacaoID"])[3]
            l["url"] = url
            l["StatusID"] = status_id
            l["Tela"] = tela
        return jsonify({"success": True, "lembretes": lembretes})
    except Exception as e:
        print(f"[LEMBRETES] pendentes: {e}")
        return jsonify({"success": True, "lembretes": []})
    finally:
        cursor.close()
        conn.close()
