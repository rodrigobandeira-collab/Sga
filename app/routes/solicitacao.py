from datetime import datetime
import os

from flask import (Blueprint, render_template, request, redirect, url_for,
                   flash, jsonify, session, make_response)
from app.utils.decorators import login_required, perfil_required, bloquear_perfil_sus
from app.utils.database import get_mysql_connection
from app.utils.convenios import filtro_sql as filtro_convenios
from app.utils.sus import aplicar_filtro_sus, adicionar_filtro_sus_where_clause
from app.services.helpers import (calcular_duracao_etapas,
                                  calcular_duracao_etapas_em_lote,
                                  contar_comentarios_em_lote,
                                  formatar_espera)

bp = Blueprint('solicitacao', __name__)


def _garante_autorizacao(cur, cur_check, solicitacao_id, status_historico_id, status_id, comentario):
    """Cria a linha de estado atual em `autorizacao` se ainda não existir.

    A tela move o status por AutorizacaoID (SELECT ... FROM autorizacao WHERE
    AutorizacaoID=...). Solicitações geradas direto (sem passar pela agenda)
    ficavam só com histórico e sem essa linha — e então não saíam do lugar.
    Este helper garante a linha na criação. Idempotente. Lê por `cur_check`
    (cursor separado, evita 'Unread result') e grava por `cur`.
    """
    cur_check.execute("SELECT 1 FROM autorizacao WHERE SolicitacaoID = %s LIMIT 1", (solicitacao_id,))
    if cur_check.fetchone():
        return
    cur.execute("""
        INSERT INTO autorizacao (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
        VALUES (%s, %s, %s, NOW(), %s)
    """, (solicitacao_id, status_historico_id, status_id, comentario))


def _extrair_filtros_solicitacao():
    """Retorna (filtros_empresa, filtros_medico, filtros_marca, filtros_convenio) da request."""
    empresa = [x.strip() for x in request.args.getlist("empresa") if x and str(x).strip()]
    medico = [x.strip() for x in request.args.getlist("medico") if x and str(x).strip()]
    marca = [x.strip() for x in request.args.getlist("marca") if x and str(x).strip()]
    convenio = [x.strip() for x in request.args.getlist("convenio") if x and str(x).strip()]
    return empresa, medico, marca, convenio


def _montar_filtros_base(placeholders_marcas, marcas_permitidas, filtros_empresa, filtros_medico, filtros_marca, filtros_convenio, medico_modo_nome=None):
    """Monta fragmento FROM/WHERE e params com filtros 'somados' (como autorização).
    Se medico_modo_nome for informado (modo médico), filtra apenas solicitações desse médico."""
    from app.utils.sus import usuario_tem_acesso_sus, usuario_tem_apenas_sus, usuario_tem_perfil_sus, SUS_CONVENIO_CODS, SUS_MARCA
    tem_perfil_sus = usuario_tem_perfil_sus()
    tem_acesso_sus = usuario_tem_acesso_sus()
    tem_apenas_sus = usuario_tem_apenas_sus()
    
    print(f"[SOLICITACAO] _montar_filtros_base - tem_perfil_sus: {tem_perfil_sus}, tem_acesso_sus: {tem_acesso_sus}, tem_apenas_sus: {tem_apenas_sus}")
    print(f"[SOLICITACAO] Marcas permitidas: {marcas_permitidas}")
    print(f"[SOLICITACAO] SUS_CONVENIO_CODS: {SUS_CONVENIO_CODS}")
    
    # Lógica usando CASE para tratar SUS como marca:
    # SUS é tratado como marca via CASE WHEN ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE Marca END
    # 1. PERFIL SUS: mostra SUS + outras marcas permitidas
    # 2. APENAS SUS (marca): mostra apenas SUS
    # 3. SUS (marca) + outras marcas: mostra SUS + outras marcas
    # 4. NÃO tem SUS: mostra apenas marcas permitidas, excluindo SUS
    
    # Monta CASE para tratar SUS como marca
    case_marca = "CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END"
    
    # IMPORTANTE: Usuários com MARCA SUS têm acesso completo igual a PERFIL SUS
    if tem_perfil_sus or (tem_acesso_sus and not tem_apenas_sus):
        # Caso especial: PERFIL SUS ou MARCA SUS + outras marcas - mostra SUS + outras marcas permitidas
        outras_marcas = [m for m in marcas_permitidas if m.upper() != 'SUS']
        if outras_marcas:
            # SUS (perfil ou marca) + outras marcas: inclui 'SUS' nas marcas permitidas
            marcas_filtro = ['SUS'] + outras_marcas
            placeholders = ','.join(['%s'] * len(marcas_filtro))
            where_marca = f"WHERE ({case_marca}) IN ({placeholders})"
            params = marcas_filtro
            tipo_acesso = "PERFIL SUS" if tem_perfil_sus else "MARCA SUS"
            print(f"[SOLICITACAO] ✅ {tipo_acesso} - MarcaCalculada IN: {marcas_filtro}")
        else:
            # Apenas SUS (perfil ou marca)
            where_marca = f"WHERE ({case_marca}) = 'SUS'"
            params = []
            tipo_acesso = "PERFIL SUS" if tem_perfil_sus else "MARCA SUS"
            print(f"[SOLICITACAO] ✅ {tipo_acesso} - apenas MarcaCalculada = 'SUS'")
    elif tem_acesso_sus and tem_apenas_sus:
        # Caso 1: APENAS SUS (marca) - mostra apenas SUS
        # IMPORTANTE: Filtra diretamente por ConvenioCod para garantir que todas as solicitações SUS apareçam
        where_marca = f"WHERE s.ConvenioCod IN (%s, %s, %s, %s)"
        params = [129, 130, 131, 132]
        print(f"[SOLICITACAO] ✅ Caso 1: APENAS SUS (marca) - ConvenioCod IN (129,130,131,132)")
    else:
        # Caso 3: NÃO tem SUS - mostra apenas marcas permitidas (sem SUS)
        placeholders = ','.join(['%s'] * len(marcas_permitidas))
        where_marca = f"WHERE ({case_marca}) IN ({placeholders})"
        params = list(marcas_permitidas)
        print(f"[SOLICITACAO] ❌ Caso 3: NÃO SUS - MarcaCalculada IN: {marcas_permitidas}")
    
    # Para usuários SUS, não aplica filtro de agendamento (mostra todas as solicitações SUS)
    # Para outros usuários, mantém o filtro original
    condicao_agendamento = ""
    if tem_acesso_sus and tem_apenas_sus:
        # Usuário SUS: mostra todas as solicitações SUS, independente de agendamento
        condicao_agendamento = ""
        print(f"[SOLICITACAO] Usuário SUS - não aplicando filtro de agendamento")
    else:
        # Usuário não-SUS ou SUS+marcas: aplica filtro de agendamento original
        condicao_agendamento = """
          AND (
              NOT EXISTS (
                  SELECT 1
                  FROM agendamentos a
                  WHERE a.SolicitacaoID = s.SolicitacaoID
                    AND a.StatusAgendamento <> 'Cancelado'
              )
              OR h.StatusID = 18
              OR h.StatusID IS NULL
          )
        """
        print(f"[SOLICITACAO] Usuário não-SUS - aplicando filtro de agendamento")

    # Cards SUS: exibir apenas com status Solicitação Recebida (StatusID = 1)
    condicao_status_sus = " AND (s.ConvenioCod NOT IN (129, 130, 131, 132) OR h.StatusID = 1)"

    # Convênios desmarcados em Configurações › Convênios somem da tela. Entra
    # aqui, na base compartilhada, e não em cada consulta: a lista e os
    # contadores precisam contar a mesma coisa.
    condicao_convenios = filtro_convenios("s")
    
    base = f"""
        FROM solicitacoes s
        LEFT JOIN autorizacaostatushistorico h
            ON h.SolicitacaoID = s.SolicitacaoID
            AND h.Posicao = (
                SELECT MAX(h2.Posicao)
                FROM autorizacaostatushistorico h2
                WHERE h2.SolicitacaoID = s.SolicitacaoID
            )
        LEFT JOIN statusautorizacao sa ON sa.StatusID = h.StatusID
        {where_marca}{condicao_agendamento}{condicao_status_sus}{condicao_convenios}
    """
    print(f"[SOLICITACAO] ========== QUERY BASE COMPLETA ==========")
    print(f"[SOLICITACAO] FROM/WHERE: {base}")
    print(f"[SOLICITACAO] Params: {params}")
    print(f"[SOLICITACAO] ========================================")

    def add_in(campo, vals):
        nonlocal base, params
        if not vals:
            return
        ph = ",".join(["%s"] * len(vals))
        base += f" AND s.{campo} IN ({ph})"
        params.extend(vals)

    add_in("EmpresaNome", filtros_empresa)
    # Modo médico: filtra apenas solicitações do médico vinculado ao usuário
    if medico_modo_nome:
        base += " AND s.MedicoNome = %s"
        params.append(medico_modo_nome)
    else:
        add_in("MedicoNome", filtros_medico)
    # Filtro de marca manual não aplica aqui, pois já está no CASE do WHERE base
    # Se filtros_marca foi selecionado manualmente, aplica sobre o CASE
    if filtros_marca:
        case_marca_filtro = "CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END"
        ph_filtro = ",".join(["%s"] * len(filtros_marca))
        base += f" AND ({case_marca_filtro}) IN ({ph_filtro})"
        params.extend(filtros_marca)
    add_in("ConvenioNome", filtros_convenio)
    
    # Não precisa aplicar filtro SUS novamente aqui, já foi aplicado acima via CASE
    
    # Não precisa aplicar filtro SUS novamente aqui, já foi aplicado acima conforme a lógica
    print(f"[SOLICITACAO] Query base montada. Total de params: {len(params)}")
    print(f"[SOLICITACAO] WHERE clause: {where_marca[:300]}...")
    
    return base, params


