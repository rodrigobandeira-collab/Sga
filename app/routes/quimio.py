"""Tratamento quimio ocular — acompanhamento do ciclo de aplicações.

A aplicação intravítrea já percorre o sistema inteiro: entra como solicitação de
cirurgia, passa pela autorização do convênio, vira aviso no MV e volta realizada.
Estas telas não repetem nada disso — elas mostram o TRATAMENTO por cima, que é o
que ninguém via: quantas aplicações foram indicadas, quantas já foram pedidas, e
qual ainda não foi.

Ver app/utils/quimio.py para o modelo e o porquê de cada decisão.
"""
from datetime import datetime

from flask import Blueprint, jsonify, make_response, render_template, request, session

from app.utils import quimio
from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required, perfil_required

bp = Blueprint("quimio", __name__)

MODULO_AUDITORIA = "QuimioOcular"


def _auditar(acao, descricao, campos=None):
    """Registra na trilha que já existe. Nunca derruba a ação."""
    try:
        from app.routes.auditoria import registrar_auditoria
        registrar_auditoria(usuario_id=session.get("usuario_id"),
                            modulo=MODULO_AUDITORIA, acao=acao,
                            descricao=descricao, campos=campos or {})
    except Exception as e:
        print(f"[QUIMIO] falha ao auditar: {e}")


def _quem():
    """O NOME de quem está usando, como texto.

    `session["user"]` é a linha inteira do cadastro (um dict), não um nome — é
    assim que o login a guarda. Passá-la direto para o banco derrubava toda
    gravação que assina quem fez: "Python 'dict' cannot be converted to a MySQL
    type", que a tela mostrava como "Falha de comunicação". Era o caso de Novo
    tratamento, e também da detecção automática no instante em que ela tivesse
    um tratamento novo para criar.
    """
    u = session.get("user")
    if isinstance(u, dict):
        nome = u.get("Nome") or u.get("nome") or u.get("Login")
        if nome:
            return str(nome)[:100]
    if isinstance(u, str) and u.strip():
        return u.strip()[:100]
    return session.get("nome_usuario") or "Usuário"


def _txt(valor, limite=None):
    """Campo do JSON como texto limpo, seja qual for o tipo que chegou.

    O JSON do navegador não promete tipo nenhum: `PacienteID` vem do MV como
    NÚMERO, e `(d.get("paciente_id") or "").strip()` estourava com
    "'int' object has no attribute 'strip'" — a tela dizia só "Falha de
    comunicação". Quem monta o corpo é a busca do MV, não este código, então
    converter aqui é mais seguro do que confiar no formato de lá.
    """
    if valor is None:
        return ""
    texto = str(valor).strip()
    return texto[:limite] if limite else texto


def _conexao():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    quimio.garantir_esquema(cur)
    conn.commit()
    return conn, cur


def _etapas_do_fluxo(cur):
    """As abas, de Configurações › Etapas por tela (tela `quimio`).

    Tela própria, e não a da Autorização: aquela começa em Pré Autorização e não
    tem Solicitação Recebida, porque a cirurgia entra ali já documentada. A
    injeção entra na primeira etapa, e sem ela a aplicação recém-criada não caía
    em aba nenhuma. Ver app/utils/quimio.py.
    """
    return quimio.etapas_da_tela(cur)


def _aplicacoes_por_etapa(cur, etapa=None, filtro_sql="", filtro_params=()):
    """Os cards das aplicações, por etapa, e a contagem de cada aba.

    Conta sobre as solicitações ligadas a algum tratamento ativo: é o recorte do
    módulo. Uma solicitação de quimio que ainda não tenha tratamento não existe
    aqui — e não existe porque a detecção a teria capturado antes.
    """
    cur.execute("""
        -- Guia separada por olho conta um card por olho, como a aba mostra.
        SELECT a.StatusID,
               COUNT(DISTINCT CONCAT(s.SolicitacaoID, '|', COALESCE(t.Olho, ''))) AS N
          FROM aplicacao_ocular ap
          JOIN tratamento_ocular t ON t.TratamentoID = ap.TratamentoID
                                  AND t.Situacao = 'ativo'
          JOIN solicitacoes s ON s.SolicitacaoProcedID = ap.SolicitacaoProcedID
          JOIN autorizacao a ON a.AutorizacaoID = (
               SELECT MAX(a2.AutorizacaoID) FROM autorizacao a2
                WHERE a2.SolicitacaoID = s.SolicitacaoID)
         WHERE ap.Cancelada = 0 {filtro_sql}
         GROUP BY a.StatusID
    """.format(filtro_sql=filtro_sql), list(filtro_params))
    contadores = {r["StatusID"]: r["N"] for r in cur.fetchall()}
    if etapa is None:
        return contadores, []

    cur.execute("""
        SELECT DISTINCT ap.SolicitacaoID
          FROM aplicacao_ocular ap
          JOIN tratamento_ocular t ON t.TratamentoID = ap.TratamentoID
                                  AND t.Situacao = 'ativo'
          JOIN autorizacao a ON a.AutorizacaoID = (
               SELECT MAX(a2.AutorizacaoID) FROM autorizacao a2
                WHERE a2.SolicitacaoID = ap.SolicitacaoID)
         WHERE ap.Cancelada = 0 AND a.StatusID = %s {filtro_sql}
    """.format(filtro_sql=filtro_sql), [etapa] + list(filtro_params))
    ids = [r["SolicitacaoID"] for r in cur.fetchall()]
    cards = _cards_das_aplicacoes(cur, [{"SolicitacaoID": i} for i in ids])
    return contadores, _um_card_por_olho(cur, cards)


def _um_card_por_olho(cur, cards):
    """Guia separada por olho vira um card para cada olho.

    A guia continua UMA no convênio (e em `autorizacao`): os dois cards são a
    mesma solicitação e andam juntos de etapa. O que muda é a leitura — cada
    card mostra só as aplicações do seu olho, como o hospital acompanha.
    """
    if not cards:
        return cards
    ids = [c["SolicitacaoID"] for c in cards]
    marcas = ", ".join(["%s"] * len(ids))
    cur.execute(f"""SELECT s.SolicitacaoID, s.ProcedimentoNome, t.Olho
                      FROM aplicacao_ocular ap
                      JOIN tratamento_ocular t ON t.TratamentoID = ap.TratamentoID
                      JOIN solicitacoes s ON s.SolicitacaoProcedID = ap.SolicitacaoProcedID
                     WHERE ap.SolicitacaoID IN ({marcas}) AND ap.Cancelada = 0
                     ORDER BY s.SolicitacaoProcedID""", ids)
    por_guia = {}
    for r in cur.fetchall():
        olho = (r["Olho"] or "").upper()
        if olho in ("OD", "OE"):
            por_guia.setdefault(r["SolicitacaoID"], {}).setdefault(olho, []).append(r["ProcedimentoNome"])
    saida = []
    for c in cards:
        olhos = por_guia.get(c["SolicitacaoID"], {})
        if len(olhos) < 2:
            saida.append(c)
            continue
        for olho in sorted(olhos):
            copia = dict(c)
            copia["Olho"] = olho
            copia["Lateralidade"] = olho
            copia["Procedimentos"] = [n for n in olhos[olho] if n]
            copia["OlhoIrmao"] = " e ".join(o for o in sorted(olhos) if o != olho)
            saida.append(copia)
    return saida


