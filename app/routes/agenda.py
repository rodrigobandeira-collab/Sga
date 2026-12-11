import re
from datetime import datetime, date, timedelta, time as dtime
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, session
from flask_login import current_user
from app.utils.decorators import login_required, perfil_required, bloquear_perfil_sus
from app.utils.database import get_mysql_connection
from app.utils.sus import adicionar_filtro_sus_where_clause
from app.utils import tempos
from app.services.helpers import (calcular_duracao_etapas_em_lote,
                                  formatar_espera)
from app.routes.auditoria import auditar_acao

bp = Blueprint('agenda', __name__)


@bp.route('/agendar/<string:codigo>', methods=['GET', 'POST'])
@login_required
@perfil_required("Agenda")
def agendar(codigo):
    # Requisição do modal (fetch) → responde JSON; navegador direto → página.
    eh_ajax = (request.headers.get('X-Requested-With') == 'fetch')

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)

    try:
        # =====================================================
        # 🧩 Identificar usuário logado (corrigido)
        # =====================================================
        usuario_id = None
        usuario_nome = "Usuário Desconhecido"

        try:
            # 🔹 Tenta via Flask-Login
            if hasattr(current_user, "is_authenticated") and current_user.is_authenticated:
                usuario_id = getattr(current_user, "UsuarioID", None) or getattr(current_user, "id", None)
                usuario_nome = (
                    getattr(current_user, "Nome", None)
                    or getattr(current_user, "nome", None)
                    or getattr(current_user, "username", None)
                    or "Usuário Desconhecido"
                )

            # 🔹 Fallback via sessão direta
            if not usuario_id:
                usuario_id = (
                    session.get("UsuarioID")
                    or session.get("usuario_id")
                    or (session.get("user", {}) or {}).get("UsuarioID")
                )

            # 🔹 Captura o nome de dentro de session["user"] se existir
            if not usuario_nome or usuario_nome == "Usuário Desconhecido":
                usuario_nome = (
                    session.get("UsuarioNome")
                    or session.get("Nome")
                    or session.get("nome_usuario")
                    or session.get("nome")
                    or (session.get("user", {}) or {}).get("Nome")
                    or "Usuário Desconhecido"
                )

            # 🔹 Define variável global do MySQL (para triggers remanescentes)
            if usuario_id:
                cursor.execute("SET @usuario_id = %s", (usuario_id,))
                print(f"👤 Usuário identificado: {usuario_nome} (ID={usuario_id})")
            else:
                print("[AVISO] Nenhum UsuarioID encontrado — auditoria será registrada como NULL")

        except Exception as e:
            print(f"[AVISO] Falha ao identificar usuário: {e}")

        # =====================================================
        # 🔍 Extrai apenas dígitos (E00002 → 00002)
        # =====================================================
        codigo_limpo = re.sub(r'[^0-9]', '', codigo)

        # -----------------------------
        # 🔹 Buscar dados da solicitação
        # -----------------------------
        cursor.execute("""
            SELECT * FROM solicitacoes
            WHERE SolicitacaoID = %s OR SolicitacaoID = %s
        """, (codigo, codigo_limpo))
        consulta = cursor.fetchone()

        if not consulta:
            flash(f"Solicitação '{codigo}' não encontrada.", "error")
            return redirect(url_for('core.index'))

        # -----------------------------
        # 🔹 Buscar orientadores permitidos
        # -----------------------------
        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            flash("Usuário sem marcas associadas.", "error")
            return redirect(url_for('auth.logout'))

        placeholders = ','.join(['%s'] * len(marcas_permitidas))
        cursor.execute(f"""
            SELECT DISTINCT o.OrientadorID, o.OrientadorNome
            FROM orientadores o
            JOIN orientador_marcas om ON om.OrientadorID = o.OrientadorID
            WHERE om.Marca IN ({placeholders})
              AND o.Ativo = 1
            ORDER BY o.OrientadorNome
        """, marcas_permitidas)
        orientadores = cursor.fetchall()

        erro = None

        # -----------------------------
        # 🔹 Submissão do formulário
        # -----------------------------
        if request.method == 'POST':
            orientador_id = request.form.get('OrientadorID')
            data = request.form.get('DataAgendamentoData')
            hora = request.form.get('DataAgendamentoHora')

            if not orientador_id or not data or not hora:
                erro = "Selecione orientador, data e horário."
            else:
                data_agenda_str = f"{data} {hora}:00"

                try:
                    data_agenda = datetime.strptime(data_agenda_str, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    erro = "Formato de data/hora inválido."
                else:
                    # =====================================================
                    # 🚫 Bloqueia agendamento em datas passadas
                    # =====================================================
                    agora = datetime.now()
                    if data_agenda < agora:
                        erro = "❌ Não é permitido agendar para uma data ou horário no passado."
                    else:
                        # 🔸 Verifica se o horário já está ocupado
                        cursor.execute("""
                            SELECT 1 FROM agendamentos
                            WHERE OrientadorID=%s AND DataAgendamento=%s
                        """, (orientador_id, data_agenda))
                        if cursor.fetchone():
                            erro = "Esse horário já está ocupado para o orientador selecionado."
                        else:
                            # 🔹 Obtém nome do orientador
                            cursor.execute("SELECT OrientadorNome FROM orientadores WHERE OrientadorID = %s", (orientador_id,))
                            orientador_row = cursor.fetchone()
                            orientador_nome = orientador_row['OrientadorNome'] if orientador_row else "Desconhecido"

                            # 1️⃣ Inserir no histórico de status
                            cursor.execute("""
                                SELECT MAX(Posicao) AS UltimaPosicao
                                FROM autorizacaostatushistorico
                                WHERE SolicitacaoID=%s
                            """, (consulta['SolicitacaoID'],))
                            resultado = cursor.fetchone()
                            ultima_posicao = resultado['UltimaPosicao'] if resultado['UltimaPosicao'] else 0
                            nova_posicao = ultima_posicao + 1

                            novo_status_id = 2  # “Agendado”
                            cursor.execute("""
                                INSERT INTO autorizacaostatushistorico
                                (SolicitacaoID, StatusID, Comentario, PendenciaID, DataRegistro, Posicao)
                                VALUES (%s, %s, %s, %s, NOW(), %s)
                            """, (
                                consulta['SolicitacaoID'],
                                novo_status_id,
                                f'Agendamento criado por {usuario_nome}',
                                None,
                                nova_posicao
                            ))

                            # 2️⃣ Inserir agendamento
                            cursor.execute("""
                                INSERT INTO agendamentos
                                (SolicitacaoID, ProntuarioID, OrientadorID, DataAgendamento, StatusAgendamento, Observacoes)
                                VALUES (%s, %s, %s, %s, %s, %s)
                            """, (
                                consulta['SolicitacaoID'],
                                consulta['PacienteID'],
                                orientador_id,
                                data_agenda,
                                'Agendado',
                                'Agendamento realizado manualmente'
                            ))

                            # Quem atende passa a ser o orientador da
                            # solicitação, se ela ainda não tinha um.
                            try:
                                from app.utils import orientador as _orient
                                _orient.vincular_se_vazio(cursor, consulta['SolicitacaoID'], orientador_id)
                            except Exception as e:
                                print(f"[AGENDA] orientador não vinculado: {e}")

                            # 3️⃣ Registrar na auditoria
                            auditar_acao(
                                modulo="Agenda",
                                acao="AGENDAR",
                                descricao=(
                                    f"Agendamento criado por {usuario_nome} para o dia {data_agenda.strftime('%d/%m/%Y %H:%M:%S')} "
                                    f"com o orientador {orientador_nome}."
                                ),
                                solicitacao_id=consulta['SolicitacaoID'],
                                campos={
                                    "Orientador": ["", orientador_nome],
                                    "DataAgendamento": ["", data_agenda.strftime('%d/%m/%Y %H:%M:%S')],
                                    "Usuário": ["", usuario_nome],
                                },
                                origem="SGC"
                            )

                            conn.commit()
                            flash("✅ Agendamento criado com sucesso e registrado na auditoria!")
                            print(f"🧾 Auditoria registrada para SolicitacaoID={consulta['SolicitacaoID']}")
                            if eh_ajax:
                                return jsonify({
                                    "ok": True,
                                    "mensagem": "Agendamento criado com sucesso.",
                                    "orientador": orientador_nome,
                                    "data": data_agenda.strftime('%d/%m/%Y %H:%M'),
                                })
                            return redirect('/solicitacao')

    except Exception as e:
        print("[ERRO] Erro na rota /agendar:", e)
        conn.rollback()
        if eh_ajax:
            cursor.close(); conn.close()
            return jsonify({"ok": False, "erro": f"Erro ao criar o agendamento: {e}"}), 500
        flash(f"Erro ao criar o agendamento: {e}", "danger")

    finally:
        try:
            cursor.close(); conn.close()
        except Exception:
            pass

    # Modal (fetch): devolve o erro de validação em JSON, sem recarregar a página.
    if eh_ajax:
        return jsonify({"ok": False, "erro": erro or "Não foi possível agendar."}), 400

    # -----------------------------
    # 🔹 Renderiza página (acesso direto, sem modal)
    # -----------------------------
    return render_template(
        'agendar.html',
        consulta=consulta,
        procedimentos=[],
        orientadores=orientadores,
        erro=erro
    )


# -------------------------
# get_horarios
# -------------------------
@bp.route('/get_horarios/<int:orientador_id>/<data>')
@login_required
def get_horarios(orientador_id, data):
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        # Gera horários entre 08:00 e 18:00 (intervalo de 40min)
        inicio = datetime.combine(datetime.strptime(data, "%Y-%m-%d"), dtime(8, 0))
        fim = datetime.combine(datetime.strptime(data, "%Y-%m-%d"), dtime(18, 0))

        horarios = []
        atual = inicio
        while atual <= fim:
            horarios.append(atual.strftime("%H:%M"))
            atual += timedelta(minutes=40)

        # Buscar horários ocupados
        cursor.execute("""
            SELECT DATE_FORMAT(DataAgendamento, '%H:%i') AS hora
            FROM agendamentos
            WHERE OrientadorID=%s AND DATE(DataAgendamento)=%s
        """, (orientador_id, data))
        ocupados = [row['hora'] for row in cursor.fetchall()]

        # Filtra horários disponíveis
        horarios_disponiveis = [h for h in horarios if h not in ocupados]

        return jsonify(horarios_disponiveis)

    finally:
        cursor.close()
        conn.close()


# -------------------------
# 🔹 Listar orientadores (filtrados por marca)
# -------------------------
@bp.route('/orientadores')
@login_required
def get_orientadores():
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        # 🔹 Recupera as marcas que o usuário pode acessar
        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            return jsonify({"error": "Usuário sem marcas associadas."}), 403

        # 🔹 Monta placeholders (%s, %s, ...) conforme a quantidade de marcas
        placeholders = ','.join(['%s'] * len(marcas_permitidas))

        # 🔹 Busca apenas orientadores ativos e vinculados às marcas permitidas
        cursor.execute(f"""
            SELECT DISTINCT o.OrientadorID, o.OrientadorNome
            FROM orientadores o
            JOIN orientador_marcas om ON om.OrientadorID = o.OrientadorID
            WHERE o.Ativo = 1
              AND om.Marca IN ({placeholders})
            ORDER BY o.OrientadorNome;
        """, marcas_permitidas)

        orientadores = cursor.fetchall()
        return jsonify(orientadores)

    except Exception as e:
        return jsonify({"error": str(e)}), 500

    finally:
        cursor.close()
        conn.close()


# ====================================================
# 🔹 ENCAIXE DE PACIENTE (por SolicitacaoID ex: E00009)
# ====================================================
@bp.route('/encaixe/<string:solicitacao_id>', methods=['POST'])
@login_required
@perfil_required("Agenda")
def realizar_encaixe(solicitacao_id):
    data = request.json
    datetime_str = data.get('datetime')
    orientador_id = data.get('orientador_id')

    if not datetime_str or not orientador_id:
        return jsonify({"message": "Hora e orientador obrigatórios."}), 400

    conn = get_mysql_connection()
    cursor = None

    try:
        cursor = conn.cursor(dictionary=True, buffered=True)

        # ====================================================
        # 🔹 Identificar usuário logado (corrigido)
        # ====================================================
        usuario_id = None
        usuario_nome = "Usuário Desconhecido"

        try:
            # 🔸 Flask-Login
            if hasattr(current_user, "is_authenticated") and current_user.is_authenticated:
                usuario_id = getattr(current_user, "UsuarioID", None) or getattr(current_user, "id", None)
                usuario_nome = (
                    getattr(current_user, "Nome", None)
                    or getattr(current_user, "nome", None)
                    or getattr(current_user, "username", None)
                    or "Usuário Desconhecido"
                )

            # 🔸 Sessão (fallback)
            if not usuario_id:
                usuario_id = (
                    session.get("UsuarioID")
                    or session.get("usuario_id")
                    or (session.get("user", {}) or {}).get("UsuarioID")
                )

            if not usuario_nome or usuario_nome == "Usuário Desconhecido":
                usuario_nome = (
                    session.get("UsuarioNome")
                    or session.get("Nome")
                    or session.get("nome_usuario")
                    or session.get("nome")
                    or (session.get("user", {}) or {}).get("Nome")
                    or "Usuário Desconhecido"
                )

            if usuario_id:
                cursor.execute("SET @usuario_id = %s", (usuario_id,))
                print(f"👤 Usuário identificado: {usuario_nome} (ID={usuario_id})")
            else:
                print("[AVISO] Nenhum UsuarioID encontrado — auditoria será registrada como NULL")

        except Exception as e:
            print(f"[AVISO] Falha ao identificar usuário: {e}")

        # ====================================================
        # 🔹 Verifica marcas permitidas do usuário logado
        # ====================================================
        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            return jsonify({"message": "Usuário sem marcas associadas."}), 403

        # ----------------------------------------------------
        # 🔹 Verifica se o orientador pertence a uma marca permitida
        # ----------------------------------------------------
        placeholders = ','.join(['%s'] * len(marcas_permitidas))
        cursor.execute(f"""
            SELECT o.OrientadorNome
            FROM orientador_marcas om
            JOIN orientadores o ON o.OrientadorID = om.OrientadorID
            WHERE om.OrientadorID = %s
              AND om.Marca IN ({placeholders})
              AND o.Ativo = 1
        """, [orientador_id, *marcas_permitidas])
        orientador = cursor.fetchone()

        if not orientador:
            return jsonify({"message": "Orientador não pertence às marcas do usuário."}), 403

        orientador_nome = orientador["OrientadorNome"]

        # ----------------------------------------------------
        # 🔹 Buscar a solicitação e paciente
        # ----------------------------------------------------
        cursor.execute("""
            SELECT SolicitacaoID, PacienteID, Marca
            FROM solicitacoes 
            WHERE SolicitacaoID = %s
        """, (solicitacao_id,))
        consulta = cursor.fetchone()
        if not consulta:
            return jsonify({"message": "Solicitação não encontrada."}), 404

        # ----------------------------------------------------
        # 🔹 Verifica se pertence à marca do usuário
        # ----------------------------------------------------
        if consulta["Marca"] not in marcas_permitidas:
            return jsonify({"message": "Solicitação pertence a uma marca não autorizada."}), 403

        # ----------------------------------------------------
        # 🔹 Verifica se já existe agendamento nesse horário/orientador
        # ----------------------------------------------------
        cursor.execute("""
            SELECT 1 
            FROM agendamentos
            WHERE OrientadorID = %s AND DataAgendamento = %s
        """, (orientador_id, datetime_str))
        if cursor.fetchone():
            return jsonify({"message": "Horário já ocupado para o orientador selecionado."}), 400

        # ----------------------------------------------------
        # 🔹 Inserir histórico de status
        # ----------------------------------------------------
        cursor.execute("""
            SELECT MAX(Posicao) AS UltimaPosicao
            FROM autorizacaostatushistorico
            WHERE SolicitacaoID = %s
        """, (solicitacao_id,))
        resultado = cursor.fetchone()
        ultima_posicao = resultado['UltimaPosicao'] if resultado and resultado['UltimaPosicao'] else 0
        nova_posicao = ultima_posicao + 1

        novo_status_id = 2  # "Agendado"
        cursor.execute("""
            INSERT INTO autorizacaostatushistorico
            (SolicitacaoID, StatusID, Comentario, PendenciaID, DataRegistro, Posicao)
            VALUES (%s, %s, %s, %s, NOW(), %s)
        """, (
            solicitacao_id,
            novo_status_id,
            f'Encaixe realizado por {usuario_nome}',
            None,
            nova_posicao
        ))

        # ----------------------------------------------------
        # 🔹 Inserir o agendamento (encaixe)
        # ----------------------------------------------------
        cursor.execute("""
            INSERT INTO agendamentos 
            (SolicitacaoID, ProntuarioID, OrientadorID, DataAgendamento, StatusAgendamento, Observacoes)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            consulta['SolicitacaoID'],
            consulta['PacienteID'],
            orientador_id,
            datetime_str,
            'Agendado',
            'Encaixe realizado manualmente'
        ))
        try:
            from app.utils import orientador as _orient
            _orient.vincular_se_vazio(cursor, consulta['SolicitacaoID'], orientador_id)
        except Exception as e:
            print(f"[AGENDA] orientador não vinculado: {e}")

        # ----------------------------------------------------
        # 🔹 Registrar na auditoria (com nomes legíveis)
        # ----------------------------------------------------
        auditar_acao(
            modulo="Agenda",
            acao="ENCAIXAR",
            descricao=(
                f"Encaixe realizado por {usuario_nome} com orientador {orientador_nome} "
                f"para {datetime_str}."
            ),
            solicitacao_id=consulta['SolicitacaoID'],
            campos={
                "Orientador": ["", orientador_nome],
                "DataAgendamento": ["", datetime_str],
                "Usuário": ["", usuario_nome],
            },
            origem="SGC"
        )

        conn.commit()
        print(f"🧾 Auditoria registrada para encaixe da solicitação {solicitacao_id}")
        return jsonify({"message": "✅ Encaixe realizado com sucesso!"})

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro no encaixe:", e)
        return jsonify({"message": f"❌ Erro: {str(e)}"}), 500

    finally:
        if cursor:
            cursor.close()
        conn.close()


# -------------------------
# Página para visualizar agenda (com reagendamentos)
# -------------------------
@bp.route('/agenda/classico')
@login_required
@bloquear_perfil_sus
def agenda_classico():
    # 1. 🔍 CORREÇÃO CRÍTICA: Não use '' como default. Use None para saber se o parâmetro
    # foi omitido (carga inicial) ou enviado vazio ('') (seleção "Todos Orientadores").
    filtro_orientador_raw = request.args.get('orientador', None) 
    
    filtro_data = request.args.get('data', '')
    filtro_busca = request.args.get('busca', '')

    if not filtro_data:
        filtro_data = date.today().isoformat()

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        # ==========================================
        # 🔹 Marcas do usuário logado
        # ==========================================
        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            flash("Usuário sem marcas associadas.", "error")
            return redirect(url_for('auth.logout'))

        # ==========================================
        # 🔹 Pega o OrientadorID do usuário logado (se houver)
        # 💡 NOVO BLOCO DE LÓGICA DE FILTRO PADRÃO
        # ==========================================
        orientador_usuario = None
        filtro_orientador = None  # Valor que será usado para a consulta SQL (padrão é None = não filtrar)
        
        if "usuario_id" in session:
            cursor.execute("SELECT OrientadorID FROM usuarios WHERE UsuarioID=%s", (session["usuario_id"],))
            row = cursor.fetchone()
            if row and row["OrientadorID"]:
                orientador_usuario = row["OrientadorID"]
                
        # Lógica de decisão para 'filtro_orientador':
        if filtro_orientador_raw is None:
            # Caso 1: Parâmetro 'orientador' NÃO foi enviado (carga inicial da página).
            # Se o usuário for um orientador, aplicamos o filtro padrão.
            if orientador_usuario:
                filtro_orientador = str(orientador_usuario)
        elif filtro_orientador_raw != "":
            # Caso 2: Parâmetro 'orientador' foi enviado com um ID específico.
            filtro_orientador = filtro_orientador_raw
        else:
            # Caso 3: Parâmetro 'orientador' foi enviado como string vazia ("").
            # Isso significa que o usuário EXPLICITAMENTE selecionou "Todos Orientadores".
            # Neste caso, 'filtro_orientador' permanece None para não filtrar na consulta SQL.
            pass

        # Valor que será enviado ao template para manter a seleção correta (pode ser "" ou o ID)
        filtro_orientador_template = filtro_orientador if filtro_orientador else ""

        # ==========================================
        # 🔹 Lista de orientadores (apenas os que têm alguma marca permitida)
        # ==========================================
        placeholders_marcas = ','.join(['%s'] * len(marcas_permitidas))
        cursor.execute(f"""
            SELECT DISTINCT o.OrientadorID, o.OrientadorNome
            FROM orientadores o
            JOIN orientador_marcas om 
              ON om.OrientadorID = o.OrientadorID
            WHERE om.Marca IN ({placeholders_marcas})
              AND o.Ativo = 1
            ORDER BY o.OrientadorNome
        """, marcas_permitidas)
        orientadores = cursor.fetchall()

        # ==========================================
        # 🔹 Consulta principal da agenda
        #     • Filtra por orientadores que tenham ALGUMA marca permitida
        # ==========================================
        base_query = f"""
            SELECT 
                a.AgendamentoID, 
                a.OrientadorID, 
                a.DataAgendamento, 
                a.StatusAgendamento,
                a.Observacoes, 
                COALESCE(a.Lateralidade, s.Lateralidade) AS Lateralidade,
                s.SolicitacaoID, 
                s.PacienteID, 
                s.PacienteNome, 
                s.PacienteTelefone,
                s.ProcedimentoNome, 
                s.MedicoNome, 
                s.EmpresaNome, 
                s.ConvenioNome,
                o.OrientadorNome,
                h.StatusHistoricoID,
                COALESCE(c.qtd_comentarios, 0) AS ComentariosCount,

                -- 🔹 Dados do novo agendamento (reagendado)
                na.DataAgendamento AS NovoDataHora,
                no.OrientadorNome AS NovoOrientadorNome

            FROM agendamentos a
            JOIN solicitacoes s 
              ON a.SolicitacaoID = s.SolicitacaoID
            JOIN orientadores o 
              ON a.OrientadorID = o.OrientadorID

            -- 🔹 Autojoin: novo agendamento vinculado
            LEFT JOIN agendamentos na 
              ON na.AgendamentoID = a.NovoAgendamentoID
            LEFT JOIN orientadores no 
              ON no.OrientadorID = na.OrientadorID

            -- 🔹 Último histórico
            LEFT JOIN (
                SELECT ah2.SolicitacaoID, ah2.StatusHistoricoID
                FROM autorizacaostatushistorico ah2
                JOIN (
                    SELECT SolicitacaoID, MAX(DataRegistro) AS maxdate
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) ahmax 
                  ON ah2.SolicitacaoID = ahmax.SolicitacaoID 
                 AND ah2.DataRegistro = ahmax.maxdate
            ) h ON h.SolicitacaoID = s.SolicitacaoID

            -- 🔹 Contagem de comentários
            LEFT JOIN (
                SELECT StatusHistoricoID, COUNT(*) AS qtd_comentarios
                FROM statuscomentario
                GROUP BY StatusHistoricoID
            ) c ON c.StatusHistoricoID = h.StatusHistoricoID

            WHERE DATE(a.DataAgendamento) = %s
              AND a.StatusAgendamento <> 'Cancelado'
        """

        params = [filtro_data]

        # Aplica filtro SUS usando CASE para tratar SUS como marca
        from app.utils.sus import usuario_tem_acesso_sus, usuario_tem_apenas_sus, usuario_tem_perfil_sus, SUS_CONVENIO_CODS
        tem_perfil_sus = usuario_tem_perfil_sus()
        tem_acesso_sus = usuario_tem_acesso_sus()
        tem_apenas_sus = usuario_tem_apenas_sus()
        
        print(f"[AGENDA] tem_perfil_sus: {tem_perfil_sus}, tem_acesso_sus: {tem_acesso_sus}, tem_apenas_sus: {tem_apenas_sus} | Marcas: {marcas_permitidas}")
        
        # Monta CASE para tratar SUS como marca
        case_marca = "CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END"
        
        # Lógica:
        # 1. PERFIL SUS: mostra SUS + outras marcas permitidas
        # 2. APENAS SUS (marca): mostra apenas SUS
        # 3. SUS (marca) + outras marcas: mostra SUS + outras marcas
        # 4. NÃO tem SUS: mostra apenas marcas permitidas (sem SUS)
        # IMPORTANTE: Usuários com MARCA SUS têm acesso completo igual a PERFIL SUS
        if tem_perfil_sus or (tem_acesso_sus and not tem_apenas_sus):
            # Caso especial: PERFIL SUS ou MARCA SUS + outras marcas - mostra SUS + outras marcas permitidas
            outras_marcas = [m for m in marcas_permitidas if m.upper() != 'SUS']
            if outras_marcas:
                marcas_filtro = ['SUS'] + outras_marcas
                placeholders = ','.join(['%s'] * len(marcas_filtro))
                base_query += f" AND ({case_marca}) IN ({placeholders})"
                params.extend(marcas_filtro)
                tipo_acesso = "PERFIL SUS" if tem_perfil_sus else "MARCA SUS"
                print(f"[AGENDA] {tipo_acesso} - MarcaCalculada IN: {marcas_filtro}")
            else:
                base_query += f" AND ({case_marca}) = 'SUS'"
                tipo_acesso = "PERFIL SUS" if tem_perfil_sus else "MARCA SUS"
                print(f"[AGENDA] {tipo_acesso} - apenas MarcaCalculada = 'SUS'")
        elif tem_acesso_sus and tem_apenas_sus:
            # Caso 1: APENAS SUS (marca) - apenas SUS
            base_query += f" AND ({case_marca}) = 'SUS'"
            print(f"[AGENDA] Caso 1: APENAS SUS (marca) - MarcaCalculada = 'SUS'")
        else:
            # Caso 3: NÃO tem SUS - apenas marcas permitidas (sem SUS)
            placeholders = ','.join(['%s'] * len(marcas_permitidas))
            base_query += f" AND ({case_marca}) IN ({placeholders})"
            params.extend(marcas_permitidas)
            print(f"[AGENDA] Caso 3: NÃO SUS - MarcaCalculada IN: {marcas_permitidas}")

        if filtro_orientador:
            base_query += " AND a.OrientadorID = %s"
            params.append(filtro_orientador)

        if filtro_busca:
            base_query += """
                AND (
                    s.PacienteNome LIKE %s
                    OR s.PacienteID LIKE %s
                    OR s.SolicitacaoID LIKE %s
                )
            """
            like = f"%{filtro_busca}%"
            params.extend([like, like, like])
        
        base_query += " ORDER BY a.DataAgendamento ASC"

        print(f"[AGENDA] ========== QUERY AGENDA COMPLETA ==========")
        print(f"[AGENDA] {base_query}")
        print(f"[AGENDA] Params: {params}")
        print(f"[AGENDA] ===========================================")

        cursor.execute(base_query, params)
        agendamentos = cursor.fetchall()

        # ==========================================
        # 🔹 Agrupa por Solicitação (para consolidar procedimentos)
        # ==========================================
        agrupadas = {}
        for a in agendamentos:
            key = (a["SolicitacaoID"], a["AgendamentoID"])
            if key not in agrupadas:
                agrupadas[key] = {
                    **a,
                    "Procedimentos": [a["ProcedimentoNome"]]
                }
            else:
                if a["ProcedimentoNome"] not in agrupadas[key]["Procedimentos"]:
                    agrupadas[key]["Procedimentos"].append(a["ProcedimentoNome"])

        agenda_lista = list(agrupadas.values())
        total_agendamentos = len(agenda_lista)
        total_procedimentos = sum(len(item.get("Procedimentos") or []) for item in agenda_lista)

        return render_template(
            'agenda.html',
            agendamentos=agenda_lista,
            agenda=agenda_lista,
            total_agendamentos=total_agendamentos,
            total_procedimentos=total_procedimentos,
            orientadores=orientadores,
            filtro_orientador=filtro_orientador_template,
            filtro_data=filtro_data,
            filtro_busca=filtro_busca
        )

    finally:
        cursor.close()
        conn.close()


# -------------------------
# 📺 Painel de cirurgias de hoje (TV)
# -------------------------
@bp.route('/tv/cirurgias-hoje')
@login_required
def tv_cirurgias_hoje():
    hoje = date.today()
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            flash("Usuário sem marcas associadas.", "error")
            return redirect(url_for('auth.logout'))

        status_validos = (
            "Agendado",
            "Confirmado",
            "Confirmada",
            "Cirurgia Agendada",
        )

        placeholders_marcas = ','.join(['%s'] * len(marcas_permitidas))
        placeholders_status = ','.join(['%s'] * len(status_validos))

        # Aplica filtro SUS usando CASE para tratar SUS como marca
        from app.utils.sus import usuario_tem_acesso_sus, usuario_tem_apenas_sus, usuario_tem_perfil_sus, SUS_CONVENIO_CODS
        tem_perfil_sus = usuario_tem_perfil_sus()
        tem_acesso_sus = usuario_tem_acesso_sus()
        tem_apenas_sus = usuario_tem_apenas_sus()
        
        # Monta CASE para tratar SUS como marca
        case_marca = "CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END"
        
        # Lógica:
        # 1. PERFIL SUS: mostra SUS + outras marcas permitidas
        # 2. APENAS SUS (marca): mostra apenas SUS
        # 3. SUS (marca) + outras marcas: mostra SUS + outras marcas
        # 4. NÃO tem SUS: mostra apenas marcas permitidas (sem SUS)
        # IMPORTANTE: Usuários com MARCA SUS têm acesso completo igual a PERFIL SUS
        if tem_perfil_sus or (tem_acesso_sus and not tem_apenas_sus):
            # Caso especial: PERFIL SUS ou MARCA SUS + outras marcas - mostra SUS + outras marcas permitidas
            outras_marcas = [m for m in marcas_permitidas if m.upper() != 'SUS']
            if outras_marcas:
                marcas_filtro = ['SUS'] + outras_marcas
                placeholders = ','.join(['%s'] * len(marcas_filtro))
                filtro_marca_sus = f" AND ({case_marca}) IN ({placeholders})"
                params_marca = marcas_filtro
            else:
                filtro_marca_sus = f" AND ({case_marca}) = 'SUS'"
                params_marca = []
            filtro_sus = ""
            params_sus = []
            tipo_acesso = "PERFIL SUS" if tem_perfil_sus else "MARCA SUS"
            print(f"[AGENDA] {tipo_acesso} - filtro aplicado")
        elif tem_acesso_sus and tem_apenas_sus:
            # Caso 1: APENAS SUS (marca) - apenas SUS
            filtro_marca_sus = f" AND ({case_marca}) = 'SUS'"
            params_marca = []
            filtro_sus = ""
            params_sus = []
        else:
            # Caso 3: NÃO tem SUS - apenas marcas permitidas (sem SUS)
            placeholders = ','.join(['%s'] * len(marcas_permitidas))
            filtro_marca_sus = f" AND ({case_marca}) IN ({placeholders})"
            params_marca = marcas_permitidas
            filtro_sus = ""
            params_sus = []
        
        cursor.execute(f"""
            SELECT
                a.AgendamentoID,
                a.DataAgendamento,
                a.StatusAgendamento,
                s.SolicitacaoID,
                s.PacienteNome,
                s.MedicoNome,
                s.EmpresaNome,
                s.Marca,
                GROUP_CONCAT(
                    DISTINCT s.ProcedimentoNome
                    ORDER BY s.ProcedimentoNome
                    SEPARATOR ' | '
                ) AS Procedimentos
            FROM agendamentos a
            JOIN solicitacoes s ON s.SolicitacaoID = a.SolicitacaoID
            WHERE DATE(a.DataAgendamento) = %s
              {filtro_marca_sus}
              AND a.StatusAgendamento IN ({placeholders_status})
              {filtro_sus}
            GROUP BY
                a.AgendamentoID,
                a.DataAgendamento,
                a.StatusAgendamento,
                s.SolicitacaoID,
                s.PacienteNome,
                s.MedicoNome,
                s.EmpresaNome,
                s.Marca
            ORDER BY s.MedicoNome, a.DataAgendamento
        """, [hoje, *params_marca, *status_validos, *params_sus])

        rows = cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

    medicos = {}
    total_cirurgias = 0
    for r in rows:
        medico_nome = r.get("MedicoNome") or "Médico não informado"
        if medico_nome not in medicos:
            medicos[medico_nome] = {
                "nome": medico_nome,
                "total": 0,
                "itens": [],
            }

        data_agendamento = r.get("DataAgendamento")
        hora = data_agendamento.strftime("%H:%M") if data_agendamento else "--:--"

        medicos[medico_nome]["itens"].append({
            "hora": hora,
            "paciente": r.get("PacienteNome") or "Paciente não informado",
            "procedimentos": r.get("Procedimentos") or "Procedimento não informado",
            "status": r.get("StatusAgendamento") or "",
        })
        medicos[medico_nome]["total"] += 1
        total_cirurgias += 1

    medicos_lista = sorted(medicos.values(), key=lambda item: item["nome"])

    return render_template(
        "cirurgias_hoje_tv.html",
        data=hoje,
        total_cirurgias=total_cirurgias,
        total_medicos=len(medicos_lista),
        medicos=medicos_lista,
    )


# -------------------------
# 🔄 Reagendar agendamento (com auditoria automática via código)
# -------------------------
@bp.route('/reagendar', methods=['POST'])
@login_required
@perfil_required("Solicitacao")
def reagendar():
    data = request.json
    agendamento_id = data.get('agendamento_id')
    nova_data = data.get('nova_data')  # formato 'YYYY-MM-DD'
    nova_hora = data.get('nova_hora')  # formato 'HH:MM'
    novo_orientador = data.get('novo_orientador')

    if not all([agendamento_id, nova_data, nova_hora, novo_orientador]):
        return jsonify({'status': 'erro', 'msg': 'Dados incompletos'}), 400

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)

    try:
        # ===========================================================
        # 🧩 Identificar usuário logado (mesmo padrão global)
        # ===========================================================
        usuario_id = (
            session.get("UsuarioID")
            or session.get("usuario_id")
            or (session.get("user", {}) or {}).get("UsuarioID")
        )
        usuario_nome = (
            session.get("UsuarioNome")
            or session.get("Nome")
            or session.get("nome_usuario")
            or session.get("nome")
            or (session.get("user", {}) or {}).get("Nome")
            or "Usuário Desconhecido"
        )

        if usuario_id:
            cursor.execute("SET @usuario_id = %s", (usuario_id,))
            print(f"👤 Usuário identificado: {usuario_nome} (ID={usuario_id})")
        else:
            print("[AVISO] Nenhum UsuarioID encontrado — auditoria será registrada como NULL")

        nova_data_agendamento = f"{nova_data} {nova_hora}:00"

        # -----------------------------
        # Verificar se horário já está ocupado
        # -----------------------------
        cursor.execute("""
            SELECT 1 FROM agendamentos
            WHERE OrientadorID=%s AND DataAgendamento=%s
        """, (novo_orientador, nova_data_agendamento))
        if cursor.fetchone():
            return jsonify({'status': 'erro', 'msg': 'Horário ocupado para o orientador selecionado.'}), 400

        # -----------------------------
        # Buscar dados do agendamento antigo
        # -----------------------------
        cursor.execute("""
            SELECT a.*, s.PacienteNome, s.PacienteTelefone, s.ConvenioNome, s.MedicoNome,
                   s.Lateralidade, s.SolicitacaoProcedID, s.SolicitacaoID,
                   o.OrientadorNome AS AntigoOrientadorNome
            FROM agendamentos a
            JOIN solicitacoes s ON s.SolicitacaoID = a.SolicitacaoID
            JOIN orientadores o ON a.OrientadorID = o.OrientadorID
            WHERE a.AgendamentoID=%s
        """, (agendamento_id,))
        antigo = cursor.fetchone()

        if not antigo:
            return jsonify({'status': 'erro', 'msg': 'Agendamento não encontrado.'}), 404

        consulta_id = antigo['SolicitacaoID']
        paciente_id = antigo['ProntuarioID']

        # -----------------------------
        # Obter nome do novo orientador
        # -----------------------------
        cursor.execute("SELECT OrientadorNome FROM orientadores WHERE OrientadorID = %s", (novo_orientador,))
        orientador_row = cursor.fetchone()
        novo_orientador_nome = orientador_row['OrientadorNome'] if orientador_row else "Desconhecido"

        # -----------------------------
        # Inserir novo agendamento
        # -----------------------------
        cursor.execute("""
            INSERT INTO agendamentos
            (SolicitacaoID, ProntuarioID, OrientadorID, DataAgendamento,
             StatusAgendamento, Observacoes, SolicitacaoProcedID, Lateralidade)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            consulta_id,
            paciente_id,
            novo_orientador,
            nova_data_agendamento,
            'Agendado',
            'Reagendamento realizado manualmente',
            antigo.get('SolicitacaoProcedID'),
            antigo.get('Lateralidade')
        ))
        try:
            from app.utils import orientador as _orient
            _orient.vincular_se_vazio(cursor, consulta_id, novo_orientador)
        except Exception as e:
            print(f"[AGENDA] orientador não vinculado: {e}")

        novo_id = cursor.lastrowid

        # -----------------------------
        # Atualizar agendamento antigo
        # -----------------------------
        cursor.execute("""
            UPDATE agendamentos
            SET StatusAgendamento='Reagendado',
                NovoAgendamentoID=%s,
                Observacoes = CONCAT(IFNULL(Observacoes,''), ' | Reagendado para ', %s)
            WHERE AgendamentoID=%s
        """, (novo_id, nova_data_agendamento, agendamento_id))

        # -----------------------------
        # Inserir histórico de status
        # -----------------------------
        cursor.execute("""
            SELECT COALESCE(MAX(Posicao), 0) + 1 AS NovaPosicao
            FROM autorizacaostatushistorico
            WHERE SolicitacaoID=%s
        """, (consulta_id,))
        nova_posicao = cursor.fetchone()['NovaPosicao']

        comentario = (
            f"Reagendamento realizado por {usuario_nome}. "
            f"Antigo orientador: {antigo['AntigoOrientadorNome']}. "
            f"Novo orientador: {novo_orientador_nome}. "
            f"Nova data: {nova_data_agendamento}."
        )

        cursor.execute("""
            INSERT INTO autorizacaostatushistorico
            (SolicitacaoID, StatusID, Comentario, PendenciaID, DataRegistro, Posicao)
            VALUES (%s, %s, %s, %s, NOW(), %s)
        """, (
            consulta_id,
            2,
            comentario,
            None,
            nova_posicao
        ))

        # -----------------------------
        # Auditoria automática
        # -----------------------------
        auditar_acao(
            modulo="Agenda",
            acao="REAGENDAR",
            descricao=(
                f"Reagendamento de solicitação {consulta_id} "
                f"para {nova_data_agendamento} com orientador {novo_orientador_nome}"
            ),
            solicitacao_id=consulta_id,
            campos={
                "Orientador": [antigo['AntigoOrientadorNome'], novo_orientador_nome],
                "DataAgendamento": [antigo['DataAgendamento'], nova_data_agendamento],
                "Usuário": ["", usuario_nome],
            },
            origem="SGC"
        )

        conn.commit()
        return jsonify({'status': 'ok', 'msg': 'Reagendamento realizado com sucesso.'})

    except Exception as e:
        conn.rollback()
        return jsonify({'status': 'erro', 'msg': str(e)}), 500

    finally:
        cursor.close()
        conn.close()


