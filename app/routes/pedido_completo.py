"""Nova solicitação completa — a tela de 5 etapas igual ao pedido do Neo.

Paciente → Solicitação → Itens → Anexos → Resumo. Os campos e as regras estão
em app/utils/pedido_completo.py (e o levantamento do Neo em
docs/neo-agendamento-campos.md).

A guia nasce por `solicitacao.inserir_externa`, o mesmo caminho da Nova
solicitação de antes: numeração E/I, histórico inicial, auditoria, CID/TUSS.
Depois disso esta rota acrescenta o lado de cada procedimento, CID, indicação
e observação nas colunas que o resto do SGA já lê, e guarda o pedido inteiro
em `solicitacao_pedido`. Os anexos sobem em seguida pelo /salvar_anexos de
sempre (a regra de obrigatórios precisa da guia gravada para saber o
convênio).
"""
import unicodedata
from datetime import datetime

from flask import Blueprint, g, jsonify, render_template, request, session

from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required
from app.utils import pedido_completo as P

bp = Blueprint("pedido_completo", __name__)


def _mv(sql, params=None):
    from conexao_mv import fetch_all
    return fetch_all(sql, params or {})


def _sem_acento(t):
    return unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().upper().strip()


# ---------------------------------------------------------------- página
@bp.route("/solicitacao/nova")
@login_required
def nova():
    # Externa ou interna: sempre começa sem escolha, o usuário marca (médico e secretária: só externa, abaixo).
    tipo = None
    # A tela de nova solicitação das duas áreas: Oftalmologia (MAX DAY OFTALMO) e Cirurgia geral
    # (MAX DAY HOSPITAL). Aparecem só as áreas do usuário (Configurações › Usuários); com as duas,
    # o seletor troca na própria página. ?area= escolhe a de início.
    marcas = session.get("marcas_permitidas") or ["MAX DAY OFTALMO"]
    areas = [a for a, m in (("oftalmo", "MAX DAY OFTALMO"), ("geral", "MAX DAY HOSPITAL")) if m in marcas] or ["oftalmo"]
    if request.args.get("area") in areas:
        areas.sort(key=lambda a: a != request.args.get("area"))
    marca = "MAX DAY HOSPITAL" if areas[0] == "geral" else "MAX DAY OFTALMO"
    tipos = ["externa", "interna"]

    # Secretária de médico: só os médicos do vínculo dela (como no modal).
    medicos_fixos = None
    try:
        from app.utils import modo_medico
        ctx = modo_medico.contexto_medico()
        if ctx is not None:
            medicos_fixos = modo_medico.medicos_para_inserir(ctx) or []
            tipo = "externa"
            tipos = ["externa"]  # médico e secretária: só externa (vem do consultório)
    except Exception as e:
        print(f"[PEDIDO] médicos do vínculo não lidos: {e}")

    proximo = None
    conn = get_mysql_connection(); cur = conn.cursor()
    try:
        if not tipo:
            raise LookupError  # sem tipo escolhido ainda não há número
        prefixo = "I" if tipo == "interna" else "E"
        cur.execute(f"""SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED)) FROM solicitacoes
                         WHERE SolicitacaoID REGEXP '^{prefixo}[0-9]+$'""")
        proximo = f"{prefixo}{str(((cur.fetchone() or [0])[0] or 0) + 1).zfill(5)}"
    except LookupError:
        pass
    except Exception as e:
        print(f"[PEDIDO] próximo número: {e}")
    finally:
        cur.close(); conn.close()

    voltar = request.referrer if request.referrer and "/solicitacao/nova" not in request.referrer else "/autorizacao"
    return render_template("pedido/novo.html", tipo=tipo, areas=areas, marca=marca, op=P.OPCOES,
                           medicos_fixos=medicos_fixos, proximo_id=proximo, voltar=voltar, tipos=tipos,
                           agora=datetime.now().strftime("%d/%m/%Y %H:%M"),
                           obrigatorios=P.OBRIGATORIOS)


# ---------------------------------------------------------------- catálogos do MV
@bp.route("/pedido/planos/<int:cd_convenio>")
@login_required
def planos(cd_convenio):
    from app.utils import mv_agendar_paciente
    try:
        return jsonify(mv_agendar_paciente.planos(cd_convenio))
    except Exception as e:
        print(f"[PEDIDO] planos {cd_convenio}: {e}")
        return jsonify([])


@bp.route("/pedido/subplanos/<int:cd_convenio>/<int:cd_con_pla>")
@login_required
def subplanos(cd_convenio, cd_con_pla):
    from app.utils import mv_agendar_paciente
    try:
        return jsonify(mv_agendar_paciente.subplanos(cd_convenio, cd_con_pla))
    except Exception as e:
        print(f"[PEDIDO] subplanos {cd_convenio}/{cd_con_pla}: {e}")
        return jsonify([])