def _por_paciente(linhas):
    """A aba Tratamentos agrupada: uma linha por paciente, com os tratamentos
    (um por olho/ciclo) dentro, para expandir. A ordem segue a das linhas —
    quem tem aplicação por pedir primeiro."""
    grupos, ordem = {}, []
    for l in linhas:
        # '018967' (MV) e '18967' (manual) são o mesmo paciente.
        chave = quimio.chave_tela(l)
        g = grupos.get(chave)
        if g is None:
            g = grupos[chave] = {"PacienteID": l.get("PacienteID"), "PacienteNome": l.get("PacienteNome"),
                                 "convenios": [], "medicos": [], "olhos": [], "tratamentos": [],
                                 "previstas": 0, "realizadas": 0, "faltam": 0, "proxima": None,
                                 "codigo": l.get("Codigo"), "duplicado": False}
            ordem.append(chave)
        r = l["resumo"]
        g["tratamentos"].append(l)
        g["duplicado"] = g["duplicado"] or bool(l.get("duplicado_com"))
        g["previstas"] += r["previstas"]
        g["realizadas"] += r["realizadas"]
        g["faltam"] += r["faltam_solicitar"]
        for campo, lista in (("ConvenioNome", "convenios"), ("MedicoNome", "medicos"), ("Olho", "olhos")):
            v = l.get(campo)
            if v and v not in g[lista]:
                g[lista].append(v)
        p = r.get("proxima")
        if p and (g["proxima"] is None
                  or (p.get("Quando") and (not g["proxima"].get("Quando") or p["Quando"] < g["proxima"]["Quando"]))):
            g["proxima"] = p
    saida = [grupos[k] for k in ordem]
    for g in saida:
        g["olhos"].sort()
        g["busca"] = " ".join([g["PacienteNome"] or "", str(g["PacienteID"] or "")] + g["convenios"] + g["medicos"]
                              + [t.get("Codigo") or "" for t in g["tratamentos"]]
                              + [t.get("Medicamento") or t.get("ProcedimentoNome") or "" for t in g["tratamentos"]]).lower()
    saida.sort(key=lambda g: (-g["faltam"], g["PacienteNome"] or ""))
    return saida


def _exportar(formato, etapa, etapas, cards, linhas, rotulo_solicitacao):
    from app.utils import exportar_lista
    recorte = exportar_lista.descrever_filtros(request.args) or "Sem filtros"
    if request.args.get("duplicados"):
        recorte += " · só possíveis duplicidades"
    if etapa:
        from app.routes.autorizacao import COLUNAS_EXPORTAR_ETAPA, COLUNAS_PDF_ETAPA, _exportar_etapa
        for c in cards:
            c["Sessao"] = (rotulo_solicitacao.get(str(c.get("SolicitacaoID"))) or {}).get("rotulo", "")
        colunas = list(COLUNAS_EXPORTAR_ETAPA)
        colunas.insert(4, ("Sessão", "Sessao", 22))
        colunas_pdf = list(COLUNAS_PDF_ETAPA)
        g0 = colunas_pdf[0]
        colunas_pdf[0] = (g0[0], lambda c, f=g0[1]: "\n".join(x for x in [f(c), c.get("Sessao")] if x), g0[2], True)
        return _exportar_etapa(formato, cards, etapas, etapa, titulo_tela="Quimio ocular", colunas=colunas,
                               colunas_pdf=colunas_pdf)
    colunas = [
        ("Paciente", "PacienteNome", 42), ("Pront.", "PacienteID", 13),
        ("Tratamento", "Codigo", 22), ("Ciclo", "Ciclo", 8), ("Olho", "Olho", 8),
        ("Medicamento / procedimento", lambda l: l.get("Medicamento") or l.get("ProcedimentoNome"), 50),
        ("Médico", "MedicoNome", 36), ("Convênio", "ConvenioNome", 28),
        ("Realizadas", lambda l: f"{l['resumo']['realizadas']} de {l['resumo']['previstas']}", 14),
        ("Por pedir", lambda l: l["resumo"]["faltam_solicitar"] or "", 11),
        ("Próxima", lambda l: (lambda p: (f"{p['Ordem']}ª · " + (p["Quando"].strftime("%d/%m/%Y") if p.get("Quando") else "sem data")
                                          + f" · {p['SituacaoNome']}") if p else "")(l["resumo"].get("proxima")), 36),
        ("Guias", lambda l: ", ".join(a["guia"] for a in (l.get("modal") or {}).get("aplicacoes", []) if a.get("guia")), 34),
        ("Duplicidade", lambda l: ("repete " + ", ".join(l["duplicado_com"])) if l.get("duplicado_com") else "", 26),
    ]
    colunas_pdf = [
        ("Paciente", lambda l: f"{l.get('PacienteNome') or ''}\npront. {l.get('PacienteID') or ''}", 46, True),
        ("Tratamento", lambda l: f"{l.get('Codigo')}\nciclo {l.get('Ciclo') or 1}" + (f" · {l['Olho']}" if l.get("Olho") else ""), 33, True),
        ("Medicamento / procedimento", lambda l: (l.get("Medicamento") or l.get("ProcedimentoNome") or "")
         .replace("TRATAMENTO OCULAR QUIMIOTERAPICO COM ", "Quimio ocular - "), 44),
        ("Médico", "MedicoNome", 34), ("Convênio", "ConvenioNome", 24),
        ("Feitas", colunas[8][1], 13), ("Por pedir", colunas[9][1], 13),
        ("Próxima", colunas[10][1], 32), ("Guias", colunas[11][1], 32),
        ("Duplicidade", colunas[12][1], 36),
    ]
    ordenadas = sorted(linhas, key=lambda l: (exportar_lista.ordem_texto(l.get("PacienteNome")), l.get("Olho") or "", l.get("Ciclo") or 1))
    titulo = f"Quimio ocular - Tratamentos ({len(ordenadas)})"
    return exportar_lista.resposta(formato, "quimio-tratamentos", titulo, recorte, colunas, ordenadas,
                                   colunas_pdf=colunas_pdf)