# =============================================================================
# Agenda do Orientador (design handoff_agenda) — calendário + linha do tempo +
# painel do atendimento. Lê da tabela local `agendamentos` (join solicitacoes).
# Os status do agendamento são traduzidos para os do design.
# =============================================================================
from flask import make_response as _make_response

AG_PAGE = 20
AG_ABAS = [("todos", "Todos"), ("sem_confirmacao", "Sem confirmação"),
           ("negociacao", "Negociação"), ("em_atendimento", "Em atendimento"),
           ("concluido", "Concluído")]
AG_MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
            "agosto", "setembro", "outubro", "novembro", "dezembro"]
AG_SEMANA = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
AG_TOM = {"Aguardando": "muted", "Em atendimento": "info", "Em negociação": "warn",
          "Concluído": "ok", "Reagendado": "muted"}
AG_ACAO = {"Aguardando": ("confirmar", "Confirmar presença"),
           "Em atendimento": ("finalizar", "Finalizar atendimento"),
           "Em negociação": ("negociar", "Atualizar negociação"),
           "Concluído": ("abrir", "Abrir ficha"),
           "Reagendado": ("negociar", "Atualizar negociação")}


def _ag_brl(v):
    if v is None:
        return None
    return "R$ " + ("{:,.2f}".format(float(v)).replace(",", "X").replace(".", ",").replace("X", "."))


