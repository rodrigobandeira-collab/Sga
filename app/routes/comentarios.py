"""
Blueprint de comentários
"""
from datetime import datetime

from flask import Blueprint, render_template, request, jsonify, session, abort
from app.utils.decorators import login_required
from app.utils.database import get_mysql_connection
from app.utils import modo_medico

bp = Blueprint('comentarios', __name__)


# -------------------------
# Modal de comentários
# -------------------------
# Teto do texto do comentário. A coluna aceita mais, mas um comentário de
# etapa é recado curto entre a equipe — e o contador na tela precisa de um limite.
LIMITE_COMENTARIO = 500


def ancora(valor):
    """Decide onde o comentário se amarra, a partir do id recebido.

    Cirurgias comentam uma ETAPA (StatusHistoricoID, numérico); exames comentam
    o PEDIDO (chave EXI3097, alfanumérica), porque não existem em solicitacoes e
    por isso não têm linha em autorizacaostatushistorico.

    Devolve ("etapa", int) ou ("pedido", str). Uma função só para as cinco
    rotas: duas leituras diferentes do mesmo parâmetro divergiriam na primeira
    manutenção.
    """
    texto = str(valor or "").strip()
    if texto.isdigit():
        return "etapa", int(texto)
    return "pedido", texto


def _alheio_ao_medico(tipo, chave):
    """Modo médico: a âncora do comentário é de solicitação/pedido de outro médico?

    Recebe o par de ancora(). Para usuário comum é sempre False.
    """
    if tipo == "etapa":
        return modo_medico.etapa_alheia(chave)
    return modo_medico.pedido_exame_alheio(str(chave).upper())


def _quando(data):
    """Data em referência ao agora: 'hoje, 09:41', 'ontem, 16:07', '03/09, 14:20'.

    Ler "hoje" é mais rápido do que conferir se a data completa é a de hoje, e é
    assim que a equipe fala sobre os recados.
    """
    if not data:
        return ""
    agora = datetime.now()
    dias = (agora.date() - data.date()).days
    if dias == 0:
        return f"hoje, {data:%H:%M}"
    if dias == 1:
        return f"ontem, {data:%H:%M}"
    if dias < 7:
        return f"{dias} dias atrás, {data:%H:%M}"
    if data.year == agora.year:
        return f"{data:%d/%m}, {data:%H:%M}"
    return f"{data:%d/%m/%Y}, {data:%H:%M}"


def _iniciais(nome):
    """Duas letras para o avatar: primeiro e último nome."""
    partes = [p for p in (nome or "").split() if p]
    if not partes:
        return "?"
    if len(partes) == 1:
        return partes[0][:2].upper()
    return (partes[0][0] + partes[-1][0]).upper()


def _cor_avatar(nome):
    """Cor estável por pessoa — o mesmo nome recebe sempre a mesma cor.

    A paleta evita verde e vermelho, reservados a estado no resto do sistema.
    """
    paleta = ["#2a75ba", "#6b4fa8", "#0f7b8a", "#8a5a2b", "#495a7d", "#7a3f6d"]
    if not nome:
        return paleta[0]
    return paleta[sum(ord(ch) for ch in nome) % len(paleta)]


