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
import re
import threading
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from flask import (Blueprint, current_app, jsonify, render_template, request,
                   redirect, url_for, flash, session)

from app.utils.decorators import login_required, perfil_required
from app.utils.database import get_mysql_connection
from app.utils import catalogo_opme, mv_lookups, orcamento_credito, orcamento_geral, tabela_precos

bp = Blueprint("orcamento", __name__, url_prefix="/orcamento")

# Quantos itens a busca de procedimento/OPME mostra de uma vez. Eram 20, e o
# catálogo de lentes do convênio particular tem 60: escolher a primeira lente
# funcionava, procurar a segunda esbarrava no corte — a lista parava em "LENTE
# CLAREON IOL W" e tudo o que vem depois (Hoya, Rayone, Tecnis…) parecia não
# existir. 50 cobre as buscas reais da casa, e o que passar disso a tela avisa
# em vez de esconder.
LIMITE_BUSCA = 50

# Uma atualização de cada vez. Sem isto, cada tecla digitada enquanto o espelho
# está vencido abriria a sua própria thread e a sua própria conexão com o MV.
_opme_atualizando = threading.Lock()


def _atualizar_opme_se_vencido(convenio):
    """Repõe o espelho do OPME em SEGUNDO PLANO quando ele passa da validade.

    Em segundo plano porque a releitura custa ~7s no MV, e quem está digitando
    o nome de uma lente não tem por que esperar por ela. Enquanto isso a busca
    responde com o que já está guardado: preço de um dia atrás é melhor resposta
    do que sete segundos de espera — e o valor ainda é conferido na tela antes
    de o orçamento ser salvo.
    """
    try:
        if not convenio or not catalogo_opme.vencido(convenio):
            return
        if not _opme_atualizando.acquire(blocking=False):
            return
        app = current_app._get_current_object()

        def repor():
            try:
                with app.app_context():
                    n, erro = catalogo_opme.sincronizar(convenio)
                    print(f"[ORCAMENTO] espelho de OPME do convênio {convenio}: "
                          f"{n} itens" + (f" · {erro}" if erro else ""))
            finally:
                _opme_atualizando.release()

        threading.Thread(target=repor, daemon=True).start()
    except Exception as e:
        print(f"[ORCAMENTO] espelho de OPME não reposto: {e}")

EMPRESA = 1
CONVENIO_PARTICULAR = 3
FORMAS_PAGAMENTO = ["PIX", "Cartão de crédito", "Cartão de débito", "Dinheiro", "Boleto",
                    "Transferência"]
# Desconto só no pagamento à vista: o dinheiro entra de uma vez. Crédito e
# boleto ficam de fora. Comparado sem caixa: o MV tem "CARTÃO DE CRÉDITO".
FORMAS_A_VISTA = ("PIX", "Cartão de débito", "Dinheiro", "Transferência")
DESCONTO_MIN, DESCONTO_MAX = Decimal("1"), Decimal("10")


def a_vista(forma):
    return (forma or "").strip().casefold() in {f.casefold() for f in FORMAS_A_VISTA}


def aplicar_desconto(bruto, pct):
    """(valor do desconto, líquido), em centavos. pct vazio/0 = sem desconto."""
    bruto = Decimal(str(bruto or 0))
    pct = Decimal(str(pct or 0))
    desconto = (bruto * pct / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return desconto, bruto - desconto


def ler_desconto(texto, forma):
    """Desconto do formulário → (pct ou None, erro ou None).

    Inteiro de 1 a 10%, e só com pagamento à vista. Vazio ou 0 = sem desconto."""
    t = (texto or "").strip().replace("%", "").strip()
    if not t:
        return None, None
    if not t.isdigit() or len(t) > 2:
        return None, "Desconto inválido: use um número inteiro de 1 a 10."
    pct = Decimal(t)
    if pct == 0:
        return None, None
    if not (DESCONTO_MIN <= pct <= DESCONTO_MAX):
        return None, "O desconto vai de 1% a 10%."
    if not a_vista(forma):
        return None, ("Desconto só no pagamento à vista (" + ", ".join(FORMAS_A_VISTA) + ").")
    return pct.quantize(Decimal("0.01")), None


# Linha que o SGI põe no fim da Observação (DS_ESPECIFICACAO) do MV quando há
# desconto: o orçamento do MV não tem campo de desconto, e assim quem abre pela
# tela do MV vê o desconto e o líquido. Ao reabrir/imprimir pelo SGI a linha é
# tirada (o SGI mostra o desconto nos totais) e, ao salvar, é refeita.
MARCA_DESCONTO = "[SGI] Desconto"
_RE_LINHA_DESCONTO = re.compile(r"\s*" + re.escape(MARCA_DESCONTO) + r"[^\n]*")
LIMITE_OBS = 1000


def obs_sem_desconto(texto):
    return _RE_LINHA_DESCONTO.sub("", texto or "").rstrip()


def _como_info(desconto):
    """Aceita o % (desconto à vista do Oftalmo) ou o dict do desconto."""
    if not desconto:
        return None
    if isinstance(desconto, dict):
        return desconto
    return {"tipo": "pct", "pct": Decimal(str(desconto)), "valor": None, "avulso": False}


def aplicar_info(bruto, desconto):
    """(valor do desconto, líquido) para qualquer desconto: %, valor ou cortesia."""
    info = _como_info(desconto)
    bruto = Decimal(str(bruto or 0))
    if not info:
        return Decimal("0.00"), bruto
    if info["tipo"] == "cortesia":
        return bruto, Decimal("0.00")
    if info["tipo"] == "valor":
        d = min(Decimal(str(info["valor"] or 0)), bruto).quantize(Decimal("0.01"))
        return d, bruto - d
    return aplicar_desconto(bruto, info.get("pct"))


def rotulo_desconto(desconto):
    """'5%', 'R$ 300,00' ou 'cortesia'."""
    info = _como_info(desconto)
    if not info:
        return ""
    if info["tipo"] == "cortesia":
        return "cortesia"
    if info["tipo"] == "valor":
        return brl(info["valor"])
    return pct_fmt(info["pct"])


def obs_com_desconto(texto, desconto, bruto):
    """Observação para o MV: o texto digitado + a linha do desconto, se houver."""
    obs = obs_sem_desconto(texto)
    info = _como_info(desconto)
    if not info:
        return obs[:LIMITE_OBS] or None
    valor_desc, liquido = aplicar_info(bruto, info)
    if info.get("avulso"):
        cabeca = ("[SGI] Desconto cortesia" if info["tipo"] == "cortesia"
                  else f"[SGI] Desconto {rotulo_desconto(info)}")
    else:
        cabeca = f"{MARCA_DESCONTO} à vista {rotulo_desconto(info)}"
    # O desconto passa por aprovação no SGI: até lá vale o valor sem desconto.
    linha = (f"{cabeca} (vale só se aprovado no SGI): valor sem desconto {brl(bruto)}, "
             f"desconto - {brl(valor_desc)}, total com desconto {brl(liquido)}")
    obs = obs[:LIMITE_OBS - len(linha) - 1].rstrip()
    return (obs + "\n" + linha) if obs else linha


TIPOS_DESCONTO_GERAL = (("", "Sem desconto"), ("pct", "Percentual (%)"),
                        ("valor", "Valor do desconto (R$)"),
                        # Digita o que o paciente vai pagar; grava como desconto em
                        # valor (bruto − final). Orçamento 879: digitaram o final no
                        # campo do desconto e o total virou a diferença.
                        ("final", "Valor final com desconto (R$)"),
                        ("cortesia", "Cortesia (100%)"))
EXT_COMPROVANTE = (".pdf", ".png", ".jpg", ".jpeg", ".webp")


def ler_desconto_geral(tipo, valor_txt, bruto):
    """Desconto avulso do Geral particular → (info ou None, erro ou None).
    Percentual (acima de 0 e até 100), valor (até o total) ou cortesia. Não
    depende da forma de pagamento; o comprovante é conferido à parte."""
    tipo = (tipo or "").strip()
    if not tipo:
        return None, None
    if tipo == "cortesia":
        return {"tipo": "cortesia", "pct": Decimal("100"), "valor": None, "avulso": True}, None
    t = (valor_txt or "").strip().replace("%", "").replace("R$", "").strip()
    if tipo == "pct":
        try:
            pct = Decimal(t.replace(",", "."))
        except InvalidOperation:
            return None, "Informe o percentual do desconto."
        if not (Decimal("0") < pct <= Decimal("100")):
            return None, "O percentual do desconto vai de 0,01% a 100%."
        return {"tipo": "pct", "pct": pct.quantize(Decimal("0.01")), "valor": None, "avulso": True}, None
    if tipo == "final":
        final = moeda(t)
        b = Decimal(str(bruto or 0))
        if final <= 0:
            return None, "Informe o valor final que o paciente vai pagar."
        if final >= b:
            return None, "O valor final com desconto tem que ser menor que o valor do orçamento."
        return {"tipo": "valor", "pct": None, "valor": (b - final).quantize(Decimal("0.01")), "avulso": True}, None
    if tipo == "valor":
        valor = moeda(t)
        if valor <= 0:
            return None, "Informe o valor do desconto."
        if valor > Decimal(str(bruto or 0)):
            return None, "O desconto não pode passar do valor do orçamento."
        return {"tipo": "valor", "pct": None, "valor": valor.quantize(Decimal("0.01")), "avulso": True}, None
    return None, "Tipo de desconto inválido."


def pct_fmt(pct):
    """Decimal('5.00') → '5%'; Decimal('2.50') → '2,5%'."""
    return f"{Decimal(str(pct)).normalize():f}".replace(".", ",") + "%"


def gravacao_habilitada():
    """Em modo treinamento sempre grava: a base é de teste, e gravar é o
    exercício (ver app/utils/mv_modo.py)."""
    from app.utils import mv_modo
    return mv_modo.escrita_liberada("SGC_ORCAMENTO_MV")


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
                   o.TP_ATENDIMENTO, o.FORMA_PAGAMENTO, o.DS_ESPECIFICACAO,
                   o.CD_PRESTADOR, (SELECT pr.NM_PRESTADOR FROM DBAMV.PRESTADOR pr
                                     WHERE pr.CD_PRESTADOR = o.CD_PRESTADOR) NM_PRESTADOR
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
            "forma_pagamento": c["FORMA_PAGAMENTO"] or "",
            "observacao": obs_sem_desconto(c["DS_ESPECIFICACAO"]),
            "convenio": conv, "medico": (c.get("NM_PRESTADOR") or "").strip(), "cd_prestador": c.get("CD_PRESTADOR"),
            "orientador": "", "parcelas": None,
            "desconto_info": _desconto_de(numero),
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


def _desconto_de(numero):
    """Desconto do orçamento (registro do SGI: info_desconto), ou None. Sem
    conseguir ler, None: melhor mostrar o preço cheio do que inventar um desconto."""
    try:
        return orcamento_credito.descontos_dos_orcamentos([numero]).get(int(numero))
    except Exception as e:
        print(f"[ORCAMENTO] desconto de {numero}: {e}")
        return None


def _desconto_valor_form(info):
    if not info or info.get("tipo") == "cortesia":
        return ""
    if info.get("tipo") == "valor":
        return _num_br(info["valor"])
    return f"{info['pct']:f}".rstrip("0").rstrip(".").replace(".", ",")


def _num_br(v):
    """1234.5 -> "1.234,50". O campo de valor do item aceita número, não moeda:
    pôr "R$" ali faria a máscara devolver zero na primeira edição."""
    return f"{float(v or 0):,.2f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")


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