def _ag_data_longa(d):
    return "%s, %d de %s de %d" % (AG_SEMANA[d.weekday()].capitalize(), d.day,
                                   AG_MESES[d.month - 1], d.year)


def _ag_status(row):
    """StatusAgendamento (local) -> status do design."""
    st = (row.get("StatusAgendamento") or "").strip().lower()
    if row.get("NovoAgendamentoID"):
        return "Reagendado"
    if st in ("realizado", "concluído", "concluido", "cirurgia realizada"):
        return "Concluído"
    if st in ("confirmado", "em atendimento", "cirurgia confirmada"):
        return "Em atendimento"
    return "Aguardando"


def _ag_decorar(row):
    status = _ag_status(row)
    chave, label = AG_ACAO.get(status, ("abrir", "Abrir ficha"))
    dt = row.get("DataAgendamento")
    return {
        "id": row["AgendamentoID"],
        "codigo": row.get("SolicitacaoID") or "",
        "hora": dt.strftime("%H:%M") if hasattr(dt, "strftime") else "",
        "paciente": row.get("PacienteNome") or "—",
        "cd_paciente": row.get("PacienteID") or "",
        "procedimento": row.get("ProcedimentoNome") or "",
        "medico": row.get("MedicoNome") or "",
        "orientador": row.get("OrientadorNome") or "",
        "convenio": row.get("ConvenioNome") or "",
        "telefone": row.get("PacienteTelefone") or "",
        "status": status,
        "status_tom": AG_TOM.get(status, "muted"),
        "acao_primaria": {"chave": chave, "label": label},
        "confirmado": status not in ("Aguardando",),
        # Atendimento fechado: o que MUDA o atendimento fica bloqueado. Marcar
        # "não compareceu" ou reagendar algo que já foi realizado não é uma
        # correção, é uma contradição — e o histórico fica sem sentido.
        # Consultar, anexar e registrar contato seguem liberados.
        "bloqueado": status in ("Concluído", "Reagendado"),
        "duracao": "",
        "negociacao": None,
        # Orçamento gerado a partir deste agendamento (e o crédito dele, se já
        # existir). Preenchido em lote por _ag_orcamentos: uma consulta por card
        # deixaria a agenda com 30 idas ao banco por página.
        "orcamento": None,
        # Etapa da solicitação (preenchida em lote por _ag_etapas).
        "etapa": None,
        "anexos": "",
        "historico": [],
    }


