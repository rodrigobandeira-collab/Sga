from flask import Blueprint, render_template, jsonify, redirect, request, flash, url_for, session, abort
from app.utils.decorators import login_required, perfil_required
from app.utils import modo_medico
from app.utils.database import get_mysql_connection
from app.utils.sus import adicionar_filtro_sus_where_clause
from urllib.parse import urlencode
from datetime import datetime, date, timedelta
import unicodedata
import re
import math # ✅ NOVA IMPORTAÇÃO para cálculo de paginação

bp = Blueprint("historico", __name__)

# Etapas em que a solicitação terminou: não contam como "parada".
# 11 Negada · 15 Cirurgia Realizada · 16 Cirurgia Cancelada · 17 Não Realizará
# 18 Faltou · 24 Desistência · 27 Exame Realizado · 36 Exame Não Realizado
# 37 Tratando por outro sistema (scripts/criar_status_outro_sistema.py)
STATUS_FINAIS = (11, 15, 16, 17, 18, 24, 27, 36, 37)
STATUS_CIRURGIA_REALIZADA = 15

# Tom da etapa na tela: andamento, espera, ok, alerta ou encerrada.
_TOM_ETAPA = {
    "ok": (9, 12, 15, 19, 20, 21, 27, 32),
    "espera": (4, 6, 7, 13, 22, 23, 25, 26, 28, 30, 31, 33, 34, 35, 38),
    "alerta": (8, 10, 11, 18, 36),
    "encerrada": (16, 17, 24, 37),
}


def tom_da_etapa(status_id):
    for tom, ids in _TOM_ETAPA.items():
        if status_id in ids:
            return tom
    return "andamento"


PERIODOS_RAPIDOS = {"mesant": "Mês anterior", "mes": "Mês atual", "ano": "Ano atual", "tudo": "Tudo"}


def _datas_do_periodo(chave):
    """'mes' → ('2026-09-01', '2026-09-23'); 'tudo' → ('', '')."""
    hoje = date.today()
    if chave == "mes":
        return hoje.replace(day=1).isoformat(), hoje.isoformat()
    if chave == "mesant":
        fim = hoje.replace(day=1) - timedelta(days=1)
        return fim.replace(day=1).isoformat(), fim.isoformat()
    if chave == "ano":
        return hoje.replace(month=1, day=1).isoformat(), hoje.isoformat()
    return "", ""

# ===========================
# Utilitários
# ===========================
def parse_datetime_safe(value):
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
    return None


def formatar_duracao(segundos):
    if segundos is None or segundos < 0:
        return "-"
    segundos = int(segundos)
    dias = segundos // 86400
    segundos %= 86400
    horas = segundos // 3600
    segundos %= 3600
    minutos = segundos // 60
    if dias > 0:
        return f"{dias}d {horas}h"
    elif horas > 0:
        return f"{horas}h {minutos}min"
    elif minutos > 0:
        return f"{minutos}min"
    else:
        return f"{segundos}s"


def formatar_data_br(data):
    if not data:
        return "--"
    if isinstance(data, datetime):
        return data.strftime("%d/%m/%Y %H:%M:%S")
    return str(data)


def formatar_data_br_somente_dia(data):
    if not data:
        return "--"
    if isinstance(data, datetime):
        return data.strftime("%d/%m/%Y")
    return str(data)


def slugify(text):
    """Remove acentos e espaços para gerar slug do status (ex: 'Pré Autorização' -> 'pre-autorizacao')."""
    if not text:
        return "---"
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("utf-8")
    text = re.sub(r"[^a-zA-Z0-9\-]+", "-", text.lower())
    return text.strip("-")


# ===========================
# Rota principal (Ajustada)
# ===========================
OLHOS = {"OD": "olho direito", "OE": "olho esquerdo", "AO": "ambos os olhos", "BI": "ambos os olhos"}


def _olhos(lateralidade):
    """'OE / OD' → [{"sigla": "OD", "nome": "olho direito"}, ...] (sem repetir)."""
    saida = []
    for parte in (lateralidade or "").replace(",", "/").split("/"):
        sigla = parte.strip().upper()
        if sigla and sigla not in [o["sigla"] for o in saida]:
            saida.append({"sigla": sigla, "nome": OLHOS.get(sigla, sigla)})
    return saida


def _cirurgia_mv(d, aviso):
    """Data, hora e sala da cirurgia na agenda do MV, prontas para a tela."""
    if not d or not d.get("inicio"):
        return None
    ini = d["inicio"]
    dias = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
    sem_hora = (ini.hour, ini.minute) == (0, 0)
    return {"dia": f"{dias[ini.weekday()]} {ini.strftime('%d/%m/%Y')}",
            "hora": "" if sem_hora else ini.strftime("%H:%M"),
            "sala": d.get("sala") or "", "situacao": d.get("situacao") or "",
            "atendimento": d.get("atendimento") or "", "aviso": aviso,
            "futura": ini.date() >= datetime.now().date()}