@bp.route("/comentarios/<string:referencia>", methods=["GET"])
@login_required
def comentarios(referencia):
    tipo, chave = ancora(referencia)
    if _alheio_ao_medico(tipo, chave):
        abort(404)
    db = get_mysql_connection()
    cursor = db.cursor(dictionary=True)

    if tipo == "etapa":
        cursor.execute("""
            SELECT c.ComentarioID, c.ComentarioTexto, c.DataRegistro, c.UsuarioID,
                   u.Nome AS UsuarioNome, a.SolicitacaoID
            FROM autorizacaostatushistorico a
            INNER JOIN statuscomentario c ON c.StatusHistoricoID = a.StatusHistoricoID
            LEFT JOIN usuarios u ON u.UsuarioID = c.UsuarioID
            WHERE a.StatusHistoricoID = %s
              AND c.ComentarioTexto IS NOT NULL AND TRIM(c.ComentarioTexto) != ''
            ORDER BY c.DataRegistro DESC
        """, (chave,))
        comentarios = cursor.fetchall()

        # A solicitação sai do próprio histórico, e não do primeiro comentário:
        # sem isto, uma etapa ainda sem comentário abria o modal sem identificar
        # o paciente nem alimentar o botão "Ver histórico".
        cursor.execute("""
            SELECT a.SolicitacaoID, s.PacienteNome
              FROM autorizacaostatushistorico a
              LEFT JOIN solicitacoes s ON s.SolicitacaoID = a.SolicitacaoID
             WHERE a.StatusHistoricoID = %s LIMIT 1
        """, (chave,))
    else:
        cursor.execute("""
            SELECT c.ComentarioID, c.ComentarioTexto, c.DataRegistro, c.UsuarioID,
                   u.Nome AS UsuarioNome, c.PedidoChave AS SolicitacaoID
            FROM statuscomentario c
            LEFT JOIN usuarios u ON u.UsuarioID = c.UsuarioID
            WHERE c.PedidoChave = %s
              AND c.ComentarioTexto IS NOT NULL AND TRIM(c.ComentarioTexto) != ''
            ORDER BY c.DataRegistro DESC
        """, (chave,))
        comentarios = cursor.fetchall()

        # O paciente vem do pedido. A chave é EX + inicial do tipo + PedidoID.
        cursor.execute("""
            SELECT %s AS SolicitacaoID, MIN(se.PacienteNome) AS PacienteNome
              FROM solicitacoes_exames se
             WHERE CONCAT('EX', UPPER(LEFT(se.TipoExame, 1)), se.PedidoID) = %s
        """, (chave, chave))

    ctx = cursor.fetchone() or {}
    solicitacao_id = ctx.get("SolicitacaoID")
    paciente_nome = ctx.get("PacienteNome")

    # Apresentação calculada aqui: o Jinja não deve fazer conta de data nem
    # montar iniciais.
    for c in comentarios:
        c["QuandoFmt"] = _quando(c.get("DataRegistro"))
        c["Iniciais"] = _iniciais(c.get("UsuarioNome"))
        c["CorAvatar"] = _cor_avatar(c.get("UsuarioNome"))

    cursor.close()
    db.close()

    return render_template("modal_comentarios.html",
                           comentarios=comentarios,
                           status_historico_id=referencia,
                           solicitacao_id=solicitacao_id,
                           paciente_nome=paciente_nome,
                           # Exames não têm linha do tempo de etapas com
                           # comentário por etapa: o botão "Ver histórico" some.
                           tem_historico=(tipo == "etapa"),
                           limite_caracteres=LIMITE_COMENTARIO,
                           usuario_id=session.get("usuario_id"))