@bp.route("/pedido/buscar_anestesista")
@login_required
def buscar_anestesista():
    """Prestadores que já foram anestesistas (atividade 06) em avisos do MV."""
    q = _sem_acento(request.args.get("q"))
    if len(q) < 2:
        return jsonify([])
    p = {"t": f"%{q}%"}
    filtro = "UPPER(pr.NM_PRESTADOR) LIKE :t"
    if q.isdigit():
        filtro = "(pr.CD_PRESTADOR = :c OR pr.DS_CODIGO_CONSELHO = :q)"
        p = {"c": int(q), "q": q}
    try:
        linhas = _mv(f"""
            SELECT * FROM (
              SELECT pr.CD_PRESTADOR COD, pr.NM_PRESTADOR NOME, pr.DS_CODIGO_CONSELHO CRM
                FROM DBAMV.PRESTADOR pr
               WHERE {filtro} AND NVL(pr.TP_SITUACAO, 'A') = 'A'
                 AND EXISTS (SELECT 1 FROM DBAMV.PRESTADOR_AVISO pa
                              WHERE pa.CD_PRESTADOR = pr.CD_PRESTADOR AND pa.CD_ATI_MED = '06')
               ORDER BY pr.NM_PRESTADOR) WHERE ROWNUM <= 15""", p)
    except Exception as e:
        print(f"[PEDIDO] anestesistas: {e}")
        return jsonify([])
    return jsonify([{"cod": r["COD"], "nome": r["NOME"], "sub": f"CRM {r['CRM']}" if r.get("CRM") else ""}
                    for r in linhas])


@bp.route("/pedido/tipos_anestesia")
@login_required
def tipos_anestesia():
    """Catálogo do MV (DBAMV.TIP_ANEST): os mesmos 48 tipos que o Neo lista."""
    try:
        linhas = _mv("SELECT CD_TIP_ANEST COD, TRIM(DS_TIP_ANEST) NOME FROM DBAMV.TIP_ANEST ORDER BY 2")
        return jsonify([{"cod": r["COD"], "nome": r["NOME"]} for r in linhas])
    except Exception as e:
        print(f"[PEDIDO] tipos de anestesia: {e}")
        return jsonify([{"cod": "", "nome": n} for n in P.OPCOES["tipo_anestesia"]])


@bp.route("/pedido/buscar_equipamento")
@login_required
def buscar_equipamento():
    """Equipamentos do aviso de cirurgia (DBAMV.APARELHOS_EQUIPTO)."""
    q = _sem_acento(request.args.get("q"))
    try:
        linhas = _mv("""
            SELECT CD_APARELHO_EQUIPAMENTO COD, TRIM(DS_APARELHO_EQUIPAMENTO) NOME
              FROM DBAMV.APARELHOS_EQUIPTO
             WHERE (:t IS NULL OR UPPER(DS_APARELHO_EQUIPAMENTO) LIKE :t
                    OR TO_CHAR(CD_APARELHO_EQUIPAMENTO) = :q)
             ORDER BY 2""", {"t": f"%{q}%" if q else None, "q": q or None})
    except Exception as e:
        print(f"[PEDIDO] equipamentos: {e}")
        return jsonify([])
    return jsonify([{"cod": r["COD"], "nome": r["NOME"], "sub": f"cód. {r['COD']}"} for r in linhas[:30]])


@bp.route("/pedido/buscar_produto")
@login_required
def buscar_produto():
    """Produtos do MV: tipo=opme (SN_OPME), lente (nome com LENTE) ou material."""
    tipo = request.args.get("tipo") or "material"
    q = _sem_acento(request.args.get("q"))
    if len(q) < 2:
        return jsonify([])
    if tipo == "opme":
        from app.utils import mv_opme
        try:
            return jsonify([{"cod": r["COD"], "nome": r["NOME"],
                             "sub": f"cód. {r['COD']}" + (f" · saldo consignado {r['SALDO']}" if r.get("SALDO") else "")}
                            for r in mv_opme.buscar_produtos(q)])
        except Exception as e:
            print(f"[PEDIDO] OPME: {e}")
            return jsonify([])
    p = {"t": f"%{q}%"}
    filtro = "UPPER(p.DS_PRODUTO) LIKE :t"
    if q.isdigit():
        filtro = "(p.CD_PRODUTO = :c OR UPPER(p.DS_PRODUTO) LIKE :t)"
        p["c"] = int(q)
    extra = " AND UPPER(p.DS_PRODUTO) LIKE '%LENTE%'" if tipo == "lente" else " AND NVL(p.SN_OPME, 'N') = 'N'"
    try:
        linhas = _mv(f"""
            SELECT * FROM (
              SELECT p.CD_PRODUTO COD, TRIM(p.DS_PRODUTO) NOME FROM DBAMV.PRODUTO p
               WHERE NVL(p.TP_ATIVO, 'S') = 'S' AND {filtro}{extra}
               ORDER BY p.DS_PRODUTO) WHERE ROWNUM <= 20""", p)
    except Exception as e:
        print(f"[PEDIDO] produtos ({tipo}): {e}")
        return jsonify([])
    return jsonify([{"cod": r["COD"], "nome": r["NOME"], "sub": f"cód. {r['COD']}"} for r in linhas])