# -------------------------
# API filtros (atualizar dropdowns ao selecionar filtro — igual autorização)
# -------------------------
@bp.route("/solicitacao/api/filtros")
@login_required
def solicitacao_api_filtros():
    marcas_permitidas = session.get("marcas_permitidas", [])
    if not marcas_permitidas:
        return jsonify(medicos=[], convenios=[], empresas=[], marcas=[])

    filtros_empresa, filtros_medico, filtros_marca, filtros_convenio = _extrair_filtros_solicitacao()
    medico_modo_nome = None
    if session.get("tipo_usuario") == "medico":
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute("""
                SELECT m.MedicoNome FROM usuario_medico um
                LEFT JOIN medicos m ON m.MedicoCod = um.MedicoCod
                WHERE um.UsuarioID = %s
            """, (session.get("usuario_id"),))
            r = cur.fetchone()
            medico_modo_nome = r.get("MedicoNome") if r else session.get("user", {}).get("Nome", "")
        finally:
            cur.close()
            conn.close()

    placeholders_marcas = ",".join(["%s"] * len(marcas_permitidas))
    filtros_base, base_params = _montar_filtros_base(
        placeholders_marcas, marcas_permitidas,
        filtros_empresa, filtros_medico, filtros_marca, filtros_convenio,
        medico_modo_nome=medico_modo_nome
    )

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(f"SELECT DISTINCT s.EmpresaNome {filtros_base} AND s.EmpresaNome IS NOT NULL", base_params)
        empresas = [r["EmpresaNome"] for r in cur.fetchall() if r.get("EmpresaNome")]
        cur.execute(f"SELECT DISTINCT s.MedicoNome {filtros_base} AND s.MedicoNome IS NOT NULL", base_params)
        medicos = [r["MedicoNome"] for r in cur.fetchall() if r.get("MedicoNome")]
        cur.execute(f"SELECT DISTINCT s.Marca {filtros_base} AND s.Marca IS NOT NULL", base_params)
        marcas_data = [r["Marca"] for r in cur.fetchall() if r.get("Marca")]
        marcas = sorted(set(marcas_permitidas) | set(marcas_data))
        cur.execute(f"SELECT DISTINCT s.ConvenioNome {filtros_base} AND s.ConvenioNome IS NOT NULL", base_params)
        convenios = [r["ConvenioNome"] for r in cur.fetchall() if r.get("ConvenioNome")]
        return jsonify(medicos=medicos, convenios=convenios, empresas=empresas, marcas=marcas)
    finally:
        cur.close()
        conn.close()


# -------------------------
# Página para visualizar solicitações
# -------------------------
# Limite de espera para marcar uma solicitação como atrasada. O handoff pede
# que seja configurável; por ora vem do ambiente, com o padrão 20 que ele define.
def _status_inicial():
    """Nome do status em que a solicitação nasce, em minúsculas.

    Sai do banco (o menor StatusID de statusautorizacao) em vez de ficar fixo no
    código, porque a numeração já mudou uma vez. SGC_STATUS_INICIAL sobrepõe.
    """
    forcado = os.environ.get("SGC_STATUS_INICIAL")
    if forcado:
        return forcado.strip().lower()
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT StatusNome FROM statusautorizacao ORDER BY StatusID LIMIT 1")
        linha = cur.fetchone()
        cur.close()
        conn.close()
        if linha and linha.get("StatusNome"):
            return linha["StatusNome"].strip().lower()
    except Exception as e:
        print(f"[SOLICITACAO] Aviso ao ler status inicial: {e}")
    return "solicitação recebida"


def _limite_urgencia():
    try:
        return int(os.environ.get("SGC_URGENT_HOURS", "20"))
    except ValueError:
        return 20


def _variante_status(nome):
    """Qual chip usar para o status. Só o que exige ação da equipe recebe cor."""
    n = (nome or "").lower()
    if "aguardando" in n or "pend" in n or "análise" in n or "analise" in n:
        return "warn"
    if "negad" in n or "cancel" in n or "faltou" in n:
        return "alert"
    if "realizad" in n or "autorizad" in n or "liberad" in n:
        return "mute"
    return "info"


