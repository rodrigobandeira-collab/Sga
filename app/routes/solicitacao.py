from datetime import datetime
import os

from flask import (Blueprint, render_template, request, redirect, url_for,
                   flash, jsonify, session, make_response)
from app.utils.decorators import login_required, perfil_required, bloquear_perfil_sus
from app.utils.database import get_mysql_connection
from app.utils import retorno_agenda, tempos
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
        # Usuário não-SUS ou SUS+marcas: aplica filtro de agendamento original.
        #
        # A regra é "quem já tem agendamento sai da fila de entrada". Faltavam
        # duas saídas dessa regra: o paciente que NÃO COMPARECEU e o
        # agendamento que ninguém baixou depois do prazo. Nos dois casos a
        # pessoa sumia das duas telas — a Solicitações escondia por ter
        # agendamento, e a Agenda só mostra um dia. Agora volta para cá.
        # As etapas de devolução vêm da configuração, não de um 18 escrito à
        # mão: o destino é editável em Configurações › Tempos e alertas, e um
        # número fixo aqui deixaria de valer assim que alguém o trocasse.
        destinos = retorno_agenda.etapas_destino()
        ph_destinos = ", ".join(["%s"] * len(destinos)) or "NULL"
        condicao_agendamento = f"""
          AND (
              NOT EXISTS (
                  SELECT 1
                  FROM agendamentos a
                  WHERE a.SolicitacaoID = s.SolicitacaoID
                    AND a.StatusAgendamento <> 'Cancelado'
              )
              OR h.StatusID IN ({ph_destinos})
              OR h.StatusID IS NULL
          )
        """
        # Os params entram AQUI porque condicao_agendamento vem logo depois de
        # where_marca na montagem do SQL, lá embaixo — a ordem da lista tem de
        # espelhar a ordem dos %s na string.
        params = list(params) + list(destinos)
        print(f"[SOLICITACAO] Usuário não-SUS - aplicando filtro de agendamento")

    # Cards SUS: exibir apenas com status Solicitação Recebida (StatusID = 1)
    condicao_status_sus = " AND (s.ConvenioCod NOT IN (129, 130, 131, 132) OR h.StatusID = 1)"

    # Convênios desmarcados em Configurações › Convênios somem da tela. Entra
    # aqui, na base compartilhada, e não em cada consulta: a lista e os
    # contadores precisam contar a mesma coisa.
    condicao_convenios = filtro_convenios("s")

    # Injeção intravítrea tem menu próprio (Tratamento Quimio Ocular), onde o
    # tratamento inteiro aparece junto. Aqui ela só fazia volume: cada aplicação
    # virava mais um card, sem dizer que são a 2ª e a 3ª do mesmo paciente.
    # Conexão própria: esta função não recebe cursor, e usar um `cursor` que
    # não existe aqui desligava o filtro em silêncio (caía no except abaixo).
    try:
        from app.utils import quimio
        _conn = get_mysql_connection()
        _cur = _conn.cursor()
        try:
            condicao_quimio, params_quimio = quimio.filtro_fora_das_solicitacoes(_cur, "s")
            _conn.commit()
        finally:
            _cur.close(); _conn.close()
    except Exception as e:
        print(f"[SOLICITACAO] filtro de quimio indisponível: {e}")
        condicao_quimio, params_quimio = "", []
    if params_quimio:
        params.extend(params_quimio)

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
        {where_marca}{condicao_agendamento}{condicao_status_sus}{condicao_convenios}{condicao_quimio}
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
    if isinstance(medico_modo_nome, tuple):
        # (trecho, params) de modo_medico.filtro_sql: um ou vários médicos.
        base += f" AND {medico_modo_nome[0]}"
        params.extend(medico_modo_nome[1])
    elif medico_modo_nome:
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
    # Modo médico/secretária: só as guias do(s) médico(s) do vínculo.
    # Vale pelo vínculo e pelo perfil, não só pela sessão: a secretária
    # sem vínculo (ou com o módulo Solicitacao) não pode ver todo mundo.
    from app.utils import modo_medico as _mm
    _ctx_med = _mm.contexto_medico()
    if _ctx_med is not None:
        medico_modo_nome = _mm.filtro_sql(_ctx_med, "s")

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
    """Mantida como atalho para o padrão de Configurações › Tempos e alertas.

    A tela usa tempos.carregar() direto, porque precisa do limite POR ETAPA.
    Esta função continua aqui só para quem importar o nome de fora.
    """
    return tempos.carregar().padrao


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
@perfil_required("Solicitacao")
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

    # Devolve o que a agenda deixou sem desfecho ANTES de montar a lista: a
    # etapa precisa estar gravada para o card aparecer nesta mesma abertura.
    # Não faz nada quando não há pendente, e falha aqui não impede a tela de
    # abrir — é uma consulta numa tabela pequena.
    try:
        quantos, _quais = retorno_agenda.aplicar(cursor, conn)
        if quantos:
            flash(f"{quantos} paciente(s) devolvido(s) pela agenda para tratamento.")
    except Exception as e:
        print(f"[SOLICITACAO] devolução automática: {e}")

    marcas_permitidas = session.get('marcas_permitidas', [])
    print(f"[SOLICITACAO] Marcas permitidas: {marcas_permitidas}")
    
    if not marcas_permitidas:
        print("[SOLICITACAO] ERRO: Usuario sem marcas associadas")
        flash("Usuário sem marcas associadas.", "error")
        return redirect(url_for('auth.logout'))

    # Modo médico: apenas solicitações do médico vinculado ao usuário
    medico_modo_nome = None
    tipo_usuario = session.get("tipo_usuario", "comum")
    # Modo médico/secretária: só as guias do(s) médico(s) do vínculo.
    # Vale pelo vínculo e pelo perfil, não só pela sessão: a secretária
    # sem vínculo (ou com o módulo Solicitacao) não pode ver todo mundo.
    from app.utils import modo_medico as _mm
    _ctx_med = _mm.contexto_medico()
    if _ctx_med is not None:
        medico_modo_nome = _mm.filtro_sql(_ctx_med, "s")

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
        
        query = f"SELECT s.*, COALESCE(sa.StatusNome, 'Sem Status') AS StatusNome, h.StatusHistoricoID, h.StatusID {filtros_base} ORDER BY s.Data_Sincronizacao DESC LIMIT 0, 1000"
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
                'StatusHistoricoID': c.get('StatusHistoricoID'),
                'StatusID': c.get('StatusID')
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

        # Quem a agenda devolveu: falta ou agendamento sem baixa. Uma consulta
        # para a lista inteira, no mesmo cursor que já está aberto.
        devolvidas = retorno_agenda.carregar(
            cursor, [c['SolicitacaoID'] for c in agrupadas.values()])
        etapas_devolucao = set(retorno_agenda.etapas_destino(cursor))
        alertas = tempos.carregar(cursor)

        for c in agrupadas.values():
            c['ComentariosCount'] = comentarios.get(c['StatusHistoricoID'], 0)
            duracao_atual, tempo_total, espera_horas = duracoes.get(
                c['SolicitacaoID'], ("-", "-", None))
            c['DuracaoAtual'] = duracao_atual or 0
            c['TempoTotal'] = tempo_total or 0
            c['EsperaHoras'] = espera_horas
            # Vermelho só enquanto a solicitação AINDA está na etapa em que a
            # devolução a deixou. Assim que alguém a move adiante, ela deixa de
            # ser "devolvida esperando tratamento" e o card perde a marca — sem
            # isso o carimbo coloriria o card para sempre.
            info = devolvidas.get(c['SolicitacaoID'])
            na_etapa = bool(info) and c.get('StatusID') in etapas_devolucao
            c['Retorno'] = info if na_etapa else None
            c['IsRetorno'] = na_etapa
            c['RetornoLabel'] = retorno_agenda.rotulo(info) if na_etapa else ''
    except Exception as e:
        print(f"[SOLICITACAO] ERRO ao calcular comentários/duração: {e}")
        import traceback
        traceback.print_exc()
        # Define valores padrão em caso de erro
        alertas = tempos.Alertas(tempos._padrao_alerta())
        for c in agrupadas.values():
            c['ComentariosCount'] = 0
            c['DuracaoAtual'] = 0
            c['TempoTotal'] = 0
            c['Retorno'] = None
            c['IsRetorno'] = False
            c['RetornoLabel'] = ''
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
    # As devolvidas pela agenda ficam, qualquer que seja a etapa: elas estão aqui
    # justamente porque pararam no meio do caminho. Filtrá-las junto com o resto
    # anularia a regra — a etapa delas nunca é a inicial.
    agrupadas = {k: v for k, v in agrupadas.items()
                 if v.get('IsRetorno')
                 or (v.get('StatusNome') or '').strip().lower() == status_inicial}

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
    # Devolvidas pela agenda vêm ANTES de tudo — foi o pedido explícito ("logo
    # no início para ser tratado"). Dentro delas, e dentro do resto, segue
    # valendo a maior espera primeiro.
    agrupadas_ordenadas = dict(
        sorted(
            agrupadas.items(),
            key=lambda x: (not x[1].get('IsRetorno'),
                           x[1].get('EsperaHoras') is None,
                           -(x[1].get('EsperaHoras') or 0)),
        )
    )

    # ------------------------------------------------------------------
    # Apresentação — calculada aqui, e não no Jinja (PADROES.md §6)
    # ------------------------------------------------------------------
    urgent_hours = alertas.padrao
    for c in agrupadas_ordenadas.values():
        horas = c.get('EsperaHoras')
        # Limite da ETAPA, com o padrão como piso. Um card em "Aguardando
        # Autorização - Unimed" não tem o mesmo ritmo de um em "Documentação".
        c['AlertaHoras'] = alertas.horas(c.get('StatusID'), c.get('ConvenioCod'))
        c['IsUrgente'] = alertas.urgente(horas, c.get('StatusID'), c.get('ConvenioCod'))
        # Cor do card pelo tamanho do atraso (Configurações › Tempos e alertas).
        c['AtrasoFaixa'] = alertas.faixa(horas, c.get('StatusID'), c.get('ConvenioCod'))
        # Escala de segundos a dias — a mesma da tela de Autorização.
        c['EsperaFmt'] = formatar_espera(horas * 3600) if horas is not None else "—"
        c['StatusVariant'] = _variante_status(c.get('StatusNome'))
        c['Unidade'] = " · ".join(x for x in (c.get('EmpresaNome'), c.get('Marca')) if x)

    # Orientador responsável, numa consulta só para a página.
    try:
        from app.utils import orientador
        _c = get_mysql_connection(); _cur = _c.cursor(dictionary=True)
        try:
            vinc = orientador.da_solicitacao(_cur, list(agrupadas_ordenadas.keys()))
        finally:
            _cur.close(); _c.close()
        for sid, c in agrupadas_ordenadas.items():
            c['OrientadorNome'] = (vinc.get(sid) or {}).get('OrientadorNome')
    except Exception as e:
        print(f"[SOLICITACAO] orientadores não lidos: {e}")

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

    # CID, TUSS e CRM do médico em cada card (app/utils/cid_tuss.py).
    try:
        from app.utils import cid_tuss
        _c = get_mysql_connection(); _cur = _c.cursor(dictionary=True)
        try:
            cid_tuss.marcar(_cur, list(agrupadas_ordenadas.values()))
        finally:
            _cur.close(); _c.close()
    except Exception as e:
        print(f"[SOLICITACAO] CID/TUSS não lidos: {e}")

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
        # Médico/secretária: a nova solicitação já vem no(s) médico(s) do vínculo.
        medicos_insercao=_mm.medicos_para_inserir(_ctx_med) if _ctx_med is not None else None,
    ))
    # Guarda a preferência de visualização por usuário (PADROES.md §6).
    if request.args.get('view') in ('cards', 'table'):
        resposta.set_cookie('sgc_view', view, max_age=60 * 60 * 24 * 365,
                            samesite='Lax')
    return resposta