@bp.route("/quimio")
@login_required
@perfil_required("QuimioOcular")
def index():
    """Painel: os números e a lista de tratamentos."""
    conn, cur = _conexao()
    try:
        # Descobre antes de mostrar: solicitação de quimio que chegou do MV
        # vira tratamento aqui, sem ninguém ter de cadastrar de novo.
        # A regra do bloco de três vale também para o que nasceu antes dela.
        try:
            if quimio.normalizar_blocos(cur):
                conn.commit()
        except Exception as e:
            conn.rollback()
            print(f"[QUIMIO] blocos não normalizados: {e}")

        criados, ligadas = quimio.detectar(cur, usuario=_quem())
        # Toda injeção entra em Solicitação Recebida. Sem isto ela existia sem
        # etapa: não caía em aba nenhuma, porque as abas são por StatusID.
        try:
            postas = quimio.garantir_etapa_inicial(cur)
            if postas:
                conn.commit()
                _auditar("ETAPA_INICIAL",
                         f"{postas} aplicação(ões) em Solicitação Recebida.")
        except Exception as e:
            conn.rollback()
            print(f"[QUIMIO] etapa inicial não aplicada: {e}")
        # Sessão que chegou em Cirurgia Agendada por outro caminho (sincronização, outra tela) também
        # ganha a seguinte. Ver quimio.pedir_proximas.
        try:
            proximas = quimio.pedir_proximas(cur, usuario=_quem())
            if proximas:
                conn.commit()
                for c in proximas:
                    _auditar("PEDIDO_AUTOMATICO",
                             f"{c['codigo']}: {c['ordem']}ª sessão pedida "
                             f"({c['solicitacao_id']}) após a anterior chegar em Cirurgia Agendada.",
                             {"Codigo": c["codigo"], "Guia": c["solicitacao_id"],
                              "Ordem": c["ordem"]})
        except Exception as e:
            conn.rollback()
            print(f"[QUIMIO] sessões seguintes não pedidas: {e}")
        if criados or ligadas:
            conn.commit()
            _auditar("DETECCAO",
                     f"{criados} tratamento(s) e {ligadas} aplicação(ões) "
                     f"identificados a partir das solicitações.")
        # Qual anti-angiogênico: o procedimento não diz (Eylia e Lucentis entram
        # pelo mesmo código), quem diz é o consumo do atendimento no MV.
        try:
            if quimio.atualizar_medicamentos(cur):
                conn.commit()
        except Exception as e:
            print(f"[QUIMIO] medicamento não atualizado: {e}")

        filtros, params, where = {}, [], ["t.Situacao = 'ativo'"]
        # Busca: paciente, prontuário, código do tratamento ou nº da guia. Vai
        # ao servidor para que as contagens das etapas contem só o buscado.
        busca = (request.args.get("busca") or request.args.get("paciente") or "").strip()
        busca_sql, busca_params = "", []
        if busca:
            filtros["busca"] = busca
            like = f"%{busca.lower()}%"
            busca_sql = """AND (LOWER(t.PacienteNome) LIKE %s OR CAST(t.PacienteID AS CHAR) LIKE %s
                               OR LOWER(t.Codigo) LIKE %s
                               OR EXISTS (SELECT 1 FROM aplicacao_ocular b
                                           WHERE b.TratamentoID = t.TratamentoID
                                             AND LOWER(b.SolicitacaoID) LIKE %s))"""
            busca_params = [like, like, like, like]
            where.append(busca_sql[4:])
            params.extend(busca_params)
        # Médico e convênio: vários de uma vez (?medico=A&medico=B).
        for campo, coluna in (("medico", "t.MedicoNome"), ("convenio", "t.ConvenioNome")):
            valores = [v.strip() for v in request.args.getlist(campo) if v.strip()]
            if valores:
                filtros[campo] = valores
                where.append(f"{coluna} IN ({', '.join(['%s'] * len(valores))})")
                params.extend(valores)
        for campo, coluna in (("medicamento", "t.Medicamento"),):
            valor = (request.args.get(campo) or "").strip()
            if valor:
                filtros[campo] = valor
                where.append(f"{coluna} LIKE %s")
                params.append(f"%{valor}%")
        olho = (request.args.get("olho") or "").strip()
        if olho:
            filtros["olho"] = olho
            where.append("t.Olho = %s")
            params.append(olho)

        cur.execute(f"""SELECT t.* FROM tratamento_ocular t
                        WHERE {' AND '.join(where)}
                        ORDER BY t.CriadoEm DESC, t.TratamentoID DESC""", params)
        tratamentos = cur.fetchall()
        itens = quimio.aplicacoes(cur, [t["TratamentoID"] for t in tratamentos])

        painel = {chave: 0 for chave in quimio.SITUACOES}
        painel["pacientes"] = len({quimio.chave_tela(t) for t in tratamentos})
        painel["previstas"] = 0
        painel["blocos"] = len(tratamentos)
        linhas = []
        for t in tratamentos:
            r = quimio.resumir(t, itens.get(t["TratamentoID"], []))
            painel["previstas"] += r["previstas"]
            for chave, n in r["contagem"].items():
                painel[chave] += n
            t = dict(t)
            t["resumo"] = r
            linhas.append(t)

        # O que o modal do paciente mostra (clique no nome) e o rótulo "2ª de 6
        # · OD" dos cards das abas de etapa. Vai pronto em texto: a tela não
        # precisa de outra ida ao servidor para abrir o paciente.
        telefones = {}
        pids = list({t["PacienteID"] for t in tratamentos if t["PacienteID"]})
        if pids:
            marcas = ", ".join(["%s"] * len(pids))
            cur.execute(f"""SELECT PacienteID, MAX(PacienteTelefone) AS Tel FROM solicitacoes
                             WHERE PacienteID IN ({marcas}) GROUP BY PacienteID""", pids)
            telefones = {r["PacienteID"]: r["Tel"] for r in cur.fetchall()}
        rotulo_solicitacao = {}

        def _data(d):
            return d.strftime("%d/%m/%Y") if d else ""

        for l in linhas:
            r = l["resumo"]
            todas = itens.get(l["TratamentoID"], [])
            vivas = sorted((i for i in todas if not i["Cancelada"]), key=lambda i: i["Ordem"])
            aplic = [{"ordem": i["Ordem"], "situacao": i["Situacao"], "nome": i["SituacaoNome"],
                      "quando": _data(i["Quando"]), "guia": i["SolicitacaoID"] or "",
                      "etapa": i["StatusNome"] or ""} for i in vivas]
            # As previstas que ninguém pediu ainda não têm linha: entram vazias.
            # Quantas: a mesma conta de quimio.resumir (previstas − vivas); a
            # cancelada continua na lista, mas não ocupa lugar de prevista. A
            # numeração segue depois da maior Ordem, para não repetir a da
            # cancelada.
            # As que faltam continuam a numeração das vivas (1ª pedida → 2ª e 3ª
            # não solicitadas). A cancelada vai por último, sem número.
            ultima = max([a["ordem"] for a in aplic] or [0])
            for k in range(r["faltam_solicitar"]):
                aplic.append({"ordem": ultima + k + 1, "situacao": "nao_solicitada", "nome": "Não solicitada",
                              "quando": "", "guia": "", "etapa": ""})
            for i in todas:
                if i["Cancelada"]:
                    aplic.append({"ordem": "", "situacao": "cancelada", "nome": i["SituacaoNome"],
                                  "quando": _data(i["Quando"]), "guia": i["SolicitacaoID"] or "",
                                  "etapa": i["StatusNome"] or ""})
            l["modal"] = {
                "codigo": l["Codigo"], "paciente": l["PacienteNome"] or "", "pront": l["PacienteID"] or "",
                "telefone": telefones.get(l["PacienteID"]) or "", "olho": l["Olho"] or "",
                "medicamento": l["Medicamento"] or l["ProcedimentoNome"] or "",
                "diagnostico": l["Diagnostico"] or "", "medico": l["MedicoNome"] or "",
                "convenio": l["ConvenioNome"] or "", "inicio": _data(l["DataInicio"] or l["CriadoEm"]),
                "previstas": r["previstas"], "realizadas": r["realizadas"],
                "ciclo": l.get("Ciclo") or 1,
                "faltam": r["faltam_solicitar"], "aplicacoes": aplic,
            }
            # Uma guia pode levar mais de uma aplicação (duas linhas de
            # procedimento na mesma solicitação): o rótulo diz "1ª e 2ª de 6".
            ordens_por_guia = {}
            for a in aplic:
                if a["guia"]:
                    ordens_por_guia.setdefault(str(a["guia"]), []).append(a["ordem"])
            for guia, ordens in ordens_por_guia.items():
                ordens = sorted(ordens)
                txt = " e ".join(f"{o}ª" for o in ordens) if len(ordens) <= 2 else f"{ordens[0]}ª a {ordens[-1]}ª"
                # Guia dividida por olho: a mesma guia tem uma linha em cada
                # tratamento. Um rótulo por tratamento — sobrescrever deixava
                # só o último olho e o outro "sumia" do card.
                info = rotulo_solicitacao.setdefault(guia, {"codigo": l["Codigo"], "rotulos": []})
                if l["Olho"]:
                    info.setdefault("codigos", {})[l["Olho"]] = l["Codigo"]
                info["rotulos"].append(f'{txt} de {r["previstas"]}' + (f' · {l["Olho"]}' if l["Olho"] else ""))
                info["rotulo"] = " + ".join(info["rotulos"])

        # Possíveis duplicidades: dois blocos abertos do mesmo paciente, olho e
        # procedimento. O chip filtra; a tela do tratamento resolve.
        painel["duplicados"] = quimio.marcar_duplicados(linhas)
        if request.args.get("duplicados"):
            filtros["duplicados"] = "1"
            linhas = [l for l in linhas if l["duplicado_com"]]

        # Quem tem aplicação por pedir vem primeiro: é o que exige ação.
        linhas.sort(key=lambda x: (-x["resumo"]["faltam_solicitar"],
                                   x["PacienteNome"] or ""))

        situacao_filtro = (request.args.get("situacao") or "").strip()
        if situacao_filtro in quimio.SITUACOES:
            filtros["situacao"] = situacao_filtro
            linhas = [l for l in linhas if l["resumo"]["contagem"][situacao_filtro]]

        # A aba escolhida: sem etapa, a visão por tratamento; com etapa, os
        # cards daquela etapa — os mesmos da tela de Autorização.
        etapa = request.args.get("etapa", type=int)
        etapas = _etapas_do_fluxo(cur)
        # Médico, convênio e olho valem também para as etapas (contagem e
        # cards): é o mesmo recorte da aba Tratamentos, como no Fluxo.
        f_sql, f_params = ([busca_sql], list(busca_params)) if busca else ([], [])
        for campo, coluna in (("medico", "t.MedicoNome"), ("convenio", "t.ConvenioNome")):
            if filtros.get(campo):
                f_sql.append(f"AND {coluna} IN ({', '.join(['%s'] * len(filtros[campo]))})")
                f_params.extend(filtros[campo])
        if filtros.get("olho"):
            f_sql.append("AND t.Olho = %s")
            f_params.append(filtros["olho"])
        contadores, cards = _aplicacoes_por_etapa(cur, etapa, " ".join(f_sql), f_params)
        # Veio do formulário de filtros e a etapa aberta ficou vazia: abre a
        # etapa (em andamento) onde o filtro achou guias.
        if etapa and request.args.get("auto") and not contadores.get(etapa, 0):
            vivas = [e["StatusID"] for e in etapas if e["StatusID"] not in (15, 16, 17, 11, 24, 37)]
            cheia = max(vivas, key=lambda i: contadores.get(i, 0), default=None)
            if cheia and contadores.get(cheia, 0):
                etapa = cheia
                contadores, cards = _aplicacoes_por_etapa(cur, etapa, " ".join(f_sql), f_params)

        # Opções dos filtros: quem tem tratamento ativo.
        cur.execute("""SELECT DISTINCT MedicoNome FROM tratamento_ocular
                        WHERE Situacao = 'ativo' AND COALESCE(MedicoNome, '') <> ''
                        ORDER BY MedicoNome""")
        opcoes_medicos = [r["MedicoNome"] for r in cur.fetchall()]
        cur.execute("""SELECT DISTINCT ConvenioNome FROM tratamento_ocular
                        WHERE Situacao = 'ativo' AND COALESCE(ConvenioNome, '') <> ''
                        ORDER BY ConvenioNome""")
        opcoes_convenios = [r["ConvenioNome"] for r in cur.fetchall()]

        pacientes = _por_paciente(linhas)

        # Excel/PDF do que está na tela: as guias da etapa aberta ou, na visão
        # Tratamentos, um tratamento por linha — sempre com os mesmos filtros.
        formato = request.args.get("exportar")
        if formato in ("xlsx", "pdf"):
            return _exportar(formato, etapa, etapas, cards, linhas, rotulo_solicitacao)

        # Cards ou tabela densa nas abas de etapa: a mesma escolha (e o mesmo
        # cookie) da tela de Autorização.
        from app.routes.autorizacao import _view_escolhida
        view = _view_escolhida()
        resposta = make_response(render_template("quimio/index.html", linhas=linhas, painel=painel,
                               hoje=datetime.now().strftime("%Y-%m-%d"),
                               # Unidade e marca da guia: o formulário de novo
                               # tratamento mostra, não pergunta.
                               unidade=quimio.unidade_padrao(cur),
                               situacoes=quimio.SITUACOES, filtros=filtros,
                               procedimentos=quimio.procedimentos(cur),
                               etapas=etapas, etapa_atual=etapa,
                               contadores=contadores,
                               rotulo_solicitacao=rotulo_solicitacao,
                               autorizacoes=cards, view=view,
                               pacientes=pacientes,
                               opcoes_medicos=opcoes_medicos,
                               opcoes_convenios=opcoes_convenios))
        if request.args.get("view") in ("cards", "table"):
            resposta.set_cookie("sga_view", view, max_age=60 * 60 * 24 * 365, samesite="Lax")
        return resposta
    finally:
        cur.close(); conn.close()


