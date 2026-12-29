from datetime import datetime
import os
import time
from flask import (Blueprint, render_template, request, redirect, url_for,
                   flash, jsonify, session, make_response)
from app.utils.decorators import login_required, perfil_required
from app.utils.menus import menu_required
from app.utils.database import get_mysql_connection
from app.utils.convenios import filtro_sql as filtro_convenios
from app.utils.sus import aplicar_filtro_sus, adicionar_filtro_sus_where_clause
from app.routes.auditoria import auditar_acao
from app.routes.configuracoes import get_status_etapas_tela, get_status_etapas_menu
from app.services.helpers import formatar_segundos, formatar_espera

bp = Blueprint('autorizacao', __name__)


_STATUS_COUNTS_CACHE = {}
_STATUS_COUNTS_TTL = 30.0


def _limite_urgencia_aut():
    """Limites de alerta: um padrão e, por cima dele, o ajuste de cada etapa.

    Era um número só para o sistema inteiro. Agora vem de Configurações ›
    Tempos e alertas — etapas com ritmos diferentes ganham prazos diferentes.
    O objeto devolvido ainda se comporta como inteiro onde o cabeçalho imprime
    "esperando +Nh", então as telas que só queriam o padrão não mudaram.
    """
    from app.utils import tempos
    return tempos.carregar()


def _variante_status_aut(nome):
    """Chip do status. Só o que exige ação da equipe recebe cor forte."""
    n = (nome or "").lower()
    if "exig" in n or "pend" in n or "aguardando" in n:
        return "warn"
    if "negad" in n or "cancel" in n or "desist" in n:
        return "alert"
    if "autorizad" in n or "liberad" in n or "realizad" in n:
        return "muted"
    return "info"


def _contar_anexos_em_lote(solicitacao_ids, cursor):
    """Quantos anexos cada solicitação tem, em uma consulta só.

    O card mostrava sempre "Anexos 0": AnexosCount nunca foi calculado em lugar
    nenhum. Contar por card seria uma consulta por linha; aqui é uma para a
    página inteira, como já é feito com comentários e durações.

    O id do anexo é "<SolicitacaoID>-<timestamp>-<i>" e nenhum SolicitacaoID
    contém traço, então o prefixo até o primeiro "-" é a solicitação.
    """
    ids = [i for i in (solicitacao_ids or []) if i]
    if not ids:
        return {}

    marcadores = ",".join(["%s"] * len(ids))
    sql = f"""
        SELECT SUBSTRING_INDEX(AnexoSolicitacaoID, '-', 1) AS SolicitacaoID,
               COUNT(*) AS Total
        FROM anexossolicitacao
        WHERE SUBSTRING_INDEX(AnexoSolicitacaoID, '-', 1) IN ({marcadores})
        GROUP BY SolicitacaoID
    """

    if cursor is not None:
        cursor.execute(sql, ids)
        return {r["SolicitacaoID"]: r["Total"] for r in cursor.fetchall()}

    # As rotas fecham a conexão antes de montar os cards, então aqui abre-se
    # uma própria — uma consulta para a página inteira, não uma por card.
    conn = cur = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True, buffered=True)
        cur.execute(sql, ids)
        return {r["SolicitacaoID"]: r["Total"] for r in cur.fetchall()}
    finally:
        if cur:
            try:
                cur.close()
            except Exception:
                pass
        if conn:
            try:
                conn.close()
            except Exception:
                pass


def _marcar_anexos_faltando(cards, cursor=None):
    """Marca c["AnexosFaltando"]=True nos cards da Documentação (status 4) que
    ainda têm anexo obrigatório pendente (global ou pelo convênio). Usado para
    desabilitar o "Enviar para" enquanto faltar documento.

    Só os cards da etapa 4 são consultados; nas outras abas nenhum é 4, então
    não há custo. Uma consulta por card, mas a página de Documentação é curta.
    """
    from app.utils.anexos_regras import tipos_faltando

    for c in cards:
        c["AnexosFaltando"] = False
    alvo = [c for c in cards if str(c.get("StatusID")) == "4"]
    if not alvo:
        return

    conn = None
    cur = cursor
    try:
        if cur is None:
            conn = get_mysql_connection()
            cur = conn.cursor(dictionary=True, buffered=True)
        for c in alvo:
            try:
                c["AnexosFaltando"] = bool(tipos_faltando(cur, c.get("SolicitacaoID")))
            except Exception as e:
                print(f"[AUTORIZACAO] Falha ao checar anexos obrigatórios: {e}")
                c["AnexosFaltando"] = False
    finally:
        if conn:
            try:
                cur.close()
            except Exception:
                pass
            conn.close()


def _avisos_nos_cards(cards, cursor=None):
    """Preenche AvisoMV, AvisoData, AvisoSala, AvisoSituacao e AvisoAtendimento."""
    ids = sorted({c.get("SolicitacaoID") for c in cards if c.get("SolicitacaoID")})
    if not ids:
        return
    marcas = ", ".join(["%s"] * len(ids))
    sql = f"""SELECT SolicitacaoID, MAX(CirurgiaISN) AS Aviso FROM solicitacoes
               WHERE SolicitacaoID IN ({marcas}) AND CirurgiaISN IS NOT NULL
               GROUP BY SolicitacaoID"""
    if cursor is not None:
        cursor.execute(sql, ids)
        linhas = cursor.fetchall()
    else:
        _c = get_mysql_connection(); _cur = _c.cursor(dictionary=True)
        try:
            _cur.execute(sql, ids)
            linhas = _cur.fetchall()
        finally:
            _cur.close(); _c.close()
    por_guia = {}
    for r in linhas:
        r = r if isinstance(r, dict) else {"SolicitacaoID": r[0], "Aviso": r[1]}
        por_guia[r["SolicitacaoID"]] = r["Aviso"]
    if not por_guia:
        return
    from app.utils import mv_cirurgia_mapa
    mv = mv_cirurgia_mapa.dados_avisos(por_guia.values())
    for c in cards:
        aviso = por_guia.get(c.get("SolicitacaoID"))
        if not aviso:
            continue
        c["AvisoMV"] = aviso
        d = mv.get(int(aviso)) or {}
        ini = d.get("inicio")
        if ini:
            # Aviso à meia-noite em cheio é aviso sem hora marcada.
            c["AvisoData"] = ini.strftime("%d/%m/%Y" if (ini.hour, ini.minute) == (0, 0)
                                          else "%d/%m/%Y %H:%M")
        c["AvisoSala"] = d.get("sala") or ""
        c["AvisoSituacao"] = d.get("situacao") or ""
        c["AvisoAtendimento"] = d.get("atendimento")


_ROTULO_PORTAL = {"acompanhando": "no portal", "concluida": "respondida", "erro": "erro no portal",
                  "aguardando_opme": "aguardando OPME"}


def _anexar_portais(cards, cursor=None):
    """c["PortalConv"] = {Nome, Etapa, Situacao, Mensagem, AtualizadoEm, Rotulo} das guias da MedSênior e do IRH
    Sassepe que a automação acompanha (medsenior_portal / irh_portal)."""
    from app.utils import medsenior_auto, sassepe_auto
    fontes = ((medsenior_auto, "Portal MedSênior", lambda s: s),
              (sassepe_auto, "Portal IRH Sassepe", sassepe_auto.sit_nome))
    por_conv = {}
    for c in cards:
        por_conv.setdefault(str(c.get("ConvenioCod") or ""), []).append(c)
    pedidos = [(m, nome, fmt, [c.get("SolicitacaoID") for c in por_conv.get(str(m.CONVENIO), [])])
               for m, nome, fmt in fontes]
    if not any(ids for *_, ids in pedidos):
        return
    if cursor is not None:
        cur, conn = cursor, None
    else:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
    try:
        for m, nome, fmt, ids in pedidos:
            if not ids:
                continue
            est = m.estados(cur, ids)
            for c in por_conv.get(str(m.CONVENIO), []):
                r = est.get(c.get("SolicitacaoID"))
                if not r:
                    continue
                # erro de leitura de uma etapa que a automação não acompanha mais: não vale mais
                if r["Etapa"] == "erro" and c.get("StatusID") not in m.ACOMPANHADAS:
                    continue
                c["PortalConv"] = {"Nome": nome, "Etapa": r["Etapa"], "Mensagem": r.get("Mensagem"),
                                   "Situacao": fmt(r.get("Situacao")) if r.get("Situacao") else None,
                                   "AtualizadoEm": r.get("AtualizadoEm"),
                                   "Rotulo": _ROTULO_PORTAL.get(r["Etapa"], r["Etapa"])}
    finally:
        if conn is not None:
            cur.close()
            conn.close()


def _preparar_cards_sga(cards, urgent_hours, cursor=None):
    """Acrescenta aos cards o que o template do handoff espera.

    Fica no servidor, e não no Jinja, porque envolve conta de tempo e regra de
    negócio — o template só decide cor a partir de IsUrgente/StatusVariant.
    Devolve (total_urgentes, total_exigencia).
    """
    urgentes = exigencia = 0

    try:
        anexos = _contar_anexos_em_lote([c.get("SolicitacaoID") for c in cards], cursor)
    except Exception as e:
        # Contagem de anexos é enfeite do card: se falhar, a lista continua.
        print(f"[AUTORIZACAO] Falha ao contar anexos: {e}")
        anexos = {}

    # Compatibilidade: quem ainda passar um inteiro continua funcionando.
    from app.utils import tempos
    limites = (urgent_hours if isinstance(urgent_hours, tempos.Alertas)
               else tempos.Alertas(int(urgent_hours or 20)))

    for c in cards:
        c["AnexosCount"] = anexos.get(c.get("SolicitacaoID"), 0)
        segundos = c.get("DuracaoAtualSegundos") or 0
        horas = segundos / 3600 if segundos else 0
        # Limite da ETAPA do card, não um número único da tela.
        c["AlertaHoras"] = limites.horas(c.get("StatusID"), c.get("ConvenioCod"))
        c["IsUrgente"] = limites.urgente(horas, c.get("StatusID"), c.get("ConvenioCod"))
        # Cor do card pelo tamanho do atraso (Configurações › Tempos e alertas).
        c["AtrasoFaixa"] = limites.faixa(horas, c.get("StatusID"), c.get("ConvenioCod"))
        # Mesma escala da tela de Solicitações. DuracaoAtual vinha de
        # formatar_segundos e parava em horas: "espera 547h" para uma guia
        # parada há três semanas.
        c["EsperaFmt"] = formatar_espera(segundos) if segundos else (c.get("DuracaoAtual") or "—")
        c["StatusVariant"] = _variante_status_aut(c.get("StatusNome"))
        if c["IsUrgente"]:
            urgentes += 1
        if "exig" in (c.get("StatusNome") or "").lower():
            exigencia += 1

    _marcar_anexos_faltando(cards, cursor)

    # Nº do pedido e da autorização na operadora (app/utils/operadora.py).
    try:
        from app.utils import operadora
        ids_op = [c.get("SolicitacaoID") for c in cards]
        if cursor is not None:
            nums = operadora.dados(cursor, ids_op)
        else:
            _c = get_mysql_connection(); _cur = _c.cursor(dictionary=True)
            try:
                nums = operadora.dados(_cur, ids_op)
            finally:
                _cur.close(); _c.close()
        for c in cards:
            n = nums.get(c.get("SolicitacaoID")) or {}
            c["NumeroPedido"] = n.get("NumeroPedido")
            c["NumeroAutorizacao"] = n.get("NumeroAutorizacao")
    except Exception as e:
        print(f"[AUTORIZACAO] números da operadora não lidos: {e}")

    # Saúde Recife: o que a automação do portal fez com a guia (app/utils/sauderecife_auto.py).
    try:
        from app.utils import sauderecife_auto
        ids_sr = [c.get("SolicitacaoID") for c in cards if str(c.get("ConvenioCod") or "") == str(sauderecife_auto.CONVENIO)]
        if ids_sr:
            if cursor is not None:
                est = sauderecife_auto.estados(cursor, ids_sr)
            else:
                _c = get_mysql_connection(); _cur = _c.cursor(dictionary=True)
                try:
                    est = sauderecife_auto.estados(_cur, ids_sr)
                finally:
                    _cur.close(); _c.close()
            for c in cards:
                if c.get("SolicitacaoID") in est:
                    c["PortalSR"] = est[c["SolicitacaoID"]]
        for c in cards:
            c["PedirSR"] = sauderecife_auto.pode_pedir_agora(c.get("StatusID"), c.get("ConvenioCod"),
                                                             (c.get("PortalSR") or {}).get("Etapa"))
        if session.get("perfil_id") not in (1, 2):
            for c in cards:
                c["BloqueadoSR"] = sauderecife_auto.bloqueio(c.get("StatusID"), c.get("ConvenioCod"), (c.get("PortalSR") or {}).get("Etapa"))
    except Exception as e:
        print(f"[AUTORIZACAO] situação do portal Saúde Recife não lida: {e}")

    # MedSênior e IRH Sassepe: o que a automação leu no portal na última passada (e para onde moveu), no
    # mesmo lugar do card que o Saúde Recife usa.
    try:
        _anexar_portais(cards, cursor)
    except Exception as e:
        print(f"[AUTORIZACAO] situação dos portais MedSênior/IRH não lida: {e}")

    # Aviso de cirurgia no MV: número, data agendada e atendimento (quando o
    # paciente já foi admitido). O número fica em solicitacoes.CirurgiaISN; a
    # data e o atendimento vêm do MV na hora, porque mudam lá (transferência,
    # admissão) sem o SGC saber.
    try:
        _avisos_nos_cards(cards, cursor)
    except Exception as e:
        print(f"[AUTORIZACAO] aviso do MV não lido: {e}")

    # Orientador responsável (app/utils/orientador.py).
    try:
        from app.utils import orientador
        ids = [c.get("SolicitacaoID") for c in cards]
        if cursor is not None:
            vinc = orientador.da_solicitacao(cursor, ids)
        else:
            _c = get_mysql_connection(); _cur = _c.cursor(dictionary=True)
            try:
                vinc = orientador.da_solicitacao(_cur, ids)
            finally:
                _cur.close(); _c.close()
        for c in cards:
            c["OrientadorNome"] = (vinc.get(c.get("SolicitacaoID")) or {}).get("OrientadorNome")
        # Motivo do "Não Realizará", à vista no card dessa etapa.
        nr = [c.get("SolicitacaoID") for c in cards if str(c.get("StatusID")) == str(NAO_REALIZARA)]
        if nr:
            if cursor is not None:
                motivos = _motivos_nao_realiza(cursor, nr)
            else:
                _c = get_mysql_connection(); _cur = _c.cursor(dictionary=True)
                try:
                    motivos = _motivos_nao_realiza(_cur, nr)
                finally:
                    _cur.close(); _c.close()
            for c in cards:
                if c.get("SolicitacaoID") in motivos:
                    c["MotivoNaoRealiza"] = motivos[c["SolicitacaoID"]]
    except Exception as e:
        print(f"[AUTORIZACAO] orientadores não lidos: {e}")

    # Pedido de OPME da guia (app/routes/opme.py): etapa no card.
    try:
        from app.routes.opme import resumo_por_solicitacao
        ids = [c.get("SolicitacaoID") for c in cards]
        _c = get_mysql_connection(); _cur = _c.cursor(dictionary=True)
        try:
            opme = resumo_por_solicitacao(_cur, ids)
            _c.commit()
        finally:
            _cur.close(); _c.close()
        for c in cards:
            c["Opme"] = opme.get(c.get("SolicitacaoID"))
    except Exception as e:
        print(f"[AUTORIZACAO] OPME não lido: {e}")

    # Guia sem lateralidade não pode mudar de etapa. A marca aqui é só o aviso:
    # quem recusa é mover_status, porque botão desabilitado não impede um POST.
    # Sem cursor (as rotas de listagem não passam), abre um: com None a marca
    # falhava em silêncio e nenhum card mostrava a falta do olho.
    from app.utils import lateralidade, cid_tuss
    _c = _cur = None
    cur_marca = cursor
    if cur_marca is None:
        _c = get_mysql_connection(); _cur = cur_marca = _c.cursor(dictionary=True)
    try:
        lateralidade.marcar(cur_marca, cards)
        cid_tuss.marcar(cur_marca, cards)
    finally:
        if _c is not None:
            _cur.close(); _c.close()

    return urgentes, exigencia


def _filtro_modo_medico(alias):
    """(trecho " AND ...", params, chave) que prende a listagem às guias do
    médico logado — ou dos médicos da secretária. Fora do modo médico, nada.

    A tela "Solicitações" da secretária (secretaria.solicitacoes) reusa esta
    listagem; o filtro mora aqui, e não só lá, para que nenhum caminho que
    chegue a esta rota mostre guia de outro médico a quem está em modo médico.
    """
    from app.utils import modo_medico
    ctx = modo_medico.contexto_medico()
    if ctx is None:
        return "", [], None
    trecho, params = modo_medico.filtro_sql(ctx, alias)
    return f" AND {trecho}", list(params), (trecho, tuple(str(p) for p in params))


def _view_escolhida():
    """cards | table — querystring vence, senão o cookie, senão cards."""
    view = request.args.get("view")
    if view not in ("cards", "table"):
        view = request.cookies.get("sga_view")
    return view if view in ("cards", "table") else "cards"


def _filtro_faixa():
    """Faixa de tempo na etapa (?faixa=d5|d10|d20|d20p), vinda das bolinhas do
    Painel por etapa: a mesma régua dele (dias desde a entrada na etapa)."""
    dias = "TIMESTAMPDIFF(DAY, h_atual.DataRegistro, NOW())"
    return {"d5": f" AND {dias} < 5", "d10": f" AND {dias} >= 5 AND {dias} < 10",
            "d20": f" AND {dias} >= 10 AND {dias} < 20",
            "d20p": f" AND {dias} >= 20"}.get((request.args.get("faixa") or "").strip(), "")


def _status_counts_cache_key(marcas_permitidas, termo_busca, filtros_medico,
                             filtros_convenio, filtros_empresa, filtros_marca):
    """Normaliza para str antes de ordenar - evita TypeError ao misturar int/str."""
    def _sort(vals):
        return tuple(sorted(str(x) for x in (vals or [])))
    # Contagem de quem está em modo médico não pode servir à equipe (nem o
    # contrário): o vínculo entra na chave.
    from flask import g
    return (
        _filtro_modo_medico("s")[2],
        bool(g.get("aut_com_quimio")),   # Painel por etapa conta a quimio; Autorização, não
        bool(g.get("aut_particular")), bool(g.get("aut_sem_particular")), bool(g.get("aut_sus")),
        tuple(sorted(v.strip() for v in request.args.getlist("orientador") if v.strip())),
        _sort(marcas_permitidas),
        (termo_busca or "").strip().lower(),
        _sort(filtros_medico),
        _sort(filtros_convenio),
        _sort(filtros_empresa),
        _sort(filtros_marca)
    )


def _get_status_counts_cached(cache_key):
    entry = _STATUS_COUNTS_CACHE.get(cache_key)
    if not entry:
        return None
    timestamp, data = entry
    if (time.monotonic() - timestamp) > _STATUS_COUNTS_TTL:
        _STATUS_COUNTS_CACHE.pop(cache_key, None)
        return None
    return data


def _set_status_counts_cache(cache_key, data):
    _STATUS_COUNTS_CACHE[cache_key] = (time.monotonic(), data)


def limpar_contadores():
    """Guia mudou de etapa: os contadores das telas são recontados na próxima
    abertura (sem isso ficavam até 30 s com o número antigo)."""
    _STATUS_COUNTS_CACHE.clear()


def _extrair_filtros_request():
    termo_busca = (request.args.get("busca") or request.args.get("q") or "").strip()
    filtros_medico = [m.strip() for m in request.args.getlist("medico") if m.strip()]
    filtros_convenio = [c.strip() for c in request.args.getlist("convenio") if c.strip()]
    filtros_empresa = [e.strip() for e in request.args.getlist("empresa") if e.strip()]
    filtros_marca = [m.strip() for m in request.args.getlist("marca") if m.strip()]
    return termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca


_RE_FILTRO_TELA = None


def _sem_filtros_de_tela(where, params):
    """Tira do WHERE os filtros de médico, convênio e empresa (e os parâmetros
    deles). As opções dos filtros saem do WHERE da tela: com eles dentro, quem
    marcava um médico só via aquele médico na lista e não conseguia marcar o
    segundo. A etapa, a marca e a busca continuam valendo."""
    import re
    global _RE_FILTRO_TELA
    if _RE_FILTRO_TELA is None:
        _RE_FILTRO_TELA = re.compile(r" AND [sp]\.(?:MedicoNome|ConvenioNome|EmpresaNome) IN \((?:%s,?)+\)")
    params = list(params)
    while True:
        m = _RE_FILTRO_TELA.search(where)
        if not m:
            return where, params
        ini = where[:m.start()].count("%s")
        n = m.group(0).count("%s")
        del params[ini:ini + n]
        where = where[:m.start()] + where[m.end():]


def _buscar_filtros_distintos(cursor, base_where, base_params, marcas_permitidas=None):
    base_where, base_params = _sem_filtros_de_tela(base_where, base_params)
    # Ajusta base_where para usar s. em vez de p. se necessário
    base_where_ajustado = base_where.replace("p.Marca", "s.Marca").replace("p.", "s.").replace("a.SolicitacaoID", "s.SolicitacaoID")
    # Não adicionar filtro SUS quando já estamos EXCLUINDO SUS (NOT IN 129,130,131,132)
    ja_exclui_sus = "ConvenioCod NOT IN (129" in base_where_ajustado or "ConvenioCod NOT IN ( 129" in base_where_ajustado
    ja_inclui_sus = "s.ConvenioCod IN (%s, %s, %s, %s)" in base_where_ajustado or "s.ConvenioCod IN (129,130,131,132)" in base_where_ajustado
    if not ja_exclui_sus and not ja_inclui_sus:
        # Rotas SUS: adiciona filtro ConvenioCod IN (129,130,131,132)
        if "WHERE" in base_where_ajustado:
            base_where_ajustado = base_where_ajustado.replace("WHERE", "WHERE s.ConvenioCod IN (%s, %s, %s, %s) AND")
            base_params = [129, 130, 131, 132] + base_params
        else:
            base_where_ajustado = "WHERE s.ConvenioCod IN (%s, %s, %s, %s) " + base_where_ajustado
            base_params = [129, 130, 131, 132] + base_params
    
    cursor.execute(f"""
        SELECT DISTINCT
            s.MedicoNome,
            s.ConvenioNome,
            s.EmpresaNome,
            CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END AS Marca
        FROM solicitacoes s
        LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
        JOIN (
            SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
            FROM autorizacaostatushistorico
            GROUP BY SolicitacaoID
        ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
        JOIN autorizacaostatushistorico h_atual
            ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
        {base_where_ajustado}
    """, base_params)
    medicos, convenios, empresas, marcas = set(), set(), set(), set()
    for row in cursor.fetchall():
        if row.get("MedicoNome"):
            medicos.add(row["MedicoNome"])
        if row.get("ConvenioNome"):
            convenios.add(row["ConvenioNome"])
        if row.get("EmpresaNome"):
            empresas.add(row["EmpresaNome"])
        if row.get("Marca"):
            marcas.add(row["Marca"])
    # Incluir sempre todas as marcas permitidas no filtro (ex.: IRIS) mesmo sem dados
    if marcas_permitidas:
        marcas = marcas | set(str(m) for m in marcas_permitidas)
    _sort = lambda s: sorted(str(x) for x in s)
    return {
        "medicos": _sort(medicos),
        "convenios": _sort(convenios),
        "empresas": _sort(empresas),
        "marcas": _sort(marcas),
    }


# -------------------------
# 🔄 Mover Status com validação e auditoria centralizada
# -------------------------
@bp.route("/mover_status", methods=["POST"])
@login_required
@perfil_required("Solicitacao", "Autorizacao", "AutorizacaoOrientador")
def mover_status():
    solicitacao_id = request.form.get("SolicitacaoID")
    novo_status = request.form.get("StatusID")

    if not solicitacao_id or not novo_status:
        return "Solicitação ou novo status não informado", 400

    novo_status = int(novo_status)
    motivo_nr = _motivo_nao_realiza()
    _falta = _msg_falta_motivo(novo_status)
    if _falta:
        return _falta, 400
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)

    # Nenhuma guia de cirurgia anda sem lateralidade. Ver app/utils/lateralidade.py
    # para o porquê e para o que fica de fora (movimentação automática).
    try:
        from app.utils import lateralidade
        if lateralidade.travada(cursor, solicitacao_id):
            cursor.close(); conn.close()
            return lateralidade.MSG, 400
    except Exception as e:
        print(f"[AUTORIZACAO] trava de lateralidade não avaliada: {e}")

    # Sem CID a guia não entra no fluxo de autorização (app/utils/cid_tuss.py).
    from app.utils import cid_tuss
    if cid_tuss.travada(cursor, solicitacao_id, novo_status):
        cursor.close(); conn.close()
        return cid_tuss.MSG, 400

    # Saúde Recife: a etapa que a integração do portal conduz não se move à mão (app/utils/sauderecife_auto.py).
    # Administrador e gestor podem, para os casos que só se resolvem à mão.
    try:
        from app.utils import sauderecife_auto
        if session.get("perfil_id") not in (1, 2):
            sauderecife_auto.garantir(cursor)
            _msg_sr = sauderecife_auto.bloqueio_da_guia(cursor, solicitacao_id)
            if _msg_sr:
                cursor.close(); conn.close()
                return "❌ " + _msg_sr, 400
    except Exception as e:
        print(f"[AUTORIZACAO] bloqueio do Saúde Recife não avaliado: {e}")

    # Etapa desativada em Configurações › Fluxo não recebe guias.
    from app.utils import fluxo as _fluxo
    _nome_inativo = _fluxo.status_inativo(cursor, novo_status)
    if _nome_inativo:
        cursor.close(); conn.close()
        return _fluxo.msg_inativo(_nome_inativo), 400

    try:
        # ====================================================
        # 👤 Usuário logado (garante que triggers recebam o ID)
        # ====================================================
        usuario_id = (
            session.get("UsuarioID")
            or session.get("usuario_id")
            or (session.get("user") or {}).get("UsuarioID")
        )
        usuario_nome = (
            session.get("UsuarioNome")
            or (session.get("user") or {}).get("Nome")
            or "Usuário Desconhecido"
        )

        if usuario_id:
            cursor.execute("SET @usuario_id = %s", (usuario_id,))
            print(f"👤 Usuário ativo: {usuario_nome} (ID={usuario_id})")
        else:
            print("[AVISO] Nenhum UsuarioID na sessão — auditoria manual terá UsuarioID=NULL")

        # ====================================================
        # 1️⃣ Obtém status atual
        # ====================================================
        cursor.execute("""
            SELECT StatusID
            FROM autorizacaostatushistorico
            WHERE SolicitacaoID=%s
            ORDER BY Posicao DESC, DataRegistro DESC
            LIMIT 1
        """, (solicitacao_id,))
        row = cursor.fetchone()
        if not row:
            return f"Nenhum histórico encontrado para {solicitacao_id}", 400
        status_atual = row["StatusID"]

        # ====================================================
        # 2️⃣ Obtém nomes legíveis dos status
        # ====================================================
        def get_status_nome(status_id):
            cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID=%s", (status_id,))
            res = cursor.fetchone()
            return res["StatusNome"] if res else f"ID {status_id}"

        status_atual_nome = get_status_nome(status_atual)
        status_novo_nome = get_status_nome(novo_status)

        # ====================================================
        # 3️⃣ Regras de transição permitidas (tabela status_transicao)
        # ====================================================
        transicao_permitida = False
        from app.utils import fluxo_geral as _fg
        # Guia do Geral numa fase do NEOH segue as passagens de lá; numa etapa
        # que só o SGI tem (Outras), segue as regras do SGI.
        _tg = _fg.transicoes(cursor) if _fg.eh_geral(cursor, solicitacao_id) else {}
        # Fluxo Particular do Geral (Solicitações, Orçamento, Aguardando, Liberado):
        # passagens próprias; Liberado exige os dados completos do paciente.
        from app.utils import fluxo_particular as _fpart
        _part_aplica, _part_msg = _fpart.checar_passagem(cursor, solicitacao_id, status_atual, novo_status)
        if _part_aplica:
            if _part_msg:
                return "❌ " + _part_msg, 400
            transicao_permitida = True
            status_atual_nome = _fpart.NOME.get(status_atual, status_atual_nome)
            status_novo_nome = _fpart.NOME.get(novo_status, status_novo_nome)
        elif status_atual in _tg:
            transicao_permitida = novo_status in _tg[status_atual]
            status_atual_nome = _fg.NOME.get(status_atual, status_atual_nome)
            status_novo_nome = _fg.NOME.get(novo_status, status_novo_nome)
        else:
            try:
                # Modo CIRURGIA: as telas de autorização são do fluxo cirúrgico.
                # Sem o filtro, uma etapa de exames entrava como destino válido.
                from app.utils import fluxo
                cursor.execute(
                    "SELECT 1 FROM status_transicao "
                    "WHERE StatusOrigemID=%s AND StatusDestinoID=%s AND Modo=%s LIMIT 1",
                    (status_atual, novo_status, fluxo.CIRURGIA)
                )
                transicao_permitida = cursor.fetchone() is not None
            except Exception as ex_regras:
                print(f"[MOVER_STATUS] Aviso: status_transicao não acessível ({ex_regras}), usando regras padrão")
                regras_fallback = {
                    2: [17, 18], 3: [17, 18], 4: [5, 12, 22, 23, 38], 5: [6, 7],
                    6: [8, 9, 10, 11, 13, 19, 39], 7: [5], 8: [7], 9: [10, 12], 10: [12, 13],
                    11: [5, 24], 12: [13, 14, 24], 13: [6, 19], 16: [12, 5, 13],
                    18: [2], 17: [4], 19: [12], 21: [4], 22: [5, 12, 24], 23: [12, 24], 24: [4], 37: [4], 38: [5], 39: [9, 10, 11, 7, 37],
                    40: [4, 24]
                }
                transicao_permitida = (
                    status_atual in regras_fallback and novo_status in regras_fallback[status_atual]
                )
        if not transicao_permitida:
            msg = f"❌ Não é permitido mover de '{status_atual_nome}' para '{status_novo_nome}'"
            print(msg)
            return msg, 400

        # ====================================================
        # 🔒 Gate Documentação (4) → Pré-autorização (5)
        # ====================================================
        # Só deixa avançar com todos os anexos obrigatórios (tipos_anexo com
        # Obrigatorio=1 e Ativo=1) presentes nesta solicitação. Se algum tipo
        # obrigatório não tiver anexo, a passagem é barrada com a lista do que
        # falta.
        if status_atual == 4 and novo_status == 5:
            from app.utils.anexos_regras import tipos_faltando
            faltando = [t["Nome"] for t in tipos_faltando(cursor, solicitacao_id)]
            if faltando:
                msg = ("❌ Para passar para Pré-autorização é preciso anexar os documentos "
                       "obrigatórios que faltam: " + ", ".join(faltando))
                print(msg)
                return msg, 400

        # Nº do pedido / da autorização, quando a etapa de destino os exige
        # (Configurações › Nº da operadora).
        from app.utils import operadora
        msg = operadora.checar(cursor, solicitacao_id, novo_status)
        if msg:
            return "❌ " + msg, 400

        # ====================================================
        # 4️⃣ Calcula nova posição
        # ====================================================
        cursor.execute("""
            SELECT COALESCE(MAX(Posicao), 0) AS UltimaPosicao
            FROM autorizacaostatushistorico
            WHERE SolicitacaoID=%s
        """, (solicitacao_id,))
        nova_posicao = (cursor.fetchone() or {}).get("UltimaPosicao", 0) + 1

        # ====================================================
        # 5️⃣ Mensagens de comentário e status de agenda
        # ====================================================
        if novo_status == 18:
            comentario_hist = f"Paciente Faltou — informado por {usuario_nome}"
            status_agendamento = "Faltou"
        elif novo_status == 17:
            comentario_hist = f"Não Realizará — informado por {usuario_nome}. Motivo: {motivo_nr}"[:255]
            status_agendamento = "Não Realizará"
        else:
            comentario_hist = f"Status alterado de '{status_atual_nome}' para '{status_novo_nome}' por {usuario_nome}"
            status_agendamento = status_novo_nome

        # ====================================================
        # 6️⃣ Inserção no histórico
        # ====================================================
        cursor.execute("""
            INSERT INTO autorizacaostatushistorico
            (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
            VALUES (%s, %s, %s, NOW(), %s)
        """, (solicitacao_id, novo_status, comentario_hist, nova_posicao))
        status_historico_id = cursor.lastrowid
        _gravar_motivo_etapa(cursor, solicitacao_id, novo_status, status_historico_id)

        # ====================================================
        # 7️⃣ Atualização na tabela autorizacao
        # ====================================================
        cursor.execute("SELECT AutorizacaoID FROM autorizacao WHERE SolicitacaoID=%s", (solicitacao_id,))
        aut = cursor.fetchone()
        if aut:
            cursor.execute("""
                UPDATE autorizacao
                SET StatusHistoricoID=%s, StatusID=%s, DataRegistro=NOW(), Comentario=%s
                WHERE SolicitacaoID=%s
            """, (status_historico_id, novo_status, comentario_hist, solicitacao_id))
        else:
            cursor.execute("""
                INSERT INTO autorizacao
                (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                VALUES (%s, %s, %s, NOW(), %s)
            """, (solicitacao_id, status_historico_id, novo_status, comentario_hist))

        # ====================================================
        # 8️⃣ Atualiza agendamento vinculado
        # ====================================================
        cursor.execute("""
            UPDATE agendamentos
            SET StatusAgendamento=%s
            WHERE SolicitacaoID=%s
        """, (status_agendamento, solicitacao_id))

        # ====================================================
        # 9️⃣ Auditoria centralizada e detalhada
        # ====================================================
        if novo_status == 18:
            acao_auditoria = "FALTOU"
        elif novo_status == 17:
            acao_auditoria = "NAO_REALIZARA"
        else:
            acao_auditoria = "MUDOU_STATUS"

        auditar_acao(
            modulo="Agenda",
            acao=acao_auditoria,
            descricao=comentario_hist,
            solicitacao_id=solicitacao_id,
            campos={
                "StatusAnterior": ["", status_atual_nome],
                "StatusNovo": ["", status_novo_nome],
                "Usuário": ["", usuario_nome],
            },
            origem="SGC",
        )

        conn.commit()
        limpar_contadores()
        print(f"[OK] Auditoria registrada: {status_atual_nome} → {status_novo_nome} ({acao_auditoria})")

        # Quimio ocular: autorizada uma sessão, a seguinte já é pedida.
        from app.utils import quimio
        quimio.pedir_proximas_apos_etapa(conn, cursor, solicitacao_id,
                                         usuario_id=usuario_id, usuario=usuario_nome)
        
        # Verifica se é SUS para redirecionar corretamente
        eh_sus = _solicitacao_eh_sus(solicitacao_id, cursor)
        if eh_sus:
            return redirect(url_for("autorizacao.autorizacao_sus_orientador"))
        else:
            # Se não é SUS, usa referrer ou página de autorização normal
            referrer = request.referrer or ""
            if "autorizacao_sus" in referrer:
                # Se estava na página SUS mas não é SUS, vai para autorização normal
                return redirect(url_for("autorizacao.autorizacao"))
            return redirect(referrer or url_for("autorizacao.autorizacao"))

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao mover status:", e)
        return f"Erro ao mover status: {str(e)}", 500

    finally:
        cursor.close()
        conn.close()