def atualizar(cd, dados, itens):
    """Regrava um orçamento que já existe. Devolve (numero, erro).

    Os ITENS são apagados e reinseridos, em vez de comparados um a um. A tabela
    do MV não tem chave nem sequência de linha (só CD_VAL_PROC_ORCAMENTO +
    CD_PRO_FAT, que se repetem legitimamente — duas lentes iguais são duas
    linhas), então não há como identificar "a linha 2" para alterá-la. Trocar o
    conjunto inteiro é a única operação que a tabela suporta sem ambiguidade.

    Tudo numa transação só: um orçamento sem itens, caso o INSERT falhasse
    depois do DELETE, é pior que a edição não ter acontecido.
    """
    if not gravacao_habilitada():
        return None, ("Orçamento validado, mas a gravação no MV está desligada "
                      "(SGC_ORCAMENTO_MV=0). Nada foi alterado.")
    try:
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return None, f"Sem conexão com o MV: {e}"

    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [EMPRESA])
        cur.execute("""
            UPDATE DBAMV.VAL_PROC_ORCAMENTO
               SET CD_PACIENTE = :cd_paciente, NM_PACIENTE = :nm_paciente,
                   NR_TELEFONE = :nr_telefone, EMAIL = :email,
                   CD_CONVENIO = :cd_convenio, TP_ATENDIMENTO = :tp_atendimento,
                   CD_PRESTADOR = :cd_prestador, FORMA_PAGAMENTO = :forma_pagamento,
                   DT_VALIDADE_ORCAMENTO = :dt_validade,
                   DS_ESPECIFICACAO = :ds_especificacao
             WHERE CD_VAL_PROC_ORCAMENTO = :cd
        """, dict(dados, cd=cd))
        if cur.rowcount == 0:
            con.rollback()
            return None, f"Orçamento {cd} não existe mais no MV."

        cur.execute("DELETE FROM DBAMV.ITVAL_PROC_ORCAMENTO "
                    "WHERE CD_VAL_PROC_ORCAMENTO = :cd", {"cd": cd})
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
        return None, f"Falha ao alterar no MV: {str(e).splitlines()[0]}"
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass


def _origem_atual():
    """Origem do orçamento pelo MODO DE TRABALHO em que a pessoa está.

    Quem está em Exames gera orçamento de exame; quem está em Cirurgias, de
    cirurgia. É o mesmo modo que manda no menu (app/utils/modo.py), então não
    há uma segunda verdade para manter."""
    try:
        from app.utils.modo import modo_atual
        return (orcamento_credito.ORIGEM_EXAMES if modo_atual() == "exames"
                else orcamento_credito.ORIGEM_CIRURGIA)
    except Exception:
        return orcamento_credito.ORIGEM_CIRURGIA


def _usuario():
    """Nome de quem está usando. O login guarda o cadastro inteiro em
    session["user"]; sem ler de lá, todo orçamento e crédito saía como
    "Usuário" — não dava para saber quem tinha feito."""
    u = session.get("user")
    if isinstance(u, dict) and (u.get("Nome") or u.get("Login")):
        return str(u.get("Nome") or u.get("Login"))[:100]
    return (session.get("UsuarioNome") or session.get("Nome")
            or session.get("nome_usuario") or session.get("nome") or "Usuário")


def _usuario_id():
    """ID de quem está usando — é por ele que se sabe quem criou o quê."""
    uid = session.get("usuario_id")
    if not uid:
        u = session.get("user")
        uid = u.get("UsuarioID") if isinstance(u, dict) else None
    return int(uid) if str(uid or "").isdigit() else None


def _eh_autor(registro):
    """Só quem criou edita/cancela o orçamento e cancela o crédito."""
    return orcamento_credito.eh_autor(registro, _usuario_id(), _usuario())


# Quem mexe nos orçamentos de todos, além do Administrador (perfil 1):
# WALDIR NASCIMENTO SILVA PEREIRA (990008). SGC_ORCAMENTO_EDITA_TODOS (IDs
# separados por vírgula) acrescenta outros sem mexer no código.
EDITAM_TODOS = {990008}


def _editam_todos():
    extra = os.environ.get("SGC_ORCAMENTO_EDITA_TODOS", "")
    return EDITAM_TODOS | {int(x) for x in re.findall(r"\d+", extra)}


def _eh_admin():
    if session.get("perfil_id") == 1:
        return True
    try:
        return int(_usuario_id() or 0) in _editam_todos()
    except (TypeError, ValueError):
        return False


def _pode_mexer(registro):
    """Editar/cancelar o ORÇAMENTO: quem criou, ou o Administrador (perfil 1).
    O cancelamento de crédito continua só com o autor (_eh_autor)."""
    return _eh_admin() or _eh_autor(registro)


# ---------------------------------------------------------------- contexto comum

def _contexto_form(form, itens=None, erros=None):
    return dict(
        form=form, itens=itens or [], erros=erros, numero=None,
        dt_referencia=datetime.now().strftime("%d/%m/%Y %H:%M"),
        validade_default=(date.today() + timedelta(days=30)).isoformat(),
        convenios=listar_convenios(), prestadores=[],
        convenio_particular=CONVENIO_PARTICULAR,
        formas_pagamento=FORMAS_PAGAMENTO, total_fmt=brl(0),
        formas_a_vista=FORMAS_A_VISTA,
        # Orçamento de guia do Fluxo Particular do Geral: busca de itens só no
        # MV (a tabela de preços da casa é a do Oftalmo) e desconto avulso.
        orcamento_geral=_modo_geral((form or {}).get("cd_solicitacao")),
        tipos_desconto_geral=TIPOS_DESCONTO_GERAL,
        imp_anestesias=orcamento_geral.ANESTESIAS, imp_regimes=orcamento_geral.REGIMES,
        # A busca de itens segue o modo de trabalho: no modo Exames só aparecem
        # exames. A tela avisa — sem isso, procurar um pacote de cirurgia
        # voltava vazio e parecia que o catálogo tinha sumido.
        origem_exames=_origem_atual() == orcamento_credito.ORIGEM_EXAMES)


def _modo_geral(solicitacao_id):
    """A guia é do Fluxo Particular do Geral?"""
    sid = (solicitacao_id or "").strip()
    if not sid:
        return False
    try:
        from app.utils import fluxo_particular
        conn = get_mysql_connection()
        cur = conn.cursor()
        try:
            return fluxo_particular.eh_particular(cur, sid)
        finally:
            cur.close()
            conn.close()
    except Exception as e:
        print(f"[ORCAMENTO] fluxo particular de {sid}: {e}")
        return False


def _prefill_particular(sid):
    """Dados do Fluxo Particular para o orçamento. Devolve (prefill, faltando)."""
    from app.utils import fluxo_particular
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        d = fluxo_particular.ler(cur, sid)
    finally:
        cur.close()
        conn.close()
    if not d:
        return {}, []
    pre = {"nm_paciente": d.get("NomeCompleto") or d.get("PacienteNome") or "",
           "cpf": d.get("CPF") or "", "email": d.get("Email") or "",
           "nr_telefone": d.get("PacienteTelefone") or ""}
    if d.get("PacienteID"):
        pre["cd_paciente"] = str(d["PacienteID"]).lstrip("0")
    if d.get("MedicoCod"):
        pre["cd_prestador"] = d["MedicoCod"]
        pre["prestador_busca"] = f"{d['MedicoCod']} · {d.get('MedicoNome') or ''}".strip(" ·")
    elif d.get("MedicoNome"):
        pre["prestador_busca"] = d["MedicoNome"]
    return pre, fluxo_particular.faltando(d)


def _reexibir(f, erros=None, **extra):
    """Contexto para devolver o formulário como a pessoa o enviou — com os
    itens. Antes, qualquer erro ao salvar voltava a tela sem os itens."""
    tipos, procs = f.getlist("item_tipo[]"), f.getlist("item_pro_fat[]")
    cods, qtds = f.getlist("item_cd_pro_fat[]"), f.getlist("item_qtde[]")
    valores, portes = f.getlist("item_vl_pro_fat[]"), f.getlist("item_vl_porte[]")
    itens = []
    for i, proc in enumerate(procs):
        pega = lambda lst: lst[i] if i < len(lst) else ""
        if not proc.strip() and not pega(valores).strip():
            continue
        qtde = int(pega(qtds)) if pega(qtds).isdigit() else 1
        itens.append({
            "tipo": pega(tipos) or "procedimento", "descricao": proc,
            "cd_pro_fat": pega(cods), "qtde": qtde,
            "vl_pro_fat_fmt": pega(valores), "vl_porte_fmt": pega(portes),
            "subtotal_fmt": brl((moeda(pega(valores)) + moeda(pega(portes))) * qtde),
        })
    ctx = _contexto_form(f, itens=itens, erros=erros)
    edicao = (f.get("cd_orcamento") or "").strip()
    if edicao.isdigit():
        ctx.update(numero=int(edicao), editando=int(edicao))
    ctx.update(extra)
    return ctx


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


def _prefill_da_solicitacao(solicitacao_id):
    """Os mesmos dados de _prefill_do_agendamento, lidos direto da guia.

    É o caminho da Quimio ocular: a sessão é uma guia, sem agendamento no SGC.
    """
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
    except Exception:
        return {}
    try:
        cur.execute("""SELECT PacienteID, PacienteNome, PacienteTelefone,
                              MedicoCod, MedicoNome
                         FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1""",
                    (solicitacao_id,))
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
    if row.get("MedicoCod"):
        prefill["cd_prestador"] = row["MedicoCod"]
        prefill["prestador_busca"] = (str(row["MedicoCod"]) +
                                      (" · " + medico_nome if medico_nome else ""))
    elif medico_nome:
        prefill["prestador_busca"] = medico_nome
    return prefill


def _voltar_seguro(url):
    """Só caminho interno: um `voltar` vindo da URL não pode levar para fora."""
    url = (url or "").strip()
    return url if url.startswith("/") and not url.startswith("//") else ""


@bp.route("/novo")
@login_required
@perfil_required("Orcamentos")
def novo():
    agendamento = request.args.get("agendamento", "")
    solicitacao = (request.args.get("solicitacao") or "").strip()
    form = {"cd_agendamento": agendamento, "cd_solicitacao": solicitacao,
            "voltar": _voltar_seguro(request.args.get("voltar")),
            "cd_convenio": CONVENIO_PARTICULAR, "tp_atendimento": "I"}
    if agendamento:
        form.update(_prefill_do_agendamento(agendamento))
    elif solicitacao and _modo_geral(solicitacao):
        # Fluxo Particular do Geral: orça com o que houver; os dados completos
        # do paciente só são exigidos para liberar (pagamento).
        pre, _faltando = _prefill_particular(solicitacao)
        form.update({k: v for k, v in pre.items() if v})
    elif solicitacao:
        form.update(_prefill_da_solicitacao(solicitacao))
    return render_template("orcamento/novo.html", **_contexto_form(form))


