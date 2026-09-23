# -*- coding: utf-8 -*-
"""Orçamento de paciente: tela nova, gravação no MV e impressão.

Cabeçalho → VAL_PROC_ORCAMENTO   (código por SEQ_VAL_PROC_ORCAMENTO)
Itens     → ITVAL_PROC_ORCAMENTO (ligados por CD_VAL_PROC_ORCAMENTO)

Não há procedure oficial no MV para isto — o próprio cliente MV faz INSERT
direto. Fazemos o mesmo, com a sequência, empresa 1 (Max Day) e DT_REFERENCIA =
SYSDATE. A gravação real fica atrás de SGC_ORCAMENTO_MV=1 (como o cadastro de
paciente): desligada, a tela valida e mostra tudo, mas não grava.
"""
import os
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from flask import (Blueprint, jsonify, render_template, request, redirect,
                   url_for, flash, session)

from app.utils.decorators import login_required
from app.utils.database import get_mysql_connection
from app.utils import mv_lookups, orcamento_credito, tabela_precos

bp = Blueprint("orcamento", __name__, url_prefix="/orcamento")

EMPRESA = 1
CONVENIO_PARTICULAR = 3
FORMAS_PAGAMENTO = ["PIX", "Cartão de crédito", "Dinheiro", "Boleto", "Transferência"]


def gravacao_habilitada():
    return (os.getenv("SGC_ORCAMENTO_MV", "0").strip().lower()
            in ("1", "true", "sim", "on"))


def brl(valor):
    return "R$ " + ("{:,.2f}".format(float(valor or 0))
                    .replace(",", "X").replace(".", ",").replace("X", "."))


def moeda(texto):
    """'24.500,00' → Decimal('24500.00'); vazio → 0."""
    if not texto:
        return Decimal("0")
    limpo = (str(texto).replace("R$", "").strip().replace(".", "").replace(",", "."))
    try:
        return Decimal(limpo)
    except InvalidOperation:
        return Decimal("0")


# ---------------------------------------------------------------- dados (MV)

def _fetch_mv(sql, params):
    from conexao_mv import fetch_all
    return fetch_all(sql, params)


def buscar_paciente_por_cpf(cpf):
    lista = mv_lookups.paciente_por_cpf(cpf)
    if not lista:
        return None
    p = lista[0]
    return {"cd_paciente": p["PacienteID"], "nm_paciente": p["PacienteNome"],
            "nr_telefone": p.get("PacienteTelefone") or ""}


def preco_convenio(cd_pro_fat, cd_convenio):
    """Preço do procedimento para o convênio, como o MV precifica.

    Duas fontes, nessa ordem:
      1) TAB_CONVENIO — valor específico do procedimento naquele convênio
         (é onde ficam OPME, materiais, lentes e exames com preço próprio).
      2) Tabela de faturamento da regra do convênio — o caminho das cirurgias:
         o plano do convênio (CON_PLA) aponta uma regra (CD_REGRA); a regra
         (ITREGRA), por grupo de procedimento (CD_GRU_PRO), aponta a tabela
         (CD_TAB_FAT); e VAL_PRO tem o valor do procedimento naquela tabela.

    Best-effort: procedimento sem preço configurado para o convênio (ex.: uma
    cirurgia faturada por pacote, ou PARTICULAR sem tabela) devolve None e o
    valor fica para digitar. Devolve {"valor": <total>, "porte": None} — as
    chaves que o orcamento.js espera. O CD_PRO_FAT do MV é zero-preenchido
    (8 dígitos); casamos o código exato e, para códigos digitados sem zeros,
    também a versão com LPAD.
    """
    if not cd_pro_fat or not cd_convenio:
        return None
    pro = str(cd_pro_fat).strip()
    try:
        conv = int(cd_convenio)
    except (TypeError, ValueError):
        return None
    pro_pad = pro.zfill(8) if pro.isdigit() else pro
    binds = {"conv": conv, "pro": pro, "pro_pad": pro_pad}

    try:
        # 1) valor específico do convênio (OPME/materiais/exames)
        r = _fetch_mv("""
            SELECT VL_TAB_CONVENIO V FROM (
                SELECT VL_TAB_CONVENIO
                  FROM DBAMV.TAB_CONVENIO
                 WHERE CD_CONVENIO = :conv
                   AND CD_PRO_FAT IN (:pro, :pro_pad)
                   AND SN_ATIVO = 'S'
                 ORDER BY DT_VIGENCIA DESC NULLS LAST
            ) WHERE ROWNUM = 1
        """, binds)
        if r and r[0]["V"] is not None:
            return {"valor": float(r[0]["V"]), "porte": None}

        # 2) tabela de faturamento da regra do convênio (cirurgias etc.)
        r = _fetch_mv("""
            SELECT VL_TOTAL V FROM (
                SELECT v.VL_TOTAL
                  FROM DBAMV.VAL_PRO v
                  JOIN DBAMV.PRO_FAT p ON p.CD_PRO_FAT = v.CD_PRO_FAT
                  JOIN DBAMV.ITREGRA i ON i.CD_TAB_FAT = v.CD_TAB_FAT
                                      AND i.CD_GRU_PRO = p.CD_GRU_PRO
                  JOIN DBAMV.CON_PLA cp ON cp.CD_REGRA = i.CD_REGRA
                 WHERE cp.CD_CONVENIO = :conv
                   AND v.CD_PRO_FAT IN (:pro, :pro_pad)
                   AND v.SN_ATIVO = 'S'
                 ORDER BY v.DT_VIGENCIA DESC NULLS LAST
            ) WHERE ROWNUM = 1
        """, binds)
        if r and r[0]["V"] is not None:
            return {"valor": float(r[0]["V"]), "porte": None}
    except Exception as e:
        print(f"[ORCAMENTO] preço indisponível: {e}")
    return None