def _ag_etapas(cards):
    """Decora os cards com a ETAPA atual da solicitação e há quanto está nela.

    A agenda mostrava o status do ATENDIMENTO (aguardando / em atendimento /
    concluído), que é sobre a orientação de hoje. Faltava a outra pergunta, a
    que faz alguém ligar para o paciente: em que ponto do processo essa pessoa
    está, e parada há quanto tempo.

    Em lote, como o orçamento: uma consulta por card deixaria a agenda com
    dezenas de idas ao banco por página.

    O limite de alerta é o da ETAPA (Configurações › Tempos e alertas), não um
    número único — "Documentação" e "Aguardando Autorização - Unimed" não têm o
    mesmo ritmo.
    """
    ids = [c["codigo"] for c in cards if c.get("codigo")]
    if not ids:
        return cards

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        ph = ",".join(["%s"] * len(ids))
        # Etapa atual = a de maior Posicao no histórico. É o mesmo critério da
        # tela de Solicitações; ler de `autorizacao` traria a divergência de
        # solicitações que só têm histórico.
        cur.execute(f"""
            SELECT h.SolicitacaoID, h.StatusID, sa.StatusNome,
                   (SELECT MAX(s.ConvenioCod) FROM solicitacoes s
                     WHERE s.SolicitacaoID = h.SolicitacaoID) AS ConvenioCod
              FROM autorizacaostatushistorico h
              JOIN (SELECT SolicitacaoID, MAX(Posicao) AS p
                      FROM autorizacaostatushistorico
                     WHERE SolicitacaoID IN ({ph})
                     GROUP BY SolicitacaoID) u
                ON u.SolicitacaoID = h.SolicitacaoID AND u.p = h.Posicao
              LEFT JOIN statusautorizacao sa ON sa.StatusID = h.StatusID
        """, ids)
        etapa = {r["SolicitacaoID"]: r for r in cur.fetchall()}

        duracoes = calcular_duracao_etapas_em_lote(ids, cur)
        alertas = tempos.carregar(cur)
    except Exception as e:
        print(f"[AGENDA] etapa dos cards: {e}")
        return cards
    finally:
        cur.close()
        conn.close()

    for c in cards:
        info = etapa.get(c.get("codigo"))
        if not info:
            continue
        _atual, _total, horas = duracoes.get(c["codigo"], ("-", "-", None))
        limite = alertas.horas(info.get("StatusID"), info.get("ConvenioCod"))
        c["etapa"] = {
            "id": info.get("StatusID"),
            "nome": info.get("StatusNome") or "Sem etapa",
            "tempo": formatar_espera(horas * 3600) if horas is not None else "—",
            "horas": horas,
            "limite": limite,
            "alerta": alertas.urgente(horas, info.get("StatusID"), info.get("ConvenioCod")),
        }
    return cards