# ==========================================================
# 🔁 Desfazer última movimentação (confirma a senha local e audita automaticamente)
# ==========================================================
@bp.route("/desfazer_status", methods=["POST"])
@login_required
@perfil_required("Solicitacao", "Autorizacao", "AutorizacaoOrientador")
def desfazer_status():
    import traceback
    from werkzeug.security import check_password_hash

    solicitacao_id = request.form.get("SolicitacaoID")
    senha = request.form.get("Senha")

    perfil_id = session.get("perfil_id")
    usuario_id = session.get("usuario_id")

    # ✅ Apenas administradores e gestores podem desfazer
    if perfil_id not in (1, 2):
        return jsonify({"error": "Ação permitida apenas para administradores ou gestores."}), 403

    # ==========================================================
    # 🔐 Confirma a senha local do usuário logado
    # ==========================================================
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT SenhaHash FROM usuarios WHERE UsuarioID = %s", (usuario_id,))
    usuario = cursor.fetchone()
    cursor.close()
    conn.close()

    if not usuario or not usuario.get("SenhaHash"):
        return jsonify({"error": "Usuário não possui senha local cadastrada."}), 400

    if not senha or not check_password_hash(usuario["SenhaHash"], senha):
        print(f"[DESFAZER] Senha incorreta para o usuario {usuario_id}")
        return jsonify({"error": "Senha incorreta."}), 401

    # ==========================================================
    # 🔄 Desfaz última movimentação
    # ==========================================================
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SET @usuario_id = %s", (usuario_id,))
        print(f"👤 Variável @usuario_id definida como {usuario_id} (ação: DESFAZER STATUS)")

        # 🔹 Busca as duas últimas movimentações
        cursor.execute("""
            SELECT StatusHistoricoID, StatusID, Posicao
            FROM autorizacaostatushistorico
            WHERE SolicitacaoID = %s
            ORDER BY Posicao DESC
            LIMIT 2
        """, (solicitacao_id,))
        historicos = cursor.fetchall()

        if len(historicos) < 2:
            return jsonify({"error": "Não há movimentações suficientes para desfazer."}), 400

        ultimo, anterior = historicos[0], historicos[1]

        # 🚫 Bloqueia desfazer se Status atual = 4 e anterior = 3
        if ultimo["StatusID"] == 4 and anterior["StatusID"] == 3:
            return jsonify({
                "error": "Não é permitido desfazer a movimentação pois o status anterior é invalido!"
            }), 403

        # 🔹 Busca nomes legíveis dos status
        cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (ultimo["StatusID"],))
        status_ultimo_nome = (cursor.fetchone() or {}).get("StatusNome", f"Status {ultimo['StatusID']}")
        cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (anterior["StatusID"],))
        status_anterior_nome = (cursor.fetchone() or {}).get("StatusNome", f"Status {anterior['StatusID']}")

        # ======================================================
        # 🔹 Deleta último histórico (gera log via trigger DELETE)
        # ======================================================
        cursor.execute("""
            DELETE FROM autorizacaostatushistorico
            WHERE StatusHistoricoID = %s
        """, (ultimo["StatusHistoricoID"],))

        # ======================================================
        # 🔹 Atualiza tabela principal de autorização
        # ======================================================
        cursor.execute("""
            UPDATE autorizacao
            SET StatusID = %s,
                StatusHistoricoID = %s,
                Comentario = 'Movimentação desfeita por usuário autorizado',
                DataRegistro = NOW()
            WHERE SolicitacaoID = %s
        """, (anterior["StatusID"], anterior["StatusHistoricoID"], solicitacao_id))

        # ======================================================
        # 🔹 Atualiza agendamento (gera log via trigger)
        # ======================================================
        cursor.execute("""
            UPDATE agendamentos
            SET StatusAgendamento = 'Movimentação Desfeita'
            WHERE SolicitacaoID = %s
        """, (solicitacao_id,))

        # ======================================================
        # 🔹 Auditoria manual (contextual)
        # ======================================================
        # `sso_user` nunca existiu aqui (sobra de outra versão): o desfazer
        # chegava até o fim e caía no NameError, com rollback de tudo.
        usuario_nome = (session.get("UsuarioNome") or (session.get("user") or {}).get("Nome")
                        or f"usuário {usuario_id}")
        descricao_auditoria = (
            f"A última movimentação foi desfeita: "
            f"o status '{status_ultimo_nome}' foi removido e a solicitação retornou para '{status_anterior_nome}'. "
            f"Ação realizada por {usuario_nome} em {datetime.now():%d/%m/%Y %H:%M:%S}."
        )

        cursor.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Autorizacao', 'DESFAZER', %s, 'SGC')
        """, (solicitacao_id, usuario_id, descricao_auditoria))

        conn.commit()
        limpar_contadores()

        print(f"🧾 Desfazer concluído — {status_ultimo_nome} → {status_anterior_nome} (Solicitação {solicitacao_id})")
        return jsonify({
            "success": True,
            "mensagem": f"Última movimentação desfeita com sucesso: {status_ultimo_nome} → {status_anterior_nome}"
        })

    except Exception as e:
        conn.rollback()
        print(traceback.format_exc())
        return jsonify({"error": f"Erro ao desfazer: {str(e)}"}), 500

    finally:
        cursor.close()
        conn.close()


@bp.route('/vincular_cirurgia', methods=['POST'])
@login_required
def vincular_cirurgia():
    solicitacao_id = request.form.get("SolicitacaoID")
    cirurgia_numero = request.form.get("CirurgiaNumero")

    # Se for AJAX → retornar sempre JSON
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    if not solicitacao_id or not cirurgia_numero:
        msg = "❌ Dados incompletos para vincular cirurgia."
        if is_ajax:
            return jsonify(success=False, msg=msg), 400
        flash(msg, "danger")
        return redirect(url_for("autorizacao.autorizacao_orientador"))

    # MYSQL
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)

    try:
        # Validar status atual
        cursor.execute("""
            SELECT StatusID
            FROM autorizacao
            WHERE SolicitacaoID=%s
        """, (solicitacao_id,))
        row = cursor.fetchone()

        if not row:
            msg = "❌ Solicitação não encontrada."
            if is_ajax:
                return jsonify(success=False, msg=msg)
            flash(msg, "danger")
            return redirect(url_for("autorizacao.autorizacao_orientador"))

        if row["StatusID"] != 12:
            msg = "❌ Só é permitido vincular cirurgia no status 12."
            if is_ajax:
                return jsonify(success=False, msg=msg)
            flash(msg, "danger")
            return redirect(url_for("autorizacao.autorizacao_orientador"))

        # O número da cirurgia era validado na tabela Cirurgia do NAJA (SQL
        # Server), que saiu de operação. Agora o número informado é gravado
        # direto, sem checagem externa.

        # Atualizar solicitação
        cursor.execute("""
            UPDATE solicitacoes
            SET CirurgiaISN=%s
            WHERE SolicitacaoID=%s
        """, (cirurgia_numero, solicitacao_id))

        # Mover status 12 → 14
        novo_status = 14

        cursor.execute("""
            SELECT COALESCE(MAX(Posicao),0)+1 AS NovaPos
            FROM autorizacaostatushistorico
            WHERE SolicitacaoID=%s
        """, (solicitacao_id,))
        nova_posicao = cursor.fetchone()["NovaPos"]

        comentario = "Cirurgia vinculada — Status alterado automaticamente para 'Cirurgia Agendada'"

        cursor.execute("""
            INSERT INTO autorizacaostatushistorico
            (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
            VALUES (%s, %s, %s, NOW(), %s)
        """, (solicitacao_id, novo_status, comentario, nova_posicao))

        status_historico_id = cursor.lastrowid

        cursor.execute("""
            UPDATE autorizacao
            SET StatusHistoricoID=%s,
                StatusID=%s,
                DataRegistro=NOW(),
                Comentario=%s
            WHERE SolicitacaoID=%s
        """, (status_historico_id, novo_status, comentario, solicitacao_id))

        cursor.execute("""
            UPDATE agendamentos
            SET StatusAgendamento='Cirurgia Agendada'
            WHERE SolicitacaoID=%s
        """, (solicitacao_id,))

        conn.commit()

        # 🔥 SE FOR AJAX → retorna JSON (necessário para rodar moverCardParaStatus14)
        if is_ajax:
            return jsonify(success=True, msg="✔ Cirurgia vinculada e status movido!"), 200

        # Se for acesso normal (não AJAX)
        flash("✔ Cirurgia vinculada e status movido!", "success")
        return redirect(url_for("autorizacao.autorizacao_orientador"))

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao vincular cirurgia:", e)

        if is_ajax:
            return jsonify(success=False, msg=f"❌ Erro: {e}"), 500

        flash("❌ Erro ao vincular cirurgia.", "danger")
        return redirect(url_for("autorizacao.autorizacao_orientador"))

    finally:
        try:
            cursor.close()
            conn.close()
        except Exception:
            pass


# -------------------------
# Helper: Verifica se solicitação é SUS
# -------------------------
def _solicitacao_eh_sus(solicitacao_id, cursor):
    """Verifica se uma solicitação é SUS baseado no ConvenioCod"""
    from app.utils.sus import SUS_CONVENIO_CODS
    cursor.execute("""
        SELECT ConvenioCod FROM solicitacoes WHERE SolicitacaoID = %s
    """, (solicitacao_id,))
    resultado = cursor.fetchone()
    if resultado and resultado.get('ConvenioCod') in SUS_CONVENIO_CODS:
        return True
    return False


# -------------------------
# Alterar status (rota usada pelo modal "Enviar para")
# -------------------------
@bp.route('/operadora/exigencias')
@login_required
def exigencias_operadora():
    """Etapas que exigem nº do pedido / da autorização (para o modal "Enviar para")."""
    from app.utils import operadora
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cfg = operadora.config(cursor)
    finally:
        cursor.close()
        conn.close()
    # {campo: {"mostrar": [etapas], "obrigatorio": [etapas]}}
    return jsonify({campo: {"mostrar": sorted(niveis),
                            "obrigatorio": sorted(s for s, v in niveis.items()
                                                  if v == operadora.OBRIGATORIO)}
                    for campo, niveis in cfg.items()})


@bp.route('/solicitacao/<solicitacao_id>/operadora', methods=['POST'])
@login_required
@perfil_required("Solicitacao", "Autorizacao", "AutorizacaoOrientador", "QuimioOcular")
def salvar_numeros_operadora(solicitacao_id):
    """Grava o nº do pedido e o nº da autorização. Corpo JSON: {pedido, autorizacao}."""
    from app.utils import operadora
    d = request.get_json(silent=True) or {}
    usuario_nome = (session.get("UsuarioNome") or (session.get("user") or {}).get("Nome")
                    or "Usuário")
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)
    try:
        cursor.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (solicitacao_id,))
        if not cursor.fetchone():
            return jsonify({"ok": False, "erro": "Solicitação não encontrada."}), 404
        mudou = operadora.salvar(cursor, solicitacao_id, d.get("pedido"), d.get("autorizacao"),
                                 usuario_nome)
        conn.commit()
    except Exception as e:
        conn.rollback()
        return jsonify({"ok": False, "erro": f"Não foi possível salvar: {e}"}), 500
    finally:
        cursor.close()
        conn.close()
    if mudou:
        try:
            auditar_acao(modulo="Autorizacao", acao="NUMEROS_OPERADORA",
                         descricao=f"Números da operadora atualizados por {usuario_nome}: "
                                   + ", ".join(mudou.keys()) + ".",
                         solicitacao_id=solicitacao_id, campos=mudou, origem="SGC")
        except Exception as e:
            print(f"[AUTORIZACAO] auditoria números operadora: {e}")
    return jsonify({"ok": True})


@bp.route('/alterar_status', methods=['POST'])
@login_required
@perfil_required("Solicitacao", "Autorizacao", "AutorizacaoOrientador")
def alterar_status():
    """Encaminha POST para a rota correta baseado no referrer."""
    if "autorizacao_orientador" in (request.referrer or "") or "autorizacao_sus" in (request.referrer or ""):
        return autorizacao_orientador()
    resposta = autorizacao()
    # A tela de Quimio ocular usa os mesmos cards e o mesmo modal de status.
    # autorizacao() responde com redirect para /autorizacao — e quem mudou a
    # etapa na Quimio caía na Autorização, onde a quimio nem aparece. Volta para
    # a mesma aba de onde veio.
    from urllib.parse import urlparse
    origem = urlparse(request.referrer or "")
    if (origem.path.rstrip("/").endswith("/quimio")
            and getattr(resposta, "status_code", 200) in (301, 302, 303)):
        return redirect(origem.path + (f"?{origem.query}" if origem.query else ""))
    return resposta


# -------------------------
# Enviar para Autorização
# -------------------------
@bp.route('/autorizar', methods=['POST'])
@login_required
@perfil_required("Solicitacao", "Autorizacao", "AutorizacaoOrientador")
def autorizar():
    solicitacao_id = request.form.get('SolicitacaoID')

    if not solicitacao_id:
        flash("Solicitação não informada!", "error")
        # Verifica se veio da página SUS para redirecionar corretamente
        referrer = request.referrer or ""
        if "autorizacao_sus" in referrer:
            return redirect(url_for('autorizacao.autorizacao_sus'))
        return redirect(url_for('agenda.agenda'))

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)

    # Mesma trava do mover_status: "Autorizar agora" também tira a guia da etapa.
    try:
        from app.utils import lateralidade
        if lateralidade.travada(cursor, solicitacao_id):
            cursor.close(); conn.close()
            flash(lateralidade.MSG, "error")
            return redirect(request.referrer or url_for('agenda.agenda'))
    except Exception as e:
        print(f"[AUTORIZACAO] trava de lateralidade não avaliada: {e}")

    from app.utils import cid_tuss
    if cid_tuss.travada(cursor, solicitacao_id, 4):
        cursor.close(); conn.close()
        flash(cid_tuss.MSG, "error")
        return redirect(request.referrer or url_for('solicitacao.solicitacao'))

    try:
        # Valida convênio obrigatório
        cursor.execute("SELECT ConvenioCod, ConvenioNome FROM solicitacoes WHERE SolicitacaoID = %s", (solicitacao_id,))
        sol = cursor.fetchone()
        if not sol or not sol.get("ConvenioCod") or sol.get("ConvenioCod") == 0:
            flash("Obrigatório informar o convênio na solicitação antes de enviar o paciente para qualquer etapa. Use Editar para incluir o convênio.", "error")
            referrer = request.referrer or ""
            if "autorizacao_sus" in referrer:
                return redirect(url_for('autorizacao.autorizacao_sus'))
            return redirect(url_for('solicitacao.solicitacao'))

        # Verifica se é SUS antes de processar
        eh_sus = _solicitacao_eh_sus(solicitacao_id, cursor)
        
        # 1️⃣ Descobrir última posição no histórico
        cursor.execute("""
            SELECT MAX(Posicao) AS UltimaPosicao
            FROM autorizacaostatushistorico
            WHERE SolicitacaoID=%s
        """, (solicitacao_id,))
        resultado = cursor.fetchone()
        ultima_posicao = resultado['UltimaPosicao'] if resultado['UltimaPosicao'] else 0
        nova_posicao = ultima_posicao + 1

        # 2️⃣ Inserir no histórico de status com StatusID = 4
        novo_status_id = 4
        cursor.execute("""
            INSERT INTO autorizacaostatushistorico
            (SolicitacaoID, StatusID, Comentario, PendenciaID, DataRegistro, Posicao, DuracaoAnteriorSegundos)
            VALUES (%s, %s, %s, %s, NOW(), %s, %s)
        """, (solicitacao_id, novo_status_id, 'Enviado para Autorização', None, nova_posicao, None))
        status_historico_id = cursor.lastrowid

        # 3️⃣ Inserir/Atualizar na tabela Autorizacao
        cursor.execute("SELECT AutorizacaoID FROM autorizacao WHERE SolicitacaoID = %s", (solicitacao_id,))
        autorizacao_existente = cursor.fetchone()

        if autorizacao_existente:
            # Atualiza a autorização existente
            cursor.execute("""
                UPDATE autorizacao
                SET StatusHistoricoID = %s, StatusID = %s, DataRegistro = NOW(), Comentario = %s
                WHERE SolicitacaoID = %s
            """, (status_historico_id, novo_status_id, 'Enviado para Autorização', solicitacao_id))
        else:
            # Cria nova autorização
            cursor.execute("""
                INSERT INTO autorizacao
                (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario, PendenciaID)
                VALUES (%s, %s, %s, NOW(), %s, %s)
            """, (solicitacao_id, status_historico_id, novo_status_id, 'Enviado para Autorização', None))

        # 4️⃣ Atualizar Status do agendamento
        cursor.execute("""
            UPDATE agendamentos
            SET StatusAgendamento = %s
            WHERE SolicitacaoID = %s
        """, ('Enviado para Autorização', solicitacao_id))

        conn.commit()
        flash("Solicitação enviada para autorização com sucesso!", "success")

        # ✅ 5️⃣ Registrar na auditoria
        try:
            auditar_acao(
                modulo="Agenda",
                acao="ENCAMINHAR_CIRURGIA",
                descricao="Solicitação enviada para autorização",
                solicitacao_id=solicitacao_id,
                campos={"Status": ["Agendado", "Enviado para Autorização"]}
            )
        except Exception as audit_err:
            print(f"[AVISO] Erro ao registrar auditoria: {audit_err}")

    except Exception as e:
        conn.rollback()
        flash(f"Erro ao enviar solicitação: {str(e)}", "error")

    finally:
        cursor.close()
        conn.close()

    # Volta para onde o usuário estava. Antes caía sempre na Agenda, que além de
    # não ser a origem do clique saiu do menu — quem envia da tela de
    # Solicitações espera continuar nela, com a lista já sem o item enviado.
    referrer = request.referrer or ""
    if "solicitacao" in referrer:
        return redirect(url_for('solicitacao.solicitacao'))
    if eh_sus:
        return redirect(url_for('autorizacao.autorizacao_sus'))
    if "autorizacao_sus" in referrer:
        return redirect(url_for('autorizacao.autorizacao'))
    return redirect(url_for('autorizacao.autorizacao'))


# Rota de teste para verificar se o problema está no decorator
@bp.route('/autorizacao_test', methods=['GET'])
@login_required
def autorizacao_test():
    """Rota de teste para verificar permissões sem usar o decorator"""
    perfil_id = session.get("perfil_id")
    usuario_id = session.get("UsuarioID") or session.get("usuario_id") or (session.get("user") or {}).get("UsuarioID")
    
    info = f"""
    <h1>Teste de Acesso - Autorização</h1>
    <p><strong>Perfil ID:</strong> {perfil_id}</p>
    <p><strong>Usuário ID:</strong> {usuario_id}</p>
    <p><strong>Módulo solicitado:</strong> Solicitacao</p>
    """
    
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True)
        
        cursor.execute("""
            SELECT pm.Modulo 
            FROM perfil_modulo pm
            WHERE pm.PerfilID = %s AND pm.Modulo = %s
            LIMIT 1
        """, (perfil_id, "Solicitacao"))
        acesso = cursor.fetchone()
        
        info += f"<p><strong>Resultado da query:</strong> {acesso}</p>"
        
        if acesso:
            info += "<p style='color: green;'><strong>✅ ACESSO PERMITIDO</strong></p>"
        else:
            info += "<p style='color: red;'><strong>❌ ACESSO NEGADO</strong></p>"
            # Verifica se o perfil existe
            cursor.execute("SELECT PerfilID FROM perfis WHERE PerfilID = %s", (perfil_id,))
            perfil_existe = cursor.fetchone()
            info += f"<p><strong>Perfil existe no banco:</strong> {perfil_existe}</p>"
            
            # Lista todos os módulos do perfil
            cursor.execute("SELECT Modulo FROM perfil_modulo WHERE PerfilID = %s", (perfil_id,))
            modulos_perfil = cursor.fetchall()
            info += f"<p><strong>Módulos do perfil:</strong> {[m['Modulo'] for m in modulos_perfil]}</p>"
        
        cursor.close()
        conn.close()
        
        info += "<hr><a href='/autorizacao'>Tentar acessar /autorizacao</a> | <a href='/'>Voltar ao painel</a>"
        return info
    except Exception as e:
        import traceback
        return f"<h1>Erro no teste</h1><p>{str(e)}</p><pre>{traceback.format_exc()}</pre>", 500


def _para_fluxo(f):
    """GET de /autorizacao e /autorizacao_orientador abre o Fluxo de Autorização.

    As duas telas viraram uma (fluxo_autorizacao). Links antigos e os
    redirecionamentos de outras telas (agendar cirurgia, autorizar) continuam
    apontando para cá; mandá-los ao Fluxo, com a mesma query, evita que a pessoa
    caia numa tela que não está mais no menu. POST, contadores e o scroll
    infinito (X-Partial) seguem pela rota antiga.
    """
    from functools import wraps

    @wraps(f)
    def decorated(*args, **kwargs):
        if (request.method == "GET" and request.headers.get("X-Partial") != "1"
                and request.args.get("partial") != "1"):
            alvo = url_for("autorizacao.fluxo_autorizacao")
            if request.query_string:
                alvo += "?" + request.query_string.decode("utf-8", "ignore")
            return redirect(alvo)
        return f(*args, **kwargs)
    return decorated


@bp.route('/autorizacao', methods=['GET', 'POST'])
@login_required
@perfil_required("Autorizacao")
@menu_required("autorizacao")
@_para_fluxo
def autorizacao():
    print(f"[INFO] [AUTORIZACAO] Iniciando rota /autorizacao - Método: {request.method}")
    conn = None
    cursor = None
    try:
        print(f"[INFO] [AUTORIZACAO] Conectando ao banco de dados...")
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)  # ✅ evita "Unread result found"
        print(f"[INFO] [AUTORIZACAO] Conexão estabelecida com sucesso")

        # ==========================================================
        # 🔹 POST → Atualizar status da autorização
        # ==========================================================
        if request.method == 'POST':
            autorizacao_id = request.form.get('AutorizacaoID', '').strip()
            solicitacao_id_from_form = request.form.get('SolicitacaoID', '').strip()
            novo_status_id = request.form.get('StatusID')
            status_id_atual = request.form.get('status_id_atual') or request.args.get('status_id')

            if not novo_status_id:
                flash("Status não informado!", "error")
                cursor.close()
                conn.close()
                redirect_url = url_for('autorizacao.autorizacao')
                if status_id_atual:
                    redirect_url += f"?status_id={status_id_atual}"
                return redirect(redirect_url)

            if not autorizacao_id and not solicitacao_id_from_form:
                flash("Autorização ou Solicitação não identificada!", "error")
                cursor.close()
                conn.close()
                redirect_url = url_for('autorizacao.autorizacao')
                if status_id_atual:
                    redirect_url += f"?status_id={status_id_atual}"
                return redirect(redirect_url)

            try:
                autorizacao_id = int(autorizacao_id) if autorizacao_id else None
                novo_status_id = int(novo_status_id)
            except (ValueError, TypeError):
                flash("IDs inválidos.", "error")
                cursor.close()
                conn.close()
                return redirect(url_for('autorizacao.autorizacao'))

            # Etapa desativada em Configurações › Fluxo não recebe guias.
            from app.utils import fluxo as _fluxo
            _nome_inativo = _fluxo.status_inativo(cursor, novo_status_id)
            if _nome_inativo:
                flash(_fluxo.msg_inativo(_nome_inativo), "error")
                cursor.close()
                conn.close()
                return redirect(request.referrer or request.url)

            try:
                # ====================================================
                # 🧩 Identifica usuário logado
                # ====================================================
                usuario_id = (
                    session.get("UsuarioID")
                    or session.get("usuario_id")
                    or (session.get("user") or {}).get("UsuarioID")
                )
                usuario_nome = (
                    session.get("UsuarioNome")
                    or (session.get("user") or {}).get("Nome")
                    or "Usuário Desconhecido"
                )

                if usuario_id:
                    cursor.execute("SET @usuario_id = %s", (usuario_id,))
                    print(f"👤 Variável @usuario_id definida como {usuario_id} ({usuario_nome})")
                else:
                    print("[AVISO] Nenhum UsuarioID encontrado — auditoria será registrada como NULL")

                # ====================================================
                # 🔹 Busca autorização atual (por ID ou por SolicitacaoID)
                # ====================================================
                autorizacao = None
                if autorizacao_id:
                    cursor.execute("SELECT * FROM autorizacao WHERE AutorizacaoID = %s", (autorizacao_id,))
                    autorizacao = cursor.fetchone()
                if not autorizacao and solicitacao_id_from_form:
                    cursor.execute("SELECT * FROM autorizacao WHERE SolicitacaoID = %s", (solicitacao_id_from_form,))
                    autorizacao = cursor.fetchone()
                    if autorizacao:
                        autorizacao_id = autorizacao["AutorizacaoID"]
                        print(f"[AUTORIZACAO] ✅ Autorização encontrada pela SolicitaçãoID: AutorizacaoID={autorizacao_id}")

                # Se não tem registro em autorizacao mas tem historico, cria o registro
                if not autorizacao and solicitacao_id_from_form:
                    cursor.execute("""
                        SELECT h.StatusID, h.StatusHistoricoID
                        FROM autorizacaostatushistorico h
                        JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxId
                              FROM autorizacaostatushistorico GROUP BY SolicitacaoID) last
                        ON h.SolicitacaoID = last.SolicitacaoID AND h.StatusHistoricoID = last.MaxId
                        WHERE h.SolicitacaoID = %s
                    """, (solicitacao_id_from_form,))
                    ultimo = cursor.fetchone()
                    if ultimo:
                        cursor.execute("""
                            INSERT INTO autorizacao (SolicitacaoID, StatusID, StatusHistoricoID, DataRegistro, Comentario)
                            VALUES (%s, %s, %s, NOW(), %s)
                        """, (solicitacao_id_from_form, ultimo["StatusID"], ultimo["StatusHistoricoID"], "Criado ao mover status."))
                        autorizacao_id = cursor.lastrowid
                        cursor.execute("SELECT * FROM autorizacao WHERE AutorizacaoID = %s", (autorizacao_id,))
                        autorizacao = cursor.fetchone()
                        print(f"[AUTORIZACAO] ✅ Registro criado na tabela autorizacao: AutorizacaoID={autorizacao_id}")

                if not autorizacao:
                    flash("Autorização não encontrada!", "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)

                solicitacao_id = autorizacao["SolicitacaoID"]

                # Fluxo Particular: passagens próprias e Liberado só com os dados completos.
                from app.utils import fluxo_particular as _fpart
                _ap, _msg = _fpart.checar_passagem(cursor, solicitacao_id, autorizacao.get("StatusID"), novo_status_id)
                if _ap and _msg:
                    flash(_msg, "error")
                    cursor.close()
                    conn.close()
                    return redirect(request.referrer or request.url)

                # ====================================================
                # 🔹 Valida convênio obrigatório antes de alterar etapa
                # ====================================================
                cursor.execute("SELECT ConvenioCod, ConvenioNome FROM solicitacoes WHERE SolicitacaoID = %s", (solicitacao_id,))
                sol = cursor.fetchone()
                if not sol or not sol.get("ConvenioCod") or sol.get("ConvenioCod") == 0:
                    flash("Obrigatório informar o convênio na solicitação antes de enviar o paciente para qualquer etapa. Use Editar para incluir o convênio.", "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)

                # Cirurgia Agendada só pelo "Agendar cirurgia" (cirurgia.agendar_cirurgia),
                # que cria o aviso no MV. Mover à mão deixava a guia "agendada" sem
                # aviso, e o acompanhamento do MV nunca a levaria a Realizada.
                if int(novo_status_id) == 14:
                    flash("Para Cirurgia Agendada use o botão Agendar cirurgia: ele cria o aviso no MV.", "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)

                # Sem CID a guia não entra no fluxo de autorização.
                from app.utils import cid_tuss
                if cid_tuss.travada(cursor, solicitacao_id, novo_status_id):
                    flash(cid_tuss.MSG, "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)

                # Nº do pedido / da autorização: o modal "Enviar para" manda os
                # dois campos; grava antes de conferir a exigência da etapa.
                from app.utils import operadora
                if "NumeroPedido" in request.form or "NumeroAutorizacao" in request.form:
                    _atual = operadora.dados(cursor, [solicitacao_id]).get(solicitacao_id) or {}
                    mudou_op = operadora.salvar(
                        cursor, solicitacao_id,
                        request.form.get("NumeroPedido", _atual.get("NumeroPedido")),
                        request.form.get("NumeroAutorizacao", _atual.get("NumeroAutorizacao")),
                        usuario_nome)
                    conn.commit()
                    if mudou_op:
                        try:
                            auditar_acao(modulo="Autorizacao", acao="NUMEROS_OPERADORA",
                                         descricao=f"Números da operadora atualizados por {usuario_nome} "
                                                   f"ao enviar para outra etapa: " + ", ".join(mudou_op.keys()) + ".",
                                         solicitacao_id=solicitacao_id, campos=mudou_op, origem="SGC")
                        except Exception as e:
                            print(f"[AUTORIZACAO] auditoria números operadora: {e}")
                msg_op = operadora.checar(cursor, solicitacao_id, novo_status_id)
                if not msg_op:
                    msg_op = _msg_falta_motivo(novo_status_id)
                if msg_op:
                    flash(msg_op, "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)

                # ====================================================
                # 🔹 Pega status atual e nome
                # ====================================================
                cursor.execute("""
                    SELECT s.StatusNome
                    FROM statusautorizacao s
                    WHERE s.StatusID = %s
                """, (autorizacao["StatusID"],))
                atual_nome = cursor.fetchone()
                status_atual_nome = atual_nome["StatusNome"] if atual_nome else f"Status {autorizacao['StatusID']}"

                # 🔹 Nome do novo status
                cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (novo_status_id,))
                novo_nome = cursor.fetchone()
                status_novo_nome = novo_nome["StatusNome"] if novo_nome else f"Status {novo_status_id}"

                # ====================================================
                # 1️⃣ Inserir histórico
                # ====================================================
                cursor.execute("""
                    SELECT COALESCE(MAX(Posicao), 0) + 1 AS NovaPosicao
                    FROM autorizacaostatushistorico
                    WHERE SolicitacaoID = %s
                """, (solicitacao_id,))
                nova_posicao = cursor.fetchone()["NovaPosicao"]

                comentario = f"Status alterado de '{status_atual_nome}' para '{status_novo_nome}'"
                if int(novo_status_id) in (NAO_REALIZARA, PENDENTE_ETAPA) and _motivo_nao_realiza():
                    comentario = f"{comentario}. Motivo: {_motivo_nao_realiza()}"[:255]
                cursor.execute("""
                    INSERT INTO autorizacaostatushistorico
                    (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                    VALUES (%s, %s, %s, NOW(), %s)
                """, (solicitacao_id, novo_status_id, comentario, nova_posicao))
                status_historico_id = cursor.lastrowid
                _gravar_motivo_etapa(cursor, solicitacao_id, novo_status_id, status_historico_id)

                # ====================================================
                # 2️⃣ Atualizar autorização principal
                # ====================================================
                cursor.execute("""
                    UPDATE autorizacao
                    SET StatusHistoricoID = %s,
                        StatusID = %s,
                        DataRegistro = NOW(),
                        Comentario = %s
                    WHERE AutorizacaoID = %s
                """, (status_historico_id, novo_status_id, comentario, autorizacao_id))

                # ====================================================
                # 3️⃣ Registrar auditoria detalhada
                # ====================================================
                auditar_acao(
                    modulo="Autorizacao",
                    acao="ALTERAR_STATUS",
                    descricao=f"Status alterado de '{status_atual_nome}' para '{status_novo_nome}' por {usuario_nome}",
                    solicitacao_id=solicitacao_id,
                    autorizacao_id=autorizacao_id,
                    campos={"Status": [status_atual_nome, status_novo_nome], "Usuário": ["", usuario_nome]},
                    origem="SGC"
                )

                conn.commit()
                flash(f"Status alterado para {status_novo_nome} com sucesso!", "success")
                print(f"🧾 Auditoria registrada corretamente: {status_atual_nome} → {status_novo_nome}")
                _STATUS_COUNTS_CACHE.clear()

                # Quimio ocular: autorizada uma sessão, a seguinte já é pedida.
                from app.utils import quimio
                quimio.pedir_proximas_apos_etapa(conn, cursor, solicitacao_id,
                                                 usuario_id=usuario_id, usuario=usuario_nome)

            except Exception as e:
                conn.rollback()
                print("[ERRO] Erro ao atualizar autorização:", e)
                flash(f"Erro ao atualizar: {str(e)}", "error")

            finally:
                # Os desvios acima (convênio, CID, nº da operadora…) já fecham e
                # retornam; fechar de novo devolvia a conexão duas vezes ao pool
                # ("queue is full") e a tela respondia erro 500 no lugar do aviso.
                for _obj in (cursor, conn):
                    try:
                        _obj.close()
                    except Exception:
                        pass

            redirect_url = url_for('autorizacao.autorizacao')
            redirect_url += f"?status_id={novo_status_id}"
            return redirect(redirect_url)

        # ==========================================================
        # 🔹 GET → Lista paginada e filtros
        # ==========================================================
        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            flash("Usuário sem marcas associadas.", "error")
            cursor.close()
            conn.close()
            return redirect(url_for('auth.logout'))
        marcas_permitidas = _marcas_da_tela(marcas_permitidas)

        usuario_id = (
            session.get("UsuarioID")
            or session.get("usuario_id")
            or (session.get("user") or {}).get("UsuarioID")
        )

        termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca = _extrair_filtros_request()
        solicitacao_id = (request.args.get("solicitacao_id") or "").strip()
        status_id = request.args.get("status_id")
        page = max(int(request.args.get("page", 1) or 1), 1)
        # Aumenta per_page padrão para reduzir número de requisições e melhorar performance
        per_page = min(max(int(request.args.get("per_page", 20) or 20), 20), 200)
        # Exportar (Excel/PDF): a lista inteira da etapa, com os mesmos filtros.
        exportar = request.args.get("exportar") if request.args.get("exportar") in ("xlsx", "pdf") else None
        if exportar:
            page, per_page = 1, 5000
        offset = (page - 1) * per_page
        is_partial = request.args.get("partial") == "1"

        perfil_id = session.get("perfil_id") or session.get("PerfilID") or (session.get("user") or {}).get("PerfilID")
        # A tela "Etapas" do painel (painel.etapas_fila) reusa esta rota com
        # todas as etapas nas abas: ela deixa a lista pronta em g.
        from flask import g
        status_list = (g.get("aut_status_list")
                       or get_status_etapas_menu(cursor, "autorizacao", perfil_id)
                       or get_status_etapas_tela(cursor, "autorizacao"))

        # Filtro: apenas marcas permitidas, excluindo convênios SUS (129,130,131,132)
        marcas_sem_sus = [m for m in marcas_permitidas if m.upper() != 'SUS']
        if marcas_sem_sus:
            placeholders = ','.join(['%s'] * len(marcas_sem_sus))
            base_where = f"WHERE s.Marca IN ({placeholders}) AND s.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('s')}"
            base_params = [*marcas_sem_sus]
            print(f"[AUTORIZACAO] Marcas (sem SUS): {marcas_sem_sus}")
        else:
            base_where = f"WHERE s.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('s')} AND 1=0"
            base_params = []
            print(f"[AUTORIZACAO] Usuário sem marcas não-SUS - nenhum resultado")
        # Quimio ocular só na tela dela (Tratamento Quimio Ocular), como em
        # Solicitações: aqui cada aplicação virava mais um card em Documentação.
        trecho_quimio, params_quimio = _fora_quimio(cursor, "s")
        base_where += trecho_quimio
        base_params.extend(params_quimio)
        trecho_ori, params_ori = _filtro_orientador("s")
        base_where += trecho_ori + _filtro_particular("s")
        base_params.extend(params_ori)
        # Modo médico/secretária: só as guias do(s) médico(s) do vínculo.
        trecho_med, params_med, _ = _filtro_modo_medico("s")
        base_where += trecho_med
        base_params.extend(params_med)
        if termo_busca:
            _sql_busca, _params_busca = _filtro_busca(termo_busca, "s", "s")
            base_where += _sql_busca
            base_params.extend(_params_busca)

        def adicionar_filtro_in(campo, valores):
            nonlocal base_where, base_params
            if not valores:
                return
            placeholders_local = ",".join(["%s"] * len(valores))
            base_where += f" AND {campo} IN ({placeholders_local})"
            base_params.extend(valores)

        adicionar_filtro_in("s.MedicoNome", filtros_medico)
        adicionar_filtro_in("s.ConvenioNome", filtros_convenio)
        adicionar_filtro_in("s.EmpresaNome", filtros_empresa)
        adicionar_filtro_in("s.Marca", filtros_marca)
        if solicitacao_id:
            base_where += " AND s.SolicitacaoID = %s"
            base_params.append(solicitacao_id)
        
        # Filtro SUS já foi aplicado via CASE na construção do WHERE acima
        base_where_antes = base_where
        print(f"[AUTORIZACAO] WHERE clause: {base_where[:200]}... | Params: {len(base_params)} parâmetros")
        print(f"[AUTORIZACAO] ========== QUERY COMPLETA WHERE ==========")
        print(f"[AUTORIZACAO] WHERE clause: {base_where}")
        print(f"[AUTORIZACAO] Params: {base_params}")
        print(f"[AUTORIZACAO] ==========================================")

        usar_cache = not solicitacao_id
        cache_key = _status_counts_cache_key(
            marcas_permitidas, termo_busca,
            filtros_medico, filtros_convenio, filtros_empresa, filtros_marca
        )
        status_counts = _get_status_counts_cached(cache_key) if usar_cache else None
        if status_counts is None:
            try:
                query_contadores = f"""
                    SELECT h_atual.StatusID AS StatusID, COUNT(DISTINCT s.SolicitacaoID) AS total
                    FROM solicitacoes s
                    JOIN (
                        SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                        FROM autorizacaostatushistorico
                        GROUP BY SolicitacaoID
                    ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                    JOIN autorizacaostatushistorico h_atual 
                        ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                    LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                    {base_where}
                    GROUP BY h_atual.StatusID
                """
                print(f"[AUTORIZACAO] Executando query de contadores: {query_contadores[:200]}...")
                print(f"[AUTORIZACAO] Params contadores: {base_params}")
                cursor.execute(query_contadores, base_params)
                status_counts = {row["StatusID"]: row["total"] for row in cursor.fetchall()}
                print(f"[AUTORIZACAO] Contadores obtidos: {status_counts}")
                if usar_cache:
                    _set_status_counts_cache(cache_key, status_counts)
            except Exception as e:
                print(f"[AUTORIZACAO] ERRO na query de contadores: {e}")
                import traceback
                traceback.print_exc()
                status_counts = {}

        status_id_final = None
        if status_id is not None:
            try:
                status_id_final = int(status_id)
            except ValueError:
                status_id_final = None
        # Veio do formulário de filtros (busca, médico...) e a etapa aberta não
        # tem nada com esse filtro: vai para onde o filtro encontrou guias, em
        # vez de mostrar a etapa vazia. Clique numa etapa não traz `auto`.
        if (status_id_final is not None and request.args.get("auto") and g.get("aut_fases")
                and status_counts and not status_counts.get(status_id_final, 0)):
            status_id_final = None
        if status_id_final is None and g.get("aut_fases") and status_counts:
            # Fluxo de Autorização sem etapa na URL: abre na etapa em andamento
            # com mais guias (com os filtros já aplicados), não na primeira da
            # lista — que costuma estar zerada. Encerradas ficam de fora.
            encerradas = set(next((ids for slug, _n, ids in FASES_FLUXO if slug == "encerradas"), ()))
            vivas = [s["StatusID"] for s in status_list if s["StatusID"] not in encerradas]
            cheia = max(vivas, key=lambda i: status_counts.get(i, 0), default=None)
            if cheia is not None and status_counts.get(cheia, 0):
                status_id_final = cheia
        if status_id_final is None:
            status_id_final = status_list[0]["StatusID"] if status_list else None
        if solicitacao_id:
            status_id_final = None

        base_where_status = base_where
        base_params_status = [*base_params]
        if status_id_final is not None:
            base_where_status += " AND h_atual.StatusID = %s"
            base_params_status.append(status_id_final)
        base_where_status += _filtro_faixa()
        # Fluxo Particular: filtro por pagamento (pago em parte, por inteiro, sem pagamento)
        if g.get("aut_particular") and request.args.get("pagamento"):
            from app.utils import fluxo_particular as _fpp
            base_where_status += _fpp.filtro_pagamento_sql(request.args.get("pagamento"), "s")

        filtros_disponiveis = _buscar_filtros_distintos(
            cursor, base_where_status, base_params_status, marcas_permitidas
        )

        # CORREÇÃO: Usa solicitacoes como base, não autorizacao, para não perder registros
        try:
            query_total = f"""
                SELECT COUNT(DISTINCT s.SolicitacaoID) AS total
                FROM solicitacoes s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
            """
            print(f"[AUTORIZACAO] ========== QUERY TOTAL COMPLETA ==========")
            print(f"[AUTORIZACAO] {query_total}")
            print(f"[AUTORIZACAO] Params: {base_params_status}")
            print(f"[AUTORIZACAO] ===========================================")
            cursor.execute(query_total, base_params_status)
            total_registros = (cursor.fetchone() or {}).get("total", 0) or 0
            total_paginas = max((total_registros + per_page - 1) // per_page, 1)
            print(f"[AUTORIZACAO] Total registros: {total_registros} | Total páginas: {total_paginas}")
        except Exception as e:
            print(f"[AUTORIZACAO] ERRO na query de total: {e}")
            import traceback
            traceback.print_exc()
            total_registros = 0
            total_paginas = 1
        
        # Debug: log de paginação
        if status_id_final:
            print(f"[AUTORIZACAO] Status {status_id_final} | Total registros: {total_registros} | Per page: {per_page} | Total páginas: {total_paginas} | Página atual: {page} | Offset: {offset}")

        try:
            # Usa o mesmo WHERE que já tem o CASE aplicado
            query_ids = f"""
                SELECT DISTINCT s.SolicitacaoID
                FROM solicitacoes s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
                ORDER BY COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) ASC, s.SolicitacaoID ASC
                LIMIT %s OFFSET %s
            """
            print(f"[AUTORIZACAO] ========== QUERY IDs COMPLETA ==========")
            print(f"[AUTORIZACAO] {query_ids}")
            print(f"[AUTORIZACAO] Params: {base_params_status + [per_page, offset]}")
            print(f"[AUTORIZACAO] ========================================")
            cursor.execute(query_ids, [*base_params_status, per_page, offset])
            ids = [r["SolicitacaoID"] for r in cursor.fetchall()]
            print(f"[AUTORIZACAO] IDs retornados: {len(ids)} IDs (primeiros 5: {ids[:5] if ids else 'nenhum'})")
        except Exception as e:
            print(f"[AUTORIZACAO] ERRO na query de IDs: {e}")
            import traceback
            traceback.print_exc()
            ids = []
        
        # Debug: log dos IDs retornados
        if status_id_final and len(ids) > 0:
            print(f"[AUTORIZACAO_ORIENTADOR] IDs retornados na página {page}: {len(ids)} IDs (primeiros 5: {ids[:5]})")

        rows = []
        if ids:
            ids_placeholders = ",".join(["%s"] * len(ids))
            # Ajusta detail_where para usar s.SolicitacaoID em vez de a.SolicitacaoID
            detail_where_ajustado = base_where_status.replace("p.Marca", "s.Marca").replace("p.", "s.").replace("a.SolicitacaoID", "s.SolicitacaoID")
            detail_where = f"{detail_where_ajustado} AND s.SolicitacaoID IN ({ids_placeholders})"
            query = f"""
                SELECT 
                    COALESCE(a.AutorizacaoID, NULL) AS AutorizacaoID, s.SolicitacaoID, h_atual.StatusID AS StatusID, sa.StatusNome,
                    s.PacienteID, s.PacienteNome, s.PacienteTelefone,
                    s.MedicoNome, s.ConvenioCod, s.ConvenioNome, s.EmpresaNome, s.Marca,
                    s.SolicitacaoProcedID, s.ProcedimentoNome, s.Lateralidade,
                    s.DataCirurgia,
                    s.CIR_HoraIni,
                    s.CIR_HoraFim,

                    L.LembreteID,
                    L.DataHora AS LembreteDataHora,
                    L.Mensagem AS LembreteMensagem,

                    h_atual.StatusHistoricoID,
                    h_atual.DataRegistro AS DataStatusAtual,
                    COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) AS DuracaoAtualSegundos,
                    COALESCE(a.Comentario, '') AS Comentario,

                    COALESCE(c.comentarios_count, 0) AS ComentariosCount,
                    TIMESTAMPDIFF(SECOND, h_primeiro.DataRegistro, NOW()) AS TempoTotalSegundos

                FROM solicitacoes s
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID

                LEFT JOIN (
                    SELECT 
                        LembreteID,
                        UsuarioID,
                        SolicitacaoID,
                        DataHora,
                        Mensagem
                    FROM lembretes_autorizacao
                    WHERE Concluido = 0
                ) L ON L.SolicitacaoID = s.SolicitacaoID AND L.UsuarioID = %s

                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID

                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                JOIN statusautorizacao sa ON sa.StatusID = h_atual.StatusID

                JOIN (
                    SELECT SolicitacaoID, MIN(DataRegistro) AS DataRegistro
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS h_primeiro ON h_primeiro.SolicitacaoID = s.SolicitacaoID

                LEFT JOIN (
                    SELECT StatusHistoricoID, COUNT(*) AS comentarios_count
                    FROM statuscomentario
                    GROUP BY StatusHistoricoID
                ) c ON c.StatusHistoricoID = h_atual.StatusHistoricoID

                {detail_where}
                ORDER BY DuracaoAtualSegundos ASC, s.SolicitacaoID ASC
            """
            params = [usuario_id, *base_params_status, *ids]
            cursor.execute(query, params)
            rows = cursor.fetchall()

        def format_hhmm(v):
            if not v or len(v) != 4:
                return "-"
            return f"{v[:2]}:{v[2:]}"

        autorizacoes = {}

        for r in rows:
            key = r["SolicitacaoID"]
            duracao_atual = formatar_segundos(r["DuracaoAtualSegundos"])
            procedimento = r["ProcedimentoNome"]

            if key not in autorizacoes:
                autorizacoes[key] = {
                    "AutorizacaoID": r["AutorizacaoID"],
                    "SolicitacaoID": r["SolicitacaoID"],
                    "StatusHistoricoID": r["StatusHistoricoID"],
                    "StatusID": r["StatusID"],
                    "StatusNome": r["StatusNome"],
                    "PacienteID": r["PacienteID"],
                    "PacienteNome": r["PacienteNome"],
                    "PacienteTelefone": r["PacienteTelefone"],
                    "MedicoNome": r["MedicoNome"],
                    "ConvenioCod": r.get("ConvenioCod"),
                    "ConvenioNome": r["ConvenioNome"],
                    "EmpresaNome": r["EmpresaNome"],
                    "Marca": r["Marca"],
                    "Procedimentos": [procedimento] if procedimento else [],
                    "_ProcIDs": ({r["SolicitacaoProcedID"]}
                                 if procedimento and r.get("SolicitacaoProcedID") is not None
                                 else set()),
                    "Comentario": r["Comentario"],
                    "Lateralidade": r["Lateralidade"],
                    "DataRegistro": r["DataStatusAtual"].strftime('%d/%m/%Y %H:%M'),
                    "DataCirurgia": (
                        r["DataCirurgia"].strftime('%d/%m/%Y')
                        if r["DataCirurgia"] else "-"
                    ),
                    "HoraInicio": format_hhmm(r["CIR_HoraIni"]),
                    "HoraFim": format_hhmm(r["CIR_HoraFim"]),
                    "ComentariosCount": r["ComentariosCount"],
                    "DuracaoAtual": duracao_atual,
                    "DuracaoAtualSegundos": r["DuracaoAtualSegundos"] or 0,
                    "LembreteID": r["LembreteID"],
                    "LembreteDataHora": r["LembreteDataHora"],
                    "LembreteMensagem": r["LembreteMensagem"]
                }
            else:
                # Guarda por SolicitacaoProcedID, não pelo nome. Uma guia pode
                # ter o MESMO procedimento duas vezes (facectomia nos dois
                # olhos) e a comparação por nome descartava o segundo — o card
                # dizia "2 procedimentos" e listava um. O id também protege dos
                # LEFT JOIN (lembrete, comentário) que repetem a linha.
                proc_id = r.get("SolicitacaoProcedID")
                vistos = autorizacoes[key].setdefault("_ProcIDs", set())
                if procedimento and (proc_id is None or proc_id not in vistos):
                    if proc_id is not None:
                        vistos.add(proc_id)
                    autorizacoes[key]["Procedimentos"].append(procedimento)

        cards = list(autorizacoes.values())
        cards.sort(key=lambda a: (int(a.get("DuracaoAtualSegundos") or 0), str(a.get("SolicitacaoID") or "")))
        # Fluxo Particular do Geral: cadastro completo e orçamentos de cada guia.
        if g.get("aut_particular"):
            try:
                from app.utils import fluxo_particular as _fp
                _fp.enriquecer(cards)
            except Exception as _e:
                print(f"[AUTORIZACAO] fluxo particular: {_e}")
        if g.get("aut_sus"):
            try:
                from app.utils import fluxo_sus as _fsus
                _fsus.enriquecer(cards)
            except Exception as _e:
                print(f"[AUTORIZACAO] fluxo SUS: {_e}")
        if is_partial:
            # Debug: log do que está sendo retornado
            print(f"[AUTORIZACAO] Retornando página {page}/{total_paginas} | Cards nesta página: {len(cards)} | Total registros: {total_registros}")
            return jsonify({
                "html": render_template("partials/autorizacao_cards.html", autorizacoes=cards),
                "page": page,
                "total_pages": total_paginas,
                "total_registros": total_registros,
                "cards_na_pagina": len(cards),
                "filters": filtros_disponiveis
            })

        # ---- padrão SGA (handoff_autorizacao) --------------------------
        urgent_hours = _limite_urgencia_aut()
        total_urgentes, total_exigencia = _preparar_cards_sga(cards, urgent_hours)
        if exportar:
            return _exportar_etapa(exportar, cards, status_list, status_id_final)
        view = _view_escolhida()

        # Scroll infinito: a próxima página vai no sentinel e, nas requisições
        # parciais, no cabeçalho X-Next-Url.
        proxima_url = None
        rota_atual = g.get("aut_rota", "autorizacao.autorizacao")
        if page < total_paginas:
            proxima_url = url_for(rota_atual, status_id=status_id_final,
                                  medico=filtros_medico or None, convenio=filtros_convenio or None,
                                  empresa=filtros_empresa or None, marca=filtros_marca or None,
                                  view=view, page=page + 1, busca=termo_busca or None,
                                  orientador=(request.args.getlist("orientador") or None),
                                  faixa=(request.args.get("faixa") or None),
                                  pagamento=(request.args.get("pagamento") or None))

        # Fluxo Geral: o card mostra a fase com o nome do NEOH.
        if g.get("aut_nomes"):
            for _c in cards:
                if isinstance(_c, dict) and _c.get("StatusID") in g.aut_nomes:
                    _c["StatusNome"] = g.aut_nomes[_c["StatusID"]]
        contexto = dict(
            autorizacoes=cards,
            status_list=status_list,
            status_counts=status_counts,
            medicos=filtros_disponiveis["medicos"],
            convenios=filtros_disponiveis["convenios"],
            empresas=filtros_disponiveis["empresas"],
            marcas=filtros_disponiveis["marcas"],
            status_id=status_id_final,
            titulo=g.get("aut_titulo", "Autorização de Pacientes"),
            active_menu=g.get("aut_menu", "autorizacao"),
            rota_atual=rota_atual,
            rota_contadores=g.get("aut_rota_contadores", "autorizacao.autorizacao_contadores"),
            fases=g.get("aut_fases"),
            # Modo médico/secretária só consulta (o before_request barra os
            # POSTs); a lista esconde os botões que gravariam.
            somente_leitura=bool(g.get("aut_somente_leitura") or _filtro_modo_medico("s")[2] is not None),
            pode_inserir=bool(g.get("aut_pode_inserir")),
            nova_solicitacao_url=g.get("aut_nova_url"),
            medicos_insercao=g.get("aut_medicos_insercao") or [],
            view=view,
            busca=termo_busca or "",
            total_registros=total_registros,
            total_urgentes=total_urgentes,
            total_exigencia=total_exigencia,
            urgent_hours=int(urgent_hours),
            proxima_url=proxima_url,
            orientadores=_orientadores_filtro(),
            orientador_sel=[v.strip() for v in request.args.getlist("orientador") if v.strip()],
        )

        # Requisição do scroll infinito: devolve só os itens.
        if request.headers.get("X-Partial") == "1":
            parcial = make_response(render_template("autorizacao/_lista.html", **contexto))
            parcial.headers["X-Next-Url"] = proxima_url or ""
            return parcial

        resposta = make_response(render_template("autorizacao/index.html", **contexto))
        if request.args.get("view") in ("cards", "table"):
            resposta.set_cookie("sga_view", view, max_age=60 * 60 * 24 * 365, samesite="Lax")
        return resposta

    except Exception as e:
        print(f"\n[ERRO] ERRO CRÍTICO EM /autorizacao: {e}\n")
        import traceback
        traceback.print_exc()
        print(f"[ERRO] [AUTORIZACAO] Tipo do erro: {type(e).__name__}")
        print(f"[ERRO] [AUTORIZACAO] Mensagem: {str(e)}")
        flash("Erro ao carregar página de autorização. Tente novamente.", "error")
        if cursor:
            try:
                cursor.close()
            except:
                pass
        if conn:
            try:
                conn.close()
            except:
                pass
        # Retorna erro 500 com mensagem detalhada
        return f"<h1>Erro ao carregar página de autorização</h1><p>Tipo: {type(e).__name__}</p><p>Mensagem: {str(e)}</p><pre>{traceback.format_exc()}</pre>", 500
    finally:
        if cursor:
            try:
                cursor.close()
            except:
                pass
        if conn:
            try:
                conn.close()
            except:
                pass


@bp.route("/autorizacao/contadores", methods=["GET"])
@login_required
@perfil_required("Autorizacao")
@menu_required("autorizacao")
def autorizacao_contadores():
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)

        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            return jsonify({"status_counts": {}})
        marcas_permitidas = _marcas_da_tela(marcas_permitidas)

        termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca = _extrair_filtros_request()
        solicitacao_id = (request.args.get("solicitacao_id") or "").strip()

        # Filtro: apenas marcas não-SUS, excluindo convênios SUS
        marcas_sem_sus = [m for m in marcas_permitidas if m.upper() != 'SUS']
        if marcas_sem_sus:
            placeholders = ','.join(['%s'] * len(marcas_sem_sus))
            base_where = f"WHERE p.Marca IN ({placeholders}) AND p.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('p')}"
            base_params = [*marcas_sem_sus]
        else:
            base_where = f"WHERE p.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('p')} AND 1=0"
            base_params = []
        # Quimio ocular só na tela dela (Tratamento Quimio Ocular), como em
        # Solicitações: aqui cada aplicação virava mais um card em Documentação.
        trecho_quimio, params_quimio = _fora_quimio(cursor, "p")
        base_where += trecho_quimio
        base_params.extend(params_quimio)
        trecho_ori, params_ori = _filtro_orientador("p")
        base_where += trecho_ori + _filtro_particular("p")
        base_params.extend(params_ori)
        # Modo médico/secretária: só as guias do(s) médico(s) do vínculo.
        trecho_med, params_med, _ = _filtro_modo_medico("p")
        base_where += trecho_med
        base_params.extend(params_med)

        if termo_busca:
            _sql_busca, _params_busca = _filtro_busca(termo_busca, "p", "a")
            base_where += _sql_busca
            base_params.extend(_params_busca)

        def adicionar_filtro_in(campo, valores):
            nonlocal base_where, base_params
            if not valores:
                return
            placeholders_local = ",".join(["%s"] * len(valores))
            base_where += f" AND {campo} IN ({placeholders_local})"
            base_params.extend(valores)

        adicionar_filtro_in("p.MedicoNome", filtros_medico)
        adicionar_filtro_in("p.ConvenioNome", filtros_convenio)
        adicionar_filtro_in("p.EmpresaNome", filtros_empresa)
        adicionar_filtro_in("p.Marca", filtros_marca)

        if solicitacao_id:
            base_where += " AND a.SolicitacaoID = %s"
            base_params.append(solicitacao_id)

        cache_key = _status_counts_cache_key(
            marcas_permitidas, termo_busca,
            filtros_medico, filtros_convenio, filtros_empresa, filtros_marca
        )
        status_counts = _get_status_counts_cached(cache_key)
        if status_counts is None:
            cursor.execute(f"""
                SELECT h_atual.StatusID AS StatusID, COUNT(DISTINCT a.SolicitacaoID) AS total
                FROM autorizacao a
                LEFT JOIN solicitacoes p ON a.SolicitacaoID = p.SolicitacaoID
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = a.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                {base_where}
                GROUP BY h_atual.StatusID
            """, base_params)
            status_counts = {row["StatusID"]: row["total"] for row in cursor.fetchall()}
            _set_status_counts_cache(cache_key, status_counts)

        cursor.close()
        conn.close()
        return jsonify({"status_counts": status_counts})
    except Exception as e:
        print("\n[ERRO] ERRO CRÍTICO EM /autorizacao/contadores:", e, "\n")
        return jsonify({"status_counts": {}}), 500


# ==========================================================
# 🔹 Rota genérica para telas customizadas (Menus de Etapa)
# ==========================================================
TELAS_PADRAO = ['autorizacao', 'autorizacao_orientador', 'autorizacao_sus', 'autorizacao_sus_orientador']


@bp.route('/tela/<tela_slug>', methods=['GET', 'POST'])
@login_required
@perfil_required("Autorizacao")
def autorizacao_tela(tela_slug):
    """
    Rota genérica para telas configuradas em Menus de Etapa.
    Redireciona slug conhecido para rota específica. Telas custom usam status do menu.
    """
    if tela_slug in TELAS_PADRAO:
        return redirect(url_for('autorizacao.' + tela_slug))
    return _render_autorizacao_tela(tela_slug)


@bp.route("/tela/<tela_slug>/contadores", methods=["GET"])
@login_required
@perfil_required("Autorizacao")
def autorizacao_tela_contadores(tela_slug):
    """Contadores para telas customizadas (mesma lógica de autorizacao, filtro convênio)."""
    if tela_slug in TELAS_PADRAO:
        contadores_map = {
            "autorizacao": "autorizacao_contadores",
            "autorizacao_orientador": "autorizacao_orientador_contadores",
            "autorizacao_sus": "autorizacao_sus_orientador_contadores",
            "autorizacao_sus_orientador": "autorizacao_sus_orientador_contadores",
        }
        return redirect(url_for('autorizacao.' + contadores_map[tela_slug]))
    return _get_autorizacao_tela_contadores(tela_slug)


def _render_autorizacao_tela(tela_slug):
    """Renderiza a tela de autorização para slug customizado."""
    conn = None
    cursor = None
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)

        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            flash("Usuário sem marcas associadas.", "error")
            cursor.close()
            conn.close()
            return redirect(url_for('auth.logout'))

        usuario_id = (
            session.get("UsuarioID")
            or session.get("usuario_id")
            or (session.get("user") or {}).get("UsuarioID")
        )
        perfil_id = session.get("perfil_id") or session.get("PerfilID") or (session.get("user") or {}).get("PerfilID")

        status_list = get_status_etapas_menu(cursor, tela_slug, perfil_id) or get_status_etapas_tela(cursor, tela_slug)
        if not status_list:
            cursor.close()
            conn.close()
            return render_template(
                "autorizacao_tela_vazia.html",
                tela_slug=tela_slug,
                mensagem="Configure um menu para esta tela em Configurações > Menus de Etapa."
            )

        termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca = _extrair_filtros_request()
        solicitacao_id = (request.args.get("solicitacao_id") or "").strip()
        status_id = request.args.get("status_id")
        page = max(int(request.args.get("page", 1) or 1), 1)
        per_page = min(max(int(request.args.get("per_page", 20) or 20), 20), 200)
        offset = (page - 1) * per_page
        is_partial = request.args.get("partial") == "1"

        marcas_sem_sus = [m for m in marcas_permitidas if m.upper() != 'SUS']
        if marcas_sem_sus:
            placeholders = ','.join(['%s'] * len(marcas_sem_sus))
            base_where = f"WHERE s.Marca IN ({placeholders}) AND s.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('s')}"
            base_params = [*marcas_sem_sus]
        else:
            base_where = f"WHERE s.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('s')} AND 1=0"
            base_params = []
        # Quimio ocular só na tela dela (Tratamento Quimio Ocular), como em
        # Solicitações: aqui cada aplicação virava mais um card em Documentação.
        trecho_quimio, params_quimio = _fora_quimio(cursor, "s")
        base_where += trecho_quimio
        base_params.extend(params_quimio)
        trecho_ori, params_ori = _filtro_orientador("s")
        base_where += trecho_ori
        base_params.extend(params_ori)
        # Modo médico/secretária: só as guias do(s) médico(s) do vínculo.
        trecho_med, params_med, _ = _filtro_modo_medico("s")
        base_where += trecho_med
        base_params.extend(params_med)

        if termo_busca:
            _sql_busca, _params_busca = _filtro_busca(termo_busca, "s", "s")
            base_where += _sql_busca
            base_params.extend(_params_busca)

        def adicionar_filtro_in(campo, valores):
            nonlocal base_where, base_params
            if not valores:
                return
            placeholders_local = ",".join(["%s"] * len(valores))
            base_where += f" AND {campo} IN ({placeholders_local})"
            base_params.extend(valores)

        adicionar_filtro_in("s.MedicoNome", filtros_medico)
        adicionar_filtro_in("s.ConvenioNome", filtros_convenio)
        adicionar_filtro_in("s.EmpresaNome", filtros_empresa)
        adicionar_filtro_in("s.Marca", filtros_marca)
        if solicitacao_id:
            base_where += " AND s.SolicitacaoID = %s"
            base_params.append(solicitacao_id)

        cache_key = _status_counts_cache_key(
            marcas_permitidas, termo_busca,
            filtros_medico, filtros_convenio, filtros_empresa, filtros_marca
        )
        status_counts = _get_status_counts_cached(cache_key) if not solicitacao_id else None
        if status_counts is None:
            try:
                query_contadores = f"""
                    SELECT h_atual.StatusID AS StatusID, COUNT(DISTINCT s.SolicitacaoID) AS total
                    FROM solicitacoes s
                    JOIN (
                        SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                        FROM autorizacaostatushistorico
                        GROUP BY SolicitacaoID
                    ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                    JOIN autorizacaostatushistorico h_atual 
                        ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                    LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                    {base_where}
                    GROUP BY h_atual.StatusID
                """
                cursor.execute(query_contadores, base_params)
                status_counts = {row["StatusID"]: row["total"] for row in cursor.fetchall()}
                if not solicitacao_id:
                    _set_status_counts_cache(cache_key, status_counts)
            except Exception as e:
                print(f"[AUTORIZACAO_TELA] Erro contadores: {e}")
                status_counts = {}

        status_id_final = None
        if status_id is not None:
            try:
                status_id_final = int(status_id)
            except ValueError:
                status_id_final = None
        if status_id_final is None:
            status_id_final = status_list[0]["StatusID"] if status_list else None
        if solicitacao_id:
            status_id_final = None

        base_where_status = base_where
        base_params_status = [*base_params]
        if status_id_final is not None:
            base_where_status += " AND h_atual.StatusID = %s"
            base_params_status.append(status_id_final)
        base_where_status += _filtro_faixa()

        filtros_disponiveis = _buscar_filtros_distintos(
            cursor, base_where_status, base_params_status, marcas_permitidas
        )

        try:
            query_total = f"""
                SELECT COUNT(DISTINCT s.SolicitacaoID) AS total
                FROM solicitacoes s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
            """
            cursor.execute(query_total, base_params_status)
            total_registros = (cursor.fetchone() or {}).get("total", 0) or 0
            total_paginas = max((total_registros + per_page - 1) // per_page, 1)
        except Exception as e:
            print(f"[AUTORIZACAO_TELA] Erro total: {e}")
            total_registros, total_paginas = 0, 1

        ids = []
        try:
            query_ids = f"""
                SELECT DISTINCT s.SolicitacaoID
                FROM solicitacoes s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
                ORDER BY COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) ASC, s.SolicitacaoID ASC
                LIMIT %s OFFSET %s
            """
            cursor.execute(query_ids, [*base_params_status, per_page, offset])
            ids = [r["SolicitacaoID"] for r in cursor.fetchall()]
        except Exception as e:
            print(f"[AUTORIZACAO_TELA] Erro IDs: {e}")

        rows = []
        if ids:
            ids_placeholders = ",".join(["%s"] * len(ids))
            detail_where_ajustado = base_where_status.replace("p.Marca", "s.Marca").replace("p.", "s.").replace("a.SolicitacaoID", "s.SolicitacaoID")
            detail_where = f"{detail_where_ajustado} AND s.SolicitacaoID IN ({ids_placeholders})"
            query = f"""
                SELECT 
                    COALESCE(a.AutorizacaoID, NULL) AS AutorizacaoID, s.SolicitacaoID, h_atual.StatusID AS StatusID, sa.StatusNome,
                    s.PacienteID, s.PacienteNome, s.PacienteTelefone,
                    s.MedicoNome, s.ConvenioCod, s.ConvenioNome, s.EmpresaNome, s.Marca,
                    s.SolicitacaoProcedID, s.ProcedimentoNome, s.Lateralidade,
                    s.DataCirurgia, s.CIR_HoraIni, s.CIR_HoraFim,
                    L.LembreteID, L.DataHora AS LembreteDataHora, L.Mensagem AS LembreteMensagem,
                    h_atual.StatusHistoricoID, h_atual.DataRegistro AS DataStatusAtual,
                    COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) AS DuracaoAtualSegundos,
                    COALESCE(a.Comentario, '') AS Comentario,
                    COALESCE(c.comentarios_count, 0) AS ComentariosCount,
                    TIMESTAMPDIFF(SECOND, h_primeiro.DataRegistro, NOW()) AS TempoTotalSegundos
                FROM solicitacoes s
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                LEFT JOIN (
                    SELECT LembreteID, UsuarioID, SolicitacaoID, DataHora, Mensagem
                    FROM lembretes_autorizacao WHERE Concluido = 0
                ) L ON L.SolicitacaoID = s.SolicitacaoID AND L.UsuarioID = %s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                JOIN statusautorizacao sa ON sa.StatusID = h_atual.StatusID
                JOIN (
                    SELECT SolicitacaoID, MIN(DataRegistro) AS DataRegistro
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS h_primeiro ON h_primeiro.SolicitacaoID = s.SolicitacaoID
                LEFT JOIN (
                    SELECT StatusHistoricoID, COUNT(*) AS comentarios_count
                    FROM statuscomentario
                    GROUP BY StatusHistoricoID
                ) c ON c.StatusHistoricoID = h_atual.StatusHistoricoID
                {detail_where}
                ORDER BY DuracaoAtualSegundos ASC, s.SolicitacaoID ASC
            """
            params = [usuario_id, *base_params_status, *ids]
            cursor.execute(query, params)
            rows = cursor.fetchall()

        def format_hhmm(v):
            return f"{v[:2]}:{v[2:]}" if v and len(v) == 4 else "-"

        autorizacoes = {}
        for r in rows:
            key = r["SolicitacaoID"]
            procedimento = r["ProcedimentoNome"]
            if key not in autorizacoes:
                autorizacoes[key] = {
                    "AutorizacaoID": r["AutorizacaoID"],
                    "SolicitacaoID": r["SolicitacaoID"],
                    "StatusHistoricoID": r["StatusHistoricoID"],
                    "StatusID": r["StatusID"],
                    "StatusNome": r["StatusNome"],
                    "PacienteID": r["PacienteID"],
                    "PacienteNome": r["PacienteNome"],
                    "PacienteTelefone": r["PacienteTelefone"],
                    "MedicoNome": r["MedicoNome"],
                    "ConvenioCod": r.get("ConvenioCod"),
                    "ConvenioNome": r["ConvenioNome"],
                    "EmpresaNome": r["EmpresaNome"],
                    "Marca": r["Marca"],
                    "Procedimentos": [procedimento] if procedimento else [],
                    "_ProcIDs": ({r["SolicitacaoProcedID"]}
                                 if procedimento and r.get("SolicitacaoProcedID") is not None
                                 else set()),
                    "Comentario": r["Comentario"],
                    "Lateralidade": r["Lateralidade"],
                    "DataRegistro": r["DataStatusAtual"].strftime('%d/%m/%Y %H:%M') if r.get("DataStatusAtual") else "-",
                    "DataCirurgia": r["DataCirurgia"].strftime('%d/%m/%Y') if r["DataCirurgia"] else "-",
                    "HoraInicio": format_hhmm(r["CIR_HoraIni"]),
                    "HoraFim": format_hhmm(r["CIR_HoraFim"]),
                    "ComentariosCount": r["ComentariosCount"],
                    "DuracaoAtual": formatar_segundos(r["DuracaoAtualSegundos"] or 0),
                    "DuracaoAtualSegundos": r["DuracaoAtualSegundos"] or 0,
                    "LembreteID": r["LembreteID"],
                    "LembreteDataHora": r["LembreteDataHora"],
                    "LembreteMensagem": r["LembreteMensagem"]
                }
            else:
                # Guarda por SolicitacaoProcedID, não pelo nome. Uma guia pode
                # ter o MESMO procedimento duas vezes (facectomia nos dois
                # olhos) e a comparação por nome descartava o segundo — o card
                # dizia "2 procedimentos" e listava um. O id também protege dos
                # LEFT JOIN (lembrete, comentário) que repetem a linha.
                proc_id = r.get("SolicitacaoProcedID")
                vistos = autorizacoes[key].setdefault("_ProcIDs", set())
                if procedimento and (proc_id is None or proc_id not in vistos):
                    if proc_id is not None:
                        vistos.add(proc_id)
                    autorizacoes[key]["Procedimentos"].append(procedimento)

        cards = list(autorizacoes.values())
        cards.sort(key=lambda a: (int(a.get("DuracaoAtualSegundos") or 0), str(a.get("SolicitacaoID") or "")))

        base_url = url_for('autorizacao.autorizacao_tela', tela_slug=tela_slug)
        contadores_url = url_for('autorizacao.autorizacao_tela_contadores', tela_slug=tela_slug)

        if is_partial:
            return jsonify({
                "html": render_template("partials/autorizacao_cards.html", autorizacoes=cards),
                "page": page,
                "total_pages": total_paginas,
                "total_registros": total_registros,
                "cards_na_pagina": len(cards),
                "filters": filtros_disponiveis
            })

        return render_template(
            "autorizacao.html",
            autorizacoes=cards,
            status_list=status_list,
            status_counts=status_counts,
            medicos=filtros_disponiveis["medicos"],
            convenios=filtros_disponiveis["convenios"],
            empresas=filtros_disponiveis["empresas"],
            marcas=filtros_disponiveis["marcas"],
            total_solicitacoes=total_registros,
            total_procedimentos=sum(len(a["Procedimentos"]) for a in autorizacoes.values()),
            total_paginas=total_paginas,
            pagina_atual=page,
            per_page=per_page,
            query_string=termo_busca,
            status_id=status_id_final,
            base_url=base_url,
            contadores_url=contadores_url
        )
    except Exception as e:
        print(f"\n[ERRO] autorizacao_tela({tela_slug}): {e}\n")
        import traceback
        traceback.print_exc()
        flash("Erro ao carregar a tela. Tente novamente.", "error")
        if cursor:
            try:
                cursor.close()
            except Exception:
                pass
        if conn:
            try:
                conn.close()
            except Exception:
                pass
        return render_template(
            "autorizacao_tela_vazia.html",
            tela_slug=tela_slug,
            mensagem=f"Erro: {str(e)}"
        ), 500
    finally:
        if cursor:
            try:
                cursor.close()
            except Exception:
                pass
        if conn:
            try:
                conn.close()
            except Exception:
                pass


def _get_autorizacao_tela_contadores(tela_slug):
    """Retorna contadores para tela customizada (mesma lógica que autorizacao_contadores)."""
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)
        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            return jsonify({"status_counts": {}})
        termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca = _extrair_filtros_request()
        solicitacao_id = (request.args.get("solicitacao_id") or "").strip()
        marcas_sem_sus = [m for m in marcas_permitidas if m.upper() != 'SUS']
        if marcas_sem_sus:
            placeholders = ','.join(['%s'] * len(marcas_sem_sus))
            base_where = f"WHERE p.Marca IN ({placeholders}) AND p.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('p')}"
            base_params = [*marcas_sem_sus]
        else:
            base_where = f"WHERE p.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('p')} AND 1=0"
            base_params = []
        # Quimio ocular só na tela dela (Tratamento Quimio Ocular), como em
        # Solicitações: aqui cada aplicação virava mais um card em Documentação.
        trecho_quimio, params_quimio = _fora_quimio(cursor, "p")
        base_where += trecho_quimio
        base_params.extend(params_quimio)
        trecho_ori, params_ori = _filtro_orientador("p")
        base_where += trecho_ori
        base_params.extend(params_ori)
        # Modo médico/secretária: só as guias do(s) médico(s) do vínculo.
        trecho_med, params_med, _ = _filtro_modo_medico("p")
        base_where += trecho_med
        base_params.extend(params_med)
        if termo_busca:
            _sql_busca, _params_busca = _filtro_busca(termo_busca, "p", "a")
            base_where += _sql_busca
            base_params.extend(_params_busca)

        def adicionar_filtro_in(campo, valores):
            nonlocal base_where, base_params
            if not valores:
                return
            placeholders_local = ",".join(["%s"] * len(valores))
            base_where += f" AND {campo} IN ({placeholders_local})"
            base_params.extend(valores)
        adicionar_filtro_in("p.MedicoNome", filtros_medico)
        adicionar_filtro_in("p.ConvenioNome", filtros_convenio)
        adicionar_filtro_in("p.EmpresaNome", filtros_empresa)
        adicionar_filtro_in("p.Marca", filtros_marca)
        if solicitacao_id:
            base_where += " AND a.SolicitacaoID = %s"
            base_params.append(solicitacao_id)
        cache_key = _status_counts_cache_key(
            marcas_permitidas, termo_busca,
            filtros_medico, filtros_convenio, filtros_empresa, filtros_marca
        )
        status_counts = _get_status_counts_cached(cache_key)
        if status_counts is None:
            cursor.execute(f"""
                SELECT h_atual.StatusID AS StatusID, COUNT(DISTINCT a.SolicitacaoID) AS total
                FROM autorizacao a
                LEFT JOIN solicitacoes p ON a.SolicitacaoID = p.SolicitacaoID
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = a.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                {base_where}
                GROUP BY h_atual.StatusID
            """, base_params)
            status_counts = {row["StatusID"]: row["total"] for row in cursor.fetchall()}
            _set_status_counts_cache(cache_key, status_counts)
        cursor.close()
        conn.close()
        return jsonify({"status_counts": status_counts})
    except Exception as e:
        print(f"\n[ERRO] autorizacao_tela_contadores({tela_slug}): {e}\n")
        return jsonify({"status_counts": {}}), 500


@bp.route('/autorizacao_orientador', methods=['GET', 'POST'])
@login_required
@perfil_required("AutorizacaoOrientador")
@menu_required("autorizacao_orientador")
@_para_fluxo
def autorizacao_orientador():
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)

        # ======================================================
        # 🔹 POST → Atualizar status da autorização (igual /autorizacao)
        # ======================================================
        if request.method == 'POST':
            autorizacao_id = request.form.get('AutorizacaoID', '').strip()
            solicitacao_id_from_form = request.form.get('SolicitacaoID', '').strip()
            novo_status_id = request.form.get('StatusID')
            status_id_atual = request.form.get('status_id_atual') or request.args.get('status_id')

            if not novo_status_id:
                flash("Status não informado!", "error")
                cursor.close()
                conn.close()
                redirect_url = url_for('autorizacao.autorizacao_orientador')
                if status_id_atual:
                    redirect_url += f"?status_id={status_id_atual}"
                return redirect(redirect_url)

            if not autorizacao_id and not solicitacao_id_from_form:
                flash("Autorização ou Solicitação não identificada!", "error")
                cursor.close()
                conn.close()
                redirect_url = url_for('autorizacao.autorizacao_orientador')
                if status_id_atual:
                    redirect_url += f"?status_id={status_id_atual}"
                return redirect(redirect_url)

            try:
                autorizacao_id = int(autorizacao_id) if autorizacao_id else None
                novo_status_id = int(novo_status_id)
            except (ValueError, TypeError):
                flash("IDs inválidos.", "error")
                cursor.close()
                conn.close()
                return redirect(url_for('autorizacao.autorizacao_orientador'))

            # Etapa desativada em Configurações › Fluxo não recebe guias.
            from app.utils import fluxo as _fluxo
            _nome_inativo = _fluxo.status_inativo(cursor, novo_status_id)
            if _nome_inativo:
                flash(_fluxo.msg_inativo(_nome_inativo), "error")
                cursor.close()
                conn.close()
                return redirect(request.referrer or request.url)

            try:
                usuario_id = session.get("UsuarioID") or session.get("usuario_id") or (session.get("user") or {}).get("UsuarioID")
                usuario_nome = session.get("UsuarioNome") or (session.get("user") or {}).get("Nome") or "Usuário Desconhecido"
                if usuario_id:
                    cursor.execute("SET @usuario_id = %s", (usuario_id,))

                autorizacao = None
                if autorizacao_id:
                    cursor.execute("SELECT * FROM autorizacao WHERE AutorizacaoID = %s", (autorizacao_id,))
                    autorizacao = cursor.fetchone()
                if not autorizacao and solicitacao_id_from_form:
                    cursor.execute("SELECT * FROM autorizacao WHERE SolicitacaoID = %s", (solicitacao_id_from_form,))
                    autorizacao = cursor.fetchone()
                    if autorizacao:
                        autorizacao_id = autorizacao["AutorizacaoID"]

                if not autorizacao:
                    flash("Autorização não encontrada!", "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao_orientador')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)

                solicitacao_id = autorizacao["SolicitacaoID"]

                # Valida convênio obrigatório antes de alterar etapa
                cursor.execute("SELECT ConvenioCod, ConvenioNome FROM solicitacoes WHERE SolicitacaoID = %s", (solicitacao_id,))
                sol = cursor.fetchone()
                if not sol or not sol.get("ConvenioCod") or sol.get("ConvenioCod") == 0:
                    flash("Obrigatório informar o convênio na solicitação antes de enviar o paciente para qualquer etapa. Use Editar para incluir o convênio.", "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao_orientador')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)

                # Cirurgia Agendada só pelo "Agendar cirurgia" (cirurgia.agendar_cirurgia),
                # que cria o aviso no MV. Mover à mão deixava a guia "agendada" sem
                # aviso, e o acompanhamento do MV nunca a levaria a Realizada.
                if int(novo_status_id) == 14:
                    flash("Para Cirurgia Agendada use o botão Agendar cirurgia: ele cria o aviso no MV.", "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao_orientador')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)

                # Sem CID a guia não entra no fluxo de autorização.
                from app.utils import cid_tuss
                if cid_tuss.travada(cursor, solicitacao_id, novo_status_id):
                    flash(cid_tuss.MSG, "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao_orientador')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)

                # Nº do pedido / da autorização: o modal "Enviar para" manda os
                # dois campos; grava antes de conferir a exigência da etapa.
                from app.utils import operadora
                if "NumeroPedido" in request.form or "NumeroAutorizacao" in request.form:
                    _atual = operadora.dados(cursor, [solicitacao_id]).get(solicitacao_id) or {}
                    mudou_op = operadora.salvar(
                        cursor, solicitacao_id,
                        request.form.get("NumeroPedido", _atual.get("NumeroPedido")),
                        request.form.get("NumeroAutorizacao", _atual.get("NumeroAutorizacao")),
                        usuario_nome)
                    conn.commit()
                    if mudou_op:
                        try:
                            auditar_acao(modulo="Autorizacao", acao="NUMEROS_OPERADORA",
                                         descricao=f"Números da operadora atualizados por {usuario_nome} "
                                                   f"ao enviar para outra etapa: " + ", ".join(mudou_op.keys()) + ".",
                                         solicitacao_id=solicitacao_id, campos=mudou_op, origem="SGC")
                        except Exception as e:
                            print(f"[AUTORIZACAO] auditoria números operadora: {e}")
                msg_op = operadora.checar(cursor, solicitacao_id, novo_status_id)
                if not msg_op:
                    msg_op = _msg_falta_motivo(novo_status_id)
                if msg_op:
                    flash(msg_op, "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao_orientador')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)

                status_atual_nome = None
                cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (autorizacao["StatusID"],))
                row = cursor.fetchone()
                if row:
                    status_atual_nome = row["StatusNome"]
                status_atual_nome = status_atual_nome or f"Status {autorizacao['StatusID']}"

                cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (novo_status_id,))
                row = cursor.fetchone()
                status_novo_nome = row["StatusNome"] if row else f"Status {novo_status_id}"

                cursor.execute("""
                    SELECT COALESCE(MAX(Posicao), 0) + 1 AS NovaPosicao
                    FROM autorizacaostatushistorico WHERE SolicitacaoID = %s
                """, (solicitacao_id,))
                nova_posicao = cursor.fetchone()["NovaPosicao"]
                comentario = f"Status alterado de '{status_atual_nome}' para '{status_novo_nome}'"

                cursor.execute("""
                    INSERT INTO autorizacaostatushistorico
                    (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                    VALUES (%s, %s, %s, NOW(), %s)
                """, (solicitacao_id, novo_status_id, comentario, nova_posicao))
                status_historico_id = cursor.lastrowid

                cursor.execute("""
                    UPDATE autorizacao
                    SET StatusHistoricoID = %s, StatusID = %s, DataRegistro = NOW(), Comentario = %s
                    WHERE AutorizacaoID = %s
                """, (status_historico_id, novo_status_id, comentario, autorizacao_id))

                auditar_acao(
                    modulo="Autorizacao Orientador",
                    acao="ALTERAR_STATUS",
                    descricao=f"Status alterado de '{status_atual_nome}' para '{status_novo_nome}' por {usuario_nome}",
                    solicitacao_id=solicitacao_id,
                    autorizacao_id=autorizacao_id,
                    campos={"Status": [status_atual_nome, status_novo_nome], "Usuário": ["", usuario_nome]},
                    origem="SGC"
                )

                conn.commit()
                flash(f"Status alterado para {status_novo_nome} com sucesso!", "success")
                _STATUS_COUNTS_CACHE.clear()

            except Exception as e:
                conn.rollback()
                print(f"[AUTORIZACAO_ORIENTADOR] Erro ao atualizar status: {e}")
                import traceback
                traceback.print_exc()
                flash(f"Erro ao atualizar status: {str(e)}", "error")
            finally:
                # Os desvios acima (convênio, CID, nº da operadora…) já fecham e
                # retornam; fechar de novo devolvia a conexão duas vezes ao pool
                # ("queue is full") e a tela respondia erro 500 no lugar do aviso.
                for _obj in (cursor, conn):
                    try:
                        _obj.close()
                    except Exception:
                        pass

            redirect_url = url_for('autorizacao.autorizacao_orientador')
            redirect_url += f"?status_id={novo_status_id}"
            return redirect(redirect_url)

        # ======================================================
        # 🔹 GET → lista e busca
        # ======================================================
        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            flash("Usuário sem marcas associadas.", "error")
            return redirect(url_for('auth.logout'))

        usuario_id = (
            session.get("UsuarioID")
            or session.get("usuario_id")
            or (session.get("user") or {}).get("UsuarioID")
        )

        # 🔍 termo vindo do modal
        termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca = _extrair_filtros_request()
        solicitacao_id = (request.args.get("solicitacao_id") or "").strip()
        status_id = request.args.get("status_id")
        page = max(int(request.args.get("page", 1) or 1), 1)
        # Aumenta per_page padrão para reduzir número de requisições e melhorar performance
        per_page = min(max(int(request.args.get("per_page", 20) or 20), 20), 200)
        offset = (page - 1) * per_page
        is_partial = request.args.get("partial") == "1"

        # ======================================================
        # 🔹 Buscar lista de status (ANTES DO render_template)
        # ======================================================
        perfil_id = session.get("perfil_id") or session.get("PerfilID") or (session.get("user") or {}).get("PerfilID")
        status_list = get_status_etapas_menu(cursor, "autorizacao_orientador", perfil_id) or get_status_etapas_tela(cursor, "autorizacao_orientador")

        # ======================================================
        # 🌟 PAGINAÇÃO + QUERY BASE
        # ======================================================
        # Filtro: apenas marcas não-SUS, excluindo convênios SUS (129,130,131,132)
        marcas_sem_sus = [m for m in marcas_permitidas if m.upper() != 'SUS']
        if marcas_sem_sus:
            placeholders = ','.join(['%s'] * len(marcas_sem_sus))
            base_where = f"WHERE s.Marca IN ({placeholders}) AND s.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('s')}"
            base_params = [*marcas_sem_sus]
            print(f"[AUTORIZACAO_ORIENTADOR] Marcas (sem SUS): {marcas_sem_sus}")
        else:
            base_where = f"WHERE s.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('s')} AND 1=0"
            base_params = []
            print(f"[AUTORIZACAO_ORIENTADOR] Usuário sem marcas não-SUS - nenhum resultado")
        # Quimio ocular só na tela dela (Tratamento Quimio Ocular), como em
        # Solicitações: aqui cada aplicação virava mais um card em Documentação.
        trecho_quimio, params_quimio = _fora_quimio(cursor, "s")
        base_where += trecho_quimio
        base_params.extend(params_quimio)
        trecho_ori, params_ori = _filtro_orientador("s")
        base_where += trecho_ori
        base_params.extend(params_ori)
        # Modo médico/secretária: só as guias do(s) médico(s) do vínculo.
        trecho_med, params_med, _ = _filtro_modo_medico("s")
        base_where += trecho_med
        base_params.extend(params_med)
        if termo_busca:
            _sql_busca, _params_busca = _filtro_busca(termo_busca, "s", "s")
            base_where += _sql_busca
            base_params.extend(_params_busca)

        def adicionar_filtro_in(campo, valores):
            nonlocal base_where, base_params
            if not valores:
                return
            placeholders_local = ",".join(["%s"] * len(valores))
            base_where += f" AND {campo} IN ({placeholders_local})"
            base_params.extend(valores)

        adicionar_filtro_in("s.MedicoNome", filtros_medico)
        adicionar_filtro_in("s.ConvenioNome", filtros_convenio)
        adicionar_filtro_in("s.EmpresaNome", filtros_empresa)
        adicionar_filtro_in("s.Marca", filtros_marca)
        
        if solicitacao_id:
            base_where += " AND s.SolicitacaoID = %s"
            base_params.append(solicitacao_id)
        print(f"[AUTORIZACAO_ORIENTADOR] WHERE clause: {base_where[:200]}... | Params: {len(base_params)} parâmetros")
        print(f"[AUTORIZACAO_ORIENTADOR] ========== QUERY COMPLETA WHERE ==========")
        print(f"[AUTORIZACAO_ORIENTADOR] WHERE clause: {base_where}")
        print(f"[AUTORIZACAO_ORIENTADOR] Params: {base_params}")
        print(f"[AUTORIZACAO_ORIENTADOR] ==========================================")

        # Contadores por status (para abas)
        usar_cache = not solicitacao_id
        cache_key = _status_counts_cache_key(
            marcas_permitidas, termo_busca,
            filtros_medico, filtros_convenio, filtros_empresa, filtros_marca
        )
        status_counts = _get_status_counts_cached(cache_key) if usar_cache else None
        if status_counts is None:
            try:
                query_contadores = f"""
                    SELECT h_atual.StatusID AS StatusID, COUNT(DISTINCT s.SolicitacaoID) AS total
                    FROM solicitacoes s
                    JOIN (
                        SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                        FROM autorizacaostatushistorico
                        GROUP BY SolicitacaoID
                    ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                    JOIN autorizacaostatushistorico h_atual 
                        ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                    LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                    {base_where}
                    GROUP BY h_atual.StatusID
                """
                print(f"[AUTORIZACAO] Executando query de contadores: {query_contadores[:200]}...")
                print(f"[AUTORIZACAO] Params contadores: {base_params}")
                cursor.execute(query_contadores, base_params)
                status_counts = {row["StatusID"]: row["total"] for row in cursor.fetchall()}
                print(f"[AUTORIZACAO] Contadores obtidos: {status_counts}")
                if usar_cache:
                    _set_status_counts_cache(cache_key, status_counts)
            except Exception as e:
                print(f"[AUTORIZACAO] ERRO na query de contadores: {e}")
                import traceback
                traceback.print_exc()
                status_counts = {}

        status_id_final = None
        if status_id is not None:
            try:
                status_id_final = int(status_id)
            except ValueError:
                status_id_final = None
        if status_id_final is None:
            status_id_final = status_list[0]["StatusID"] if status_list else None
        if solicitacao_id:
            status_id_final = None

        # Total de solicitações (para paginação/infinite)
        base_where_status = base_where
        base_params_status = [*base_params]
        if status_id_final is not None:
            base_where_status += " AND h_atual.StatusID = %s"
            base_params_status.append(status_id_final)
        base_where_status += _filtro_faixa()

        filtros_disponiveis = _buscar_filtros_distintos(
            cursor, base_where_status, base_params_status, marcas_permitidas
        )

        # CORREÇÃO: Usa solicitacoes como base, não autorizacao, para não perder registros
        try:
            query_total = f"""
                SELECT COUNT(DISTINCT s.SolicitacaoID) AS total
                FROM solicitacoes s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
            """
            print(f"[AUTORIZACAO_ORIENTADOR] Executando query de total: {query_total[:200]}...")
            print(f"[AUTORIZACAO_ORIENTADOR] Params total: {base_params_status}")
            cursor.execute(query_total, base_params_status)
            total_registros = (cursor.fetchone() or {}).get("total", 0) or 0
            total_paginas = max((total_registros + per_page - 1) // per_page, 1)
            print(f"[AUTORIZACAO_ORIENTADOR] Total registros: {total_registros} | Total páginas: {total_paginas}")
        except Exception as e:
            print(f"[AUTORIZACAO_ORIENTADOR] ERRO na query de total: {e}")
            import traceback
            traceback.print_exc()
            total_registros = 0
            total_paginas = 1
        
        # Debug: log de paginação
        if status_id_final:
            print(f"[AUTORIZACAO_ORIENTADOR] Status {status_id_final} | Total registros: {total_registros} | Per page: {per_page} | Total páginas: {total_paginas} | Página atual: {page} | Offset: {offset}")

        # IDs paginados
        try:
            query_ids_orientador = f"""
                SELECT DISTINCT s.SolicitacaoID
                FROM solicitacoes s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
                ORDER BY COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) ASC, s.SolicitacaoID ASC
                LIMIT %s OFFSET %s
            """
            print(f"[AUTORIZACAO_ORIENTADOR] Executando query de IDs: {query_ids_orientador[:200]}...")
            print(f"[AUTORIZACAO_ORIENTADOR] Params IDs: {base_params_status + [per_page, offset]}")
            cursor.execute(query_ids_orientador, [*base_params_status, per_page, offset])
            ids = [r["SolicitacaoID"] for r in cursor.fetchall()]
            print(f"[AUTORIZACAO_ORIENTADOR] IDs retornados: {len(ids)} IDs (primeiros 5: {ids[:5] if ids else 'nenhum'})")
        except Exception as e:
            print(f"[AUTORIZACAO_ORIENTADOR] ERRO na query de IDs: {e}")
            import traceback
            traceback.print_exc()
            ids = []

        rows = []
        if ids:
            ids_placeholders = ",".join(["%s"] * len(ids))
            # Ajusta detail_where para usar s.SolicitacaoID em vez de a.SolicitacaoID
            detail_where_ajustado = base_where_status.replace("p.Marca", "s.Marca").replace("p.", "s.").replace("a.SolicitacaoID", "s.SolicitacaoID")
            detail_where = f"{detail_where_ajustado} AND s.SolicitacaoID IN ({ids_placeholders})"
            query = f"""
                SELECT 
                    COALESCE(a.AutorizacaoID, NULL) AS AutorizacaoID, s.SolicitacaoID, h_atual.StatusID AS StatusID, sa.StatusNome,
                    s.PacienteID, s.PacienteNome, s.PacienteTelefone,
                    s.MedicoNome, s.ConvenioCod, s.ConvenioNome, s.EmpresaNome, s.Marca,
                    s.SolicitacaoProcedID, s.ProcedimentoNome, s.Lateralidade,
                    s.DataCirurgia,
                    s.CIR_HoraIni,
                    s.CIR_HoraFim,

                    L.LembreteID,
                    L.DataHora AS LembreteDataHora,
                    L.Mensagem AS LembreteMensagem,

                    h_atual.StatusHistoricoID,
                    h_atual.DataRegistro AS DataStatusAtual,
                    COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) AS DuracaoAtualSegundos,
                    COALESCE(a.Comentario, '') AS Comentario,

                    COALESCE(c.comentarios_count, 0) AS ComentariosCount,
                    TIMESTAMPDIFF(SECOND, h_primeiro.DataRegistro, NOW()) AS TempoTotalSegundos

                FROM solicitacoes s
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID

                LEFT JOIN (
                    SELECT 
                        LembreteID,
                        UsuarioID,
                        SolicitacaoID,
                        DataHora,
                        Mensagem
                    FROM lembretes_autorizacao
                    WHERE Concluido = 0
                ) L ON L.SolicitacaoID = s.SolicitacaoID AND L.UsuarioID = %s

                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID

                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                JOIN statusautorizacao sa ON sa.StatusID = h_atual.StatusID

                JOIN (
                    SELECT SolicitacaoID, MIN(DataRegistro) AS DataRegistro
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS h_primeiro ON h_primeiro.SolicitacaoID = s.SolicitacaoID

                LEFT JOIN (
                    SELECT StatusHistoricoID, COUNT(*) AS comentarios_count
                    FROM statuscomentario
                    GROUP BY StatusHistoricoID
                ) c ON c.StatusHistoricoID = h_atual.StatusHistoricoID

                {detail_where}
                ORDER BY DuracaoAtualSegundos ASC, s.SolicitacaoID ASC
            """
            params = [usuario_id, *base_params_status, *ids]
            cursor.execute(query, params)
            rows = cursor.fetchall()

        # Função para formatar HHMM → HH:MM
        def format_hhmm(v):
            if not v or len(v) != 4:
                return "-"
            return f"{v[:2]}:{v[2:]}"

        # ======================================================
        # 🔹 Montar cards (AGORA SIM SEM ERROS)
        # ======================================================
        autorizacoes = {}

        for r in rows:
            key = r["SolicitacaoID"]

            duracao_atual = formatar_segundos(r["DuracaoAtualSegundos"])
            tempo_total = formatar_segundos(r["TempoTotalSegundos"])
            procedimento = r["ProcedimentoNome"]

            if key not in autorizacoes:
                autorizacoes[key] = {
                    "AutorizacaoID": r["AutorizacaoID"],
                    "SolicitacaoID": r["SolicitacaoID"],
                    "StatusHistoricoID": r["StatusHistoricoID"],
                    "StatusID": r["StatusID"],
                    "StatusNome": r["StatusNome"],
                    "PacienteID": r["PacienteID"],
                    "PacienteNome": r["PacienteNome"],
                    "PacienteTelefone": r["PacienteTelefone"],
                    "MedicoNome": r["MedicoNome"],
                    "ConvenioCod": r.get("ConvenioCod"),
                    "ConvenioNome": r["ConvenioNome"],
                    "EmpresaNome": r["EmpresaNome"],
                    "Marca": r["Marca"],
                    "Procedimentos": [procedimento] if procedimento else [],
                    "_ProcIDs": ({r["SolicitacaoProcedID"]}
                                 if procedimento and r.get("SolicitacaoProcedID") is not None
                                 else set()),
                    "Comentario": r["Comentario"],
                    "Lateralidade": r["Lateralidade"],
                    "DataRegistro": r["DataStatusAtual"].strftime('%d/%m/%Y %H:%M'),
                    "DataCirurgia": (
                        r["DataCirurgia"].strftime('%d/%m/%Y')
                        if r["DataCirurgia"] else "-"
                    ),
                    "HoraInicio": format_hhmm(r["CIR_HoraIni"]),
                    "HoraFim": format_hhmm(r["CIR_HoraFim"]),

                    "ComentariosCount": r["ComentariosCount"],
                    "DuracaoAtual": duracao_atual,
                    "DuracaoAtualSegundos": r["DuracaoAtualSegundos"] or 0,
                    "TempoTotal": tempo_total,
                    "LembreteID": r["LembreteID"],
                    "LembreteDataHora": r["LembreteDataHora"],
                    "LembreteMensagem": r["LembreteMensagem"]
                }
            else:
                # Guarda por SolicitacaoProcedID, não pelo nome. Uma guia pode
                # ter o MESMO procedimento duas vezes (facectomia nos dois
                # olhos) e a comparação por nome descartava o segundo — o card
                # dizia "2 procedimentos" e listava um. O id também protege dos
                # LEFT JOIN (lembrete, comentário) que repetem a linha.
                proc_id = r.get("SolicitacaoProcedID")
                vistos = autorizacoes[key].setdefault("_ProcIDs", set())
                if procedimento and (proc_id is None or proc_id not in vistos):
                    if proc_id is not None:
                        vistos.add(proc_id)
                    autorizacoes[key]["Procedimentos"].append(procedimento)

        cursor.close()
        conn.close()

        cards = list(autorizacoes.values())
        cards.sort(key=lambda a: (int(a.get("DuracaoAtualSegundos") or 0), str(a.get("SolicitacaoID") or "")))
        if is_partial:
            # Debug: log do que está sendo retornado
            print(f"[AUTORIZACAO_ORIENTADOR] Retornando página {page}/{total_paginas} | Cards nesta página: {len(cards)} | Total registros: {total_registros}")
            return jsonify({
                "html": render_template("partials/autorizacao_orientador_cards.html", autorizacoes=cards, mostrar_requisicao=True),
                "page": page,
                "total_pages": total_paginas,
                "total_registros": total_registros,
                "cards_na_pagina": len(cards),
                "filters": filtros_disponiveis
            })

        # ---- padrão SGA (handoff_autorizacao) --------------------------
        urgent_hours = _limite_urgencia_aut()
        total_urgentes, total_exigencia = _preparar_cards_sga(cards, urgent_hours)
        view = _view_escolhida()

        proxima_url = None
        if page < total_paginas:
            proxima_url = url_for("autorizacao.autorizacao_orientador", status_id=status_id_final,
                                  medico=filtros_medico or None, convenio=filtros_convenio or None,
                                  empresa=filtros_empresa or None, marca=filtros_marca or None,
                                  view=view, page=page + 1, busca=termo_busca or None,
                                  orientador=(request.args.getlist("orientador") or None),
                                  faixa=(request.args.get("faixa") or None))

        contexto = dict(
            autorizacoes=cards,
            status_list=status_list,
            status_counts=status_counts,
            medicos=filtros_disponiveis["medicos"],
            convenios=filtros_disponiveis["convenios"],
            empresas=filtros_disponiveis["empresas"],
            marcas=filtros_disponiveis["marcas"],
            status_id=status_id_final,
            titulo="Autorização Orientador",
            active_menu="autorizacao_orient",
            rota_atual="autorizacao.autorizacao_orientador",
            rota_contadores="autorizacao.autorizacao_orientador_contadores",
            view=view,
            busca=termo_busca or "",
            total_registros=total_registros,
            total_urgentes=total_urgentes,
            total_exigencia=total_exigencia,
            urgent_hours=int(urgent_hours),
            proxima_url=proxima_url,
            orientadores=_orientadores_filtro(),
            orientador_sel=[v.strip() for v in request.args.getlist("orientador") if v.strip()],
        )

        if request.headers.get("X-Partial") == "1":
            parcial = make_response(render_template("autorizacao/_lista.html", **contexto))
            parcial.headers["X-Next-Url"] = proxima_url or ""
            return parcial

        resposta = make_response(render_template("autorizacao/index.html", **contexto))
        if request.args.get("view") in ("cards", "table"):
            resposta.set_cookie("sga_view", view, max_age=60 * 60 * 24 * 365, samesite="Lax")
        return resposta

    except Exception as e:
        print("\n[ERRO] ERRO CRÍTICO EM /autorizacao_orientador:", e, "\n")
        return "Erro interno no servidor", 500


@bp.route("/autorizacao_orientador/contadores", methods=["GET"])
@login_required
@perfil_required("AutorizacaoOrientador")
@menu_required("autorizacao_orientador")
def autorizacao_orientador_contadores():
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)

        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            return jsonify({"status_counts": {}})

        termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca = _extrair_filtros_request()

        # Filtro: apenas marcas não-SUS, excluindo convênios SUS
        marcas_sem_sus = [m for m in marcas_permitidas if m.upper() != 'SUS']
        if marcas_sem_sus:
            placeholders = ','.join(['%s'] * len(marcas_sem_sus))
            base_where = f"WHERE p.Marca IN ({placeholders}) AND p.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('p')}"
            base_params = [*marcas_sem_sus]
        else:
            base_where = f"WHERE p.ConvenioCod NOT IN (129, 130, 131, 132){filtro_convenios('p')} AND 1=0"
            base_params = []
        # Quimio ocular só na tela dela (Tratamento Quimio Ocular), como em
        # Solicitações: aqui cada aplicação virava mais um card em Documentação.
        trecho_quimio, params_quimio = _fora_quimio(cursor, "p")
        base_where += trecho_quimio
        base_params.extend(params_quimio)
        trecho_ori, params_ori = _filtro_orientador("p")
        base_where += trecho_ori
        base_params.extend(params_ori)
        # Modo médico/secretária: só as guias do(s) médico(s) do vínculo.
        trecho_med, params_med, _ = _filtro_modo_medico("p")
        base_where += trecho_med
        base_params.extend(params_med)

        if termo_busca:
            _sql_busca, _params_busca = _filtro_busca(termo_busca, "p", "a")
            base_where += _sql_busca
            base_params.extend(_params_busca)

        def adicionar_filtro_in(campo, valores):
            nonlocal base_where, base_params
            if not valores:
                return
            placeholders_local = ",".join(["%s"] * len(valores))
            base_where += f" AND {campo} IN ({placeholders_local})"
            base_params.extend(valores)

        adicionar_filtro_in("p.MedicoNome", filtros_medico)
        adicionar_filtro_in("p.ConvenioNome", filtros_convenio)
        adicionar_filtro_in("p.EmpresaNome", filtros_empresa)
        adicionar_filtro_in("p.Marca", filtros_marca)

        cache_key = _status_counts_cache_key(
            marcas_permitidas, termo_busca,
            filtros_medico, filtros_convenio, filtros_empresa, filtros_marca
        )
        status_counts = _get_status_counts_cached(cache_key)
        if status_counts is None:
            cursor.execute(f"""
                SELECT h_atual.StatusID AS StatusID, COUNT(DISTINCT a.SolicitacaoID) AS total
                FROM autorizacao a
                LEFT JOIN solicitacoes p ON a.SolicitacaoID = p.SolicitacaoID
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = a.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                {base_where}
                GROUP BY h_atual.StatusID
            """, base_params)
            status_counts = {row["StatusID"]: row["total"] for row in cursor.fetchall()}
            _set_status_counts_cache(cache_key, status_counts)

        cursor.close()
        conn.close()
        return jsonify({"status_counts": status_counts})
    except Exception as e:
        print("\n[ERRO] ERRO CRÍTICO EM /autorizacao_orientador/contadores:", e, "\n")
        return jsonify({"status_counts": {}}), 500


# -------------------------
# Autorização SUS Orientador - Baseado em autorizacao_orientador mas com status SUS
# -------------------------
@bp.route('/autorizacao_sus_orientador', methods=['GET', 'POST'])
@login_required
@menu_required("autorizacao_sus_orientador")
def autorizacao_sus_orientador():
    """Página baseada em autorizacao_orientador mas com status SUS"""
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)

        # POST → Atualizar status da autorização SUS Orientador
        if request.method == 'POST':
            print(f"[AUTORIZACAO_SUS_ORIENTADOR] ========== POST RECEBIDO ==========")
            print(f"[AUTORIZACAO_SUS_ORIENTADOR] Form data completo: {dict(request.form)}")
            print(f"[AUTORIZACAO_SUS_ORIENTADOR] Args: {dict(request.args)}")
            
            autorizacao_id = request.form.get('AutorizacaoID', '').strip()
            solicitacao_id_from_form = request.form.get('SolicitacaoID', '').strip()
            novo_status_id = request.form.get('StatusID')
            status_id_atual = request.form.get('status_id_atual') or request.args.get('status_id')
            
            print(f"[AUTORIZACAO_SUS_ORIENTADOR] AutorizacaoID: {autorizacao_id}, SolicitacaoID: {solicitacao_id_from_form}, StatusID: {novo_status_id}, status_id_atual: {status_id_atual}")
            
            # Validação: precisa ter pelo menos SolicitacaoID ou AutorizacaoID
            if not novo_status_id:
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] ❌ ERRO: StatusID não fornecido!")
                flash("Status não informado!", "error")
                cursor.close()
                conn.close()
                redirect_url = url_for('autorizacao.autorizacao_sus_orientador')
                if status_id_atual:
                    redirect_url += f"?status_id={status_id_atual}"
                return redirect(redirect_url)
            
            if not autorizacao_id and not solicitacao_id_from_form:
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] ❌ ERRO: Nem AutorizacaoID nem SolicitacaoID fornecidos!")
                flash("Autorização ou Solicitação não identificada!", "error")
                cursor.close()
                conn.close()
                redirect_url = url_for('autorizacao.autorizacao_sus_orientador')
                if status_id_atual:
                    redirect_url += f"?status_id={status_id_atual}"
                return redirect(redirect_url)
            
            try:
                # Converte para int apenas se não estiver vazio
                autorizacao_id = int(autorizacao_id) if autorizacao_id else None
                novo_status_id = int(novo_status_id)
            except (ValueError, TypeError) as e:
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] ERRO ao converter IDs: {e}")
                flash(f"Erro: IDs inválidos", "error")
                cursor.close()
                conn.close()
                redirect_url = url_for('autorizacao.autorizacao_sus_orientador')
                if status_id_atual:
                    redirect_url += f"?status_id={status_id_atual}"
                return redirect(redirect_url)

            # Etapa desativada em Configurações › Fluxo não recebe guias.
            from app.utils import fluxo as _fluxo
            _nome_inativo = _fluxo.status_inativo(cursor, novo_status_id)
            if _nome_inativo:
                flash(_fluxo.msg_inativo(_nome_inativo), "error")
                cursor.close()
                conn.close()
                return redirect(request.referrer or request.url)

            try:
                usuario_id = (
                    session.get("UsuarioID")
                    or session.get("usuario_id")
                    or (session.get("user") or {}).get("UsuarioID")
                )
                
                if usuario_id:
                    cursor.execute("SET @usuario_id = %s", (usuario_id,))
                
                # Busca autorização e status atual
                # IMPORTANTE: Se AutorizacaoID estiver vazio, tenta buscar pela SolicitaçãoID
                autorizacao = None
                
                if autorizacao_id:
                    cursor.execute("""
                        SELECT a.SolicitacaoID, a.StatusID, sa.StatusNome, a.AutorizacaoID
                        FROM autorizacao a
                        LEFT JOIN statusautorizacao sa ON sa.StatusID = a.StatusID
                        WHERE a.AutorizacaoID = %s
                    """, (autorizacao_id,))
                    autorizacao = cursor.fetchone()
                
                # Se não encontrou pela AutorizacaoID e tem SolicitaçãoID, busca pela SolicitaçãoID
                if not autorizacao and solicitacao_id_from_form:
                    print(f"[AUTORIZACAO_SUS_ORIENTADOR] Autorização não encontrada pelo ID, buscando pela SolicitaçãoID: {solicitacao_id_from_form}")
                    cursor.execute("""
                        SELECT a.SolicitacaoID, a.StatusID, sa.StatusNome, a.AutorizacaoID
                        FROM autorizacao a
                        LEFT JOIN statusautorizacao sa ON sa.StatusID = a.StatusID
                        WHERE a.SolicitacaoID = %s
                    """, (solicitacao_id_from_form,))
                    autorizacao = cursor.fetchone()
                    if autorizacao:
                        autorizacao_id = autorizacao["AutorizacaoID"]
                        print(f"[AUTORIZACAO_SUS_ORIENTADOR] ✅ Autorização encontrada pela SolicitaçãoID: AutorizacaoID={autorizacao_id}")
                
                # Se ainda não encontrou, usa a SolicitaçãoID diretamente (criará novo registro)
                if not autorizacao and solicitacao_id_from_form:
                    print(f"[AUTORIZACAO_SUS_ORIENTADOR] ⚠️ Autorização não existe, será criada para SolicitacaoID: {solicitacao_id_from_form}")
                    # Busca status atual do histórico
                    cursor.execute("""
                        SELECT h.StatusID, sa.StatusNome
                        FROM autorizacaostatushistorico h
                        LEFT JOIN statusautorizacao sa ON sa.StatusID = h.StatusID
                        WHERE h.SolicitacaoID = %s
                        ORDER BY h.StatusHistoricoID DESC
                        LIMIT 1
                    """, (solicitacao_id_from_form,))
                    historico_row = cursor.fetchone()
                    if historico_row:
                        status_atual_nome = historico_row["StatusNome"] or f"Status {historico_row['StatusID']}"
                    else:
                        status_atual_nome = "Status inicial"
                    solicitacao_id = solicitacao_id_from_form
                elif autorizacao:
                    solicitacao_id = autorizacao["SolicitacaoID"]
                    status_atual_nome = autorizacao["StatusNome"] or f"Status {autorizacao['StatusID']}"
                    
                    # Se não tinha AutorizacaoID antes, usa o encontrado agora
                    if not autorizacao_id and autorizacao.get("AutorizacaoID"):
                        autorizacao_id = autorizacao["AutorizacaoID"]
                        print(f"[AUTORIZACAO_SUS_ORIENTADOR] ✅ AutorizacaoID obtido da busca: {autorizacao_id}")
                else:
                    print(f"[AUTORIZACAO_SUS_ORIENTADOR] ❌ Autorização não encontrada! AutorizacaoID: {autorizacao_id}, SolicitacaoID: {solicitacao_id_from_form}")
                    flash("Autorização não encontrada!", "error")
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao_sus_orientador')
                    if status_id_atual:
                        redirect_url += f"?status_id={status_id_atual}"
                    return redirect(redirect_url)
                
                # Busca nome do novo status
                cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (novo_status_id,))
                novo_nome_row = cursor.fetchone()
                status_novo_nome = novo_nome_row["StatusNome"] if novo_nome_row else f"Status {novo_status_id}"
                
                # Calcula nova posição
                cursor.execute("""
                    SELECT COALESCE(MAX(Posicao), 0) + 1 AS NovaPosicao
                    FROM autorizacaostatushistorico
                    WHERE SolicitacaoID = %s
                """, (solicitacao_id,))
                nova_posicao = cursor.fetchone()["NovaPosicao"]
                
                comentario = f"Status alterado de '{status_atual_nome}' para '{status_novo_nome}'"
                
                # Insere novo histórico
                cursor.execute("""
                    INSERT INTO autorizacaostatushistorico
                    (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                    VALUES (%s, %s, %s, NOW(), %s)
                """, (solicitacao_id, novo_status_id, comentario, nova_posicao))
                status_historico_id = cursor.lastrowid
                
                # Atualiza ou insere na tabela autorizacao (ex.: Solicitação → Documentação pode não ter registro ainda)
                cursor.execute("SELECT AutorizacaoID FROM autorizacao WHERE SolicitacaoID = %s", (solicitacao_id,))
                aut_row = cursor.fetchone()
                if aut_row:
                    cursor.execute("""
                        UPDATE autorizacao
                        SET StatusHistoricoID = %s,
                            StatusID = %s,
                            DataRegistro = NOW(),
                            Comentario = %s
                        WHERE SolicitacaoID = %s
                    """, (status_historico_id, novo_status_id, comentario, solicitacao_id))
                    autorizacao_id = aut_row["AutorizacaoID"]
                else:
                    cursor.execute("""
                        INSERT INTO autorizacao
                        (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                        VALUES (%s, %s, %s, NOW(), %s)
                    """, (solicitacao_id, status_historico_id, novo_status_id, comentario))
                    autorizacao_id = cursor.lastrowid
                    print(f"[AUTORIZACAO_SUS_ORIENTADOR] ✅ Registro criado na tabela autorizacao: AutorizacaoID={autorizacao_id}")
                
                # Auditoria
                usuario_nome = (
                    session.get("UsuarioNome")
                    or (session.get("user") or {}).get("Nome")
                    or "Usuário Desconhecido"
                )
                auditar_acao(
                    modulo="Autorizacao SUS Orientador",
                    acao="ALTERAR_STATUS",
                    descricao=f"Status alterado de '{status_atual_nome}' para '{status_novo_nome}' por {usuario_nome}",
                    solicitacao_id=solicitacao_id,
                    autorizacao_id=autorizacao_id,
                    campos={"Status": [status_atual_nome, status_novo_nome], "Usuário": ["", usuario_nome]},
                    origem="SGC"
                )
                
                conn.commit()
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] ✅ Status atualizado com sucesso!")
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] SolicitacaoID: {solicitacao_id}, StatusID: {novo_status_id}, StatusHistoricoID: {status_historico_id}")
                
                # Limpa o cache de contadores após mudança de status para forçar atualização
                # Limpa todos os caches relacionados a SUS para garantir contadores atualizados
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] 🗑️ Limpando cache de contadores após mudança de status...")
                _STATUS_COUNTS_CACHE.clear()
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] ✅ Cache limpo - contadores serão recalculados na próxima requisição")
                
                flash("Status atualizado com sucesso!", "success")
                
            except Exception as e:
                conn.rollback()
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] ❌ ERRO ao atualizar status: {e}")
                import traceback
                traceback.print_exc()
                flash(f"Erro ao atualizar status: {str(e)}", "error")
            finally:
                # Os desvios acima (convênio, CID, nº da operadora…) já fecham e
                # retornam; fechar de novo devolvia a conexão duas vezes ao pool
                # ("queue is full") e a tela respondia erro 500 no lugar do aviso.
                for _obj in (cursor, conn):
                    try:
                        _obj.close()
                    except Exception:
                        pass
            
            # Redireciona para o NOVO status (onde o card foi movido)
            redirect_url = url_for('autorizacao.autorizacao_sus_orientador')
            redirect_url += f"?status_id={novo_status_id}"
            print(f"[AUTORIZACAO_SUS_ORIENTADOR] ✅ Status alterado: {status_atual_nome} → {status_novo_nome}")
            print(f"[AUTORIZACAO_SUS_ORIENTADOR] Redirecionando para o NOVO status: {redirect_url}")
            return redirect(redirect_url)

        # GET → lista e busca
        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            flash("Usuário sem marcas associadas.", "error")
            return redirect(url_for('auth.logout'))

        # Verifica acesso SUS
        from app.utils.sus import usuario_tem_acesso_sus, usuario_tem_apenas_sus, usuario_tem_perfil_sus
        tem_perfil_sus = usuario_tem_perfil_sus()
        tem_acesso_sus = usuario_tem_acesso_sus()
        tem_apenas_sus = usuario_tem_apenas_sus()
        print(f"[AUTORIZACAO_SUS_ORIENTADOR] tem_perfil_sus: {tem_perfil_sus}, tem_acesso_sus: {tem_acesso_sus}, tem_apenas_sus: {tem_apenas_sus}")

        usuario_id = (
            session.get("UsuarioID")
            or session.get("usuario_id")
            or (session.get("user") or {}).get("UsuarioID")
        )

        termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca = _extrair_filtros_request()
        solicitacao_id = (request.args.get("solicitacao_id") or "").strip()
        status_id = request.args.get("status_id")
        page = max(int(request.args.get("page", 1) or 1), 1)
        per_page = min(max(int(request.args.get("per_page", 50) or 50), 20), 200)
        offset = (page - 1) * per_page
        is_partial = request.args.get("partial") == "1"

        # Status SUS - lista e ordem de menu_etapa ou status_etapas_tela (tela: autorizacao_sus_orientador)
        perfil_id = session.get("perfil_id") or session.get("PerfilID") or (session.get("user") or {}).get("PerfilID")
        status_list = get_status_etapas_menu(cursor, "autorizacao_sus_orientador", perfil_id) or get_status_etapas_tela(cursor, "autorizacao_sus_orientador")
        print(f"[AUTORIZACAO_SUS_ORIENTADOR] Status encontrados: {[s['StatusID'] for s in status_list]}")

        # Filtro APENAS SUS - filtra diretamente por ConvenioCod
        base_where = "WHERE s.ConvenioCod IN (%s, %s, %s, %s)"
        base_params = [129, 130, 131, 132]
        print(f"[AUTORIZACAO_SUS_ORIENTADOR] Filtro aplicado: APENAS ConvenioCod SUS (129,130,131,132)")

        if termo_busca:
            _sql_busca, _params_busca = _filtro_busca(termo_busca, "s", "s")
            base_where += _sql_busca
            base_params.extend(_params_busca)

        def adicionar_filtro_in(campo, valores):
            nonlocal base_where, base_params
            if not valores:
                return
            placeholders_local = ",".join(["%s"] * len(valores))
            base_where += f" AND {campo} IN ({placeholders_local})"
            base_params.extend(valores)

        adicionar_filtro_in("s.MedicoNome", filtros_medico)
        adicionar_filtro_in("s.ConvenioNome", filtros_convenio)
        adicionar_filtro_in("s.EmpresaNome", filtros_empresa)
        
        # Filtro de marca não aplica aqui pois já estamos filtrando apenas SUS
        if filtros_marca and 'SUS' not in filtros_marca:
            base_where += " AND 1=0"
            print(f"[AUTORIZACAO_SUS_ORIENTADOR] Filtro de marca não-SUS, bloqueando")

        if solicitacao_id:
            base_where += " AND s.SolicitacaoID = %s"
            base_params.append(solicitacao_id)

        # Contadores por status
        usar_cache = not solicitacao_id
        cache_key = _status_counts_cache_key(
            marcas_permitidas, termo_busca,
            filtros_medico, filtros_convenio, filtros_empresa, filtros_marca
        )
        status_counts = _get_status_counts_cached(cache_key) if usar_cache else None
        if status_counts is None:
            try:
                query_contadores = f"""
                    SELECT h_atual.StatusID AS StatusID, COUNT(DISTINCT s.SolicitacaoID) AS total
                    FROM solicitacoes s
                    JOIN (
                        SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                        FROM autorizacaostatushistorico
                        GROUP BY SolicitacaoID
                    ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                    JOIN autorizacaostatushistorico h_atual 
                        ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                    LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                    {base_where}
                    GROUP BY h_atual.StatusID
                """
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] Query contadores: {query_contadores}")
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] Params contadores: {base_params}")
                cursor.execute(query_contadores, base_params)
                resultados = cursor.fetchall()
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] Resultados brutos dos contadores: {resultados}")
                status_counts = {}
                for row in resultados:
                    status_id = row["StatusID"]
                    total = row["total"] or 0
                    status_counts[status_id] = total
                    print(f"[AUTORIZACAO_SUS_ORIENTADOR] Contador processado: StatusID={status_id}, total={total}")
                # Garante que todos os status SUS tenham entrada (mesmo que 0)
                status_ids_sus = [1, 4, 6, 9, 11, 12, 25, 26, 14, 16, 15]
                for status_id in status_ids_sus:
                    if status_id not in status_counts:
                        status_counts[status_id] = 0
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] Contadores finais: {status_counts}")
                if usar_cache:
                    _set_status_counts_cache(cache_key, status_counts)
            except Exception as e:
                print(f"[AUTORIZACAO_SUS_ORIENTADOR] ERRO na query de contadores: {e}")
                status_counts = {}

        status_id_final = None
        if status_id is not None:
            try:
                status_id_final = int(status_id)
            except ValueError:
                status_id_final = None
        if status_id_final is None:
            status_id_final = status_list[0]["StatusID"] if status_list else None
        if solicitacao_id:
            status_id_final = None

        # Total de solicitações
        base_where_status = base_where
        base_params_status = [*base_params]
        if status_id_final is not None:
            base_where_status += " AND h_atual.StatusID = %s"
            base_params_status.append(status_id_final)
        base_where_status += _filtro_faixa()

        filtros_disponiveis = _buscar_filtros_distintos(
            cursor, base_where_status, base_params_status, marcas_permitidas
        )

        # Query total
        try:
            query_total = f"""
                SELECT COUNT(DISTINCT s.SolicitacaoID) AS total
                FROM solicitacoes s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
            """
            cursor.execute(query_total, base_params_status)
            total_registros = (cursor.fetchone() or {}).get("total", 0) or 0
            total_paginas = max((total_registros + per_page - 1) // per_page, 1)
        except Exception as e:
            print(f"[AUTORIZACAO_SUS_ORIENTADOR] ERRO na query de total: {e}")
            total_registros = 0
            total_paginas = 1

        # IDs paginados
        try:
            query_ids = f"""
                SELECT DISTINCT s.SolicitacaoID
                FROM solicitacoes s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
                ORDER BY COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) ASC, s.SolicitacaoID ASC
                LIMIT %s OFFSET %s
            """
            cursor.execute(query_ids, [*base_params_status, per_page, offset])
            ids = [r["SolicitacaoID"] for r in cursor.fetchall()]
        except Exception as e:
            print(f"[AUTORIZACAO_SUS_ORIENTADOR] ERRO na query de IDs: {e}")
            ids = []

        rows = []
        if ids:
            ids_placeholders = ",".join(["%s"] * len(ids))
            detail_where = f"{base_where_status} AND s.SolicitacaoID IN ({ids_placeholders})"
            query = f"""
                SELECT 
                    COALESCE(a.AutorizacaoID, NULL) AS AutorizacaoID, s.SolicitacaoID, h_atual.StatusID AS StatusID, sa.StatusNome,
                    s.PacienteID, s.PacienteNome, s.PacienteTelefone,
                    s.MedicoNome, s.ConvenioCod, s.ConvenioNome, s.EmpresaNome, s.Marca,
                    s.SolicitacaoProcedID, s.ProcedimentoNome, s.Lateralidade,
                    s.DataCirurgia,
                    s.CIR_HoraIni,
                    s.CIR_HoraFim,
                    L.LembreteID,
                    L.DataHora AS LembreteDataHora,
                    L.Mensagem AS LembreteMensagem,
                    h_atual.StatusHistoricoID,
                    h_atual.DataRegistro AS DataStatusAtual,
                    COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) AS DuracaoAtualSegundos,
                    COALESCE(a.Comentario, '') AS Comentario,
                    COALESCE(c.comentarios_count, 0) AS ComentariosCount,
                    TIMESTAMPDIFF(SECOND, h_primeiro.DataRegistro, NOW()) AS TempoTotalSegundos
                FROM solicitacoes s
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                LEFT JOIN (
                    SELECT LembreteID, UsuarioID, SolicitacaoID, DataHora, Mensagem
                    FROM lembretes_autorizacao
                    WHERE Concluido = 0
                ) L ON L.SolicitacaoID = s.SolicitacaoID AND L.UsuarioID = %s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                JOIN statusautorizacao sa ON sa.StatusID = h_atual.StatusID
                JOIN (
                    SELECT SolicitacaoID, MIN(DataRegistro) AS DataRegistro
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS h_primeiro ON h_primeiro.SolicitacaoID = s.SolicitacaoID
                LEFT JOIN (
                    SELECT StatusHistoricoID, COUNT(*) AS comentarios_count
                    FROM statuscomentario
                    GROUP BY StatusHistoricoID
                ) c ON c.StatusHistoricoID = h_atual.StatusHistoricoID
                {detail_where}
                ORDER BY DuracaoAtualSegundos ASC, s.SolicitacaoID ASC
            """
            params = [usuario_id, *base_params_status, *ids]
            cursor.execute(query, params)
            rows = cursor.fetchall()

        def format_hhmm(v):
            if not v or len(v) != 4:
                return "-"
            return f"{v[:2]}:{v[2:]}"

        autorizacoes = {}
        for r in rows:
            key = r["SolicitacaoID"]
            duracao_atual = formatar_segundos(r["DuracaoAtualSegundos"])
            tempo_total = formatar_segundos(r["TempoTotalSegundos"])
            procedimento = r["ProcedimentoNome"]

            if key not in autorizacoes:
                autorizacoes[key] = {
                    "AutorizacaoID": r["AutorizacaoID"],
                    "SolicitacaoID": r["SolicitacaoID"],
                    "StatusHistoricoID": r["StatusHistoricoID"],
                    "StatusID": r["StatusID"],
                    "StatusNome": r["StatusNome"],
                    "PacienteID": r["PacienteID"],
                    "PacienteNome": r["PacienteNome"],
                    "PacienteTelefone": r["PacienteTelefone"],
                    "MedicoNome": r["MedicoNome"],
                    "ConvenioCod": r.get("ConvenioCod"),
                    "ConvenioNome": r["ConvenioNome"],
                    "EmpresaNome": r["EmpresaNome"],
                    "Marca": r["Marca"],
                    "Procedimentos": [procedimento] if procedimento else [],
                    "_ProcIDs": ({r["SolicitacaoProcedID"]}
                                 if procedimento and r.get("SolicitacaoProcedID") is not None
                                 else set()),
                    "Comentario": r["Comentario"],
                    "Lateralidade": r["Lateralidade"],
                    "DataRegistro": r["DataStatusAtual"].strftime('%d/%m/%Y %H:%M'),
                    "DataCirurgia": (
                        r["DataCirurgia"].strftime('%d/%m/%Y')
                        if r["DataCirurgia"] else "-"
                    ),
                    "HoraInicio": format_hhmm(r["CIR_HoraIni"]),
                    "HoraFim": format_hhmm(r["CIR_HoraFim"]),
                    "ComentariosCount": r["ComentariosCount"],
                    "DuracaoAtual": duracao_atual,
                    "DuracaoAtualSegundos": r["DuracaoAtualSegundos"] or 0,
                    "TempoTotal": tempo_total,
                    "LembreteID": r["LembreteID"],
                    "LembreteDataHora": r["LembreteDataHora"],
                    "LembreteMensagem": r["LembreteMensagem"]
                }
            else:
                # Guarda por SolicitacaoProcedID, não pelo nome. Uma guia pode
                # ter o MESMO procedimento duas vezes (facectomia nos dois
                # olhos) e a comparação por nome descartava o segundo — o card
                # dizia "2 procedimentos" e listava um. O id também protege dos
                # LEFT JOIN (lembrete, comentário) que repetem a linha.
                proc_id = r.get("SolicitacaoProcedID")
                vistos = autorizacoes[key].setdefault("_ProcIDs", set())
                if procedimento and (proc_id is None or proc_id not in vistos):
                    if proc_id is not None:
                        vistos.add(proc_id)
                    autorizacoes[key]["Procedimentos"].append(procedimento)

        cursor.close()
        conn.close()

        cards = list(autorizacoes.values())
        cards.sort(key=lambda a: (int(a.get("DuracaoAtualSegundos") or 0), str(a.get("SolicitacaoID") or "")))
        if is_partial:
            return jsonify({
                "html": render_template("partials/autorizacao_orientador_cards.html", autorizacoes=cards, mostrar_requisicao=False),
                "page": page,
                "total_pages": total_paginas,
                "total_registros": total_registros,
                "cards_na_pagina": len(cards),
                "filters": filtros_disponiveis
            })

        # ---- padrão SGA (handoff_autorizacao) --------------------------
        urgent_hours = _limite_urgencia_aut()
        total_urgentes, total_exigencia = _preparar_cards_sga(cards, urgent_hours)
        view = _view_escolhida()

        proxima_url = None
        if page < total_paginas:
            proxima_url = url_for("autorizacao.autorizacao_sus_orientador", status_id=status_id_final,
                                  medico=filtros_medico or None, convenio=filtros_convenio or None,
                                  empresa=filtros_empresa or None, marca=filtros_marca or None,
                                  view=view, page=page + 1, busca=termo_busca or None,
                                  orientador=(request.args.getlist("orientador") or None),
                                  faixa=(request.args.get("faixa") or None))

        contexto = dict(
            autorizacoes=cards,
            status_list=status_list,
            status_counts=status_counts,
            medicos=filtros_disponiveis["medicos"],
            convenios=filtros_disponiveis["convenios"],
            empresas=filtros_disponiveis["empresas"],
            marcas=filtros_disponiveis["marcas"],
            status_id=status_id_final,
            titulo="Autorização SUS Orientador",
            active_menu="autorizacao_sus",
            rota_atual="autorizacao.autorizacao_sus_orientador",
            rota_contadores="autorizacao.autorizacao_sus_orientador_contadores",
            view=view,
            busca=termo_busca or "",
            total_registros=total_registros,
            total_urgentes=total_urgentes,
            total_exigencia=total_exigencia,
            urgent_hours=int(urgent_hours),
            proxima_url=proxima_url,
            orientadores=_orientadores_filtro(),
            orientador_sel=[v.strip() for v in request.args.getlist("orientador") if v.strip()],
        )

        if request.headers.get("X-Partial") == "1":
            parcial = make_response(render_template("autorizacao/_lista.html", **contexto))
            parcial.headers["X-Next-Url"] = proxima_url or ""
            return parcial

        resposta = make_response(render_template("autorizacao/index.html", **contexto))
        if request.args.get("view") in ("cards", "table"):
            resposta.set_cookie("sga_view", view, max_age=60 * 60 * 24 * 365, samesite="Lax")
        return resposta

    except Exception as e:
        print(f"\n[ERRO] ERRO CRÍTICO EM /autorizacao_sus_orientador: {e}\n")
        import traceback
        traceback.print_exc()
        return "Erro interno no servidor", 500


@bp.route("/autorizacao_sus_orientador/contadores", methods=["GET"])
@login_required
@menu_required("autorizacao_sus_orientador")
def autorizacao_sus_orientador_contadores():
    """Endpoint para buscar contadores de status SUS Orientador"""
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)

        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            return jsonify({"status_counts": {}})

        termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca = _extrair_filtros_request()

        # Filtro APENAS SUS
        base_where = "WHERE s.ConvenioCod IN (%s, %s, %s, %s)"
        base_params = [129, 130, 131, 132]

        if termo_busca:
            _sql_busca, _params_busca = _filtro_busca(termo_busca, "s", "s")
            base_where += _sql_busca
            base_params.extend(_params_busca)

        def adicionar_filtro_in(campo, valores):
            nonlocal base_where, base_params
            if not valores:
                return
            placeholders_local = ",".join(["%s"] * len(valores))
            base_where += f" AND {campo} IN ({placeholders_local})"
            base_params.extend(valores)

        adicionar_filtro_in("s.MedicoNome", filtros_medico)
        adicionar_filtro_in("s.ConvenioNome", filtros_convenio)
        adicionar_filtro_in("s.EmpresaNome", filtros_empresa)
        
        if filtros_marca and 'SUS' not in filtros_marca:
            base_where += " AND 1=0"

        cache_key = _status_counts_cache_key(
            marcas_permitidas, termo_busca,
            filtros_medico, filtros_convenio, filtros_empresa, filtros_marca
        )
        # IMPORTANTE: Sempre busca do banco (ignora cache) para garantir dados atualizados após mudanças
        # O cache é limpo após mudanças de status, mas para garantir sempre busca direto no endpoint de contadores
        status_counts = None  # Força busca sempre, não usa cache
        
        query_contadores = f"""
            SELECT h_atual.StatusID AS StatusID, COUNT(DISTINCT s.SolicitacaoID) AS total
            FROM solicitacoes s
            JOIN (
                SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                FROM autorizacaostatushistorico
                GROUP BY SolicitacaoID
            ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
            JOIN autorizacaostatushistorico h_atual 
                ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
            LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
            {base_where}
            GROUP BY h_atual.StatusID
        """
        print(f"[AUTORIZACAO_SUS_ORIENTADOR_CONTADORES] Query contadores: {query_contadores}")
        print(f"[AUTORIZACAO_SUS_ORIENTADOR_CONTADORES] Params: {base_params}")
        cursor.execute(query_contadores, base_params)
        resultados = cursor.fetchall()
        print(f"[AUTORIZACAO_SUS_ORIENTADOR_CONTADORES] Resultados brutos: {resultados}")
        status_counts = {}
        for row in resultados:
            status_id = row["StatusID"]
            total = row["total"] or 0
            status_counts[status_id] = total
            print(f"[AUTORIZACAO_SUS_ORIENTADOR_CONTADORES] StatusID={status_id}, total={total}")
            # Garante que todos os status SUS tenham entrada (mesmo que 0)
            status_ids_sus = [1, 2, 4, 6, 9, 11, 12, 25, 26, 14, 15]
            for status_id in status_ids_sus:
                if status_id not in status_counts:
                    status_counts[status_id] = 0
            print(f"[AUTORIZACAO_SUS_ORIENTADOR_CONTADORES] Contadores finais: {status_counts}")
        # Atualiza cache com os novos valores
        _set_status_counts_cache(cache_key, status_counts)

        cursor.close()
        conn.close()
        return jsonify({"status_counts": status_counts})
    except Exception as e:
        print(f"\n[ERRO] ERRO CRÍTICO EM /autorizacao_sus_orientador/contadores: {e}\n")
        return jsonify({"status_counts": {}}), 500


# ==========================================================
# 🔗 VINCULAR REQUISIÇÃO (SQL Server Requisicao)
# ==========================================================
def _ensure_solicitacao_requisicao_table(cursor):
    """Cria tabelas para requisição vinculada (principal + produtos separados)."""
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS solicitacao_requisicao (
            SolicitacaoID INT NOT NULL,
            REQ_Num INT NOT NULL,
            REQ_Data DATETIME NULL,
            REQ_DtAtend DATETIME NULL,
            REQ_Obs TEXT NULL,
            UsuarioID INT NULL,
            UsuarioReq VARCHAR(255) NULL,
            DataVinculacao DATETIME DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (SolicitacaoID),
            INDEX idx_req_num (REQ_Num),
            INDEX idx_req_data (REQ_Data),
            INDEX idx_req_dt_atend (REQ_DtAtend)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS solicitacao_requisicao_produto (
            SolicitacaoID INT NOT NULL,
            Ordem INT NOT NULL DEFAULT 1,
            CD_Produto VARCHAR(50) NOT NULL,
            DS_Produto VARCHAR(500) NULL,
            PRIMARY KEY (SolicitacaoID, Ordem)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    # Migração: mover REQ_Produtos (JSON) para solicitacao_requisicao_produto, depois remover coluna
    try:
        cursor.execute("""
            SELECT COLUMN_NAME FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'solicitacao_requisicao' AND COLUMN_NAME = 'REQ_Produtos'
        """)
        if cursor.fetchone():
            import json
            cursor.execute("SELECT SolicitacaoID, REQ_Produtos FROM solicitacao_requisicao WHERE REQ_Produtos IS NOT NULL AND REQ_Produtos != ''")
            for row in cursor.fetchall() or []:
                try:
                    sid = row.get("SolicitacaoID")
                    j = row.get("REQ_Produtos")
                    data = json.loads(j) if isinstance(j, str) else (j or [])
                    if data:
                        cursor.execute("DELETE FROM solicitacao_requisicao_produto WHERE SolicitacaoID = %s", (sid,))
                        for ordem, p in enumerate(data or [], 1):
                            cd = str(p.get("CD_Produto") or "").strip()[:50] or "-"
                            ds = str(p.get("DS_Produto") or "").strip()[:500] or ""
                            cursor.execute(
                                "INSERT INTO solicitacao_requisicao_produto (SolicitacaoID, Ordem, CD_Produto, DS_Produto) VALUES (%s, %s, %s, %s)",
                                (sid, ordem, cd, ds)
                            )
                except Exception:
                    pass
            # Remove coluna (constraint CHECK é removida automaticamente); se falhar, tenta remover constraint antes
            try:
                cursor.execute("ALTER TABLE solicitacao_requisicao DROP COLUMN REQ_Produtos")
            except Exception as drop_col_err:
                err_msg = str(drop_col_err).lower()
                if "constraint" in err_msg or "1091" in err_msg:
                    try:
                        cursor.execute("""
                            SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS
                            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'solicitacao_requisicao' AND CONSTRAINT_TYPE = 'CHECK'
                        """)
                        for row in cursor.fetchall() or []:
                            cname = (row.get("CONSTRAINT_NAME") or "").strip()
                            if cname and cname.replace("_", "").replace("-", "").isalnum():
                                cursor.execute("ALTER TABLE solicitacao_requisicao DROP CONSTRAINT `{}`".format(cname))
                                break
                    except Exception:
                        pass
                    try:
                        cursor.execute("ALTER TABLE solicitacao_requisicao DROP COLUMN REQ_Produtos")
                    except Exception:
                        pass
            try:
                cursor.connection.commit()
            except Exception:
                pass
    except Exception:
        pass
    # Migração: adicionar UsuarioID se não existir (tabelas antigas)
    try:
        cursor.execute("""
            SELECT COLUMN_NAME FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'solicitacao_requisicao' AND COLUMN_NAME = 'UsuarioID'
        """)
        if not cursor.fetchone():
            cursor.execute("ALTER TABLE solicitacao_requisicao ADD COLUMN UsuarioID INT NULL DEFAULT NULL AFTER REQ_Obs")
            cursor.connection.commit()
    except Exception:
        pass
    # Migração: adicionar UsuarioReq (usuário da requisição - USU_Nome do Log) se não existir
    try:
        cursor.execute("""
            SELECT COLUMN_NAME FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'solicitacao_requisicao' AND COLUMN_NAME = 'UsuarioReq'
        """)
        if not cursor.fetchone():
            try:
                cursor.execute("ALTER TABLE solicitacao_requisicao ADD COLUMN UsuarioReq VARCHAR(255) NULL DEFAULT NULL AFTER UsuarioID")
            except Exception:
                cursor.execute("ALTER TABLE solicitacao_requisicao ADD COLUMN UsuarioReq VARCHAR(255) NULL DEFAULT NULL")
            cursor.connection.commit()
    except Exception:
        pass


@bp.route('/requisicao_vinculada', methods=['GET'])
@login_required
def requisicao_vinculada():
    """Retorna a requisição vinculada à solicitação, se houver"""
    solicitacao_id = request.args.get("solicitacao_id", "").strip()
    if not solicitacao_id:
        return jsonify({"vinculada": False}), 200
    try:
        sid = int(solicitacao_id)
    except ValueError:
        return jsonify({"vinculada": False}), 200
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        _ensure_solicitacao_requisicao_table(cursor)
        cursor.execute("""
            SELECT REQ_Num, REQ_Data, REQ_DtAtend, REQ_Obs, UsuarioReq
            FROM solicitacao_requisicao WHERE SolicitacaoID = %s
        """, (sid,))
        row = cursor.fetchone()
        if not row:
            return jsonify({"vinculada": False}), 200
        atendida = row.get("REQ_DtAtend") is not None
        from datetime import datetime
        dt_req = row.get("REQ_Data")
        dt_atend = row.get("REQ_DtAtend")
        now = datetime.now()
        if atendida and dt_req and dt_atend:
            try:
                d1 = dt_req if hasattr(dt_req, 'date') else datetime.combine(dt_req, datetime.min.time())
                d2 = dt_atend if hasattr(dt_atend, 'date') else datetime.combine(dt_atend, datetime.min.time())
                tempo_dias = (d2 - d1).days
            except Exception:
                tempo_dias = 0
        elif dt_req:
            try:
                d1 = dt_req if hasattr(dt_req, 'date') else datetime.combine(dt_req, datetime.min.time())
                tempo_dias = (now.date() - d1.date()).days if hasattr(d1, 'date') else 0
            except Exception:
                tempo_dias = 0
        else:
            tempo_dias = 0
        produtos = []
        cursor.execute("""
            SELECT CD_Produto, DS_Produto FROM solicitacao_requisicao_produto
            WHERE SolicitacaoID = %s ORDER BY Ordem
        """, (sid,))
        for prow in cursor.fetchall():
            produtos.append({"CD_Produto": prow.get("CD_Produto", ""), "DS_Produto": prow.get("DS_Produto", "")})
        req_obs_val = row.get("REQ_Obs")
        if req_obs_val is not None:
            req_obs_val = str(req_obs_val).strip() or None
        return jsonify({
            "vinculada": True,
            "REQ_Num": row.get("REQ_Num"),
            "dt_requisicao": dt_req.strftime("%d/%m/%Y") if dt_req else None,
            "dt_atendimento": dt_atend.strftime("%d/%m/%Y") if dt_atend else None,
            "atendida": atendida,
            "tempo_dias": tempo_dias,
            "req_obs": req_obs_val,
            "produtos": produtos,
            "usuario_req": (row.get("UsuarioReq") or "").strip() or None
        }), 200
    finally:
        cursor.close()
        conn.close()


@bp.route('/buscar_requisicao', methods=['GET'])
@login_required
def buscar_requisicao():
    """Busca de requisição.

    A origem das requisições/produtos era o NAJA (SQL Server), que saiu de
    operação e não tem equivalente no MV hoje. Sem essa fonte, a busca não tem
    onde consultar; responde informando a indisponibilidade."""
    req_num = request.args.get("req_num", "").strip()
    if not req_num:
        return jsonify({"error": "Código da requisição não informado"}), 400
    return jsonify({
        "error": "Busca de requisição indisponível: a origem (NAJA) foi "
                 "desativada e ainda não há equivalente no MV.",
        "req_num": req_num,
    }), 503


def _parse_datetime_safe(val):
    """Converte string ISO/datetime para objeto datetime ou None."""
    if val is None:
        return None
    if hasattr(val, "isoformat"):  # já é datetime/date
        return val
    s = str(val).strip()
    if not s:
        return None
    try:
        if "T" in s:
            return datetime.fromisoformat(s.replace("Z", "+00:00").split("+")[0])
        return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d")
        except (ValueError, TypeError):
            return None


@bp.route('/vincular_requisicao', methods=['POST'])
@login_required
def vincular_requisicao():
    """Vincula solicitação com requisição do SQL Server (produtos em tabela separada)"""
    data = request.get_json() or request.form or {}
    solicitacao_id = data.get("SolicitacaoID") or request.form.get("SolicitacaoID")
    req_num = data.get("REQ_Num") or request.form.get("REQ_Num")
    req_data = _parse_datetime_safe(data.get("REQ_Data"))
    req_dt_atend = _parse_datetime_safe(data.get("REQ_DtAtend"))
    req_obs = (data.get("REQ_Obs") or "").strip() or None
    usuario_req = (data.get("usuario_req") or data.get("UsuarioReq") or "").strip() or None
    produtos = data.get("REQ_Produtos") or data.get("produtos") or []

    if not solicitacao_id or not req_num:
        return jsonify({"success": False, "msg": "Dados incompletos"}), 400

    try:
        solicitacao_id = int(solicitacao_id)
        req_num_int = int(req_num)
    except (ValueError, TypeError):
        return jsonify({"success": False, "msg": "Código da solicitação ou requisição inválido"}), 400

    usuario_id = session.get("UsuarioID") or session.get("usuario_id") or (session.get("user") or {}).get("UsuarioID")
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        _ensure_solicitacao_requisicao_table(cursor)
        cursor.execute(
            """
            INSERT INTO solicitacao_requisicao (SolicitacaoID, REQ_Num, REQ_Data, REQ_DtAtend, REQ_Obs, UsuarioID, UsuarioReq)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE REQ_Num=%s, REQ_Data=%s, REQ_DtAtend=%s, REQ_Obs=%s, UsuarioID=%s, UsuarioReq=%s, DataVinculacao=NOW()
            """,
            (solicitacao_id, req_num_int, req_data, req_dt_atend, req_obs, usuario_id, usuario_req,
             req_num_int, req_data, req_dt_atend, req_obs, usuario_id, usuario_req)
        )
        cursor.execute("DELETE FROM solicitacao_requisicao_produto WHERE SolicitacaoID = %s", (solicitacao_id,))
        for ordem, p in enumerate(produtos or [], 1):
            cd = str(p.get("CD_Produto") or "").strip()[:50]
            ds = str(p.get("DS_Produto") or "").strip()[:500]
            if cd or ds:
                cursor.execute(
                    "INSERT INTO solicitacao_requisicao_produto (SolicitacaoID, Ordem, CD_Produto, DS_Produto) VALUES (%s, %s, %s, %s)",
                    (solicitacao_id, ordem, cd or "-", ds or "")
                )
        conn.commit()
        try:
            auditar_acao(
                modulo="Requisicao",
                acao="VINCULOU_REQUISICAO",
                descricao=f"Requisição {req_num_int} vinculada à solicitação {solicitacao_id}" + (f" ({len(produtos or [])} produto(s))" if produtos else ""),
                solicitacao_id=str(solicitacao_id),
            )
        except Exception as audit_err:
            print(f"[AVISO] Erro ao registrar auditoria (vincular): {audit_err}")
        return jsonify({"success": True, "msg": "Requisição vinculada com sucesso"})
    except Exception as e:
        conn.rollback()
        print(f"[REQUISICAO] Erro ao vincular: {e}")
        return jsonify({"success": False, "msg": str(e)}), 500
    finally:
        cursor.close()
        conn.close()


@bp.route('/desvincular_requisicao', methods=['POST'])
@login_required
def desvincular_requisicao():
    """Remove vínculo entre solicitação e requisição"""
    data = request.get_json() or request.form or {}
    solicitacao_id = data.get("SolicitacaoID") or request.form.get("SolicitacaoID")
    if not solicitacao_id:
        return jsonify({"success": False, "msg": "Solicitação não informada"}), 400
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        _ensure_solicitacao_requisicao_table(cursor)
        cursor.execute("SELECT REQ_Num FROM solicitacao_requisicao WHERE SolicitacaoID = %s", (solicitacao_id,))
        row = cursor.fetchone()
        req_num = row.get("REQ_Num") if row else None
        cursor.execute("DELETE FROM solicitacao_requisicao WHERE SolicitacaoID = %s", (solicitacao_id,))
        conn.commit()
        if cursor.rowcount > 0:
            try:
                auditar_acao(
                    modulo="Requisicao",
                    acao="DESVINCULOU_REQUISICAO",
                    descricao=f"Requisição {req_num or '?'} desvinculada da solicitação {solicitacao_id}",
                    solicitacao_id=str(solicitacao_id),
                )
            except Exception as audit_err:
                print(f"[AVISO] Erro ao registrar auditoria (desvincular): {audit_err}")
            return jsonify({"success": True, "msg": "Requisição desvinculada com sucesso"})
        return jsonify({"success": False, "msg": "Nenhum vínculo encontrado"}), 404
    except Exception as e:
        conn.rollback()
        print(f"[REQUISICAO] Erro ao desvincular: {e}")
        return jsonify({"success": False, "msg": str(e)}), 500
    finally:
        cursor.close()
        conn.close()


@bp.route('/requisicoes_vinculadas/debug')
@login_required
def requisicoes_vinculadas_debug():
    """Debug: retorna contagem e amostra da tabela solicitacao_requisicao"""
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        _ensure_solicitacao_requisicao_table(cursor)
        cursor.execute("SELECT COUNT(*) AS c FROM solicitacao_requisicao")
        total = (cursor.fetchone() or {}).get("c", 0)
        cursor.execute("SELECT * FROM solicitacao_requisicao ORDER BY DataVinculacao DESC LIMIT 5")
        amostra = cursor.fetchall()
        for r in amostra or []:
            for k, v in list(r.items()):
                if hasattr(v, 'isoformat'):
                    r[k] = v.isoformat() if v else None
        return jsonify({"total": total, "amostra": amostra or []})
    finally:
        cursor.close()
        conn.close()


@bp.route('/requisicoes_vinculadas')
@login_required
def requisicoes_vinculadas():
    """Página para visualizar cards com requisições vinculadas"""
    marcas_permitidas = session.get("marcas_permitidas", [])
    if not marcas_permitidas:
        flash("Usuário sem marcas associadas.", "error")
        return redirect(url_for("auth.login"))
    return render_template("requisicoes_vinculadas.html", marcas=marcas_permitidas)


@bp.route('/requisicoes_vinculadas/list', methods=['GET'])
@login_required
def requisicoes_vinculadas_list():
    """API: lista cards com requisições vinculadas (filtros: status, data, busca)"""
    marcas_permitidas = session.get("marcas_permitidas", []) or []
    usuario_id = session.get("UsuarioID") or session.get("usuario_id") or (session.get("user") or {}).get("UsuarioID")

    status_filtro = request.args.get("status")  # atendida | aberto (status da requisição)
    status_solicitacao = request.args.get("status_solicitacao")  # StatusID (status da solicitação/autorização)
    data_inicio = request.args.get("data_inicio")
    data_fim = request.args.get("data_fim")
    busca = (request.args.get("busca") or "").strip()
    page = max(int(request.args.get("page", 1) or 1), 1)
    per_page = min(int(request.args.get("per_page", 50) or 50), 100)

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        _ensure_solicitacao_requisicao_table(cursor)
        # Base: lista todas as vinculações (usuário logado tem acesso à página)
        where_clauses = ["1=1"]
        params = []

        if status_filtro == "atendida":
            where_clauses.append("sr.REQ_DtAtend IS NOT NULL")
        elif status_filtro == "aberto":
            where_clauses.append("sr.REQ_DtAtend IS NULL")

        if status_solicitacao:
            try:
                sid = int(status_solicitacao)
                where_clauses.append("COALESCE(a.StatusID, 1) = %s")
                params.append(sid)
            except (ValueError, TypeError):
                pass

        if data_inicio:
            where_clauses.append("DATE(sr.REQ_Data) >= %s")
            params.append(data_inicio)
        if data_fim:
            where_clauses.append("DATE(sr.REQ_Data) <= %s")
            params.append(data_fim)

        if busca:
            like = f"%{busca}%"
            where_clauses.append("""
                (CAST(sr.SolicitacaoID AS CHAR) LIKE %s
                 OR CAST(COALESCE(s.PacienteID, sr.SolicitacaoID) AS CHAR) LIKE %s
                 OR LOWER(COALESCE(s.PacienteNome, '')) LIKE %s
                 OR CAST(sr.REQ_Num AS CHAR) LIKE %s)
            """)
            params.extend([like, like, like.lower(), like])

        where_sql = " AND ".join(where_clauses)

        # WHERE para fallback: sem referências a s (tabela solicitacoes não existe no fallback)
        where_clauses_fallback = ["1=1"]
        params_fallback = []
        if status_filtro == "atendida":
            where_clauses_fallback.append("sr.REQ_DtAtend IS NOT NULL")
        elif status_filtro == "aberto":
            where_clauses_fallback.append("sr.REQ_DtAtend IS NULL")
        if data_inicio:
            where_clauses_fallback.append("DATE(sr.REQ_Data) >= %s")
            params_fallback.append(data_inicio)
        if data_fim:
            where_clauses_fallback.append("DATE(sr.REQ_Data) <= %s")
            params_fallback.append(data_fim)
        if busca:
            like = f"%{busca}%"
            where_clauses_fallback.append(
                "(CAST(sr.SolicitacaoID AS CHAR) LIKE %s OR CAST(sr.REQ_Num AS CHAR) LIKE %s)"
            )
            params_fallback.extend([like, like])
        where_sql_fallback = " AND ".join(where_clauses_fallback)

        offset = (page - 1) * per_page

        # Verifica se há dados na tabela (debug)
        cursor.execute("SELECT COUNT(*) AS c FROM solicitacao_requisicao")
        total_tabela = (cursor.fetchone() or {}).get("c", 0) or 0
        if total_tabela == 0:
            return jsonify({"cards": [], "total": 0, "page": page, "total_pages": 1, "status_disponiveis": [], "total_credito": 0}), 200

        try:
            cursor.execute(f"""
                SELECT COUNT(DISTINCT sr.SolicitacaoID) AS total
                FROM solicitacao_requisicao sr
                LEFT JOIN solicitacoes s ON s.SolicitacaoID = sr.SolicitacaoID
                WHERE {where_sql}
            """, params)
            total = (cursor.fetchone() or {}).get("total", 0) or 0
        except Exception as ex:
            print(f"[REQUISICOES_VINCULADAS] Erro no COUNT: {ex}")
            total = total_tabela

        try:
            cursor.execute(f"""
                SELECT sr.SolicitacaoID,
                       COALESCE(MAX(s.PacienteID), sr.SolicitacaoID) AS PacienteID,
                       COALESCE(MAX(s.PacienteNome), CONCAT('Solicitação ', sr.SolicitacaoID)) AS PacienteNome,
                       MAX(s.MedicoNome) AS MedicoNome,
                       MAX(s.ConvenioNome) AS ConvenioNome,
                       MAX(s.EmpresaNome) AS EmpresaNome,
                       MAX(s.Marca) AS Marca,
                       sr.REQ_Num, sr.REQ_Data, sr.REQ_DtAtend,
                       sr.UsuarioID AS UsuarioVinculoID,
                       sr.UsuarioReq,
                       COALESCE(MAX(u.Nome), '-') AS UsuarioVinculo,
                       COALESCE(MAX(sa.StatusNome), '-') AS StatusNome,
                       MAX(a.AutorizacaoID) AS AutorizacaoID,
                       CASE WHEN sr.REQ_DtAtend IS NOT NULL THEN 'Atendida' ELSE 'Em aberto' END AS StatusRequisicao
                FROM solicitacao_requisicao sr
                LEFT JOIN solicitacoes s ON s.SolicitacaoID = sr.SolicitacaoID
                LEFT JOIN usuarios u ON u.UsuarioID = sr.UsuarioID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = sr.SolicitacaoID
                LEFT JOIN statusautorizacao sa ON sa.StatusID = COALESCE(a.StatusID, 1)
                WHERE {where_sql}
                GROUP BY sr.SolicitacaoID, sr.REQ_Num, sr.REQ_Data, sr.REQ_DtAtend, sr.UsuarioID, sr.UsuarioReq
                ORDER BY sr.REQ_Data DESC, sr.SolicitacaoID DESC
                LIMIT %s OFFSET %s
            """, params + [per_page, offset])
            rows = cursor.fetchall()
        except Exception as ex:
            print(f"[REQUISICOES_VINCULADAS] Erro no SELECT: {ex}")
            rows = []

        # Fallback: query simplificada sem JOINs (quando principal falha ou retorna vazio)
        if (not rows or len(rows) == 0) and total_tabela > 0:
            try:
                cursor.execute(f"""
                    SELECT sr.SolicitacaoID, sr.SolicitacaoID AS PacienteID,
                           CONCAT('Solicitação ', sr.SolicitacaoID) AS PacienteNome,
                           NULL AS MedicoNome, NULL AS ConvenioNome, NULL AS EmpresaNome, NULL AS Marca,
                           sr.REQ_Num, sr.REQ_Data, sr.REQ_DtAtend,
                           sr.UsuarioID AS UsuarioVinculoID,
                           sr.UsuarioReq,
                           COALESCE(u.Nome, '-') AS UsuarioVinculo,
                           '-' AS StatusNome, NULL AS AutorizacaoID,
                           CASE WHEN sr.REQ_DtAtend IS NOT NULL THEN 'Atendida' ELSE 'Em aberto' END AS StatusRequisicao
                    FROM solicitacao_requisicao sr
                    LEFT JOIN usuarios u ON u.UsuarioID = sr.UsuarioID
                    WHERE {where_sql_fallback}
                    ORDER BY sr.REQ_Data DESC, sr.SolicitacaoID DESC
                    LIMIT %s OFFSET %s
                """, params_fallback + [per_page, offset])
                rows = cursor.fetchall()
                if total == 0 and rows:
                    total = total_tabela
                print(f"[REQUISICOES_VINCULADAS] Fallback: rows={len(rows) if rows else 0}")
            except Exception as ex2:
                print(f"[REQUISICOES_VINCULADAS] Erro no fallback: {ex2}")

        print(f"[REQUISICOES_VINCULADAS] total={total}, total_tabela={total_tabela}, rows={len(rows) if rows else 0}")

        def _val(d, key, default=None):
            v = d.get(key)
            if v is not None:
                return v
            kl = key.lower()
            for k, val in d.items():
                if k and str(k).lower() == kl:
                    return val
            return default

        rows = rows or []
        cards = []
        for r in rows:
            req_data = _val(r, "REQ_Data")
            req_atend = _val(r, "REQ_DtAtend")
            from datetime import datetime
            now = datetime.now()
            if req_atend and req_data:
                try:
                    d1 = req_data if hasattr(req_data, 'date') else datetime.combine(req_data, datetime.min.time())
                    d2 = req_atend if hasattr(req_atend, 'date') else datetime.combine(req_atend, datetime.min.time())
                    tempo_dias = (d2 - d1).days
                except Exception:
                    tempo_dias = 0
            elif req_data:
                try:
                    d1 = req_data if hasattr(req_data, 'date') else datetime.combine(req_data, datetime.min.time())
                    tempo_dias = (now.date() - d1.date()).days if hasattr(d1, 'date') else 0
                except Exception:
                    tempo_dias = 0
            else:
                tempo_dias = 0

            def _fmt_br(d):
                if d is None: return ""
                if hasattr(d, "strftime"): return d.strftime("%d/%m/%Y")
                s = str(d)[:10]
                if len(s) == 10 and s[4] == "-" and s[7] == "-":
                    return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
                return s

            cards.append({
                "SolicitacaoID": _val(r, "SolicitacaoID"),
                "PacienteID": _val(r, "PacienteID"),
                "PacienteNome": _val(r, "PacienteNome") or "-",
                "MedicoNome": _val(r, "MedicoNome"),
                "ConvenioNome": _val(r, "ConvenioNome"),
                "EmpresaNome": _val(r, "EmpresaNome"),
                "Marca": _val(r, "Marca"),
                "REQ_Num": _val(r, "REQ_Num"),
                "REQ_Data": _fmt_br(req_data),
                "REQ_DtAtend": _fmt_br(req_atend),
                "UsuarioVinculo": _val(r, "UsuarioVinculo") or "-",
                "UsuarioReq": _val(r, "UsuarioReq") or None,
                "Usuario": (_val(r, "UsuarioReq") or "").strip() or _val(r, "UsuarioVinculo") or "-",
                "StatusRequisicao": _val(r, "StatusRequisicao") or "Em aberto",
                "tempo_dias": tempo_dias,
                "StatusNome": _val(r, "StatusNome") or "-",
                "produtos": [],
            })

        # Buscar produtos de solicitacao_requisicao_produto para cada SolicitacaoID
        sol_ids = [str(c["SolicitacaoID"]) for c in cards if c.get("SolicitacaoID") is not None]
        produtos_por_sol = {}
        if sol_ids:
            try:
                placeholders = ",".join(["%s"] * len(sol_ids))
                cursor.execute(
                    f"""
                    SELECT SolicitacaoID, Ordem, CD_Produto, DS_Produto
                    FROM solicitacao_requisicao_produto
                    WHERE SolicitacaoID IN ({placeholders})
                    ORDER BY SolicitacaoID, Ordem
                    """,
                    sol_ids,
                )
                for prow in cursor.fetchall() or []:
                    sid = prow.get("SolicitacaoID")
                    if sid not in produtos_por_sol:
                        produtos_por_sol[sid] = []
                    produtos_por_sol[sid].append({
                        "CD_Produto": prow.get("CD_Produto") or "",
                        "DS_Produto": prow.get("DS_Produto") or "",
                    })
            except Exception as ex:
                print(f"[REQUISICOES_VINCULADAS] Erro ao buscar produtos: {ex}")
        for c in cards:
            c["produtos"] = produtos_por_sol.get(c["SolicitacaoID"], []) or []

        # O saldo de crédito do paciente vinha do NAJA (SQL Server, tabela
        # MovCredAte), que saiu de operação e não tem equivalente no MV hoje.
        # Sem essa fonte, o crédito fica indisponível (None) — pendente de
        # definir a origem no MV.
        credito_por_paciente = {}

        for c in cards:
            pid = c.get("PacienteID")
            if pid is not None:
                try:
                    pid_int = int(pid)
                    info = credito_por_paciente.get(pid_int)
                    if info:
                        c["CreditoDisponivel"] = info["saldo"]
                        c["CreditoUltimaMov"] = info.get("ultima_movimentacao", "")
                    else:
                        c["CreditoDisponivel"] = None
                        c["CreditoUltimaMov"] = ""
                except (ValueError, TypeError):
                    c["CreditoDisponivel"] = None
                    c["CreditoUltimaMov"] = ""
            else:
                c["CreditoDisponivel"] = None
                c["CreditoUltimaMov"] = ""

        total_pages = max((total + per_page - 1) // per_page, 1)

        # Total de crédito: também vinha do NAJA (MovCredAte), agora indisponível.
        total_credito = 0.0

        # Status disponíveis: apenas os que aparecem nos cards (com os mesmos filtros)
        status_disponiveis = []
        try:
            cursor.execute(f"""
                SELECT DISTINCT COALESCE(a.StatusID, 1) AS StatusID,
                       COALESCE(sa.StatusNome, '-') AS StatusNome
                FROM solicitacao_requisicao sr
                LEFT JOIN solicitacoes s ON s.SolicitacaoID = sr.SolicitacaoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = sr.SolicitacaoID
                LEFT JOIN statusautorizacao sa ON sa.StatusID = COALESCE(a.StatusID, 1)
                WHERE {where_sql}
                ORDER BY StatusNome
            """, params)
            status_disponiveis = cursor.fetchall() or []
        except Exception:
            try:
                cursor.execute(f"""
                    SELECT DISTINCT COALESCE(a.StatusID, 1) AS StatusID,
                           COALESCE(sa.StatusNome, '-') AS StatusNome
                    FROM solicitacao_requisicao sr
                    LEFT JOIN autorizacao a ON a.SolicitacaoID = sr.SolicitacaoID
                    LEFT JOIN statusautorizacao sa ON sa.StatusID = COALESCE(a.StatusID, 1)
                    WHERE {where_sql_fallback}
                    ORDER BY StatusNome
                """, params_fallback)
                status_disponiveis = cursor.fetchall() or []
            except Exception:
                pass

        resp = {
            "cards": cards,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "status_disponiveis": status_disponiveis,
        }
        if page == 1:
            resp["total_credito"] = round(total_credito, 2)
        return jsonify(resp)
    finally:
        cursor.close()
        conn.close()


# ==========================================================
# 🔍 PESQUISA DE SOLICITAÇÃO / PACIENTE
# ==========================================================
@bp.route('/pesquisa_solicitacao')
@login_required
@perfil_required("Solicitacao", "Autorizacao", "AutorizacaoOrientador")
def pesquisa_solicitacao():
    termo = request.args.get("q", "").strip()

    if not termo:
        return render_template(
            "pesquisa_solicitacao.html",
            termo="",
            cards=[],
            status_list=[]
        )

    def format_hhmm(v):
        if not v or len(v) != 4:
            return "-"
        return f"{v[:2]}:{v[2:]}"

    # ================================
    # 🔹 PRIMEIRA CONSULTA (cards)
    # ================================
    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    marcas_permitidas = session.get("marcas_permitidas", []) or []
    usuario_id = session.get("UsuarioID")
    like = f"%{termo.lower()}%"

    from app.utils.sus import usuario_tem_acesso_sus, SUS_CONVENIO_CODS, SUS_MARCA

    # Se tem acesso SUS e só tem SUS, busca SUS; senão usa marcas não-SUS (como Orientação)
    tem_acesso_sus = usuario_tem_acesso_sus()
    marcas_sem_sus = [m for m in marcas_permitidas if str(m).upper() != "SUS" and m]

    if tem_acesso_sus and not marcas_sem_sus:
        # Usuário só tem SUS: busca em convênios SUS
        ph_conv = ",".join(["%s"] * len(SUS_CONVENIO_CODS))
        where_marcas = f"s.ConvenioCod IN ({ph_conv}) AND s.Marca = %s"
        params_base = [*SUS_CONVENIO_CODS, SUS_MARCA]
    elif marcas_sem_sus:
        ph_marcas = ",".join(["%s"] * len(marcas_sem_sus))
        where_marcas = f"s.Marca IN ({ph_marcas}) AND s.ConvenioCod NOT IN (129, 130, 131, 132)"
        params_base = list(marcas_sem_sus)
    else:
        where_marcas = "1=0"
        params_base = []

    query = f"""
        SELECT 
            COALESCE(a.AutorizacaoID, NULL) AS AutorizacaoID,
            s.SolicitacaoID, h_atual.StatusID AS StatusID, sa.StatusNome,
            s.PacienteID, s.PacienteNome, s.PacienteTelefone,
            s.MedicoNome, s.ConvenioCod, s.ConvenioNome, s.EmpresaNome, s.Marca,
            s.SolicitacaoProcedID, s.ProcedimentoNome, s.Lateralidade,
            s.DataCirurgia,
            s.CIR_HoraIni,
            s.CIR_HoraFim,

            L.LembreteID,
            L.DataHora AS LembreteDataHora,
            L.Mensagem AS LembreteMensagem,

            h_atual.StatusHistoricoID,
            h_atual.DataRegistro AS DataStatusAtual,
            COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) AS DuracaoAtualSegundos,
            COALESCE(a.Comentario, '') AS Comentario,

            COALESCE(c.comentarios_count, 0) AS ComentariosCount

        FROM solicitacoes s
        JOIN (
            SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
            FROM autorizacaostatushistorico
            GROUP BY SolicitacaoID
        ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
        JOIN autorizacaostatushistorico h_atual 
            ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
        JOIN statusautorizacao sa ON sa.StatusID = h_atual.StatusID
        LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID

        LEFT JOIN (
            SELECT LembreteID, UsuarioID, SolicitacaoID, DataHora, Mensagem
            FROM lembretes_autorizacao
            WHERE Concluido = 0
        ) L ON L.SolicitacaoID = s.SolicitacaoID AND L.UsuarioID = %s

        LEFT JOIN (
            SELECT StatusHistoricoID, COUNT(*) AS comentarios_count
            FROM statuscomentario
            GROUP BY StatusHistoricoID
        ) c ON c.StatusHistoricoID = h_atual.StatusHistoricoID

        WHERE {where_marcas}
          AND (
                LOWER(COALESCE(s.PacienteNome, '')) LIKE %s
                OR LOWER(CAST(COALESCE(s.PacienteID, '') AS CHAR)) LIKE %s
                OR LOWER(CAST(s.SolicitacaoID AS CHAR)) LIKE %s
          )
        ORDER BY DuracaoAtualSegundos ASC, s.SolicitacaoID ASC
    """
    params = [usuario_id] + params_base + [like, like, like]

    cursor.execute(query, params)
    rows = cursor.fetchall()

    # ================================
    # 🔹 MONTAGEM DOS CARDS
    # ================================
    cards = {}

    for r in rows:
        sid = r["SolicitacaoID"]
        proc = r["ProcedimentoNome"]

        if sid not in cards:
            cards[sid] = {
                "AutorizacaoID": r["AutorizacaoID"],
                "SolicitacaoID": r["SolicitacaoID"],
                "StatusID": r["StatusID"],
                "StatusNome": r["StatusNome"],
                "PacienteID": r["PacienteID"],
                "PacienteNome": r["PacienteNome"],
                "PacienteTelefone": r["PacienteTelefone"],
                "MedicoNome": r["MedicoNome"],
                "ConvenioCod": r.get("ConvenioCod"),
                "ConvenioNome": r["ConvenioNome"],
                "EmpresaNome": r["EmpresaNome"],
                "Marca": r["Marca"],
                "Procedimentos": [],
                "Lateralidade": r["Lateralidade"],
                "DataRegistro": r["DataStatusAtual"].strftime("%d/%m/%Y %H:%M"),
                "DataCirurgia": (
                    r["DataCirurgia"].strftime("%d/%m/%Y")
                    if r["DataCirurgia"] else "-"
                ),
                "HoraInicio": format_hhmm(r["CIR_HoraIni"]),
                "HoraFim": format_hhmm(r["CIR_HoraFim"]),
                "DuracaoAtual": formatar_segundos(r["DuracaoAtualSegundos"]),
                "DuracaoAtualSegundos": r["DuracaoAtualSegundos"],
                "ComentariosCount": r["ComentariosCount"],
                "LembreteID": r["LembreteID"],
                "LembreteDataHora": r["LembreteDataHora"],
                "LembreteMensagem": r["LembreteMensagem"],
                "StatusHistoricoID": r["StatusHistoricoID"]
            }

        if proc and proc not in cards[sid]["Procedimentos"]:
            cards[sid]["Procedimentos"].append(proc)

    cursor.close()
    conn.close()

    cards_list = list(cards.values())
    cards_list.sort(key=lambda a: (int(a.get("DuracaoAtualSegundos") or 0), str(a.get("SolicitacaoID") or "")))

    # ================================
    # 🔹 SEGUNDA CONSULTA (lista status)
    # ================================
    conn2 = get_mysql_connection()
    cursor2 = conn2.cursor(dictionary=True)

    cursor2.execute("SELECT StatusID, StatusNome FROM statusautorizacao ORDER BY StatusID")
    status_list = cursor2.fetchall()

    cursor2.close()
    conn2.close()

    # ================================
    # 🔹 RENDERIZA A PÁGINA
    # ================================
    return render_template(
        "pesquisa_solicitacao.html",
        termo=termo,
        cards=cards_list,
        status_list=status_list
    )


# -------------------------
# Autorização SUS - Fluxo específico
# -------------------------
@bp.route('/autorizacao_sus', methods=['GET', 'POST'])
@login_required
@perfil_required("Autorizacao")
@menu_required("autorizacao_sus")
def autorizacao_sus():
    """Redireciona para autorizacao_sus_orientador - página SUS unificada"""
    # Redireciona para a página SUS Orientador mantendo parâmetros
    status_id = request.args.get('status_id')
    redirect_url = url_for('autorizacao.autorizacao_sus_orientador')
    if status_id:
        redirect_url += f"?status_id={status_id}"
    # Se for POST, redireciona para GET (os dados serão processados na nova rota)
    return redirect(redirect_url)
    conn = None
    cursor = None
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)

        # POST → Atualizar status da autorização SUS
        if request.method == 'POST':
            autorizacao_id = request.form.get('AutorizacaoID')
            novo_status_id = request.form.get('StatusID')
            
            print(f"[AUTORIZACAO_SUS] POST recebido - AutorizacaoID: {autorizacao_id}, StatusID: {novo_status_id}")
            print(f"[AUTORIZACAO_SUS] Form data completo: {dict(request.form)}")

            if not autorizacao_id or not novo_status_id:
                print(f"[AUTORIZACAO_SUS] ERRO: Dados incompletos - AutorizacaoID: {autorizacao_id}, StatusID: {novo_status_id}")
                flash("Autorização ou Status não informado!", "error")
                cursor.close()
                conn.close()
                return redirect(url_for('autorizacao.autorizacao_sus'))
            
            # Converte para int
            try:
                autorizacao_id = int(autorizacao_id)
                novo_status_id = int(novo_status_id)
            except (ValueError, TypeError) as e:
                print(f"[AUTORIZACAO_SUS] ERRO ao converter IDs: {e}")
                flash(f"Erro: IDs inválidos (AutorizacaoID: {autorizacao_id}, StatusID: {novo_status_id})", "error")
                cursor.close()
                conn.close()
                return redirect(url_for('autorizacao.autorizacao_sus'))

            # Etapa desativada em Configurações › Fluxo não recebe guias.
            from app.utils import fluxo as _fluxo
            _nome_inativo = _fluxo.status_inativo(cursor, novo_status_id)
            if _nome_inativo:
                flash(_fluxo.msg_inativo(_nome_inativo), "error")
                cursor.close()
                conn.close()
                return redirect(request.referrer or request.url)

            try:
                usuario_id = (
                    session.get("UsuarioID")
                    or session.get("usuario_id")
                    or (session.get("user") or {}).get("UsuarioID")
                )
                usuario_nome = (
                    session.get("UsuarioNome")
                    or (session.get("user") or {}).get("Nome")
                    or "Usuário Desconhecido"
                )

                if usuario_id:
                    cursor.execute("SET @usuario_id = %s", (usuario_id,))

                cursor.execute("SELECT * FROM autorizacao WHERE AutorizacaoID = %s", (autorizacao_id,))
                autorizacao = cursor.fetchone()
                if not autorizacao:
                    flash("Autorização não encontrada!", "error")
                    cursor.close()
                    conn.close()
                    return redirect(url_for('autorizacao.autorizacao_sus'))

                solicitacao_id = autorizacao["SolicitacaoID"]
                
                # Verifica se é SUS
                if not _solicitacao_eh_sus(solicitacao_id, cursor):
                    flash("Esta solicitação não é SUS!", "error")
                    cursor.close()
                    conn.close()
                    return redirect(url_for('autorizacao.autorizacao'))

                # Valida transição de status SUS
                status_atual = autorizacao["StatusID"]
                regras_sus = {
                    4: [5],  # Documentação → Pré-autorização
                    5: [9, 25],  # Pré-autorização → Autorizado ou Aguardando Exames
                    9: [26, 14],  # Autorizado → Fila de Espera ou Cirurgia Agendada
                    25: [9, 26],  # Aguardando Exames → Autorizado ou Fila de Espera
                    26: [14],  # Fila de Espera → Cirurgia Agendada
                    14: [20],  # Cirurgia Agendada → Confirmada
                    20: [15],  # Confirmada → Realizada
                    11: [5],  # Negada → Pré Autorização
                }

                if status_atual not in regras_sus or novo_status_id not in regras_sus[status_atual]:
                    cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (status_atual,))
                    atual_nome = cursor.fetchone()
                    status_atual_nome = atual_nome["StatusNome"] if atual_nome else f"Status {status_atual}"
                    cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (novo_status_id,))
                    novo_nome = cursor.fetchone()
                    status_novo_nome = novo_nome["StatusNome"] if novo_nome else f"Status {novo_status_id}"
                    flash(f"Não é permitido mover de '{status_atual_nome}' para '{status_novo_nome}' no fluxo SUS", "error")
                    cursor.close()
                    conn.close()
                    return redirect(url_for('autorizacao.autorizacao_sus'))

                # Insere histórico
                cursor.execute("""
                    SELECT COALESCE(MAX(Posicao), 0) + 1 AS NovaPosicao
                    FROM autorizacaostatushistorico
                    WHERE SolicitacaoID = %s
                """, (solicitacao_id,))
                nova_posicao = cursor.fetchone()["NovaPosicao"]

                cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (status_atual,))
                atual_nome = cursor.fetchone()
                status_atual_nome = atual_nome["StatusNome"] if atual_nome else f"Status {status_atual}"
                cursor.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID = %s", (novo_status_id,))
                novo_nome = cursor.fetchone()
                status_novo_nome = novo_nome["StatusNome"] if novo_nome else f"Status {novo_status_id}"

                comentario = f"Status alterado de '{status_atual_nome}' para '{status_novo_nome}'"
                if int(novo_status_id) in (NAO_REALIZARA, PENDENTE_ETAPA) and _motivo_nao_realiza():
                    comentario = f"{comentario}. Motivo: {_motivo_nao_realiza()}"[:255]
                cursor.execute("""
                    INSERT INTO autorizacaostatushistorico
                    (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                    VALUES (%s, %s, %s, NOW(), %s)
                """, (solicitacao_id, novo_status_id, comentario, nova_posicao))
                status_historico_id = cursor.lastrowid
                _gravar_motivo_etapa(cursor, solicitacao_id, novo_status_id, status_historico_id)

                # Atualiza autorização
                cursor.execute("""
                    UPDATE autorizacao
                    SET StatusHistoricoID = %s,
                        StatusID = %s,
                        DataRegistro = NOW(),
                        Comentario = %s
                    WHERE AutorizacaoID = %s
                """, (status_historico_id, novo_status_id, comentario, autorizacao_id))

                # Auditoria
                auditar_acao(
                    modulo="Autorizacao SUS",
                    acao="ALTERAR_STATUS",
                    descricao=f"Status alterado de '{status_atual_nome}' para '{status_novo_nome}' por {usuario_nome}",
                    solicitacao_id=solicitacao_id,
                    autorizacao_id=autorizacao_id,
                    campos={"Status": [status_atual_nome, status_novo_nome], "Usuário": ["", usuario_nome]},
                    origem="SGC"
                )

                conn.commit()
                flash(f"Status alterado para {status_novo_nome} com sucesso!", "success")
                
                # Preserva o status_id atual da aba após redirecionamento
                # Primeiro tenta pegar do form, depois da URL
                status_id_atual = request.form.get('status_id_atual') or request.args.get('status_id')
                print(f"[AUTORIZACAO_SUS] POST concluído - status_id_atual para redirecionamento: {status_id_atual}")
                
                if status_id_atual:
                    cursor.close()
                    conn.close()
                    redirect_url = url_for('autorizacao.autorizacao_sus_orientador', status_id=status_id_atual)
                    print(f"[AUTORIZACAO_SUS] Redirecionando para: {redirect_url}")
                    return redirect(redirect_url)
                
            except Exception as e:
                conn.rollback()
                print("[ERRO] Erro ao atualizar autorização SUS:", e)
                import traceback
                traceback.print_exc()
                flash(f"Erro ao atualizar: {str(e)}", "error")
                
                # Preserva o status_id atual mesmo em caso de erro
                status_id_atual = request.form.get('status_id_atual') or request.args.get('status_id')
                if status_id_atual:
                    if cursor:
                        cursor.close()
                    if conn:
                        conn.close()
                    return redirect(url_for('autorizacao.autorizacao_sus_orientador', status_id=status_id_atual))

            finally:
                if cursor:
                    cursor.close()
                if conn:
                    conn.close()

            # Redireciona sem status_id se não foi fornecido
            print(f"[AUTORIZACAO_SUS] Redirecionando sem status_id (padrão)")
            return redirect(url_for('autorizacao.autorizacao_sus'))

        # GET → Lista paginada SUS
        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            flash("Usuário sem marcas associadas.", "error")
            cursor.close()
            conn.close()
            return redirect(url_for('auth.logout'))

        from app.utils.sus import usuario_tem_acesso_sus, usuario_tem_apenas_sus, usuario_tem_perfil_sus, SUS_CONVENIO_CODS
        tem_perfil_sus = usuario_tem_perfil_sus()
        tem_acesso_sus = usuario_tem_acesso_sus()
        tem_apenas_sus = usuario_tem_apenas_sus()

        usuario_id = (
            session.get("UsuarioID")
            or session.get("usuario_id")
            or (session.get("user") or {}).get("UsuarioID")
        )

        termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca = _extrair_filtros_request()
        solicitacao_id = (request.args.get("solicitacao_id") or "").strip()
        status_id = request.args.get("status_id")
        page = max(int(request.args.get("page", 1) or 1), 1)
        per_page = min(max(int(request.args.get("per_page", 20) or 20), 20), 200)
        offset = (page - 1) * per_page
        is_partial = request.args.get("partial") == "1"

        # Status específicos do fluxo SUS - lista e ordem de menu_etapa ou status_etapas_tela (tela: autorizacao_sus)
        perfil_id = session.get("perfil_id") or session.get("PerfilID") or (session.get("user") or {}).get("PerfilID")
        status_list = get_status_etapas_menu(cursor, "autorizacao_sus", perfil_id) or get_status_etapas_tela(cursor, "autorizacao_sus")
        print(f"[AUTORIZACAO_SUS] Status encontrados: {[s['StatusID'] for s in status_list]}")

        # Filtro APENAS SUS - filtra diretamente por ConvenioCod (não usa CASE)
        # Garante que apenas solicitações SUS apareçam nesta página
        base_where = "WHERE s.ConvenioCod IN (%s, %s, %s, %s)"
        base_params = [129, 130, 131, 132]
        print(f"[AUTORIZACAO_SUS] Filtro aplicado: APENAS ConvenioCod SUS (129,130,131,132)")

        # Aplica filtros adicionais
        def adicionar_filtro_in(campo, valores):
            nonlocal base_where, base_params
            if not valores:
                return
            placeholders_local = ",".join(["%s"] * len(valores))
            base_where += f" AND {campo} IN ({placeholders_local})"
            base_params.extend(valores)

        adicionar_filtro_in("s.MedicoNome", filtros_medico)
        adicionar_filtro_in("s.ConvenioNome", filtros_convenio)
        adicionar_filtro_in("s.EmpresaNome", filtros_empresa)
        
        # Filtro de marca não aplica aqui pois já estamos filtrando apenas SUS por ConvenioCod
        # Se filtros_marca foi selecionado e não contém SUS, bloqueia resultados
        if filtros_marca and 'SUS' not in filtros_marca:
            base_where += " AND 1=0"
            print(f"[AUTORIZACAO_SUS_CONTADORES] Filtro de marca não-SUS, bloqueando")
        
        if solicitacao_id:
            base_where += " AND s.SolicitacaoID = %s"
            base_params.append(solicitacao_id)

        if termo_busca:
            _sql_busca, _params_busca = _filtro_busca(termo_busca, "s", "s")
            base_where += _sql_busca
            base_params.extend(_params_busca)

        # Busca contadores de status - APENAS SUS
        try:
            # Primeiro, vamos verificar quantas solicitações SUS existem sem histórico
            query_sus_sem_historico = f"""
                SELECT COUNT(DISTINCT s.SolicitacaoID) AS total_sem_historico
                FROM solicitacoes s
                LEFT JOIN autorizacaostatushistorico h ON h.SolicitacaoID = s.SolicitacaoID
                {base_where}
                AND h.StatusHistoricoID IS NULL
            """
            cursor.execute(query_sus_sem_historico, base_params)
            sem_historico = cursor.fetchone()
            print(f"[AUTORIZACAO_SUS] Solicitações SUS sem histórico: {sem_historico.get('total_sem_historico', 0) if sem_historico else 0}")
            
            query_contadores = f"""
                SELECT h_atual.StatusID AS StatusID, COUNT(DISTINCT s.SolicitacaoID) AS total
                FROM solicitacoes s
                INNER JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                INNER JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where}
                GROUP BY h_atual.StatusID
            """
            print(f"[AUTORIZACAO_SUS] Query contadores completa:\n{query_contadores}")
            print(f"[AUTORIZACAO_SUS] Params contadores: {base_params}")
            cursor.execute(query_contadores, base_params)
            resultados = cursor.fetchall()
            print(f"[AUTORIZACAO_SUS] Resultados brutos dos contadores: {resultados}")
            status_counts = {}
            for row in resultados:
                try:
                    status_id = int(row["StatusID"]) if row["StatusID"] is not None else None
                    total = int(row["total"]) if row["total"] is not None else 0
                    if status_id is not None:
                        status_counts[status_id] = total
                        print(f"[AUTORIZACAO_SUS] Contador processado: StatusID={status_id}, total={total}")
                except (ValueError, TypeError) as e:
                    print(f"[AUTORIZACAO_SUS] Erro ao processar contador: {e}, row={row}")
                    continue
            # Garante que todos os status da lista tenham contador (mesmo que 0)
            for status in status_list:
                try:
                    status_id = int(status["StatusID"])
                    if status_id not in status_counts:
                        status_counts[status_id] = 0
                except (ValueError, TypeError, KeyError) as e:
                    print(f"[AUTORIZACAO_SUS] Erro ao processar status da lista: {e}, status={status}")
                    continue
            print(f"[AUTORIZACAO_SUS] Contadores finais: {status_counts}")
        except Exception as e:
            print(f"[AUTORIZACAO_SUS] ERRO na query de contadores: {e}")
            import traceback
            traceback.print_exc()
            status_counts = {}

        # Determina status inicial
        # IMPORTANTE: Para requisições AJAX (partial), SEMPRE respeita o status_id solicitado, mesmo que tenha 0 cards
        # Para requisições normais (não partial), usa a lógica de "primeiro status com cards"
        status_id_final = None
        
        if status_id is not None:
            try:
                status_id_solicitado = int(status_id)
                count = status_counts.get(status_id_solicitado, 0)
                print(f"[AUTORIZACAO_SUS] Status ID da requisição: {status_id_solicitado}, tem {count} cards, is_partial={is_partial}")
                
                if is_partial:
                    # Para requisições AJAX, SEMPRE usa o status solicitado, mesmo se tiver 0 cards
                    # Isso permite que o frontend controle qual aba está ativa
                    status_id_final = status_id_solicitado
                    print(f"[AUTORIZACAO_SUS] ✅ Requisição AJAX: usando status {status_id_final} solicitado (mesmo que tenha {count} cards)")
                else:
                    # Para requisições normais, só usa se tiver cards
                    if count > 0:
                        status_id_final = status_id_solicitado
                        print(f"[AUTORIZACAO_SUS] ✅ Status {status_id_final} solicitado tem {count} cards - usando este status")
                    else:
                        print(f"[AUTORIZACAO_SUS] ⚠️ Status {status_id_solicitado} solicitado não tem cards - procurando primeiro status com cards")
                        status_id_final = None  # Força busca do primeiro com cards
            except ValueError:
                status_id_final = None
        
        # Se não há status_id válido (ou o solicitado não tem cards E não é partial), procura primeiro status com cards
        if status_id_final is None and not is_partial:
            print(f"[AUTORIZACAO_SUS] Determinando status inicial...")
            print(f"[AUTORIZACAO_SUS] status_counts disponíveis: {status_counts}")
            print(f"[AUTORIZACAO_SUS] status_list ordem: {[s['StatusID'] for s in status_list]}")
            
            # Procura primeiro status que tem cards > 0
            for status in status_list:
                status_id_candidate = int(status["StatusID"])
                count = status_counts.get(status_id_candidate, 0)
                print(f"[AUTORIZACAO_SUS] Verificando status {status_id_candidate}: count={count}")
                if count > 0:
                    status_id_final = status_id_candidate
                    print(f"[AUTORIZACAO_SUS] ✅ Status inicial selecionado: {status_id_final} (tem {count} cards)")
                    break
            
            # Se nenhum status tem cards, usa o primeiro da lista (como autorizacao_orientador)
            if status_id_final is None:
                status_id_final = status_list[0]["StatusID"] if status_list else None
                print(f"[AUTORIZACAO_SUS] ⚠️ Nenhum status com cards encontrado, usando primeiro da lista: {status_id_final}")
        elif is_partial and status_id_final is None:
            # Se é partial mas não há status_id válido, usa o primeiro da lista
            status_id_final = status_list[0]["StatusID"] if status_list else None
            print(f"[AUTORIZACAO_SUS] ⚠️ Requisição AJAX sem status_id válido, usando primeiro da lista: {status_id_final}")
        
        if solicitacao_id:
            status_id_final = None
            print(f"[AUTORIZACAO_SUS] solicitacao_id presente, removendo filtro de status")

        base_where_status = base_where
        base_params_status = [*base_params]
        
        # CRÍTICO: Garante que status_id_final está definido para requisições AJAX
        if is_partial and status_id_final is None and status_id is not None:
            try:
                status_id_final = int(status_id)
                print(f"[AUTORIZACAO_SUS] ⚠️ status_id_final era None mas status_id={status_id} foi fornecido - usando {status_id_final}")
            except ValueError:
                pass
        
        # IMPORTANTE: SEMPRE aplica o filtro de status quando status_id_final está definido
        # Isso garante que apenas cards do status correto sejam retornados
        if status_id_final is not None:
            # Verifica se o filtro já não está presente (evita duplicação)
            if "h_atual.StatusID" not in base_where_status:
                base_where_status += " AND h_atual.StatusID = %s"
                base_params_status.append(status_id_final)
            else:
                print(f"[AUTORIZACAO_SUS] ⚠️ Filtro de StatusID já presente em base_where_status")
            
            print(f"[AUTORIZACAO_SUS] ✅ base_where_status com filtro de status ({status_id_final}):\n{base_where_status}")
            print(f"[AUTORIZACAO_SUS] ✅ base_params_status ({len(base_params_status)} params): {base_params_status}")
            print(f"[AUTORIZACAO_SUS] ✅ Verificação: status_id_final={status_id_final}, tipo={type(status_id_final)}")
        else:
            # Se não há status_id_final, não deve retornar cards (ou retorna vazio)
            print(f"[AUTORIZACAO_SUS] ⚠️ base_where_status SEM filtro de status - isso não deveria acontecer!")
            print(f"[AUTORIZACAO_SUS] status_id da requisição: {status_id}")
            print(f"[AUTORIZACAO_SUS] is_partial: {is_partial}")
            print(f"[AUTORIZACAO_SUS] base_where_status: {base_where_status}")
            print(f"[AUTORIZACAO_SUS] base_params_status: {base_params_status}")
            print(f"[AUTORIZACAO_SUS] status_counts disponíveis: {status_counts}")
            print(f"[AUTORIZACAO_SUS] status_list: {[s['StatusID'] for s in status_list]}")
            # Para requisições AJAX sem status_id_final, retorna vazio
            if is_partial:
                print(f"[AUTORIZACAO_SUS] ⚠️ Requisição AJAX sem status_id_final - retornando vazio")
                return jsonify({
                    "html": "<p style='text-align:center;padding:20px;color:#666;'>Nenhum card encontrado para este status.</p>",
                    "page": 1,
                    "total_pages": 1,
                    "total_registros": 0,
                    "cards_na_pagina": 0,
                    "filters": {}
                })

        filtros_disponiveis = _buscar_filtros_distintos(
            cursor, base_where_status, base_params_status, marcas_permitidas
        )

        # Query total - APENAS SUS
        try:
            query_total = f"""
                SELECT COUNT(DISTINCT s.SolicitacaoID) AS total
                FROM solicitacoes s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
            """
            print(f"[AUTORIZACAO_SUS] ========== QUERY TOTAL ==========")
            print(f"[AUTORIZACAO_SUS] Query total completa:\n{query_total}")
            print(f"[AUTORIZACAO_SUS] Params total ({len(base_params_status)}): {base_params_status}")
            print(f"[AUTORIZACAO_SUS] status_id_final: {status_id_final}")
            print(f"[AUTORIZACAO_SUS] is_partial: {is_partial}")
            print(f"[AUTORIZACAO_SUS] =================================")
            cursor.execute(query_total, base_params_status)
            resultado_total = cursor.fetchone()
            total_registros = (resultado_total or {}).get("total", 0) or 0
            total_paginas = max((total_registros + per_page - 1) // per_page, 1)
            print(f"[AUTORIZACAO_SUS] ✅ Total registros encontrados: {total_registros} (esperado pelo contador: {status_counts.get(status_id_final, 'N/A') if status_id_final else 'N/A'})")
            
            # Validação: se o contador diz que tem cards mas a query retorna 0, há problema
            if status_id_final and status_counts.get(status_id_final, 0) > 0 and total_registros == 0:
                print(f"[AUTORIZACAO_SUS] ⚠️ INCONSISTÊNCIA: Contador diz que StatusID={status_id_final} tem {status_counts.get(status_id_final)} cards, mas query retornou 0!")
                print(f"[AUTORIZACAO_SUS] Verificando se há problema na query ou nos parâmetros...")
                
                # Testa com a mesma estrutura da query de contadores mas com filtro de status
                query_teste_status = f"""
                    SELECT COUNT(DISTINCT s.SolicitacaoID) AS total
                    FROM solicitacoes s
                    INNER JOIN (
                        SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                        FROM autorizacaostatushistorico
                        GROUP BY SolicitacaoID
                    ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                    INNER JOIN autorizacaostatushistorico h_atual 
                        ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                    LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                    {base_where} AND h_atual.StatusID = %s
                """
                params_teste = [*base_params, status_id_final]
                print(f"[AUTORIZACAO_SUS] Query teste (mesma estrutura de contadores):\n{query_teste_status}")
                print(f"[AUTORIZACAO_SUS] Params teste: {params_teste}")
                cursor.execute(query_teste_status, params_teste)
                resultado_teste = cursor.fetchone()
                total_teste = (resultado_teste or {}).get("total", 0) or 0
                print(f"[AUTORIZACAO_SUS] Resultado do teste: {total_teste} cards")
                
                if total_teste > 0:
                    print(f"[AUTORIZACAO_SUS] ✅ Query teste encontrou {total_teste} cards! O problema está na query_total original.")
                    # Usa o resultado do teste
                    total_registros = total_teste
                    total_paginas = max((total_registros + per_page - 1) // per_page, 1)
                else:
                    print(f"[AUTORIZACAO_SUS] ❌ Query teste também retornou 0. Verificando diferenças...")
        except Exception as e:
            print(f"[AUTORIZACAO_SUS] ERRO na query de total: {e}")
            total_registros = 0
            total_paginas = 1

        # Query IDs paginados - APENAS SUS
        try:
            # Primeiro, vamos testar usando a mesma estrutura da query de contadores mas filtrando por status
            # Isso vai nos ajudar a identificar se o problema está na estrutura ou nos parâmetros
            query_ids_test = f"""
                SELECT DISTINCT s.SolicitacaoID, h_atual.StatusID
                FROM solicitacoes s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
            """
            print(f"[AUTORIZACAO_SUS] ========== DEBUG QUERY IDs TESTE ==========")
            print(f"[AUTORIZACAO_SUS] Query IDs TESTE (sem LIMIT):\n{query_ids_test}")
            print(f"[AUTORIZACAO_SUS] Params IDs TESTE: {base_params_status}")
            print(f"[AUTORIZACAO_SUS] base_where_status usado: {base_where_status}")
            print(f"[AUTORIZACAO_SUS] ===========================================")
            cursor.execute(query_ids_test, base_params_status)
            ids_test = cursor.fetchall()
            print(f"[AUTORIZACAO_SUS] IDs TESTE retornados: {len(ids_test)} registros")
            if ids_test:
                print(f"[AUTORIZACAO_SUS] Primeiros 5 IDs TESTE: {ids_test[:5]}")
            else:
                print(f"[AUTORIZACAO_SUS] ⚠️ NENHUM ID RETORNADO NA QUERY TESTE!")
                # Vamos tentar com base_where (sem filtro de status) para comparar
                query_ids_test_base = f"""
                    SELECT DISTINCT s.SolicitacaoID, h_atual.StatusID
                    FROM solicitacoes s
                    JOIN (
                        SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                        FROM autorizacaostatushistorico
                        GROUP BY SolicitacaoID
                    ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                    JOIN autorizacaostatushistorico h_atual 
                        ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                    LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                    {base_where}
                """
                print(f"[AUTORIZACAO_SUS] Testando com base_where (sem filtro status):\n{query_ids_test_base}")
                print(f"[AUTORIZACAO_SUS] Params base_where: {base_params}")
                cursor.execute(query_ids_test_base, base_params)
                ids_test_base = cursor.fetchall()
                print(f"[AUTORIZACAO_SUS] IDs com base_where retornados: {len(ids_test_base)} registros")
                if ids_test_base:
                    print(f"[AUTORIZACAO_SUS] Primeiros 5 IDs com base_where: {ids_test_base[:5]}")
                    # Agora vamos filtrar manualmente por status
                    ids_filtrados = [r for r in ids_test_base if r.get("StatusID") == status_id_final]
                    print(f"[AUTORIZACAO_SUS] IDs filtrados por status {status_id_final}: {len(ids_filtrados)} registros")
            
            # Agora a query com paginação
            # IMPORTANTE: Seleciona apenas SolicitacaoID (sem StatusID) para evitar duplicatas
            # O StatusID já está filtrado no WHERE através de base_where_status
            # Para SUS, só mostra solicitações que já têm histórico de autorização (faz sentido para página de autorização)
            query_ids = f"""
                SELECT DISTINCT s.SolicitacaoID
                FROM solicitacoes s
                INNER JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                INNER JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                {base_where_status}
                ORDER BY COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) ASC, s.SolicitacaoID ASC
                LIMIT %s OFFSET %s
            """
            print(f"[AUTORIZACAO_SUS] ========== QUERY IDs COM STATUS ==========")
            print(f"[AUTORIZACAO_SUS] Query IDs completa:\n{query_ids}")
            print(f"[AUTORIZACAO_SUS] Params IDs: {base_params_status + [per_page, offset]}")
            print(f"[AUTORIZACAO_SUS] base_where_status: {base_where_status}")
            print(f"[AUTORIZACAO_SUS] ===========================================")
            cursor.execute(query_ids, [*base_params_status, per_page, offset])
            resultados_ids = cursor.fetchall()
            # Extrai apenas os IDs
            ids = [r["SolicitacaoID"] for r in resultados_ids]
            print(f"[AUTORIZACAO_SUS] IDs retornados: {len(ids)} IDs - {ids[:10] if ids else 'nenhum'}")
            if resultados_ids:
                print(f"[AUTORIZACAO_SUS] Primeiros 5 IDs: {[r['SolicitacaoID'] for r in resultados_ids[:5]]}")
            else:
                # Vamos testar sem o filtro de status para ver o que retorna
                query_ids_sem_status = f"""
                    SELECT DISTINCT s.SolicitacaoID, h_atual.StatusID
                    FROM solicitacoes s
                    JOIN (
                        SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                        FROM autorizacaostatushistorico
                        GROUP BY SolicitacaoID
                    ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                    JOIN autorizacaostatushistorico h_atual 
                        ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                    LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                    {base_where}
                    ORDER BY h_atual.StatusID, s.SolicitacaoID ASC
                    LIMIT 50
                """
                print(f"[AUTORIZACAO_SUS] Testando query SEM filtro de status para debug:")
                cursor.execute(query_ids_sem_status, base_params)
                resultados_sem_status = cursor.fetchall()
                print(f"[AUTORIZACAO_SUS] Resultados sem filtro de status: {len(resultados_sem_status)} registros")
                if resultados_sem_status:
                    # Agrupa por StatusID para ver quantos de cada
                    status_counts_debug = {}
                    for r in resultados_sem_status:
                        status_id_debug = r.get('StatusID')
                        status_counts_debug[status_id_debug] = status_counts_debug.get(status_id_debug, 0) + 1
                    print(f"[AUTORIZACAO_SUS] Distribuição por StatusID (sem filtro): {status_counts_debug}")
                    # Mostra os que têm StatusID = 4
                    ids_status_4 = [r['SolicitacaoID'] for r in resultados_sem_status if r.get('StatusID') == 4]
                    print(f"[AUTORIZACAO_SUS] IDs com StatusID = 4 (sem filtro): {ids_status_4}")
        except Exception as e:
            print(f"[AUTORIZACAO_SUS] ERRO na query de IDs: {e}")
            ids = []

        # Query detalhes - APENAS SUS
        rows = []
        print(f"[AUTORIZACAO_SUS] ========== QUERY DETALHES ==========")
        print(f"[AUTORIZACAO_SUS] IDs para buscar detalhes: {len(ids)} IDs")
        print(f"[AUTORIZACAO_SUS] Primeiros 5 IDs: {ids[:5] if ids else 'nenhum'}")
        print(f"[AUTORIZACAO_SUS] status_id_final: {status_id_final}")
        if ids:
            # Obtém usuario_id para a query de lembretes
            usuario_id = (
                session.get("UsuarioID")
                or session.get("usuario_id")
                or (session.get("user") or {}).get("UsuarioID")
            )
            if not usuario_id:
                print("[AUTORIZACAO_SUS] AVISO: UsuarioID não encontrado na sessão")
                usuario_id = None
            
            ids_placeholders = ",".join(["%s"] * len(ids))
            # IMPORTANTE: Garante que o filtro de StatusID está incluído no detail_where
            # CRÍTICO: base_where_status já inclui o filtro de StatusID quando status_id_final não é None
            # Mas vamos garantir explicitamente que o filtro está presente na query de detalhes
            detail_where = f"{base_where_status} AND s.SolicitacaoID IN ({ids_placeholders})"
            detail_params = [*base_params_status] + ids
            
            # VALIDAÇÃO ADICIONAL: Garante que o filtro de StatusID está presente
            if status_id_final is not None and "h_atual.StatusID" not in detail_where:
                print(f"[AUTORIZACAO_SUS] ⚠️ ATENÇÃO: Filtro de StatusID não encontrado em detail_where, adicionando explicitamente")
                detail_where += " AND h_atual.StatusID = %s"
                detail_params = [*base_params_status, status_id_final] + ids
            print(f"[AUTORIZACAO_SUS] Query detalhes WHERE completo: {detail_where}")
            print(f"[AUTORIZACAO_SUS] Params detalhes ({len(detail_params)}): {detail_params[:10]}...")
            print(f"[AUTORIZACAO_SUS] StatusID esperado na query: {status_id_final}")
            print(f"[AUTORIZACAO_SUS] UsuarioID: {usuario_id}")
            query = f"""
                SELECT 
                    COALESCE(a.AutorizacaoID, NULL) AS AutorizacaoID, s.SolicitacaoID, h_atual.StatusID AS StatusID, sa.StatusNome,
                    s.PacienteID, s.PacienteNome, s.PacienteTelefone,
                    s.MedicoNome, s.ConvenioCod, s.ConvenioNome, s.EmpresaNome, s.Marca,
                    s.SolicitacaoProcedID, s.ProcedimentoNome, s.Lateralidade,
                    s.DataCirurgia,
                    s.CIR_HoraIni,
                    s.CIR_HoraFim,
                    L.LembreteID,
                    L.DataHora AS LembreteDataHora,
                    L.Mensagem AS LembreteMensagem,
                    h_atual.StatusHistoricoID,
                    h_atual.DataRegistro AS DataStatusAtual,
                    COALESCE(TIMESTAMPDIFF(SECOND, h_atual.DataRegistro, NOW()), 0) AS DuracaoAtualSegundos,
                    COALESCE(a.Comentario, '') AS Comentario,
                    COALESCE(c.comentarios_count, 0) AS ComentariosCount,
                    TIMESTAMPDIFF(SECOND, h_primeiro.DataRegistro, NOW()) AS TempoTotalSegundos
                FROM solicitacoes s
                LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
                LEFT JOIN (
                    SELECT LembreteID, UsuarioID, SolicitacaoID, DataHora, Mensagem
                    FROM lembretes_autorizacao
                    WHERE Concluido = 0
                ) L ON L.SolicitacaoID = s.SolicitacaoID AND L.UsuarioID = %s
                JOIN (
                    SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
                JOIN autorizacaostatushistorico h_atual 
                    ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
                JOIN statusautorizacao sa ON sa.StatusID = h_atual.StatusID
                JOIN (
                    SELECT SolicitacaoID, MIN(DataRegistro) AS DataRegistro
                    FROM autorizacaostatushistorico
                    GROUP BY SolicitacaoID
                ) AS h_primeiro ON h_primeiro.SolicitacaoID = s.SolicitacaoID
                LEFT JOIN (
                    SELECT StatusHistoricoID, COUNT(*) AS comentarios_count
                    FROM statuscomentario
                    GROUP BY StatusHistoricoID
                ) c ON c.StatusHistoricoID = h_atual.StatusHistoricoID
                {detail_where}
                ORDER BY DuracaoAtualSegundos ASC, s.SolicitacaoID ASC
            """
            # Usa detail_params que já inclui os parâmetros SUS se necessário
            # Se usuario_id for None, usa 0 ou NULL (ajuste conforme necessário)
            usuario_id_param = usuario_id if usuario_id else 0
            params = [usuario_id_param] + detail_params
            print(f"[AUTORIZACAO_SUS] Executando query detalhes com {len(params)} parâmetros")
            print(f"[AUTORIZACAO_SUS] Primeiros 5 params: {params[:5]}")
            cursor.execute(query, params)
            rows = cursor.fetchall()
            print(f"[AUTORIZACAO_SUS] Query retornou {len(rows)} linhas")
            # Debug: verifica StatusID dos primeiros resultados
            status_id_esperado = status_id_final if status_id_final else None
            print(f"[AUTORIZACAO_SUS] StatusID esperado na query: {status_id_esperado}")
            if rows:
                print(f"[AUTORIZACAO_SUS] Primeiros 5 resultados detalhes - StatusID: {[(r.get('SolicitacaoID'), r.get('StatusID')) for r in rows[:5]]}")
                # Verifica se há StatusIDs diferentes do esperado
                if status_id_esperado:
                    status_ids_encontrados = [r.get('StatusID') for r in rows if r.get('StatusID') != status_id_esperado]
                    if status_ids_encontrados:
                        print(f"[AUTORIZACAO_SUS] ⚠️ ATENÇÃO: Encontrados StatusIDs diferentes do esperado ({status_id_esperado}): {set(status_ids_encontrados)}")
                        print(f"[AUTORIZACAO_SUS] Total de linhas antes do filtro: {len(rows)}")
                        # FILTRA APENAS OS REGISTROS COM STATUSID CORRETO ANTES DE PROCESSAR
                        print(f"[AUTORIZACAO_SUS] 🔧 Filtrando linhas - removendo {len(status_ids_encontrados)} linhas com StatusID incorreto")
                        rows = [r for r in rows if r.get('StatusID') == status_id_esperado]
                        print(f"[AUTORIZACAO_SUS] ✅ Após filtro: {len(rows)} linhas com StatusID correto")
                    else:
                        print(f"[AUTORIZACAO_SUS] ✅ Todas as {len(rows)} linhas têm StatusID correto ({status_id_esperado})")
                else:
                    print(f"[AUTORIZACAO_SUS] ⚠️ status_id_esperado é None - não aplicando filtro de StatusID")
            else:
                print(f"[AUTORIZACAO_SUS] ⚠️ Query retornou 0 linhas - verificar se há problema na query ou nos parâmetros")

        def format_hhmm(v):
            if not v or len(v) != 4:
                return "-"
            return f"{v[:2]}:{v[2:]}"

        autorizacoes_dict = {}
        status_id_esperado = status_id_final if status_id_final else None
        print(f"[AUTORIZACAO_SUS] Processando {len(rows)} linhas com status_id_esperado={status_id_esperado}")
        # Nota: Não precisamos validar novamente aqui, pois já filtramos acima se necessário
        for r in rows:
                
            key = r["SolicitacaoID"]
            duracao_atual = formatar_segundos(r.get("DuracaoAtualSegundos", 0))
            procedimento = r.get("ProcedimentoNome")

            if key not in autorizacoes_dict:
                autorizacoes_dict[key] = {
                    "AutorizacaoID": r.get("AutorizacaoID"),
                    "SolicitacaoID": r["SolicitacaoID"],
                    "StatusHistoricoID": r.get("StatusHistoricoID"),
                    "StatusID": r["StatusID"],
                    "StatusNome": r["StatusNome"],
                    "PacienteID": r["PacienteID"],
                    "PacienteNome": r["PacienteNome"],
                    "PacienteTelefone": r.get("PacienteTelefone", ""),
                    "MedicoNome": r["MedicoNome"],
                    "ConvenioCod": r.get("ConvenioCod"),
                    "ConvenioNome": r["ConvenioNome"],
                    "EmpresaNome": r["EmpresaNome"],
                    "Marca": r["Marca"],
                    "Procedimentos": [procedimento] if procedimento else [],
                    "_ProcIDs": ({r["SolicitacaoProcedID"]}
                                 if procedimento and r.get("SolicitacaoProcedID") is not None
                                 else set()),
                    "Comentario": r.get("Comentario", ""),
                    "Lateralidade": r.get("Lateralidade", ""),
                    "DataRegistro": r.get("DataStatusAtual").strftime('%d/%m/%Y %H:%M') if r.get("DataStatusAtual") else "",
                    "DataCirurgia": (
                        r.get("DataCirurgia").strftime('%d/%m/%Y')
                        if r.get("DataCirurgia") else "-"
                    ),
                    "HoraInicio": format_hhmm(r.get("CIR_HoraIni", "")),
                    "HoraFim": format_hhmm(r.get("CIR_HoraFim", "")),
                    "ComentariosCount": r.get("ComentariosCount", 0),
                    "DuracaoAtual": duracao_atual,
                    "DuracaoAtualSegundos": r.get("DuracaoAtualSegundos", 0) or 0,
                    "LembreteID": r.get("LembreteID"),
                    "LembreteDataHora": r.get("LembreteDataHora"),
                    "LembreteMensagem": r.get("LembreteMensagem")
                }
            else:
                if procedimento and procedimento not in autorizacoes_dict[key]["Procedimentos"]:
                    autorizacoes_dict[key]["Procedimentos"].append(procedimento)

        cards = list(autorizacoes_dict.values())
        cards.sort(key=lambda a: (int(a.get("DuracaoAtualSegundos") or 0), str(a.get("SolicitacaoID") or "")))
        
        print(f"[AUTORIZACAO_SUS] Processamento completo: {len(rows)} linhas → {len(cards)} cards")
        
        # CRÍTICO: SEMPRE filtra cards por StatusID quando status_id_final está definido
        # Isso garante que apenas cards do status correto sejam retornados, mesmo que a query tenha retornado resultados incorretos
        status_id_esperado = status_id_final if status_id_final else None
        if status_id_esperado is not None:
            cards_antes = len(cards)
            # Converte status_id_esperado para int para comparação correta
            status_id_esperado_int = int(status_id_esperado)
            cards_filtrados = []
            cards_removidos_list = []
            
            for c in cards:
                card_status_id = c.get('StatusID')
                # Converte para int se necessário
                if isinstance(card_status_id, str):
                    try:
                        card_status_id = int(card_status_id)
                    except ValueError:
                        print(f"[AUTORIZACAO_SUS] ⚠️ Card com StatusID inválido (string): {card_status_id}")
                        cards_removidos_list.append(c)
                        continue
                
                if card_status_id == status_id_esperado_int:
                    cards_filtrados.append(c)
                else:
                    cards_removidos_list.append(c)
            
            cards = cards_filtrados
            cards_removidos = cards_antes - len(cards)
            
            if cards_removidos > 0:
                print(f"[AUTORIZACAO_SUS] ⚠️ FILTRO APLICADO: Removidos {cards_removidos} cards com StatusID incorreto (esperado: {status_id_esperado_int})")
                if cards_removidos_list:
                    status_ids_removidos = [c.get('StatusID') for c in cards_removidos_list[:5]]
                    print(f"[AUTORIZACAO_SUS] StatusIDs removidos (primeiros 5): {status_ids_removidos}")
                print(f"[AUTORIZACAO_SUS] ✅ Após filtro: {len(cards)} cards com StatusID correto")
            else:
                print(f"[AUTORIZACAO_SUS] ✅ Todos os {len(cards)} cards têm StatusID correto ({status_id_esperado_int})")
            
            # Debug: mostra StatusIDs dos cards finais
            if cards:
                status_ids_finais = [c.get('StatusID') for c in cards]
                status_ids_unicos = set(status_ids_finais)
                if len(status_ids_unicos) > 1 or (len(status_ids_unicos) == 1 and status_id_esperado_int not in status_ids_unicos):
                    print(f"[AUTORIZACAO_SUS] ⚠️ ERRO CRÍTICO: Cards finais têm StatusIDs incorretos: {status_ids_unicos} (esperado: {status_id_esperado_int})")
                else:
                    print(f"[AUTORIZACAO_SUS] ✅ Validação OK: Todos os {len(cards)} cards têm StatusID={status_id_esperado_int}")
            elif cards_antes > 0:
                print(f"[AUTORIZACAO_SUS] ⚠️ ATENÇÃO: Todos os {cards_antes} cards foram removidos pelo filtro! Verificar query.")
        else:
            print(f"[AUTORIZACAO_SUS] ⚠️ status_id_esperado é None - não aplicando filtro de StatusID")

        medicos = filtros_disponiveis.get("medicos", [])
        convenios = filtros_disponiveis.get("convenios", [])
        empresas = filtros_disponiveis.get("empresas", [])
        marcas = filtros_disponiveis.get("marcas", [])

        query_string = request.query_string.decode('utf-8')

        cursor.close()
        conn.close()

        # Se for requisição AJAX (partial), retorna JSON
        if is_partial:
            print(f"[AUTORIZACAO_SUS] Retornando página {page}/{total_paginas} | Cards nesta página: {len(cards)} | Total registros: {total_registros}")
            # Renderiza HTML mesmo se não houver cards (para manter estrutura)
            try:
                html_content = render_template("partials/autorizacao_cards.html", autorizacoes=cards)
                print(f"[AUTORIZACAO_SUS] HTML renderizado: {len(html_content)} caracteres")
                if not html_content or not html_content.strip():
                    html_content = "<p style='text-align:center;padding:20px;color:#666;'>Nenhum card encontrado para este status.</p>"
                    print(f"[AUTORIZACAO_SUS] HTML vazio, usando mensagem padrão")
            except Exception as e:
                print(f"[AUTORIZACAO_SUS] ERRO ao renderizar template: {e}")
                import traceback
                traceback.print_exc()
                html_content = "<p style='text-align:center;padding:20px;color:#e74c3c;'>Erro ao renderizar cards. Por favor, recarregue a página.</p>"
            
            return jsonify({
                "html": html_content,
                "page": page,
                "total_pages": total_paginas,
                "total_registros": total_registros,
                "cards_na_pagina": len(cards),
                "filters": {
                    "medicos": medicos,
                    "convenios": convenios,
                    "empresas": empresas,
                    "marcas": marcas
                }
            })

        # IMPORTANTE: Só passa status_id para o template se o status tem cards
        # Isso garante que o template sempre marque uma aba com cards como ativa
        status_id_para_template = None
        if status_id_final is not None:
            count = status_counts.get(status_id_final, 0)
            if count > 0:
                status_id_para_template = status_id_final
                print(f"[AUTORIZACAO_SUS] ✅ Passando status_id={status_id_para_template} para template (tem {count} cards)")
            else:
                print(f"[AUTORIZACAO_SUS] ⚠️ Não passando status_id para template - status {status_id_final} não tem cards")
        
        print(f"[AUTORIZACAO_SUS] status_id_final: {status_id_final}, status_id_para_template: {status_id_para_template}")
        print(f"[AUTORIZACAO_SUS] 📦 Cards sendo passados para template: {len(cards)} cards")
        if cards:
            print(f"[AUTORIZACAO_SUS] Primeiros 3 cards StatusIDs: {[c.get('StatusID') for c in cards[:3]]}")
        else:
            print(f"[AUTORIZACAO_SUS] ⚠️ NENHUM CARD sendo passado para o template!")
            print(f"[AUTORIZACAO_SUS] status_counts: {status_counts}")
            print(f"[AUTORIZACAO_SUS] status_id_final: {status_id_final}")
            print(f"[AUTORIZACAO_SUS] total_registros: {total_registros}")
        
        return render_template('autorizacao_sus.html',
                             autorizacoes=cards,
                             status_list=status_list,
                             total_solicitacoes=total_registros,
                             status_counts=status_counts,
                             status_id=status_id_para_template,
                             pagina_atual=page,
                             total_paginas=total_paginas,
                             per_page=per_page,
                             query_string=query_string,
                             medicos=medicos,
                             convenios=convenios,
                             empresas=empresas,
                             marcas=marcas)

    except Exception as e:
        print(f"[ERRO] Erro em autorizacao_sus: {e}")
        import traceback
        traceback.print_exc()
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        
        # Se for requisição AJAX, retorna JSON com erro
        is_partial = request.args.get("partial") == "1"
        if is_partial:
            return jsonify({
                "error": f"Erro ao carregar autorização SUS: {str(e)}",
                "html": "<p style='text-align:center;padding:20px;color:#e74c3c;'>Erro ao carregar cards. Por favor, recarregue a página.</p>"
            }), 500
        
        flash(f"Erro ao carregar autorização SUS: {str(e)}", "error")
        # Redireciona de volta para autorização SUS, não para agenda
        return redirect(url_for('autorizacao.autorizacao_sus'))


@bp.route("/autorizacao_sus/contadores", methods=["GET"])
@login_required
@perfil_required("Autorizacao")
@menu_required("autorizacao_sus")
def autorizacao_sus_contadores():
    """Redireciona para autorizacao_sus_orientador/contadores"""
    return redirect(url_for('autorizacao.autorizacao_sus_orientador_contadores'))
    """Endpoint para buscar contadores de status SUS"""
    try:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)

        marcas_permitidas = session.get('marcas_permitidas', [])
        if not marcas_permitidas:
            return jsonify({"status_counts": {}})

        termo_busca, filtros_medico, filtros_convenio, filtros_empresa, filtros_marca = _extrair_filtros_request()

        # Filtro APENAS SUS - filtra diretamente por ConvenioCod
        base_where = "WHERE s.ConvenioCod IN (%s, %s, %s, %s)"
        base_params = [129, 130, 131, 132]
        print(f"[AUTORIZACAO_SUS_CONTADORES] Filtro: APENAS ConvenioCod SUS")

        def adicionar_filtro_in(campo, valores):
            nonlocal base_where, base_params
            if not valores:
                return
            placeholders_local = ",".join(["%s"] * len(valores))
            base_where += f" AND {campo} IN ({placeholders_local})"
            base_params.extend(valores)

        adicionar_filtro_in("s.MedicoNome", filtros_medico)
        adicionar_filtro_in("s.ConvenioNome", filtros_convenio)
        adicionar_filtro_in("s.EmpresaNome", filtros_empresa)
        
        # Filtro de marca não aplica aqui pois já estamos filtrando apenas SUS por ConvenioCod
        # Se filtros_marca foi selecionado e não contém SUS, bloqueia resultados
        if filtros_marca and 'SUS' not in filtros_marca:
            base_where += " AND 1=0"
            print(f"[AUTORIZACAO_SUS_CONTADORES] Filtro de marca não-SUS, bloqueando")

        if termo_busca:
            _sql_busca, _params_busca = _filtro_busca(termo_busca, "s", "s")
            base_where += _sql_busca
            base_params.extend(_params_busca)

        query_contadores = f"""
            SELECT h_atual.StatusID AS StatusID, COUNT(DISTINCT s.SolicitacaoID) AS total
            FROM solicitacoes s
            JOIN (
                SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxStatusHistoricoID
                FROM autorizacaostatushistorico
                GROUP BY SolicitacaoID
            ) AS UltimoStatus ON UltimoStatus.SolicitacaoID = s.SolicitacaoID
            JOIN autorizacaostatushistorico h_atual 
                ON h_atual.StatusHistoricoID = UltimoStatus.MaxStatusHistoricoID
            LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
            {base_where}
            GROUP BY h_atual.StatusID
        """
        cursor.execute(query_contadores, base_params)
        resultados = cursor.fetchall()
        status_counts = {}
        for row in resultados:
            try:
                status_id = int(row["StatusID"]) if row["StatusID"] is not None else None
                total = int(row["total"]) if row["total"] is not None else 0
                if status_id is not None:
                    status_counts[status_id] = total
            except (ValueError, TypeError) as e:
                print(f"[AUTORIZACAO_SUS_CONTADORES] Erro ao processar contador: {e}, row={row}")
                continue
        # Garante que todos os status SUS tenham contador (mesmo que 0)
        # IMPORTANTE: Inclui StatusID=2 (Solicitada) que é o status inicial
        sus_status_ids = [2, 4, 5, 9, 25, 26, 14, 15]
        for status_id in sus_status_ids:
            if status_id not in status_counts:
                status_counts[status_id] = 0
        print(f"[AUTORIZACAO_SUS_CONTADORES] Contadores obtidos: {status_counts}")

        cursor.close()
        conn.close()

        return jsonify({"status_counts": status_counts})

    except Exception as e:
        print(f"[ERRO] Erro em autorizacao_sus_contadores: {e}")
        import traceback
        traceback.print_exc()
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        return jsonify({"status_counts": {}})


# ==========================================================
# 🔹 Fluxo de Autorização — Autorização + Orientador numa tela só
# ==========================================================
# As etapas viram FASES (o caminho da guia) e, dentro de cada fase, as etapas.
# Com as duas telas somadas são ~20 etapas; numa fila de abas só, metade ficava
# fora da vista. Duas linhas curtas — "onde no caminho" e "em qual etapa" —
# mostram tudo sem rolar. Etapa fora destas listas cai em "Outras".
FASES_FLUXO = [
    ("entrada", "Entrada e documentação", (1, 2, 3, 4, 38, 5, 25, 28, 29, 30)),
    ("operadora", "Na operadora", (6, 7, 8, 21, 22, 31, 13, 19)),
    ("autorizadas", "Autorizadas", (39, 9, 10, 32, 23, 33, 34)),
    ("agendamento", "Agendamento", (12, 14, 40, 20, 18, 26)),
    ("encerradas", "Encerradas", (15, 16, 17, 11, 24, 37)),
]


def _etapas_fluxo(cursor, perfil_id):
    """Etapas das duas telas (Autorização e Orientador), sem repetir, e as fases.

    Todo perfil que abre o Fluxo vê TODAS as etapas das duas telas (pedido de
    04/12/2026): antes cada perfil via só as do seu menu de etapas e só as das
    telas do seu módulo — o Autorizador de Exames, por exemplo, não via as do
    Orientador. `perfil_id` fica na assinatura por compatibilidade."""
    vistas = {}
    for tela in ("autorizacao", "autorizacao_orientador"):
        for s in (get_status_etapas_menu(cursor, tela) or []) + list(get_status_etapas_tela(cursor, tela) or []):
            vistas.setdefault(s["StatusID"], s["StatusNome"])
    fases, usadas = [], set()
    for slug, nome, ids in FASES_FLUXO:
        etapas = [{"StatusID": i, "StatusNome": vistas[i]} for i in ids if i in vistas]
        usadas.update(ids)
        if etapas:
            fases.append({"slug": slug, "nome": nome, "etapas": etapas})
    outras = [{"StatusID": i, "StatusNome": n} for i, n in vistas.items() if i not in usadas]
    if outras:
        fases.append({"slug": "outras", "nome": "Outras", "etapas": outras})
    status_list = [e for f in fases for e in f["etapas"]]
    return status_list, fases


NAO_REALIZARA = 17
PENDENTE_ETAPA = 7
MSG_MOTIVO_NAO_REALIZA = "Informe o motivo para marcar como 'Não Realizará'."
MSG_MOTIVO_PENDENCIA = "Informe o motivo da pendência para enviar a guia para 'Pendente'."


def _motivo_nao_realiza():
    """Motivo digitado na tela ao mudar de etapa. Obrigatório para 'Não
    Realizará' (17) e 'Pendente' (7). Aceita o nome antigo do campo."""
    bruto = request.form.get("MotivoEtapa") or request.form.get("MotivoNaoRealiza") or ""
    return " ".join(bruto.split())[:240]


def _msg_falta_motivo(status_id):
    try:
        st = int(status_id)
    except (TypeError, ValueError):
        return None
    if st == NAO_REALIZARA and not _motivo_nao_realiza():
        return MSG_MOTIVO_NAO_REALIZA
    if st == PENDENTE_ETAPA and not _motivo_nao_realiza():
        return MSG_MOTIVO_PENDENCIA
    return None


def _gravar_motivo_etapa(cursor, solicitacao_id, status_id, status_historico_id):
    """Grava o motivo da mudança: 17 → comentário 'Motivo de não realizar';
    7 → comentário 'Motivo da pendência' e o registro da pendência (o mesmo do
    botão Pendência, para 'Ver pendência' e Resolver funcionarem)."""
    motivo = _motivo_nao_realiza()
    if not motivo:
        return
    st = int(status_id)
    if st == NAO_REALIZARA:
        _gravar_motivo_nao_realiza(cursor, status_historico_id, motivo)
    elif st == PENDENTE_ETAPA:
        usuario_id = (session.get("usuario_id") or session.get("UsuarioID")
                      or (session.get("user") or {}).get("UsuarioID"))
        cursor.execute("""INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro)
                          VALUES (%s, %s, %s, NOW())""",
                       (status_historico_id, usuario_id, f"Motivo da pendência: {motivo}"))
        try:
            from app.routes.pendencia import atualizar_pendencia
            atualizar_pendencia(usuario_id, solicitacao_id, motivo, concluido=0, confirmada=0)
        except Exception as e:
            print(f"[AUTORIZACAO] pendência de {solicitacao_id} não registrada: {e}")


def _gravar_motivo_nao_realiza(cursor, status_historico_id, motivo):
    """O motivo fica como comentário da etapa 'Não Realizará': aparece nos
    comentários da guia e no card dessa etapa (ver _motivos_nao_realiza)."""
    usuario_id = (session.get("usuario_id") or session.get("UsuarioID")
                  or (session.get("user") or {}).get("UsuarioID"))
    cursor.execute("""INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro)
                      VALUES (%s, %s, %s, NOW())""",
                   (status_historico_id, usuario_id, f"Motivo de não realizar: {motivo}"))


def _motivos_nao_realiza(cursor, solicitacao_ids):
    """{SolicitacaoID: motivo} da entrada atual em 'Não Realizará'."""
    ids = [i for i in (solicitacao_ids or []) if i]
    if not ids:
        return {}
    ph = ",".join(["%s"] * len(ids))
    cursor.execute(f"""
        SELECT h.SolicitacaoID, sc.ComentarioTexto, h.Comentario
          FROM (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico
                 WHERE SolicitacaoID IN ({ph}) GROUP BY SolicitacaoID) u
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m AND h.StatusID = %s
          LEFT JOIN statuscomentario sc ON sc.StatusHistoricoID = h.StatusHistoricoID
         ORDER BY sc.DataRegistro DESC
    """, [*ids, NAO_REALIZARA])
    # O motivo gravado na mudança; guia que foi para a etapa antes da regra:
    # o comentário mais recente feito nela, se houver.
    out, recente = {}, {}
    for r in cursor.fetchall():
        sid, txt = r["SolicitacaoID"], (r.get("ComentarioTexto") or "").strip()
        if txt.startswith("Motivo de não realizar:"):
            out.setdefault(sid, txt.split(":", 1)[1].strip())
        elif txt:
            recente.setdefault(sid, txt)
        elif "motivo:" in (r.get("Comentario") or "").lower():
            recente.setdefault(sid, r["Comentario"].split("otivo:", 1)[1].strip())
    for sid, txt in recente.items():
        out.setdefault(sid, txt)
    return out


def _filtro_orientador(alias):
    """?orientador=<OrientadorID> (ou 0 = sem orientador): só as guias do
    orientador responsável (solicitacao_vinculos, app/utils/orientador.py)."""
    # Aceita vários (?orientador=3&orientador=7): guias de qualquer um deles.
    vals = [v.strip() for v in request.args.getlist("orientador") if v.strip().isdigit()]
    if not vals:
        return "", []
    partes, params = [], []
    if "0" in vals:
        partes.append(f"""NOT EXISTS (SELECT 1 FROM solicitacao_vinculos ov
                     WHERE ov.SolicitacaoID = {alias}.SolicitacaoID AND ov.Tipo = 'orientador' AND ov.Ativo = 1)""")
    ids = [int(v) for v in vals if v != "0"]
    if ids:
        partes.append(f"""EXISTS (SELECT 1 FROM solicitacao_vinculos ov
                 WHERE ov.SolicitacaoID = {alias}.SolicitacaoID AND ov.Tipo = 'orientador' AND ov.Ativo = 1
                   AND ov.OrientadorID IN ({", ".join(["%s"] * len(ids))}))""")
        params.extend(ids)
    return " AND (" + " OR ".join(partes) + ")", params


# Colunas do Excel/PDF da etapa: o que o card mostra, uma guia por linha.
COLUNAS_EXPORTAR_ETAPA = [
    ("Guia", "SolicitacaoID", 14),
    ("Paciente", "PacienteNome", 42),
    ("Pront.", "PacienteID", 13),
    ("Telefone", "PacienteTelefone", 22),
    ("Procedimento(s)", "Procedimentos", 62),
    ("TUSS", "TUSS", 18),
    ("Lat.", "Lateralidade", 9),
    ("CID", "CID", 10),
    ("Médico", "MedicoNome", 38),
    ("Convênio", "ConvenioNome", 28),
    ("Orientador", "OrientadorNome", 30),
    ("Empresa", "EmpresaNome", 24),
    ("Etapa", "StatusNome", 22),
    ("Envio", "DataRegistro", 22),
    ("Espera", "EsperaFmt", 14),
    ("Nº pedido", "NumeroPedido", 18),
    ("Nº autorização", "NumeroAutorizacao", 18),
]


def _juntar(*partes):
    return "\n".join(str(p) for p in partes if p not in (None, "", [], "-"))


def _lista(v):
    return ", ".join(str(x) for x in v if x) if isinstance(v, (list, tuple, set)) else (v or "")


# No PDF as 17 colunas não cabem na folha: os campos vão agrupados em 7.
COLUNAS_PDF_ETAPA = [
    # (título, valor, largura mm, destaque: 1ª linha em negrito, resto em cinza)
    ("Guia", lambda c: _juntar(c.get("SolicitacaoID"), c.get("StatusNome")), 19, True),
    ("Paciente", lambda c: _juntar(c.get("PacienteNome"),
                                   " · ".join(x for x in [f"pront. {c['PacienteID']}" if c.get("PacienteID") else "",
                                                          c.get("PacienteTelefone") or ""] if x)), 46, True),
    ("Procedimento(s)", lambda c: _juntar("\n".join("- " + p for p in (c.get("Procedimentos") or [])),
                                          " · ".join(x for x in [("TUSS " + _lista(c.get("TUSS"))) if c.get("TUSS") else "",
                                                                 ("Lat. " + c["Lateralidade"]) if c.get("Lateralidade") else "",
                                                                 ("CID " + c["CID"]) if c.get("CID") else ""] if x)), 74),
    ("Médico", "MedicoNome", 38),
    ("Convênio", lambda c: _juntar(c.get("ConvenioNome"), c.get("EmpresaNome")), 32, True),
    ("Orientador", "OrientadorNome", 30),
    ("Envio", lambda c: _juntar(c.get("DataRegistro"), c.get("EsperaFmt") and "espera " + c["EsperaFmt"]), 22, True),
    ("Pedido / autorização", lambda c: _juntar(c.get("NumeroPedido") and "ped. " + str(c["NumeroPedido"]),
                                               c.get("NumeroAutorizacao") and "aut. " + str(c["NumeroAutorizacao"])), 26),
]


def _exportar_etapa(formato, cards, status_list, status_id, titulo_tela=None, colunas=None, colunas_pdf=None):
    """Excel/PDF da etapa aberta, com o recorte dos filtros da tela."""
    from flask import g
    from app.utils import exportar_lista
    etapa = next((s.get("StatusNome") for s in (status_list or [])
                  if str(s.get("StatusID")) == str(status_id)), None) or (
        cards[0].get("StatusNome") if cards else "")
    args = request.args
    recorte = exportar_lista.descrever_filtros(args, {"busca": "Busca", "medico": "Médico",
                                                      "convenio": "Convênio", "empresa": "Empresa",
                                                      "marca": "Marca", "olho": "Olho"})
    ids = [v for v in args.getlist("orientador") if v.strip()]
    if ids:
        nomes = {str(o.get("OrientadorID")): o.get("OrientadorNome") for o in _orientadores_filtro()}
        nomes["0"] = "sem orientador"
        recorte = " · ".join(x for x in [recorte, "Orientador: " + ", ".join(nomes.get(i, i) for i in ids)] if x)
    tela = titulo_tela or g.get("aut_titulo", "Autorização")
    titulo = f"{tela} - {etapa} ({len(cards)} guia{'s' if len(cards) != 1 else ''})"
    nome = "".join(ch if ch.isalnum() else "-" for ch in exportar_lista.ordem_texto(f"{tela}-{etapa or 'etapa'}"))
    return exportar_lista.resposta(formato, nome, titulo, recorte or "Sem filtros", colunas or COLUNAS_EXPORTAR_ETAPA, cards,
                                   colunas_pdf=colunas_pdf or COLUNAS_PDF_ETAPA)


def _orientadores_filtro():
    """Opções do filtro de orientador nas telas de etapa."""
    try:
        from app.utils import orientador
        c = get_mysql_connection(); cur = c.cursor(dictionary=True)
        try:
            return orientador.listar(cur)
        finally:
            cur.close(); c.close()
    except Exception as e:
        print(f"[AUTORIZACAO] orientadores do filtro: {e}")
        return []


def _fora_quimio(cursor, alias):
    """Trecho SQL que tira os procedimentos de quimio ocular. Falha = nada sai.

    A tela de etapas do Painel (painel.etapas_fila) liga g.aut_com_quimio: o
    card do Painel conta a quimio junto, e a lista tem de mostrar as mesmas
    guias — "Documentação 11" abria vazia porque as 11 eram de quimio."""
    from flask import g
    if g.get("aut_com_quimio"):
        return "", []
    try:
        from app.utils import quimio
        return quimio.filtro_fora_das_solicitacoes(cursor, alias)
    except Exception as e:
        print(f"[AUTORIZACAO] filtro de quimio indisponível: {e}")
        return "", []


_PARTICULAS_BUSCA = {"da", "de", "do", "das", "dos", "e"}


def _filtro_busca(termo, alias_pac="s", alias_sol="s"):
    """Busca da lista: nome do paciente com as palavras em qualquer ordem e
    posição ("silva maria" acha MARIA DA SILVA; "jose santos" acha JOSE CARLOS
    DOS SANTOS), ou o prontuário/nº da guia contendo o texto. Cada palavra
    precisa estar no nome; "da", "de", "do"... são ignoradas. A comparação usa
    a collation da coluna (sem diferenciar acento nem maiúscula)."""
    termo = " ".join((termo or "").split())
    palavras = [w for w in termo.lower().split() if w not in _PARTICULAS_BUSCA] or [termo.lower()]
    nome = " AND ".join([f"{alias_pac}.PacienteNome LIKE %s"] * len(palavras))
    like = f"%{termo.lower()}%"
    sql = f"""
                AND (
                    ({nome})
                    OR LOWER(CAST({alias_pac}.PacienteID AS CHAR)) LIKE %s
                    OR LOWER(CAST({alias_sol}.SolicitacaoID AS CHAR)) LIKE %s
                )
            """
    params = [f"%{w}%" for w in palavras] + [like, like]
    # CPF (com ou sem pontuação): o do cadastro do Fluxo Particular e os
    # prontuários do MV com aquele CPF.
    cpf = "".join(ch for ch in termo if ch.isdigit())
    if len(cpf) == 11 and not any(ch.isalpha() for ch in termo):
        extra = [f"{alias_sol}.SolicitacaoID IN (SELECT SolicitacaoID FROM particular_geral WHERE CPF = %s)"]
        params.append(cpf)
        try:
            from app.utils import mv_lookups
            pacs = sorted({int(p["PacienteID"]) for p in mv_lookups.paciente_por_cpf(cpf)
                           if str(p.get("PacienteID") or "").isdigit()})
        except Exception as e:
            print(f"[AUTORIZACAO] busca por CPF no MV: {e}")
            pacs = []
        if pacs:
            extra.append(f"CAST({alias_pac}.PacienteID AS UNSIGNED) IN ({', '.join(['%s'] * len(pacs))})")
            params.extend(pacs)
        sql = sql.rstrip()[:-1] + " OR " + " OR ".join(extra) + "\n                )\n            "
    return sql, params


def _filtro_particular(alias):
    """Fluxo Particular: só as guias dele. Fluxo Geral: sem as particulares que
    estão em Solicitações ou Cancelada (etapas 1 e 16 do Geral; elas têm tela própria)."""
    from flask import g
    if g.get("aut_particular"):
        return f" AND {alias}.SolicitacaoID IN (SELECT SolicitacaoID FROM particular_geral)"
    # Fluxo SUS do Geral (app/utils/fluxo_sus.py): só as guias dele; elas saem do Fluxo Geral.
    if g.get("aut_sus"):
        return f" AND {alias}.SolicitacaoID IN (SELECT SolicitacaoID FROM sus_geral)"
    if g.get("aut_sem_particular"):
        return (f" AND {alias}.SolicitacaoID NOT IN (SELECT pg.SolicitacaoID FROM particular_geral pg"
                f" JOIN autorizacao apg ON apg.SolicitacaoID = pg.SolicitacaoID WHERE apg.StatusID IN (1, 16))"
                f" AND {alias}.SolicitacaoID NOT IN (SELECT SolicitacaoID FROM sus_geral)")
    return ""


def _marcas_da_tela(marcas):
    """Marcas que a tela aberta mostra. O Fluxo Geral fica só com o Geral e o
    Fluxo de Autorização fica sem ele (g.aut_marcas_so / g.aut_marcas_exceto)."""
    from flask import g
    so, exceto = g.get("aut_marcas_so"), g.get("aut_marcas_exceto")
    if so:
        marcas = [m for m in marcas if m in so]
    if exceto:
        marcas = [m for m in marcas if m not in exceto]
    return marcas


def _guia_do_geral_na_query():
    """Link antigo (painel, lembrete, atrasos) que abre /fluxo_autorizacao numa
    guia do Geral: devolve a mesma busca no Fluxo Geral."""
    from app.utils import fluxo_geral
    sid = (request.args.get("solicitacao_id") or request.args.get("busca") or "").strip()
    if not sid or not sid.replace("E", "").replace("e", "").isdigit():
        return None
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        if fluxo_geral.eh_geral(cur, sid):
            from urllib.parse import urlencode
            return url_for("autorizacao.fluxo_geral") + "?" + urlencode(list(request.args.items(multi=True)))
    finally:
        cur.close()
        conn.close()
    return None


@bp.route('/fluxo_geral', methods=['GET', 'POST'])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "SolicitacoesMedico")
def fluxo_geral():
    """Fluxo do Geral com as fases do NEOH (app/utils/fluxo_geral.py)."""
    import inspect
    from flask import g
    from app.utils import fluxo_geral as fg
    marcas = session.get("marcas_permitidas") or []
    if fg.MARCA not in marcas:
        flash("Seu usuário não tem acesso ao Geral (MAX DAY HOSPITAL).", "error")
        return redirect(url_for("core.index"))
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        g.aut_status_list, g.aut_fases = fg.etapas_tela(cur, marcas)
    finally:
        cur.close()
        conn.close()
    g.aut_marcas_so = [fg.MARCA]
    g.aut_sem_particular = True
    g.aut_titulo = "Fluxo Geral"
    g.aut_menu = "fluxo_geral"
    g.aut_rota = "autorizacao.fluxo_geral"
    g.aut_rota_contadores = "autorizacao.fluxo_geral_contadores"
    g.aut_fluxo = "geral"
    g.aut_nomes = fg.NOME
    g.aut_nova_url = "/solicitacao/nova?area=geral"
    # Secretária (e médico) em modo médico: o mesmo fluxo, só das guias dos médicos do
    # vínculo (_filtro_modo_medico), sem mover etapa; abre solicitação e anexa
    # (o servidor barra o resto: app/__init__.py _medico_somente_leitura).
    from app.utils import modo_medico
    ctx = modo_medico.contexto_medico()
    if ctx is not None:
        g.aut_somente_leitura = True
        if ctx.get("secretaria"):
            g.aut_pode_inserir = True
            g.aut_medicos_insercao = modo_medico.medicos_para_inserir(ctx)
    resposta = inspect.unwrap(autorizacao)()
    if getattr(resposta, "status_code", 200) in (301, 302, 303):
        from urllib.parse import urlparse
        destino = urlparse(resposta.headers.get("Location") or "")
        if destino.path.rstrip("/").endswith("/autorizacao"):
            resposta.headers["Location"] = url_for("autorizacao.fluxo_geral") + (
                f"?{destino.query}" if destino.query else "")
    return resposta


@bp.route('/fluxo_geral/contadores', methods=['GET'])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "SolicitacoesMedico")
def fluxo_geral_contadores():
    import inspect
    from flask import g
    from app.utils import fluxo_geral as fg
    g.aut_marcas_so = [fg.MARCA]
    g.aut_sem_particular = True
    return inspect.unwrap(autorizacao_contadores)()


@bp.route('/fluxo_particular', methods=['GET', 'POST'])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "FluxoParticular")
def fluxo_particular():
    """Fluxo Particular do Geral: Orçamento → Aguardando pagamento → Liberado
    para agendamento (app/utils/fluxo_particular.py)."""
    import inspect
    from flask import g
    from app.utils import fluxo_geral as fg, fluxo_particular as fp
    marcas = session.get("marcas_permitidas") or []
    if fg.MARCA not in marcas:
        flash("Seu usuário não tem acesso ao Geral (MAX DAY HOSPITAL).", "error")
        return redirect(url_for("core.index"))
    fp.garantir()
    if request.method == "GET" and request.args.get("partial") != "1" and not request.headers.get("X-Partial"):
        # Pagamento feito na tesouraria: a guia já aparece em Liberado.
        try:
            fp.sincronizar_da_tela()
        except Exception as e:
            print(f"[PARTICULAR] sincronizar na tela: {e}")
    vivas = [{"StatusID": s, "StatusNome": n} for s, n in fp.ETAPAS_TELA]
    fim = [{"StatusID": s, "StatusNome": n} for s, n in fp.ENCERRADAS]
    g.aut_status_list = vivas + fim
    g.aut_fases = [{"slug": "particular", "nome": "Fluxo Particular", "etapas": vivas},
                   {"slug": "encerradas", "nome": "Encerradas", "etapas": fim}]
    g.aut_marcas_so = [fg.MARCA]
    g.aut_titulo = "Fluxo Particular (Geral)"
    g.aut_menu = "fluxo_particular"
    g.aut_rota = "autorizacao.fluxo_particular"
    g.aut_rota_contadores = "autorizacao.fluxo_particular_contadores"
    g.aut_fluxo = "geral"
    g.aut_particular = True
    g.aut_nomes = fp.NOME
    g.aut_nova_url = url_for("particular.nova")
    resposta = inspect.unwrap(autorizacao)()
    if getattr(resposta, "status_code", 200) in (301, 302, 303):
        from urllib.parse import urlparse
        destino = urlparse(resposta.headers.get("Location") or "")
        if destino.path.rstrip("/").endswith("/autorizacao"):
            resposta.headers["Location"] = url_for("autorizacao.fluxo_particular") + (
                f"?{destino.query}" if destino.query else "")
    return resposta


@bp.route('/fluxo_particular/contadores', methods=['GET'])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "FluxoParticular")
def fluxo_particular_contadores():
    import inspect
    from flask import g
    from app.utils import fluxo_geral as fg
    g.aut_marcas_so = [fg.MARCA]
    g.aut_particular = True
    return inspect.unwrap(autorizacao_contadores)()


@bp.route('/fluxo_sus', methods=['GET', 'POST'])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador")
def fluxo_sus():
    """Fluxo SUS do Geral: contato → exames/pré-op → apto → agendada
    (app/utils/fluxo_sus.py). Só as guias da tabela sus_geral."""
    import inspect
    from flask import g
    from app.utils import fluxo_geral as fg, fluxo_sus as fs
    marcas = session.get("marcas_permitidas") or []
    if fg.MARCA not in marcas:
        flash("Seu usuário não tem acesso ao Geral (MAX DAY HOSPITAL).", "error")
        return redirect(url_for("core.index"))
    fs.garantir()
    vivas = [{"StatusID": s, "StatusNome": n} for s, n in fs.ETAPAS_TELA]
    fim = [{"StatusID": s, "StatusNome": n} for s, n in fs.ENCERRADAS]
    g.aut_status_list = vivas + fim
    g.aut_fases = [{"slug": "sus", "nome": "Fluxo SUS", "etapas": vivas},
                   {"slug": "encerradas", "nome": "Encerradas", "etapas": fim}]
    g.aut_marcas_so = [fg.MARCA]
    g.aut_titulo = "Fluxo SUS (Geral)"
    g.aut_menu = "fluxo_sus"
    g.aut_rota = "autorizacao.fluxo_sus"
    g.aut_rota_contadores = "autorizacao.fluxo_sus_contadores"
    g.aut_fluxo = "geral"
    g.aut_sus = True
    g.aut_nomes = fs.NOME
    from app.utils import modo_medico
    if modo_medico.contexto_medico() is not None:
        g.aut_somente_leitura = True
    resposta = inspect.unwrap(autorizacao)()
    if getattr(resposta, "status_code", 200) in (301, 302, 303):
        from urllib.parse import urlparse
        destino = urlparse(resposta.headers.get("Location") or "")
        if destino.path.rstrip("/").endswith("/autorizacao"):
            resposta.headers["Location"] = url_for("autorizacao.fluxo_sus") + (
                f"?{destino.query}" if destino.query else "")
    return resposta


@bp.route('/fluxo_sus/contadores', methods=['GET'])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador")
def fluxo_sus_contadores():
    import inspect
    from flask import g
    from app.utils import fluxo_geral as fg
    g.aut_marcas_so = [fg.MARCA]
    g.aut_sus = True
    return inspect.unwrap(autorizacao_contadores)()


@bp.route('/fluxo_sus/<sid>/agendar')
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador")
def fluxo_sus_agendar(sid):
    """Apto para cirurgia → tela de agendar de sempre; sem prontuário o aviso
    vai como paciente sem cadastro (a recepção vincula na admissão)."""
    from app.utils import fluxo_sus as fs
    sid = (sid or "").strip().upper()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        etapa = fs.etapa_atual(cur, sid)
        pode = fs.pode_agendar(cur, sid, etapa)
        cur.execute("SELECT AutorizacaoID FROM autorizacao WHERE SolicitacaoID=%s", (sid,))
        aut = (cur.fetchone() or {}).get("AutorizacaoID")
    finally:
        cur.close()
        conn.close()
    volta = url_for("autorizacao.fluxo_sus", status_id=etapa, busca=sid)
    if not pode:
        flash("Só se agenda pelo Fluxo SUS uma guia em Apto para Cirurgia.", "error")
        return redirect(volta)
    try:
        fs.preparar_agendamento(sid, usuario_nome=session.get("UsuarioNome") or (session.get("user") or {}).get("Nome"))
    except Exception as e:
        print(f"[SUS_GERAL] agendar {sid}: {e}")
        flash(f"Não foi possível preparar o agendamento: {e}", "error")
        return redirect(volta)
    return redirect(url_for("cirurgia.agendar_cirurgia", solicitacao_id=sid, autorizacao=aut or "", origem=volta))


@bp.route('/fluxo_autorizacao', methods=['GET', 'POST'])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "SolicitacoesMedico")
def fluxo_autorizacao():
    """Autorização e Autorização Orientador numa tela só (a listagem da Autorização).
    Sem o Geral: as guias do MAX DAY HOSPITAL ficam no Fluxo Geral."""
    import inspect
    from flask import g
    if request.method == "GET":
        _geral = _guia_do_geral_na_query()
        if _geral:
            return redirect(_geral)
    from app.utils import fluxo_geral as _fg
    g.aut_marcas_exceto = [_fg.MARCA]
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        perfil_id = session.get("perfil_id") or session.get("PerfilID") or (session.get("user") or {}).get("PerfilID")
        g.aut_status_list, g.aut_fases = _etapas_fluxo(cur, perfil_id)
    finally:
        cur.close()
        conn.close()
    if not g.aut_status_list:
        flash("Seu perfil não tem etapas de autorização liberadas.", "error")
        return redirect(url_for("core.index"))
    g.aut_titulo = "Fluxo de Autorização"
    g.aut_nova_url = "/solicitacao/nova?area=oftalmo"
    # Médico e secretária só consultam (sem mover etapa); a secretária cria
    # solicitação e anexa — igual ao Fluxo Geral.
    from app.utils import modo_medico
    ctx = modo_medico.contexto_medico()
    if ctx is not None:
        g.aut_somente_leitura = True
        if ctx.get("secretaria"):
            g.aut_pode_inserir = True
            g.aut_medicos_insercao = modo_medico.medicos_para_inserir(ctx)
    g.aut_menu = "fluxo_autorizacao"
    g.aut_rota = "autorizacao.fluxo_autorizacao"
    g.aut_rota_contadores = "autorizacao.fluxo_autorizacao_contadores"
    resposta = inspect.unwrap(autorizacao)()
    # Depois de mover a etapa a Autorização redireciona para si mesma; aqui a
    # pessoa continua no Fluxo, na aba de destino.
    if getattr(resposta, "status_code", 200) in (301, 302, 303):
        from urllib.parse import urlparse
        destino = urlparse(resposta.headers.get("Location") or "")
        if destino.path.rstrip("/").endswith("/autorizacao"):
            resposta.headers["Location"] = url_for("autorizacao.fluxo_autorizacao") + (
                f"?{destino.query}" if destino.query else "")
    return resposta


@bp.route('/fluxo_autorizacao/contadores', methods=['GET'])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "SolicitacoesMedico")
def fluxo_autorizacao_contadores():
    import inspect
    from flask import g
    from app.utils import fluxo_geral as _fg
    g.aut_marcas_exceto = [_fg.MARCA]
    return inspect.unwrap(autorizacao_contadores)()