def _pode_editar(numero, conferir_mv=False):
    """(ok, motivo). Guarda o dinheiro: o que virou cobrança não se reescreve.

    Cancelado: o valor dele já não vale; reabrir a edição faria um orçamento
    cancelado mudar de conteúdo sem deixar de estar cancelado.

    Crédito PAGO: o dinheiro já entrou no caixa do MV com aquele total; mexer
    nos itens deixaria o recebimento apontando para um valor que o orçamento
    não diz mais. Crédito AGUARDANDO não trava: ao salvar, se o total mudar, o
    crédito é refeito com o valor novo (ver salvar).
    """
    try:
        if not _pode_mexer(orcamento_credito.orcamento_por_numero(numero)):
            return False, (f"O orçamento {numero} só pode ser alterado por quem o criou "
                           "ou pelo administrador.")
        if orcamento_credito.orcamentos_cancelados([numero]).get(numero):
            return False, (f"O orçamento {numero} está cancelado e não pode ser "
                           "alterado. Faça um novo.")
        if orcamento_credito.orcamentos_finalizados([numero]).get(numero):
            return False, (f"O orçamento {numero} já foi pago e não pode ser alterado.")
        # Pagamento que ainda não tinha chegado (caixa do Max, crédito pago mais
        # antigo que outro aguardando): confere no MV quando for de fato mexer.
        if conferir_mv:
            # adiantamento gerado no caixa e não pago não trava: ao salvar, é cancelado no MV
            bloqueio = orcamento_credito.motivo_pago(numero, aceitar_caixa_aberto=True)
            if bloqueio:
                return False, bloqueio.replace("Estorne o recebimento antes.", "Não pode ser alterado.")
        credito = orcamento_credito.credito_do_orcamento(numero)
        if credito and credito["Status"] == orcamento_credito.PAGO:
            return False, (f"O orçamento {numero} já tem o crédito "
                           f"#{credito['CreditoID']} pago e não pode ser alterado.")
    except Exception as e:
        # Sem conseguir checar, não libera: a regra é de quem pode mexer.
        print(f"[ORCAMENTO] checagem de edição de {numero}: {e}")
        return False, f"Não foi possível verificar o orçamento {numero}. Tente de novo."
    return True, None


@bp.route("/<int:numero>/editar")
@login_required
@perfil_required("Orcamentos")
def editar(numero):
    """Abre um orçamento já gravado no MESMO formulário em que ele nasceu.

    Reaproveitar a tela de criação não é economia de código: é o que garante
    que editar e criar cobrem os mesmos campos. Uma segunda tela de edição
    ficaria para trás no primeiro campo novo — e ninguém perceberia até alguém
    perder o que digitou.
    """
    o = carregar_orcamento(numero)
    if not o:
        flash(f"Orçamento {numero} não encontrado no MV.")
        return redirect(url_for("orcamento.consulta"))

    ok, motivo = _pode_editar(numero, conferir_mv=True)
    if not ok:
        flash(motivo)
        return redirect(url_for("orcamento.consulta"))

    # dd/mm/aaaa vem da impressão; o <input type=date> quer aaaa-mm-dd.
    validade = ""
    if o.get("dt_validade"):
        try:
            validade = datetime.strptime(o["dt_validade"], "%d/%m/%Y").strftime("%Y-%m-%d")
        except ValueError:
            validade = ""

    form = {
        "cd_paciente": o.get("cd_paciente") or "",
        "nm_paciente": o.get("paciente") or "",
        "cpf": o.get("cpf") or "",
        "nr_telefone": o.get("telefone") or "",
        "email": o.get("email") or "",
        "cd_convenio": CONVENIO_PARTICULAR,
        # carregar_orcamento devolve o rótulo da impressão, não o código
        "tp_atendimento": "A" if str(o.get("tp_atendimento", "")).startswith("Ambul") else "I",
        "forma_pagamento": o.get("forma_pagamento") or "",
        "desconto_pct": (f"{(o.get('desconto_info') or {}).get('pct'):f}".rstrip("0").rstrip(".")
                         if (o.get("desconto_info") or {}).get("tipo") == "pct"
                         and not (o.get("desconto_info") or {}).get("avulso") else ""),
        "desconto_tipo": ((o.get("desconto_info") or {}).get("tipo") or ""
                          if (o.get("desconto_info") or {}).get("avulso") else ""),
        "desconto_valor": (_desconto_valor_form(o.get("desconto_info"))
                           if (o.get("desconto_info") or {}).get("avulso") else ""),
        "dt_validade_orcamento": validade,
        "ds_especificacao": o.get("observacao") or "",
        "cd_agendamento": "",
        # A guia de origem: é ela que diz se o orçamento é do Geral particular.
        "cd_solicitacao": (orcamento_credito.orcamento_por_numero(numero) or {}).get("SolicitacaoID") or "",
        "cd_prestador": o.get("cd_prestador") or "",
        "prestador_busca": (f"{o['cd_prestador']} · {o.get('medico') or ''}".strip(" ·")
                            if o.get("cd_prestador") else ""),
    }
    try:
        form.update(orcamento_geral.para_form(numero))
    except Exception as e:
        print(f"[ORCAMENTO] impressão do Geral {numero}: {e}")

    itens = [{
        # O tipo não é gravado no MV — a tabela de itens só tem o código. Ao
        # reabrir, toda linha volta como "procedimento"; trocar o tipo só muda
        # o recorte da BUSCA, e o que já está escolhido continua valendo.
        "tipo": "procedimento",
        "descricao": i["descricao"], "cd_pro_fat": i["cd_pro_fat"],
        "qtde": i["qtde"],
        "vl_pro_fat_fmt": _num_br(i["vl_pro_fat"]),
        "vl_porte_fmt": _num_br(i["vl_porte"]) if i["vl_porte"] else "",
        "subtotal_fmt": brl((i["vl_pro_fat"] + (i["vl_porte"] or 0)) * i["qtde"]),
    } for i in o.get("itens", [])]

    total = sum((i["vl_pro_fat"] + (i["vl_porte"] or 0)) * i["qtde"]
                for i in o.get("itens", []))
    ctx = _contexto_form(form, itens=itens)
    ctx.update(numero=numero, editando=numero, total_fmt=brl(total),
               dt_referencia=o.get("dt_referencia") or ctx["dt_referencia"])
    return render_template("orcamento/novo.html", **ctx)