@bp.route("/historico")
@login_required
@perfil_required("Historico")
def historico_geral():
    """Histórico do modo ativo.

    Cirurgias e exames são fluxos diferentes, com tabelas diferentes: misturar
    os dois numa lista só produziria colunas vazias na metade das linhas. Quem
    escolhe é o modo de trabalho, o mesmo do menu e do painel.
    """
    from app.utils import modo as modo_util

    if modo_util.em_exames():
        return redirect(url_for("historico.historico_exames", **request.args))

    # ----------------------------
    # 🔹 Filtros recebidos via GET (multi-select)
    # ----------------------------
    def _lista(nome):
        """Valores de um filtro, SEM os vazios.

        O formulário manda todos os campos a cada envio, e um select em "Todos
        os médicos" manda `medico=`. Sem esta limpeza, getlist devolvia [''] —
        que é verdadeiro — e o filtro virava `MedicoNome IN ('')`, zerando a
        lista. Era o "escolhi o médico e parou de trazer": o culpado não era o
        médico escolhido, e sim o convênio e a etapa vazios que iam junto.
        """
        return [v.strip() for v in request.args.getlist(nome) if v and v.strip()]

    filtro_busca = request.args.get("busca", "").strip()
    filtro_medico = _lista("medico")
    filtro_convenio = _lista("convenio")
    filtro_marca = _lista("marca")
    filtro_empresa = _lista("empresa")
    filtro_etapa = _lista("etapa")
    # Cartão "Paradas há mais de 7 dias" como filtro: etapa atual não final e
    # sem mudar há mais de 7 dias (o mesmo critério do número do cartão).
    filtro_parada = request.args.get("parada") == "1"
    filtro_procedimento = _lista("procedimento")
    data_ini = request.args.get("data_ini", "").strip()
    data_fim = request.args.get("data_fim", "").strip()
    # Período rápido: vira data_ini/data_fim, e as datas digitadas mandam sobre
    # ele. "tudo" (padrão) mantém o comportamento de antes, sem recorte.
    periodo = request.args.get("periodo", "").strip() or ("custom" if (data_ini or data_fim) else "tudo")
    if not (data_ini or data_fim) and periodo in PERIODOS_RAPIDOS:
        data_ini, data_fim = _datas_do_periodo(periodo)
    elif periodo in PERIODOS_RAPIDOS and (data_ini, data_fim) != _datas_do_periodo(periodo):
        # O formulário manda o período junto com as datas. Datas digitadas: o
        # recorte é outro, e a tela não pode seguir dizendo "Tudo" ou "Mês atual".
        periodo = "custom"
    elif periodo == "custom" and not (data_ini or data_fim):
        # Datas apagadas: sem recorte nenhum, é o mesmo que "Tudo".
        periodo = "tudo"

    # ----------------------------
    # 🔹 Sessão e permissões
    # ----------------------------
    usuario_id = session.get("usuario_id")
    tipo_usuario = session.get("tipo_usuario", "comum").lower()
    nome_usuario = session.get("user", {}).get("Nome", "").strip()
    marcas_permitidas = session.get("marcas_permitidas", [])

    if not marcas_permitidas:
        flash("Usuário sem marcas associadas.", "error")
        return redirect(url_for("auth.logout"))

    # A trava que existia aqui — "Histórico só para perfil de médico" — devolvia
    # todo mundo para a tela inicial, enquanto o item continuava no menu: clicar
    # em Histórico não abria nada e não explicava por quê.
    #
    # E ela contradizia o próprio arquivo: daqui para baixo há ramos else para
    # usuário comum em cada consulta (lista de médicos, filtros, agregações).
    # Quem decide o acesso é o módulo "Historico" em perfil_modulo, verificado
    # pelo @perfil_required acima. O modo médico continua valendo para o que ele
    # sempre significou: restringir a lista às solicitações do próprio médico.

    # Verifica se o usuário tem acesso SUS (cachear para evitar múltiplas chamadas)
    from app.utils.sus import usuario_tem_acesso_sus, usuario_tem_apenas_sus, usuario_tem_perfil_sus
    tem_perfil_sus = usuario_tem_perfil_sus()
    tem_acesso_sus = usuario_tem_acesso_sus()
    tem_apenas_sus = usuario_tem_apenas_sus()
    print(f"[HISTORICO] tem_perfil_sus: {tem_perfil_sus}, tem_acesso_sus: {tem_acesso_sus}, tem_apenas_sus: {tem_apenas_sus} | Marcas permitidas: {marcas_permitidas}")

    placeholders_marcas = ",".join(["%s"] * len(marcas_permitidas))

    # ----------------------------
    # 🔹 Paginação
    # ----------------------------
    per_page = 20
    try:
        pagina_atual = max(1, int(request.args.get("page", 1)))
    except ValueError:
        pagina_atual = 1
    offset = (pagina_atual - 1) * per_page

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)

    # ----------------------------
    # 🔹 Médico vinculado ao usuário (modo médico: só solicitações dele)
    # ----------------------------
    # A consulta antiga lia um.MedicoCod, coluna que não existia na tabela real:
    # dava erro e o médico não abria o Histórico. E, sem vínculo, caía no nome
    # do USUÁRIO — que quase nunca é igual ao nome do médico no MV. Agora quem
    # decide é modo_medico: código do MV quando houver, nome do vínculo senão,
    # e nada (lista vazia) quando o vínculo não se resolve.
    ctx_medico = modo_medico.contexto_medico()
    if ctx_medico is not None:
        tipo_usuario = "medico"
        filtro_medico_sql, filtro_medico_params = modo_medico.filtro_sql(ctx_medico, "s")
        if not modo_medico.medicos_do_ctx(ctx_medico):
            flash("Seu usuário não está vinculado a um médico. Peça o vínculo em Configurações.", "error")
    # Secretária: um ou mais médicos; a lista de opções é a deles.
    medicos_do_usuario = modo_medico.nomes_do_ctx(ctx_medico)

    # ----------------------------
    # 🔹 Lista de médicos (otimizado - sem JOINs desnecessários)
    # ----------------------------
    if tipo_usuario == "medico":
        medicos = medicos_do_usuario
    else:
        # Monta WHERE usando CASE para tratar SUS como marca
        case_marca_medicos = "CASE WHEN ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE Marca END"
        
        # IMPORTANTE: Usuários com MARCA SUS têm acesso completo igual a PERFIL SUS
        if tem_perfil_sus or (tem_acesso_sus and not tem_apenas_sus):
            outras_marcas = [m for m in marcas_permitidas if m.upper() != 'SUS']
            if outras_marcas:
                marcas_filtro = ['SUS'] + outras_marcas
                placeholders = ','.join(['%s'] * len(marcas_filtro))
                where_medicos = f"WHERE ({case_marca_medicos}) IN ({placeholders}) AND MedicoNome <> ''"
                params_medicos = marcas_filtro
            else:
                where_medicos = f"WHERE ({case_marca_medicos}) = 'SUS' AND MedicoNome <> ''"
                params_medicos = []
        elif tem_acesso_sus and tem_apenas_sus:
            where_medicos = f"WHERE ({case_marca_medicos}) = 'SUS' AND MedicoNome <> ''"
            params_medicos = []
        else:
            placeholders = ','.join(['%s'] * len(marcas_permitidas))
            where_medicos = f"WHERE ({case_marca_medicos}) IN ({placeholders}) AND MedicoNome <> ''"
            params_medicos = marcas_permitidas
        
        # Filtro SUS já foi aplicado via CASE acima
        print(f"[HISTORICO] Query médicos - WHERE: {where_medicos[:150]}... | Params: {len(params_medicos)}")
        
        cursor.execute(f"""
            SELECT DISTINCT MedicoNome
            FROM solicitacoes
            {where_medicos}
            ORDER BY MedicoNome
            LIMIT 500;
        """, params_medicos)
        medicos = [r["MedicoNome"] for r in cursor.fetchall()]

    # ----------------------------
    # 🔹 WHERE dinâmico
    # ----------------------------
    filtros = []
    params = []

    # 🔍 Busca ignora datas
    if filtro_busca:
        termo = f"%{filtro_busca}%"
        filtros.append("""
            (s.PacienteNome LIKE %s OR
             s.PacienteID LIKE %s OR
             CAST(s.SolicitacaoID AS CHAR) LIKE %s)
        """)
        params += [termo, termo, termo]
    else:
        if data_ini:
            filtros.append("DATE(s.DataSolicitacao) >= %s")
            params.append(data_ini)
        if data_fim:
            filtros.append("DATE(s.DataSolicitacao) <= %s")
            params.append(data_fim)

    # Médico: modo médico — apenas solicitações do médico vinculado ao usuário
    # (usuario_medico). O ?medico= da URL é ignorado aqui: não pode alargar.
    if tipo_usuario == "medico":
        filtros.append(filtro_medico_sql)
        params.extend(filtro_medico_params)
        # Secretária escolhe entre os médicos dela: o ?medico= só estreita,
        # nunca alarga (vai em AND com o filtro do vínculo).
        if filtro_medico and len(medicos_do_usuario) > 1:
            filtros.append("s.MedicoNome IN (" + ",".join(["%s"] * len(filtro_medico)) + ")")
            params.extend(filtro_medico)
    elif filtro_medico:
        filtros.append("s.MedicoNome IN (" + ",".join(["%s"] * len(filtro_medico)) + ")")
        params.extend(filtro_medico)

    # Convênio
    if filtro_convenio:
        filtros.append("s.ConvenioNome IN (" + ",".join(["%s"] * len(filtro_convenio)) + ")")
        params.extend(filtro_convenio)

    # Marca usando CASE para tratar SUS como marca
    case_marca = "CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END"
    
    if filtro_marca:
        # Se filtro manual de marca foi selecionado, aplica sobre o CASE
        placeholders_filtro = ','.join(['%s'] * len(filtro_marca))
        filtros.append(f"({case_marca}) IN ({placeholders_filtro})")
        params.extend(filtro_marca)
    else:
        # Lógica:
        # - PERFIL SUS: mostra SUS + outras marcas permitidas
        # - Se tem APENAS SUS (marca): mostra apenas SUS
        # - Se tem SUS (marca) + outras marcas: mostra SUS + outras marcas
        # - Se NÃO tem SUS: mostra apenas marcas permitidas (sem SUS)
        # IMPORTANTE: Usuários com MARCA SUS têm acesso completo igual a PERFIL SUS
        if tem_perfil_sus or (tem_acesso_sus and not tem_apenas_sus):
            # Caso especial: PERFIL SUS ou MARCA SUS + outras marcas - mostra SUS + outras marcas permitidas
            outras_marcas = [m for m in marcas_permitidas if m.upper() != 'SUS']
            if outras_marcas:
                marcas_filtro = ['SUS'] + outras_marcas
                placeholders = ','.join(['%s'] * len(marcas_filtro))
                filtros.append(f"({case_marca}) IN ({placeholders})")
                params.extend(marcas_filtro)
                tipo_acesso = "PERFIL SUS" if tem_perfil_sus else "MARCA SUS"
                print(f"[HISTORICO] {tipo_acesso} - MarcaCalculada IN: {marcas_filtro}")
            else:
                # Apenas SUS (perfil ou marca)
                filtros.append(f"({case_marca}) = 'SUS'")
                tipo_acesso = "PERFIL SUS" if tem_perfil_sus else "MARCA SUS"
                print(f"[HISTORICO] {tipo_acesso} - apenas MarcaCalculada = 'SUS'")
        elif not tem_acesso_sus:
            # Caso: NÃO tem SUS - apenas marcas permitidas (sem SUS)
            placeholders = ','.join(['%s'] * len(marcas_permitidas))
            filtros.append(f"({case_marca}) IN ({placeholders})")
            params.extend(str(m).strip() for m in marcas_permitidas)
            print(f"[HISTORICO] NÃO SUS - MarcaCalculada IN: {marcas_permitidas}")
        else:
            # Caso: APENAS SUS (marca) - mostra apenas SUS
            filtros.append(f"({case_marca}) = 'SUS'")
            print(f"[HISTORICO] APENAS SUS (marca) - MarcaCalculada = 'SUS'")

    # Empresa
    if filtro_empresa:
        filtros.append("s.EmpresaNome IN (" + ",".join(["%s"] * len(filtro_empresa)) + ")")
        params.extend(filtro_empresa)

    # Procedimento
    if filtro_procedimento:
        filtros.append("s.ProcedimentoNome IN (" + ",".join(["%s"] * len(filtro_procedimento)) + ")")
        params.extend(filtro_procedimento)

    # O select de etapas não recorta pela própria etapa: escolhida uma, ele
    # ficava só com ela e não dava para trocar sem passar por "Todas".
    where_etapas = "WHERE " + " AND ".join(filtros) if filtros else ""
    params_etapas = list(params)

    # Etapa (nome do status atual)
    if filtro_etapa:
        filtros.append("last_ash.StatusNome IN (" + ",".join(["%s"] * len(filtro_etapa)) + ")")
        params.extend(filtro_etapa)

    # Os cartões do topo contam o recorte SEM o filtro de parada — senão clicar
    # em "Paradas" zeraria o "Tempo médio até a cirurgia".
    where_kpi = "WHERE " + " AND ".join(filtros) if filtros else ""
    params_kpi = list(params)
    if filtro_parada:
        filtros.append(f"last_ash.StatusID NOT IN ({','.join(str(i) for i in STATUS_FINAIS)}) "
                       "AND last_ash.DataRegistro < NOW() - INTERVAL 7 DAY")

    # Monta WHERE clause
    where_clause = "WHERE " + " AND ".join(filtros) if filtros else ""
    
    # Se não há filtros, precisa aplicar filtros baseados no acesso SUS usando CASE
    case_marca_empty = "CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END"
    
    if not where_clause:
        # IMPORTANTE: Usuários com MARCA SUS têm acesso completo igual a PERFIL SUS
        if tem_perfil_sus or (tem_acesso_sus and not tem_apenas_sus):
            # Caso especial: PERFIL SUS ou MARCA SUS + outras marcas - mostra SUS + outras marcas permitidas
            outras_marcas = [m for m in marcas_permitidas if m.upper() != 'SUS']
            if outras_marcas:
                marcas_filtro = ['SUS'] + outras_marcas
                placeholders = ','.join(['%s'] * len(marcas_filtro))
                where_clause = f"WHERE ({case_marca_empty}) IN ({placeholders})"
                params = marcas_filtro
                tipo_acesso = "PERFIL SUS" if tem_perfil_sus else "MARCA SUS"
                print(f"[HISTORICO] WHERE vazio - {tipo_acesso}, MarcaCalculada IN: {marcas_filtro}")
            else:
                where_clause = f"WHERE ({case_marca_empty}) = 'SUS'"
                params = []
                tipo_acesso = "PERFIL SUS" if tem_perfil_sus else "MARCA SUS"
                print(f"[HISTORICO] WHERE vazio - {tipo_acesso}, apenas MarcaCalculada = 'SUS'")
        elif tem_acesso_sus and tem_apenas_sus:
            # Caso: APENAS SUS (marca) - mostra apenas SUS
            where_clause = f"WHERE ({case_marca_empty}) = 'SUS'"
            params = []
            print(f"[HISTORICO] WHERE vazio - APENAS SUS (marca), MarcaCalculada = 'SUS'")
        else:
            # Caso: NÃO tem SUS - apenas marcas permitidas (sem SUS)
            placeholders = ','.join(['%s'] * len(marcas_permitidas))
            where_clause = f"WHERE ({case_marca_empty}) IN ({placeholders})"
            params = [str(m).strip() for m in marcas_permitidas]
            print(f"[HISTORICO] WHERE vazio - NÃO SUS, MarcaCalculada IN: {marcas_permitidas}")
    
    where_sem_sus = where_clause if where_clause else "WHERE 1=1"
    params_sem_sus = list(params)

    # Filtro SUS já foi aplicado via CASE na construção do WHERE acima
    # Não precisa chamar adicionar_filtro_sus_where_clause aqui
    
    print(f"[HISTORICO] tem_perfil_sus: {tem_perfil_sus}, tem_acesso_sus: {tem_acesso_sus}, tem_apenas_sus: {tem_apenas_sus}")
    print(f"[HISTORICO] ========== WHERE CLAUSE FINAL ==========")
    print(f"[HISTORICO] WHERE clause: {where_clause}")
    print(f"[HISTORICO] Params ({len(params)}): {params}")
    print(f"[HISTORICO] ========================================")

    # ----------------------------
    # 🔹 Combos dinâmicos - query COM filtros SUS aplicados usando CASE (otimizado)
    # ----------------------------
    # Monta WHERE base uma única vez para todas as queries de combos usando CASE
    case_marca_combo = "CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END"
    
    # IMPORTANTE: Usuários com MARCA SUS têm acesso completo igual a PERFIL SUS
    if tem_perfil_sus or (tem_acesso_sus and not tem_apenas_sus):
        outras_marcas = [m for m in marcas_permitidas if m.upper() != 'SUS']
        if outras_marcas:
            marcas_filtro = ['SUS'] + outras_marcas
            placeholders_combo = ','.join(['%s'] * len(marcas_filtro))
            where_combo_base = f"WHERE ({case_marca_combo}) IN ({placeholders_combo})"
            params_combo_base = marcas_filtro
        else:
            where_combo_base = f"WHERE ({case_marca_combo}) = 'SUS'"
            params_combo_base = []
    elif tem_acesso_sus and tem_apenas_sus:
        where_combo_base = f"WHERE ({case_marca_combo}) = 'SUS'"
        params_combo_base = []
    else:
        placeholders_combo = ','.join(['%s'] * len(marcas_permitidas))
        where_combo_base = f"WHERE ({case_marca_combo}) IN ({placeholders_combo})"
        params_combo_base = [str(m).strip() for m in marcas_permitidas]
    
    # Os combos (convênio, empresa, procedimento) também saem só das
    # solicitações do médico: são nomes tirados de pacientes que não são dele.
    if tipo_usuario == "medico":
        where_combo_base = f"{where_combo_base} AND {filtro_medico_sql}"
        params_combo_base = list(params_combo_base) + list(filtro_medico_params)

    def listar_distintos(campo):
        sql = f"""
            SELECT DISTINCT s.{campo}
            FROM solicitacoes s
            {where_combo_base}
            AND s.{campo} IS NOT NULL AND s.{campo} <> ''
            ORDER BY s.{campo}
            LIMIT 500;
        """
        cursor.execute(sql, params_combo_base)
        return [r[campo] for r in cursor.fetchall()]

    convenios = listar_distintos("ConvenioNome")
    marcas_data = listar_distintos("Marca")
    marcas = sorted(set(str(m) for m in marcas_permitidas) | set(str(m) for m in marcas_data))
    empresas = listar_distintos("EmpresaNome")
    procedimentos = listar_distintos("ProcedimentoNome")

    # ----------------------------
    # 🔹 Etapas filtro (nome do último status) - otimizado usando CASE
    # ----------------------------
    try:
        # Usa a mesma estrutura da query principal para consistência
        # where_clause já contém o CASE aplicado
        cursor.execute(f"""
            SELECT DISTINCT sa.StatusNome AS StatusNome
            FROM solicitacoes s
            INNER JOIN autorizacaostatushistorico ash ON ash.SolicitacaoID = s.SolicitacaoID
            INNER JOIN statusautorizacao sa ON sa.StatusID = ash.StatusID
            INNER JOIN (
                SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                FROM autorizacaostatushistorico
                GROUP BY SolicitacaoID
            ) ult ON ult.SolicitacaoID = ash.SolicitacaoID AND ult.MaxStatusHistoricoID = ash.StatusHistoricoID
            {where_etapas}
            ORDER BY sa.StatusNome;
        """, params_etapas)
        etapas_filtro = [r["StatusNome"] for r in cursor.fetchall()]
        # A escolhida segue na lista mesmo sem guia no recorte, senão o select
        # mostraria "Todas as etapas" com o filtro ligado.
        etapas_filtro += [e for e in filtro_etapa if e not in etapas_filtro]
        print(f"[HISTORICO] Etapas encontradas: {len(etapas_filtro)}")
    except Exception as e:
        print(f"[HISTORICO] ERRO na query de etapas: {e}")
        import traceback
        traceback.print_exc()
        etapas_filtro = []

    # ----------------------------
    # 🔹 Query principal (otimizada - usando índices e subqueries mais eficientes)
    # ----------------------------
    query = f"""
        SELECT
            s.SolicitacaoID, s.PacienteID, s.PacienteNome,
            s.ConvenioNome, s.MedicoNome, s.EmpresaNome, s.Marca,
            s.PacienteTelefone AS Telefone, s.DataSolicitacao,
            GROUP_CONCAT(DISTINCT s.Lateralidade SEPARATOR ' / ') AS Lateralidade,
            GROUP_CONCAT(DISTINCT s.ProcedimentoNome SEPARATOR '||') AS Procedimentos,
            MAX(s.CirurgiaISN) AS CirurgiaISN,
            last_ash.StatusNome AS UltimoStatus,
            last_ash.StatusID AS StatusID,
            last_ash.DataRegistro AS UltimaData,
            TIMESTAMPDIFF(SECOND, last_ash.DataRegistro, NOW()) AS DuracaoSegundos,
            o.OrientadorNome,
            a.UltimoAgendamento AS DataAgendamento
        FROM solicitacoes s
        LEFT JOIN (
            SELECT 
                ash.SolicitacaoID, 
                sa.StatusNome, 
                ash.DataRegistro, 
                sa.StatusID
            FROM autorizacaostatushistorico ash
            INNER JOIN statusautorizacao sa ON sa.StatusID = ash.StatusID
            INNER JOIN (
                SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                FROM autorizacaostatushistorico
                GROUP BY SolicitacaoID
            ) ult ON ult.SolicitacaoID = ash.SolicitacaoID 
                AND ult.MaxStatusHistoricoID = ash.StatusHistoricoID
        ) last_ash ON last_ash.SolicitacaoID = s.SolicitacaoID
        LEFT JOIN (
            SELECT 
                ag1.SolicitacaoID,
                ag1.OrientadorID,
                ag1.DataAgendamento AS UltimoAgendamento
            FROM agendamentos ag1
            INNER JOIN (
                SELECT 
                    SolicitacaoID,
                    MAX(DataAgendamento) AS MaxData
                FROM agendamentos
                WHERE StatusAgendamento <> 'Cancelado'
                GROUP BY SolicitacaoID
            ) ag2 ON ag2.SolicitacaoID = ag1.SolicitacaoID
                 AND ag1.DataAgendamento = ag2.MaxData
        ) a ON a.SolicitacaoID = s.SolicitacaoID
        LEFT JOIN orientadores o ON o.OrientadorID = a.OrientadorID
        {where_clause}
        GROUP BY s.SolicitacaoID
        ORDER BY s.DataSolicitacao DESC, s.SolicitacaoID DESC
        LIMIT %s OFFSET %s;
    """
    print(f"[HISTORICO] ========== QUERY PRINCIPAL COMPLETA ==========")
    print(f"[HISTORICO] {query}")
    print(f"[HISTORICO] Params: {params + [per_page, offset]}")
    print(f"[HISTORICO] ==============================================")

    query_simples = f"""
        SELECT
            s.SolicitacaoID, s.PacienteID, s.PacienteNome,
            s.ConvenioNome, s.MedicoNome, s.EmpresaNome, s.Marca,
            s.PacienteTelefone AS Telefone, s.DataSolicitacao,
            GROUP_CONCAT(DISTINCT s.Lateralidade SEPARATOR ' / ') AS Lateralidade,
            GROUP_CONCAT(DISTINCT s.ProcedimentoNome SEPARATOR '||') AS Procedimentos,
            MAX(s.CirurgiaISN) AS CirurgiaISN,
            NULL AS UltimoStatus, NULL AS StatusID, NULL AS UltimaData, NULL AS DuracaoSegundos,
            NULL AS OrientadorNome, NULL AS DataAgendamento
        FROM solicitacoes s
        {where_sem_sus}
        GROUP BY s.SolicitacaoID
        ORDER BY s.DataSolicitacao DESC, s.SolicitacaoID DESC
        LIMIT %s OFFSET %s;
    """
    try:
        cursor.execute(query, params + [per_page, offset])
        solicitacoes = cursor.fetchall()
        if len(solicitacoes) == 0 and where_clause != where_sem_sus:
            cursor.execute(query.replace(where_clause, where_sem_sus), params_sem_sus + [per_page, offset])
            solicitacoes = cursor.fetchall()
            if solicitacoes:
                where_clause, params = where_sem_sus, params_sem_sus
                print(f"[HISTORICO] Fallback sem filtro SUS: {len(solicitacoes)} registros")
        if len(solicitacoes) == 0 and len(params_sem_sus) > 0:
            cursor.execute(query_simples, params_sem_sus + [per_page, offset])
            solicitacoes = cursor.fetchall()
            if solicitacoes:
                where_clause, params = where_sem_sus, params_sem_sus
                print(f"[HISTORICO] Fallback query simplificada: {len(solicitacoes)} registros")
    except Exception as e:
        print(f"[HISTORICO] ERRO query principal: {e}")
        try:
            cursor.execute(query.replace(where_clause, where_sem_sus), params_sem_sus + [per_page, offset])
            solicitacoes = cursor.fetchall()
            where_clause, params = where_sem_sus, params_sem_sus
        except Exception:
            try:
                cursor.execute(query_simples, params_sem_sus + [per_page, offset])
                solicitacoes = cursor.fetchall()
                where_clause, params = where_sem_sus, params_sem_sus
            except Exception:
                solicitacoes = []

    # ----------------------------
    # 🔹 Totais (otimizado - uma única query)
    # Quando filtro_etapa está ativo, where_clause usa last_ash → precisa do mesmo JOIN da query principal
    # ----------------------------
    try:
        if filtro_etapa or filtro_parada:
            # Query com JOIN last_ash (obrigatório quando filtramos por etapa/status)
            cursor.execute(f"""
                SELECT 
                    COUNT(DISTINCT s.SolicitacaoID) AS total_solicitacoes,
                    COUNT(*) AS total_procedimentos
                FROM solicitacoes s
                LEFT JOIN (
                    SELECT ash.SolicitacaoID, sa.StatusNome, sa.StatusID, ash.DataRegistro, ash.StatusHistoricoID
                    FROM autorizacaostatushistorico ash
                    INNER JOIN statusautorizacao sa ON sa.StatusID = ash.StatusID
                    INNER JOIN (
                        SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                        FROM autorizacaostatushistorico
                        GROUP BY SolicitacaoID
                    ) ult ON ult.SolicitacaoID = ash.SolicitacaoID
                        AND ult.MaxStatusHistoricoID = ash.StatusHistoricoID
                ) last_ash ON last_ash.SolicitacaoID = s.SolicitacaoID
                {where_clause};
            """, params)
        else:
            cursor.execute(f"""
                SELECT 
                    COUNT(DISTINCT s.SolicitacaoID) AS total_solicitacoes,
                    COUNT(*) AS total_procedimentos
                FROM solicitacoes s
                {where_clause};
            """, params)
        resultado = cursor.fetchone()
        total_solicitacoes = resultado["total_solicitacoes"]
        total_procedimentos = resultado["total_procedimentos"]
        print(f"[HISTORICO] Total de solicitações: {total_solicitacoes} | Total de procedimentos: {total_procedimentos}")
    except Exception as e:
        print(f"[HISTORICO] ERRO na query de totais: {e}")
        import traceback
        traceback.print_exc()
        total_solicitacoes = 0
        total_procedimentos = 0

    total_paginas = math.ceil(total_solicitacoes / per_page) if total_solicitacoes > 0 else 1
    # Página além do fim (link antigo, recorte que encolheu): vai para a última.
    if pagina_atual > total_paginas:
        args_ultima = request.args.copy()
        args_ultima["page"] = total_paginas
        cursor.close()
        conn.close()
        return redirect("?" + urlencode(list(args_ultima.items(multi=True))))

    # Paradas e tempo até a cirurgia: mesmo recorte da lista. O FROM traz o
    # last_ash sempre, porque o where_clause pode citá-lo (filtro de etapa).
    kpis = {"paradas": 0, "parada_comum": "", "tempo_cirurgia": None}
    from_com_ultima = f"""
        FROM solicitacoes s
        LEFT JOIN (
            SELECT ash.SolicitacaoID, sa.StatusNome, sa.StatusID, ash.DataRegistro
            FROM autorizacaostatushistorico ash
            INNER JOIN statusautorizacao sa ON sa.StatusID = ash.StatusID
            INNER JOIN (
                SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                FROM autorizacaostatushistorico GROUP BY SolicitacaoID
            ) ult ON ult.SolicitacaoID = ash.SolicitacaoID
                 AND ult.MaxStatusHistoricoID = ash.StatusHistoricoID
        ) last_ash ON last_ash.SolicitacaoID = s.SolicitacaoID
        {where_kpi}"""
    finais = ",".join(str(i) for i in STATUS_FINAIS)
    try:
        cursor.execute(f"""
            SELECT t.StatusNome, COUNT(*) n FROM (
                SELECT DISTINCT s.SolicitacaoID, last_ash.StatusNome
                {from_com_ultima}
                {'AND' if where_kpi else 'WHERE'} last_ash.StatusID NOT IN ({finais})
                  AND last_ash.DataRegistro < NOW() - INTERVAL 7 DAY
            ) t GROUP BY t.StatusNome ORDER BY n DESC
        """, params_kpi)
        grupos = cursor.fetchall()
        kpis["paradas"] = sum(g["n"] for g in grupos)
        # Total do recorte sem o filtro de parada (o cartão "Solicitações").
        cursor.execute(f"SELECT COUNT(DISTINCT s.SolicitacaoID) n {from_com_ultima}", params_kpi)
        kpis["total"] = (cursor.fetchone() or {}).get("n")
        kpis["parada_comum"] = grupos[0]["StatusNome"] if grupos else ""

        cursor.execute(f"""
            SELECT ROUND(AVG(DATEDIFF(r.Realizada, t.DataSolicitacao))) dias FROM (
                SELECT s.SolicitacaoID, MIN(s.DataSolicitacao) DataSolicitacao
                {from_com_ultima}
                GROUP BY s.SolicitacaoID
            ) t
            JOIN (
                SELECT SolicitacaoID, MIN(DataRegistro) Realizada
                FROM autorizacaostatushistorico WHERE StatusID = %s GROUP BY SolicitacaoID
            ) r ON r.SolicitacaoID = t.SolicitacaoID
        """, params_kpi + [STATUS_CIRURGIA_REALIZADA])
        linha = cursor.fetchone()
        kpis["tempo_cirurgia"] = int(linha["dias"]) if linha and linha["dias"] is not None else None
    except Exception:
        import traceback
        traceback.print_exc()

    # ----------------------------
    # 🔹 Pós-processamento
    # ----------------------------
    for s in solicitacoes:
        s["Procedimentos"] = s["Procedimentos"].split("||") if s.get("Procedimentos") else []
        s["DataSolicitacao"] = formatar_data_br_somente_dia(parse_datetime_safe(s["DataSolicitacao"]))
        s["UltimoStatusSlug"] = slugify(s.get("UltimoStatus"))
        s["DuracaoAtual"] = formatar_duracao(s["DuracaoSegundos"]) if s.get("DuracaoSegundos") else "-"
        s["DataAgendamento"] = formatar_data_br_somente_dia(parse_datetime_safe(s.get("DataAgendamento")))

        # 🔥 EXIBIR AGENDAMENTO APENAS NOS STATUS 2 e 3
        s["MostrarAgendamento"] = s["StatusID"] in (2, 3)

        s["Tom"] = tom_da_etapa(s.get("StatusID"))
        dias = (s.get("DuracaoSegundos") or 0) // 86400
        s["DiasEtapa"] = dias
        s["Parada"] = dias > 7 and s.get("StatusID") not in STATUS_FINAIS
        s["Finalizada"] = s.get("StatusID") in STATUS_FINAIS

    # Olho e data/hora da cirurgia na agenda do MV (aviso da solicitação). Uma
    # consulta ao MV para a página toda; sem MV a linha só não mostra a data.
    try:
        from app.utils import mv_cirurgia_mapa
        mv = mv_cirurgia_mapa.dados_avisos([s_.get("CirurgiaISN") for s_ in solicitacoes])
    except Exception as e:
        print(f"[HISTORICO] avisos do MV: {e}")
        mv = {}
    for s_ in solicitacoes:
        s_["Olhos"] = _olhos(s_.get("Lateralidade"))
        s_["Cirurgia"] = _cirurgia_mv(mv.get(int(s_["CirurgiaISN"])) if s_.get("CirurgiaISN") else None,
                                      s_.get("CirurgiaISN"))

    # ----------------------------
    # 🔹 Query string para paginação
    # ----------------------------
    args = request.args.copy()
    if "page" in args:
        del args["page"]
    query_string = urlencode(list(args.items(multi=True)))

    # ----------------------------
    # 🔹 Contexto final
    # ----------------------------
    # Orçamentos de cada solicitação da página (só número, para a linha).
    try:
        from app.utils import orcamento_credito
        orcs = orcamento_credito.orcamentos_das_solicitacoes(
            [s_.get("SolicitacaoID") for s_ in solicitacoes])
        for s_ in solicitacoes:
            s_["Orcamentos"] = [o["NumeroMV"] for o in orcs.get(s_.get("SolicitacaoID"), [])
                                if o.get("Status") != "Cancelado"]
    except Exception as e:
        print(f"[HISTORICO] orçamentos da lista: {e}")

    context = {
        "solicitacoes": solicitacoes,
        "pagina_atual": pagina_atual,
        "total_paginas": total_paginas,
        "query_string": query_string,
        "total_solicitacoes": total_solicitacoes,
        "total_procedimentos": total_procedimentos,
        "kpis": kpis,
        "periodo": periodo,
        # O template esconde o filtro de médico no modo médico; antes ninguém
        # passava esta variável e o select aparecia para o próprio médico.
        "tipo_usuario": tipo_usuario,

        "filtros": {
            "busca": filtro_busca,
            "medico": filtro_medico,
            "convenio": filtro_convenio,
            "marca": filtro_marca,
            "empresa": filtro_empresa,
            "procedimento": filtro_procedimento,
            "etapa": filtro_etapa,
            "parada": filtro_parada,
            "data_ini": data_ini,
            "data_fim": data_fim,
        },

        "medicos": medicos,
        "convenios": convenios,
        "marcas": marcas,
        "empresas": empresas,
        "procedimentos": procedimentos,
        "etapas_filtro": etapas_filtro,
    }

    cursor.close()
    conn.close()

    # Template novo em arquivo próprio: templates recarregam do disco e a rota
    # só depois do restart — reusar o nome faria o processo antigo renderizar o
    # layout novo com os dados velhos.
    context["somente_leitura"] = ctx_medico is not None
    # Nome da etapa "Cirurgia Realizada": o cartão do tempo médio filtra por ela.
    try:
        conn2 = get_mysql_connection(); cur2 = conn2.cursor(dictionary=True)
        cur2.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (STATUS_CIRURGIA_REALIZADA,))
        context["etapa_realizada"] = (cur2.fetchone() or {}).get("StatusNome") or ""
        cur2.close(); conn2.close()
    except Exception:
        context["etapa_realizada"] = ""
    return render_template("historico_lista.html", **context)