# -------------------------
# Adicionar procedimento à guia
# -------------------------
# Até a Documentação a guia ainda não foi ao convênio: dá para completar o que
# o MV trouxe faltando. Depois disso o pedido já está com a operadora e mudar o
# conteúdo aqui faria a tela divergir do que foi pedido.
# 1 Solicitação Recebida · 2 Solicitação Agendada · 3 Consulta Realizada ·
# 4 Documentação · 18 Faltou (volta antes da documentação).
ETAPAS_ADICIONAR_PROCEDIMENTO = {None, 1, 2, 3, 4, 18}


def _etapa_atual(cur, solicitacao_id):
    """(StatusID, StatusNome) da etapa atual. Em Solicitação Recebida a guia
    ainda não tem linha em `autorizacao` — a etapa mora só no histórico."""
    cur.execute("""SELECT a.StatusID, st.StatusNome FROM autorizacao a
                     LEFT JOIN statusautorizacao st ON st.StatusID = a.StatusID
                    WHERE a.SolicitacaoID = %s
                    ORDER BY a.AutorizacaoID DESC LIMIT 1""", (solicitacao_id,))
    linha = cur.fetchone()
    if not linha:
        cur.execute("""SELECT h.StatusID, st.StatusNome FROM autorizacaostatushistorico h
                         LEFT JOIN statusautorizacao st ON st.StatusID = h.StatusID
                        WHERE h.SolicitacaoID = %s
                        ORDER BY h.Posicao DESC, h.StatusHistoricoID DESC LIMIT 1""",
                    (solicitacao_id,))
        linha = cur.fetchone()
    if not linha:
        return None, ""
    if isinstance(linha, dict):
        return linha["StatusID"], linha["StatusNome"] or ""
    return linha[0], linha[1] or ""