# -------------------------
# 💬 Salvar comentário (com auditoria automática)
# -------------------------
@bp.route("/comentarios/salvar", methods=["POST"])
@login_required
def salvar_comentario():
    usuario_id = session.get("usuario_id")
    comentario_texto = request.form.get("comentario_texto")
    status_historico_id = request.form.get("status_historico_id")

    if not status_historico_id or not comentario_texto:
        return jsonify({"error": "Campos obrigatórios não preenchidos"}), 400

    # A gaveta do Histórico comenta daqui: no modo médico, só nas solicitações
    # do próprio médico — o id vem do formulário e pode ser trocado à mão.
    if _alheio_ao_medico(*ancora(status_historico_id)):
        return jsonify({"error": "Solicitação não encontrada"}), 404

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        # ====================================================
        # 🧩 Define o usuário logado (para os triggers de auditoria)
        # ====================================================
        cursor.execute("SET @usuario_id = %s", (usuario_id,))
        print(f"👤 Variável @usuario_id definida como {usuario_id} (salvar_comentario)")

        # ====================================================
        # 💬 Insere o comentário (gera log via trigger automático)
        # ====================================================
        tipo, chave = ancora(status_historico_id)
        if tipo == "etapa":
            cursor.execute("""
                INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro)
                VALUES (%s, %s, %s, NOW())
            """, (chave, usuario_id, comentario_texto))
        else:
            cursor.execute("""
                INSERT INTO statuscomentario (PedidoChave, UsuarioID, ComentarioTexto, DataRegistro)
                VALUES (%s, %s, %s, NOW())
            """, (chave, usuario_id, comentario_texto))
        conn.commit()

        # ====================================================
        # 🔹 Auditoria contextual — registro extra
        # ====================================================
        if tipo == "etapa":
            cursor.execute("""
                INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                SELECT h.SolicitacaoID, %s, 'Comentario', 'INSERT',
                       CONCAT('Comentário manual adicionado: ', LEFT(%s, 250), ' em ', NOW()), 'SGC'
                FROM autorizacaostatushistorico h
                WHERE h.StatusHistoricoID = %s
            """, (usuario_id, comentario_texto, chave))
        else:
            # auditoria não tem FK: a chave do pedido cabe na mesma coluna que
            # guarda o SolicitacaoID das cirurgias.
            cursor.execute("""
                INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                VALUES (%s, %s, 'Comentario', 'INSERT',
                        CONCAT('Comentário adicionado: ', LEFT(%s, 250)), 'SGC')
            """, (chave, usuario_id, comentario_texto))
        conn.commit()

        print("🧾 Auditoria de comentário registrada com sucesso.")
        return jsonify({"success": True})

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao salvar comentário:", e)
        return jsonify({"error": str(e)}), 500

    finally:
        cursor.close()
        conn.close()


# -------------------------
# ✏️ Editar comentário (somente do autor)
# -------------------------
@bp.route("/comentarios/editar", methods=["POST"])
@login_required
def editar_comentario():
    usuario_id = session.get("usuario_id")
    comentario_id = request.form.get("comentario_id")
    comentario_texto = (request.form.get("comentario_texto") or "").strip()

    if not comentario_id or not comentario_texto:
        return jsonify({"error": "Campos obrigatórios não preenchidos"}), 400

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("SET @usuario_id = %s", (usuario_id,))

        cursor.execute("""
            SELECT c.UsuarioID, c.StatusHistoricoID, c.ComentarioTexto,
                   COALESCE(h.SolicitacaoID, c.PedidoChave) AS SolicitacaoID
            FROM statuscomentario c
            -- LEFT, e não INNER: comentário de pedido de exame não tem linha em
            -- autorizacaostatushistorico, e o JOIN fechado o tornava invisível
            -- para editar e excluir.
            LEFT JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = c.StatusHistoricoID
            WHERE c.ComentarioID = %s
        """, (comentario_id,))
        row = cursor.fetchone()

        if not row:
            return jsonify({"error": "Comentário não encontrado"}), 404
        if row["UsuarioID"] != usuario_id:
            return jsonify({"error": "Você só pode editar seus próprios comentários"}), 403

        cursor.execute("""
            UPDATE statuscomentario
            SET ComentarioTexto = %s
            WHERE ComentarioID = %s
        """, (comentario_texto, comentario_id))
        conn.commit()

        cursor.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Comentario', 'UPDATE',
                    CONCAT('Comentário editado. Antes: ', LEFT(%s, 250),
                           ' | Depois: ', LEFT(%s, 250)),
                    'SGC')
        """, (row["SolicitacaoID"], usuario_id, row["ComentarioTexto"], comentario_texto))
        conn.commit()

        return jsonify({"success": True})

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao editar comentário:", e)
        return jsonify({"error": str(e)}), 500

    finally:
        cursor.close()
        conn.close()


# -------------------------
# 🗑️ Excluir comentário (somente do autor)
# -------------------------
@bp.route("/comentarios/excluir", methods=["POST"])
@login_required
def excluir_comentario():
    usuario_id = session.get("usuario_id")
    comentario_id = request.form.get("comentario_id")

    if not comentario_id:
        return jsonify({"error": "Comentário inválido"}), 400

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("SET @usuario_id = %s", (usuario_id,))

        cursor.execute("""
            SELECT c.UsuarioID, c.StatusHistoricoID, c.ComentarioTexto,
                   COALESCE(h.SolicitacaoID, c.PedidoChave) AS SolicitacaoID
            FROM statuscomentario c
            -- LEFT, e não INNER: comentário de pedido de exame não tem linha em
            -- autorizacaostatushistorico, e o JOIN fechado o tornava invisível
            -- para editar e excluir.
            LEFT JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = c.StatusHistoricoID
            WHERE c.ComentarioID = %s
        """, (comentario_id,))
        row = cursor.fetchone()

        if not row:
            return jsonify({"error": "Comentário não encontrado"}), 404
        if row["UsuarioID"] != usuario_id:
            return jsonify({"error": "Você só pode excluir seus próprios comentários"}), 403

        cursor.execute("DELETE FROM statuscomentario WHERE ComentarioID = %s", (comentario_id,))
        conn.commit()

        cursor.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Comentario', 'DELETE',
                    CONCAT('Comentário excluído: ', LEFT(%s, 250)),
                    'SGC')
        """, (row["SolicitacaoID"], usuario_id, row["ComentarioTexto"]))
        conn.commit()

        return jsonify({"success": True})

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao excluir comentário:", e)
        return jsonify({"error": str(e)}), 500

    finally:
        cursor.close()
        conn.close()