# ======================================
# 🔹 Rotas restantes (sem alterações)
# ======================================

@bp.route("/filtros_opcoes")
@login_required     # devolvia nomes de médicos, convênios e empresas sem login
def filtros_opcoes():
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)
    marcas_permitidas = session.get("marcas_permitidas", []) or []

    # ==========================
    # 🔹 Filtros recebidos
    # ==========================
    medico = request.args.get("medico", "").strip()
    convenio = request.args.get("convenio", "").strip()
    marca = request.args.get("marca", "").strip()
    empresa = request.args.get("empresa", "").strip()
    procedimento = request.args.get("procedimento", "").strip()
    etapa = request.args.get("etapa", "").strip()

    # ==========================
    # 🔹 Subquery com último status
    # ==========================
    base_from = """
        FROM solicitacoes s
        LEFT JOIN (
            SELECT 
                ash.SolicitacaoID,
                sa.StatusNome
            FROM autorizacaostatushistorico ash
            JOIN statusautorizacao sa ON sa.StatusID = ash.StatusID
            WHERE (ash.SolicitacaoID, ash.Posicao) IN (
                SELECT SolicitacaoID, MAX(Posicao)
                FROM autorizacaostatushistorico
                GROUP BY SolicitacaoID
            )
        ) last_ash ON last_ash.SolicitacaoID = s.SolicitacaoID
    """

    # ==========================
    # 🔹 WHERE dinâmico
    # ==========================
    filtros = []
    params = []

    ctx_medico = modo_medico.contexto_medico()
    if ctx_medico is not None:
        # Modo médico: as opções saem só das solicitações dele, e o ?medico=
        # da URL não troca de médico.
        trecho, extra = modo_medico.filtro_sql(ctx_medico, "s")
        filtros.append(trecho)
        params.extend(extra)
    elif medico:
        filtros.append("s.MedicoNome = %s")
        params.append(medico)
    if convenio:
        filtros.append("s.ConvenioNome = %s")
        params.append(convenio)
    if marca:
        # Usa CASE para tratar SUS como marca
        case_marca_filtro = "CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END"
        filtros.append(f"({case_marca_filtro}) = %s")
        params.append(marca)
    if empresa:
        filtros.append("s.EmpresaNome = %s")
        params.append(empresa)
    if procedimento:
        filtros.append("s.ProcedimentoNome = %s")
        params.append(procedimento)
    if etapa:
        filtros.append("last_ash.StatusNome = %s")
        params.append(etapa)

    where_clause = "WHERE " + " AND ".join(filtros) if filtros else ""

    # ==========================
    # 🔹 Consultas individuais
    # ==========================
    def query_lista(campo, alias=None):
        # Uma expressão (o CASE da marca) não tem nome depois do ponto: o alias
        # virava "Marca END", SQL inválido, e a rota inteira dava 500.
        campo_alias = alias or campo.split('.')[-1]  # remove o "s." se houver
        cursor.execute(f"""
            SELECT DISTINCT {campo} AS {campo_alias}
            {base_from}
            {where_clause}
            ORDER BY {campo};
        """, params)
        return [r[campo_alias] for r in cursor.fetchall() if r[campo_alias]]


    medicos = query_lista("s.MedicoNome")
    convenios = query_lista("s.ConvenioNome")
    # Usa CASE para tratar SUS como marca na query de marcas
    marcas_data = query_lista("CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END", "Marca")
    marcas = sorted(set(str(m) for m in marcas_permitidas) | set(str(m) for m in marcas_data))
    empresas = query_lista("s.EmpresaNome")
    procedimentos = query_lista("s.ProcedimentoNome")

    # ==========================
    # 🔹 Etapas (último status)
    # ==========================
    cursor.execute(f"""
        SELECT DISTINCT last_ash.StatusNome AS StatusNome
        {base_from}
        {where_clause}
        ORDER BY last_ash.StatusNome;
    """, params)
    etapas = [r["StatusNome"] for r in cursor.fetchall() if r["StatusNome"]]

    # ==========================
    # 🔹 Datas mínima e máxima
    # ==========================
    cursor.execute(f"""
        SELECT 
            MIN(DATE(s.DataSolicitacao)) AS DataMin,
            MAX(DATE(s.DataSolicitacao)) AS DataMax
        {base_from}
        {where_clause};
    """, params)
    datas = cursor.fetchone()
    data_min = datas["DataMin"].strftime("%Y-%m-%d") if datas["DataMin"] else None
    data_max = datas["DataMax"].strftime("%Y-%m-%d") if datas["DataMax"] else None

    conn.close()

    # ==========================
    # 🔹 Retorno JSON
    # ==========================
    return jsonify({
        "medicos": medicos,
        "convenios": convenios,
        "marcas": marcas,
        "empresas": empresas,
        "procedimentos": procedimentos,
        "etapas": etapas,
        "data_min": data_min,
        "data_max": data_max
    })