@bp.route("/pedido/salas")
@login_required
def salas():
    """Salas do MV, com o centro cirúrgico, para o bloco escolhido."""
    from app.utils import mv_cirurgia_mapa
    bloco = _sem_acento(request.args.get("bloco"))
    try:
        todas = mv_cirurgia_mapa.salas()
    except Exception as e:
        print(f"[PEDIDO] salas: {e}")
        return jsonify([])
    ocultas = set()
    try:
        from app.utils import mapa_salas
        conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
        try:
            ocultas = {int(x) for x in mapa_salas.ocultas(cur)}
        finally:
            cur.close(); conn.close()
    except Exception as e:
        print(f"[PEDIDO] salas ocultas: {e}")
    out = []
    for s in todas:
        centro = _sem_acento(s.get("CENTRO_NOME"))
        if bloco == "ENDOSCOPIA" and "ENDOSC" not in centro:
            continue
        if bloco == "CENTRO CIRURGICO" and "ENDOSC" in centro:
            continue
        if s.get("COD") in ocultas:
            continue
        out.append({"cod": s["COD"], "nome": s["NOME"], "centro": s.get("CENTRO_NOME")})
    return jsonify(out)


@bp.route("/pedido/docs_obrigatorios")
@login_required
def docs_obrigatorios():
    """Tipos de anexo obrigatórios para um convênio (Configurações › Tipos de anexo).
    Geral segue o obrigatório do NEOH (ObrigatorioGeral); Oftalmo, o geral + por convênio."""
    from app.utils.anexos_regras import obrigatorios_por_area
    conv = request.args.get("convenio")
    area = "geral" if request.args.get("area") == "geral" else "oftalmo"
    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        obrig = [{"id": t["TipoAnexoID"], "nome": t["Nome"]} for t in obrigatorios_por_area(cur, area, conv)]
        cur.execute("SELECT TipoAnexoID id, Nome nome FROM tipos_anexo WHERE Ativo = 1 ORDER BY Ordem, Nome")
        return jsonify({"obrigatorios": obrig, "tipos": cur.fetchall()})
    finally:
        cur.close(); conn.close()


# ---------------------------------------------------------------- salvar
def _lado_sga(lado, area):
    """Rótulo da tela → valor gravado em solicitacoes.Lateralidade."""
    v = _sem_acento(lado)
    if area == "oftalmo":
        return {"OLHO DIREITO": "OD", "OLHO ESQUERDO": "OE", "AMBOS OS OLHOS": "AO"}.get(v, v)
    return v  # DIREITO, ESQUERDO, BILATERAL, NAO SE APLICA, SUPERIOR, INFERIOR


