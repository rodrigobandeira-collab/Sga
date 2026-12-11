# ======================================================
# 🔹 Blueprint de Pendências de Autorização
# ======================================================
from flask import Blueprint, request, jsonify, session
from flask_login import login_required, current_user
from app.utils.database import get_mysql_connection
import datetime # ⬅️ IMPORTANTE: Adicionado para usar datetime.now()
import re

bp = Blueprint('pendencia', __name__, url_prefix='/pendencia')


# ======================================================
# 🔹 Função auxiliar: registrar auditoria (MANTIDA)
# ======================================================
def registrar_auditoria(solicitacao_id, usuario_id, modulo, acao, descricao):
    try:
        conn = get_mysql_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, %s, %s, %s, 'SGC')
        """, (solicitacao_id, usuario_id, modulo, acao, descricao))
        conn.commit()
        cur.close()
        conn.close()
        print(f"🧾 Auditoria registrada: {descricao}")
    except Exception as e:
        print(f"[AVISO] Falha ao registrar auditoria: {e}")


# ======================================================
# 🔹 Função auxiliar: mover_status interno (MANTIDA)
# ======================================================
def _coluna_ancora(referencia):
    """Coluna onde a pendência se amarra, conforme a origem do registro.

    Cirurgias usam SolicitacaoID; pedidos de exame usam PedidoChave, porque não
    existem em `solicitacoes` e a FK recusaria o insert. A mesma decisão dos
    comentários.

    Aqui não dá para usar comentarios.ancora ("só dígitos = etapa"): lá a
    cirurgia chega como StatusHistoricoID, numérico; aqui chega o SolicitacaoID
    (M97835, Q00034, E00027…), que também tem letra. Com a regra dos
    comentários toda pendência de cirurgia ia para o caminho de exame: gravava
    em PedidoChave e não mudava a etapa (resolver "não fazia nada").
    A chave de pedido de exame é EX + inicial do tipo + PedidoID (EXI3097).
    """
    ref = str(referencia or "").strip()
    if re.fullmatch(r"EX[A-Z]\d+", ref.upper()):
        return "PedidoChave", ref, "pedido"
    return "SolicitacaoID", ref, "etapa"


def _mover_status_exame(chave, novo_status, usuario_nome="Sistema"):
    """Move um PEDIDO DE EXAME de etapa.

    O caminho das cirurgias grava em autorizacaostatushistorico, cuja FK aponta
    para `solicitacoes`; um pedido de exame não está lá. Aqui a etapa muda em
    solicitacoes_exames e a movimentação vai para a auditoria, que é onde o
    histórico de exames vive.

    A chave é EX + inicial do tipo + PedidoID, então dá para reencontrar o
    pedido sem carregar TipoExame e PedidoID separados por todas as rotas.
    """
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT TipoExame, PedidoID, MIN(StatusID) AS StatusID
              FROM solicitacoes_exames
             WHERE CONCAT('EX', UPPER(LEFT(TipoExame, 1)), PedidoID) = %s
             GROUP BY TipoExame, PedidoID LIMIT 1
        """, (chave,))
        pedido = cur.fetchone()
        if not pedido:
            return False, "Pedido de exame não encontrado."

        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        cur.execute("""UPDATE solicitacoes_exames SET StatusID = %s
                        WHERE TipoExame = %s AND PedidoID = %s""",
                    (novo_status, pedido["TipoExame"], pedido["PedidoID"]))
        conn.commit()

        from app.routes.exames import _auditar_movimentacao
        _auditar_movimentacao(pedido, novo_status)
        return True, novo_status
    except Exception as e:
        conn.rollback()
        print(f"[PENDENCIA] Erro ao mover pedido de exame {chave}: {e}")
        return False, str(e)
    finally:
        cur.close()
        conn.close()