@bp.route('/solicitacao')
@login_required
@bloquear_perfil_sus
def solicitacao():
    print(f"[SOLICITACAO] Rota /solicitacao chamada")
    print(f"[SOLICITACAO] Usuario ID: {session.get('usuario_id')}")
    print(f"[SOLICITACAO] Perfil ID: {session.get('perfil_id')}")
    
    data_inicio = request.args.get("data_inicio")
    data_fim = request.args.get("data_fim")
    filtros_empresa, filtros_medico, filtros_marca, filtros_convenio = _extrair_filtros_solicitacao()

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    marcas_permitidas = session.get('marcas_permitidas', [])
    print(f"[SOLICITACAO] Marcas permitidas: {marcas_permitidas}")
    
    if not marcas_permitidas:
        print("[SOLICITACAO] ERRO: Usuario sem marcas associadas")
        flash("Usuário sem marcas associadas.", "error")
        return redirect(url_for('auth.logout'))

    # Modo médico: apenas solicitações do médico vinculado ao usuário
    medico_modo_nome = None
    tipo_usuario = session.get("tipo_usuario", "comum")
    if tipo_usuario == "medico":
        cursor.execute("""
            SELECT m.MedicoNome
            FROM usuario_medico um
            LEFT JOIN medicos m ON m.MedicoCod = um.MedicoCod
            WHERE um.UsuarioID = %s
        """, (session.get("usuario_id"),))
        medico_row = cursor.fetchone()
        if medico_row and medico_row.get("MedicoNome"):
            medico_modo_nome = medico_row["MedicoNome"]
        else:
            medico_modo_nome = session.get("user", {}).get("Nome", "").strip()

    placeholders_marcas = ','.join(['%s'] * len(marcas_permitidas))
    filtros_base, base_params = _montar_filtros_base(
        placeholders_marcas, marcas_permitidas,
        filtros_empresa, filtros_medico, filtros_marca, filtros_convenio,
        medico_modo_nome=medico_modo_nome
    )

    # ============================================
    # 🔹 Lista (com filtros somados)
    # ============================================
    try:
        from app.utils.sus import usuario_tem_acesso_sus, SUS_CONVENIO_CODS, SUS_MARCA
        tem_acesso_sus = usuario_tem_acesso_sus()
        print(f"[SOLICITACAO] ========== DEBUG SUS ==========")
        print(f"[SOLICITACAO] Usuário tem acesso SUS: {tem_acesso_sus}")
        print(f"[SOLICITACAO] Perfil ID: {session.get('perfil_id')}")
        print(f"[SOLICITACAO] Marcas permitidas: {marcas_permitidas}")
        print(f"[SOLICITACAO] SUS_CONVENIO_CODS: {SUS_CONVENIO_CODS}")
        print(f"[SOLICITACAO] SUS_MARCA: {SUS_MARCA}")
        
        query = f"SELECT s.*, COALESCE(sa.StatusNome, 'Sem Status') AS StatusNome, h.StatusHistoricoID {filtros_base} ORDER BY s.Data_Sincronizacao DESC LIMIT 0, 1000"
        print(f"[SOLICITACAO] ========== QUERY COMPLETA SOLICITACAO ==========")
        print(f"[SOLICITACAO] {query}")
        print(f"[SOLICITACAO] Params ({len(base_params)}): {base_params}")
        print(f"[SOLICITACAO] ===============================================")
        cursor.execute(query, base_params)
        consultas = cursor.fetchall()
        print(f"[SOLICITACAO] ✅ Consultas encontradas: {len(consultas)}")
        
        # Debug: verificar algumas solicitações retornadas
        if consultas:
            for i, c in enumerate(consultas[:5]):  # Mostra as 5 primeiras
                print(f"[SOLICITACAO] Solicitação {i+1} - SolicitacaoID: {c.get('SolicitacaoID')}, ConvenioCod: {c.get('ConvenioCod')}, Marca: {c.get('Marca')}, ConvenioNome: {c.get('ConvenioNome')}")
        else:
            print(f"[SOLICITACAO] ⚠️ NENHUMA solicitação retornada!")
            # Debug: verificar se existem solicitações SUS no banco (apenas por ConvenioCod)
            cursor.execute("""
                SELECT COUNT(*) as total 
                FROM solicitacoes 
                WHERE ConvenioCod IN (%s, %s, %s, %s)
            """, SUS_CONVENIO_CODS)
            total_sus = cursor.fetchone()
            print(f"[SOLICITACAO] Total de solicitações SUS no banco (ConvenioCod IN {SUS_CONVENIO_CODS}): {total_sus.get('total', 0) if total_sus else 0}")
        print(f"[SOLICITACAO] ==============================")
    except Exception as e:
        print(f"[SOLICITACAO] ERRO na query: {e}")
        import traceback
        traceback.print_exc()
        cursor.close()
        conn.close()
        flash(f"Erro ao buscar solicitações: {str(e)}", "error")
        return redirect(url_for('core.index'))

    # ============================================
    # 🔹 Opções dos filtros (somadas)
    # ============================================
    try:
        cursor.execute(f"SELECT DISTINCT s.EmpresaNome {filtros_base} AND s.EmpresaNome IS NOT NULL", base_params)
        empresas = [r['EmpresaNome'] for r in cursor.fetchall() if r.get('EmpresaNome')]
        cursor.execute(f"SELECT DISTINCT s.MedicoNome {filtros_base} AND s.MedicoNome IS NOT NULL", base_params)
        medicos = [r['MedicoNome'] for r in cursor.fetchall() if r.get('MedicoNome')]
        cursor.execute(f"SELECT DISTINCT s.Marca {filtros_base} AND s.Marca IS NOT NULL", base_params)
        marcas_data = [r['Marca'] for r in cursor.fetchall() if r.get('Marca')]
        marcas = sorted(set(marcas_permitidas) | set(marcas_data))
        cursor.execute(f"SELECT DISTINCT s.ConvenioNome {filtros_base} AND s.ConvenioNome IS NOT NULL", base_params)
        convenios = [r['ConvenioNome'] for r in cursor.fetchall() if r.get('ConvenioNome')]
    except Exception as e:
        print(f"[SOLICITACAO] ERRO ao buscar filtros: {e}")
        import traceback
        traceback.print_exc()
        empresas = []
        medicos = []
        marcas = marcas_permitidas
        convenios = []

    # ============================================
    # 🔹 Agrupamento
    # ============================================
    agrupadas = {}
    print(f"[SOLICITACAO] Total de consultas retornadas: {len(consultas)}")
    for c in consultas:
        if isinstance(c.get('DataSolicitacao'), datetime):
            c['DataSolicitacao_str'] = c['DataSolicitacao'].strftime('%d/%m/%Y')
        else:
            c['DataSolicitacao_str'] = str(c.get('DataSolicitacao') or '')

        key = (c['PacienteID'], c['SolicitacaoID'])
        if key not in agrupadas:
            agrupadas[key] = {
                'PacienteID': c['PacienteID'],
                'PacienteNome': c['PacienteNome'],
                'StatusNome': c.get('StatusNome', 'Sem Status'),
                'SolicitacaoID': c['SolicitacaoID'],
                'EmpresaNome': c['EmpresaNome'],
                'Marca': c['Marca'],
                'MedicoNome': c['MedicoNome'],
                'ConvenioNome': c['ConvenioNome'],
                'ConvenioCod': c.get('ConvenioCod'),  # Adiciona ConvenioCod para verificar se é SUS
                'Procedimentos': [c.get('ProcedimentoNome', '')] if c.get('ProcedimentoNome') else [],
                'Lateralidade': c.get('Lateralidade', ''),
                'PacienteTelefone': c.get('PacienteTelefone', ''),
                'DataSolicitacao': c['DataSolicitacao'],
                'DataSolicitacao_str': c['DataSolicitacao_str'],
                'Data_Sincronizacao': c.get('Data_Sincronizacao'),
                'StatusHistoricoID': c.get('StatusHistoricoID')
            }
        else:
            if c.get('ProcedimentoNome'):
                agrupadas[key]['Procedimentos'].append(c['ProcedimentoNome'])
    
    print(f"[SOLICITACAO] Total de solicitações agrupadas: {len(agrupadas)}")

    # ============================================
    # 🔹 Comentários e duração
    # ============================================
    try:
        # Duas queries no total, em vez de duas por solicitação. Com 38 linhas
        # eram 76 idas ao banco; o custo antes crescia junto com a lista.
        comentarios = contar_comentarios_em_lote(
            [c['StatusHistoricoID'] for c in agrupadas.values()], cursor)
        duracoes = calcular_duracao_etapas_em_lote(
            [c['SolicitacaoID'] for c in agrupadas.values()], cursor)

        for c in agrupadas.values():
            c['ComentariosCount'] = comentarios.get(c['StatusHistoricoID'], 0)
            duracao_atual, tempo_total, espera_horas = duracoes.get(
                c['SolicitacaoID'], ("-", "-", None))
            c['DuracaoAtual'] = duracao_atual or 0
            c['TempoTotal'] = tempo_total or 0
            c['EsperaHoras'] = espera_horas
    except Exception as e:
        print(f"[SOLICITACAO] ERRO ao calcular comentários/duração: {e}")
        import traceback
        traceback.print_exc()
        # Define valores padrão em caso de erro
        for c in agrupadas.values():
            c['ComentariosCount'] = 0
            c['DuracaoAtual'] = 0
            c['TempoTotal'] = 0
    finally:
        cursor.close()
        conn.close()

    # ============================================
    # 🔹 Ordenação
    # ============================================
    # A tela de Solicitações é a fila de entrada: mostra o que ainda não foi
    # encaminhado. Assim que "Autorizar agora" leva a solicitação para
    # Documentação — ou qualquer outra etapa —, ela passa a viver em
    # /autorizacao, e repeti-la aqui faria a mesma pessoa aparecer em duas
    # listas, sem saber em qual agir.
    status_inicial = _status_inicial()
    agrupadas = {k: v for k, v in agrupadas.items()
                 if (v.get('StatusNome') or '').strip().lower() == status_inicial}

    # Busca única sobre paciente, prontuário e nº da solicitação — hoje a tela só
    # pesquisava por paciente (README, "Interações e estado").
    #
    # O filtro roda sobre o conjunto já agrupado, e não no SQL, porque o WHERE
    # desta rota é montado em _montar_filtros_base junto com as regras de marca,
    # SUS e modo médico, e enfiar mais uma condição ali arriscaria essas regras.
    # Com o volume atual não pesa; se a tabela crescer, o lugar certo é o SQL.
    termo = (request.args.get('busca') or '').strip().lower()
    if termo:
        def _casa(c):
            return (termo in (c.get('PacienteNome') or '').lower()
                    or termo in str(c.get('PacienteID') or '').lower()
                    or termo in str(c.get('SolicitacaoID') or '').lower())
        agrupadas = {k: v for k, v in agrupadas.items() if _casa(v)}

    # Ordenação padrão do handoff: maior espera primeiro. Quem não tem
    # histórico (espera desconhecida) vai para o fim, não para o topo.
    agrupadas_ordenadas = dict(
        sorted(
            agrupadas.items(),
            key=lambda x: (x[1].get('EsperaHoras') is None,
                           -(x[1].get('EsperaHoras') or 0)),
        )
    )

    # ------------------------------------------------------------------
    # Apresentação — calculada aqui, e não no Jinja (PADROES.md §6)
    # ------------------------------------------------------------------
    urgent_hours = _limite_urgencia()
    for c in agrupadas_ordenadas.values():
        horas = c.get('EsperaHoras')
        c['IsUrgente'] = horas is not None and horas >= urgent_hours
        # Escala de segundos a dias — a mesma da tela de Autorização.
        c['EsperaFmt'] = formatar_espera(horas * 3600) if horas is not None else "—"
        c['StatusVariant'] = _variante_status(c.get('StatusNome'))
        c['Unidade'] = " · ".join(x for x in (c.get('EmpresaNome'), c.get('Marca')) if x)

    total_urgentes = sum(1 for c in agrupadas_ordenadas.values() if c['IsUrgente'])
    total_procedimentos = sum(len(c.get('Procedimentos') or [])
                              for c in agrupadas_ordenadas.values())

    # cards | table — querystring vence, senão o cookie, senão cards
    view = request.args.get('view')
    if view not in ('cards', 'table'):
        view = request.cookies.get('sgc_view')
    if view not in ('cards', 'table'):
        view = 'cards'

    # As abas Pendentes / Agendadas / Encaixes / Todas foram removidas: esta tela
    # consulta apenas o status inicial (ver _status_inicial), então TODA
    # solicitação caía em "Pendentes" e as outras três ficavam permanentemente
    # em zero. Uma aba que nunca tem conteúdo não é um filtro, é ruído.
    total_solicitacoes = len(agrupadas_ordenadas)

    # ============================================
    # 🔹 Retorno ao template (agora com datas!)
    # ============================================
    print(f"[SOLICITACAO] Renderizando template com {len(agrupadas_ordenadas)} solicitações agrupadas")
    resposta = make_response(render_template(
        'solicitacoes.html',
        agrupadas=agrupadas_ordenadas,
        empresas=empresas,
        medicos=medicos,
        marcas=marcas,
        convenios=convenios,
        data_inicio=data_inicio,
        data_fim=data_fim,
        view=view,
        total_solicitacoes=total_solicitacoes,
        total_urgentes=total_urgentes,
        total_procedimentos=total_procedimentos,
        urgent_hours=urgent_hours,
        busca=request.args.get('busca', ''),
        sync=__import__('app.utils.sync_info', fromlist=['info_sincronizacao']).info_sincronizacao('cirurgia'),
    ))
    # Guarda a preferência de visualização por usuário (PADROES.md §6).
    if request.args.get('view') in ('cards', 'table'):
        resposta.set_cookie('sgc_view', view, max_age=60 * 60 * 24 * 365,
                            samesite='Lax')
    return resposta