# -------------------------
# Histórico completo de comentários por solicitação
# -------------------------
@bp.route("/comentarios/historico/<string:solicitacao_id>")
@login_required     # dados de paciente: sem isto a rota respondia sem login
def historico_completo(solicitacao_id):
    if modo_medico.solicitacao_alheia(solicitacao_id):
        abort(404)
    db = get_mysql_connection()
    cursor = db.cursor(dictionary=True)

    query = """
        SELECT a.StatusHistoricoID, sa.StatusNome,
               s.ComentarioID, s.ComentarioTexto, s.DataRegistro, s.UsuarioID, u.Nome AS UsuarioNome
        FROM autorizacaostatushistorico a
        JOIN statusautorizacao sa ON sa.StatusID = a.StatusID
        LEFT JOIN statuscomentario s ON s.StatusHistoricoID = a.StatusHistoricoID
        LEFT JOIN usuarios u ON u.UsuarioID = s.UsuarioID
        WHERE a.SolicitacaoID = %s
        ORDER BY a.DataRegistro ASC, s.DataRegistro ASC
    """
    cursor.execute(query, (solicitacao_id,))
    rows = cursor.fetchall()
    cursor.close()
    db.close()

    # Agrupar por StatusHistoricoID
    historico = {}
    for r in rows:
        sh_id = r["StatusHistoricoID"]
        if sh_id not in historico:
            historico[sh_id] = {
                "StatusNome": r["StatusNome"],
                "Comentarios": []
            }
        if r["ComentarioTexto"]:
            nome = r["UsuarioNome"] or "Sistema"
            historico[sh_id]["Comentarios"].append({
                "UsuarioNome": nome,
                "ComentarioID": r["ComentarioID"],
                "UsuarioID": r["UsuarioID"],
                "DataRegistro": r["DataRegistro"],
                "ComentarioTexto": r["ComentarioTexto"],
                # Mesma apresentação do modal da etapa, para as duas telas não
                # mostrarem o mesmo comentário de jeitos diferentes.
                "QuandoFmt": _quando(r["DataRegistro"]),
                "Iniciais": _iniciais(nome),
                "CorAvatar": _cor_avatar(nome),
            })

    historico_list = list(historico.values())
    total_comentarios = sum(len(h["Comentarios"]) for h in historico_list)
    # Etapas sem comentário nenhum não viram bloco: o histórico é de recados,
    # e uma sequência de "nenhum comentário neste status" só empurra para baixo
    # o que interessa.
    historico_list = [h for h in historico_list if h["Comentarios"]]

    return render_template(
        "modal_historico_items.html",
        historico=historico_list,
        total_comentarios=total_comentarios,
        solicitacao_id=solicitacao_id,
        usuario_id=session.get("usuario_id")
    )