@bp.route("/quimio/<codigo>")
@login_required
@perfil_required("QuimioOcular")
def tratamento(codigo):
    """A linha do tempo de um tratamento."""
    conn, cur = _conexao()
    try:
        cur.execute("SELECT * FROM tratamento_ocular WHERE Codigo = %s", (codigo,))
        t = cur.fetchone()
        if not t:
            return render_template("quimio/index.html", linhas=[], painel={},
                                   situacoes=quimio.SITUACOES, filtros={},
                                   procedimentos=quimio.procedimentos(cur),
                                   erro=f"Tratamento {codigo} não encontrado."), 404

        itens = quimio.aplicacoes(cur, [t["TratamentoID"]]).get(t["TratamentoID"], [])
        resumo = quimio.resumir(t, itens)

        # As aplicações são cards de autorização, montados pelo MESMO parcial da
        # tela de Autorização — mesmos botões ("Enviar para", Anexos, Comentar,
        # Lembrete, Pendência, Desfazer) e o mesmo JS por trás. Reescrever isso
        # aqui criaria um segundo jeito de mover etapa, que sairia do lugar na
        # primeira mudança feita lá.
        cards = _cards_das_aplicacoes(cur, itens)

        # O histórico é o das solicitações — não há um segundo lugar onde a
        # movimentação more. Uma linha do tempo só, na ordem em que aconteceu.
        historico = []
        ids = [i["SolicitacaoID"] for i in itens if i["SolicitacaoID"]]
        if ids:
            marcas = ", ".join(["%s"] * len(ids))
            cur.execute(f"""SELECT h.SolicitacaoID, h.DataRegistro, h.Comentario,
                                   st.StatusNome
                              FROM autorizacaostatushistorico h
                              LEFT JOIN statusautorizacao st ON st.StatusID = h.StatusID
                             WHERE h.SolicitacaoID IN ({marcas})
                             ORDER BY h.DataRegistro DESC, h.StatusHistoricoID DESC""", ids)
            historico = cur.fetchall()

        # Orçamentos e crédito por guia: a sessão particular é paga por guia,
        # como o atendimento da Agenda. Falha aqui não derruba a tela.
        orcamentos = {}
        try:
            from app.utils import orcamento_credito
            from app.routes.orcamento import brl
            orcamentos = orcamento_credito.orcamentos_por_solicitacao(ids)
            for lista in orcamentos.values():
                for o in lista:
                    o["valor_fmt"] = brl(o["ValorTotal"] or 0)
        except Exception as e:
            print(f"[QUIMIO] orçamentos não lidos: {e}")

        outros = quimio.irmaos(cur, t) if t["Situacao"] == "ativo" else []
        return render_template("quimio/tratamento.html", t=t, itens=itens,
                               resumo=resumo, historico=historico,
                               outros=outros,
                               pode_excluir=quimio.pode_excluir(cur, t["TratamentoID"]),
                               orcamentos=orcamentos,
                               situacoes=quimio.SITUACOES,
                               # As etapas alimentam o select do "Enviar para".
                               # Sem elas o modal abria com a lista vazia: o
                               # botão respondia e não havia para onde mandar.
                               etapas=_etapas_do_fluxo(cur),
                               autorizacoes=cards, view="cards")
    finally:
        cur.close(); conn.close()