def _orcamentos_painel(solicitacao_id):
    """Orçamentos da solicitação para a gaveta (falha = lista vazia)."""
    try:
        from app.utils import orcamento_credito
        lista = orcamento_credito.orcamentos_das_solicitacoes([solicitacao_id]).get(solicitacao_id, [])
    except Exception as e:
        print(f"[HISTORICO] orçamentos do painel: {e}")
        return []
    return [{"numero": o["NumeroMV"],
             "valor": f"R$ {float(o['ValorTotal'] or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
             "status": o.get("Status") or "Ativo",
             "data": o["CriadoEm"].strftime("%d/%m/%Y") if o.get("CriadoEm") else "",
             "por": o.get("CriadoPor") or ""} for o in lista]


@bp.route("/historico/<string:solicitacao_id>/painel")
@login_required
@perfil_required("Historico")
def historico_painel(solicitacao_id):
    """Tudo o que a gaveta de detalhe do Histórico mostra, em JSON.

    Resumo, etapas com duração e todos os comentários da solicitação numa ida
    só. A auditoria não vem aqui: a aba dela usa a rota /auditoria/<id>/modal,
    a mesma do modal das telas de Autorização.
    """
    from app.routes.comentarios import _quando, _iniciais, _cor_avatar
    # Modo médico: solicitação de outro médico responde como inexistente — um
    # 403 confirmaria que o id existe.
    if modo_medico.solicitacao_alheia(solicitacao_id):
        return jsonify({"erro": "Solicitação não encontrada"}), 404
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("""
            SELECT s.SolicitacaoID, s.PacienteNome, s.PacienteID, s.MedicoNome,
                   s.ConvenioNome, s.EmpresaNome, s.Marca, s.DataSolicitacao,
                   s.PacienteTelefone AS Telefone,
                   GROUP_CONCAT(DISTINCT s.Lateralidade SEPARATOR ' / ') AS Lateralidade,
                   MAX(s.CirurgiaISN) AS CirurgiaISN,
                   GROUP_CONCAT(DISTINCT CONCAT(s.ProcedimentoNome, '##', COALESCE(s.ProcedimentoID, ''))
                                SEPARATOR '||') AS Procedimentos
              FROM solicitacoes s WHERE s.SolicitacaoID = %s GROUP BY s.SolicitacaoID
        """, (solicitacao_id,))
        info = cur.fetchone()
        if not info:
            return jsonify({"erro": "Solicitação não encontrada"}), 404

        procs = []
        for item in (info.get("Procedimentos") or "").split("||"):
            if item:
                nome, _, cod = item.partition("##")
                procs.append({"nome": nome, "cod": cod})

        cur.execute("""
            SELECT a.DataAgendamento, o.OrientadorNome
              FROM agendamentos a LEFT JOIN orientadores o ON o.OrientadorID = a.OrientadorID
             WHERE a.SolicitacaoID = %s AND a.StatusAgendamento <> 'Cancelado'
             ORDER BY a.DataAgendamento DESC LIMIT 1
        """, (solicitacao_id,))
        ag = cur.fetchone()

        cur.execute("""
            SELECT ash.StatusHistoricoID, ash.StatusID, sa.StatusNome, ash.DataRegistro,
                   (SELECT COUNT(*) FROM statuscomentario c
                     WHERE c.StatusHistoricoID = ash.StatusHistoricoID
                       AND c.ComentarioTexto IS NOT NULL AND c.ComentarioTexto <> '') AS Comentarios
              FROM autorizacaostatushistorico ash
              JOIN statusautorizacao sa ON sa.StatusID = ash.StatusID
             WHERE ash.SolicitacaoID = %s
             ORDER BY ash.Posicao ASC, ash.StatusHistoricoID ASC
        """, (solicitacao_id,))
        etapas_raw = cur.fetchall()

        cur.execute("""
            SELECT sa.StatusNome, sa.StatusID, c.ComentarioTexto, c.DataRegistro, u.Nome AS Autor
              FROM statuscomentario c
              JOIN autorizacaostatushistorico ash ON ash.StatusHistoricoID = c.StatusHistoricoID
              JOIN statusautorizacao sa ON sa.StatusID = ash.StatusID
              LEFT JOIN usuarios u ON u.UsuarioID = c.UsuarioID
             WHERE ash.SolicitacaoID = %s
               AND c.ComentarioTexto IS NOT NULL AND c.ComentarioTexto <> ''
             ORDER BY c.DataRegistro ASC
        """, (solicitacao_id,))
        coms = cur.fetchall()
    finally:
        cur.close()
        conn.close()

    cirurgia = None
    if info.get("CirurgiaISN"):
        try:
            from app.utils import mv_cirurgia_mapa
            aviso = int(info["CirurgiaISN"])
            cirurgia = _cirurgia_mv(mv_cirurgia_mapa.dados_avisos([aviso]).get(aviso), aviso)
        except Exception as e:
            print(f"[HISTORICO] aviso do MV: {e}")

    agora = datetime.now()
    etapas = []
    for i, e in enumerate(etapas_raw):
        ini = parse_datetime_safe(e["DataRegistro"])
        fim = parse_datetime_safe(etapas_raw[i + 1]["DataRegistro"]) if i + 1 < len(etapas_raw) else agora
        atual = i == len(etapas_raw) - 1
        segundos = (fim - ini).total_seconds() if ini and fim else 0
        etapas.append({
            "id": e["StatusHistoricoID"], "nome": e["StatusNome"], "tom": tom_da_etapa(e["StatusID"]),
            "data": formatar_data_br(ini), "duracao": formatar_duracao(segundos) if segundos else "—",
            "comentarios": int(e["Comentarios"] or 0), "atual": atual,
            "parada": atual and segundos > 7 * 86400 and e["StatusID"] not in STATUS_FINAIS,
        })

    primeira = parse_datetime_safe(etapas_raw[0]["DataRegistro"]) if etapas_raw else None
    ultima = etapas[-1] if etapas else None
    dias_atual = 0
    if etapas_raw:
        ini_atual = parse_datetime_safe(etapas_raw[-1]["DataRegistro"])
        dias_atual = (agora - ini_atual).days if ini_atual else 0
    return jsonify({
        "id": info["SolicitacaoID"], "paciente": info.get("PacienteNome") or "",
        "prontuario": info.get("PacienteID") or "", "medico": info.get("MedicoNome") or "",
        "convenio": info.get("ConvenioNome") or "", "empresa": info.get("EmpresaNome") or "",
        "marca": info.get("Marca") or "", "telefone": info.get("Telefone") or "",
        "lateralidade": " / ".join(f"{o['sigla']} ({o['nome']})" for o in _olhos(info.get("Lateralidade"))),
        "cirurgia": cirurgia,
        "data": formatar_data_br_somente_dia(parse_datetime_safe(info.get("DataSolicitacao"))),
        "agendamento": (formatar_data_br_somente_dia(parse_datetime_safe(ag["DataAgendamento"]))
                        + (f" · {ag['OrientadorNome']}" if ag.get("OrientadorNome") else "")) if ag else "",
        "procedimentos": procs,
        "etapas": etapas,
        "etapa_atual": ultima["nome"] if ultima else "", "tom_atual": ultima["tom"] if ultima else "",
        "etapa_atual_id": ultima["id"] if ultima else None,
        "duracao_atual": formatar_duracao((agora - parse_datetime_safe(etapas_raw[-1]["DataRegistro"])).total_seconds()) if etapas_raw else "—",
        "parada": bool(ultima and ultima["parada"]), "dias_atual": dias_atual,
        "tempo_total": formatar_duracao((agora - primeira).total_seconds()) if primeira else "—",
        "orcamentos": _orcamentos_painel(info["SolicitacaoID"]),
        "comentarios": [{
            "etapa": c["StatusNome"], "tom": tom_da_etapa(c["StatusID"]),
            "autor": c.get("Autor") or "Sistema", "iniciais": _iniciais(c.get("Autor") or "Sistema"),
            "cor": _cor_avatar(c.get("Autor") or "Sistema"), "quando": _quando(c["DataRegistro"]),
            "texto": (c["ComentarioTexto"] or "").strip(),
        } for c in coms],
    })