def _ag_orcamentos(cards):
    """Decora os cards com o orçamento e o crédito, numa consulta só."""
    try:
        from app.utils import orcamento_credito
        resumo = orcamento_credito.resumo_por_agendamento([c["id"] for c in cards])
    except Exception as e:
        print(f"[AGENDA] orçamentos do card: {e}")
        return cards
    for c in cards:
        r = resumo.get(c["id"])
        if not r:
            continue
        c["orcamento"] = {
            "numero": r["numero"],
            "valor_fmt": _ag_brl(r["valor"]),
            "quantos": r["quantos"],
            "cancelados": r.get("cancelados") or 0,
            "credito_id": r.get("credito_id"),
            "credito_status": r.get("credito_status"),
            "credito_tom": orcamento_credito.STATUS_TOM.get(r.get("credito_status"), "muted"),
            "credito_valor_fmt": _ag_brl(r["credito_valor"]) if r.get("credito_valor") is not None else None,
            # Crédito vivo do PACIENTE somado — o que a tesouraria tem a receber
            # dele, e não só o do último orçamento.
            "credito_total": r.get("credito_total") or 0,
            "credito_total_fmt": _ag_brl(r.get("credito_total") or 0),
            "creditos_quantos": r.get("creditos_quantos") or 0,
            "creditos_pagos": r.get("creditos_pagos") or 0,
        }
    return cards