def _cards_das_aplicacoes(cur, itens):
    """As aplicações no formato que `autorizacao/_lista.html` já sabe desenhar.

    A consulta é a mesma da tela de Autorização, restrita às solicitações deste
    tratamento — inclusive o enriquecimento (anexos, espera, urgência, anexos
    faltando), porque é ele que decide se o botão de avançar fica habilitado.
    """
    ids = [i["SolicitacaoID"] for i in itens if i["SolicitacaoID"]]
    if not ids:
        return []
    from app.routes.autorizacao import _preparar_cards_sga
    from app.utils import tempos

    marcas = ", ".join(["%s"] * len(ids))
    cur.execute(f"""
        SELECT s.SolicitacaoID, s.PacienteID, s.PacienteNome, s.PacienteTelefone,
               s.Lateralidade, s.MedicoNome, s.ConvenioCod,
               s.ConvenioNome, s.EmpresaNome, s.Marca, s.DataSolicitacao,
               a.AutorizacaoID, a.StatusID, a.StatusHistoricoID, a.DataRegistro,
               st.StatusNome,
               TIMESTAMPDIFF(SECOND, a.DataRegistro, NOW()) AS DuracaoAtualSegundos,
               -- A tabela é `statuscomentario` (não `comentarios`), e conta
               -- por StatusHistoricoID, que é como a tela de Autorização conta.
               (SELECT COUNT(*) FROM statuscomentario c
                 WHERE c.StatusHistoricoID = a.StatusHistoricoID) AS ComentariosCount
          FROM solicitacoes s
          JOIN autorizacao a ON a.AutorizacaoID = (
               SELECT MAX(a2.AutorizacaoID) FROM autorizacao a2
                WHERE a2.SolicitacaoID = s.SolicitacaoID)
          LEFT JOIN statusautorizacao st ON st.StatusID = a.StatusID
         WHERE s.SolicitacaoID IN ({marcas})
         GROUP BY s.SolicitacaoID
         ORDER BY s.DataSolicitacao, s.SolicitacaoID
    """, ids)
    cards = [dict(r) for r in cur.fetchall()]

    # O card espera `Procedimentos` como LISTA — é o que `fmt.procedimentos`
    # recebe, e é ela que colapsa a repetição em "2× ...". Passando só o nome
    # avulso, o bloco de destaque do card saía vazio.
    #
    # Uma solicitação de quimio tem uma linha por APLICAÇÃO, então duas linhas
    # do mesmo procedimento são duas injeções — e "2× TRATAMENTO OCULAR..." é
    # exatamente o que precisa aparecer, não o nome repetido duas vezes.
    if cards:
        cur.execute(f"""SELECT SolicitacaoID, ProcedimentoNome
                          FROM solicitacoes
                         WHERE SolicitacaoID IN ({marcas})
                         ORDER BY SolicitacaoProcedID""", ids)
        por_solicitacao = {}
        for r in cur.fetchall():
            if r["ProcedimentoNome"]:
                por_solicitacao.setdefault(r["SolicitacaoID"], []).append(
                    r["ProcedimentoNome"])
        for c in cards:
            c["Procedimentos"] = por_solicitacao.get(c["SolicitacaoID"], [])

    try:
        _preparar_cards_sga(cards, tempos.carregar(cur), cur)
    except Exception as e:
        # Enfeite do card (anexos, cor da espera). Sem isto a lista ainda serve.
        print(f"[QUIMIO] card sem os derivados: {e}")
    return cards


@bp.route("/quimio/<codigo>/previstas", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def previstas(codigo):
    """Quantas aplicações o médico indicou.

    É o número que faz o painel acusar o que falta pedir. O tratamento
    detectado de uma guia do MV nasce com o padrão (3); quem sabe o que o
    médico indicou corrige aqui.
    """
    dados = request.get_json(silent=True) or {}
    try:
        qtd = int(dados.get("qtd_prevista"))
    except (TypeError, ValueError):
        return jsonify({"error": "Informe um número de aplicações."}), 400
    if qtd < 1 or qtd > 60:
        return jsonify({"error": "A quantidade prevista deve ficar entre 1 e 60."}), 400

    conn, cur = _conexao()
    try:
        cur.execute("""SELECT TratamentoID, QtdPrevista FROM tratamento_ocular
                        WHERE Codigo = %s""", (codigo,))
        t = cur.fetchone()
        if not t:
            return jsonify({"error": "Tratamento não encontrado."}), 404

        cur.execute("""SELECT COUNT(*) AS n FROM aplicacao_ocular
                        WHERE TratamentoID = %s AND Cancelada = 0""",
                    (t["TratamentoID"],))
        ja = cur.fetchone()["n"]
        if qtd < ja:
            # Diminuir abaixo do que já existe apagaria aplicação real da conta.
            return jsonify({"error": f"Este tratamento já tem {ja} aplicação(ões). "
                                     f"Para reduzir, cancele as que não vão acontecer."}), 400

        cur.execute("""UPDATE tratamento_ocular SET QtdPrevista = %s
                        WHERE TratamentoID = %s""", (qtd, t["TratamentoID"]))
        conn.commit()
        _auditar("PREVISTAS", f"{codigo}: previstas {t['QtdPrevista']} → {qtd}.",
                 {"Codigo": codigo, "De": t["QtdPrevista"], "Para": qtd})
        return jsonify({"ok": True, "qtd_prevista": qtd,
                        "faltam_solicitar": max(0, qtd - ja)})
    finally:
        cur.close(); conn.close()


@bp.route("/quimio/<codigo>/pedir", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def pedir(codigo):
    """Cria a solicitação das próximas N aplicações ainda não pedidas.

    Fechava o único buraco de mão única do módulo: a tela apontava "3 não
    solicitadas" e não havia como agir — a solicitação só nascia no MV.

    Corpo JSON: {quantidade: N}
    """
    dados = request.get_json(silent=True) or {}
    try:
        quantidade = int(dados.get("quantidade"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "erro": "Informe quantas aplicações pedir."}), 400

    conn, cur = _conexao()
    try:
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        cur.execute("SELECT * FROM tratamento_ocular WHERE Codigo = %s", (codigo,))
        tratamento = cur.fetchone()
        if not tratamento:
            return jsonify({"ok": False, "erro": "Tratamento não encontrado."}), 404

        criadas, erro = quimio.pedir(cur, tratamento, quantidade,
                                     usuario=_quem())
        if erro:
            conn.rollback()
            return jsonify({"ok": False, "erro": erro, "criadas": []}), 400

        conn.commit()
        ordens = ", ".join(f"{c['ordem']}ª ({c['solicitacao_id']})" for c in criadas)
        _auditar("PEDIDO", f"{codigo}: solicitadas {ordens}.",
                 {"Codigo": codigo, "Guias": [c["solicitacao_id"] for c in criadas],
                  "Ordens": [c["ordem"] for c in criadas]})
        return jsonify({"ok": True, "criadas": criadas, "erro": None,
                        "solicitacao_id": criadas[0]["solicitacao_id"]})
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] falha ao pedir: {e}")
        return jsonify({"ok": False, "erro": "Não foi possível criar a solicitação.",
                        "criadas": []}), 500
    finally:
        cur.close(); conn.close()


@bp.route("/quimio/solicitacao/<solicitacao_id>/sessoes", methods=["POST"])
@login_required
@perfil_required("QuimioOcular", "Solicitacao", "Autorizacao")
def separar_sessoes(solicitacao_id):
    """Guia com N aplicações do mesmo olho vira N cards. Corpo: {"olho": "OD"|"OE"}."""
    dados = request.get_json(silent=True) or {}
    conn, cur = _conexao()
    try:
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        novas, erro = quimio.separar_em_sessoes(cur, solicitacao_id, dados.get("olho"), _quem())
        if erro:
            conn.rollback()
            return jsonify({"ok": False, "erro": erro}), 400
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] sessões de {solicitacao_id}: {e}")
        return jsonify({"ok": False, "erro": "Não foi possível separar as sessões."}), 500
    finally:
        cur.close(); conn.close()
    # Documentos valem para todas as sessões; cópia depois do commit.
    conn, cur = _conexao()
    try:
        for nova in novas:
            quimio.copiar_anexos(cur, solicitacao_id, nova)
        conn.commit()
    except Exception as e:
        print(f"[QUIMIO] anexos das sessões de {solicitacao_id}: {e}")
    finally:
        cur.close(); conn.close()
    _auditar("SESSOES", f"Guia {solicitacao_id} separada em sessões ({dados.get('olho')}): "
                        + ", ".join(novas) + ".",
             {"Guia": solicitacao_id, "Novas": novas, "Olho": dados.get("olho")})
    return jsonify({"ok": True, "novas": novas})