@bp.route("/salvar", methods=["POST"])
@login_required
@perfil_required("Orcamentos")
def salvar():
    f = request.form
    procs = f.getlist("item_pro_fat[]")
    cods = f.getlist("item_cd_pro_fat[]")
    qtds = f.getlist("item_qtde[]")
    valores = f.getlist("item_vl_pro_fat[]")
    portes = f.getlist("item_vl_porte[]")

    itens, sem_codigo = [], []
    for i, proc in enumerate(procs):
        valor = moeda(valores[i] if i < len(valores) else "")
        porte = moeda(portes[i] if i < len(portes) else "")
        # Linha de honorário: a tela põe o valor na coluna Porte e deixa o valor
        # unitário vazio, e por isso ela sumia em silêncio ao salvar. No MV o
        # honorário é um item comum (valor no VL_PRO_FAT, porte zero).
        if valor <= 0 and porte > 0:
            valor, porte = porte, Decimal("0")
        if not proc.strip() or valor <= 0:
            continue
        codigo = (cods[i] if i < len(cods) and cods[i] else proc.split(" ")[0]).strip()
        # Item digitado sem escolher na lista: a primeira palavra virava o código
        # ("LIPOASPIRAÇÃO", 13 letras) e o MV recusava com ORA-12899 (CD_PRO_FAT
        # tem 8). Código do MV: até 8 caracteres, sem espaço.
        if not codigo or len(codigo) > 8 or not codigo.replace("-", "").replace(".", "").isalnum():
            sem_codigo.append(proc.strip()[:60])
            continue
        itens.append({
            # A tabela de preços guarda 25089; no MV o código é 00025089.
            "cd_pro_fat": codigo.zfill(8) if codigo.isdigit() else codigo,
            "qtde": int(qtds[i] or 1), "vl_pro_fat": valor,
            "vl_porte": porte,
        })

    erros = []
    for sem in sem_codigo:
        erros.append(f"O item «{sem}» não foi escolhido na lista: busque e clique no procedimento "
                     "(ou digite o código do MV) para ele ter o código.")
    if not f.get("nm_paciente", "").strip():
        erros.append("Informe o nome do paciente.")
    if not f.get("cd_convenio"):
        erros.append("Selecione o convênio.")
    if f.get("tp_atendimento") not in ("I", "A"):
        erros.append("Selecione o tipo de atendimento.")
    if not itens:
        erros.append("Inclua ao menos um item com procedimento e valor.")
    # O valor do orçamento é o LÍQUIDO: é o que o paciente paga.
    bruto = sum((Decimal(str(i["vl_pro_fat"])) + Decimal(str(i.get("vl_porte") or 0)))
                * i["qtde"] for i in itens)
    geral = _modo_geral(f.get("cd_solicitacao"))
    anexo_desc = request.files.get("desconto_anexo")
    anexo_desc = anexo_desc if (anexo_desc and anexo_desc.filename) else None
    anexo_anterior = None
    if geral:
        # Geral particular: desconto avulso (%, valor ou cortesia), sempre com
        # o comprovante da liberação.
        desconto, erro_desc = ler_desconto_geral(f.get("desconto_tipo"), f.get("desconto_valor"), bruto)
        edicao_num = (f.get("cd_orcamento") or "").strip()
        if desconto and edicao_num.isdigit():
            anexo_anterior = (orcamento_credito.info_desconto(
                orcamento_credito.orcamento_por_numero(int(edicao_num))) or {}).get("anexo")
        if desconto and not anexo_desc and not anexo_anterior:
            erro_desc = erro_desc or ("Anexe o documento ou o print que comprova a liberação do desconto.")
        if anexo_desc and os.path.splitext(anexo_desc.filename)[1].lower() not in EXT_COMPROVANTE:
            erro_desc = erro_desc or "O comprovante do desconto deve ser PDF ou imagem (PNG, JPG)."
    else:
        desconto, erro_desc = ler_desconto(f.get("desconto_pct"), f.get("forma_pagamento"))
    if erro_desc:
        erros.append(erro_desc)

    if erros:
        return render_template("orcamento/novo.html", **_reexibir(f, erros=erros)), 400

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
        # Geral particular: sem forma combinada (a folha traz à vista e cartão).
        "forma_pagamento": None if geral else (f.get("forma_pagamento") or None),
        "dt_validade": datetime.strptime(validade, "%Y-%m-%d").date() if validade else None,
        "ds_especificacao": None,   # montada abaixo, com a linha do desconto
    }

    # Edição: o formulário é o mesmo, e o que diz qual dos dois caminhos seguir
    # é o número vir no corpo. Sem ele, é orçamento novo.
    edicao = (f.get("cd_orcamento") or "").strip()

    # Orçamento NOVO para quem já tem outro em aberto (não pago, não cancelado,
    # na validade): pergunta antes. A tela já pergunta ao clicar em salvar; isto
    # é a mesma trava do lado do servidor, caso o aviso da tela não tenha rodado.
    if not edicao.isdigit() and "1" not in f.getlist("confirmar_pendente"):
        try:
            pend = pendentes_do_paciente(dados["cd_paciente"], dados["nm_paciente"])
        except Exception as e:
            print(f"[ORCAMENTO] pendentes ao salvar: {str(e).splitlines()[0]}")
            pend = []
        if pend:
            return render_template("orcamento/novo.html", **_reexibir(f, pendentes=pend)), 200

    total_novo = aplicar_info(bruto, desconto)[1]
    dados["ds_especificacao"] = obs_com_desconto(f.get("ds_especificacao"), desconto, bruto)
    credito_antigo = None
    if edicao.isdigit():
        ok, motivo = _pode_editar(int(edicao), conferir_mv=True)
        if not ok:
            flash(motivo)
            return redirect(url_for("orcamento.consulta"))
        # Crédito antigo (gerado pelo SGI, antes do pagamento pelo nº do
        # orçamento) aguardando com outro valor: cancela ANTES de mexer no MV.
        # Não se gera outro: o paciente paga na tesouraria citando o número.
        credito_antigo = orcamento_credito.credito_do_orcamento(int(edicao))
        if credito_antigo and (credito_antigo.get("CriadoPor") == orcamento_credito.PELA_TESOURARIA
                               or abs(float(credito_antigo["Valor"]) - float(total_novo)) < 0.005):
            credito_antigo = None
        if credito_antigo:
            ok, erro_cred = orcamento_credito.cancelar_credito(
                credito_antigo["CreditoID"], usuario=_usuario(),
                motivo=f"Orçamento {edicao} alterado: valor refeito")
            if not ok:
                flash(f"O orçamento não foi alterado: o crédito #{credito_antigo['CreditoID']} "
                      f"não pôde ser cancelado ({erro_cred}).")
                return redirect(url_for("orcamento.consulta"))
        # Adiantamento (conta a receber) que o caixa gerou e o paciente não pagou:
        # cancela no MV antes de mexer no orçamento; o caixa gera outro ao receber.
        canc_caixa, erro_caixa = orcamento_credito.cancelar_adiantamentos_abertos(
            int(edicao), usuario=_usuario(), usuario_id=_usuario_id(),
            motivo=f"Orcamento {edicao} alterado no SGI")
        if erro_caixa:
            flash(f"O orçamento não foi alterado: {erro_caixa}")
            return redirect(url_for("orcamento.consulta"))
        numero, erro = atualizar(int(edicao), dados, itens)
        if canc_caixa and not erro:
            flash(f"Adiantamento {', '.join(map(str, canc_caixa))} gerado no caixa e não pago foi cancelado no MV. "
                  f"Ao receber, o caixa gera um novo com o valor atualizado.")
        if credito_antigo and not erro:
            flash(f"Crédito #{credito_antigo['CreditoID']} cancelado (valor mudou). O paciente paga na "
                  f"tesouraria informando o orçamento {edicao}.")
    else:
        numero, erro = gravar(dados, itens)
    if erro:
        ctx = _reexibir(f, erros=[erro])
        flash(erro)
        return render_template("orcamento/novo.html", **ctx), 200

    # O MV guarda o orçamento, mas não de qual agendamento do SGC ele saiu: o
    # cabeçalho só tem CD_PACIENTE, e o paciente tem vários de cada. Sem este
    # registro, o card da agenda não tem como mostrar "orçamento nº X".
    total = total_novo
    # REPLACE: o total registrado acompanha a edição. O agendamento de origem,
    # quando a edição não o traz no formulário, é relido do registro — senão
    # editar um orçamento o desligaria do card da agenda de onde ele saiu.
    agendamento = f.get("cd_agendamento") or ""
    solicitacao = (f.get("cd_solicitacao") or "").strip()
    if edicao.isdigit():
        anterior = orcamento_credito.orcamento_por_numero(numero) or {}
        if not agendamento.isdigit():
            agendamento = str(anterior.get("AgendamentoID") or "")
        # A guia de origem (Quimio ocular) segue o mesmo raciocínio.
        solicitacao = solicitacao or (anterior.get("SolicitacaoID") or "")
    if desconto and geral:
        # Comprovante da liberação: vai para os anexos da guia; o orçamento
        # guarda qual é. Sem arquivo novo na edição, vale o que já estava.
        desconto["anexo"] = anexo_anterior
        if anexo_desc:
            try:
                from app.utils import fluxo_particular
                desconto["anexo"] = fluxo_particular.anexar_comprovante(
                    solicitacao, anexo_desc, numero, _usuario_id(), _usuario())
            except Exception as e:
                print(f"[ORCAMENTO] comprovante do desconto {numero}: {e}")
                flash(f"Atenção: o comprovante do desconto não foi anexado ({e}). Anexe-o na guia.")
    orcamento_credito.registrar_orcamento(
        numero, total,
        agendamento_id=int(agendamento) if agendamento.isdigit() else None,
        solicitacao_id=solicitacao or None,
        paciente_id=dados["cd_paciente"], paciente_nome=dados["nm_paciente"],
        usuario=_usuario(), origem=_origem_atual(), usuario_id=_usuario_id(),
        # O desconto à vista do Oftalmo chega como o % (Decimal); o registro
        # espera o dict — sem converter, o registro falhava e ficava sem desconto.
        desconto=_como_info(desconto), bruto=bruto)
    if desconto and (orcamento_credito.orcamento_por_numero(numero) or {}).get("DescontoStatus") == orcamento_credito.DESCONTO_PENDENTE:
        flash(f"Orçamento {numero}: o desconto foi para aprovação. Até ser aprovado, o caixa cobra o valor sem desconto.")
    if geral:
        try:
            orcamento_geral.salvar(numero, f, usuario=_usuario())
        except Exception as e:
            print(f"[ORCAMENTO] impressão do Geral {numero}: {e}")
            flash(f"Atenção: anestesia/regime da impressão não foram gravados ({e}).")
    # Fluxo Particular do Geral: orçamento criado leva a guia para Aguardando
    # pagamento (ou Liberado, se for cortesia).
    if solicitacao and geral:
        try:
            from app.utils import fluxo_particular
            fluxo_particular.sincronizar(solicitacao, ligar_pagamentos=False)
        except Exception as e:
            print(f"[ORCAMENTO] fluxo particular {solicitacao}: {e}")

    flash("Orçamento %s %s." % (numero, "alterado" if edicao.isdigit() else "salvo"))
    if f.get("acao") == "pdf":
        return redirect(url_for("orcamento.impressao", numero=numero, imprimir=1))
    return redirect(url_for("orcamento.impressao", numero=numero))


@bp.route("/<numero>/impressao")
@login_required
@perfil_required("Orcamentos")
def impressao(numero):
    o = carregar_orcamento(numero)
    if not o:
        flash("Orçamento não encontrado.")
        return redirect(url_for("orcamento.novo"))

    soma_proc = sum(Decimal(str(i["vl_pro_fat"])) * i["qtde"] for i in o["itens"])
    # O porte é por unidade: multiplica pela quantidade, como o valor.
    soma_porte = sum(Decimal(str(i.get("vl_porte") or 0)) * i["qtde"] for i in o["itens"])
    bruto = soma_proc + soma_porte
    info = o.get("desconto_info")
    # Desconto aguardando aprovação (ou recusado) não sai na folha: vale o
    # valor sem desconto; a barra da tela avisa.
    if info and not info.get("aprovado"):
        o["desconto_situacao"] = info.get("status")
        o["desconto_proposto"] = rotulo_desconto(info)
        info = None
    desconto, total = aplicar_info(bruto, info)
    for i in o["itens"]:
        i["vl_pro_fat_fmt"] = brl(i["vl_pro_fat"])
        i["vl_porte_fmt"] = brl(i["vl_porte"]) if i.get("vl_porte") else None
        i["subtotal_fmt"] = brl((Decimal(str(i["vl_pro_fat"]))
                                 + Decimal(str(i.get("vl_porte") or 0))) * i["qtde"])
    o.update({"soma_proc_fmt": brl(soma_proc), "soma_porte_fmt": brl(soma_porte),
              "bruto_fmt": brl(bruto), "total_fmt": brl(total),
              "desconto": desconto if info else None, "desconto_fmt": brl(desconto),
              "desconto_rotulo": ("Cortesia" if (info or {}).get("tipo") == "cortesia" else
                                  (f"Desconto concedido ({rotulo_desconto(info)})" if (info or {}).get("avulso")
                                   else f"Desconto concedido ({rotulo_desconto(info)} · pagamento à vista)"))
                                 if info else None})
    try:
        _reg = orcamento_credito.orcamento_por_numero(numero) or {}
    except Exception:
        _reg = {}
    criado_por = _reg.get("CriadoPor") or ""
    # Voltar: para a Agenda só quando o orçamento nasceu de um atendimento;
    # no resto (Exames, Quimio, consulta) volta para a Consulta de orçamentos.
    voltar_url = url_for("agenda.agenda") if _reg.get("AgendamentoID") else url_for("orcamento.consulta")
    if criado_por == "Usuário":
        criado_por = ""        # registro antigo, de antes de gravar o nome
    try:
        pode_editar = _pode_editar(int(numero))[0]
    except (TypeError, ValueError):
        pode_editar = False
    sid_reg = _reg.get("SolicitacaoID") or ""
    if sid_reg and _modo_geral(sid_reg):
        return render_template("orcamento/impressao_geral.html", o=o, numero=numero,
                               voltar_url=voltar_url, pode_editar=pode_editar, criado_por=criado_por,
                               **_contexto_impressao_geral(o, numero, sid_reg, total))
    return render_template("orcamento/impressao.html", o=o, imprimir=request.args.get("imprimir"),
                           criado_por=criado_por, voltar_url=voltar_url,
                           pode_editar=pode_editar, numero=numero,
                           empresa={"nome": "Max Day", "empresa": 1,
                                    "cnpj": "02.434.658/0001-37"})


MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
         "setembro", "outubro", "novembro", "dezembro"]


def _contexto_impressao_geral(o, numero, sid, total):
    """A folha do Geral particular: procedimento, anestesia, o que está e o que
    não está incluso, à vista × cartão e as condições (modelo da Central)."""
    from app.utils import fluxo_particular
    try:
        imp = orcamento_geral.ler(numero)
    except Exception as e:
        print(f"[ORCAMENTO] impressão do Geral {numero}: {e}")
        imp = {}
    guia = {}
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        try:
            guia = fluxo_particular.ler(cur, sid) or {}
        finally:
            cur.close()
            conn.close()
    except Exception as e:
        print(f"[ORCAMENTO] guia {sid} na impressão: {e}")
    itens = [i["descricao"] for i in o["itens"]]
    horas = int(imp.get("HorasSala") or orcamento_geral.HORAS_SALA_PADRAO)
    regime = imp.get("Regime") or "DAY_CLINIC"
    inclusos = [orcamento_geral.REGIME_TEXTO.get(regime, orcamento_geral.REGIME_TEXTO["DAY_CLINIC"]),
                "2 refeições inclusas (almoço, lanche ou jantar)",
                "Descartáveis, gasoterapia e medicamentos",
                f"Sala de cirurgia por até {horas} hora{'s' if horas > 1 else ''}, equipada com monitor, "
                "aspirador, bisturi elétrico e oxímetro",
                "Sala de recuperação pós-anestésica"]
    extras = [x.strip() for x in (imp.get("Inclusos") or "").split(",") if x.strip()]
    cpf = o.get("cpf") or fluxo_particular.so_digitos(guia.get("CPF") or "")
    if cpf and len(cpf) == 11 and cpf.isdigit():
        cpf = f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"
    try:
        emissao = datetime.strptime(o["dt_referencia"], "%d/%m/%Y")
    except (KeyError, ValueError):
        emissao = datetime.now()
    return {
        "g": {
            "procedimento": imp.get("Procedimento") or " + ".join(itens),
            "itens": itens if (imp.get("Procedimento") or len(itens) > 1) else [],
            "anestesia": imp.get("Anestesia") or "",
            "cirurgiao": o.get("medico") or guia.get("MedicoNome") or "",
            "inclusos": inclusos, "extras": extras,
            "cpf": cpf or "",
            "nome": (guia.get("NomeCompleto") or o.get("paciente") or "").strip(),
            "extenso": orcamento_geral.por_extenso(total),
            "entrada": brl(Decimal(str(total)) * fluxo_particular.ENTRADA_PCT / 100),
            "restante": brl(Decimal(str(total)) - Decimal(str(total)) * fluxo_particular.ENTRADA_PCT / 100),
            "entrada_pct": fluxo_particular.ENTRADA_PCT,
            "cartao": [(r, brl(p), brl(t)) for r, p, t in orcamento_geral.parcelas_cartao(total)],
            "hora_excedente": brl(orcamento_geral.VALOR_HORA_EXCEDENTE),
            "hora_excedente_extenso": orcamento_geral.por_extenso(orcamento_geral.VALOR_HORA_EXCEDENTE).lower(),
            "refeicao": brl(orcamento_geral.REFEICAO_OPCIONAL),
            "cancelamento_pct": orcamento_geral.TAXA_CANCELAMENTO_PCT,
            "data_extenso": f"{emissao.day:02d} de {MESES[emissao.month - 1]} de {emissao.year}",
        },
        "empresa": orcamento_geral.EMPRESA,
    }