def _ag_negociacao(cards, dia):
    """O dinheiro do dia (sobre todos os atendimentos filtrados, não só a
    página): quanto foi orçado, quanto virou crédito pago, o que espera
    pagamento e quem foi atendido e saiu sem orçamento — a oportunidade que
    ainda dá para recuperar.

    O orçamento quase nunca guarda o agendamento de origem (é emitido pela tela
    de orçamentos), então casa também pela solicitação e pelo paciente, desde
    que emitido no dia do atendimento ou depois."""
    r = {"total_fmt": _ag_brl(0), "com": 0, "pagos": 0, "pagos_fmt": _ag_brl(0),
         "aguardando": 0, "aguardando_fmt": _ag_brl(0), "sem_credito": 0, "sem_orcamento": 0}
    if not cards:
        return r
    ags = [c["id"] for c in cards]
    sols = list({c["codigo"] for c in cards if c.get("codigo")})
    pacs = list({str(c["cd_paciente"]).lstrip("0") for c in cards if c.get("cd_paciente")})
    try:
        from app.utils import orcamento_credito as oc
        conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
        try:
            cond, params = ["o.AgendamentoID IN (%s)" % ",".join(["%s"] * len(ags))], list(ags)
            if sols:
                cond.append("o.SolicitacaoID IN (%s)" % ",".join(["%s"] * len(sols))); params += sols
            if pacs:
                cond.append("(TRIM(LEADING '0' FROM o.PacienteID) IN (%s) AND DATE(o.CriadoEm) >= %%s)"
                            % ",".join(["%s"] * len(pacs)))
                params += pacs + [dia.isoformat()]
            cur.execute(f"""
                SELECT o.NumeroMV, o.AgendamentoID, o.SolicitacaoID,
                       TRIM(LEADING '0' FROM o.PacienteID) AS Pac, o.ValorTotal,
                       c.Status AS CreditoStatus, c.Valor AS CreditoValor
                  FROM orcamentos_gerados o
                  LEFT JOIN creditos_pacientes c ON c.NumeroMV = o.NumeroMV AND c.Status <> %s
                 WHERE o.Status <> %s AND ({" OR ".join(cond)})
            """, [oc.CANCELADO, oc.CANCELADO] + params)
            linhas = cur.fetchall()
        finally:
            cur.close(); conn.close()
    except Exception as e:
        print(f"[AGENDA] negociação do dia: {e}")
        return r
    vistos = {}
    for l in linhas:
        vistos.setdefault(l["NumeroMV"], l)
    total = pagos_v = aguard_v = 0.0
    for l in vistos.values():
        total += float(l["ValorTotal"] or 0)
        if l["CreditoStatus"] == oc.PAGO:
            r["pagos"] += 1; pagos_v += float(l["CreditoValor"] or 0)
        elif l["CreditoStatus"] == oc.AGUARDANDO:
            r["aguardando"] += 1; aguard_v += float(l["CreditoValor"] or 0)
        else:
            r["sem_credito"] += 1
    r["com"] = len(vistos)
    for c in cards:
        pac = str(c.get("cd_paciente") or "").lstrip("0")
        tem = any(l["AgendamentoID"] == c["id"] or (c.get("codigo") and l["SolicitacaoID"] == c["codigo"])
                  or (pac and l["Pac"] == pac) for l in vistos.values())
        if not tem and c.get("status") in ("Concluído", "Em atendimento"):
            r["sem_orcamento"] += 1
    r.update(total_fmt=_ag_brl(total), pagos_fmt=_ag_brl(pagos_v), aguardando_fmt=_ag_brl(aguard_v))
    return r


def _ag_base_where(dia, filtros, com_dia=True):
    """WHERE e params comuns: dia, marcas do usuário, busca, convênio, orientador.

    com_dia=False deixa a data de fora — é o que o calendário do mês usa, para
    o mapa de volumes responder aos mesmos filtros da lista em vez de contar o
    mês inteiro sem filtro nenhum.
    """
    marcas = [m for m in (session.get("marcas_permitidas") or []) if m]
    where = ["a.StatusAgendamento <> 'Cancelado'"]
    params = []
    if com_dia:
        where.insert(0, "DATE(a.DataAgendamento) = %s")
        params.append(dia.isoformat())
    if marcas:
        where.append("s.Marca IN (%s)" % ",".join(["%s"] * len(marcas)))
        params += marcas
    if filtros.get("q"):
        # O campo se anuncia como "paciente, código ou telefone": o telefone
        # estava no texto do placeholder e não na consulta.
        where.append("(s.PacienteNome LIKE %s OR s.SolicitacaoID LIKE %s"
                     " OR s.PacienteTelefone LIKE %s)")
        params += ["%%%s%%" % filtros["q"]] * 3
    if filtros.get("convenio"):
        # Por código, não por nome: o <select> da tela sempre mandou o código
        # (option value="{{ c.codigo }}"), então comparar com ConvenioNome nunca
        # casava e o filtro devolvia lista vazia.
        vals = filtros["convenio"] if isinstance(filtros["convenio"], list) else [filtros["convenio"]]
        where.append("s.ConvenioCod IN (%s)" % ",".join(["%s"] * len(vals)))
        params += vals
    if filtros.get("orientador"):
        vals = filtros["orientador"] if isinstance(filtros["orientador"], list) else [filtros["orientador"]]
        where.append("a.OrientadorID IN (%s)" % ",".join(["%s"] * len(vals)))
        params += vals
    return where, params


def _ag_opcoes(cur):
    """Orientadores e convênios para os dois <select> do topo.

    A rota mandava `orientadores=[]` e `convenios=[]` para o template: as duas
    listas nasciam só com "Todos", não havia o que escolher, e por isso os
    filtros "não funcionavam". As opções saem dos agendamentos que existem,
    dentro das marcas do usuário — um convênio sem nenhuma agenda só ocuparia
    espaço na lista.
    """
    marcas = [m for m in (session.get("marcas_permitidas") or []) if m]
    onde, params = "", []
    if marcas:
        onde = " AND s.Marca IN (%s)" % ",".join(["%s"] * len(marcas))
        params = marcas

    cur.execute(f"""
        SELECT DISTINCT o.OrientadorID AS codigo, o.OrientadorNome AS nome
          FROM agendamentos a
          JOIN orientadores o ON o.OrientadorID = a.OrientadorID
          JOIN (SELECT DISTINCT SolicitacaoID, Marca FROM solicitacoes) s
            ON s.SolicitacaoID = a.SolicitacaoID
         WHERE o.OrientadorNome IS NOT NULL{onde}
         ORDER BY o.OrientadorNome
    """, params)
    orientadores = cur.fetchall()

    cur.execute(f"""
        SELECT DISTINCT s.ConvenioCod AS codigo, s.ConvenioNome AS nome
          FROM agendamentos a
          JOIN (SELECT DISTINCT SolicitacaoID, ConvenioCod, ConvenioNome, Marca
                  FROM solicitacoes) s ON s.SolicitacaoID = a.SolicitacaoID
         WHERE s.ConvenioCod IS NOT NULL AND s.ConvenioCod <> 0
           AND s.ConvenioNome IS NOT NULL{onde}
         ORDER BY s.ConvenioNome
    """, params)
    convenios = cur.fetchall()
    return orientadores, convenios


# Teto de segurança da consulta do dia. Uma agenda de um dia tem dezenas de
# linhas; o teto existe só para um filtro mal formado não varrer a tabela.
AG_MAX_DIA = 2000


def _ag_do_dia(cur, dia, filtros):
    """TODAS as linhas do dia que passam pelos filtros, sem paginar.

    Antes a paginação era feita no SQL (LIMIT 20) e o filtro por aba de status
    era aplicado em Python DEPOIS. Resultado: escolher "Sem confirmação"
    filtrava apenas as 20 linhas daquela página — a aba dizia 12 e a tela
    mostrava 3 — e o "total" contava linhas de outros status.

    O status não dá para calcular direto no SQL sem repetir a regra de
    _ag_status em dois lugares, que é onde os dois lados começam a divergir.
    Trazer o dia inteiro resolve os dois problemas de uma vez: contagem,
    filtro e paginação passam a usar exatamente o mesmo critério.
    """
    where, params = _ag_base_where(dia, filtros)
    cur.execute(f"""
        SELECT a.AgendamentoID, a.SolicitacaoID, a.OrientadorID, a.DataAgendamento,
               a.StatusAgendamento, a.NovoAgendamentoID,
               s.PacienteNome, s.PacienteID, s.PacienteTelefone,
               s.ProcedimentoNome, s.MedicoNome, s.ConvenioNome, s.Marca,
               o.OrientadorNome
          FROM agendamentos a
          JOIN (SELECT DISTINCT SolicitacaoID, PacienteNome, PacienteID, PacienteTelefone,
                       ProcedimentoNome, MedicoNome, ConvenioCod, ConvenioNome, Marca
                  FROM solicitacoes) s ON s.SolicitacaoID = a.SolicitacaoID
          LEFT JOIN orientadores o ON o.OrientadorID = a.OrientadorID
         WHERE {' AND '.join(where)}
         ORDER BY a.DataAgendamento
         LIMIT %s
    """, params + [AG_MAX_DIA])
    return cur.fetchall()


