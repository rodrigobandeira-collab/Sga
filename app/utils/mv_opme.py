"""OPME no MV: catálogo, saldo consignado e o espelho do pedido no aviso.

Onde o MV guarda cada coisa (levantado em 12/11/2026):

    pedido no aviso     IT_AV_PRODUTOS (a aba de produtos do aviso de cirurgia).
                        A tela do MV só tira o código da sequence
                        SEQ_IT_AV_PRODUTOS e grava; os gatilhos da tabela fazem
                        o resto (TRG_IT_AV_PRODUTO_GUIA leva o item para a guia
                        do convênio, TRG_NOTIF_CC_PRODUTOS avisa o centro
                        cirúrgico). Gravar daqui = o mesmo INSERT da tela.
    saldo consignado    EST_CONSIG_FORN (fornecedor × estoque × produto).
                        FNC_MGES_RETORNA_SALDO_CONSIG = consignado − consumido.
    consumo/pagamento   CONSUMO_PACIENTE → ordem de compra tipo 'F' (fase 3).

Os itens que a tela do MV grava saem do estoque 13 (ALMOXARIFADO), sem
unidade e sem fornecedor no campo próprio — o fornecedor vai escrito na
observação ("Outros Fornecedores: ..."). O espelho segue o mesmo padrão.
"""
import os

from app.utils import mv_modo

ESTOQUE_AVISO = int(os.getenv("SGC_OPME_ESTOQUE_AVISO", "13"))
# Estoques onde o consignado de OPME fica (CAF e Farmácia do bloco).
ESTOQUES_CONSIGNADO = tuple(int(x) for x in os.getenv("SGC_OPME_ESTOQUES_CONSIG", "1,3").split(",") if x.strip())


def escrita_habilitada():
    """Gravar no aviso do MV: liga com SGC_OPME_ESCRITA_MV=1 (sempre em treinamento)."""
    return mv_modo.escrita_liberada("SGC_OPME_ESCRITA_MV")


def _fetch(sql, params=None):
    from conexao_mv import fetch_all
    return fetch_all(sql, params or {})