def listar_convenios():
    """Convênios ativos e que trazem solicitações; PARTICULAR primeiro."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        # Orçamento é financeiro: todos os convênios ativos entram, inclusive
        # PARTICULAR (que pode estar fora do filtro de "trazer solicitações").
        cur.execute("""SELECT ConvenioCod, ConvenioNome FROM convenios
                        WHERE Ativo = 1
                        ORDER BY (ConvenioCod = %s) DESC, ConvenioNome""",
                    (CONVENIO_PARTICULAR,))
        return [{"codigo": r["ConvenioCod"], "nome": r["ConvenioNome"]} for r in cur.fetchall()]
    finally:
        cur.close()
        conn.close()


def carregar_orcamento(numero):
    """Cabeçalho + itens do orçamento, para a impressão."""
    try:
        cab = _fetch_mv("""
            SELECT o.CD_VAL_PROC_ORCAMENTO, o.DT_REFERENCIA, o.DT_VALIDADE_ORCAMENTO,
                   o.NM_PACIENTE, o.CD_PACIENTE, o.NR_TELEFONE, o.EMAIL,
                   o.TP_ATENDIMENTO, o.FORMA_PAGAMENTO, o.DS_ESPECIFICACAO
              FROM DBAMV.VAL_PROC_ORCAMENTO o
             WHERE o.CD_VAL_PROC_ORCAMENTO = :cd
        """, {"cd": int(numero)})
        if not cab:
            return None
        c = cab[0]
        itens = _fetch_mv("""
            SELECT i.CD_PRO_FAT, p.DS_PRO_FAT, i.QTDE, i.VL_PRO_FAT, i.VL_PORTE
              FROM DBAMV.ITVAL_PROC_ORCAMENTO i
              LEFT JOIN DBAMV.PRO_FAT p ON p.CD_PRO_FAT = i.CD_PRO_FAT
             WHERE i.CD_VAL_PROC_ORCAMENTO = :cd ORDER BY i.CD_PRO_FAT
        """, {"cd": int(numero)})
        # nome do convênio (tabela local) pelo CD_CONVENIO do cabeçalho
        conv = ""
        cc = _fetch_mv("SELECT CD_CONVENIO FROM DBAMV.VAL_PROC_ORCAMENTO WHERE CD_VAL_PROC_ORCAMENTO=:cd",
                       {"cd": int(numero)})
        cd_conv = cc[0]["CD_CONVENIO"] if cc else None
        if cd_conv:
            conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
            try:
                cur.execute("SELECT ConvenioNome FROM convenios WHERE ConvenioCod=%s", (cd_conv,))
                r0 = cur.fetchone()
                conv = r0["ConvenioNome"] if r0 else f"Convênio {cd_conv}"
            finally:
                cur.close(); conn.close()
        # CPF do paciente (quando cadastrado), para o cabeçalho da impressão
        cpf = ""
        if c["CD_PACIENTE"]:
            det = mv_lookups.paciente_detalhe(c["CD_PACIENTE"])
            cpf = (det or {}).get("CPF", "")
        return {
            "numero": c["CD_VAL_PROC_ORCAMENTO"],
            "dt_referencia": c["DT_REFERENCIA"].strftime("%d/%m/%Y") if c["DT_REFERENCIA"] else "",
            "dt_validade": c["DT_VALIDADE_ORCAMENTO"].strftime("%d/%m/%Y") if c["DT_VALIDADE_ORCAMENTO"] else "",
            "paciente": c["NM_PACIENTE"], "cd_paciente": c["CD_PACIENTE"], "cpf": cpf,
            "telefone": c["NR_TELEFONE"] or "", "email": c["EMAIL"] or "",
            "tp_atendimento": "Cirúrgico / Internação" if c["TP_ATENDIMENTO"] == "I" else "Ambulatorial",
            "forma_pagamento": c["FORMA_PAGAMENTO"] or "", "observacao": c["DS_ESPECIFICACAO"] or "",
            "convenio": conv, "medico": "", "orientador": "", "parcelas": None,
            "inclusos": [], "nao_inclusos": [],
            "itens": [{"cd_pro_fat": i["CD_PRO_FAT"], "descricao": i["DS_PRO_FAT"] or i["CD_PRO_FAT"],
                       "qtde": int(i["QTDE"] or 1), "vl_pro_fat": float(i["VL_PRO_FAT"] or 0),
                       "vl_porte": float(i["VL_PORTE"] or 0)} for i in itens],
        }
    except Exception as e:
        # Sem esta linha o motivo real sumia: a tela dizia "Orçamento não
        # encontrado" tanto para número inexistente quanto para erro de SQL.
        print(f"[ORCAMENTO] Falha ao carregar {numero}: {str(e).splitlines()[0]}")
        return None


# ---------------------------------------------------------------- gravação

def gravar(dados, itens):
    """Grava no MV. Devolve (numero, erro). numero=None + erro quando falha ou
    quando a gravação está desligada."""
    if not gravacao_habilitada():
        return None, ("Orçamento validado, mas a gravação no MV está desligada "
                      "(SGC_ORCAMENTO_MV=0). Nada foi gravado.")
    try:
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return None, f"Sem conexão com o MV: {e}"

    cur = con.cursor()
    try:
        # A empresa é definida na sessão (não há coluna CD_MULTI_EMPRESA nesta
        # tabela); ATRIBUI_EMPRESA fixa a empresa 1 (Max Day), como no atendimento.
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [EMPRESA])
        cur.execute("SELECT DBAMV.SEQ_VAL_PROC_ORCAMENTO.NEXTVAL FROM DUAL")
        cd = int(cur.fetchone()[0])

        cur.execute("""
            INSERT INTO DBAMV.VAL_PROC_ORCAMENTO (
              CD_VAL_PROC_ORCAMENTO, DT_REFERENCIA, CD_PACIENTE, NM_PACIENTE,
              NR_TELEFONE, EMAIL, CD_CONVENIO, TP_ATENDIMENTO, CD_PRESTADOR,
              FORMA_PAGAMENTO, DT_VALIDADE_ORCAMENTO, DS_ESPECIFICACAO
            ) VALUES (
              :cd, SYSDATE, :cd_paciente, :nm_paciente,
              :nr_telefone, :email, :cd_convenio, :tp_atendimento, :cd_prestador,
              :forma_pagamento, :dt_validade, :ds_especificacao)
        """, dict(dados, cd=cd))

        for it in itens:
            cur.execute("""
                INSERT INTO DBAMV.ITVAL_PROC_ORCAMENTO (
                  CD_VAL_PROC_ORCAMENTO, CD_PRO_FAT, QTDE, VL_PRO_FAT, VL_PORTE
                ) VALUES (:cd, :cd_pro_fat, :qtde, :vl_pro_fat, :vl_porte)
            """, dict(it, cd=cd))
        con.commit()
        return cd, None
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return None, f"Falha ao gravar no MV: {str(e).splitlines()[0]}"
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass


def _usuario():
    return (session.get("UsuarioNome") or session.get("Nome")
            or session.get("nome_usuario") or session.get("nome") or "Usuário")


# ---------------------------------------------------------------- contexto comum

def _contexto_form(form, itens=None, erros=None):
    return dict(
        form=form, itens=itens or [], erros=erros, numero=None,
        dt_referencia=datetime.now().strftime("%d/%m/%Y %H:%M"),
        validade_default=(date.today() + timedelta(days=30)).isoformat(),
        convenios=listar_convenios(), prestadores=[],
        convenio_particular=CONVENIO_PARTICULAR,
        formas_pagamento=FORMAS_PAGAMENTO, total_fmt=brl(0))


# ---------------------------------------------------------------- rotas

def _prefill_do_agendamento(agendamento_id):
    """Dados do paciente/convênio/médico do agendamento, para já preencher o
    orçamento quando aberto pelo card da Agenda (botão 'Novo orçamento')."""
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
    except Exception:
        return {}
    try:
        cur.execute("""
            SELECT s.PacienteID, s.PacienteNome, s.PacienteTelefone,
                   s.ConvenioCod, s.MedicoCod, s.MedicoNome
              FROM agendamentos a
              JOIN (SELECT DISTINCT SolicitacaoID, PacienteID, PacienteNome,
                           PacienteTelefone, ConvenioCod, MedicoCod, MedicoNome
                      FROM solicitacoes) s ON s.SolicitacaoID = a.SolicitacaoID
             WHERE a.AgendamentoID = %s
             LIMIT 1
        """, (agendamento_id,))
        row = cur.fetchone()
    except Exception:
        row = None
    finally:
        cur.close(); conn.close()
    if not row:
        return {}

    medico_nome = (row.get("MedicoNome") or "").strip()
    prefill = {
        "cd_paciente": row.get("PacienteID") or "",
        "nm_paciente": (row.get("PacienteNome") or "").strip(),
        "nr_telefone": (row.get("PacienteTelefone") or "").strip(),
    }
    # Convênio NÃO vem do paciente: orçamento é sempre PARTICULAR (regra fixa).
    if row.get("MedicoCod"):
        prefill["cd_prestador"] = row["MedicoCod"]
        prefill["prestador_busca"] = (str(row["MedicoCod"]) +
                                      (" · " + medico_nome if medico_nome else ""))
    elif medico_nome:
        prefill["prestador_busca"] = medico_nome
    return prefill


@bp.route("/novo")
@login_required
def novo():
    agendamento = request.args.get("agendamento", "")
    form = {"cd_agendamento": agendamento,
            "cd_convenio": CONVENIO_PARTICULAR, "tp_atendimento": "I"}
    if agendamento:
        form.update(_prefill_do_agendamento(agendamento))
    return render_template("orcamento/novo.html", **_contexto_form(form))


@bp.route("/salvar", methods=["POST"])
@login_required
def salvar():
    f = request.form
    procs = f.getlist("item_pro_fat[]")
    cods = f.getlist("item_cd_pro_fat[]")
    qtds = f.getlist("item_qtde[]")
    valores = f.getlist("item_vl_pro_fat[]")
    portes = f.getlist("item_vl_porte[]")

    itens = []
    for i, proc in enumerate(procs):
        valor = moeda(valores[i] if i < len(valores) else "")
        if not proc.strip() or valor <= 0:
            continue
        itens.append({
            "cd_pro_fat": (cods[i] if i < len(cods) and cods[i] else proc.split(" ")[0]),
            "qtde": int(qtds[i] or 1), "vl_pro_fat": valor,
            "vl_porte": moeda(portes[i] if i < len(portes) else ""),
        })

    erros = []
    if not f.get("nm_paciente", "").strip():
        erros.append("Informe o nome do paciente.")
    if not f.get("cd_convenio"):
        erros.append("Selecione o convênio.")
    if f.get("tp_atendimento") not in ("I", "A"):
        erros.append("Selecione o tipo de atendimento.")
    if not itens:
        erros.append("Inclua ao menos um item com procedimento e valor.")

    if erros:
        return render_template("orcamento/novo.html", **_contexto_form(f, erros=erros)), 400

    validade = f.get("dt_validade_orcamento") or None
    dados = {
        "cd_paciente": int(f.get("cd_paciente")) if (f.get("cd_paciente") or "").isdigit() else None,
        "nm_paciente": f.get("nm_paciente").strip().upper(),
        "nr_telefone": f.get("nr_telefone") or None,
        "email": f.get("email") or None,
        # Orçamento é sempre PARTICULAR, independentemente do convênio do paciente.
        "cd_convenio": CONVENIO_PARTICULAR,
        "tp_atendimento": f.get("tp_atendimento"),
        "cd_prestador": int(f.get("cd_prestador")) if (f.get("cd_prestador") or "").isdigit() else None,
        "forma_pagamento": f.get("forma_pagamento") or None,
        "dt_validade": datetime.strptime(validade, "%Y-%m-%d").date() if validade else None,
        "ds_especificacao": (f.get("ds_especificacao") or "")[:1000] or None,
    }

    numero, erro = gravar(dados, itens)
    if erro:
        flash(erro)
        return render_template("orcamento/novo.html", **_contexto_form(f, erros=[erro])), 200

    # O MV guarda o orçamento, mas não de qual agendamento do SGC ele saiu: o
    # cabeçalho só tem CD_PACIENTE, e o paciente tem vários de cada. Sem este
    # registro, o card da agenda não tem como mostrar "orçamento nº X".
    total = sum(Decimal(str(i["vl_pro_fat"])) * i["qtde"]
                + Decimal(str(i.get("vl_porte") or 0)) for i in itens)
    orcamento_credito.registrar_orcamento(
        numero, total,
        agendamento_id=int(f["cd_agendamento"]) if (f.get("cd_agendamento") or "").isdigit() else None,
        paciente_id=dados["cd_paciente"], paciente_nome=dados["nm_paciente"],
        usuario=_usuario())

    flash("Orçamento %s salvo." % numero)
    if f.get("acao") == "pdf":
        return redirect(url_for("orcamento.impressao", numero=numero, imprimir=1))
    return redirect(url_for("orcamento.impressao", numero=numero))


@bp.route("/<numero>/impressao")
@login_required
def impressao(numero):
    o = carregar_orcamento(numero)
    if not o:
        flash("Orçamento não encontrado.")
        return redirect(url_for("orcamento.novo"))

    soma_proc = sum(Decimal(str(i["vl_pro_fat"])) * i["qtde"] for i in o["itens"])
    soma_porte = sum(Decimal(str(i.get("vl_porte") or 0)) for i in o["itens"])
    total = soma_proc + soma_porte
    for i in o["itens"]:
        i["vl_pro_fat_fmt"] = brl(i["vl_pro_fat"])
        i["vl_porte_fmt"] = brl(i["vl_porte"]) if i.get("vl_porte") else None
        i["subtotal_fmt"] = brl(Decimal(str(i["vl_pro_fat"])) * i["qtde"]
                                + Decimal(str(i.get("vl_porte") or 0)))
    o.update({"soma_proc_fmt": brl(soma_proc), "soma_porte_fmt": brl(soma_porte),
              "total_fmt": brl(total), "desconto": None, "desconto_fmt": brl(0),
              "desconto_pct": None})
    return render_template("orcamento/impressao.html", o=o, imprimir=request.args.get("imprimir"),
                           empresa={"nome": "Max Day", "empresa": 1})


@bp.route("/consulta")
@login_required
def consulta():
    """Orçamentos já emitidos — achar e reimprimir sem saber o número.

    Lê direto do MV (VAL_PROC_ORCAMENTO), e não da tabela local: orçamento
    feito pela tela do próprio MV também precisa aparecer aqui. O total sai da
    soma dos itens, como na impressão.
    """
    q = (request.args.get("q") or "").strip()
    de = request.args.get("de") or ""
    ate = request.args.get("ate") or ""
    paciente = (request.args.get("paciente") or "").strip()

    onde, binds = ["1 = 1"], {}
    if paciente.isdigit():
        onde.append("o.CD_PACIENTE = :pac")
        binds["pac"] = int(paciente)
    if q:
        if q.isdigit():
            onde.append("(TO_CHAR(o.CD_VAL_PROC_ORCAMENTO) = :q OR UPPER(o.NM_PACIENTE) LIKE :qn)")
            binds["q"] = q
        else:
            onde.append("UPPER(o.NM_PACIENTE) LIKE :qn")
        binds["qn"] = f"%{q.upper()}%"
    if de:
        onde.append("o.DT_REFERENCIA >= TO_DATE(:de,'YYYY-MM-DD')")
        binds["de"] = de
    if ate:
        onde.append("o.DT_REFERENCIA < TO_DATE(:ate,'YYYY-MM-DD') + 1")
        binds["ate"] = ate

    linhas = _fetch_mv(f"""
        SELECT * FROM (
            SELECT o.CD_VAL_PROC_ORCAMENTO NUMERO, o.NM_PACIENTE PACIENTE,
                   o.CD_PACIENTE CD_PACIENTE, o.NR_TELEFONE TELEFONE,
                   o.DT_REFERENCIA DATA, o.DT_VALIDADE_ORCAMENTO VALIDADE,
                   o.TP_ATENDIMENTO TP, o.FORMA_PAGAMENTO FORMA,
                   NVL(s.TOTAL, 0) TOTAL, NVL(s.ITENS, 0) ITENS
              FROM DBAMV.VAL_PROC_ORCAMENTO o
              -- Soma agrupada, e não dois subselects por linha: com 200
              -- orçamentos na tela aquilo eram 400 varreduras dos itens.
              LEFT JOIN (SELECT CD_VAL_PROC_ORCAMENTO,
                                SUM(VL_PRO_FAT * NVL(QTDE,1) + NVL(VL_PORTE,0)) TOTAL,
                                COUNT(*) ITENS
                           FROM DBAMV.ITVAL_PROC_ORCAMENTO
                          GROUP BY CD_VAL_PROC_ORCAMENTO) s
                     ON s.CD_VAL_PROC_ORCAMENTO = o.CD_VAL_PROC_ORCAMENTO
             WHERE {' AND '.join(onde)}
             ORDER BY o.CD_VAL_PROC_ORCAMENTO DESC
        ) WHERE ROWNUM <= 200
    """, binds)

    # Crédito já gerado, para a lista dizer o que virou pagamento.
    numeros = [r["NUMERO"] for r in linhas]
    try:
        creditos = orcamento_credito.creditos_por_orcamento(numeros)
        cancelados = orcamento_credito.orcamentos_cancelados(numeros)
    except Exception as e:
        print(f"[ORCAMENTO] créditos da consulta: {e}")
        creditos, cancelados = {}, {}

    itens = [{
        "numero": r["NUMERO"],
        "paciente": r["PACIENTE"] or "—",
        "cd_paciente": r["CD_PACIENTE"],
        "telefone": r["TELEFONE"] or "",
        "data": r["DATA"].strftime("%d/%m/%Y") if r["DATA"] else "",
        "validade": r["VALIDADE"].strftime("%d/%m/%Y") if r["VALIDADE"] else "",
        "tipo": "Cirúrgico" if r["TP"] == "I" else "Ambulatorial",
        "forma": r["FORMA"] or "",
        "itens": int(r["ITENS"] or 0),
        "total_fmt": brl(r["TOTAL"]),
        "credito": creditos.get(r["NUMERO"]),
        "cancelado": cancelados.get(r["NUMERO"]),
    } for r in linhas]

    return render_template("orcamento/consulta.html", orcamentos=itens,
                           filtros={"q": q, "de": de, "ate": ate, "paciente": paciente},
                           total=len(itens))


@bp.route("/paciente")
@login_required
def paciente():
    cpf = "".join(c for c in request.args.get("cpf", "") if c.isdigit())
    if len(cpf) != 11:
        return jsonify({})
    return jsonify(buscar_paciente_por_cpf(cpf) or {})


@bp.route("/preco")
@login_required
def preco():
    return jsonify(preco_convenio(request.args.get("pro_fat"), request.args.get("convenio")) or {})


@bp.route("/procedimento")
@login_required
def procedimento():
    """Autocomplete de procedimento/OPME para os itens.

    Com ?convenio=<cod>, traz só os procedimentos que têm valor naquele convênio
    e já devolve o valor (para preencher o item na hora)."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify([])
    convenio = request.args.get("convenio")
    tipo = (request.args.get("tipo") or "procedimento").strip().lower()

    # PACOTE, PROCEDIMENTO e HONORÁRIO saem da TABELA DE PREÇOS da casa: é ela
    # que diz o que se vende e por quanto. Só OPME continua vindo do MV, por
    # nome — material especial é catálogo vivo de 256 mil itens, que ninguém
    # manteria a mão numa planilha.
    if tipo == "opme":
        itens = [{"codigo": str(p["ProcedimentoID"]).strip(),
                  "nome": (p["ProcedimentoNome"] or "").strip(),
                  "valor": p.get("Valor"), "porte": None, "aviso": None}
                 for p in mv_lookups.buscar_procedimento_orcamento(q, convenio, tipo="opme")]
    else:
        itens = [{"codigo": str(p["ProcedimentoID"]).strip(),
                  "nome": (p["ProcedimentoNome"] or "").strip(),
                  "valor": p.get("Valor"), "porte": p.get("Porte"),
                  "aviso": p.get("Aviso")}
                 for p in tabela_precos.buscar(q, tipo=tipo)]
    return jsonify(itens)