# Aba -> status mostrado no card. A aba "todos" não filtra.
AG_ABA_STATUS = {"sem_confirmacao": "Aguardando", "em_atendimento": "Em atendimento",
                 "concluido": "Concluído", "negociacao": "Em negociação"}


def _ag_contar(cards):
    """Contagem das abas a partir dos MESMOS cards que a tela vai mostrar."""
    c = {k: 0 for k, _ in AG_ABAS}
    c["todos"] = len(cards)
    c["aguardando"] = 0
    for a in cards:
        st = a["status"]
        if st == "Aguardando":
            c["sem_confirmacao"] += 1
            c["aguardando"] += 1
        elif st == "Em atendimento":
            c["em_atendimento"] += 1
        elif st == "Concluído":
            c["concluido"] += 1
        elif st == "Em negociação":
            c["negociacao"] += 1
    return c


def _ag_volumes(cur, ano, mes, filtros):
    """Quantidade por dia no calendário do mês, JÁ com os filtros da tela.

    O parâmetro `filtros` sempre chegou aqui e não era usado: filtrar por um
    convênio mudava a lista e deixava o calendário pintando o movimento do mês
    inteiro, o que fazia os dois números se contradizerem na mesma tela.
    """
    where, params = _ag_base_where(None, filtros, com_dia=False)
    where = ["YEAR(a.DataAgendamento)=%s", "MONTH(a.DataAgendamento)=%s"] + where
    params = [ano, mes] + params
    cur.execute(f"""SELECT DAY(a.DataAgendamento) d, COUNT(*) n FROM agendamentos a
                     JOIN (SELECT DISTINCT SolicitacaoID, PacienteNome, PacienteTelefone,
                                  ConvenioCod, Marca FROM solicitacoes) s
                       ON s.SolicitacaoID=a.SolicitacaoID
                    WHERE {' AND '.join(where)} GROUP BY DAY(a.DataAgendamento)""", params)
    return {r["d"]: r["n"] for r in cur.fetchall()}


def _ag_calendario(cur, dia, filtros):
    primeiro = dia.replace(day=1)
    inicio = primeiro - timedelta(days=(primeiro.weekday() + 1) % 7)
    volumes = _ag_volumes(cur, dia.year, dia.month, filtros)
    dias = []
    for i in range(42):
        d = inicio + timedelta(days=i)
        dias.append({"numero": d.day, "iso": d.isoformat(), "fora": d.month != dia.month,
                     "volume": volumes.get(d.day, 0) if d.month == dia.month else 0})
    mes_ant = primeiro - timedelta(days=1)
    mes_seg = (primeiro.replace(day=28) + timedelta(days=4)).replace(day=1)
    return {"dias": dias, "mes_nome": AG_MESES[dia.month - 1].capitalize(), "ano": dia.year,
            "mes_anterior": mes_ant.isoformat(), "mes_seguinte": mes_seg.isoformat()}


def _ag_ensure_contatos(cur):
    """Tabela do histórico de contato/tratativa da Agenda do Orientador."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS agenda_contatos (
            ContatoID INT AUTO_INCREMENT PRIMARY KEY,
            AgendamentoID INT NOT NULL,
            SolicitacaoID VARCHAR(20),
            Texto TEXT NOT NULL,
            Canal VARCHAR(30),
            UsuarioNome VARCHAR(150),
            DataRegistro DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_ag_contatos_ag (AgendamentoID)
        ) ENGINE=InnoDB
    """)


AG_CANAL_LABEL = {"ligacao": "Ligação", "whatsapp": "WhatsApp",
                  "presencial": "Presencial", "email": "E-mail"}


def _ag_historico(cur, agendamento_id):
    """Histórico de contato de um agendamento, no formato do template."""
    try:
        _ag_ensure_contatos(cur)
        cur.execute("""SELECT Texto, Canal, UsuarioNome, DataRegistro
                         FROM agenda_contatos WHERE AgendamentoID=%s
                        ORDER BY DataRegistro DESC, ContatoID DESC""", (agendamento_id,))
        linhas = cur.fetchall()
    except Exception as e:
        print("[AGENDA] histórico indisponível:", e)
        return []
    itens = []
    for l in linhas:
        dt = l.get("DataRegistro")
        quando = dt.strftime("%d/%m/%Y %H:%M") if hasattr(dt, "strftime") else ""
        canal = AG_CANAL_LABEL.get((l.get("Canal") or "").lower(), l.get("Canal") or "")
        itens.append({"texto": l.get("Texto") or "",
                      "quando": (quando + (" · " + canal if canal else "")),
                      "quem": l.get("UsuarioNome") or "—"})
    return itens


def _ag_usuario_nome():
    # Sem o `or session.get("user")` que havia no fim: quando o cadastro não
    # tem Nome, aquilo devolvia o DICT do usuário inteiro. Escrito num campo de
    # texto do banco, vira "Python 'dict' cannot be converted to a MySQL type"
    # — o mesmo erro que derrubava o Novo tratamento da quimio.
    return (session.get("UsuarioNome") or session.get("Nome")
            or session.get("nome_usuario") or session.get("nome")
            or (session.get("user", {}) or {}).get("Nome")
            or (session.get("user", {}) or {}).get("Login")
            or "Usuário")


@bp.route('/agenda')
@login_required
@bloquear_perfil_sus
def agenda():
    hoje = date.today()
    try:
        dia = datetime.strptime(request.args.get("data", ""), "%Y-%m-%d").date()
    except ValueError:
        dia = hoje
    # .strip() em todos: o formulário manda "orientador=&convenio=" quando nada
    # é escolhido, e uma string vazia tem de valer "sem filtro" — não virar
    # "OrientadorID = ''", que zera a lista.
    filtros = {"status": request.args.get("status", "todos") or "todos",
               "q": request.args.get("q", "").strip(),
               # Vários de uma vez: ?orientador=1&orientador=4 (filtro de múltipla escolha).
               "orientador": [v.strip() for v in request.args.getlist("orientador") if v.strip()],
               "convenio": [v.strip() for v in request.args.getlist("convenio") if v.strip()]}
    offset = int(request.args.get("offset", 0) or 0)

    # A busca dinâmica refaz a tela a cada 300ms de digitação. Ela pede a MESMA
    # URL, e sem esta marca o sincronismo com o MV (Oracle) rodaria a cada
    # tecla. Sincronizar é coisa de abrir a tela, não de filtrar o que já está
    # nela.
    eh_fetch = (request.headers.get("X-Requested-With") == "fetch"
                or request.headers.get("X-Partial") == "1")

    # Quem realiza ou cancela a cirurgia é o centro cirúrgico, no MV. Antes de
    # desenhar a agenda, traz de lá o que mudou — só as que estão com cirurgia
    # agendada, então é uma consulta curta.
    try:
        from app.utils import mv_status_cirurgia
        resumo, erro_cir = ({}, None) if eh_fetch else mv_status_cirurgia.sincronizar()
        if not erro_cir and resumo and (resumo["realizadas"] or resumo["canceladas"]):
            flash(f"MV: {resumo['realizadas']} cirurgia(s) realizada(s) e "
                  f"{resumo['canceladas']} cancelada(s) atualizadas aqui.")
    except Exception as e:
        print(f"[AGENDA] sincronismo de cirurgia: {e}")

    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        # Dia inteiro -> conta as abas -> filtra pela aba -> pagina. Nesta ordem:
        # contar depois de paginar dava números que não batiam com a lista.
        cards = [_ag_decorar(l) for l in _ag_do_dia(cur, dia, filtros)]
        contagens = _ag_contar(cards)
        propostas = _ag_negociacao(cards, dia)

        alvo = AG_ABA_STATUS.get(filtros["status"])
        if alvo:
            cards = [a for a in cards if a["status"] == alvo]

        total = len(cards)
        # O orçamento é buscado só da página exibida: em lote, mas ainda assim
        # uma consulta a mais por card que ninguém vai ver.
        agendamentos = _ag_etapas(_ag_orcamentos(cards[offset:offset + AG_PAGE]))

        orientadores, convenios = _ag_opcoes(cur)
        cal = _ag_calendario(cur, dia, filtros)
    finally:
        cur.close(); conn.close()

    proxima_url = None
    if offset + AG_PAGE < total:
        proxima_url = url_for("agenda.agenda", data=dia.isoformat(),
                              offset=offset + AG_PAGE, **filtros)

    if request.headers.get("X-Partial") == "1":
        html = render_template("agenda/_lista.html", agendamentos=agendamentos,
                               selecionado={"id": None})
        resp = _make_response(html)
        resp.headers["X-Next-Url"] = proxima_url or ""
        return resp

    selecionado = None
    if agendamentos:
        pedido = request.args.get("selecionado", type=int)
        selecionado = next((a for a in agendamentos if a["id"] == pedido), agendamentos[0])
        conn2 = get_mysql_connection(); cur2 = conn2.cursor(dictionary=True)
        try:
            selecionado["historico"] = _ag_historico(cur2, selecionado["id"])
        finally:
            cur2.close(); conn2.close()

    return render_template(
        "agenda/index.html", agendamentos=agendamentos, selecionado=selecionado,
        total=total, proxima_url=proxima_url, filtros=filtros, contagens=contagens,
        abas=[{"chave": c, "label": l, "n": contagens.get(c, 0)} for c, l in AG_ABAS],
        resumo=[
            {"label": "Aguardando", "n": contagens.get("aguardando", 0), "tom": ""},
            {"label": "Em atendimento", "n": contagens.get("em_atendimento", 0), "tom": "info"},
            {"label": "Em negociação", "n": contagens.get("negociacao", 0), "tom": "warn"},
            {"label": "Concluídos", "n": contagens.get("concluido", 0), "tom": "ok"},
            {"label": "Sem confirmação", "n": contagens.get("sem_confirmacao", 0), "tom": "alert"},
        ],
        propostas=propostas,
        data_iso=dia.isoformat(), data_longa=_ag_data_longa(dia), hoje=hoje.isoformat(),
        ontem=(dia - timedelta(days=1)).isoformat(), amanha=(dia + timedelta(days=1)).isoformat(),
        proximo_livre="", orientadores=orientadores, convenios=convenios, **cal)