def _liquido(linha, registros):
    """Total que vale: com o desconto só depois de aprovado."""
    info = orcamento_credito.info_desconto(registros.get(linha["NUMERO"]))
    return aplicar_info(linha["TOTAL"] or 0, info if info and info.get("aprovado") else None)[1]


def _situacao_desconto(reg):
    info = orcamento_credito.info_desconto(reg)
    return (info or {}).get("status") if info else None


def pendentes_do_paciente(cd_paciente, nome):
    """Orçamentos do paciente ainda em aberto: não cancelados, não pagos e
    dentro da validade. Procura no MV (pega também o feito pela tela do MV),
    pelo código do paciente ou pelo nome exato."""
    nome = " ".join((nome or "").split()).upper()
    cd = int(cd_paciente) if str(cd_paciente or "").isdigit() else None
    if not cd and not nome:
        return []
    onde, binds = [], {}
    if cd:
        onde.append("o.CD_PACIENTE = :cd"); binds["cd"] = cd
    if nome:
        onde.append("UPPER(TRIM(o.NM_PACIENTE)) = :nome"); binds["nome"] = nome
    linhas = _fetch_mv(f"""
        SELECT o.CD_VAL_PROC_ORCAMENTO NUMERO, o.DT_REFERENCIA DATA,
               o.DT_VALIDADE_ORCAMENTO VALIDADE, o.FORMA_PAGAMENTO FORMA,
               (SELECT NVL(SUM(i.VL_PRO_FAT * NVL(i.QTDE,1) + NVL(i.VL_PORTE,0)), 0)
                  FROM DBAMV.ITVAL_PROC_ORCAMENTO i
                 WHERE i.CD_VAL_PROC_ORCAMENTO = o.CD_VAL_PROC_ORCAMENTO) TOTAL
          FROM DBAMV.VAL_PROC_ORCAMENTO o
         WHERE ({' OR '.join(onde)})
           AND o.DT_REFERENCIA >= SYSDATE - 180
           AND NVL(o.DT_VALIDADE_ORCAMENTO, o.DT_REFERENCIA + 30) >= TRUNC(SYSDATE)
         ORDER BY o.CD_VAL_PROC_ORCAMENTO DESC""", binds)
    if not linhas:
        return []
    # Pagamento feito na tesouraria com o nº do orçamento: liga antes de decidir.
    try:
        orcamento_credito.vincular_pagamentos_mv()
        orcamento_credito.sincronizar_status()
    except Exception as e:
        print(f"[ORCAMENTO] pagamentos do MV (pendentes): {e}")
    numeros = [r["NUMERO"] for r in linhas]
    cancelados = orcamento_credito.orcamentos_cancelados(numeros)
    finalizados = orcamento_credito.orcamentos_finalizados(numeros)
    creditos = orcamento_credito.creditos_por_orcamento(numeros)
    registros = orcamento_credito.registros_dos_orcamentos(numeros)
    saida = []
    for r in linhas:
        n = r["NUMERO"]
        if cancelados.get(n) or finalizados.get(n) \
                or (creditos.get(n) or {}).get("Status") == orcamento_credito.PAGO:
            continue
        reg = registros.get(n) or {}
        saida.append({
            "numero": n,
            "data": r["DATA"].strftime("%d/%m/%Y") if r["DATA"] else "",
            "validade": r["VALIDADE"].strftime("%d/%m/%Y") if r["VALIDADE"] else "",
            "forma": r["FORMA"] or "",
            "total_fmt": brl(_liquido(r, registros)),
            "criado_por": "" if reg.get("CriadoPor") == "Usuário" else (reg.get("CriadoPor") or ""),
            "url_editar": (url_for("orcamento.editar", numero=n) if _pode_mexer(reg or None) else ""),
            "url_ver": url_for("orcamento.impressao", numero=n),
        })
    return saida


@bp.route("/pendentes")
@login_required
@perfil_required("Orcamentos")
def pendentes():
    """Para a tela avisar, antes de salvar um orçamento NOVO, que o paciente
    já tem outro em aberto."""
    try:
        lista = pendentes_do_paciente(request.args.get("cd_paciente"), request.args.get("nome"))
    except Exception as e:
        print(f"[ORCAMENTO] pendentes: {str(e).splitlines()[0]}")
        return jsonify({"orcamentos": [], "erro": "indisponível"})
    return jsonify({"orcamentos": lista})


@bp.route("/consulta")
@login_required
@perfil_required("Orcamentos")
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

    # Pagamentos feitos na tesouraria com o nº do orçamento (e baixas de
    # créditos antigos): ligados antes de listar, para a situação já vir certa.
    try:
        orcamento_credito.vincular_pagamentos_mv()
        orcamento_credito.sincronizar_status()
    except Exception as e:
        print(f"[ORCAMENTO] pagamentos do MV: {e}")
    numeros = [r["NUMERO"] for r in linhas]
    try:
        creditos = orcamento_credito.creditos_por_orcamento(numeros)
        cancelados = orcamento_credito.orcamentos_cancelados(numeros)
        finalizados = orcamento_credito.orcamentos_finalizados(numeros)
        origens = orcamento_credito.origens_dos_orcamentos(numeros)
        registros = orcamento_credito.registros_dos_orcamentos(numeros)
        pagos = orcamento_credito.pagos_dos_orcamentos(numeros)
    except Exception as e:
        print(f"[ORCAMENTO] créditos da consulta: {e}")
        creditos, cancelados, origens, registros = {}, {}, {}, {}
        finalizados, pagos = {}, {}

    # Cada modo vê os seus. Orçamento antigo, sem origem registrada (feito pela
    # tela do MV ou antes desta separação), aparece nos dois: escondê-lo seria
    # fazer sumir o que já existia.
    origem = _origem_atual()
    linhas = [r for r in linhas
              if origens.get(r["NUMERO"], origem) == origem]

    itens = [{
        "numero": r["NUMERO"],
        "paciente": r["PACIENTE"] or "—",
        "cd_paciente": r["CD_PACIENTE"],
        "telefone": r["TELEFONE"] or "",
        "data": r["DATA"].strftime("%d/%m/%Y") if r["DATA"] else "",
        "validade": r["VALIDADE"].strftime("%d/%m/%Y") if r["VALIDADE"] else "",
        "tipo": "Cirúrgico" if r["TP"] == "I" else "Ambulatorial",
        "criado_por": ("" if (registros.get(r["NUMERO"]) or {}).get("CriadoPor") == "Usuário"
                       else (registros.get(r["NUMERO"]) or {}).get("CriadoPor") or ""),
        # Editar e cancelar só para quem criou o orçamento.
        "meu": _pode_mexer(registros.get(r["NUMERO"])),
        "forma": r["FORMA"] or "",
        "itens": int(r["ITENS"] or 0),
        # Total líquido: com o desconto à vista, quando houver (o MV guarda
        # só os itens com o preço cheio).
        "total_fmt": brl(_liquido(r, registros)),
        "total": float(_liquido(r, registros)),
        "desconto_pct_fmt": rotulo_desconto(orcamento_credito.info_desconto(registros.get(r["NUMERO"]))),
        "desconto_situacao": _situacao_desconto(registros.get(r["NUMERO"])),
        # Dias até vencer (negativo = vencido). Só o ativo usa.
        "vence_em": ((r["VALIDADE"].date() if hasattr(r["VALIDADE"], "date") else r["VALIDADE"]) - date.today()).days
                    if r["VALIDADE"] else None,
        "credito": creditos.get(r["NUMERO"]),
        "credito_valor_fmt": brl((creditos.get(r["NUMERO"]) or {}).get("Valor") or 0),
        "cancelado": cancelados.get(r["NUMERO"]),
        # Pago: o orçamento local finalizado, ou — orçamento feito na tela do MV,
        # sem registro aqui — o pagamento ligado a ele.
        "finalizado": finalizados.get(r["NUMERO"]) or (
            {"FinalizadoEm": creditos[r["NUMERO"]].get("PagoEm"),
             "FinalizadoPor": creditos[r["NUMERO"]].get("PagoPor")}
            if (creditos.get(r["NUMERO"]) or {}).get("Status") == orcamento_credito.PAGO
               and pagos.get(r["NUMERO"], 0) >= float(_liquido(r, registros)) - 0.01 else None),
        # Pago em parte (entrada de 30%, sinal): quanto entrou e quanto falta.
        "pago": pagos.get(r["NUMERO"], 0),
        "pago_fmt": brl(pagos.get(r["NUMERO"], 0)),
        "falta_fmt": brl(max(0, float(_liquido(r, registros)) - pagos.get(r["NUMERO"], 0))),
        "pago_pct": (round(pagos.get(r["NUMERO"], 0) * 100 / float(_liquido(r, registros)))
                     if float(_liquido(r, registros)) > 0 else 0),
        "solicitacao": (registros.get(r["NUMERO"]) or {}).get("SolicitacaoVinc") or "",
    } for r in linhas]

    # Lateralidade de cada solicitação (pode variar por procedimento: OD / OE).
    lados = _lateralidades([i["solicitacao"] for i in itens])
    for i in itens:
        i["lateralidade"] = lados.get(i["solicitacao"], "")

    # Orientador do orçamento: o do agendamento de onde ele saiu; senão o
    # orientador responsável pela solicitação; senão o de quem o criou.
    ori = _orientadores_dos_orcamentos(registros)
    for i in itens:
        i["orientador_id"], i["orientador"] = ori.get(i["numero"], (None, ""))
    # Situação do orçamento: ativo, finalizado (crédito pago) ou cancelado.
    situacao = (request.args.get("situacao") or "").strip().lower()
    if situacao == "cancelado":
        itens = [i for i in itens if i["cancelado"]]
    elif situacao == "finalizado":
        itens = [i for i in itens if i["finalizado"] and not i["cancelado"]]
    elif situacao == "ativo":
        itens = [i for i in itens if not i["finalizado"] and not i["cancelado"]]
    elif situacao == "parcial":
        itens = [i for i in itens if i["pago"] > 0.009 and not i["finalizado"] and not i["cancelado"]]

    # Vários orientadores de uma vez; "0" = sem orientador.
    orientador = [v.strip() for v in request.args.getlist("orientador") if v.strip().isdigit()]
    if orientador:
        itens = [i for i in itens
                 if (str(i["orientador_id"]) in orientador if i["orientador_id"] else "0" in orientador)]

    # Números que decidem o dia, sobre o recorte atual (antes do "foco"): o
    # dinheiro em aberto, o que está solto (sem solicitação), o que vence logo
    # e o crédito que ainda não foi pago.
    def _ativo(i):
        return not i["cancelado"] and not i["finalizado"]
    for i in itens:
        i["ativo"] = _ativo(i)
        nomes = lambda t: " ".join((t or "").split()[:2]).title()
        i["criado_curto"], i["orientador_curto"] = nomes(i["criado_por"]), nomes(i["orientador"])
        # Mesma pessoa: compara nome e sobrenome ("WALDIR NASCIMENTO" e
        # "WALDIR NASCIMENTO SILVA PEREIRA" são o mesmo orientador).
        i["mesma_pessoa"] = bool(i["criado_por"]) and i["criado_curto"].upper() == i["orientador_curto"].upper()
    focos = {
        "sem_solicitacao": lambda i: i["ativo"] and not i["solicitacao"],
        "vencendo": lambda i: i["ativo"] and i["vence_em"] is not None and 0 <= i["vence_em"] <= 7,
        "vencido": lambda i: i["ativo"] and i["vence_em"] is not None and i["vence_em"] < 0,
        "credito_aguardando": lambda i: i["ativo"] and i["credito"] and i["credito"].get("Status") != "Pago",
        "sem_credito": lambda i: i["ativo"] and not i["credito"],
        "parcial": lambda i: i["ativo"] and i["pago"] > 0.009,
    }
    indicadores = {k: sum(1 for i in itens if f(i)) for k, f in focos.items()}
    indicadores["valor_ativo_fmt"] = brl(sum(i["total"] for i in itens if i["ativo"]))
    indicadores["ativos"] = sum(1 for i in itens if i["ativo"])
    foco = (request.args.get("foco") or "").strip()
    if foco in focos:
        itens = [i for i in itens if focos[foco](i)]

    return render_template("orcamento/consulta.html", orcamentos=itens,
                           filtros={"q": q, "de": de, "ate": ate, "paciente": paciente,
                                    "orientador": orientador, "situacao": situacao, "foco": foco},
                           indicadores=indicadores,
                           orientadores=_lista_orientadores(),
                           total=len(itens), origem=origem)


