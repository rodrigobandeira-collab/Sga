"""
Utilitários para controle de acesso SUS
"""
from flask import session


# Códigos de convênio SUS
SUS_CONVENIO_CODS = [129, 130, 131, 132]
SUS_MARCA = 'SEOP'


def usuario_tem_perfil_sus():
    """
    Verifica se o usuário tem PERFIL SUS (não apenas marca SUS).
    Quando tem perfil SUS, não deve aplicar filtro de marca, apenas filtro de ConvenioCod.
    
    Returns:
        bool: True se o usuário tem perfil SUS, False caso contrário
    """
    from app.utils.database import get_mysql_connection
    
    perfil_id = session.get('perfil_id')
    if not perfil_id:
        return False
    
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""
            SELECT PerfilNome 
            FROM perfis 
            WHERE PerfilID = %s AND Ativo = 1
        """, (perfil_id,))
        perfil = cursor.fetchone()
        cursor.close()
        conn.close()
        
        if perfil and perfil.get('PerfilNome'):
            perfil_nome = perfil['PerfilNome'].upper()
            if 'SUS' in perfil_nome:
                print(f"[SUS] ✅ Usuário tem PERFIL SUS: {perfil['PerfilNome']} (PerfilID: {perfil_id})")
                return True
    except Exception as e:
        print(f"[SUS] ⚠️ Erro ao verificar perfil SUS: {e}")
    
    return False


def usuario_tem_acesso_sus():
    """
    Verifica se o usuário logado tem acesso aos dados SUS.
    Verifica PRIMEIRO o PERFIL SUS, depois as MARCAS permitidas.
    Se tiver perfil SUS OU marca SUS nas marcas permitidas, tem acesso.
    
    Returns:
        bool: True se o usuário tem perfil SUS ou marca SUS, False caso contrário
    """
    # PRIMEIRO: Verifica o PERFIL SUS
    if usuario_tem_perfil_sus():
        print(f"[SUS] ✅ Usuário tem PERFIL SUS")
        return True
    
    # SEGUNDO: Se não tem perfil SUS, verifica MARCAS permitidas (apenas marca "SUS", não "SEOP")
    marcas_permitidas = session.get('marcas_permitidas', [])
    print(f"[SUS] Verificando acesso SUS - marcas_permitidas da sessão: {marcas_permitidas} (tipo: {type(marcas_permitidas)})")
    
    # Garante que marcas_permitidas é uma lista
    if not isinstance(marcas_permitidas, list):
        print(f"[SUS] ⚠️ marcas_permitidas não é uma lista, convertendo...")
        if marcas_permitidas:
            marcas_permitidas = [marcas_permitidas] if isinstance(marcas_permitidas, str) else list(marcas_permitidas)
        else:
            marcas_permitidas = []
    
    # Verifica se 'SUS' está na lista (case-insensitive)
    marcas_upper = [m.upper() if isinstance(m, str) else str(m).upper() for m in marcas_permitidas]
    tem_sus = 'SUS' in marcas_upper or 'SUS' in marcas_permitidas
    
    if tem_sus:
        print(f"[SUS] ✅ Usuário tem marca SUS nas marcas permitidas: {marcas_permitidas}")
        return True
    
    # Se não tem nem perfil SUS nem marca SUS, não tem acesso
    perfil_id = session.get('perfil_id')
    perfil_nome = 'N/A'
    if perfil_id:
        try:
            from app.utils.database import get_mysql_connection
            conn = get_mysql_connection()
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT PerfilNome FROM perfis WHERE PerfilID = %s", (perfil_id,))
            perfil_result = cursor.fetchone()
            cursor.close()
            conn.close()
            if perfil_result:
                perfil_nome = perfil_result.get('PerfilNome', 'N/A')
        except:
            pass
    
    print(f"[SUS] ❌ Usuário NÃO tem acesso SUS - Perfil: {perfil_nome}, Marcas: {marcas_permitidas}")
    return False


def usuario_tem_apenas_sus():
    """
    Verifica se o usuário tem APENAS marca/perfil SUS, sem outras marcas.
    
    Returns:
        bool: True se o usuário tem apenas SUS, False se tem SUS + outras marcas
    """
    tem_acesso_sus = usuario_tem_acesso_sus()
    if not tem_acesso_sus:
        return False
    
    marcas_permitidas = session.get('marcas_permitidas', [])
    # Remove SUS da lista para verificar se há outras marcas
    outras_marcas = [m for m in marcas_permitidas if m.upper() != 'SUS']
    
    # Se não tem outras marcas além de SUS, tem apenas SUS
    tem_apenas_sus = len(outras_marcas) == 0
    
    print(f"[SUS] usuario_tem_apenas_sus: {tem_apenas_sus} | Marcas: {marcas_permitidas} | Outras marcas: {outras_marcas}")
    return tem_apenas_sus


def aplicar_filtro_sus(base_where, base_params, usar_alias='s'):
    """
    Aplica filtro SUS nas queries baseado no acesso do usuário.
    
    Lógica:
    - Se tem PERFIL SUS: mostra TODOS os dados SUS (ConvenioCod), independente da marca
    - Se tem APENAS SUS (marca): mostra APENAS convênios SUS
    - Se tem SUS (marca) + outras marcas: não aplica filtro SUS (mostra tudo)
    - Se NÃO tem SUS: exclui convênios SUS
    
    Args:
        base_where: String SQL com cláusulas WHERE existentes
        base_params: Lista de parâmetros SQL existentes
        usar_alias: Alias da tabela solicitacoes (padrão: 's')
    
    Returns:
        tuple: (base_where_atualizado, base_params_atualizado)
    """
    tem_perfil_sus = usuario_tem_perfil_sus()
    tem_acesso_sus = usuario_tem_acesso_sus()
    tem_apenas_sus = usuario_tem_apenas_sus()
    
    if tem_perfil_sus:
        # Caso especial: PERFIL SUS - mostra TODOS os dados SUS (ConvenioCod), independente da marca
        # Não precisa adicionar filtro aqui, pois o filtro de marca já não será aplicado nas rotas
        print(f"[SUS] aplicar_filtro_sus: PERFIL SUS - não aplicando filtro SUS (será tratado pelo filtro de marca)")
        # Não adiciona filtro SUS aqui, pois quando tem perfil SUS, não aplicamos filtro de marca
    elif tem_acesso_sus:
        if tem_apenas_sus:
            # Caso 1: APENAS SUS (marca) - mostra apenas convênios SUS
            filtro_sus = f"""
                AND {usar_alias}.ConvenioCod IN ({','.join(['%s'] * len(SUS_CONVENIO_CODS))})
            """
            base_where += filtro_sus
            base_params.extend(SUS_CONVENIO_CODS)
            print(f"[SUS] aplicar_filtro_sus: APENAS SUS (marca) - ConvenioCod IN {SUS_CONVENIO_CODS}")
        else:
            # Caso 2: SUS (marca) + outras marcas - não aplica filtro SUS (mostra tudo)
            print(f"[SUS] aplicar_filtro_sus: SUS (marca) + outras marcas - não aplicando filtro SUS")
            # Não adiciona filtro SUS, deixa passar tudo
    else:
        # Caso 3: NÃO tem SUS - exclui convênios SUS
        filtro_excluir_sus = f"""
            AND {usar_alias}.ConvenioCod NOT IN ({','.join(['%s'] * len(SUS_CONVENIO_CODS))})
        """
        base_where += filtro_excluir_sus
        base_params.extend(SUS_CONVENIO_CODS)
        print(f"[SUS] aplicar_filtro_sus: NÃO SUS - ConvenioCod NOT IN {SUS_CONVENIO_CODS}")
    
    return base_where, base_params


def adicionar_filtro_sus_where_clause(where_clause, params, usar_alias='s'):
    """
    Adiciona filtro SUS a uma cláusula WHERE existente.
    
    Lógica:
    - Se tem PERFIL SUS: não aplica filtro SUS aqui (será tratado pelo filtro de marca nas rotas)
    - Se tem APENAS SUS (marca): mostra APENAS convênios SUS
    - Se tem SUS (marca) + outras marcas: não aplica filtro SUS (mostra tudo)
    - Se NÃO tem SUS: exclui convênios SUS
    
    Args:
        where_clause: String SQL com cláusulas WHERE existentes
        params: Lista de parâmetros SQL existentes
        usar_alias: Alias da tabela solicitacoes (padrão: 's')
    
    Returns:
        tuple: (where_clause_atualizado, params_atualizado)
    """
    tem_perfil_sus = usuario_tem_perfil_sus()
    tem_acesso_sus = usuario_tem_acesso_sus()
    tem_apenas_sus = usuario_tem_apenas_sus()
    
    if tem_perfil_sus:
        # Caso especial: PERFIL SUS - não aplica filtro SUS aqui
        # O filtro será tratado nas rotas que não aplicam filtro de marca quando tem perfil SUS
        print(f"[SUS] adicionar_filtro_sus_where_clause: PERFIL SUS - não aplicando filtro SUS aqui")
        # Não adiciona filtro SUS aqui
    elif tem_acesso_sus:
        if tem_apenas_sus:
            # Caso 1: APENAS SUS (marca) - mostra apenas convênios SUS
            filtro_sus = f"""
                AND {usar_alias}.ConvenioCod IN ({','.join(['%s'] * len(SUS_CONVENIO_CODS))})
            """
            where_clause += filtro_sus
            params.extend(SUS_CONVENIO_CODS)
            print(f"[SUS] adicionar_filtro_sus_where_clause: APENAS SUS (marca) - ConvenioCod IN {SUS_CONVENIO_CODS}")
        else:
            # Caso 2: SUS (marca) + outras marcas - não aplica filtro SUS (mostra tudo)
            print(f"[SUS] adicionar_filtro_sus_where_clause: SUS (marca) + outras marcas - não aplicando filtro SUS")
            # Não adiciona filtro SUS, deixa passar tudo
    else:
        # Caso 3: NÃO tem SUS - exclui convênios SUS
        filtro_excluir_sus = f"""
            AND {usar_alias}.ConvenioCod NOT IN ({','.join(['%s'] * len(SUS_CONVENIO_CODS))})
        """
        where_clause += filtro_excluir_sus
        params.extend(SUS_CONVENIO_CODS)
        print(f"[SUS] adicionar_filtro_sus_where_clause: NÃO SUS - ConvenioCod NOT IN {SUS_CONVENIO_CODS}")
    
    return where_clause, params
