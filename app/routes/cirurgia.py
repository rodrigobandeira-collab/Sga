from flask import Blueprint, request, jsonify, render_template
from app.utils.database import get_mysql_connection
from app.utils.decorators import perfil_required  # ✅ garante o controle de perfis
from flask_login import login_required, current_user
from datetime import datetime
import os

# ======================================================
# 🔹 Criação do Blueprint
# ======================================================
bp = Blueprint('cirurgia', __name__, url_prefix='/cirurgia')

# ======================================================
# 🔹 Função auxiliar — código da extensão
# ======================================================
def get_extensao_codigo(caminho):
    """Retorna um código numérico para a extensão do arquivo."""
    ext = os.path.splitext(caminho)[1].lower().replace('.', '')
    mapa = {
        "pdf": 1,
        "jpg": 2,
        "jpeg": 2,
        "png": 3,
        "bmp": 4,
        "tif": 5,
        "tiff": 5,
        "doc": 6,
        "docx": 7,
        "xls": 8,
        "xlsx": 9,
        "txt": 10,
        "csv": 11,
        "zip": 12,
    }
    return mapa.get(ext, 99)  # 99 = tipo desconhecido


# ======================================================
# 🔹 Função auxiliar — retorna o código conforme a extensão
# ======================================================
def get_extensao_codigo(caminho: str) -> int:
    """
    Retorna o código numérico correspondente à extensão do arquivo.
      0 → mp4
      1 → bmp
      2 → docx
      3 → gif
      4 → jpg
      5 → NULL / desconhecida
      6 → txt
      7 → xlsx
      8 → png
      9 → jpeg
    """
    if not caminho:
        return 5  # sem extensão

    ext = caminho.split('.')[-1].lower().strip() if '.' in caminho else ''
    mapping = {
        "mp4": 0,
        "bmp": 1,
        "docx": 2,
        "gif": 3,
        "jpg": 4,
        "pdf": 5,
        "jpeg": 13,
        "txt": 6,
        "xlsx": 8,
        "png": 10

    }
    return mapping.get(ext, 5)

# ======================================================
# 🔹 Sincronizar anexos — usa CIR_Num no ANX_CodFatoGerador
# ======================================================
def sincronizar_anexos(solicitacao_id, cir_num, conn_sql=None, cur_sql=None):
    """Cópia de anexos para o ERP — desativada.

    Copiava os anexos do MySQL para a tabela Anexo do NAJA (SQL Server),
    que saiu de operação. Sem o NAJA não há destino; vira no-op.
    """
    return {"found": 0, "inserted": 0, "error": "NAJA desativado."}

# ======================================================
# 🔹 Tela de Agendamento — apenas exibe dados (sem mover status)
# ======================================================
@bp.route('/agendar/<solicitacao_id>')
def agendar_cirurgia(solicitacao_id):
    autorizacao_id = request.args.get("autorizacao")
    origem_raw = request.args.get("origem", "")  # Captura página de origem
    # Decodifica origem se estiver codificada
    origem = origem_raw
    if origem_raw:
        try:
            from urllib.parse import unquote
            origem = unquote(origem_raw)
            print(f"[CIRURGIA] Origem recebida (raw): '{origem_raw}', decodificada: '{origem}'")
        except:
            origem = origem_raw
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)

    try:
        solicitacao_id = str(solicitacao_id).strip()

        # =====================================================
        # 🔹 1) Buscar DADOS PRINCIPAIS da solicitação
        #    (pega somente 1, porque nome do paciente é igual em todos)
        # =====================================================
        cur.execute("""
            SELECT 
                SolicitacaoID,
                PacienteID AS PacienteCodigo,
                PacienteNome,
                PacienteTelefone,
                ConvenioCod AS ConvenioCodigo,
                ConvenioNome,
                CirurgiaISN
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            ORDER BY SolicitacaoProcedID
            LIMIT 1
        """, (solicitacao_id,))
        solicitacao = cur.fetchone()

        if not solicitacao:
            return f"❌ Solicitação {solicitacao_id} não encontrada.", 404

        # =====================================================
        # 🔹 2) Buscar TODOS os procedimentos dessa solicitação
        # =====================================================
        cur.execute("""
            SELECT 
                SolicitacaoProcedID,
                ProcedimentoID,
                ProcedimentoNome,
                Lateralidade
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            ORDER BY SolicitacaoProcedID
        """, (solicitacao_id,))
        proc_rows = cur.fetchall()

        procedimentos = []
        for r in proc_rows:
            procedimentos.append({
                "SolicitacaoProcedID": r["SolicitacaoProcedID"],
                "ProcedimentoID": r["ProcedimentoID"],
                "ProcedimentoNome": r["ProcedimentoNome"],
                "Lateralidade": r.get("Lateralidade"),
            })

        solicitacao["Procedimentos"] = procedimentos

        # Salas do centro cirúrgico vêm do MV (DBAMV.SAL_CIR); antes vinham da
        # tabela SalaCirurgia do NAJA (SQL Server), desativada.
        from app.utils import mv_aviso_cirurgia
        solicitacao["SalasCirurgia"] = mv_aviso_cirurgia.salas()
        solicitacao["AutorizacaoID"] = autorizacao_id or ""

        print(f"[OK] Carregado: {len(procedimentos)} procedimentos para a solicitação {solicitacao_id}")

        # =====================================================
        # 🔹 4) Buscar COMENTÁRIOS da solicitação (apenas usuários; sem "Sistema"/Status alterado)
        # =====================================================
        cur.execute("""
            SELECT
                sc.ComentarioID,
                sc.ComentarioTexto,
                sc.DataRegistro,
                u.Nome AS UsuarioNome
            FROM autorizacaostatushistorico ash
            INNER JOIN statuscomentario sc
                ON sc.StatusHistoricoID = ash.StatusHistoricoID
            LEFT JOIN usuarios u
                ON u.UsuarioID = sc.UsuarioID
            WHERE ash.SolicitacaoID = %s
            ORDER BY sc.DataRegistro ASC
        """, (solicitacao_id,))

        raw = cur.fetchall()
        for c in raw:
            dr = c.get("DataRegistro")
            c["DataRegistroStr"] = dr.strftime("%Y-%m-%d %H:%M:%S") if dr and hasattr(dr, "strftime") else (str(dr) if dr else "")
        solicitacao["Comentarios"] = raw

        return render_template("agendar_cirurgia.html", solicitacao=solicitacao, origem=origem)

    except Exception as e:
        print(f"[ERRO] Erro ao buscar solicitação {solicitacao_id}: {e}")
        import traceback; traceback.print_exc()
        return f"❌ Erro ao buscar solicitação: {e}", 500
    finally:
        cur.close()
        conn.close()