def _lista_orientadores():
    try:
        from app.utils import orientador as _o
        conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
        try:
            return _o.listar(cur)
        finally:
            cur.close(); conn.close()
    except Exception as e:
        print(f"[ORCAMENTO] orientadores: {e}")
        return []


def _orientadores_dos_orcamentos(registros):
    """{NumeroMV: (OrientadorID, OrientadorNome)}: o do agendamento de origem; senão o
    responsável pela solicitação (solicitacao_vinculos); senão o do usuário que criou
    (usuarios.OrientadorID)."""
    if not registros:
        return {}
    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT OrientadorID, OrientadorNome FROM orientadores")
        nomes = {r["OrientadorID"]: r["OrientadorNome"] for r in cur.fetchall()}
        ags = [r.get("AgendamentoID") for r in registros.values() if r.get("AgendamentoID")]
        por_ag, por_sol, por_usu = {}, {}, {}
        if ags:
            cur.execute(f"SELECT AgendamentoID, OrientadorID FROM agendamentos WHERE AgendamentoID IN ({','.join(['%s'] * len(ags))})", ags)
            por_ag = {r["AgendamentoID"]: r["OrientadorID"] for r in cur.fetchall() if r["OrientadorID"]}
        sols = [r.get("SolicitacaoVinc") for r in registros.values() if r.get("SolicitacaoVinc")]
        if sols:
            cur.execute(f"""SELECT SolicitacaoID, OrientadorID FROM solicitacao_vinculos
                             WHERE Tipo = 'orientador' AND Ativo = 1
                               AND SolicitacaoID IN ({','.join(['%s'] * len(sols))})""", sols)
            por_sol = {r["SolicitacaoID"]: r["OrientadorID"] for r in cur.fetchall()}
        usus = [r.get("CriadoPorID") for r in registros.values() if r.get("CriadoPorID")]
        if usus:
            # Vínculo "Representa no sistema › Orientador" (Configurações › Usuários).
            cur.execute(f"SELECT UsuarioID, OrientadorID FROM usuarios WHERE OrientadorID IS NOT NULL AND UsuarioID IN ({','.join(['%s'] * len(usus))})", usus)
            por_usu = {r["UsuarioID"]: r["OrientadorID"] for r in cur.fetchall()}
        out = {}
        for num, r in registros.items():
            oid = (por_ag.get(r.get("AgendamentoID")) or por_sol.get(r.get("SolicitacaoVinc"))
                   or por_usu.get(r.get("CriadoPorID")))
            out[num] = (oid, nomes.get(oid, "")) if oid else (None, "")
        return out
    except Exception as e:
        print(f"[ORCAMENTO] orientador dos orçamentos: {e}")
        return {}
    finally:
        cur.close(); conn.close()


def _lateralidades(sids):
    """{SolicitacaoID: 'OD' | 'OE' | 'OD / OE'} das solicitações da página."""
    sids = sorted({x for x in sids if x})
    if not sids:
        return {}
    try:
        conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
        try:
            cur.execute(f"""SELECT SolicitacaoID,
                                   GROUP_CONCAT(DISTINCT Lateralidade ORDER BY Lateralidade SEPARATOR ' / ') L
                              FROM solicitacoes WHERE SolicitacaoID IN ({",".join(["%s"] * len(sids))})
                             GROUP BY SolicitacaoID""", sids)
            return {r["SolicitacaoID"]: r["L"] or "" for r in cur.fetchall()}
        finally:
            cur.close(); conn.close()
    except Exception as e:
        print(f"[ORCAMENTO] lateralidades: {e}")
        return {}


@bp.route("/solicitacao/<solicitacao_id>/card")
@login_required
@perfil_required("Orcamentos")
def solicitacao_card(solicitacao_id):
    """Card da solicitação para o modal da consulta de orçamentos.

    Rota própria (e não a gaveta do Histórico) porque quem trabalha com
    orçamentos nem sempre tem o módulo Histórico."""
    from app.utils import orcamento_credito
    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""SELECT SolicitacaoID, PacienteNome, PacienteID, PacienteTelefone, MedicoNome,
                              ConvenioNome, EmpresaNome, DataSolicitacao, ProcedimentoID, ProcedimentoNome,
                              Lateralidade
                         FROM solicitacoes WHERE SolicitacaoID = %s""", (solicitacao_id,))
        linhas = cur.fetchall()
        if not linhas:
            return jsonify({"erro": "Solicitação não encontrada."}), 404
        cur.execute("""SELECT st.StatusNome, h.DataRegistro
                         FROM autorizacaostatushistorico h
                         LEFT JOIN statusautorizacao st ON st.StatusID = h.StatusID
                        WHERE h.SolicitacaoID = %s ORDER BY h.Posicao DESC, h.DataRegistro DESC LIMIT 1""",
                    (solicitacao_id,))
        etapa = cur.fetchone() or {}
        cur.execute("""SELECT DataAgendamento, StatusAgendamento FROM agendamentos
                        WHERE SolicitacaoID = %s ORDER BY DataAgendamento DESC LIMIT 1""", (solicitacao_id,))
        ag = cur.fetchone() or {}
    finally:
        cur.close(); conn.close()
    s0 = linhas[0]
    orcs = orcamento_credito.orcamentos_das_solicitacoes([solicitacao_id]).get(solicitacao_id, [])
    return jsonify({
        "id": s0["SolicitacaoID"], "paciente": s0["PacienteNome"] or "", "prontuario": s0["PacienteID"] or "",
        "telefone": s0["PacienteTelefone"] or "", "medico": s0["MedicoNome"] or "",
        "convenio": s0["ConvenioNome"] or "", "empresa": s0["EmpresaNome"] or "",
        "data": s0["DataSolicitacao"].strftime("%d/%m/%Y") if s0["DataSolicitacao"] else "",
        "procedimentos": [{"nome": l["ProcedimentoNome"] or "", "cod": l["ProcedimentoID"] or "",
                           "lado": l["Lateralidade"] or ""} for l in linhas],
        "etapa": etapa.get("StatusNome") or "",
        "etapa_desde": etapa["DataRegistro"].strftime("%d/%m/%Y %H:%M") if etapa.get("DataRegistro") else "",
        "agendamento": (ag["DataAgendamento"].strftime("%d/%m/%Y") + (f" · {ag['StatusAgendamento']}"
                        if ag.get("StatusAgendamento") else "")) if ag.get("DataAgendamento") else "",
        "orcamentos": [{"numero": o["NumeroMV"], "valor": brl(o["ValorTotal"]), "status": o.get("Status") or "Ativo"}
                       for o in orcs],
    })


@bp.route("/paciente")
@login_required
@perfil_required("Orcamentos", "Solicitacao", "Exames")
def paciente():
    cpf = "".join(c for c in request.args.get("cpf", "") if c.isdigit())
    if len(cpf) != 11:
        return jsonify({})
    return jsonify(buscar_paciente_por_cpf(cpf) or {})


@bp.route("/preco")
@login_required
@perfil_required("Orcamentos", "Solicitacao", "Exames")
def preco():
    return jsonify(preco_convenio(request.args.get("pro_fat"), request.args.get("convenio")) or {})


@bp.route("/procedimento")
@login_required
@perfil_required("Orcamentos", "Solicitacao", "Exames")
def procedimento():
    """Autocomplete de procedimento/OPME para os itens.

    Com ?convenio=<cod>, traz só os procedimentos que têm valor naquele convênio
    e já devolve o valor (para preencher o item na hora)."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"itens": [], "truncado": False, "limite": LIMITE_BUSCA})
    convenio = request.args.get("convenio")
    tipo = (request.args.get("tipo") or "procedimento").strip().lower()

    # Pede UM a mais do que vai mostrar: se voltar, é porque há mais catálogo
    # do que cabe na lista, e a tela avisa. Sem isso a busca mentia por
    # omissão — "LENTE" tem 60 resultados e a lista mostrava 20 sem dizer.
    # Quem procurava a segunda lente concluía que ela não existe no sistema.
    pedidos = LIMITE_BUSCA + 1

    # Segundo campo da linha ("Buscar no MV"): o catálogo inteiro do MV, para o
    # que ainda não entrou nas tabelas de preço do SGA (pacote recém-cadastrado,
    # como PCT TRABECULECTOMIA / GONIOTOMIA). Traz também o que não tem preço
    # no convênio — aí o valor é digitado à mão.
    # Geral particular (?geral=1): nada da tabela de preços da casa, que é a
    # do Oftalmo — as duas buscas da linha vão ao catálogo do MV.
    geral = request.args.get("geral") == "1"
    if (request.args.get("fonte") or "").strip().lower() == "mv" or (geral and tipo != "opme"):
        itens = []
        try:
            for p in mv_lookups.buscar_procedimento_orcamento(
                    q, convenio or CONVENIO_PARTICULAR, limite=pedidos, tipo=tipo,
                    so_exames=_origem_atual() == orcamento_credito.ORIGEM_EXAMES,
                    so_com_valor=False):
                avisos = []
                if p.get("Valor") is None:
                    avisos.append("sem preço no convênio")
                if p.get("OutroTipo"):
                    avisos.append({"pacote": "é pacote (PCT)", "procedimento": "é procedimento",
                                   "taxa": "é taxa de sala"}.get(p.get("Tipo"), "outro tipo"))
                itens.append({"codigo": str(p["ProcedimentoID"]).strip(),
                              "nome": (p["ProcedimentoNome"] or "").strip(),
                              "valor": p.get("Valor"), "porte": None,
                              "tipo": p.get("Tipo") if p.get("OutroTipo") else None,
                              "aviso": " · ".join(avisos) or None})
        except Exception as e:
            print(f"[ORCAMENTO] busca no MV: {e}")
        truncado = len(itens) > LIMITE_BUSCA
        return jsonify({"itens": itens[:LIMITE_BUSCA], "truncado": truncado,
                        "limite": LIMITE_BUSCA})

    # PACOTE, PROCEDIMENTO e HONORÁRIO saem da TABELA DE PREÇOS da casa: é ela
    # que diz o que se vende e por quanto. Só OPME continua vindo do MV, por
    # nome — material especial é catálogo vivo de 256 mil itens, que ninguém
    # manteria a mão numa planilha.
    if tipo == "opme":
        # Do ESPELHO local (catalogo_opme), não do MV: buscar OPME lá dentro
        # varre 256 mil linhas sem índice, e uma busca específica como "LENTE
        # CLAREON" levava 7 segundos — a cada tecla digitada. O espelho tem os
        # mesmos itens (os que têm preço neste convênio: 78) e responde em 1ms.
        brutos = catalogo_opme.buscar(q, convenio, limite=pedidos)
        if not brutos and catalogo_opme.estado(convenio)[0] == 0:
            # Espelho ainda não preenchido: vai ao MV para a tela não mentir
            # que o catálogo está vazio. Lento, porém só até a primeira carga.
            brutos = mv_lookups.buscar_procedimento_orcamento(
                q, convenio, limite=pedidos, tipo="opme")
        _atualizar_opme_se_vencido(convenio)
        itens = [{"codigo": str(p["ProcedimentoID"]).strip(),
                  "nome": (p["ProcedimentoNome"] or "").strip(),
                  "valor": p.get("Valor"), "porte": None, "aviso": None}
                 for p in brutos]
    elif tipo == "taxa":
        # Taxa de sala (médico externo) vem sempre da tabela de preços, em
        # qualquer modo de trabalho. Antes, quem estava no modo Exames caía na
        # busca de exames do MV e não achava nenhuma taxa.
        itens = [{"codigo": str(p["ProcedimentoID"]).strip(),
                  "nome": (p["ProcedimentoNome"] or "").strip(),
                  "valor": p.get("Valor"), "porte": None, "aviso": p.get("Aviso")}
                 for p in tabela_precos.buscar(q, tipo="taxa", limite=pedidos)]
    elif _origem_atual() == orcamento_credito.ORIGEM_EXAMES:
        # Orçamento de EXAME: só exames. A tabela de preços da casa é de
        # cirurgia (pacotes), então aqui a busca é no catálogo do MV, recortado
        # nos grupos de exame, com o valor do convênio (PARTICULAR).
        itens = []
        try:
            for p in mv_lookups.buscar_procedimento_orcamento(
                    q, convenio or CONVENIO_PARTICULAR, limite=pedidos, tipo=tipo, so_exames=True):
                itens.append({"codigo": str(p["ProcedimentoID"]).strip(),
                              "nome": (p["ProcedimentoNome"] or "").strip(),
                              "valor": p.get("Valor"),
                              "porte": p.get("Valor") if tipo == "honorario" else None,
                              "aviso": None})
        except Exception as e:
            print(f"[ORCAMENTO] busca de exame no MV: {e}")
    else:
        itens = [{"codigo": str(p["ProcedimentoID"]).strip(),
                  "nome": (p["ProcedimentoNome"] or "").strip(),
                  "valor": p.get("Valor"), "porte": p.get("Porte"),
                  "aviso": p.get("Aviso")}
                 for p in tabela_precos.buscar(q, tipo=tipo, limite=pedidos)]

    truncado = len(itens) > LIMITE_BUSCA
    resposta = {"itens": itens[:LIMITE_BUSCA], "truncado": truncado, "limite": LIMITE_BUSCA}
    if not itens and tipo not in ("opme", "taxa") and _origem_atual() == orcamento_credito.ORIGEM_EXAMES:
        resposta["vazio"] = ("Modo Exames: a busca traz só exames. Para pacote ou "
                             "procedimento de cirurgia, troque para o modo Cirurgias.")
    return jsonify(resposta)