# -------------------------
# editar solicitação
# -------------------------
@bp.route("/obter_solicitacao/<solic_id>")
def obter_solicitacao(solic_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)

    try:
        # 🔹 Busca por SolicitacaoID (agora VARCHAR)
        cur.execute("""
            SELECT 
                SolicitacaoID,
                PacienteNome,
                PacienteTelefone,
                ConvenioCod,
                ConvenioNome,
                Lateralidade
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            LIMIT 1
        """, (solic_id,))

        row = cur.fetchone()

        if not row:
            return jsonify({"sucesso": False, "mensagem": "Solicitação não encontrada."})

        return jsonify({
            "sucesso": True,
            "SolicitacaoID": row["SolicitacaoID"],
            "PacienteNome": row["PacienteNome"],
            "PacienteTelefone": row["PacienteTelefone"],
            "ConvenioCod": row["ConvenioCod"],
            "ConvenioNome": row["ConvenioNome"],
            "Lateralidade": row["Lateralidade"],
        })

    except Exception as e:
        print(f"[ERRO] ERRO /obter_solicitacao/{solic_id}: {e}")
        return jsonify({"sucesso": False, "mensagem": str(e)})
    finally:
        cur.close()
        conn.close()


@bp.route("/editar_solicitacao", methods=["POST"])
@login_required
@perfil_required("Solicitacao")
def editar_solicitacao():
    data = request.get_json()
    solicitacao_id = data.get("SolicitacaoID")
    convenio_cod = data.get("ConvenioCod")
    convenio_nome = data.get("ConvenioNome")
    lateralidade = data.get("Lateralidade")
    telefone = data.get("PacienteTelefone")

    convenio_cod = int(convenio_cod) if str(convenio_cod).isdigit() else None

    # ====================================================
    # 🔹 Conexão com cursor buffered (evita Unread result found)
    # ====================================================
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)

    try:
        # ====================================================
        # 👤 Identificar usuário logado (mesmo padrão global)
        # ====================================================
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
            cur.execute("SET @usuario_id = %s", (usuario_id,))
            print(f"👤 Usuário identificado: {usuario_nome} (ID={usuario_id})")
        else:
            print("[AVISO] Nenhum usuário logado detectado. Auditoria registrará NULL.")

        # ====================================================
        # 🔍 Buscar dados antigos antes de atualizar
        # ====================================================
        cur.execute("""
            SELECT ConvenioCod, ConvenioNome, Lateralidade, PacienteTelefone
            FROM solicitacoes
            WHERE SolicitacaoID = %s
        """, (solicitacao_id,))
        antigo = cur.fetchone()

        # ====================================================
        # 🔄 Atualiza solicitação
        # ====================================================
        cur.execute("""
            UPDATE solicitacoes
            SET ConvenioCod = %s,
                ConvenioNome = %s,
                Lateralidade = %s,
                PacienteTelefone = %s
            WHERE SolicitacaoID = %s
        """, (convenio_cod, convenio_nome, lateralidade, telefone, solicitacao_id))
        conn.commit()

        print(f"[OK] Solicitação {solicitacao_id} atualizada com sucesso.")

        # ====================================================
        # 🧾 Registrar auditoria manual (somente se houve mudança)
        # ====================================================
        campos_alterados = {}

        if antigo:
            if antigo["ConvenioNome"] != convenio_nome:
                campos_alterados["ConvenioNome"] = [antigo["ConvenioNome"], convenio_nome]
            if antigo["Lateralidade"] != lateralidade:
                campos_alterados["Lateralidade"] = [antigo["Lateralidade"], lateralidade]
            if antigo["PacienteTelefone"] != telefone:
                campos_alterados["Telefone"] = [antigo["PacienteTelefone"], telefone]
        else:
            campos_alterados = {
                "ConvenioNome": ["", convenio_nome],
                "Lateralidade": ["", lateralidade],
                "Telefone": ["", telefone],
            }

        # Só registra auditoria se algo realmente mudou
        if campos_alterados:
            print("🧾 Alterações detectadas, registrando auditoria...")

            # Usa conexão separada para evitar conflito de cursor
            from app.routes.auditoria import auditar_acao
            try:
                auditar_acao(
                    modulo="Solicitacao",
                    acao="EDITAR",
                    descricao=(
                        f"Solicitação {solicitacao_id} editada por {usuario_nome} — "
                        f"alterações: {', '.join(campos_alterados.keys())}."
                    ),
                    solicitacao_id=solicitacao_id,
                    campos=campos_alterados,
                    origem="SGC"
                )
                print(f"🧾 Auditoria registrada para edição da solicitação {solicitacao_id}")
            except Exception as err_audit:
                print(f"[AVISO] Erro ao registrar auditoria da solicitação {solicitacao_id}: {err_audit}")

        return jsonify({"sucesso": True})

    except Exception as e:
        conn.rollback()
        print(f"[ERRO] Erro ao editar solicitação {solicitacao_id}:", e)
        return jsonify({"sucesso": False, "mensagem": str(e)})
    finally:
        cur.close()
        conn.close()