@bp.route("/historico/<string:solicitacao_id>")
@login_required     # dados de paciente: sem isto a rota respondia sem login
def historico_detalhe(solicitacao_id):
    # Modo médico: só as solicitações do próprio médico (ver historico_painel).
    if modo_medico.solicitacao_alheia(solicitacao_id):
        abort(404)
    # A página é a gaveta da lista aberta como página (historico/detalhe.html):
    # os dados vêm de /historico/<id>/painel, como na gaveta. Antes era o
    # historico.html antigo, montado aqui.
    return render_template("historico/detalhe.html", solicitacao_id=solicitacao_id,
                           somente_leitura=modo_medico.contexto_medico() is not None)


@bp.route("/historico_comentarios/<int:status_id>")
@login_required     # comentários de paciente: sem isto a rota respondia sem login
def historico_comentarios(status_id):
    # Modo médico: etapa de solicitação de outro médico não existe para ele.
    if modo_medico.etapa_alheia(status_id):
        abort(404)
    from flask import render_template
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute("""
            SELECT 
                sc.ComentarioID,
                sc.ComentarioTexto,
                sc.DataRegistro,
                sc.UsuarioID,
                COALESCE(u.Nome, 'Usuário') AS UsuarioNome
            FROM statuscomentario sc
            LEFT JOIN usuarios u ON sc.UsuarioID = u.UsuarioID
            WHERE sc.StatusHistoricoID = %s
              AND sc.ComentarioTexto IS NOT NULL
              AND TRIM(sc.ComentarioTexto) != ''
            ORDER BY sc.DataRegistro DESC
        """, (status_id,))
        comentarios = cur.fetchall()

        return render_template("partials/modal_comentarios.html", comentarios=comentarios)

    except Exception as e:
        print(f"[ERRO] Erro ao carregar comentários: {e}")
        return f"<p style='color:red'><b>Erro interno: {e}</b></p>", 500
    finally:
        cur.close()
        conn.close()