@bp.route("/medico")
@login_required
@perfil_required("Orcamentos", "Solicitacao", "Exames")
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
    return sum((Decimal(str(i["vl_pro_fat"])) + Decimal(str(i.get("vl_porte") or 0)))
               * i["qtde"] for i in o["itens"])


@bp.route("/agendamento/<int:agendamento_id>")
@login_required
@perfil_required("Orcamentos", "Solicitacao", "Exames")
def do_agendamento(agendamento_id):
    """Orçamentos gerados a partir de um agendamento — o modal do card da agenda.

    Duas URLs por linha, de propósito:

      url_impressao  abre a folha do orçamento para conferir na tela;
      url_pdf        a mesma folha com imprimir=1, que dispara a caixa de
                     impressão do navegador — é de lá que sai o PDF. Não há
                     gerador de PDF no servidor (nem wkhtmltopdf nem headless),
                     e é exatamente o caminho que o botão "PDF" do formulário
                     de orçamento já usa desde sempre.
    """
    linhas = orcamento_credito.orcamentos_do_agendamento(agendamento_id)
    return jsonify({"orcamentos": [{
        "numero": r["NumeroMV"],
        "valor": float(r["ValorTotal"] or 0),
        "valor_fmt": brl(r["ValorTotal"]),
        "paciente": r["PacienteNome"] or "",
        "criado_em": r["CriadoEm"].strftime("%d/%m/%Y %H:%M") if r["CriadoEm"] else "",
        "criado_por": r["CriadoPor"] or "",
        # Status do ORÇAMENTO (não o do crédito). Sem ele o modal mostraria um
        # orçamento cancelado com a mesma cara de um válido, e alguém acabaria
        # imprimindo o errado.
        "status": r.get("Status") or orcamento_credito.AGUARDANDO,
        "cancelado": (r.get("Status") or "") == orcamento_credito.CANCELADO,
        "cancelado_em": (r["CanceladoEm"].strftime("%d/%m/%Y %H:%M")
                         if r.get("CanceladoEm") else ""),
        "motivo_cancelamento": r.get("MotivoCancelamento") or "",
        "origem": r.get("Origem") or "",
        "credito_id": r["CreditoID"],
        "credito_status": r["CreditoStatus"],
        "credito_tom": orcamento_credito.STATUS_TOM.get(r["CreditoStatus"], "muted"),
        "credito_valor_fmt": brl(r["CreditoValor"]) if r["CreditoValor"] is not None else None,
        "url_impressao": url_for("orcamento.impressao", numero=r["NumeroMV"]),
        # Mesmas regras de _pode_editar, sem nova ida ao banco por linha.
        "url_editar": (url_for("orcamento.editar", numero=r["NumeroMV"])
                       if _pode_mexer(r) and (r.get("Status") or "") not in (
                           orcamento_credito.CANCELADO, orcamento_credito.FINALIZADO)
                       and r["CreditoStatus"] != orcamento_credito.PAGO else ""),
        "url_pdf": url_for("orcamento.impressao", numero=r["NumeroMV"], imprimir=1),
    } for r in linhas]})


@bp.route("/<int:numero>/credito", methods=["POST"])
@login_required
@perfil_required("Orcamentos", "Creditos")
def gerar_credito(numero):
    """Desativado em 04/12/2026: o SGI não gera mais o crédito (contrato de
    adiantamento) no MV. O paciente paga direto na tesouraria, que escreve o
    número do orçamento na descrição do contrato; o SGI liga o pagamento ao
    orçamento sozinho (orcamento_credito.vincular_pagamentos_mv)."""
    return _resposta_credito(numero, None,
                             f"Não é mais preciso gerar crédito: o paciente paga na tesouraria "
                             f"informando o orçamento {numero}.")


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
@perfil_required("Orcamentos")
def cancelar_orcamento(numero):
    """Cancela o orçamento (e o crédito dele, se houver).

    O registro continua no MV: VAL_PROC_ORCAMENTO não tem campo de situação, e
    apagar a linha perderia o histórico e furaria a numeração. O cancelamento
    fica no SGC, que é quem passa a tratá-lo como cancelado.
    """
    if not _pode_mexer(orcamento_credito.orcamento_por_numero(numero)):
        flash(f"O orçamento {numero} só pode ser cancelado por quem o criou ou pelo administrador.")
        return redirect(request.referrer or url_for("orcamento.consulta"))
    ok, erro = orcamento_credito.cancelar_orcamento(
        numero, usuario=_usuario(), motivo=request.form.get("motivo"))
    flash(erro or f"Orçamento {numero} cancelado.")
    # Fluxo Particular do Geral: sem orçamento, a guia volta para Orçamento.
    sid_reg = (orcamento_credito.orcamento_por_numero(numero) or {}).get("SolicitacaoID")
    if not erro and sid_reg and _modo_geral(sid_reg):
        try:
            from app.utils import fluxo_particular
            fluxo_particular.sincronizar(sid_reg, ligar_pagamentos=False)
        except Exception as e:
            print(f"[ORCAMENTO] fluxo particular {sid_reg}: {e}")
    return redirect(request.referrer or url_for("orcamento.consulta"))


def _cabecalho_mv(numero):
    """Paciente e total do orçamento no MV (vale também para o feito na tela do MV)."""
    r = _fetch_mv("""
        SELECT o.CD_PACIENTE, o.NM_PACIENTE,
               (SELECT NVL(SUM(i.VL_PRO_FAT * NVL(i.QTDE,1) + NVL(i.VL_PORTE,0)), 0)
                  FROM DBAMV.ITVAL_PROC_ORCAMENTO i
                 WHERE i.CD_VAL_PROC_ORCAMENTO = o.CD_VAL_PROC_ORCAMENTO) TOTAL
          FROM DBAMV.VAL_PROC_ORCAMENTO o WHERE o.CD_VAL_PROC_ORCAMENTO = :cd""", {"cd": int(numero)})
    return r[0] if r else None