# ======================================================
# 🔹 CLASSIFICAR MARCA (quando Marca não é OFTA, VC, SEOP, IRIS, CEOP)
# ======================================================
MARCAS_CLASSIFICACAO = ["OFTA", "VC", "SEOP", "IRIS", "CEOP"]


@bp.route("/classificar")
@login_required
@perfil_required("Solicitacao")
def classificar_marca_page():
    """Página com solicitações cuja Marca não é OFTA, VC, SEOP, IRIS ou CEOP."""
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    marcas_permitidas = session.get('marcas_permitidas', [])
    if not marcas_permitidas:
        flash("Usuário sem marcas associadas.", "error")
        cursor.close()
        conn.close()
        return redirect(url_for('auth.logout'))

    try:
        marcas_validas = MARCAS_CLASSIFICACAO
        ph_validas = ','.join(['%s'] * len(marcas_validas))

        # Modo médico: apenas solicitações do médico vinculado
        medico_modo_nome = None
        if session.get("tipo_usuario") == "medico":
            cursor.execute("""
                SELECT m.MedicoNome FROM usuario_medico um
                LEFT JOIN medicos m ON m.MedicoCod = um.MedicoCod
                WHERE um.UsuarioID = %s
            """, (session.get("usuario_id"),))
            r = cursor.fetchone()
            medico_modo_nome = r.get("MedicoNome") if r else session.get("user", {}).get("Nome", "")

        where_extra = ""
        params_query = list(marcas_validas)
        if medico_modo_nome:
            where_extra = " AND s.MedicoNome = %s"
            params_query.append(medico_modo_nome)

        query = f"""
            SELECT s.*, COALESCE(sa.StatusNome, 'Sem Status') AS StatusNome, h.StatusHistoricoID
            FROM solicitacoes s
            LEFT JOIN autorizacaostatushistorico h
                ON h.SolicitacaoID = s.SolicitacaoID
                AND h.Posicao = (SELECT MAX(h2.Posicao) FROM autorizacaostatushistorico h2 WHERE h2.SolicitacaoID = s.SolicitacaoID)
            LEFT JOIN statusautorizacao sa ON sa.StatusID = h.StatusID
            WHERE (UPPER(COALESCE(s.Marca,'')) NOT IN ({ph_validas}) OR s.Marca IS NULL OR s.Marca = '')
              AND (s.ConvenioCod NOT IN (129, 130, 131, 132) OR h.StatusID = 1)
              {where_extra}
            ORDER BY s.Data_Sincronizacao DESC
            LIMIT 500
        """
        cursor.execute(query, params_query)
        consultas = cursor.fetchall()
    except Exception as e:
        print(f"[CLASSIFICAR] Erro: {e}")
        import traceback
        traceback.print_exc()
        consultas = []
    finally:
        cursor.close()
        conn.close()

    agrupadas = {}
    for c in consultas:
        if isinstance(c.get('DataSolicitacao'), datetime):
            c['DataSolicitacao_str'] = c['DataSolicitacao'].strftime('%d/%m/%Y')
        else:
            c['DataSolicitacao_str'] = str(c.get('DataSolicitacao') or '')

        key = (c['PacienteID'], c['SolicitacaoID'])
        if key not in agrupadas:
            agrupadas[key] = {
                'PacienteID': c['PacienteID'], 'PacienteNome': c['PacienteNome'],
                'StatusNome': c.get('StatusNome', 'Sem Status'), 'SolicitacaoID': c['SolicitacaoID'],
                'EmpresaNome': c['EmpresaNome'], 'Marca': c['Marca'], 'MedicoNome': c['MedicoNome'],
                'ConvenioNome': c['ConvenioNome'], 'ConvenioCod': c.get('ConvenioCod'),
                'Procedimentos': [c.get('ProcedimentoNome', '')] if c.get('ProcedimentoNome') else [],
                'Lateralidade': c.get('Lateralidade', ''), 'PacienteTelefone': c.get('PacienteTelefone', ''),
                'DataSolicitacao': c['DataSolicitacao'], 'DataSolicitacao_str': c['DataSolicitacao_str'],
                'Data_Sincronizacao': c.get('Data_Sincronizacao'), 'StatusHistoricoID': c.get('StatusHistoricoID')
            }
        elif c.get('ProcedimentoNome'):
            agrupadas[key]['Procedimentos'].append(c['ProcedimentoNome'])

    conn2 = get_mysql_connection()
    cur2 = conn2.cursor(dictionary=True)
    try:
        comentarios = contar_comentarios_em_lote(
            [c['StatusHistoricoID'] for c in agrupadas.values()], cur2)
        duracoes = calcular_duracao_etapas_em_lote(
            [c['SolicitacaoID'] for c in agrupadas.values()], cur2)

        for c in agrupadas.values():
            c['ComentariosCount'] = comentarios.get(c['StatusHistoricoID'], 0)
            duracao, tempo, espera_horas = duracoes.get(c['SolicitacaoID'], ("-", "-", None))
            c['DuracaoAtual'] = duracao or 0
            c['TempoTotal'] = tempo or 0
            c['EsperaHoras'] = espera_horas
    except Exception:
        for c in agrupadas.values():
            c['ComentariosCount'] = 0
            c['DuracaoAtual'] = 0
            c['TempoTotal'] = 0
    finally:
        cur2.close()
        conn2.close()

    lista = sorted(agrupadas.values(), key=lambda x: (x.get('Data_Sincronizacao') or datetime.min), reverse=True)

    return render_template('classificar_marca.html', solicitacoes=lista)