@bp.route("/pedido/salvar", methods=["POST"])
@login_required
def salvar():
    d = request.get_json() or {}
    area = "geral" if d.get("area") == "geral" else "oftalmo"
    falta = P.faltando(d)
    # O que a guia de sempre já exige.
    # Cirurgia geral aceita paciente sem cadastro no MV (nome, nascimento, sexo, telefone).
    sem_cadastro = area == "geral" and str(d.get("sem_cadastro") or "") in ("1", "true", "True")
    obrig = (("medico", "Médico"), ("convenio", "Convênio")) if sem_cadastro else \
        (("paciente_id", "Paciente"), ("medico", "Médico"), ("convenio", "Convênio"))
    for k, rot in obrig:
        if not str(d.get(k) or "").strip():
            falta.insert(0, rot)
    if falta:
        return jsonify({"sucesso": False, "mensagem": "Falta preencher: " + ", ".join(falta) + ".",
                        "faltando": falta}), 400

    procs = [p for p in d.get("procedimentos") or [] if str(p.get("codigo") or "").strip()]
    # O principal primeiro: é a 1ª linha da guia (o resto do SGA lê o 1º).
    procs.sort(key=lambda p: 0 if p.get("principal") else 1)
    lados = [_lado_sga(p.get("lateralidade"), area) for p in procs]
    from app.utils.lateralidade import LADOS_VALIDOS
    if any(l not in LADOS_VALIDOS for l in lados):
        return jsonify({"sucesso": False, "mensagem": "Lateralidade inválida num dos procedimentos."}), 400

    from app.routes.solicitacao import inserir_externa
    payload = {
        "PacienteID": d.get("paciente_id"), "PacienteNome": d.get("paciente_nome"),
        "PacienteTelefone": d.get("telefone"),
        "Lateralidade": lados[0],
        "ConvenioCod": d.get("convenio"), "ConvenioNome": d.get("convenio_nome"),
        "Marca": "MAX DAY HOSPITAL" if area == "geral" else "MAX DAY OFTALMO",
        "MedicoCod": d.get("medico"), "MedicoNome": d.get("medico_nome"),
        "Procedimentos": [{"ProcedimentoID": p["codigo"], "ProcedimentoNome": p.get("nome") or p["codigo"]}
                          for p in procs],
        "Tipo": d.get("tipo"),
    }
    if sem_cadastro:
        payload["PacienteID"] = None
        payload["SemCadastro"] = {"nome": d.get("paciente_nome"), "nascimento": d.get("nascimento"),
                                  "sexo": d.get("sexo"), "telefone": d.get("telefone") or d.get("celular"),
                                  "email": d.get("email")}
    resp = inserir_externa(payload)
    corpo, status = (resp if isinstance(resp, tuple) else (resp, 200))
    j = corpo.get_json() or {}
    if not j.get("sucesso"):
        return corpo, status
    sid = j["SolicitacaoID"]

    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or 0,))
        cur.execute("SELECT SolicitacaoProcedID FROM solicitacoes WHERE SolicitacaoID = %s ORDER BY SolicitacaoProcedID",
                    (sid,))
        linhas = [r["SolicitacaoProcedID"] for r in cur.fetchall()]
        indicacao = (d.get("indicacao_clinica") or "").strip()[:2000] or None
        obs = "\n".join(x for x in ((d.get("observacoes_medico") or "").strip(),
                                    (d.get("observacoes_extras") or "").strip()) if x)[:2000] or None
        cid = (d.get("cid_01") or "").strip()[:10] or None
        for proc_id, lado in zip(linhas, lados):
            cur.execute("""UPDATE solicitacoes SET Lateralidade = %s,
                                  CID = COALESCE(%s, CID),
                                  IndicacaoClinica = COALESCE(%s, IndicacaoClinica),
                                  ObservacaoSolicitacao = COALESCE(%s, ObservacaoSolicitacao)
                            WHERE SolicitacaoProcedID = %s""", (lado, cid, indicacao, obs, proc_id))
        d["solicitacao_id"] = sid
        d["procedimentos"] = [dict(p, linha=l) for p, l in zip(procs, linhas)]
        P.gravar(cur, sid, d, session.get("usuario_id"))
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"[PEDIDO] {sid} criada, mas o pedido completo não foi gravado: {e}")
        return jsonify({"sucesso": True, "SolicitacaoID": sid, "aviso":
                        f"A guia {sid} foi criada, mas os dados completos não foram gravados ({e})."})
    finally:
        cur.close(); conn.close()
    aviso_opme = _abrir_opme(sid, d) if d.get("possui_opme") == "Sim" else None
    if aviso_opme:
        return jsonify({"sucesso": True, "SolicitacaoID": sid, "aviso": aviso_opme})
    return jsonify({"sucesso": True, "SolicitacaoID": sid, "mensagem": f"Solicitação {sid} criada."})


def _abrir_opme(sid, d):
    """"Possui OPME? Sim" abre o pedido de OPME da guia (app/routes/opme.py),
    com os itens da tabela OPME — o setor e a Autorização de OPME passam a ver.
    Falha aqui não desfaz a guia: devolve o aviso para a tela."""
    from app.routes import opme
    itens = [{"cd_produto": x.get("codigo"), "descricao": x.get("nome") or x.get("codigo"),
              "quantidade": x.get("qtd") or 1, "fornecedor": x.get("fornecedor"),
              "observacao": "OPME de retirada" if x.get("retirada") else None}
             for x in (d.get("opme") or []) if (x.get("nome") or x.get("codigo"))]
    obs = " · ".join(f"{r}: {d[k]}" for k, r in (("origem_opme", "Origem"), ("opme_cobranca", "Cobrança"))
                     if str(d.get(k) or "").strip())
    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        opme.abrir_da_solicitacao(cur, sid, itens, observacao=obs or None)
        conn.commit()
        return None
    except Exception as e:
        conn.rollback()
        print(f"[PEDIDO] {sid}: pedido de OPME não aberto: {e}")
        return f"Solicitação {sid} criada, mas o pedido de OPME não foi aberto ({e}). Abra pelo ícone de OPME no Fluxo."
    finally:
        cur.close(); conn.close()


@bp.route("/pedido/<sid>")
@login_required
def ler(sid):
    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        return jsonify(P.ler(cur, sid) or {})
    finally:
        cur.close(); conn.close()