@bp.route("/solicitacao/<solicitacao_id>/procedimento", methods=["POST"])
@login_required
@perfil_required("Solicitacao", "Autorizacao", "AutorizacaoOrientador")
def adicionar_procedimento_guia(solicitacao_id):
    """Corpo JSON: {"ProcedimentoID", "ProcedimentoNome"} (da busca do MV).

    A linha nova copia paciente, médico, convênio, empresa, marca e olho da
    primeira linha da guia; o SolicitacaoProcedID segue a sequência P do SGC,
    a mesma da solicitação externa. O sincronizador do MV só insere/atualiza
    as linhas dele, então esta não é apagada na próxima sincronização.
    """
    from app.routes.auditoria import auditar_acao
    dados = request.get_json(silent=True) or {}
    proc_id = str(dados.get("ProcedimentoID") or "").strip()
    proc_nome = str(dados.get("ProcedimentoNome") or "").strip()[:255]
    if not proc_id or not proc_nome:
        return jsonify({"ok": False, "erro": "Escolha o procedimento na lista."}), 400

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        cur.execute("""SELECT * FROM solicitacoes WHERE SolicitacaoID = %s
                        ORDER BY SolicitacaoProcedID LIMIT 1""", (solicitacao_id,))
        base = cur.fetchone()
        if not base:
            return jsonify({"ok": False, "erro": "Solicitação não encontrada."}), 404
        etapa_id, etapa_nome = _etapa_atual(cur, solicitacao_id)
        if etapa_id not in ETAPAS_ADICIONAR_PROCEDIMENTO:
            return jsonify({"ok": False, "erro": f"A guia está em {etapa_nome or 'outra etapa'}: "
                            "só dá para adicionar procedimento até a Documentação."}), 400

        cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoProcedID, 2) AS UNSIGNED)) AS n
                         FROM solicitacoes WHERE SolicitacaoProcedID REGEXP '^P[0-9]+$'
                          FOR UPDATE""")
        novo = f"P{((cur.fetchone() or {}).get('n') or 0) + 1:05d}"
        cur.execute("""
            INSERT INTO solicitacoes
                (SolicitacaoID, SolicitacaoProcedID, DataSolicitacao, PacienteID, PacienteNome,
                 PacienteTelefone, ProcedimentoID, ProcedimentoNome, Lateralidade,
                 MedicoCod, MedicoNome, ConvenioCod, ConvenioNome, EmpresaCod, EmpresaNome,
                 Marca, Origem, Atendimento, ObservacaoSolicitacao, IndicacaoClinica)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'SGC', %s, %s, %s)
        """, (solicitacao_id, novo, base["DataSolicitacao"], base["PacienteID"], base["PacienteNome"],
              base["PacienteTelefone"], proc_id, proc_nome, base["Lateralidade"],
              base["MedicoCod"], base["MedicoNome"], base["ConvenioCod"], base["ConvenioNome"],
              base["EmpresaCod"], base["EmpresaNome"], base["Marca"], base.get("Atendimento"),
              base.get("ObservacaoSolicitacao"), base.get("IndicacaoClinica")))
        conn.commit()
        from app.utils import cid_tuss
        cid_tuss.completar(cur, solicitacao_id)
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"[PROCEDIMENTO] {solicitacao_id}: {e}")
        return jsonify({"ok": False, "erro": "Não foi possível adicionar o procedimento."}), 500
    finally:
        cur.close()
        conn.close()

    try:
        usuario_nome = session.get("UsuarioNome") or (session.get("user") or {}).get("Nome") or "usuário"
        auditar_acao(modulo="Solicitacao", acao="ADICIONAR_PROCEDIMENTO",
                     descricao=f"Procedimento {proc_id} - {proc_nome} adicionado à guia "
                               f"{solicitacao_id} por {usuario_nome} ({etapa_nome}).",
                     solicitacao_id=solicitacao_id,
                     campos={"Procedimento": ["", f"{proc_id} - {proc_nome}"],
                                       "SolicitacaoProcedID": ["", novo]})
    except Exception as e:
        print(f"[PROCEDIMENTO] auditoria não registrada ({solicitacao_id}): {e}")
    return jsonify({"ok": True, "SolicitacaoProcedID": novo,
                    "ProcedimentoID": proc_id, "ProcedimentoNome": proc_nome})


# -------------------------
# Duplicar card (só no SGA)
# -------------------------
# O médico pediu um olho e o paciente vai operar os dois: a equipe cria aqui o
# card do outro olho, sem passar pelo MV. Limite de 2 guias vivas por paciente
# e procedimento — mais que isso é erro de clique, não um terceiro olho.
# Etapas finais não contam: guia realizada, cancelada, negada ou desistida já
# não disputa o limite.
ETAPAS_FINAIS_DUPLICAR = {11, 15, 16, 17, 24, 37}
LIMITE_DUPLICAR = 2


def _avaliar_duplicar(cur, solicitacao_id):
    """(pode, motivo, olho_novo) para a guia."""
    cur.execute("""SELECT SolicitacaoProcedID, PacienteID, ProcedimentoID, ProcedimentoNome,
                          Lateralidade, CirurgiaISN
                     FROM solicitacoes WHERE SolicitacaoID = %s
                    ORDER BY SolicitacaoProcedID""", (solicitacao_id,))
    linhas = cur.fetchall()
    if not linhas:
        return False, "Solicitação não encontrada.", ""
    try:
        from app.utils import quimio
        codigos = quimio.codigos_catalogo(cur)
        if any(str(l["ProcedimentoID"]) in codigos for l in linhas):
            return False, "Quimio ocular tem as próprias sessões: use a tela da Quimio.", ""
    except Exception:
        pass
    etapa_id, etapa_nome = _etapa_atual(cur, solicitacao_id)
    if etapa_id not in ETAPAS_ADICIONAR_PROCEDIMENTO:
        return False, f"Guia em {etapa_nome or 'outra etapa'}: só dá para duplicar até a Documentação.", ""
    paciente = linhas[0]["PacienteID"]
    for proc in {str(l["ProcedimentoID"]) for l in linhas}:
        cur.execute("""
            SELECT COUNT(DISTINCT s.SolicitacaoID) AS n
              FROM solicitacoes s
             WHERE s.PacienteID = %s AND s.ProcedimentoID = %s
               AND COALESCE((SELECT h.StatusID FROM autorizacaostatushistorico h
                              WHERE h.SolicitacaoID = s.SolicitacaoID
                              ORDER BY h.Posicao DESC, h.StatusHistoricoID DESC LIMIT 1), 1)
                   NOT IN ({})""".format(", ".join(str(x) for x in ETAPAS_FINAIS_DUPLICAR)),
                    (paciente, proc))
        if (cur.fetchone() or {}).get("n", 0) >= LIMITE_DUPLICAR:
            nome = next((l["ProcedimentoNome"] for l in linhas if str(l["ProcedimentoID"]) == proc), proc)
            return False, (f"O paciente já tem {LIMITE_DUPLICAR} cards de {nome}: "
                           "não dá para duplicar de novo."), ""
    lados = {(l["Lateralidade"] or "").upper() for l in linhas}
    olho = "OE" if lados == {"OD"} else "OD" if lados == {"OE"} else ""
    return True, "", olho


STATUS_OUTRO_SISTEMA = 37    # "Tratando por outro sistema" (scripts/criar_status_outro_sistema.py)


@bp.route("/solicitacao/<solicitacao_id>/outro_sistema", methods=["POST"])
@login_required
@perfil_required("Solicitacao", "Autorizacao", "AutorizacaoOrientador")
def enviar_outro_sistema(solicitacao_id):
    """Botão "Enviar" do card: só leva para "Tratando por outro sistema".

    É o único destino de propósito — tira da fila quem está sendo conduzido
    fora do SGA, sem abrir no card um seletor com todas as etapas.
    """
    from app.routes.auditoria import auditar_acao
    motivo = (request.form.get("motivo") or "").strip()[:500]
    volta = request.referrer or url_for("solicitacao.solicitacao")
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (solicitacao_id,))
        if not cur.fetchone():
            flash("Solicitação não encontrada.", "error")
            return redirect(volta)
        atual, nome_atual = _etapa_atual(cur, solicitacao_id)
        if atual == STATUS_OUTRO_SISTEMA:
            flash(f"{solicitacao_id} já está em Tratando por outro sistema.", "info")
            return redirect(volta)
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        usuario = (session.get("UsuarioNome") or session.get("Nome")
                   or (session.get("user") or {}).get("Nome") or "Usuário")
        comentario = f"Enviado para Tratando por outro sistema por {usuario}"
        if motivo:
            comentario += f": {motivo}"
        retorno_agenda._mover(cur, solicitacao_id, STATUS_OUTRO_SISTEMA, comentario)
        conn.commit()
    except Exception as e:
        conn.rollback()
        flash(f"Erro ao enviar: {e}", "error")
        return redirect(volta)
    finally:
        cur.close()
        conn.close()
    try:
        auditar_acao(modulo="Solicitacao", acao="MOVER_STATUS",
                     descricao=comentario, solicitacao_id=solicitacao_id,
                     campos={"StatusID": [atual or "", STATUS_OUTRO_SISTEMA],
                             "Etapa": [nome_atual, "Tratando por outro sistema"]})
    except Exception as e:
        print(f"[SOLICITACAO] auditoria outro sistema {solicitacao_id}: {e}")
    flash(f"{solicitacao_id} enviada para Tratando por outro sistema.")
    return redirect(volta)


@bp.route("/solicitacao/<solicitacao_id>/duplicar", methods=["POST"])
@login_required
@perfil_required("Solicitacao", "Autorizacao", "AutorizacaoOrientador")
def duplicar_card(solicitacao_id):
    """Cria, só no SGA, uma cópia da guia (M95253 → M95253B) na mesma etapa.

    Copia as linhas de procedimento com o olho trocado (OD ↔ OE) e os anexos
    (copiando o arquivo). Não copia agendamento nem aviso do MV: o card novo é
    um pedido à parte, que segue o próprio caminho.
    """
    from app.routes.auditoria import auditar_acao
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        pode, motivo, olho = _avaliar_duplicar(cur, solicitacao_id)
        if not pode:
            return jsonify({"ok": False, "erro": motivo}), 400

        nova = None
        base_id = solicitacao_id.rstrip("BCDEFGH")      # duplicar a B gera C, não BB
        for sufixo in "BCDEFGH":
            cur.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (base_id + sufixo,))
            if not cur.fetchone():
                nova = base_id + sufixo
                break
        if not nova:
            return jsonify({"ok": False, "erro": "Não há número livre para o card novo."}), 400

        cur.execute("SELECT * FROM solicitacoes WHERE SolicitacaoID = %s ORDER BY SolicitacaoProcedID",
                    (solicitacao_id,))
        linhas = cur.fetchall()
        cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoProcedID, 2) AS UNSIGNED)) AS n
                         FROM solicitacoes WHERE SolicitacaoProcedID REGEXP '^P[0-9]+$'
                          FOR UPDATE""")
        seq = (cur.fetchone() or {}).get("n") or 0
        for i, l in enumerate(linhas, start=1):
            cur.execute("""
                INSERT INTO solicitacoes
                    (SolicitacaoID, SolicitacaoProcedID, DataSolicitacao, PacienteID, PacienteNome,
                     PacienteTelefone, ProcedimentoID, ProcedimentoNome, Lateralidade,
                     MedicoCod, MedicoNome, ConvenioCod, ConvenioNome, EmpresaCod, EmpresaNome,
                     Marca, Origem, Atendimento, ObservacaoSolicitacao, IndicacaoClinica)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'SGC', %s, %s, %s)
            """, (nova, f"P{seq + i:05d}", l["DataSolicitacao"], l["PacienteID"], l["PacienteNome"],
                  l["PacienteTelefone"], l["ProcedimentoID"], l["ProcedimentoNome"],
                  olho or l["Lateralidade"], l["MedicoCod"], l["MedicoNome"], l["ConvenioCod"],
                  l["ConvenioNome"], l["EmpresaCod"], l["EmpresaNome"], l["Marca"],
                  l.get("Atendimento"), l.get("ObservacaoSolicitacao"), l.get("IndicacaoClinica")))

        # Mesma etapa da original. Solicitação Recebida mora só no histórico;
        # `autorizacao` só quando a original já tem.
        etapa_id, _ = _etapa_atual(cur, solicitacao_id)
        comentario = f"Card duplicado da guia {solicitacao_id}" + (f" (olho {olho})" if olho else "")
        cur.execute("""INSERT INTO autorizacaostatushistorico
                          (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                       VALUES (%s, %s, %s, NOW(), 1)""", (nova, etapa_id or 1, comentario))
        hist_id = cur.lastrowid
        cur.execute("SELECT 1 FROM autorizacao WHERE SolicitacaoID = %s LIMIT 1", (solicitacao_id,))
        if cur.fetchone():
            cur.execute("""INSERT INTO autorizacao
                              (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                           VALUES (%s, %s, %s, NOW(), %s)""", (nova, hist_id, etapa_id or 1, comentario))
        try:
            from app.utils import quimio
            quimio.copiar_anexos(cur, solicitacao_id, nova)
        except Exception as e:
            print(f"[DUPLICAR] anexos não copiados ({solicitacao_id} → {nova}): {e}")
        # CID e CRM da guia original; TUSS por procedimento (mesmos códigos).
        cur.execute("""UPDATE solicitacoes n
                         JOIN (SELECT MAX(NULLIF(CID, '')) CID, MAX(NULLIF(MedicoCRM, '')) CRM
                                 FROM solicitacoes WHERE SolicitacaoID = %s) o
                          SET n.CID = o.CID, n.MedicoCRM = o.CRM
                        WHERE n.SolicitacaoID = %s""", (solicitacao_id, nova))
        from app.utils import cid_tuss
        cid_tuss.completar(cur, nova)
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"[DUPLICAR] {solicitacao_id}: {e}")
        return jsonify({"ok": False, "erro": "Não foi possível duplicar o card."}), 500
    finally:
        cur.close()
        conn.close()

    try:
        usuario_nome = session.get("UsuarioNome") or (session.get("user") or {}).get("Nome") or "usuário"
        auditar_acao(modulo="Solicitacao", acao="DUPLICAR_CARD",
                     descricao=f"Card {nova} criado no SGI a partir da guia {solicitacao_id} "
                               f"por {usuario_nome}" + (f" (olho {olho})." if olho else "."),
                     solicitacao_id=nova, campos={"Origem": ["", solicitacao_id], "Olho": ["", olho]})
    except Exception as e:
        print(f"[DUPLICAR] auditoria não registrada ({nova}): {e}")
    return jsonify({"ok": True, "SolicitacaoID": nova, "Olho": olho})