@bp.route("/classificar_marca", methods=["POST"])
@login_required
@perfil_required("Solicitacao")
def classificar_marca():
    """Atualiza a Marca da solicitação para uma das marcas válidas (OFTA, VC, SEOP, IRIS, CEOP)."""
    data = request.get_json()
    solicitacao_id = data.get("SolicitacaoID")
    nova_marca = (data.get("Marca") or "").strip().upper()

    if not solicitacao_id:
        return jsonify({"sucesso": False, "mensagem": "Solicitação não informada."}), 400

    if nova_marca not in MARCAS_CLASSIFICACAO:
        return jsonify({
            "sucesso": False,
            "mensagem": f"Marca inválida. Utilize uma das opções: {', '.join(MARCAS_CLASSIFICACAO)}."
        }), 400

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)

    try:
        usuario_nome = (
            session.get("UsuarioNome")
            or session.get("Nome")
            or (session.get("user", {}) or {}).get("Nome")
            or "Usuário Desconhecido"
        )

        cur.execute("SELECT Marca FROM solicitacoes WHERE SolicitacaoID = %s", (solicitacao_id,))
        antigo = cur.fetchone()
        if not antigo:
            return jsonify({"sucesso": False, "mensagem": "Solicitação não encontrada."}), 404

        marca_antiga = antigo.get("Marca") or ""

        cur.execute("UPDATE solicitacoes SET Marca = %s WHERE SolicitacaoID = %s", (nova_marca, solicitacao_id))
        conn.commit()

        if marca_antiga != nova_marca:
            from app.routes.auditoria import auditar_acao
            try:
                auditar_acao(
                    modulo="Solicitacao",
                    acao="CLASSIFICAR_MARCA",
                    descricao=f"Solicitação {solicitacao_id} classificada de '{marca_antiga}' para '{nova_marca}' por {usuario_nome}.",
                    solicitacao_id=solicitacao_id,
                    campos={"Marca": [marca_antiga, nova_marca]},
                    origem="SGC"
                )
            except Exception as err_audit:
                print(f"[AVISO] Erro ao registrar auditoria classificar_marca: {err_audit}")

        return jsonify({"sucesso": True, "Marca": nova_marca})

    except Exception as e:
        conn.rollback()
        print(f"[ERRO] classificar_marca {solicitacao_id}:", e)
        return jsonify({"sucesso": False, "mensagem": str(e)}), 500
    finally:
        cur.close()
        conn.close()