# =============================================================================
# Histórico do modo Exames
# =============================================================================
# O histórico de cirurgias lê solicitacoes + autorizacaostatushistorico. Exames
# não têm nada disso: a fila vive em solicitacoes_exames, e as trocas de etapa
# passaram a ser gravadas na auditoria (Modulo 'ExameStatus') por
# exames.alterar_status. Por isso a tela é própria, e não um filtro da outra.
HISTORICO_EXAMES_POR_PAGINA = 30


@bp.route("/historico/exames")
@login_required
@perfil_required("Historico")
def historico_exames():
    """Pedidos de exame já tratados, com a linha do tempo de cada um."""
    busca = (request.args.get("busca") or "").strip()
    tipo = request.args.get("tipo") or ""
    etapa = request.args.get("etapa") or ""
    data_ini = (request.args.get("data_ini") or "").strip()
    data_fim = (request.args.get("data_fim") or "").strip()
    try:
        pagina = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        pagina = 1

    marcas = session.get("marcas_permitidas") or []
    if not marcas:
        flash("Usuário sem marcas associadas.", "error")
        return redirect(url_for("auth.logout"))

    ph = ",".join(["%s"] * len(marcas))
    where = [f"se.Marca IN ({ph})"]
    params = list(marcas)
    # Modo médico: só os pedidos do médico vinculado, em todas as consultas
    # abaixo (lista, total e tipos). Nenhum parâmetro da URL tira este filtro.
    ctx_medico = modo_medico.contexto_medico()
    filtro_medico_sql, filtro_medico_params = ("1 = 1", [])
    if ctx_medico is not None:
        filtro_medico_sql, filtro_medico_params = modo_medico.filtro_sql(ctx_medico, "se")
        where.append(filtro_medico_sql)
        params += filtro_medico_params
    if busca:
        where.append("(se.PacienteNome LIKE %s OR se.NomeExame LIKE %s "
                     "OR se.MedicoNome LIKE %s OR se.PedidoID = %s)")
        curinga = f"%{busca}%"
        params += [curinga, curinga, curinga, busca]
    if tipo:
        where.append("se.TipoExame = %s")
        params.append(tipo)
    if etapa:
        where.append("se.StatusID = %s")
        params.append(etapa)
    if data_ini:
        where.append("DATE(se.DataSolicitacao) >= %s")
        params.append(data_ini)
    if data_fim:
        where.append("DATE(se.DataSolicitacao) <= %s")
        params.append(data_fim)

    filtro = " AND ".join(where)
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)
    try:
        # Conta PEDIDOS, não itens: o histórico lista um pedido por linha.
        cursor.execute(f"""
            SELECT COUNT(*) AS Total FROM (
                SELECT se.TipoExame, se.PedidoID FROM solicitacoes_exames se
                 WHERE {filtro} GROUP BY se.TipoExame, se.PedidoID) x
        """, params)
        total = (cursor.fetchone() or {}).get("Total", 0)

        cursor.execute(f"""
            SELECT se.TipoExame, se.PedidoID, se.PacienteID,
                   MIN(se.PacienteNome) AS PacienteNome,
                   MIN(se.MedicoNome)   AS MedicoNome,
                   MIN(se.ConvenioNome) AS ConvenioNome,
                   MIN(se.Atendimento)  AS Atendimento,
                   MIN(se.StatusID)     AS StatusID,
                   MIN(sa.StatusNome)   AS StatusNome,
                   MAX(se.DataSolicitacao) AS DataSolicitacao,
                   COUNT(*) AS QtdExames,
                   GROUP_CONCAT(se.NomeExame ORDER BY se.NomeExame SEPARATOR ' · ') AS Exames
              FROM solicitacoes_exames se
              LEFT JOIN statusautorizacao sa ON sa.StatusID = se.StatusID
             WHERE {filtro}
             GROUP BY se.TipoExame, se.PedidoID, se.PacienteID
             ORDER BY DataSolicitacao DESC, se.PedidoID DESC
             LIMIT %s OFFSET %s
        """, params + [HISTORICO_EXAMES_POR_PAGINA,
                       (pagina - 1) * HISTORICO_EXAMES_POR_PAGINA])
        pedidos = cursor.fetchall()

        _anexar_movimentacoes(cursor, pedidos)

        cursor.execute(f"""SELECT DISTINCT se.TipoExame FROM solicitacoes_exames se
                            WHERE se.Marca IN ({ph}) AND {filtro_medico_sql}
                            ORDER BY se.TipoExame""", list(marcas) + filtro_medico_params)
        tipos = [r["TipoExame"] for r in cursor.fetchall()]

        cursor.execute("""
            SELECT s.StatusID, s.StatusNome
              FROM status_etapas_tela e
              JOIN statusautorizacao s ON s.StatusID = e.StatusID
             WHERE e.Tela = 'exames'
             ORDER BY e.Ordem
        """)
        etapas = cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

    for p in pedidos:
        data = p.get("DataSolicitacao")
        p["DataFmt"] = data.strftime("%d/%m/%Y %H:%M") if hasattr(data, "strftime") else "—"
        p["TipoSlug"] = (p.get("TipoExame") or "").lower()

    total_paginas = max(1, -(-total // HISTORICO_EXAMES_POR_PAGINA))
    return render_template(
        "historico_exames.html",
        pedidos=pedidos, tipos=tipos, etapas=etapas, total=total,
        pagina=pagina, total_paginas=total_paginas,
        filtros={"busca": busca, "tipo": tipo, "etapa": etapa,
                 "data_ini": data_ini, "data_fim": data_fim},
    )


def _anexar_movimentacoes(cursor, pedidos):
    """Linha do tempo de cada pedido, em uma consulta só.

    As movimentações estão na auditoria, com TipoExame e PedidoID dentro do
    JSON de CamposAlterados — é assim que exames.alterar_status grava. Uma
    consulta por pedido seriam trinta idas ao banco para desenhar uma página.
    """
    if not pedidos:
        return
    chaves = {f"{p['TipoExame']}|{p['PedidoID']}" for p in pedidos}

    cursor.execute("""
        SELECT a.DataHora, u.Nome AS Autor,
               JSON_UNQUOTE(JSON_EXTRACT(a.CamposAlterados, '$.TipoExame')) AS TipoExame,
               JSON_UNQUOTE(JSON_EXTRACT(a.CamposAlterados, '$.PedidoID'))  AS PedidoID,
               JSON_EXTRACT(a.CamposAlterados, '$.De')   AS De,
               JSON_EXTRACT(a.CamposAlterados, '$.Para') AS Para
          FROM auditoria a
          LEFT JOIN usuarios u ON u.UsuarioID = a.UsuarioID
         WHERE a.Modulo = 'ExameStatus' AND a.Acao = 'MOVER'
         ORDER BY a.DataHora
    """)
    linhas = cursor.fetchall()

    cursor.execute("SELECT StatusID, StatusNome FROM statusautorizacao")
    nomes = {r["StatusID"]: r["StatusNome"] for r in cursor.fetchall()}

    por_pedido = {}
    for r in linhas:
        chave = f"{r['TipoExame']}|{r['PedidoID']}"
        if chave not in chaves:
            continue
        try:
            de, para = int(r["De"]), int(r["Para"])
        except (TypeError, ValueError):
            continue
        por_pedido.setdefault(chave, []).append({
            "quando": r["DataHora"].strftime("%d/%m/%Y %H:%M") if r["DataHora"] else "—",
            "de": nomes.get(de, f"Etapa {de}"),
            "para": nomes.get(para, f"Etapa {para}"),
            "autor": r["Autor"] or "Sistema",
        })

    for p in pedidos:
        p["Movimentacoes"] = por_pedido.get(f"{p['TipoExame']}|{p['PedidoID']}", [])