@bp.route("/<int:numero>/solicitacoes")
@login_required
@perfil_required("Orcamentos")
def solicitacoes_para_vincular(numero):
    """Solicitações que podem receber o orçamento: as do paciente do orçamento
    ou, com ?q=, as achadas pelo número da guia ou pelo nome do paciente."""
    q = (request.args.get("q") or "").strip()
    cab = _cabecalho_mv(numero)
    if not cab:
        return jsonify({"erro": "Orçamento não encontrado no MV."}), 404
    pac = cab["CD_PACIENTE"]
    if q:
        onde, binds = "(s.SolicitacaoID = %s OR s.PacienteNome LIKE %s OR s.PacienteID = %s)", \
                      [q.upper(), f"%{q}%", q if q.isdigit() else -1]
    elif pac:
        onde, binds = "s.PacienteID = %s", [pac]
    else:
        return jsonify({"paciente": cab["NM_PACIENTE"] or "", "cd_paciente": None, "solicitacoes": []})
    conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
    try:
        cur.execute(f"""
            SELECT s.SolicitacaoID, MAX(s.PacienteID) PacienteID, MAX(s.PacienteNome) PacienteNome,
                   MAX(s.DataSolicitacao) DataSolicitacao, MAX(s.MedicoNome) MedicoNome,
                   MAX(s.ConvenioNome) ConvenioNome,
                   GROUP_CONCAT(DISTINCT CONCAT(s.ProcedimentoNome,
                                IF(s.Lateralidade IS NULL OR s.Lateralidade = '', '', CONCAT(' (', s.Lateralidade, ')')))
                                SEPARATOR ' · ') Procedimentos,
                   (SELECT st.StatusNome FROM autorizacaostatushistorico h
                      JOIN statusautorizacao st ON st.StatusID = h.StatusID
                     WHERE h.SolicitacaoID = s.SolicitacaoID
                     ORDER BY h.StatusHistoricoID DESC LIMIT 1) Etapa
              FROM solicitacoes s
             WHERE {onde}
             GROUP BY s.SolicitacaoID
             ORDER BY MAX(s.DataSolicitacao) DESC
             LIMIT 30""", binds)
        linhas = cur.fetchall()
    finally:
        cur.close(); conn.close()
    atual = (orcamento_credito.registros_dos_orcamentos([numero]).get(numero) or {}).get("SolicitacaoVinc") or ""
    return jsonify({
        "paciente": cab["NM_PACIENTE"] or "", "cd_paciente": pac, "atual": atual,
        "solicitacoes": [{
            "id": r["SolicitacaoID"], "paciente": r["PacienteNome"] or "",
            "prontuario": r["PacienteID"] or "",
            # PacienteID no SGA vem com zeros à esquerda ("030858").
            "outro_paciente": bool(pac) and (str(r["PacienteID"] or "").lstrip("0") != str(pac).lstrip("0")),
            "data": r["DataSolicitacao"].strftime("%d/%m/%Y") if r["DataSolicitacao"] else "",
            "medico": r["MedicoNome"] or "", "convenio": r["ConvenioNome"] or "",
            "procedimentos": r["Procedimentos"] or "", "etapa": r["Etapa"] or "",
        } for r in linhas],
    })


@bp.route("/<int:numero>/vincular", methods=["POST"])
@login_required
@perfil_required("Orcamentos")
def vincular_solicitacao(numero):
    """Liga o orçamento à solicitação escolhida e deixa isso nos comentários dela."""
    sid = (request.form.get("solicitacao_id") or "").strip().upper()
    if not sid:
        return jsonify({"erro": "Escolha a solicitação."}), 400
    cab = _cabecalho_mv(numero)
    if not cab:
        return jsonify({"erro": "Orçamento não encontrado no MV."}), 404
    conn = get_mysql_connection(); cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (sid,))
        if not cur.fetchone():
            return jsonify({"erro": f"Solicitação {sid} não encontrada."}), 404
    finally:
        cur.close(); conn.close()
    anterior = (orcamento_credito.registros_dos_orcamentos([numero]).get(numero) or {}).get("SolicitacaoVinc") or ""
    if anterior == sid:
        return jsonify({"sucesso": True, "solicitacao": sid})
    ok, erro = orcamento_credito.vincular_solicitacao(
        numero, sid, paciente_id=cab["CD_PACIENTE"], paciente_nome=cab["NM_PACIENTE"],
        valor=cab["TOTAL"], origem=_origem_atual(), usuario=_usuario())
    if not ok:
        return jsonify({"erro": erro}), 500
    texto = f"Orçamento {numero} ({brl(cab['TOTAL'])}) vinculado a esta solicitação por {_usuario()}."
    if anterior:
        texto += f" Antes estava na {anterior}."
    _comentar_solicitacao(sid, texto)
    if anterior:
        _comentar_solicitacao(anterior, f"Orçamento {numero} desvinculado desta solicitação e passado para a {sid} por {_usuario()}.")
    return jsonify({"sucesso": True, "solicitacao": sid})


def _comentar_solicitacao(sid, texto):
    """Comentário na etapa atual da guia (aparece no card e no histórico)."""
    conn = get_mysql_connection(); cur = conn.cursor()
    try:
        cur.execute("SELECT MAX(StatusHistoricoID) FROM autorizacaostatushistorico WHERE SolicitacaoID = %s", (sid,))
        hist = (cur.fetchone() or [None])[0]
        if hist:
            cur.execute("""INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro)
                           VALUES (%s, %s, %s, NOW())""", (hist, _usuario_id(), texto[:1000]))
            conn.commit()
    except Exception as e:
        print(f"[ORCAMENTO] comentário do vínculo ({sid}): {e}")
    finally:
        cur.close(); conn.close()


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


@bp.route("/descontos")
@login_required
@perfil_required("AprovarDesconto")
def descontos():
    """Aprovação de descontos: orçamento com desconto vale pelo valor sem
    desconto (no caixa, na folha e no Fluxo Particular) até ser aprovado aqui."""
    aba = request.args.get("aba") or "pendentes"
    linhas = orcamento_credito.descontos_para_aprovar(
        orcamento_credito.DESCONTO_PENDENTE if aba == "pendentes" else "")
    for r in linhas:
        info = r.get("desconto_info")
        bruto = r.get("ValorBruto") if r.get("ValorBruto") is not None else r.get("ValorTotal")
        com = r.get("ValorComDesconto") if r.get("ValorComDesconto") is not None else r.get("ValorTotal")
        r.update({"bruto_fmt": brl(bruto or 0), "com_fmt": brl(com or 0),
                  "desconto_fmt": brl(Decimal(str(bruto or 0)) - Decimal(str(com or 0))),
                  "rotulo": rotulo_desconto(info) if info else "",
                  "cortesia": (info or {}).get("tipo") == "cortesia",
                  "criado_fmt": r["CriadoEm"].strftime("%d/%m/%Y %H:%M") if r.get("CriadoEm") else "",
                  "avaliado_fmt": r["DescontoAvaliadoEm"].strftime("%d/%m/%Y %H:%M") if r.get("DescontoAvaliadoEm") else ""})
    return render_template("orcamento/descontos.html", linhas=linhas, aba=aba,
                           pendentes=orcamento_credito.contar_descontos_pendentes(),
                           fluxo_ativo=orcamento_credito.aprovacao_desconto_ativa(),
                           pode_configurar=_eh_admin_sistema())


def _eh_admin_sistema():
    """Quem administra as Configurações (perfil 1, Administrador)."""
    try:
        return int(session.get("perfil_id") or 0) == 1
    except (TypeError, ValueError):
        return False


@bp.route("/descontos/<int:numero>", methods=["POST"])
@login_required
@perfil_required("AprovarDesconto")
def avaliar_desconto(numero):
    aprovar = request.form.get("acao") == "aprovar"
    ok, erro, sid = orcamento_credito.avaliar_desconto(
        numero, aprovar, usuario=_usuario(), usuario_id=_usuario_id(), obs=request.form.get("obs"))
    if not ok:
        flash(erro, "error")
    else:
        flash(f"Desconto do orçamento {numero} {'aprovado: o caixa já cobra o valor com desconto' if aprovar else 'recusado: vale o valor sem desconto'}.")
        if sid:
            # Fluxo Particular: cortesia aprovada libera; pago com desconto finaliza.
            try:
                from app.utils import fluxo_particular
                fluxo_particular.sincronizar(sid, ligar_pagamentos=False)
            except Exception as e:
                print(f"[ORCAMENTO] fluxo particular após avaliar desconto {numero}: {e}")
    return redirect(url_for("orcamento.descontos"))


@bp.route("/creditos")
@login_required
@perfil_required("Creditos")
def creditos():
    """Tesouraria: créditos gerados, o que falta receber e a baixa."""
    # Antes de listar, pega no MV as baixas que a tesouraria deu. Só consulta
    # os créditos ainda abertos, então é barato e mantém a tela verdadeira sem
    # depender de ninguém rodar nada.
    ligados, avisos_mv = orcamento_credito.vincular_pagamentos_mv()
    if ligados:
        flash(f"{ligados} pagamento(s) feitos no MV com o nº do orçamento foram ligados aos orçamentos.")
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
            # Cancelar: só aguardando (pago nunca) e só quem gerou.
            "pode_cancelar": r["Status"] == orcamento_credito.AGUARDANDO and _eh_autor(r),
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
        erro_sync=erro_sync, avisos_mv=avisos_mv,
        filtros={"status": status, "q": q or "", "periodo": periodo,
                 "de": request.args.get("de") or (de or ""),
                 "ate": request.args.get("ate") or (ate or "")})


@bp.route("/creditos/registrar", methods=["POST"])
@login_required
@perfil_required("Creditos")
def registrar_pagamento():
    """Pagamento direto pelo número do orçamento, sem crédito gerado antes."""
    numero = (request.form.get("orcamento") or "").strip()
    if not numero.isdigit():
        flash("Informe o número do orçamento.")
        return redirect(url_for("orcamento.creditos"))
    cab = _cabecalho_mv(int(numero))
    if not cab:
        flash(f"Orçamento {numero} não encontrado no MV.")
        return redirect(url_for("orcamento.creditos"))
    valor_txt = (request.form.get("valor") or "").strip().replace("R$", "").replace(" ", "")
    if "," in valor_txt:
        valor_txt = valor_txt.replace(".", "").replace(",", ".")
    try:
        valor = float(valor_txt) if valor_txt else float(cab["TOTAL"] or 0)
    except ValueError:
        flash("Valor pago inválido.")
        return redirect(url_for("orcamento.creditos"))
    credito_id, erro = orcamento_credito.registrar_pagamento(
        int(numero), valor, usuario=_usuario(), usuario_id=_usuario_id(),
        forma=request.form.get("forma"), observacao=request.form.get("observacao"),
        paciente_id=cab.get("CD_PACIENTE"), paciente_nome=cab.get("NM_PACIENTE"))
    flash(erro or f"Orçamento {numero} ({cab.get('NM_PACIENTE') or ''}) marcado como pago: {brl(valor)}.")
    return redirect(url_for("orcamento.creditos", status="Pago") if not erro else url_for("orcamento.creditos"))


@bp.route("/credito/<int:credito_id>/pagar", methods=["POST"])
@login_required
@perfil_required("Creditos")
def pagar_credito(credito_id):
    ok, erro = orcamento_credito.baixar_credito(
        credito_id, usuario=_usuario(), forma=request.form.get("forma"),
        observacao=request.form.get("observacao"))
    flash(erro or f"Crédito #{credito_id} baixado como PAGO.")
    return redirect(request.referrer or url_for("orcamento.creditos"))


@bp.route("/credito/<int:credito_id>/cancelar", methods=["POST"])
@login_required
@perfil_required("Creditos")
def cancelar_credito(credito_id):
    credito = orcamento_credito.credito_por_id(credito_id)
    if not credito:
        flash("Crédito não encontrado.")
        return redirect(request.referrer or url_for("orcamento.creditos"))
    if credito["Status"] == orcamento_credito.PAGO:
        flash(f"O crédito #{credito_id} está PAGO e não pode ser cancelado.")
        return redirect(request.referrer or url_for("orcamento.creditos"))
    if not _eh_autor(credito):
        flash(f"O crédito #{credito_id} só pode ser cancelado por quem o gerou.")
        return redirect(request.referrer or url_for("orcamento.creditos"))
    ok, erro = orcamento_credito.cancelar_credito(
        credito_id, usuario=_usuario(), motivo=request.form.get("motivo"))
    flash(erro or f"Crédito #{credito_id} cancelado.")
    return redirect(request.referrer or url_for("orcamento.creditos"))