# ======================================================
# 🔹 SEQUENCIAL PACIENTE EXTERNO (E00001, E00002, ...)
# ======================================================
@bp.route("/sequencial_paciente_externo")
def sequencial_paciente_externo():
    """
    Gera o próximo PacienteID externo no formato:
    E00001, E00002, ..., E99999, E100000, ...
    """
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT MAX(PacienteID)
            FROM solicitacoes
            WHERE PacienteID REGEXP '^E[0-9]+$'
        """)
        row = cur.fetchone()
        max_id = row[0] if row and row[0] else None

        if not max_id:
            novo = "E00001"
        else:
            num = int(max_id[1:]) + 1
            novo = "E" + (str(num).zfill(5) if num < 100000 else str(num))

        return jsonify({"sucesso": True, "PacienteID": novo})
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": str(e)})
    finally:
        cur.close()
        conn.close()


# ======================================================
# 🔹 INSERIR SOLICITAÇÃO EXTERNA (com histórico inicial e auditoria)
# ======================================================
@bp.route("/inserir_solicitacao_externa", methods=["POST"])
@login_required
def inserir_solicitacao_externa():
    """
    Insere uma nova solicitação externa no banco MySQL.
    - Gera SolicitacaoID pai automaticamente (E00001)
    - Gera SolicitacaoProcedID único (P00001, P00002, ...)
    - Cria histórico inicial (StatusID = 1)
    - Aciona triggers automáticas para auditoria
    - Registra auditoria contextual "Inserção Externa"
    """
    data = request.get_json() or {}

    # ======================================================
    # 🔹 LATERALIDADE — tratamento robusto
    # ======================================================
    raw_lat = data.get("Lateralidade")
    if isinstance(raw_lat, dict):
        lateralidade = next(iter(raw_lat.values()), "").strip()
    elif isinstance(raw_lat, (list, tuple)):
        lateralidade = (raw_lat[0] if raw_lat else "").strip()
    else:
        lateralidade = str(raw_lat or "").strip()
    lateralidade = lateralidade[:30]

    # ======================================================
    # 🔹 Dados principais
    # ======================================================
    pac_id = data.get("PacienteID")
    pac_nome = data.get("PacienteNome")
    pac_fone = data.get("PacienteTelefone")
    conv_cod = data.get("ConvenioCod")
    conv_nome = data.get("ConvenioNome")
    procedimentos = data.get("Procedimentos", [])
    if not isinstance(procedimentos, list):
        procedimentos = [procedimentos]
    med_cod = data.get("MedicoCod")
    med_nome = data.get("MedicoNome")
    marca = (data.get("Marca") or "").strip()

    # A marca não pode ir vazia: a lista de solicitações filtra por marca, e um
    # registro sem marca some da tela. Se a tela não mandou (ou mandou vazio),
    # usa a do usuário — quando ele tem uma só, é a dele; senão, MAX DAY OFTALMO.
    if not marca:
        marcas_sessao = [m for m in (session.get("marcas_permitidas") or []) if m and m.upper() != "SUS"]
        if len(marcas_sessao) == 1:
            marca = marcas_sessao[0]
        else:
            marca = next((m for m in marcas_sessao if "MAX DAY OFTALMO" in m.upper()),
                         "MAX DAY OFTALMO")

    emp_cod = 0
    emp_nome = "EXTERNO"

    conv_cod = int(conv_cod) if conv_cod and str(conv_cod).isdigit() else None
    med_cod = int(med_cod) if med_cod and str(med_cod).isdigit() else None

    if not pac_id or not pac_nome or not procedimentos:
        return jsonify({"sucesso": False, "mensagem": "Preencha paciente e procedimento."}), 400

    conn = get_mysql_connection()
    cur = conn.cursor()
    cur_check = conn.cursor()

    try:
        conn.start_transaction()

        # ======================================================
        # 🧩 Define o usuário logado para triggers de auditoria
        # ======================================================
        usuario_id = session.get("usuario_id")
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))
        print(f"👤 Variável @usuario_id definida como {usuario_id or 0} (inserir_solicitacao_externa)")

        # ======================================================
        # 🔸 Gera ID principal (E00001)
        # ======================================================
        cur.execute("""
            SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED))
            FROM solicitacoes
            WHERE SolicitacaoID REGEXP '^E[0-9]+$'
            FOR UPDATE
        """)
        row = cur.fetchone()
        novo_solic_num = (row[0] or 0) + 1
        novo_solic_id = f"E{str(novo_solic_num).zfill(5)}"

        # ======================================================
        # 🔸 Busca último número global de Pxxxxx
        # ======================================================
        cur.execute("""
            SELECT MAX(CAST(SUBSTRING(SolicitacaoProcedID, 2) AS UNSIGNED))
            FROM solicitacoes
            WHERE SolicitacaoProcedID REGEXP '^P[0-9]+$'
            FOR UPDATE
        """)
        row_proc = cur.fetchone()
        ultimo_proc = (row_proc[0] or 0)

        # ======================================================
        # 🔸 Insere procedimentos
        # ======================================================
        for i, p in enumerate(procedimentos, start=1):
            proc_id = p.get("ProcedimentoID")
            proc_nome = p.get("ProcedimentoNome")
            if not proc_id or not proc_nome:
                continue

            novo_proc_num = ultimo_proc + i
            novo_solic_proced_id = f"P{str(novo_proc_num).zfill(5)}"

            cur.execute("""
                INSERT INTO solicitacoes (
                    SolicitacaoID,
                    SolicitacaoProcedID,
                    DataSolicitacao,
                    PacienteID,
                    PacienteNome,
                    PacienteTelefone,
                    ProcedimentoID,
                    ProcedimentoNome,
                    Lateralidade,
                    MedicoCod,
                    MedicoNome,
                    ConvenioCod,
                    ConvenioNome,
                    EmpresaCod,
                    EmpresaNome,
                    Marca,
                    CirurgiaISN
                )
                VALUES (
                    %s, %s, NOW(), %s, %s, %s,
                    %s, %s, %s,
                    %s, %s,
                    %s, %s,
                    %s, %s,
                    %s, NULL
                )
            """, (
                novo_solic_id,
                novo_solic_proced_id,
                pac_id,
                pac_nome,
                pac_fone,
                str(proc_id),
                proc_nome,
                lateralidade,
                med_cod,
                med_nome,
                conv_cod,
                conv_nome,
                emp_cod,
                emp_nome,
                marca
            ))

        # ======================================================
        # 🔸 Cria histórico inicial (StatusID = 1)
        # ======================================================
        cur_check.execute("""
            SELECT 1 FROM autorizacaostatushistorico WHERE SolicitacaoID = %s
        """, (novo_solic_id,))
        if not cur_check.fetchone():
            cur.execute("""
                INSERT INTO autorizacaostatushistorico
                    (SolicitacaoID, StatusID, Comentario, PendenciaID, DataRegistro, Posicao, DuracaoAnteriorSegundos)
                VALUES (%s, 1, 'Status inicial criado automaticamente (inserção externa)', NULL, NOW(), 1, NULL)
            """, (novo_solic_id,))
            # Cria também a linha de estado atual em `autorizacao` (espelho do
            # histórico). Sem ela, a tela não consegue mover o status depois
            # (o move é feito por AutorizacaoID).
            _garante_autorizacao(cur, cur_check, novo_solic_id, cur.lastrowid, 1,
                                 'Status inicial criado automaticamente (inserção externa)')

        # ======================================================
        # 🔹 Auditoria contextual (registro extra)
        # ======================================================
        cur.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Solicitacao', 'INSERT',
                    CONCAT('Solicitação externa criada automaticamente por ',
                           IFNULL(%s, 'Sistema'),
                           ' em ', NOW()), 'SGC')
        """, (novo_solic_id, usuario_id, session.get("usuario_nome")))

        # ======================================================
        # 🔸 Finaliza
        # ======================================================
        conn.commit()
        print(f"[OK] Solicitação externa {novo_solic_id} criada com histórico inicial e auditoria registrada.")

        return jsonify({
            "sucesso": True,
            "mensagem": f"Solicitação externa {novo_solic_id} inserida com sucesso!",
            "SolicitacaoID": novo_solic_id
        })

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao inserir solicitação externa:", e)
        return jsonify({"sucesso": False, "mensagem": f"Erro ao inserir solicitação: {e}"}), 500

    finally:
        cur.close()
        cur_check.close()
        conn.close()