@bp.route('/agendar_sus/<solicitacao_id>')
@login_required
def agendar_cirurgia_sus(solicitacao_id):
    autorizacao_id = request.args.get("autorizacao")
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)

    try:
        solicitacao_id = str(solicitacao_id).strip()

        # =====================================================
        # 🔹 1) Buscar DADOS PRINCIPAIS da solicitação
        #    (pega somente 1, porque nome do paciente é igual em todos)
        # =====================================================
        cur.execute("""
            SELECT 
                SolicitacaoID,
                PacienteID AS PacienteCodigo,
                PacienteNome,
                PacienteTelefone,
                ConvenioCod AS ConvenioCodigo,
                ConvenioNome,
                CirurgiaISN
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            ORDER BY SolicitacaoProcedID
            LIMIT 1
        """, (solicitacao_id,))
        solicitacao = cur.fetchone()

        if not solicitacao:
            return f"❌ Solicitação {solicitacao_id} não encontrada.", 404

        # =====================================================
        # 🔹 2) Buscar TODOS os procedimentos dessa solicitação
        # =====================================================
        cur.execute("""
            SELECT 
                SolicitacaoProcedID,
                ProcedimentoID,
                ProcedimentoNome,
                Lateralidade
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            ORDER BY SolicitacaoProcedID
        """, (solicitacao_id,))
        proc_rows = cur.fetchall()

        procedimentos = []
        for r in proc_rows:
            procedimentos.append({
                "SolicitacaoProcedID": r["SolicitacaoProcedID"],
                "ProcedimentoID": r["ProcedimentoID"],
                "ProcedimentoNome": r["ProcedimentoNome"],
                "Lateralidade": r.get("Lateralidade"),
            })

        solicitacao["Procedimentos"] = procedimentos

        # As salas cirúrgicas vinham da tabela SalaCirurgia do NAJA (SQL Server),
        # que saiu de operação. Sem essa fonte, a lista fica vazia.
        solicitacao["SalasCirurgia"] = []
        solicitacao["AutorizacaoID"] = autorizacao_id or ""

        print(f"[OK] Carregado: {len(procedimentos)} procedimentos para a solicitação SUS {solicitacao_id}")

        # =====================================================
        # 🔹 4) Buscar COMENTÁRIOS da solicitação (apenas usuários; sem "Sistema"/Status alterado)
        # =====================================================
        cur.execute("""
            SELECT
                sc.ComentarioID,
                sc.ComentarioTexto,
                sc.DataRegistro,
                u.Nome AS UsuarioNome
            FROM autorizacaostatushistorico ash
            INNER JOIN statuscomentario sc
                ON sc.StatusHistoricoID = ash.StatusHistoricoID
            LEFT JOIN usuarios u
                ON u.UsuarioID = sc.UsuarioID
            WHERE ash.SolicitacaoID = %s
            ORDER BY sc.DataRegistro ASC
        """, (solicitacao_id,))

        raw = cur.fetchall()
        for c in raw:
            dr = c.get("DataRegistro")
            c["DataRegistroStr"] = dr.strftime("%Y-%m-%d %H:%M:%S") if dr and hasattr(dr, "strftime") else (str(dr) if dr else "")
        solicitacao["Comentarios"] = raw

        return render_template("agendar_cirurgia_sus.html", solicitacao=solicitacao)

    except Exception as e:
        print(f"[ERRO] Erro ao buscar solicitação SUS {solicitacao_id}: {e}")
        import traceback; traceback.print_exc()
        return f"❌ Erro ao buscar solicitação: {e}", 500
    finally:
        cur.close()
        conn.close()