@bp.route("/quimio/solicitacao/<solicitacao_id>/lateralidade", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def lateralidade(solicitacao_id):
    """Grava o olho de cada linha da guia e separa os blocos por olho.

    A guia continua UMA — é o número que o convênio tem. O que se separa é o
    acompanhamento: cada olho passa a ter o seu bloco de três sessões.

    Corpo JSON: {"lados": {"<SolicitacaoProcedID>": "OD"|"OE"}}
    """
    dados = request.get_json(silent=True) or {}
    conn, cur = _conexao()
    try:
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        blocos, erro = quimio.separar_por_olho(cur, solicitacao_id,
                                               dados.get("lados"),
                                               usuario=_quem())
        if erro:
            conn.rollback()
            return jsonify({"ok": False, "erro": erro, "blocos": []}), 400
        # OD e OE na mesma guia: cada olho vira a sua guia, para andar sozinho
        # no fluxo (antes, mover um card movia o do outro olho junto).
        nova, aviso = quimio.separar_guia_por_olho(cur, solicitacao_id)
        conn.commit()
        if nova:
            try:
                quimio.copiar_anexos(cur, solicitacao_id, nova)
                conn.commit()
            except Exception as e:
                print(f"[QUIMIO] anexos não copiados {solicitacao_id} → {nova}: {e}")
            _auditar("OLHO_SEPARADO", f"Guia {solicitacao_id}: outro olho foi para {nova}.",
                     {"Guia": solicitacao_id, "Nova": nova})
        resumo =" · ".join(f"{b['olho']} {b['codigo']} ({b['pedidas']}/{b['previstas']})"
                            for b in blocos)
        _auditar("LATERALIDADE",
                 f"Guia {solicitacao_id} separada por olho: {resumo or 'sem bloco'}.",
                 {"Guia": solicitacao_id, "Lados": dados.get("lados"),
                  "Blocos": [b["codigo"] for b in blocos]})
        return jsonify({"ok": True, "blocos": blocos, "erro": None,
                        "nova": nova, "aviso": aviso})
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] falha ao separar por olho: {e}")
        return jsonify({"ok": False, "erro": "Não foi possível separar por olho.",
                        "blocos": []}), 500
    finally:
        cur.close(); conn.close()