# ======================================================
# 🔹 INSERIR SOLICITAÇÃO SUS (com histórico inicial e auditoria)
# ======================================================
@bp.route("/inserir_solicitacao_sus", methods=["POST"])
@login_required
def inserir_solicitacao_sus():
    """
    Insere uma nova solicitação SUS no banco MySQL.
    - Gera SolicitacaoID pai automaticamente (S00001)
    - Gera SolicitacaoProcedID único (P00001, P00002, ...)
    - Cria histórico inicial (StatusID = 1)
    - Aciona triggers automáticas para auditoria
    - Registra auditoria contextual "Inserção SUS"
    - Marca fixa como SUS
    - Permite selecionar empresa
    """
    data = request.get_json() or {}

    # ======================================================
    # 🔹 LATERALIDADE — tratamento robusto
    # ======================================================
    raw_lat = data.get("Lateralidade")
    if isinstance(raw_lat, dict):
        lateralidade = next(iter(raw_lat.values()), "").strip()
    elif isinstance(raw_lat, (list, tuple)):
        lateralidade = (raw_lat[0] if raw_lat else "").strip()
    else:
        lateralidade = str(raw_lat or "").strip()
    lateralidade = lateralidade[:30]

    # ======================================================
    # 🔹 Dados principais
    # ======================================================
    pac_id = data.get("PacienteID")
    pac_nome = data.get("PacienteNome")
    pac_fone = data.get("PacienteTelefone")
    conv_cod = data.get("ConvenioCod")
    conv_nome = data.get("ConvenioNome") or "SUS"
    procedimentos = data.get("Procedimentos", [])
    if not isinstance(procedimentos, list):
        procedimentos = [procedimentos]
    med_cod = data.get("MedicoCod")
    med_nome = data.get("MedicoNome")
    marca = "SUS"  # Fixo como SUS
    
    emp_cod = data.get("EmpresaCod")
    emp_nome = data.get("EmpresaNome")

    # Validação: ConvenioCod deve ser um dos SUS (129, 130, 131, 132)
    conv_cod = int(conv_cod) if conv_cod and str(conv_cod).isdigit() else None
    if conv_cod not in [129, 130, 131, 132]:
        return jsonify({"sucesso": False, "mensagem": "Convênio deve ser SUS (129, 130, 131 ou 132)."}), 400
    
    med_cod = int(med_cod) if med_cod and str(med_cod).isdigit() else None
    emp_cod = int(emp_cod) if emp_cod and str(emp_cod).isdigit() else None

    if not pac_id or not pac_nome or not procedimentos:
        return jsonify({"sucesso": False, "mensagem": "Preencha paciente e procedimento."}), 400

    if not emp_cod or not emp_nome:
        return jsonify({"sucesso": False, "mensagem": "Selecione uma empresa."}), 400

    conn = get_mysql_connection()
    cur = conn.cursor()
    cur_check = conn.cursor()

    try:
        conn.start_transaction()

        # ======================================================
        # 🧩 Define o usuário logado para triggers de auditoria
        # ======================================================
        usuario_id = session.get("usuario_id")
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))
        print(f"👤 Variável @usuario_id definida como {usuario_id or 0} (inserir_solicitacao_sus)")

        # ======================================================
        # 🔸 Gera ID principal (S00001)
        # ======================================================
        cur.execute("""
            SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED))
            FROM solicitacoes
            WHERE SolicitacaoID REGEXP '^S[0-9]+$'
            FOR UPDATE
        """)
        row = cur.fetchone()
        novo_solic_num = (row[0] or 0) + 1
        novo_solic_id = f"S{str(novo_solic_num).zfill(5)}"

        # ======================================================
        # 🔸 Busca último número global de Pxxxxx
        # ======================================================
        cur.execute("""
            SELECT MAX(CAST(SUBSTRING(SolicitacaoProcedID, 2) AS UNSIGNED))
            FROM solicitacoes
            WHERE SolicitacaoProcedID REGEXP '^P[0-9]+$'
            FOR UPDATE
        """)
        row_proc = cur.fetchone()
        ultimo_proc = (row_proc[0] or 0)

        # ======================================================
        # 🔸 Insere procedimentos
        # ======================================================
        for i, p in enumerate(procedimentos, start=1):
            proc_id = p.get("ProcedimentoID")
            proc_nome = p.get("ProcedimentoNome")
            if not proc_id or not proc_nome:
                continue

            novo_proc_num = ultimo_proc + i
            novo_solic_proced_id = f"P{str(novo_proc_num).zfill(5)}"

            cur.execute("""
                INSERT INTO solicitacoes (
                    SolicitacaoID,
                    SolicitacaoProcedID,
                    DataSolicitacao,
                    PacienteID,
                    PacienteNome,
                    PacienteTelefone,
                    ProcedimentoID,
                    ProcedimentoNome,
                    Lateralidade,
                    MedicoCod,
                    MedicoNome,
                    ConvenioCod,
                    ConvenioNome,
                    EmpresaCod,
                    EmpresaNome,
                    Marca,
                    CirurgiaISN
                )
                VALUES (
                    %s, %s, NOW(), %s, %s, %s,
                    %s, %s, %s,
                    %s, %s,
                    %s, %s,
                    %s, %s,
                    %s, NULL
                )
            """, (
                novo_solic_id,
                novo_solic_proced_id,
                pac_id,
                pac_nome,
                pac_fone,
                str(proc_id),
                proc_nome,
                lateralidade,
                med_cod,
                med_nome,
                conv_cod,
                conv_nome,
                emp_cod,
                emp_nome,
                marca
            ))

        # ======================================================
        # 🔸 Cria histórico inicial (StatusID = 1)
        # ======================================================
        cur_check.execute("""
            SELECT 1 FROM autorizacaostatushistorico WHERE SolicitacaoID = %s
        """, (novo_solic_id,))
        if not cur_check.fetchone():
            cur.execute("""
                INSERT INTO autorizacaostatushistorico
                    (SolicitacaoID, StatusID, Comentario, PendenciaID, DataRegistro, Posicao, DuracaoAnteriorSegundos)
                VALUES (%s, 1, 'Status inicial criado automaticamente (inserção SUS)', NULL, NOW(), 1, NULL)
            """, (novo_solic_id,))
            # Cria também a linha de estado atual em `autorizacao` (espelho do
            # histórico) — sem ela a tela não move o status depois.
            _garante_autorizacao(cur, cur_check, novo_solic_id, cur.lastrowid, 1,
                                 'Status inicial criado automaticamente (inserção SUS)')

        # ======================================================
        # 🔹 Auditoria contextual (registro extra)
        # ======================================================
        cur.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Solicitacao', 'INSERT',
                    CONCAT('Solicitação SUS criada automaticamente por ',
                           IFNULL(%s, 'Sistema'),
                           ' em ', NOW()), 'SGC')
        """, (novo_solic_id, usuario_id, session.get("usuario_nome")))

        # ======================================================
        # 🔸 Finaliza
        # ======================================================
        conn.commit()
        print(f"[OK] Solicitação SUS {novo_solic_id} criada com histórico inicial e auditoria registrada.")

        return jsonify({
            "sucesso": True,
            "mensagem": f"Solicitação SUS {novo_solic_id} inserida com sucesso!",
            "SolicitacaoID": novo_solic_id
        })

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao inserir solicitação SUS:", e)
        import traceback
        traceback.print_exc()
        return jsonify({"sucesso": False, "mensagem": f"Erro ao inserir solicitação: {e}"}), 500

    finally:
        cur.close()
        cur_check.close()
        conn.close()


@bp.route("/prox_solicitacao_id", methods=["GET"])
@login_required
def prox_solicitacao_id():
    """Retorna o próximo código de solicitação (ex: E00025)"""
    conn = get_mysql_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED))
            FROM solicitacoes
            WHERE SolicitacaoID REGEXP '^E[0-9]+$'
        """)
        row = cur.fetchone()
        ultimo = (row[0] or 0) + 1
        return jsonify({"proximo_id": f"E{str(ultimo).zfill(5)}"})
    except Exception as e:
        print("[ERRO] Erro ao gerar código:", e)
        return jsonify({"erro": str(e)}), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/buscar_convenios_sus", methods=["GET"])
@login_required
def buscar_convenios_sus():
    """Convênios SUS (129, 130, 131, 132).

    Antes buscava os nomes no NAJA (SQL Server), que saiu de operação. Agora usa
    a tabela local de convênios; para os códigos sem nome lá, usa 'SUS'."""
    padrao = [
        {"ConvenioCod": 129, "ConvenioNome": "SUS"},
        {"ConvenioCod": 130, "ConvenioNome": "SUS"},
        {"ConvenioCod": 131, "ConvenioNome": "SUS"},
        {"ConvenioCod": 132, "ConvenioNome": "SUS"},
    ]
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute("""SELECT ConvenioCod, ConvenioNome FROM convenios
                            WHERE ConvenioCod IN (129,130,131,132)""")
            nomes = {r["ConvenioCod"]: r["ConvenioNome"] for r in cur.fetchall()}
        finally:
            cur.close(); conn.close()
        for c in padrao:
            if nomes.get(c["ConvenioCod"]):
                c["ConvenioNome"] = nomes[c["ConvenioCod"]]
    except Exception as e:
        print(f"[SOLICITACAO] convênios SUS — usando padrão: {e}")
    return jsonify(padrao)

@bp.route("/prox_solicitacao_id_sus", methods=["GET"])
@login_required
def prox_solicitacao_id_sus():
    """Retorna o próximo código de solicitação SUS (ex: S00001)"""
    conn = get_mysql_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED))
            FROM solicitacoes
            WHERE SolicitacaoID REGEXP '^S[0-9]+$'
        """)
        row = cur.fetchone()
        ultimo = (row[0] or 0) + 1
        return jsonify({"proximo_id": f"S{str(ultimo).zfill(5)}"})
    except Exception as e:
        print("[ERRO] Erro ao gerar código SUS:", e)
        return jsonify({"erro": str(e)}), 500
    finally:
        cur.close()
        conn.close()