def buscar_produtos(termo, limite=20):
    """Produtos de OPME ativos no MV, com o saldo consignado somado."""
    termo = (termo or "").strip().upper()
    if len(termo) < 2:
        return []
    p = {"t": f"%{termo}%"}
    filtro = "UPPER(p.DS_PRODUTO) LIKE :t"
    if termo.isdigit():
        filtro = "(p.CD_PRODUTO = :c OR UPPER(p.DS_PRODUTO) LIKE :t)"
        p["c"] = int(termo)
    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT p.CD_PRODUTO COD, p.DS_PRODUTO NOME, p.SN_CONSIGNADO CONSIGNADO
              FROM DBAMV.PRODUTO p
             WHERE p.SN_OPME = 'S' AND NVL(p.TP_ATIVO, 'S') = 'S' AND {filtro}
             ORDER BY p.DS_PRODUTO)
         WHERE ROWNUM <= {int(limite)}""", p)
    sal = saldos([r["COD"] for r in linhas])
    for r in linhas:
        s = sal.get(int(r["COD"])) or {}
        r["SALDO"] = s.get("total", 0)
    return linhas


def saldos(cd_produtos):
    """{cd_produto: {"total": n, "fornecedores": [{"nome", "estoque", "saldo"}]}}

    Saldo consignado de cada fornecedor nos estoques de OPME (consignado −
    consumido, a mesma conta da FNC_MGES_RETORNA_SALDO_CONSIG)."""
    cods = sorted({int(c) for c in cd_produtos if c})
    if not cods:
        return {}
    binds = {f"p{i}": c for i, c in enumerate(cods)}
    est = {f"e{i}": c for i, c in enumerate(ESTOQUES_CONSIGNADO)}
    linhas = _fetch(f"""
        SELECT e.CD_PRODUTO, e.CD_ESTOQUE, s.DS_ESTOQUE, e.CD_FORNECEDOR, f.NM_FORNECEDOR,
               NVL(e.QT_ESTOQUE_CONSIGNADO, 0) - NVL(e.QT_ESTOQUE_CONSUMIDO, 0) SALDO
          FROM DBAMV.EST_CONSIG_FORN e
          LEFT JOIN DBAMV.ESTOQUE s ON s.CD_ESTOQUE = e.CD_ESTOQUE
          LEFT JOIN DBAMV.FORNECEDOR f ON f.CD_FORNECEDOR = e.CD_FORNECEDOR
         WHERE e.CD_PRODUTO IN ({", ".join(":" + k for k in binds)})
           AND e.CD_ESTOQUE IN ({", ".join(":" + k for k in est)})
           AND NVL(e.QT_ESTOQUE_CONSIGNADO, 0) - NVL(e.QT_ESTOQUE_CONSUMIDO, 0) > 0
         ORDER BY SALDO DESC""", {**binds, **est})
    out = {}
    for r in linhas:
        d = out.setdefault(int(r["CD_PRODUTO"]), {"total": 0, "fornecedores": []})
        saldo = float(r["SALDO"] or 0)
        d["total"] += saldo
        d["fornecedores"].append({"nome": r["NM_FORNECEDOR"] or f"Fornecedor {r['CD_FORNECEDOR']}",
                                  "cod": r["CD_FORNECEDOR"], "estoque": r["DS_ESTOQUE"] or "",
                                  "saldo": saldo})
    return out


def produtos_do_aviso(cd_aviso):
    """O que já está na aba de produtos do aviso no MV (lançado lá ou daqui)."""
    if not cd_aviso:
        return []
    return _fetch("""
        SELECT i.CD_IT_AV_PRODUTOS COD, i.CD_PRODUTO, i.DS_PRODUTO NOME, i.QT_SOLICITADA QT,
               i.DS_OBSERVACAO OBS, p.SN_OPME
          FROM DBAMV.IT_AV_PRODUTOS i
          LEFT JOIN DBAMV.PRODUTO p ON p.CD_PRODUTO = i.CD_PRODUTO
         WHERE i.CD_AVISO_CIRURGIA = :av
         ORDER BY i.CD_IT_AV_PRODUTOS""", {"av": int(cd_aviso)})


def aviso(cd_aviso):
    """Situação, data e o procedimento principal do aviso (para o item do produto)."""
    if not cd_aviso:
        return None
    r = _fetch("""
        SELECT a.CD_AVISO_CIRURGIA COD, a.TP_SITUACAO, a.SN_SUSPENSAO, a.CD_ATENDIMENTO ATENDIMENTO,
               NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO) INICIO,
               (SELECT MAX(ca.CD_CIRURGIA) KEEP (DENSE_RANK FIRST ORDER BY DECODE(ca.SN_PRINCIPAL, 'S', 0, 1), ca.CD_CIRURGIA_AVISO)
                  FROM DBAMV.CIRURGIA_AVISO ca WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) CD_CIRURGIA,
               (SELECT MAX(ca.CD_CIRURGIA_AVISO) KEEP (DENSE_RANK FIRST ORDER BY DECODE(ca.SN_PRINCIPAL, 'S', 0, 1), ca.CD_CIRURGIA_AVISO)
                  FROM DBAMV.CIRURGIA_AVISO ca WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) CD_CIRURGIA_AVISO
          FROM DBAMV.AVISO_CIRURGIA a
          LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
         WHERE a.CD_AVISO_CIRURGIA = :av""", {"av": int(cd_aviso)})
    return r[0] if r else None


def gravar_no_aviso(cd_aviso, pedido_id, itens):
    """Grava no IT_AV_PRODUTOS do aviso os itens ainda não gravados.

    itens: [{"id", "cd_produto", "descricao", "quantidade", "fornecedor", "observacao"}]
    Devolve ({item_id: cd_it_av_produtos}, erro). Tudo numa transação: ou entram
    todos os itens, ou nenhum.
    """
    if not escrita_habilitada():
        return {}, "Gravação de OPME no MV desligada (SGC_OPME_ESCRITA_MV)."
    av = aviso(cd_aviso)
    if not av:
        return {}, f"Aviso {cd_aviso} não encontrado no MV."
    if av["TP_SITUACAO"] == "C":
        return {}, f"O aviso {cd_aviso} está cancelado no MV."
    if not av.get("CD_CIRURGIA"):
        return {}, f"O aviso {cd_aviso} não tem procedimento no MV."
    from conexao_mv import get_mv_connection
    gravados = {}
    with get_mv_connection() as conn:
        cur = conn.cursor()
        try:
            for it in itens:
                cur.execute("SELECT DBAMV.SEQ_IT_AV_PRODUTOS.NEXTVAL FROM DUAL")
                cod = int(cur.fetchone()[0])
                obs = f"SGA OPME #{pedido_id}"
                if it.get("fornecedor"):
                    obs += f" - Outros Fornecedores:{it['fornecedor']}"
                if it.get("observacao"):
                    obs += f" - {it['observacao']}"
                cur.execute("""
                    INSERT INTO DBAMV.IT_AV_PRODUTOS
                        (CD_IT_AV_PRODUTOS, CD_AVISO_CIRURGIA, CD_CIRURGIA, CD_CIRURGIA_AVISO,
                         QT_SOLICITADA, CD_PRODUTO, CD_ESTOQUE, DS_PRODUTO, DS_OBSERVACAO,
                         SN_EXCECAO_PROJETO, SN_PERMANENTE)
                    VALUES (:cod, :av, :cir, :cca, :qt, :prod, :est, :ds, :obs, 'N', 'N')""",
                            {"cod": cod, "av": int(cd_aviso), "cir": av["CD_CIRURGIA"],
                             "cca": av.get("CD_CIRURGIA_AVISO"), "qt": float(it["quantidade"] or 1),
                             "prod": int(it["cd_produto"]) if it.get("cd_produto") else None,
                             "est": ESTOQUE_AVISO, "ds": (it["descricao"] or "")[:80].upper(),
                             "obs": obs[:500]})
                gravados[it["id"]] = cod
            conn.commit()
        except Exception as e:
            conn.rollback()
            return {}, f"O MV recusou: {str(e).splitlines()[0]}"
        finally:
            cur.close()
    return gravados, None


# --------------------------------------------------------------------------
# Compra: solicitação de compra (SOL_COM) e o acompanhamento da ordem de compra
# --------------------------------------------------------------------------
# Padrão das solicitações que a farmácia já faz no MV: setor 13 (FARMÁCIA),
# estoque 1 (CAF). Motivo 2 = COMPRA DE URGÊNCIA (é material de uma cirurgia
# marcada); 6 = COMPRA DE PRODUTO NÃO PADRÃO.
COMPRA_SETOR = int(os.getenv("SGC_OPME_COMPRA_SETOR", "13"))
COMPRA_ESTOQUE = int(os.getenv("SGC_OPME_COMPRA_ESTOQUE", "1"))
COMPRA_MOTIVO = int(os.getenv("SGC_OPME_COMPRA_MOTIVO", "2"))

# Situações deduzidas dos dados (o MV não documenta o domínio):
#   SOL_COM: A recém-aberta (sem OC), P em andamento (já gerou OC / agrupada),
#            F finalizada (toda comprada), U aprovada, S suspensa, C cancelada.
#   ORD_COM: A aguardando autorização, U autorizada (aguardando entrega),
#            L recebida em parte, T recebida, C cancelada.
SITUACAO_SOL = {"A": "Aberta", "P": "Em andamento", "F": "Finalizada", "U": "Aprovada",
                "S": "Suspensa", "C": "Cancelada", "N": "Não aprovada", "L": "Liberada",
                "E": "Em cotação", "O": "Em cotação", "Z": "Encerrada"}
SITUACAO_OC = {"A": "Aguardando autorização", "U": "Autorizada — aguardando entrega",
               "L": "Recebida em parte", "T": "Recebida", "C": "Cancelada", "N": "Não autorizada",
               "P": "Pendente", "D": "Devolvida", "O": "Outra"}


def criar_solicitacao_compra(pedido_id, itens, solicitante, urgente=False, data_cirurgia=None,
                             cd_aviso=None, paciente="", observacao=""):
    """Cria a solicitação de compra de OPME no MV (SOL_COM + ITSOL_COM).

    itens: [{"id", "cd_produto", "quantidade", "descricao"}] — todos com produto
    do cadastro (o MV exige produto e unidade no item).
    Devolve (cd_sol_com, erro). Uma transação: ou entra tudo, ou nada.
    """
    if not escrita_habilitada():
        return None, "Gravação de OPME no MV desligada (SGC_OPME_ESCRITA_MV)."
    sem_cod = [i["descricao"] for i in itens if not i.get("cd_produto")]
    if sem_cod:
        return None, ("O MV só aceita produto cadastrado na solicitação de compra. Sem cadastro: "
                      + ", ".join(sem_cod))
    from datetime import date, timedelta
    from conexao_mv import get_mv_connection
    hoje = date.today()
    maxima = hoje + timedelta(days=3)
    if data_cirurgia:
        limite = data_cirurgia - timedelta(days=1)
        maxima = max(hoje, min(maxima, limite)) if limite >= hoje else hoje
    av = aviso(cd_aviso) if cd_aviso else None
    try:
        from app.utils import mv_usuario
        usuario = mv_usuario.do_usuario_logado()
    except Exception:
        usuario = os.getenv("SGC_MV_USUARIO", "").strip() or "SGA"
    obs = f"SGA OPME #{pedido_id}" + (f" - {paciente}" if paciente else "") + \
          (f" - aviso {cd_aviso}" if cd_aviso else "") + (f" - {observacao}" if observacao else "")
    with get_mv_connection() as conn:
        cur = conn.cursor()
        try:
            unidades = {}
            for it in itens:
                cur.execute("""SELECT MIN(CD_UNI_PRO) KEEP (DENSE_RANK FIRST ORDER BY DECODE(VL_FATOR, 1, 0, 1), CD_UNI_PRO)
                                 FROM DBAMV.UNI_PRO WHERE CD_PRODUTO = :p AND SN_ATIVO = 'S'""",
                            {"p": int(it["cd_produto"])})
                u = cur.fetchone()[0]
                if not u:
                    conn.rollback()
                    return None, f"O produto {it['cd_produto']} não tem unidade ativa no MV."
                unidades[it["id"]] = int(u)
            guia = None
            if cd_aviso:
                cur.execute("""SELECT MAX(CD_GUIA) FROM DBAMV.GUIA WHERE CD_AVISO_CIRURGIA = :a
                                  AND TP_GUIA = 'O' AND NVL(TP_SITUACAO, 'P') NOT IN ('N', 'C')""", {"a": int(cd_aviso)})
                guia = cur.fetchone()[0]
            cur.execute("SELECT DBAMV.SEQ_SOL_COM.NEXTVAL FROM DUAL")
            cd_sol = int(cur.fetchone()[0])
            cur.execute("""
                INSERT INTO DBAMV.SOL_COM
                    (CD_SOL_COM, CD_MOT_PED, CD_SETOR, CD_ESTOQUE, NM_SOLICITANTE, TP_SITUACAO,
                     DT_SOL_COM, DT_MAXIMA, DS_OBSERVACAO, CD_USUARIO, TP_SOL_COM, SN_URGENTE,
                     SN_OPME, CD_AVISO_CIRURGIA, CD_ATENDIME, CD_GUIA,
                     SN_INT_MERCADO_ELETRONICO, SN_LANC_EST_AUT, SN_RENEGOCIACAO, SN_ENVIO_ORDCOM)
                VALUES (:cod, :mot, :setor, :est, :solic, 'A', TRUNC(SYSDATE), :maxima, :obs, :usu, 'P', :urg,
                        'S', :av, :atend, :guia, 'N', 'N', 'N', 'N')""",
                        {"cod": cd_sol, "mot": COMPRA_MOTIVO, "setor": COMPRA_SETOR, "est": COMPRA_ESTOQUE,
                         "solic": (solicitante or "SGA")[:20].upper(), "maxima": maxima, "obs": obs[:2000],
                         "usu": str(usuario)[:50], "urg": "S" if urgente else "N",
                         "av": int(cd_aviso) if cd_aviso else None,
                         "atend": (av or {}).get("ATENDIMENTO"), "guia": guia})
            for it in itens:
                cur.execute("""INSERT INTO DBAMV.ITSOL_COM (CD_SOL_COM, CD_PRODUTO, CD_UNI_PRO, QT_SOLIC, DS_DICA_DA_COMPRA)
                               VALUES (:s, :p, :u, :q, :dica)""",
                            {"s": cd_sol, "p": int(it["cd_produto"]), "u": unidades[it["id"]],
                             "q": float(it["quantidade"] or 1),
                             "dica": (f"Fornecedor sugerido: {it['fornecedor']}" if it.get("fornecedor") else None)})
            conn.commit()
            return cd_sol, None
        except Exception as e:
            conn.rollback()
            return None, f"O MV recusou: {str(e).splitlines()[0]}"
        finally:
            cur.close()


def acompanhar_compras(cd_sol_coms):
    """{cd_sol_com: {situacao, aprovada, itens: [...], ocs: [{..., entradas: [...]}]}}"""
    cods = sorted({int(c) for c in cd_sol_coms if c})
    if not cods:
        return {}
    b = {f"s{i}": c for i, c in enumerate(cods)}
    marc = ", ".join(":" + k for k in b)
    out = {}
    for r in _fetch(f"""SELECT s.CD_SOL_COM, s.TP_SITUACAO, s.SN_APROVADA, s.DT_SOL_COM, s.DT_MAXIMA,
                               c.DS_COTADOR
                          FROM DBAMV.SOL_COM s LEFT JOIN DBAMV.COTADOR c ON c.CD_COTADOR = s.CD_COTADOR
                         WHERE s.CD_SOL_COM IN ({marc})""", b):
        out[int(r["CD_SOL_COM"])] = {
            "cod": int(r["CD_SOL_COM"]), "situacao": r["TP_SITUACAO"],
            "situacao_nome": SITUACAO_SOL.get(r["TP_SITUACAO"], r["TP_SITUACAO"]),
            "aprovada": r["SN_APROVADA"] == "S", "comprador": r["DS_COTADOR"] or "",
            "data": r["DT_SOL_COM"], "maxima": r["DT_MAXIMA"], "itens": [], "ocs": []}
    for r in _fetch(f"""SELECT i.CD_SOL_COM, i.CD_PRODUTO, p.DS_PRODUTO, i.QT_SOLIC, i.QT_COMPRADA, i.QT_ATENDIDA, i.DT_CANCEL
                          FROM DBAMV.ITSOL_COM i JOIN DBAMV.PRODUTO p ON p.CD_PRODUTO = i.CD_PRODUTO
                         WHERE i.CD_SOL_COM IN ({marc})""", b):
        if int(r["CD_SOL_COM"]) in out:
            out[int(r["CD_SOL_COM"])]["itens"].append(r)
    ocs = _fetch(f"""SELECT o.CD_ORD_COM, o.CD_SOL_COM, o.TP_SITUACAO, o.DT_ORD_COM, o.DT_AUTORIZACAO,
                            o.DT_PREV_ENTREGA, o.VL_TOTAL, f.NM_FORNECEDOR, o.DT_CANCELAMENTO
                       FROM DBAMV.ORD_COM o LEFT JOIN DBAMV.FORNECEDOR f ON f.CD_FORNECEDOR = o.CD_FORNECEDOR
                      WHERE o.CD_SOL_COM IN ({marc}) ORDER BY o.CD_ORD_COM""", b)
    por_oc = {}
    for r in ocs:
        oc = {"cod": int(r["CD_ORD_COM"]), "situacao": r["TP_SITUACAO"],
              "situacao_nome": SITUACAO_OC.get(r["TP_SITUACAO"], r["TP_SITUACAO"]),
              "data": r["DT_ORD_COM"], "autorizada_em": r["DT_AUTORIZACAO"],
              "previsao": r["DT_PREV_ENTREGA"], "valor": float(r["VL_TOTAL"] or 0),
              "fornecedor": r["NM_FORNECEDOR"] or "", "entradas": []}
        por_oc[oc["cod"]] = oc
        if int(r["CD_SOL_COM"]) in out:
            out[int(r["CD_SOL_COM"])]["ocs"].append(oc)
    if por_oc:
        bo = {f"o{i}": c for i, c in enumerate(por_oc)}
        for r in _fetch(f"""SELECT CD_ORD_COM, CD_ENT_PRO, NR_DOCUMENTO, DT_ENTRADA
                              FROM DBAMV.ENT_PRO WHERE CD_ORD_COM IN ({", ".join(":" + k for k in bo)})
                             ORDER BY DT_ENTRADA""", bo):
            por_oc[int(r["CD_ORD_COM"])]["entradas"].append(
                {"cod": r["CD_ENT_PRO"], "nf": r["NR_DOCUMENTO"] or "", "data": r["DT_ENTRADA"]})
    for s in out.values():
        vivas = [o for o in s["ocs"] if o["situacao"] != "C"]
        # Recebida: tem ordem de compra e todas as que valem já tiveram entrada total.
        s["recebida"] = bool(vivas) and all(o["situacao"] == "T" for o in vivas)
    return out