@bp.route("/quimio/<codigo>/editar", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def editar(codigo):
    """Olho, diagnóstico e medicamento — o que a solicitação não trouxe.

    O olho costuma vir vazio do MV e é o que separa dois tratamentos do mesmo
    paciente, então dá para corrigir aqui em vez de exigir retrabalho lá.
    """
    dados = request.get_json(silent=True) or {}
    campos = {}
    olho = _txt(dados.get("olho")).upper()
    # Só OD, OE ou vazio. Qualquer outra coisa é ignorada em silêncio — inclusive
    # o antigo "AO", que criava um tratamento que separar_por_olho() recusa.
    if olho in ("OD", "OE", ""):
        campos["Olho"] = olho or None
    for chave, coluna, limite in (("diagnostico", "Diagnostico", 120),
                                  ("medicamento", "Medicamento", 80),
                                  ("observacao", "Observacao", 500)):
        if chave in dados:
            campos[coluna] = _txt(dados.get(chave), limite) or None
    if not campos:
        return jsonify({"error": "Nada a alterar."}), 400

    conn, cur = _conexao()
    try:
        sets = ", ".join(f"`{c}` = %s" for c in campos)
        cur.execute(f"UPDATE tratamento_ocular SET {sets} WHERE Codigo = %s",
                    list(campos.values()) + [codigo])
        if not cur.rowcount:
            return jsonify({"error": "Tratamento não encontrado."}), 404
        conn.commit()
        _auditar("EDICAO", f"{codigo}: " + ", ".join(f"{c}={v}" for c, v in campos.items()),
                 dict(campos, Codigo=codigo))
        return jsonify({"ok": True})
    finally:
        cur.close(); conn.close()


@bp.route("/quimio/<codigo>/baixar", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def baixar(codigo):
    """Dá baixa nas sessões feitas antes do sistema.

    Corpo JSON: {"quantidade": N, "datas": ["AAAA-MM-DD" | "", ...]}
    """
    from datetime import date

    dados = request.get_json(silent=True) or {}
    try:
        quantidade = int(dados.get("quantidade"))
    except (TypeError, ValueError):
        return jsonify({"error": "Informe quantas sessões já foram feitas."}), 400
    datas = []
    for v in (dados.get("datas") or [])[:quantidade]:
        v = (v or "").strip()
        try:
            datas.append(date.fromisoformat(v) if v else None)
        except ValueError:
            return jsonify({"error": f"Data inválida: {v}."}), 400
    if any(d and d > date.today() for d in datas):
        return jsonify({"error": "Sessão realizada não pode ter data futura."}), 400

    conn, cur = _conexao()
    try:
        cur.execute("SELECT * FROM tratamento_ocular WHERE Codigo = %s", (codigo,))
        t = cur.fetchone()
        if not t:
            return jsonify({"error": "Tratamento não encontrado."}), 404
        n, erro = quimio.baixar_anteriores(cur, t, quantidade, datas, usuario=_quem())
        if erro:
            conn.rollback()
            return jsonify({"error": erro}), 400
        conn.commit()
        _auditar("BAIXA_ANTERIOR",
                 f"{codigo}: {n} sessão(ões) baixada(s) como realizadas antes do sistema.",
                 {"Codigo": codigo, "Quantidade": n,
                  "Datas": [d.isoformat() if d else None for d in datas]})
        return jsonify({"ok": True, "baixadas": n})
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] falha ao dar baixa em {codigo}: {e}")
        return jsonify({"error": "Não foi possível dar baixa."}), 500
    finally:
        cur.close(); conn.close()


@bp.route("/quimio/aplicacao/<int:aplicacao_id>/feita-antes", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def feita_antes(aplicacao_id):
    """Marca uma sessão que já tem guia como feita antes do sistema.

    Corpo JSON: {"data": "AAAA-MM-DD" | "DD/MM/AAAA" | ""}
    """
    from datetime import date, datetime as dt

    texto = ((request.get_json(silent=True) or {}).get("data") or "").strip()
    data = None
    if texto:
        for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                data = dt.strptime(texto, fmt).date()
                break
            except ValueError:
                pass
        if not data:
            return jsonify({"error": f"Data inválida: {texto}. Use dd/mm/aaaa."}), 400
        if data > date.today():
            return jsonify({"error": "Sessão realizada não pode ter data futura."}), 400

    conn, cur = _conexao()
    try:
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        tid, erro = quimio.marcar_feita_antes(cur, aplicacao_id, data, usuario=_quem())
        if erro:
            conn.rollback()
            return jsonify({"error": erro}), 400
        conn.commit()
        _auditar("FEITA_ANTES", f"Aplicação {aplicacao_id} marcada como realizada antes "
                                f"do sistema; guia retirada do fluxo.",
                 {"AplicacaoID": aplicacao_id, "TratamentoID": tid,
                  "Data": data.isoformat() if data else None})
        return jsonify({"ok": True})
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] falha ao marcar {aplicacao_id} como feita antes: {e}")
        return jsonify({"error": "Não foi possível marcar a sessão."}), 500
    finally:
        cur.close(); conn.close()


@bp.route("/quimio/aplicacao/<int:aplicacao_id>/remover-baixa", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def remover_baixa(aplicacao_id):
    """Desfaz a baixa de uma sessão lançada por engano."""
    conn, cur = _conexao()
    try:
        tid = quimio.remover_baixa(cur, aplicacao_id)
        if not tid:
            return jsonify({"error": "Sessão baixada não encontrada."}), 404
        conn.commit()
        _auditar("BAIXA_REMOVIDA", f"Baixa da aplicação {aplicacao_id} desfeita.",
                 {"AplicacaoID": aplicacao_id, "TratamentoID": tid})
        return jsonify({"ok": True})
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] falha ao remover baixa {aplicacao_id}: {e}")
        return jsonify({"error": "Não foi possível desfazer a baixa."}), 500
    finally:
        cur.close(); conn.close()


STATUS_CANCELADA = 16          # Cirurgia Cancelada


def _encerrar_guia_sem_aplicacao(cur, aplicacao_id, motivo):
    """Guia cuja última aplicação viva foi cancelada sai do fluxo.

    A tela da Quimio só mostra guias com aplicação viva. Sem isto, a guia
    cancelada ("aberto errado") ficava parada na etapa em que estava, sem
    aparecer em tela nenhuma, e a régua a cobrava em Atrasos para sempre (foi a
    M95851, 37 dias em Solicitação Recebida). Devolve o número da guia encerrada.
    """
    from app.utils import regua, retorno_agenda
    cur.execute("SELECT SolicitacaoID FROM aplicacao_ocular WHERE AplicacaoID = %s", (aplicacao_id,))
    sid = (cur.fetchone() or {}).get("SolicitacaoID")
    if not sid:
        return None
    cur.execute("""SELECT COUNT(*) AS n FROM aplicacao_ocular
                    WHERE SolicitacaoID = %s AND Cancelada = 0""", (sid,))
    if cur.fetchone()["n"]:
        return None
    cur.execute("SELECT StatusID FROM autorizacao WHERE SolicitacaoID = %s", (sid,))
    atual = (cur.fetchone() or {}).get("StatusID")
    if atual in regua.TERMINAIS:
        return None
    usuario = (session.get("user") or {}).get("Nome") or "Usuário"
    retorno_agenda._mover(cur, sid, STATUS_CANCELADA,
                          f"Aplicação de quimio cancelada por {usuario}"
                          + (f": {motivo}" if motivo else "") + ". Guia sem aplicação viva.")
    return sid


@bp.route("/quimio/aplicacao/<int:aplicacao_id>/cancelar", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def cancelar_aplicacao(aplicacao_id):
    """Marca a aplicação como cancelada, sem apagá-la.

    Apagar perderia o histórico (regra 8): a aplicação existiu, foi pedida,
    talvez autorizada, e alguém decidiu que não acontece. Isso é informação.
    """
    motivo = ((request.get_json(silent=True) or {}).get("motivo") or "").strip()
    conn, cur = _conexao()
    try:
        cur.execute("""UPDATE aplicacao_ocular
                          SET Cancelada = 1, MotivoCancelamento = %s
                        WHERE AplicacaoID = %s AND Cancelada = 0""",
                    (motivo[:200] or None, aplicacao_id))
        if not cur.rowcount:
            return jsonify({"error": "Aplicação não encontrada ou já cancelada."}), 404
        encerrada = _encerrar_guia_sem_aplicacao(cur, aplicacao_id, motivo)
        conn.commit()
        _auditar("CANCELAMENTO", f"Aplicação {aplicacao_id} cancelada. {motivo}"
                 + (f" Guia {encerrada} encerrada (Cirurgia Cancelada)." if encerrada else ""),
                 {"AplicacaoID": aplicacao_id, "Motivo": motivo, "GuiaEncerrada": encerrada})
        return jsonify({"ok": True})
    finally:
        cur.close(); conn.close()


def _tratamento_por_codigo(cur, codigo):
    cur.execute("SELECT * FROM tratamento_ocular WHERE Codigo = %s", (codigo,))
    return cur.fetchone()


@bp.route("/quimio/<codigo>/cancelar", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def cancelar_tratamento(codigo):
    """Cancela o tratamento inteiro (duplicado, aberto errado, suspenso).

    Não apaga: as sessões que não aconteceram ficam canceladas, a realizada
    fica como está, e a guia que ficar sem sessão viva vai para Cirurgia
    Cancelada (mesma regra do cancelar de uma aplicação).
    """
    motivo = _txt((request.get_json(silent=True) or {}).get("motivo"), 300)
    if not motivo:
        return jsonify({"error": "Informe o motivo do cancelamento."}), 400
    conn, cur = _conexao()
    try:
        t = _tratamento_por_codigo(cur, codigo)
        if not t:
            return jsonify({"error": "Tratamento não encontrado."}), 404
        if t["Situacao"] != "ativo":
            return jsonify({"error": "Este tratamento já não está ativo."}), 400
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        canceladas = quimio.cancelar_tratamento(cur, t, motivo, usuario=_quem())
        guias = [g for g in (_encerrar_guia_sem_aplicacao(cur, aid, f"tratamento {codigo} cancelado: {motivo}")
                             for aid in canceladas) if g]
        conn.commit()
        _auditar("TRATAMENTO_CANCELADO",
                 f"{codigo} cancelado: {motivo}. {len(canceladas)} sessão(ões) cancelada(s)"
                 + (f"; guia(s) {', '.join(guias)} encerrada(s) (Cirurgia Cancelada)." if guias else "."),
                 {"Codigo": codigo, "Motivo": motivo, "Aplicacoes": canceladas, "GuiasEncerradas": guias})
        return jsonify({"ok": True, "canceladas": len(canceladas), "guias": guias})
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] falha ao cancelar tratamento {codigo}: {e}")
        return jsonify({"error": "Não foi possível cancelar o tratamento."}), 500
    finally:
        cur.close(); conn.close()


@bp.route("/quimio/<codigo>/juntar", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def juntar_tratamento(codigo):
    """Junta este tratamento (duplicado) em outro do mesmo paciente.

    As guias passam para o destino, com a numeração refeita; este sai das telas
    como 'unificado'. É o conserto que não perde guia.
    """
    destino_codigo = _txt((request.get_json(silent=True) or {}).get("destino"), 24)
    conn, cur = _conexao()
    try:
        origem = _tratamento_por_codigo(cur, codigo)
        destino = _tratamento_por_codigo(cur, destino_codigo) if destino_codigo else None
        if not origem or not destino:
            return jsonify({"error": "Tratamento não encontrado."}), 404
        if origem["TratamentoID"] == destino["TratamentoID"]:
            return jsonify({"error": "Escolha outro tratamento."}), 400
        if origem["Situacao"] != "ativo" or destino["Situacao"] != "ativo":
            return jsonify({"error": "Os dois tratamentos precisam estar ativos."}), 400
        if quimio.chave_tela(origem) != quimio.chave_tela(destino):
            return jsonify({"error": "Só dá para juntar tratamentos do mesmo paciente."}), 400
        if origem["Olho"] and destino["Olho"] and origem["Olho"] != destino["Olho"]:
            return jsonify({"error": f"Olhos diferentes ({origem['Olho']} × {destino['Olho']}): "
                                     "cada olho é um tratamento."}), 400
        movidas, descartadas = quimio.juntar_tratamentos(cur, origem, destino, usuario=_quem())
        conn.commit()
        _auditar("TRATAMENTO_UNIFICADO",
                 f"{codigo} juntado em {destino['Codigo']}: {movidas} sessão(ões) levada(s)"
                 + (f", {descartadas} baixa(s) repetida(s) cancelada(s)." if descartadas else "."),
                 {"Origem": codigo, "Destino": destino["Codigo"], "Movidas": movidas,
                  "BaixasDescartadas": descartadas})
        return jsonify({"ok": True, "destino": destino["Codigo"], "movidas": movidas,
                        "descartadas": descartadas})
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] falha ao juntar {codigo} em {destino_codigo}: {e}")
        return jsonify({"error": "Não foi possível juntar os tratamentos."}), 500
    finally:
        cur.close(); conn.close()


@bp.route("/quimio/<codigo>/excluir", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def excluir_tratamento(codigo):
    """Apaga o tratamento que nunca teve guia (cadastrado por engano).

    Com guia não se apaga: a ligação é o que impede a detecção de recriá-lo, e
    é histórico. Para esses, Cancelar ou Juntar.
    """
    conn, cur = _conexao()
    try:
        t = _tratamento_por_codigo(cur, codigo)
        if not t:
            return jsonify({"error": "Tratamento não encontrado."}), 404
        if not quimio.pode_excluir(cur, t["TratamentoID"]):
            return jsonify({"error": "Este tratamento tem guia; use Cancelar ou Juntar."}), 400
        quimio.excluir_tratamento(cur, t["TratamentoID"])
        conn.commit()
        _auditar("TRATAMENTO_EXCLUIDO", f"{codigo} excluído (sem guia). Paciente {t['PacienteID']}.",
                 {"Codigo": codigo, "PacienteID": t["PacienteID"]})
        return jsonify({"ok": True})
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] falha ao excluir {codigo}: {e}")
        return jsonify({"error": "Não foi possível excluir o tratamento."}), 500
    finally:
        cur.close(); conn.close()


@bp.route("/quimio/novo", methods=["POST"])
@login_required
@perfil_required("QuimioOcular")
def novo():
    """Cadastro manual — o tratamento indicado antes de qualquer solicitação.

    É o caminho que faz a primeira aplicação aparecer como NÃO SOLICITADA desde
    o dia da indicação, em vez de só existir depois que alguém a pediu.
    """
    d = request.get_json(silent=True) or {}
    paciente_id = _txt(d.get("paciente_id"))
    if not paciente_id:
        return jsonify({"error": "Informe o paciente."}), 400
    if not str(d.get("medico_cod") or "").strip():
        return jsonify({"error": "Escolha o médico na lista."}), 400
    # O procedimento do MV é o que a 1ª sessão leva na guia: sem ele o
    # tratamento nasceria sem sessão nenhuma lançada.
    if not str(d.get("procedimento_id") or "").strip():
        return jsonify({"error": "Escolha o procedimento na lista do MV."}), 400
    # Quantas sessões o médico indicou e em qual delas o paciente está. Quem
    # chega na 3ª de 3 já fez duas antes do sistema: elas entram baixadas
    # (realizadas, sem guia) e a guia nova nasce como a 3ª.
    try:
        qtd = int(d.get("qtd_prevista") or quimio.SESSOES_POR_BLOCO)
        sessao = int(d.get("sessao_atual") or 1)
    except (TypeError, ValueError):
        return jsonify({"error": "Informe o total de sessões e a sessão atual."}), 400
    if qtd < 1 or qtd > 60:
        return jsonify({"error": "O total de sessões deve ficar entre 1 e 60."}), 400
    if sessao < 1 or sessao > qtd:
        return jsonify({"error": f"A sessão atual deve ficar entre 1 e {qtd}."}), 400

    conn, cur = _conexao()
    try:
        procedimento = str(d.get("procedimento_id") or "").strip() or None
        # O nome vem junto da busca no MV. O catálogo local ainda é consultado
        # para o medicamento padrão quando o procedimento já estiver nele —
        # Ozurdex, por exemplo, que o nome do procedimento não revela.
        info = quimio.procedimentos(cur).get(procedimento, {}) if procedimento else {}
        nome_procedimento = (_txt(d.get("procedimento_nome"), 160)
                             or info.get("rotulo"))
        # O ciclo do paciente para este olho/procedimento: cadastrar de novo
        # depois de um bloco fechado é o retorno da consulta, não um duplicado.
        olho_novo = _txt(d.get("olho"), 4).upper() or None
        # Prontuário com e sem zero à esquerda é o mesmo paciente (MV × manual).
        cur.execute("""SELECT * FROM tratamento_ocular
                        WHERE TRIM(LEADING '0' FROM PacienteID) = %s AND (Olho <=> %s)
                          AND (ProcedimentoID <=> %s) AND Situacao = 'ativo'
                        ORDER BY Ciclo DESC""",
                    (quimio.chave_paciente(paciente_id) or "-", olho_novo, procedimento))
        existentes = cur.fetchall()
        ciclo = max([e["Ciclo"] or 1 for e in existentes] or [0]) + 1
        # Já há um bloco ABERTO deste paciente, olho e procedimento: o mais
        # provável é duplicidade. Pergunta antes; "forcar" cria mesmo assim.
        if existentes and not d.get("forcar"):
            itens_ex = quimio.aplicacoes(cur, [e["TratamentoID"] for e in existentes])
            for e in existentes:
                r = quimio.resumir(e, itens_ex.get(e["TratamentoID"], []))
                if r["realizadas"] < r["previstas"]:
                    return jsonify({"duplicado": e["Codigo"],
                                    "error": (f"{e['PacienteNome'] or 'O paciente'} já tem o tratamento "
                                              f"{e['Codigo']} (ciclo {e['Ciclo'] or 1}"
                                              + (f", {e['Olho']}" if e["Olho"] else "")
                                              + f") em andamento: {r['realizadas']} de {r['previstas']} "
                                              "sessões realizadas.")}), 409
        codigo = quimio.proximo_codigo(cur)
        # Unidade e marca não se perguntam: a quimio ocular é feita no hospital,
        # e o padrão sai das guias de quimio que já existem (ver
        # quimio.unidade_padrao). Sem isto, a primeira guia de um tratamento
        # cadastrado à mão nascia com Empresa e Marca em "—", porque não há
        # solicitação anterior de onde copiá-las.
        emp_cod, emp_nome, marca = quimio.unidade_padrao(cur)
        cur.execute("""INSERT INTO tratamento_ocular
                (Codigo, PacienteID, PacienteNome, PacienteTelefone, Olho,
                 Diagnostico, Medicamento,
                 ProcedimentoID, ProcedimentoNome, MedicoCod, MedicoNome,
                 ConvenioCod, ConvenioNome, EmpresaCod, EmpresaNome, Marca,
                 QtdPrevista, Ciclo, DataInicio,
                 Situacao, Origem, Observacao, CriadoEm, CriadoPor)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        'ativo', 'manual', %s, %s, %s)""",
                    (codigo, paciente_id, _txt(d.get("paciente_nome"), 150) or None,
                     _txt(d.get("paciente_telefone"), 40) or None,
                     _txt(d.get("olho"), 4).upper() or None,
                     _txt(d.get("diagnostico"), 120) or None,
                     # Sem campo no formulário: o medicamento vem do consumo no
                     # MV (atualizar_medicamentos). O padrão do catálogo entra
                     # só quando o procedimento já o define.
                     info.get("medicamento"),
                     procedimento, nome_procedimento,
                     d.get("medico_cod") or None, _txt(d.get("medico_nome"), 150) or None,
                     d.get("convenio_cod") or None, _txt(d.get("convenio_nome"), 120) or None,
                     emp_cod, emp_nome, marca,
                     qtd, ciclo, d.get("data_inicio") or None,
                     _txt(d.get("observacao"), 500) or None,
                     datetime.now(), _quem()))

        # A 1ª sessão já sai lançada: o tratamento é cadastrado porque o médico
        # indicou, e a primeira aplicação é pedida na hora. Mesma transação —
        # se a guia não puder ser criada, o tratamento também não fica.
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        cur.execute("SELECT * FROM tratamento_ocular WHERE Codigo = %s", (codigo,))
        linha = cur.fetchone()
        if sessao > 1:
            _, erro = quimio.baixar_anteriores(cur, linha, sessao - 1, usuario=_quem())
            if erro:
                conn.rollback()
                return jsonify({"error": erro}), 400
        criadas, erro = quimio.pedir(cur, linha, 1, usuario=_quem())
        if erro:
            conn.rollback()
            return jsonify({"error": erro}), 400

        conn.commit()
        _auditar("CRIACAO", f"{codigo} criado para o paciente {paciente_id}, "
                            f"{qtd} sessão(ões) prevista(s); "
                            + (f"{sessao - 1} baixada(s) como feitas antes do sistema; "
                               if sessao > 1 else "")
                            + f"{sessao}ª lançada na guia {criadas[0]['solicitacao_id']}.",
                 {"Codigo": codigo, "PacienteID": paciente_id, "QtdPrevista": qtd,
                  "SessaoAtual": sessao, "Guia": criadas[0]["solicitacao_id"]})
        return jsonify({"ok": True, "codigo": codigo,
                        "solicitacao_id": criadas[0]["solicitacao_id"]})
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] falha ao criar tratamento: {e}")
        return jsonify({"error": "Não foi possível criar o tratamento."}), 500
    finally:
        cur.close(); conn.close()