# ======================================================
# 🔹 Inserir Cirurgia (aceita JSON ou FORM) + telemetria steps
#     Fluxo:
#       1) Gera CIR_Num e PRC_Isn e atualiza tabela Codigo
#       2) Insere Cirurgia/Produtos (sem commit)
#       3) Sincroniza anexos com ANX_CodFatoGerador = CIR_Num (mesma transação)
#       4) Commit no SQL Server; depois atualiza MySQL e move status
#       5) Em erro: rollback e retorna mensagem + steps
# ======================================================
# ======================================================
# 🧩 INSERIR CIRURGIA — SQL Server + Atualização MySQL + Auditoria (Seguro)
# ======================================================

@bp.route('/inserir', methods=['POST'])
@login_required
@perfil_required("Solicitacao")
def inserir_cirurgia():
    """Efetiva o agendamento da cirurgia: cria o AVISO DE CIRURGIA no MV e move a
    solicitação de 'Liberada' (12) para 'Cirurgia Agendada' (14).

    Antes gravava no NAJA (SQL Server), desativado. Agora usa o MV via
    app/utils/mv_aviso_cirurgia (funções DBAMV.PKG_FSCC_AVISO_CIRURGIA). A
    gravação real depende de SGC_AVISO_CIRURGIA_MV=1; desligada, valida e devolve
    o que gravaria, sem tocar na produção — e o status NÃO é movido (nada foi
    agendado de fato). O código do aviso fica em solicitacoes.CirurgiaISN.
    """
    from app.utils import mv_aviso_cirurgia

    dados = request.get_json(silent=True) or request.form.to_dict() or {}
    solicitacao_id = str(dados.get("solicitacaoId") or dados.get("SolicitacaoID") or "").strip()
    if not solicitacao_id:
        return jsonify({"status": "error", "msg": "Solicitação não informada."}), 400

    resultado, erro = mv_aviso_cirurgia.criar_aviso(dados)
    if erro:
        return jsonify({"status": "error", "msg": erro}), 400

    redirect_url = "/autorizacao_orientador?status_id=14"

    # Modo validação (gravação desligada): não move status, avisa que não gravou.
    if not resultado.get("gravado"):
        return jsonify({"status": "ok", "gravado": False,
                        "msg": resultado["aviso"], "redirect": redirect_url})

    cd_aviso = resultado["cd_aviso"]

    # Aviso criado no MV → move 12 → 14 (mesmo padrão de autorizacao.vincular_cirurgia).
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("SELECT StatusID FROM autorizacao WHERE SolicitacaoID=%s", (solicitacao_id,))
        row = cur.fetchone()
        if row and row["StatusID"] == 12:
            cur.execute("UPDATE solicitacoes SET CirurgiaISN=%s WHERE SolicitacaoID=%s",
                        (cd_aviso, solicitacao_id))
            cur.execute("""SELECT COALESCE(MAX(Posicao),0)+1 AS NovaPos
                             FROM autorizacaostatushistorico WHERE SolicitacaoID=%s""",
                        (solicitacao_id,))
            nova_pos = cur.fetchone()["NovaPos"]
            coment = f"Aviso de cirurgia nº {cd_aviso} criado no MV — Status: Cirurgia Agendada"
            cur.execute("""INSERT INTO autorizacaostatushistorico
                             (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                           VALUES (%s, 14, %s, NOW(), %s)""",
                        (solicitacao_id, coment, nova_pos))
            hist_id = cur.lastrowid
            cur.execute("""UPDATE autorizacao SET StatusHistoricoID=%s, StatusID=14,
                             DataRegistro=NOW(), Comentario=%s WHERE SolicitacaoID=%s""",
                        (hist_id, coment, solicitacao_id))
            cur.execute("""UPDATE agendamentos SET StatusAgendamento='Cirurgia Agendada'
                            WHERE SolicitacaoID=%s""", (solicitacao_id,))
            conn.commit()
        else:
            # Aviso gravado, mas a solicitação não estava em 12: não força o status,
            # só registra o número do aviso.
            cur.execute("UPDATE solicitacoes SET CirurgiaISN=%s WHERE SolicitacaoID=%s",
                        (cd_aviso, solicitacao_id))
            conn.commit()
    except Exception as e:
        conn.rollback()
        # O aviso JÁ foi criado no MV; avisa para não perder o rastro.
        return jsonify({"status": "error",
                        "msg": (f"Aviso nº {cd_aviso} criado no MV, mas falhou ao mover o "
                                f"status no SGC: {e}. Ajuste o status manualmente.")}), 500
    finally:
        cur.close()
        conn.close()

    return jsonify({"status": "ok", "gravado": True,
                    "msg": f"Cirurgia agendada — aviso nº {cd_aviso} criado no MV.",
                    "redirect": redirect_url})