@bp.route("/medico")
@login_required
def medico():
    """Autocomplete de médico (PRESTADOR) no MV, por código ou nome."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify([])
    return jsonify([
        {"codigo": m["MedicoCod"], "nome": (m["MedicoNome"] or "").strip(),
         "conselho": (m["MedicoConselho"] or "").strip()}
        for m in mv_lookups.buscar_medico(q)
    ])


# ==========================================================================
# Crédito do paciente — do orçamento aceito até a baixa na tesouraria
# ==========================================================================
def _total_do_orcamento(o):
    """Soma dos itens do orçamento, com porte, como a impressão calcula."""
    return sum(Decimal(str(i["vl_pro_fat"])) * i["qtde"]
               + Decimal(str(i.get("vl_porte") or 0)) for i in o["itens"])


@bp.route("/agendamento/<int:agendamento_id>")
@login_required
def do_agendamento(agendamento_id):
    """Orçamentos gerados a partir de um agendamento — consulta do card."""
    linhas = orcamento_credito.orcamentos_do_agendamento(agendamento_id)
    return jsonify({"orcamentos": [{
        "numero": r["NumeroMV"],
        "valor": float(r["ValorTotal"] or 0),
        "valor_fmt": brl(r["ValorTotal"]),
        "paciente": r["PacienteNome"] or "",
        "criado_em": r["CriadoEm"].strftime("%d/%m/%Y %H:%M") if r["CriadoEm"] else "",
        "criado_por": r["CriadoPor"] or "",
        "credito_id": r["CreditoID"],
        "credito_status": r["CreditoStatus"],
        "credito_valor_fmt": brl(r["CreditoValor"]) if r["CreditoValor"] is not None else None,
        "url_impressao": url_for("orcamento.impressao", numero=r["NumeroMV"]),
    } for r in linhas]})


@bp.route("/<int:numero>/credito", methods=["POST"])
@login_required
def gerar_credito(numero):
    """Gera o crédito do valor do orçamento para o paciente pagar na tesouraria.

    NÃO lança nada no caixa do MV: o crédito nasce aqui como ordem de pagamento
    com status, e quem confirma o recebimento é a tesouraria, na tela de
    créditos. Lançar em MOV_CAIXA sem combinar seria mexer no fechamento do
    caixa do hospital.
    """
    o = carregar_orcamento(numero)
    if not o:
        return _resposta_credito(numero, None, "Orçamento não encontrado.")

    # O agendamento vem do card quando o crédito é gerado de lá; senão, do
    # registro que o salvar() gravou quando o orçamento nasceu.
    agendamento_id = None
    if (request.form.get("agendamento") or "").isdigit():
        agendamento_id = int(request.form["agendamento"])
    else:
        registro = orcamento_credito.orcamento_por_numero(numero)
        agendamento_id = registro["AgendamentoID"] if registro else None

    credito_id, erro = orcamento_credito.gerar_credito(
        numero, _total_do_orcamento(o), agendamento_id=agendamento_id,
        paciente_id=o.get("cd_paciente"), paciente_nome=o.get("paciente"),
        usuario=_usuario())
    return _resposta_credito(numero, credito_id, erro)


def _resposta_credito(numero, credito_id, erro):
    """Responde em JSON para o card e com flash+redirect para o formulário."""
    if request.headers.get("X-Requested-With") == "fetch":
        if erro:
            return jsonify({"ok": False, "erro": erro}), 400
        return jsonify({"ok": True, "credito_id": credito_id,
                        "status": orcamento_credito.AGUARDANDO})
    if erro:
        flash(erro)
    else:
        # O número do CONTA A RECEBER é o que a tesouraria usa para achar a
        # cobrança na tela dela, então vai junto na mensagem.
        c = orcamento_credito.credito_por_id(credito_id) or {}
        identificacao = f"Crédito #{credito_id} gerado"
        if c.get("ContratoMV"):
            identificacao += f" · contrato MV {c['ContratoMV']}"
        if c.get("ConRecMV"):
            identificacao += f" · conta a receber {c['ConRecMV']}"
        flash(identificacao + ". O paciente pode pagar na tesouraria.")
    return redirect(request.referrer or url_for("orcamento.creditos"))


@bp.route("/<int:numero>/cancelar", methods=["POST"])
@login_required
def cancelar_orcamento(numero):
    """Cancela o orçamento (e o crédito dele, se houver).

    O registro continua no MV: VAL_PROC_ORCAMENTO não tem campo de situação, e
    apagar a linha perderia o histórico e furaria a numeração. O cancelamento
    fica no SGC, que é quem passa a tratá-lo como cancelado.
    """
    ok, erro = orcamento_credito.cancelar_orcamento(
        numero, usuario=_usuario(), motivo=request.form.get("motivo"))
    flash(erro or f"Orçamento {numero} cancelado.")
    return redirect(request.referrer or url_for("orcamento.consulta"))


PERIODOS = {"hoje": "Hoje", "7": "Últimos 7 dias", "30": "Últimos 30 dias",
            "mes": "Este mês", "tudo": "Todo o período", "custom": "Personalizado"}


def _periodo_creditos(chave, de_txt, ate_txt):
    """Período escolhido → (de, ate) em ISO, ou (None, None) para tudo."""
    from datetime import date as _date, timedelta as _td
    hoje = _date.today()
    if chave == "hoje":
        return hoje.isoformat(), hoje.isoformat()
    if chave == "7":
        return (hoje - _td(days=6)).isoformat(), hoje.isoformat()
    if chave == "mes":
        return hoje.replace(day=1).isoformat(), hoje.isoformat()
    if chave == "tudo":
        return None, None
    if chave == "custom":
        return (de_txt or None), (ate_txt or None)
    return (hoje - _td(days=29)).isoformat(), hoje.isoformat()     # "30"


@bp.route("/creditos")
@login_required
def creditos():
    """Tesouraria: créditos gerados, o que falta receber e a baixa."""
    # Antes de listar, pega no MV as baixas que a tesouraria deu. Só consulta
    # os créditos ainda abertos, então é barato e mantém a tela verdadeira sem
    # depender de ninguém rodar nada.
    sincronizados, erro_sync = orcamento_credito.sincronizar_status()
    if erro_sync:
        flash(erro_sync)
    elif sincronizados:
        flash(f"{sincronizados} crédito(s) pagos no MV foram atualizados aqui.")

    periodo = request.args.get("periodo") or "30"
    if periodo not in PERIODOS:
        periodo = "30"
    de, ate = _periodo_creditos(periodo, request.args.get("de"), request.args.get("ate"))
    q = (request.args.get("q") or "").strip() or None
    status = request.args.get("status") or orcamento_credito.AGUARDANDO
    if status not in (orcamento_credito.AGUARDANDO, orcamento_credito.PAGO,
                      orcamento_credito.CANCELADO, "todos"):
        status = orcamento_credito.AGUARDANDO

    linhas, _ = orcamento_credito.listar_creditos(
        status=None if status == "todos" else status, q=q, de=de, ate=ate)
    resumo = orcamento_credito.resumo_periodo(de=de, ate=ate, q=q)

    agora = datetime.now()
    for r in linhas:
        r["ValorFmt"] = brl(r["Valor"])
        r["Tom"] = orcamento_credito.STATUS_TOM.get(r["Status"], "muted")
        r["CriadoFmt"] = r["CriadoEm"].strftime("%d/%m/%Y %H:%M") if r["CriadoEm"] else ""
        r["CriadoData"] = r["CriadoEm"].strftime("%d/%m") if r["CriadoEm"] else ""
        r["PagoFmt"] = r["PagoEm"].strftime("%d/%m/%Y %H:%M") if r["PagoEm"] else ""
        dias = (agora.date() - r["CriadoEm"].date()).days if r["CriadoEm"] else 0
        r["Dias"] = dias
        r["Atrasado"] = r["Status"] == orcamento_credito.AGUARDANDO and dias > 7
        if r["Status"] == orcamento_credito.AGUARDANDO:
            r["Idade"] = "hoje" if dias == 0 else f"há {dias} dia{'s' if dias > 1 else ''}"
        elif r["Status"] == orcamento_credito.PAGO:
            r["Idade"] = " · ".join(x for x in (r.get("FormaPagamento"), r["PagoFmt"][:5]) if x)
        else:
            r["Idade"] = r.get("Observacao") or ""
        # Tudo que o painel lateral mostra vai no JSON da linha: o clique não
        # precisa ir ao servidor.
        r["Info"] = {
            "id": r["CreditoID"], "paciente": r.get("PacienteNome") or "—",
            "cod": r.get("PacienteID") or "", "orcamento": r.get("NumeroMV"),
            "valor": r["ValorFmt"], "status": r["Status"], "tom": r["Tom"],
            "contrato": r.get("ContratoMV") or "", "conrec": r.get("ConRecMV") or "",
            "criado": r["CriadoFmt"], "criado_por": r.get("CriadoPor") or "",
            "pago": r["PagoFmt"], "pago_por": r.get("PagoPor") or "",
            "forma": r.get("FormaPagamento") or "", "obs": r.get("Observacao") or "",
            "dias": dias,
        }

    por = resumo["por_status"]
    qt = {s: por.get(s, {}).get("n", 0) for s in (orcamento_credito.AGUARDANDO,
                                                   orcamento_credito.PAGO,
                                                   orcamento_credito.CANCELADO)}
    qt["todos"] = sum(qt.values())
    rotulo_periodo = {"hoje": "hoje", "7": "nos últimos 7 dias", "30": "nos últimos 30 dias",
                      "mes": "neste mês", "tudo": "no total", "custom": "no período"}[periodo]
    kpis = {
        "a_receber": brl(por.get(orcamento_credito.AGUARDANDO, {}).get("v", 0)),
        "a_receber_n": qt[orcamento_credito.AGUARDANDO],
        "recebido": brl(resumo["recebido_v"]), "recebido_n": resumo["recebido_n"],
        "recebido_rotulo": f"Recebido {rotulo_periodo}",
        "atrasados": resumo["atrasados"],
        "mais_antigo": resumo["mais_antigo"].strftime("%d/%m") if resumo["mais_antigo"] else "",
        "sem_mv": resumo["sem_mv"],
    }
    return render_template(
        # Template novo em arquivo próprio: templates recarregam do disco e a
        # rota só depois do restart — reusar o nome faria o processo antigo
        # renderizar o layout novo com os dados velhos.
        "orcamento/creditos_painel.html", creditos=linhas, kpis=kpis, qt=qt,
        formas=FORMAS_PAGAMENTO, periodos=PERIODOS, sincronizado=agora.strftime("%H:%M"),
        erro_sync=erro_sync,
        filtros={"status": status, "q": q or "", "periodo": periodo,
                 "de": request.args.get("de") or (de or ""),
                 "ate": request.args.get("ate") or (ate or "")})


@bp.route("/credito/<int:credito_id>/pagar", methods=["POST"])
@login_required
def pagar_credito(credito_id):
    ok, erro = orcamento_credito.baixar_credito(
        credito_id, usuario=_usuario(), forma=request.form.get("forma"),
        observacao=request.form.get("observacao"))
    flash(erro or f"Crédito #{credito_id} baixado como PAGO.")
    return redirect(request.referrer or url_for("orcamento.creditos"))


@bp.route("/credito/<int:credito_id>/cancelar", methods=["POST"])
@login_required
def cancelar_credito(credito_id):
    ok, erro = orcamento_credito.cancelar_credito(
        credito_id, usuario=_usuario(), motivo=request.form.get("motivo"))
    flash(erro or f"Crédito #{credito_id} cancelado.")
    return redirect(request.referrer or url_for("orcamento.creditos"))