def mover_status_interno(solicitacao_id, novo_status, usuario_nome="Sistema"):
    coluna, chave, tipo = _coluna_ancora(solicitacao_id)
    if tipo == "pedido":
        return _mover_status_exame(chave, novo_status, usuario_nome)

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT StatusID FROM autorizacaostatushistorico
            WHERE SolicitacaoID=%s
            ORDER BY Posicao DESC, DataRegistro DESC
            LIMIT 1
        """, (solicitacao_id,))
        atual = cur.fetchone()
        status_atual = atual["StatusID"] if atual else None

        def nome_status(sid):
            cur.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID=%s", (sid,))
            res = cur.fetchone()
            return res["StatusNome"] if res else f"ID {sid}"

        nome_antigo = nome_status(status_atual)
        nome_novo = nome_status(novo_status)

        cur.execute("""
            SELECT COALESCE(MAX(Posicao), 0) + 1 AS NovaPos
            FROM autorizacaostatushistorico
            WHERE SolicitacaoID=%s
        """, (solicitacao_id,))
        nova_pos = cur.fetchone()["NovaPos"]

        comentario = f"Status alterado de '{nome_antigo}' para '{nome_novo}' por {usuario_nome}"

        cur.execute("""
            INSERT INTO autorizacaostatushistorico
            (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
            VALUES (%s, %s, %s, NOW(), %s)
        """, (solicitacao_id, novo_status, comentario, nova_pos))
        hist_id = cur.lastrowid

        cur.execute("""
            UPDATE autorizacao
            SET StatusHistoricoID=%s, StatusID=%s, Comentario=%s, DataRegistro=NOW()
            WHERE SolicitacaoID=%s
        """, (hist_id, novo_status, comentario, solicitacao_id))
        conn.commit()
        return True, novo_status
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao mover status interno:", e)
        return False, str(e)
    finally:
        cur.close()
        conn.close()


# ======================================================
# 🔹 Função auxiliar: atualizar pendência existente/criar (CORRIGIDA)
# ======================================================
def atualizar_pendencia(usuario_id, solicitacao_id, descricao=None, concluido=None, confirmada=None):
    """
    Cria ou atualiza o registro de pendência (upsert).
    - Se a nova descrição for vazia, mantém a anterior.
    - Usa parâmetros Python (%s) para DATA e NULL, garantindo a execução da query.
    - Retorna a descrição final utilizada.
    """
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        # 🔹 1. Busca a pendência existente e sua descrição/status atuais
        descricao_atual = None
        coluna, chave, _tipo = _coluna_ancora(solicitacao_id)
        cur.execute(f"""
            SELECT Descricao, Concluido, Confirmada FROM pendencias_autorizacao
            WHERE {coluna}=%s
            LIMIT 1
        """, (chave,))
        row = cur.fetchone()
        
        # 🔹 2. Define os valores FINAIS
        
        # a) Descrição
        if row:
            descricao_atual = row.get("Descricao") or ""
            # Se a nova descrição for fornecida e não vazia, usa a nova; senão, usa a atual
            descricao_final = descricao if descricao and descricao.strip() else descricao_atual
        else:
            # Se não existe, usa a nova descrição (ou None se for vazia)
            descricao_final = descricao if descricao and descricao.strip() else None

        # Garante que None seja enviado para o DB se a descrição for uma string vazia
        if descricao_final == "":
             descricao_final = None
        
        # b) Status (usa o novo valor se fornecido, senão usa o valor da DB)
        concluido_final = concluido if concluido is not None else (row.get('Concluido', 0) if row else 0)
        confirmada_final = confirmada if confirmada is not None else (row.get('Confirmada', 0) if row else 0)

        # c) Datas (O PONTO CHAVE CORRIGIDO)
        data_agora = datetime.datetime.now()

        # DataConclusao: Se concluído=1, registra a data atual. Senão, é NULL (None).
        data_conclusao_final = data_agora if concluido_final == 1 else None 
        # DataConfirmacao: Se confirmado=1, registra a data atual. Senão, é NULL (None).
        data_confirmacao_final = data_agora if confirmada_final == 1 else None 

        
        # 🔹 3. Execução da Query
        
        if row:
            # ➡️ UPDATE (A linha já existe)
            update_query = f"""
                UPDATE pendencias_autorizacao
                SET Descricao=%s,
                    Concluido=%s,
                    Confirmada=%s,
                    DataHora=NOW(),
                    DataConclusao=%s,
                    DataConfirmacao=%s
                WHERE {coluna}=%s
            """
            cur.execute(update_query, (
                descricao_final,
                concluido_final,
                confirmada_final,
                data_conclusao_final,  # Valor datetime.now() ou None
                data_confirmacao_final, # Valor datetime.now() ou None
                chave
            ))
        else:
            # ➡️ INSERT (A linha não existe)
            insert_query = f"""
                INSERT INTO pendencias_autorizacao
                    (UsuarioID, {coluna}, Descricao, Concluido, Confirmada, DataConclusao, DataConfirmacao)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """
            cur.execute(insert_query, (
                usuario_id,
                chave,
                descricao_final,
                concluido_final,
                confirmada_final,
                data_conclusao_final,  # Valor datetime.now() ou None
                data_confirmacao_final # Valor datetime.now() ou None
            ))

        conn.commit()
        print(f"[OK] Pendência atualizada/criada ({solicitacao_id}) → Descrição: {descricao_final or '(mantida/nula)'} | Concluido: {concluido_final} | Confirmado: {confirmada_final}")
        return descricao_final # Retorna a descrição final para a auditoria
    except Exception as e:
        conn.rollback()
        print(f"[AVISO] Erro ao atualizar/criar pendência: {e}")
        return None
    finally:
        cur.close()
        conn.close()


# ======================================================
# 🔹 Registrar pendência (8 → 7)
# ======================================================
@bp.route('/registrar', methods=['POST'])
@login_required
def registrar_pendencia():
    solicitacao_id = request.form.get('SolicitacaoID')
    descricao = request.form.get('Descricao', '').strip()

    if not solicitacao_id or not descricao:
        return jsonify(success=False, error="Solicitação e descrição são obrigatórias.")

    usuario_id = getattr(current_user, "id", 0)
    usuario_nome = getattr(current_user, "nome", "Usuário")

    # Saúde Recife: guia que a integração do portal conduz não recebe pendência à mão (app/utils/sauderecife_auto.py).
    if session.get("perfil_id") not in (1, 2):
        try:
            from app.utils import sauderecife_auto
            _c = get_mysql_connection(); _cur = _c.cursor(dictionary=True, buffered=True)
            try:
                sauderecife_auto.garantir(_cur)
                _msg = sauderecife_auto.bloqueio_da_guia(_cur, solicitacao_id)
            finally:
                _cur.close(); _c.close()
            if _msg:
                return jsonify(success=False, error=_msg)
        except Exception as e:
            print(f"[PENDENCIA] bloqueio do Saúde Recife não avaliado: {e}")

    descricao_final = atualizar_pendencia(usuario_id, solicitacao_id, descricao, concluido=0, confirmada=0)

    registrar_auditoria(
        solicitacao_id, usuario_id, "Pendência", "REGISTRAR",
        f"Pendência registrada por {usuario_nome}: {descricao_final}"
    )

    ok, res = mover_status_interno(solicitacao_id, 7, usuario_nome)
    if not ok:
        return jsonify(success=False, error=res)
    _comentar_etapa_atual(solicitacao_id, usuario_id, f"Motivo da pendência: {descricao_final or descricao}")

    return jsonify(success=True, novo_status=7, refresh=True)


def _comentar_etapa_atual(solicitacao_id, usuario_id, texto):
    """O motivo da pendência aparece nos comentários da guia (etapa Pendente).
    Pedido de exame (EX…) tem outro caminho de comentário: fica de fora."""
    coluna, _chave, _tipo = _coluna_ancora(solicitacao_id)
    if coluna != "SolicitacaoID":
        return
    conn = get_mysql_connection(); cur = conn.cursor()
    try:
        cur.execute("""SELECT MAX(StatusHistoricoID) FROM autorizacaostatushistorico
                        WHERE SolicitacaoID = %s""", (solicitacao_id,))
        hist = (cur.fetchone() or [None])[0]
        if hist:
            cur.execute("""INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro)
                           VALUES (%s, %s, %s, NOW())""", (hist, usuario_id or None, texto[:1000]))
            conn.commit()
    except Exception as e:
        print(f"[PENDENCIA] comentário do motivo não gravado ({solicitacao_id}): {e}")
    finally:
        cur.close(); conn.close()


# ======================================================
# 🔹 Resolver pendência (7 → 21)
# ======================================================
@bp.route('/resolver', methods=['POST'])
@login_required
def resolver_pendencia():
    solicitacao_id = request.form.get('SolicitacaoID')
    descricao = request.form.get('Descricao', '').strip()

    if not solicitacao_id:
        return jsonify(success=False, error="Solicitação não informada.")

    usuario_id = getattr(current_user, "id", 0)
    usuario_nome = getattr(current_user, "nome", "Usuário")

    # Usa atualizar_pendencia, que irá manter a descrição se 'descricao' for vazia. Define Concluido=1.
    descricao_final = atualizar_pendencia(usuario_id, solicitacao_id, descricao, concluido=1, confirmada=0)

    registrar_auditoria(
        solicitacao_id, usuario_id, "Pendência", "RESOLVER",
        f"Pendência resolvida por {usuario_nome}: {descricao_final or '(sem alteração)'}"
    )

    ok, res = mover_status_interno(solicitacao_id, 21, usuario_nome)
    if not ok:
        return jsonify(success=False, error=res)

    return jsonify(success=True, novo_status=21, refresh=True)


# ======================================================
# 🔹 Confirmar pendência (21 → 6)
# ======================================================
@bp.route('/confirmar', methods=['POST'])
@login_required
def confirmar_pendencia():
    solicitacao_id = request.form.get('SolicitacaoID')
    descricao = request.form.get('Descricao', '').strip()

    if not solicitacao_id:
        return jsonify(success=False, error="Solicitação não informada.")

    usuario_id = getattr(current_user, "id", 0)
    usuario_nome = getattr(current_user, "nome", "Usuário")

    # 💡 Usa a função ajustada: Concluido=1 (já resolvido), Confirmada=1 (agora confirmado)
    descricao_final = atualizar_pendencia(usuario_id, solicitacao_id, descricao, concluido=1, confirmada=1)

    registrar_auditoria(
        solicitacao_id, usuario_id, "Pendência", "CONFIRMAR",
        f"Resolução confirmada por {usuario_nome}: {descricao_final or '(sem alteração)'}"
    )

    ok, res = mover_status_interno(solicitacao_id, 6, usuario_nome)
    if not ok:
        return jsonify(success=False, error=res)

    return jsonify(success=True, novo_status=6, refresh=True)


# ======================================================
# 🔹 Devolver pendência (21 → 7)
# ======================================================
@bp.route('/devolver', methods=['POST'])
@login_required
def devolver_pendencia():
    solicitacao_id = request.form.get('SolicitacaoID')
    descricao = request.form.get('Descricao', '').strip()

    if not solicitacao_id:
        return jsonify(success=False, error="Solicitação não informada.")

    usuario_id = getattr(current_user, "id", 0)
    usuario_nome = getattr(current_user, "nome", "Usuário")

    # 💡 Usa a função ajustada: Concluido=0, Confirmada=0, resetando a pendência
    descricao_final = atualizar_pendencia(usuario_id, solicitacao_id, descricao, concluido=0, confirmada=0) 

    # 🔹 Auditoria com o texto realmente final
    registrar_auditoria(
        solicitacao_id, usuario_id, "Pendência", "DEVOLVER",
        f"Pendência devolvida por {usuario_nome}: {descricao_final or '(sem alteração)'}"
    )

    # 🔹 Move status (21 → 7)
    ok, res = mover_status_interno(solicitacao_id, 7, usuario_nome)
    if not ok:
        return jsonify(success=False, error=res)

    print(f"[OK] Pendência devolvida: {solicitacao_id} → {descricao_final or '(sem alteração)'}")
    return jsonify(success=True, novo_status=7, refresh=True)


# ======================================================
# 🔹 Buscar pendência atual (MANTIDA)
# ======================================================
@bp.route('/buscar/<solicitacao_id>', methods=['GET'])
@login_required
def buscar_pendencia(solicitacao_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    coluna, chave, _tipo = _coluna_ancora(solicitacao_id)
    cur.execute(f"""
        SELECT PendenciaID, UsuarioID, COALESCE(SolicitacaoID, PedidoChave) AS SolicitacaoID,
               DataHora, Descricao, Concluido, Confirmada, DataConclusao, DataConfirmacao
        FROM pendencias_autorizacao
        WHERE {coluna}=%s
        LIMIT 1
    """, (chave,))
    pendencia = cur.fetchone()
    cur.close()
    conn.close()
    return jsonify(success=True, pendencia=pendencia)