# -------------------------
# editar solicitação
# -------------------------
@bp.route("/obter_solicitacao/<solic_id>")
@login_required     # nome e telefone do paciente: sem isto respondia sem login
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
                Lateralidade,
                Marca,
                (SELECT MAX(NULLIF(TRIM(x.CID), '')) FROM solicitacoes x
                  WHERE x.SolicitacaoID = solicitacoes.SolicitacaoID) AS CID,
                (SELECT MAX(NULLIF(TRIM(x.MedicoCRM), '')) FROM solicitacoes x
                  WHERE x.SolicitacaoID = solicitacoes.SolicitacaoID) AS MedicoCRM,
                MedicoNome
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            LIMIT 1
        """, (solic_id,))

        row = cur.fetchone()

        if not row:
            return jsonify({"sucesso": False, "mensagem": "Solicitação não encontrada."})

        # As linhas de procedimento, cada uma com o próprio olho. É o que o
        # "Ajustar dados" usa para dividir uma guia com um procedimento por olho
        # (quimio: OD e OE na mesma guia) — ver /quimio/solicitacao/<id>/dividir.
        cur.execute("""
            SELECT SolicitacaoProcedID, ProcedimentoID, ProcedimentoNome, Lateralidade, CodigoTUSS
              FROM solicitacoes
             WHERE SolicitacaoID = %s
             ORDER BY SolicitacaoProcedID
        """, (solic_id,))
        linhas = cur.fetchall()

        # Quimio ocular: os dois olhos na mesma guia são UMA sessão e não se
        # desmembram — separa-se o bloco por olho (/quimio/.../lateralidade).
        try:
            from app.utils import quimio
            codigos = quimio.codigos_catalogo(cur)
            eh_quimio = any(str(l["ProcedimentoID"]) in codigos for l in linhas)
        except Exception:
            eh_quimio = False

        # Orientador responsável (ver app/utils/orientador.py).
        try:
            from app.utils import orientador
            vinc = orientador.da_solicitacao(cur, [solic_id]).get(solic_id) or {}
            orientadores = orientador.listar(cur)
        except Exception as e:
            print(f"[SOLICITACAO] orientador não lido ({solic_id}): {e}")
            vinc, orientadores = {}, []

        etapa_id, etapa_nome = _etapa_atual(cur, solic_id)
        return jsonify({
            "sucesso": True,
            "Linhas": linhas,
            "Quimio": eh_quimio,
            # Cirurgia geral (MAX DAY HOSPITAL) tem lado Direito/Esquerdo/
            # Bilateral/Não se aplica; o modal troca os botões por isto.
            "Marca": row.get("Marca"),
            "EtapaNome": etapa_nome,
            "PodeAdicionarProcedimento": etapa_id in ETAPAS_ADICIONAR_PROCEDIMENTO,
            "Duplicar": dict(zip(("pode", "motivo", "olho"), _avaliar_duplicar(cur, solic_id))),
            "OrientadorID": vinc.get("OrientadorID"),
            "Orientadores": orientadores,
            "SolicitacaoID": row["SolicitacaoID"],
            "PacienteNome": row["PacienteNome"],
            "PacienteTelefone": row["PacienteTelefone"],
            "ConvenioCod": row["ConvenioCod"],
            "ConvenioNome": row["ConvenioNome"],
            "Lateralidade": row["Lateralidade"],
            "CID": row["CID"],
            "MedicoNome": row["MedicoNome"],
            "MedicoCRM": row["MedicoCRM"],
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
    # Sem a chave, o olho não é tocado. É o caso da guia com mais de um
    # procedimento: cada linha tem o próprio olho (definido em "Um olho por
    # procedimento") e gravar um valor único apagaria os olhos das outras.
    muda_lateralidade = "Lateralidade" in data
    # Guia com 2+ linhas: {"<SolicitacaoProcedID>": "OD"|"OE"|"AO"}, linha a
    # linha. AO só nos convênios da exceção (Unimed, Saúde Recife).
    from app.utils.lateralidade import permite_ao, MSG_AO, LADOS_VALIDOS
    lados = {str(k): str(v or "").upper() for k, v in (data.get("Lados") or {}).items()}
    if any(v not in LADOS_VALIDOS for v in lados.values()):
        return jsonify({"sucesso": False, "mensagem": "Lado inválido: use OD, OE, AO ou "
                        "Direito, Esquerdo, Bilateral, Não se aplica."}), 400
    if "AO" in lados.values() and not permite_ao(convenio_nome):
        return jsonify({"sucesso": False, "mensagem": MSG_AO}), 400
    telefone = data.get("PacienteTelefone")
    # Sem a chave, o orientador não é tocado (telas antigas não mandam).
    muda_orientador = "OrientadorID" in data
    # CID: vale para a guia inteira (todas as linhas). Sem a chave, não muda.
    from app.utils import cid_tuss
    muda_cid = "CID" in data
    cid = cid_tuss.normalizar_cid(data.get("CID")) if muda_cid else None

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
            SELECT ConvenioCod, ConvenioNome, Lateralidade, PacienteTelefone, CID
            FROM solicitacoes
            WHERE SolicitacaoID = %s
        """, (solicitacao_id,))
        antigo = cur.fetchone()

        # Guia com 2+ linhas: o olho é por linha e só muda em "Um olho por
        # procedimento". Um navegador com o script antigo em cache ainda manda
        # Lateralidade — e gravar um valor único na guia inteira apagou o OE da
        # M93759. O servidor ignora, em vez de confiar na tela.
        if muda_lateralidade:
            cur.execute("SELECT COUNT(*) AS n FROM solicitacoes WHERE SolicitacaoID = %s",
                        (solicitacao_id,))
            if (cur.fetchone() or {}).get("n", 0) > 1:
                muda_lateralidade = False
        # AO (ambos os olhos) só para Unimed e Saúde Recife — a tela só oferece
        # nelas, e o servidor confere pelo convênio que está sendo gravado.
        if muda_lateralidade and (lateralidade or "").upper() == "AO" \
                and not permite_ao(convenio_nome):
            return jsonify({"sucesso": False, "mensagem": MSG_AO}), 400

        # ====================================================
        # 🔄 Atualiza solicitação
        # ====================================================
        if muda_lateralidade:
            cur.execute("""
                UPDATE solicitacoes
                SET ConvenioCod = %s,
                    ConvenioNome = %s,
                    Lateralidade = %s,
                    PacienteTelefone = %s
                WHERE SolicitacaoID = %s
            """, (convenio_cod, convenio_nome, lateralidade, telefone, solicitacao_id))
        else:
            cur.execute("""
                UPDATE solicitacoes
                SET ConvenioCod = %s,
                    ConvenioNome = %s,
                    PacienteTelefone = %s
                WHERE SolicitacaoID = %s
            """, (convenio_cod, convenio_nome, telefone, solicitacao_id))
        if muda_cid:
            cur.execute("UPDATE solicitacoes SET CID = %s WHERE SolicitacaoID = %s",
                        (cid, solicitacao_id))
        lados_mudados = {}
        if lados:
            cur.execute("""SELECT SolicitacaoProcedID, Lateralidade FROM solicitacoes
                            WHERE SolicitacaoID = %s""", (solicitacao_id,))
            antes_l = {r["SolicitacaoProcedID"]: r["Lateralidade"] or "" for r in cur.fetchall()}
            for proc_id, lado in lados.items():
                if proc_id in antes_l and antes_l[proc_id] != lado:
                    cur.execute("""UPDATE solicitacoes SET Lateralidade = %s
                                    WHERE SolicitacaoID = %s AND SolicitacaoProcedID = %s""",
                                (lado, solicitacao_id, proc_id))
                    lados_mudados[proc_id] = [antes_l[proc_id], lado]
        conn.commit()

        # Quimio ocular: o olho decide o bloco de 3. Gravado o olho, a
        # aplicação vai para o bloco daquele olho (cada olho é a própria 1ª).
        if muda_lateralidade:
            try:
                from app.utils import quimio
                if quimio.reorganizar_por_olho(cur, solicitacao_id, usuario_nome):
                    conn.commit()
            except Exception as e:
                conn.rollback()
                print(f"[QUIMIO] bloco por olho não reorganizado ({solicitacao_id}): {e}")

        # Orientador responsável pela solicitação.
        orientador_mudou = None
        if muda_orientador:
            from app.utils import orientador
            antes_o, depois_o = orientador.vincular(cur, solicitacao_id, data.get("OrientadorID"))
            conn.commit()
            if antes_o != depois_o:
                orientador_mudou = [antes_o or "", depois_o or ""]

        # Quimio ocular: o tratamento guarda a sua cópia do convênio.
        try:
            from app.utils import quimio
            if quimio.sincronizar_da_guia(cur, solicitacao_id, convenio_cod,
                                          convenio_nome, telefone):
                conn.commit()
        except Exception as e:
            conn.rollback()
            print(f"[QUIMIO] convênio não levado ao tratamento ({solicitacao_id}): {e}")

        # Guia já agendada (aviso no MV): o convênio do aviso muda junto — os
        # procedimentos e a guia do aviso no MV (mv_aviso_cirurgia.alterar_convenio).
        aviso_mv_msg = None
        if antigo and str(antigo.get("ConvenioCod") or "") != str(convenio_cod or "") and convenio_cod:
            try:
                cur.execute("""SELECT MAX(CirurgiaISN) AS isn, MAX(PacienteID) AS pac
                                 FROM solicitacoes WHERE SolicitacaoID = %s""", (solicitacao_id,))
                r_av = cur.fetchone() or {}
                if r_av.get("isn"):
                    from app.utils import mv_aviso_cirurgia
                    pac_mv = int(str(r_av["pac"]).strip()) if str(r_av.get("pac") or "").strip().isdigit() else None
                    mudou_mv, erro_mv = mv_aviso_cirurgia.alterar_convenio(r_av["isn"], convenio_cod, pac_mv)
                    if mudou_mv:
                        aviso_mv_msg = f"Convênio também trocado no aviso {r_av['isn']} do MV."
                    elif erro_mv:
                        aviso_mv_msg = f"Atenção: o aviso {r_av['isn']} do MV NÃO foi alterado — {erro_mv}"
                    if aviso_mv_msg:
                        cur.execute("""SELECT MAX(StatusHistoricoID) AS h FROM autorizacaostatushistorico
                                        WHERE SolicitacaoID = %s""", (solicitacao_id,))
                        hist = (cur.fetchone() or {}).get("h")
                        if hist:
                            cur.execute("""INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro)
                                           VALUES (%s, %s, %s, NOW())""",
                                        (hist, session.get("usuario_id") or None,
                                         f"Convênio alterado para {convenio_nome} por {usuario_nome}. {aviso_mv_msg}"))
                            conn.commit()
            except Exception as e:
                aviso_mv_msg = f"Atenção: não foi possível alterar o aviso no MV ({str(e).splitlines()[0][:150]})."
                print(f"[EDITAR] convênio no aviso do MV ({solicitacao_id}): {e}")

        print(f"[OK] Solicitação {solicitacao_id} atualizada com sucesso.")

        # ====================================================
        # 🧾 Registrar auditoria manual (somente se houve mudança)
        # ====================================================
        campos_alterados = {}

        if antigo:
            if antigo["ConvenioNome"] != convenio_nome:
                campos_alterados["ConvenioNome"] = [antigo["ConvenioNome"], convenio_nome]
            if muda_lateralidade and antigo["Lateralidade"] != lateralidade:
                campos_alterados["Lateralidade"] = [antigo["Lateralidade"], lateralidade]
            if antigo["PacienteTelefone"] != telefone:
                campos_alterados["Telefone"] = [antigo["PacienteTelefone"], telefone]
            if orientador_mudou:
                campos_alterados["Orientador"] = orientador_mudou
            if muda_cid and (antigo.get("CID") or None) != cid:
                campos_alterados["CID"] = [antigo.get("CID") or "", cid or ""]
            for proc_id, par in lados_mudados.items():
                campos_alterados[f"Lateralidade {proc_id}"] = par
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

        return jsonify({"sucesso": True, "aviso_mv": aviso_mv_msg})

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
        # Modo médico/secretária: só as guias do(s) médico(s) do vínculo.
        # Vale pelo vínculo e pelo perfil, não só pela sessão: a secretária
        # sem vínculo (ou com o módulo Solicitacao) não pode ver todo mundo.
        from app.utils import modo_medico as _mm
        _ctx_med = _mm.contexto_medico()
        if _ctx_med is not None:
            medico_modo_nome = _mm.filtro_sql(_ctx_med, "s")

        where_extra = ""
        params_query = list(marcas_validas)
        if isinstance(medico_modo_nome, tuple):
            where_extra = f" AND {medico_modo_nome[0]}"
            params_query.extend(medico_modo_nome[1])
        elif medico_modo_nome:
            where_extra = " AND s.MedicoNome = %s"
            params_query.append(medico_modo_nome)

        # Mesma exclusão da tela principal: a injeção intravítrea mora no menu
        # Tratamento Quimio Ocular. Se as duas consultas divergirem, o contador
        # diz um número e a lista mostra outro.
        try:
            from app.utils import quimio
            cond_quimio, params_quimio = quimio.filtro_fora_das_solicitacoes(cursor, "s")
        except Exception as e:
            print(f"[CLASSIFICAR] filtro de quimio indisponível: {e}")
            cond_quimio, params_quimio = "", []
        params_query.extend(params_quimio)

        query = f"""
            SELECT s.*, COALESCE(sa.StatusNome, 'Sem Status') AS StatusNome, h.StatusHistoricoID
            FROM solicitacoes s
            LEFT JOIN autorizacaostatushistorico h
                ON h.SolicitacaoID = s.SolicitacaoID
                AND h.Posicao = (SELECT MAX(h2.Posicao) FROM autorizacaostatushistorico h2 WHERE h2.SolicitacaoID = s.SolicitacaoID)
            LEFT JOIN statusautorizacao sa ON sa.StatusID = h.StatusID
            WHERE (UPPER(COALESCE(s.Marca,'')) NOT IN ({ph_validas}) OR s.Marca IS NULL OR s.Marca = '')
              AND (s.ConvenioCod NOT IN (129, 130, 131, 132) OR h.StatusID = 1)
              {where_extra}{cond_quimio}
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
# 🔹 GUIAS EM ANDAMENTO DO PACIENTE (aviso antes de lançar outra)
# ======================================================
@bp.route("/solicitacao/guias_do_paciente")
@login_required
def guias_do_paciente():
    """Guias ainda vivas do paciente, para o lançamento interno avisar antes.

    O orientador não achava a guia que veio do MV e lançava outra por dentro;
    as duas seguiam em paralelo até alguém notar. O aviso aparece ao escolher
    o paciente. Compara o código sem os zeros à esquerda: o MV grava '026129'
    e o lançamento interno, '26129'.
    """
    from app.routes.historico import STATUS_FINAIS
    from app.utils import unificar_guias
    paciente = (request.args.get("paciente") or "").strip()
    if not paciente:
        return jsonify([])
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        return jsonify(unificar_guias.guias_vivas_do_paciente(cur, paciente, STATUS_FINAIS))
    finally:
        cur.close()
        conn.close()


# ======================================================
# 🔹 SEQUENCIAL PACIENTE EXTERNO (E00001, E00002, ...)
# ======================================================
@bp.route("/sequencial_paciente_externo")
@login_required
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
    return inserir_externa(request.get_json() or {})


def inserir_externa(data):
    """
    Insere uma nova solicitação externa no banco MySQL.
    - Gera SolicitacaoID pai automaticamente (E00001)
    - Gera SolicitacaoProcedID único (P00001, P00002, ...)
    - Cria histórico inicial (StatusID = 1)
    - Aciona triggers automáticas para auditoria
    - Registra auditoria contextual "Inserção Externa"

    Separada da rota para o pedido completo (app/routes/pedido_completo.py)
    criar a guia pelo mesmo caminho: mesma numeração, histórico e auditoria.
    """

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
    # AO (ambos os olhos) só para Unimed e Saúde Recife — mesma regra do /editar_solicitacao.
    from app.utils.lateralidade import permite_ao, MSG_AO
    if lateralidade.upper() == "AO" and not permite_ao(conv_nome):
        return jsonify({"sucesso": False, "mensagem": MSG_AO}), 400
    med_cod = data.get("MedicoCod")
    med_nome = data.get("MedicoNome")
    marca = (data.get("Marca") or "").strip()
    # Duas áreas na Nova solicitação: oftalmologia (MAX DAY OFTALMO) e cirurgia
    # geral (MAX DAY HOSPITAL). Outra marca vinda da tela vira a padrão.
    if marca and marca.upper() not in ("MAX DAY OFTALMO", "MAX DAY HOSPITAL"):
        marca = ""
    # A área (marca) tem de ser uma das do usuário: quem só tem Oftalmologia não
    # cria guia de Cirurgia geral, nem o contrário (Configurações › Usuários).
    _minhas = [m.upper() for m in (session.get("marcas_permitidas") or ["MAX DAY OFTALMO"])]
    if marca and marca.upper() not in _minhas:
        return jsonify({"sucesso": False,
                        "mensagem": f"Seu usuário não tem acesso à área {marca}."}), 403

    # Médico e secretária de médico: a solicitação vai sempre para um médico do
    # vínculo — com um só (o próprio médico), nem precisa escolher. E é sempre externa (vem do
    # consultório); interna é do hospital.
    from app.utils import modo_medico
    _ctx_med = modo_medico.contexto_medico()
    if _ctx_med is not None:
        med_cod, med_nome, erro_med = modo_medico.medico_da_insercao(_ctx_med, med_cod)
        if erro_med:
            return jsonify({"sucesso": False, "mensagem": erro_med}), 400
        data["Tipo"] = "externa"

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
    # Solicitação INTERNA: pedida dentro do hospital, sem ter passado pelo
    # consultório (não vem do MV nem de médico de fora). Mesmo formulário, mas
    # numeração própria (I00001), origem 'INTERNA' e a unidade do hospital no
    # lugar de "EXTERNO".
    interna = data.get("Tipo") == "interna"
    prefixo, origem, rotulo = ("I", "INTERNA", "interna") if interna else ("E", None, "externa")
    if interna:
        try:
            from app.utils import quimio
            _c = get_mysql_connection(); _cur = _c.cursor()
            try:
                emp_cod, emp_nome, _marca = quimio.unidade_padrao(_cur)
            finally:
                _cur.close(); _c.close()
        except Exception:
            emp_cod, emp_nome = 1, "MAX DAY HOSPITAL"

    conv_cod = int(conv_cod) if conv_cod and str(conv_cod).isdigit() else None
    med_cod = int(med_cod) if med_cod and str(med_cod).isdigit() else None

    # Cirurgia geral com paciente sem cadastro no MV (como o pedido do NEOH): a guia
    # nasce sem prontuário, só com nome, nascimento, sexo e telefone; o aviso vai ao
    # MV assim e a recepção liga o cadastro na admissão (app/utils/paciente_sem_cadastro.py).
    sem_cadastro = None
    if data.get("SemCadastro"):
        from app.utils import paciente_sem_cadastro as _psc
        if marca.upper() != _psc.MARCA:
            return jsonify({"sucesso": False, "mensagem":
                            "Paciente sem cadastro só vale para Cirurgia geral."}), 400
        sem_cadastro, erro_psc = _psc.validar(data.get("SemCadastro") or {})
        if erro_psc:
            return jsonify({"sucesso": False, "mensagem": erro_psc}), 400
        pac_id, pac_nome = None, sem_cadastro["nome"]
        pac_fone = pac_fone or sem_cadastro["telefone"]

    # Todos os campos são obrigatórios ao criar (a tela confere antes; aqui é a
    # garantia para quem chamar a rota sem passar por ela).
    faltando = [nome for nome, valor in (
        ("paciente", (pac_id or sem_cadastro) and pac_nome), ("telefone", str(pac_fone or "").strip()),
        ("médico", med_cod), ("convênio", conv_cod is not None),
        ("lateralidade", lateralidade), ("procedimento", procedimentos),
    ) if not valor]
    if faltando:
        return jsonify({"sucesso": False,
                        "mensagem": "Preencha: " + ", ".join(faltando) + "."}), 400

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
        cur.execute(f"""
            SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED))
            FROM solicitacoes
            WHERE SolicitacaoID REGEXP '^{prefixo}[0-9]+$'
            FOR UPDATE
        """)
        row = cur.fetchone()
        novo_solic_num = (row[0] or 0) + 1
        novo_solic_id = f"{prefixo}{str(novo_solic_num).zfill(5)}"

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
            if origem:
                cur.execute("UPDATE solicitacoes SET Origem = %s WHERE SolicitacaoProcedID = %s",
                            (origem, novo_solic_proced_id))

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
                VALUES (%s, 1, %s, NULL, NOW(), 1, NULL)
            """, (novo_solic_id, f'Status inicial criado automaticamente (inserção {rotulo})'))
            # Cria também a linha de estado atual em `autorizacao` (espelho do
            # histórico). Sem ela, a tela não consegue mover o status depois
            # (o move é feito por AutorizacaoID).
            _garante_autorizacao(cur, cur_check, novo_solic_id, cur.lastrowid, 1,
                                 f'Status inicial criado automaticamente (inserção {rotulo})')

        if sem_cadastro:
            from app.utils import paciente_sem_cadastro as _psc
            _psc.registrar(cur, novo_solic_id, sem_cadastro,
                          session.get("usuario_nome") or (session.get("user") or {}).get("Nome"))
            rotulo_aud = f"{rotulo} (paciente sem cadastro no MV)"
        else:
            rotulo_aud = rotulo

        # ======================================================
        # 🔹 Auditoria contextual (registro extra)
        # ======================================================
        cur.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Solicitacao', 'INSERT',
                    CONCAT('Solicitação ', %s, ' criada por ',
                           IFNULL(%s, 'Sistema'),
                           ' em ', NOW()), 'SGC')
        """, (novo_solic_id, usuario_id, rotulo_aud, session.get("usuario_nome")))

        # ======================================================
        # 🔸 Finaliza
        # ======================================================
        conn.commit()
        print(f"[OK] Solicitação {rotulo} {novo_solic_id} criada com histórico inicial e auditoria registrada.")
        from app.utils import cid_tuss
        cid_tuss.completar(cur, novo_solic_id)
        conn.commit()

        return jsonify({
            "sucesso": True,
            "mensagem": f"Solicitação {rotulo} {novo_solic_id} inserida com sucesso!",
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
        from app.utils import cid_tuss
        cid_tuss.completar(cur, novo_solic_id)
        conn.commit()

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
        # ?tipo=interna: sequência própria I00001 (ver inserir_solicitacao_externa).
        prefixo = "I" if request.args.get("tipo") == "interna" else "E"
        cur.execute(f"""
            SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED))
            FROM solicitacoes
            WHERE SolicitacaoID REGEXP '^{prefixo}[0-9]+$'
        """)
        row = cur.fetchone()
        ultimo = (row[0] or 0) + 1
        return jsonify({"proximo_id": f"{prefixo}{str(ultimo).zfill(5)}"})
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


# ======================================================
# 🔹 DESMEMBRAR GUIA — um card por olho
# ======================================================
# A guia do MV pode trazer "2× FACECTOMIA...": o mesmo procedimento duas vezes,
# um em cada olho. Na tela isso é UM card, e os dois olhos andariam juntos no
# fluxo. Aqui a linha do outro olho ganha número próprio e vira outro card.
#
# A linha muda de SolicitacaoID, mas mantém o SolicitacaoProcedID: é por ele
# que o sincronizador do MV casa a linha, e ele não mexe no SolicitacaoID de
# quem já existe — a separação não é desfeita na próxima sincronização.
#
# As chaves estrangeiras em `solicitacoes.SolicitacaoID` são ON UPDATE CASCADE:
# mudar o número de UMA linha arrastaria a etapa, o histórico e as pendências
# da guia inteira para o número novo, deixando a original sem nada (testado).
# Por isso a checagem fica desligada SÓ nesse UPDATE, nesta conexão. A
# integridade se mantém: a linha que fica segura o número antigo, e a que sai é
# ela mesma a dona do número novo.

@bp.route("/solicitacao/<solicitacao_id>/desmembrar", methods=["POST"])
@login_required
@perfil_required("Solicitacao")
def desmembrar_solicitacao(solicitacao_id):
    """Corpo JSON: {"lados": {"<SolicitacaoProcedID>": "OD"|"OE"}} — todas as linhas."""
    from app.utils import quimio
    from app.routes.auditoria import auditar_acao

    lados = (request.get_json(silent=True) or {}).get("lados") or {}
    lados = {str(k): str(v).upper() for k, v in lados.items()}

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        usuario_id = session.get("usuario_id") or 0
        cur.execute("SET @usuario_id = %s", (usuario_id,))
        cur.execute("""SELECT SolicitacaoProcedID, ProcedimentoNome, CirurgiaISN
                         FROM solicitacoes WHERE SolicitacaoID = %s
                        ORDER BY SolicitacaoProcedID""", (solicitacao_id,))
        linhas = cur.fetchall()
        if len(linhas) < 2:
            return jsonify({"ok": False, "erro": "A guia tem um procedimento só."}), 400
        if set(lados) != {l["SolicitacaoProcedID"] for l in linhas} \
                or any(v not in ("OD", "OE") for v in lados.values()):
            return jsonify({"ok": False, "erro": "Marque OD ou OE em todas as linhas."}), 400
        if len(set(lados.values())) < 2:
            return jsonify({"ok": False,
                            "erro": "Todas as linhas estão no mesmo olho: não há o que separar."}), 400
        codigos = quimio.codigos_catalogo(cur)
        cur.execute("SELECT ProcedimentoID FROM solicitacoes WHERE SolicitacaoID = %s",
                    (solicitacao_id,))
        if any(str(r["ProcedimentoID"]) in codigos for r in cur.fetchall()):
            return jsonify({"ok": False, "erro": "Guia de quimio ocular: use \u201cSeparar por olho\u201d."}), 400
        # Cirurgia já marcada no MV: o aviso é de uma guia só, e não se sabe de
        # qual olho — decide-se à mão.
        if any(l["CirurgiaISN"] for l in linhas):
            return jsonify({"ok": False,
                            "erro": "A guia já tem cirurgia marcada no MV; não dá para separar por aqui."}), 400
        # Agendamento interno (consulta/orientação) até a Documentação não
        # impede: ele fica com a guia original, e a guia nova segue sem
        # agendamento. Depois disso a guia já foi ao convênio.
        cur.execute("SELECT COUNT(*) AS n FROM agendamentos WHERE SolicitacaoID = %s",
                    (solicitacao_id,))
        tem_agendamento = bool(cur.fetchone()["n"])
        etapa_id, etapa_nome = _etapa_atual(cur, solicitacao_id)
        if tem_agendamento and etapa_id not in ETAPAS_ADICIONAR_PROCEDIMENTO:
            return jsonify({"ok": False,
                            "erro": f"A guia tem agendamento e está em {etapa_nome or 'outra etapa'}: "
                                    "só dá para separar até a Documentação."}), 400

        # O olho da primeira linha fica com o número original.
        fica = lados[linhas[0]["SolicitacaoProcedID"]]
        saem = [l["SolicitacaoProcedID"] for l in linhas if lados[l["SolicitacaoProcedID"]] != fica]

        cur.execute("SELECT StatusID FROM autorizacao WHERE SolicitacaoID = %s", (solicitacao_id,))
        aut = cur.fetchone()
        status_id = aut["StatusID"] if aut else None
        # Em Solicitação Recebida a guia ainda não tem linha em `autorizacao`:
        # a etapa mora só no histórico. Sem isto a guia nova nascia sem etapa
        # e sumia das telas (M95253B).
        if status_id is None:
            cur.execute("""SELECT StatusID FROM autorizacaostatushistorico
                            WHERE SolicitacaoID = %s
                            ORDER BY Posicao DESC, StatusHistoricoID DESC LIMIT 1""",
                        (solicitacao_id,))
            hist = cur.fetchone()
            status_id = hist["StatusID"] if hist else 1

        # Número derivado do original (M95253 → M95253B): quem lê sabe de onde
        # veio, e não consome a sequência E da Nova solicitação externa.
        nova = None
        for sufixo in "BCDEFGH":
            cur.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1",
                        (solicitacao_id + sufixo,))
            if not cur.fetchone():
                nova = solicitacao_id + sufixo
                break
        if not nova:
            return jsonify({"ok": False, "erro": "Não há número livre para a guia nova."}), 400
        for proc_id, lado in lados.items():
            cur.execute("UPDATE solicitacoes SET Lateralidade = %s WHERE SolicitacaoProcedID = %s",
                        (lado, proc_id))
        cur.execute("SET FOREIGN_KEY_CHECKS = 0")
        try:
            marcas = ", ".join(["%s"] * len(saem))
            cur.execute(f"""UPDATE solicitacoes SET SolicitacaoID = %s
                             WHERE SolicitacaoID = %s AND SolicitacaoProcedID IN ({marcas})""",
                        [nova, solicitacao_id] + saem)
        finally:
            cur.execute("SET FOREIGN_KEY_CHECKS = 1")
        # Quimio: a aplicação acompanha a linha.
        cur.execute(f"""UPDATE aplicacao_ocular SET SolicitacaoID = %s
                         WHERE SolicitacaoProcedID IN ({marcas})""", [nova] + saem)

        # O card novo entra na MESMA etapa da guia de onde saiu.
        if status_id is not None:
            comentario = f"Desmembrada da guia {solicitacao_id} (olho {lados[saem[0]]})"
            cur.execute("""INSERT INTO autorizacaostatushistorico
                              (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                           VALUES (%s, %s, %s, NOW(), 1)""", (nova, status_id, comentario))
            # `autorizacao` só quando a original já tinha: é o mesmo formato
            # dela, e Solicitação Recebida não usa essa tabela.
            if aut:
                cur.execute("""INSERT INTO autorizacao
                                  (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                               VALUES (%s, %s, %s, NOW(), %s)""",
                            (nova, cur.lastrowid, status_id, comentario))
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"[DESMEMBRAR] {solicitacao_id}: {e}")
        return jsonify({"ok": False, "erro": "Não foi possível separar a guia."}), 500
    finally:
        cur.close()
        conn.close()

    # Os documentos valem para os dois olhos. Depois do commit: a cópia mexe em
    # arquivo, que um rollback não desfaria.
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True, buffered=True)
        quimio.copiar_anexos(cur, solicitacao_id, nova)
        conn.commit()
        cur.close(); conn.close()
    except Exception as e:
        print(f"[DESMEMBRAR] anexos não copiados {solicitacao_id} → {nova}: {e}")

    for sid in (solicitacao_id, nova):
        try:
            auditar_acao(modulo="Solicitacao", acao="DESMEMBRAR",
                         descricao=(f"Guia {solicitacao_id} desmembrada por olho: "
                                    f"{fica} fica em {solicitacao_id}, "
                                    f"{lados[saem[0]]} vai para {nova}."),
                         solicitacao_id=sid,
                         campos={"Origem": solicitacao_id, "Nova": nova,
                                 "Linhas": saem, "Lados": lados},
                         origem="SGC")
        except Exception as e:
            print(f"[DESMEMBRAR] auditoria: {e}")
    try:
        from app.routes.autorizacao import _STATUS_COUNTS_CACHE
        _STATUS_COUNTS_CACHE.clear()
    except Exception:
        pass
    return jsonify({"ok": True, "nova": nova, "fica": fica, "sai": lados[saem[0]]})