@bp.route('/agenda/<int:id>/detalhe')
@login_required
def detalhe(id):
    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""SELECT a.*, s.PacienteNome, s.PacienteID, s.PacienteTelefone,
                              s.ProcedimentoNome, s.MedicoNome, s.ConvenioNome, s.Marca,
                              o.OrientadorNome
                         FROM agendamentos a
                         JOIN (SELECT DISTINCT SolicitacaoID, PacienteNome, PacienteID,
                                      PacienteTelefone, ProcedimentoNome, MedicoNome,
                                      ConvenioNome, Marca FROM solicitacoes) s
                           ON s.SolicitacaoID=a.SolicitacaoID
                         LEFT JOIN orientadores o ON o.OrientadorID=a.OrientadorID
                        WHERE a.AgendamentoID=%s""", (id,))
        row = cur.fetchone()
        sel = _ag_decorar(row) if row else None
        if sel:
            sel["historico"] = _ag_historico(cur, id)
            _ag_orcamentos([sel])
            _ag_etapas([sel])
    finally:
        cur.close(); conn.close()
    return render_template("agenda/_detalhe.html", selecionado=sel)


# Ação primária do card → novo StatusAgendamento. 'abrir'/'negociar' não mudam
# status (só abrem ficha/negociação na tela).
AG_ACAO_STATUS = {"confirmar": "Confirmado", "finalizar": "Realizado",
                  "falta": "Não compareceu"}


@bp.route('/agenda/<int:id>/acao', methods=["POST"])
@login_required
def acao_agenda(id):
    acao = (request.form.get("acao") or "").strip()
    novo = AG_ACAO_STATUS.get(acao)
    if not novo:
        flash("Nada a atualizar.")
        return redirect(request.referrer or url_for("agenda.agenda"))
    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        # O botão bloqueado no card é conveniência; a regra tem de valer aqui.
        # Um POST direto (ou uma tela aberta desde antes de concluir) passaria
        # pela tela e reabriria um atendimento encerrado.
        cur.execute("""SELECT StatusAgendamento, NovoAgendamentoID, DevolvidoEm, SolicitacaoID, DataAgendamento
                         FROM agendamentos WHERE AgendamentoID=%s""", (id,))
        atual = cur.fetchone() or {}
        if _ag_status(atual) in ("Concluído", "Reagendado"):
            flash("Atendimento já encerrado: não é possível alterá-lo.", "danger")
            return redirect(request.referrer or url_for("agenda.agenda"))

        # Baixa num atendimento que o sistema já devolveu por falta de baixa (11/12/2026: a M98562 teve o
        # "Realizado" dado no atendimento de 01/12, devolvido em 03/12, e a etapa não andou). Realizado vale
        # enquanto a guia ainda está na agenda (Solicitação Agendada ou Faltou): a devolução deste é desfeita
        # para o desfecho mover a guia, e os agendamentos abertos depois dele são cancelados — senão voltariam
        # a devolver a guia por falta de baixa. Com a guia já em outra etapa, recusa: não mudaria nada.
        if atual.get("DevolvidoEm") and novo == "Realizado":
            cur.execute("""SELECT StatusID FROM autorizacaostatushistorico WHERE SolicitacaoID=%s
                            ORDER BY StatusHistoricoID DESC LIMIT 1""", (atual["SolicitacaoID"],))
            etapa = (cur.fetchone() or {}).get("StatusID")
            quando = atual["DataAgendamento"].strftime("%d/%m/%Y %H:%M") if atual.get("DataAgendamento") else ""
            if etapa not in (2, 18):
                flash(f"O atendimento de {quando} já tinha sido devolvido e a guia seguiu para outra etapa: "
                      f"dar baixa nele não muda nada. Use o atendimento atual da guia.", "danger")
                return redirect(request.referrer or url_for("agenda.agenda"))
            cur.execute("UPDATE agendamentos SET DevolvidoEm=NULL, DevolvidoMotivo=NULL WHERE AgendamentoID=%s", (id,))
            cur.execute("""UPDATE agendamentos SET StatusAgendamento='Cancelado', DevolvidoEm=NOW(),
                                  DevolvidoMotivo='substituido'
                            WHERE SolicitacaoID=%s AND AgendamentoID<>%s AND DevolvidoEm IS NULL
                              AND DataAgendamento > %s""",
                        (atual["SolicitacaoID"], id, atual["DataAgendamento"]))
            if cur.rowcount:
                flash(f"Baixa no atendimento de {quando}: {cur.rowcount} agendamento(s) posterior(es) da guia "
                      f"cancelado(s).")

        cur.execute("UPDATE agendamentos SET StatusAgendamento=%s WHERE AgendamentoID=%s",
                    (novo, id))
        cur.execute("SELECT SolicitacaoID FROM agendamentos WHERE AgendamentoID=%s", (id,))
        r = cur.fetchone()
        try:
            auditar_acao(modulo="Agenda", acao="STATUS_AGENDA",
                         descricao=f"Atendimento marcado como '{novo}' por {_ag_usuario_nome()}.",
                         solicitacao_id=(r or {}).get("SolicitacaoID"),
                         campos={"StatusAgendamento": ["", novo]}, origem="SGC")
        except Exception as e:
            print("[AGENDA] auditoria acao falhou:", e)
        conn.commit()
        flash(f"Atendimento marcado como {novo}.")

        # O desfecho move a etapa da solicitação na hora: realizado segue para
        # Documentação, falta volta para a fila. Sem isto, a pessoa só mudaria
        # de etapa na próxima vez que alguém abrisse Solicitações.
        try:
            from app.utils import retorno_agenda
            quantos, _ = retorno_agenda.aplicar(cur, conn)
            if quantos:
                flash("Etapa da solicitação atualizada automaticamente.")
        except Exception as e:
            print(f"[AGENDA] desfecho -> etapa: {e}")
    except Exception as e:
        conn.rollback(); flash(f"Erro ao atualizar: {e}", "danger")
    finally:
        cur.close(); conn.close()
    return redirect(request.referrer or url_for("agenda.agenda"))


@bp.route('/agenda/<int:id>/proposta', methods=["POST"])
@login_required
def proposta(id):
    flash("Negociação registrada.")
    return redirect(request.referrer or url_for("agenda.agenda"))


@bp.route('/agenda/<int:id>/contato', methods=["POST"])
@login_required
def contato(id):
    texto = (request.form.get("texto") or "").strip()
    canal = (request.form.get("canal") or "").strip()
    if not texto:
        flash("Escreva a tratativa antes de salvar.", "danger")
        return redirect(request.referrer or url_for("agenda.agenda"))
    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        _ag_ensure_contatos(cur)
        cur.execute("SELECT SolicitacaoID FROM agendamentos WHERE AgendamentoID=%s", (id,))
        r = cur.fetchone()
        cur.execute("""INSERT INTO agenda_contatos
                       (AgendamentoID, SolicitacaoID, Texto, Canal, UsuarioNome)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (id, (r or {}).get("SolicitacaoID"), texto, canal, _ag_usuario_nome()))
        conn.commit()
        flash("Tratativa registrada.")
    except Exception as e:
        conn.rollback(); flash(f"Erro ao registrar tratativa: {e}", "danger")
    finally:
        cur.close(); conn.close()
    # Volta para a agenda com este atendimento selecionado (mostra o histórico).
    destino = request.referrer or url_for("agenda.agenda")
    sep = "&" if "?" in destino else "?"
    if "selecionado=" not in destino:
        destino = f"{destino}{sep}selecionado={id}"
    return redirect(destino)


@bp.route('/agenda/<int:id>/historico')
@login_required
def historico_agenda(id):
    return redirect(url_for("agenda.agenda", selecionado=id))


@bp.route('/agenda/<int:id>/anexos')
@login_required
def anexos_agenda(id):
    return redirect(url_for("agenda.agenda", selecionado=id))


@bp.route('/agenda/<int:id>/reagendar')
@login_required
def reagendar_agenda(id):
    return redirect(url_for("agenda.agenda", selecionado=id))


@bp.route('/agenda/imprimir')
@login_required
def imprimir_lista():
    return redirect(url_for("agenda.agenda", data=request.args.get("data")))


@bp.route('/agenda/nova')
@login_required
def nova_agenda():
    return redirect(url_for("agenda.agenda"))
