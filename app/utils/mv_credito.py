"""Crédito do paciente no MV — contrato de adiantamento + conta a receber.

O "crédito" que o SGC gera é, no MV, um CONTRATO DE ADIANTAMENTO: o paciente
aceita o orçamento, o contrato nasce em aberto e a TESOURARIA recebe por lá, na
tela de contas a receber. Foi assim que a equipe pediu — gerar pelo SGC, dar
baixa pelo MV, e o SGC acompanhar.

O que a tela FNCP_M_CONTR_ADIANT_REC grava, e que este módulo repete (conferido
linha a linha num contrato real, o 8319):

    CONTRATO_ADIANTAMENTO   o crédito. TP='F', contratante 'P' (paciente),
                            ST_CONTRATO_ADIANT='C' (em aberto), SN_RECEBIDO='N'.
    CON_REC                 a conta a receber que aponta para o contrato
                            (CD_CONTRATO_ADIANT). Constantes conferidas em 1.332
                            contratos dos últimos 120 dias: TP_CON_REC='D',
                            CD_REDUZIDO=160, CD_TIP_DOC=39, CD_PROCESSO=642,
                            SN_CONTABILIZA='N', TP_VENCIMENTO='V'.
    RAT_CONREC              o COMPARTILHAMENTO (rateio) do título: item de
                            resultado 99 'ADIANTAMENTO DE CLIENTE', setor e
                            conta reduzida 160, com o valor inteiro. Sem esta
                            linha o financeiro acusa "A conta não possui
                            compartilhamento" e o título cai na Auditoria de
                            Compartilhamento do FNFI.
    ITCON_REC               a parcela. Uma só: a forma de pagamento 1
                            ('ADIANTAMENTO DE PACIENTE') tem QTDE_PARCELA = 1.

COMO SE SABE QUE FOI PAGO (é o que o SGC lê de volta):
    ST_CONTRATO_ADIANT segue ITCON_REC.TP_QUITACAO, nos 3.500 contratos do
    último ano:  'C' em aberto · 'Q' PAGO · 'L' baixado por cancelamento ·
    'P' parcial. 'L' não é pagamento: das 416 parcelas em 'L', todas têm
    DT_CANCELAMENTO e nenhuma tem recibo em RECCON_REC — contra 2.831 recibos
    nas 3.075 em 'Q'.
    SN_RECEBIDO NÃO serve para isso — existem 291 contratos quitados com
    SN_RECEBIDO='N' (esse flag é do abatimento do adiantamento na conta).

A gravação fica atrás de SGC_CREDITO_MV=1, como o aviso de cirurgia e o
orçamento. Desligada, o SGC registra o crédito só na sua tabela e diz que não
lançou no MV — a leitura do status continua funcionando.
"""
import os
from datetime import date

EMPRESA = 1
TP_CONTRATO = "F"            # contrato de adiantamento comum
TP_CONTRATANTE_PACIENTE = "P"
FORMA_PAGTO_ADIANT = 1       # 'ADIANTAMENTO DE PACIENTE', 1 parcela
ABERTO, QUITADO, BAIXADO, PARCIAL = "C", "Q", "L", "P"
# Só 'Q' é dinheiro recebido. Conferido no ano: das 416 parcelas em 'L', TODAS
# têm DT_CANCELAMENTO e NENHUMA tem recibo em RECCON_REC; das 3.075 em 'Q',
# 2.831 têm recibo. 'L' é baixa por cancelamento, não pagamento.
RECEBIDOS = (QUITADO,)
BAIXADOS_SEM_PAGAR = (BAIXADO,)

# Constantes da conta a receber, conferidas nos contratos que a tela gerou.
CON_REC_TP = "D"
CON_REC_REDUZIDO = 160
CON_REC_TIP_DOC = 39
CON_REC_PROCESSO = 642       # 'Conta a Receber de Adiantamento de Recebimento'
CON_REC_PROCESSO_CANC = 644  # 'Cancelamento Conta a Receber de Adiantamento'

# COMPARTILHAMENTO (rateio) da conta a receber — RAT_CONREC.
# Sem esta linha o financeiro acusa "A conta não possui compartilhamento" e o
# título entra na Auditoria de Compartilhamento (FNFI). A tela do MV sempre
# grava uma linha: item de resultado 99 ('ADIANTAMENTO DE CLIENTE'), a conta
# reduzida 160 e o valor inteiro do título.
ITEM_RES_ADIANTAMENTO = 99


def _setor_rateio() -> int:
    """Setor que recebe a receita no rateio.

    Nos 1.331 contratos dos últimos 120 dias: 6 TESOURARIA/CAIXAS (859),
    92 RECEPÇÃO (265), 77 OFTALMOLOGIA (120), 49 LABORATÓRIO (84) — é o setor
    de quem gera o adiantamento. O padrão segue o mais usado; a contabilidade
    pode querer a receita do SGC sob Oftalmologia, e aí basta trocar no .env.
    """
    try:
        return int(os.getenv("SGC_CREDITO_SETOR", "6"))
    except ValueError:
        return 6


def _usuario_mv() -> str:
    """Matrícula do MV de quem está usando o SGC, para assinar o que gravamos.

    Precisa ser usuário REAL do MV: a coluna não tem FK, então um código
    inventado entraria sem reclamar e o registro ficaria assinado por alguém
    que não existe — todos os cancelamentos reais trazem matrícula de gente
    (MS000120, GA00027). Sem vínculo, vale o usuário de integração ('SGA').
    """
    try:
        from app.utils import mv_usuario
        return mv_usuario.do_usuario_logado()
    except Exception:
        return os.getenv("SGC_MV_USUARIO", "").strip() or "SGA"


def gravacao_habilitada() -> bool:
    """Gravação liberada? Em modo treinamento sempre — a base é de teste,
    e é justamente gravar que se quer exercitar (ver app/utils/mv_modo.py)."""
    from app.utils import mv_modo
    return mv_modo.escrita_liberada("SGC_CREDITO_MV")


def _fetch(sql, params=None):
    try:
        from conexao_mv import fetch_all
        return fetch_all(sql, params or {})
    except Exception as e:
        print(f"[MV_CREDITO] {str(e).splitlines()[0]}")
        return []


def criar(cd_paciente, nm_paciente, valor, descricao=None, vencimento=None):
    """Cria o contrato de adiantamento e a conta a receber. (dados, erro).

    `dados` é {contrato, con_rec, itcon_rec, nr_contrato} — os números pelos
    quais o crédito é achado no MV. O CONTA A RECEBER (con_rec) é o que aparece
    na tela de recebimento da tesouraria, então é ele que precisa estar à vista
    no SGC; o contrato é o que o SGC acompanha para saber se foi pago.

    Tudo numa transação: contrato sem conta a receber não aparece para a
    tesouraria, e conta a receber sem contrato é cobrança órfã.
    """
    if not gravacao_habilitada():
        return None, ("Crédito registrado no SGC, mas o lançamento no MV está "
                      "desligado (SGC_CREDITO_MV=0).")
    if not valor or float(valor) <= 0:
        return None, "Valor do crédito inválido."
    if not cd_paciente:
        return None, ("Sem código de paciente no MV: o contrato de adiantamento "
                      "é sempre de um paciente cadastrado.")

    try:
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return None, f"Sem conexão com o MV: {e}"

    venc = vencimento or date.today()
    nome = (nm_paciente or "").strip().upper()[:60]
    ds = (descricao or "ADIANTAMENTO")[:60]
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [EMPRESA])

        cur.execute("SELECT DBAMV.SEQ_CONTRATO_ADIANT.NEXTVAL FROM DUAL")
        cd_contrato = int(cur.fetchone()[0])
        cur.execute("""
            INSERT INTO DBAMV.CONTRATO_ADIANTAMENTO (
                CD_CONTRATO_ADIANT, NR_CONTRATO_ADIANT, DS_CONTRATO_ADIANT,
                TP_CONTRATO_ADIANT, TP_CONTRATANTE, CD_CONTRATANTE, NM_CONTRATANTE,
                CD_PACIENTE, CD_FORMA_PAGTO_ADIANT, VL_CONTRATO_ADIANT,
                DT_CONTRATO_ADIANT, CD_MULTI_EMPRESA, ST_CONTRATO_ADIANT, SN_RECEBIDO,
                NR_DIA_VENCTO)
            VALUES (:cd, :nr, :ds, :tp, :tc, :cdpac, :nome,
                    :cdpac, :forma, :vl, TRUNC(SYSDATE), :emp, :st, 'N',
                    :dia)
        """, cd=cd_contrato, nr=str(cd_paciente), ds=ds, tp=TP_CONTRATO,
             tc=TP_CONTRATANTE_PACIENTE, cdpac=int(cd_paciente), nome=nome,
             forma=FORMA_PAGTO_ADIANT, vl=float(valor), emp=EMPRESA, st=ABERTO,
             # NR_DIA_VENCTO é NOT NULL e a tela grava o dia do mês do
             # vencimento: em 3.454 dos 3.558 contratos do último ano ele é o
             # próprio dia do contrato. Sem ele, ORA-01400.
             dia=venc.day)

        cur.execute("SELECT DBAMV.SEQ_CONREC.NEXTVAL FROM DUAL")
        cd_con_rec = int(cur.fetchone()[0])
        cur.execute("""
            INSERT INTO DBAMV.CON_REC (
                CD_CON_REC, DT_EMISSAO, TP_CON_REC, DS_CON_REC, VL_PREVISTO,
                CD_REDUZIDO, CD_MULTI_EMPRESA, CD_TIP_DOC, NR_DOCUMENTO, NM_CLIENTE,
                SN_CONTABILIZA, DT_LANCAMENTO, TP_VENCIMENTO, SN_AGRUPAMENTO,
                VL_MOEDA, CD_MOEDA, CD_PROCESSO, SN_GLOSA_ACEITA, CD_CONTRATO_ADIANT,
                CD_USUARIO)
            VALUES (:cr, TRUNC(SYSDATE), :tp, :ds, :vl,
                    :red, :emp, :tipdoc, :nrdoc, :nome,
                    'N', TRUNC(SYSDATE), 'V', 'N',
                    :vl, 'R$', :proc, 'N', :cd,
                    :usr)
        """, cr=cd_con_rec, tp=CON_REC_TP,
             # A tela do MV deixa CD_USUARIO nulo nos 1.334 contratos do
             # período; preencher é informação a mais, e é o único lugar da
             # conta a receber que guarda quem gerou.
             usr=_usuario_mv()[:20],
             ds=f"{nome} {cd_contrato} {date.today():%d/%m/%Y}"[:60],
             vl=float(valor), red=CON_REC_REDUZIDO, emp=EMPRESA,
             tipdoc=CON_REC_TIP_DOC, nrdoc=str(cd_paciente), nome=nome,
             proc=CON_REC_PROCESSO, cd=cd_contrato)

        # Compartilhamento: uma linha com o valor inteiro. Sem ela o financeiro
        # recusa o título com "A conta não possui compartilhamento".
        cur.execute("""
            INSERT INTO DBAMV.RAT_CONREC (
                CD_CON_REC, NR_LINHA, CD_ITEM_RES, CD_SETOR, VL_RATEIO, CD_REDUZIDO)
            VALUES (:cr, 1, :item, :setor, :vl, :red)
        """, cr=cd_con_rec, item=ITEM_RES_ADIANTAMENTO, setor=_setor_rateio(),
             vl=float(valor), red=CON_REC_REDUZIDO)

        cur.execute("SELECT DBAMV.SEQ_ITCON_REC.NEXTVAL FROM DUAL")
        cd_item = int(cur.fetchone()[0])
        cur.execute("""
            INSERT INTO DBAMV.ITCON_REC (
                CD_ITCON_REC, CD_CON_REC, NR_PARCELA, DT_PREVISTA_RECEBIMENTO,
                DT_VENCIMENTO, VL_DUPLICATA, TP_QUITACAO, CD_MOEDA, VL_MOEDA,
                SN_GLOSA_ACEITA, SN_VENCIMENTO_CONFIRMADO)
            VALUES (:it, :cr, 1, :venc, :venc, :vl, :st, 'R$', :vl, 'N', 'N')
        """, it=cd_item, cr=cd_con_rec, venc=venc, vl=float(valor), st=ABERTO)

        con.commit()
        return {"contrato": cd_contrato, "con_rec": cd_con_rec,
                "itcon_rec": cd_item, "nr_contrato": str(cd_paciente)}, None
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return None, f"Falha ao lançar o crédito no MV: {str(e).splitlines()[0]}"
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass


def situacoes(contratos):
    """{cd_contrato: {...}} para os contratos informados, numa consulta só.

    Traz o estado do contrato E o da parcela: é a parcela que a tesouraria
    recebe, e o contrato acompanha. Quando divergirem, vale a parcela.
    """
    codigos = [int(c) for c in contratos if c]
    if not codigos:
        return {}
    binds = ", ".join(f":c{i}" for i in range(len(codigos)))
    linhas = _fetch(f"""
        SELECT ca.CD_CONTRATO_ADIANT COD, ca.ST_CONTRATO_ADIANT ST,
               ca.SN_RECEBIDO SN, ca.VL_CONTRATO_ADIANT VL,
               ca.DT_CANCELAMENTO CANCELADO,
               cr.CD_CON_REC CON_REC, it.TP_QUITACAO QUITACAO,
               it.VL_SOMA_RECEBIDO RECEBIDO, it.DT_VENCIMENTO VENCIMENTO
          FROM DBAMV.CONTRATO_ADIANTAMENTO ca
          LEFT JOIN DBAMV.CON_REC cr ON cr.CD_CONTRATO_ADIANT = ca.CD_CONTRATO_ADIANT
          LEFT JOIN DBAMV.ITCON_REC it ON it.CD_CON_REC = cr.CD_CON_REC
         WHERE ca.CD_CONTRATO_ADIANT IN ({binds})
    """, {f"c{i}": v for i, v in enumerate(codigos)})

    fora = {}
    for r in linhas:
        estado = r["QUITACAO"] or r["ST"]
        fora[r["COD"]] = {
            "estado": estado,
            "pago": estado in RECEBIDOS,
            "parcial": estado == PARCIAL,
            "cancelado": bool(r["CANCELADO"]) or estado in BAIXADOS_SEM_PAGAR,
            "valor": float(r["VL"] or 0),
            "recebido": float(r["RECEBIDO"]) if r["RECEBIDO"] is not None else None,
            "con_rec": r["CON_REC"],
            "vencimento": r["VENCIMENTO"],
        }
    return fora


def cancelar(cd_contrato, usuario=None, motivo=None):
    """Cancela o contrato e a conta a receber no MV. (ok, erro).

    Repete o que a tela de cancelamento do MV grava, conferido num contrato
    cancelado de verdade (o 8313):

        CONTRATO_ADIANTAMENTO  ST='L', DT_CANCELAMENTO, CD_USUARIO_CANCELAMENTO
        CON_REC                DT_CANCELAMENTO, DS_CANCELAMENTO
        ITCON_REC              TP_QUITACAO='L', DT_CANCELAMENTO, DS_CANCELAMENTO
                               e CD_PROCESSO_SEC = 644, o processo de cancelamento

    RECUSA crédito já recebido. Cancelar o que a tesouraria já recebeu significa
    devolver dinheiro, e isso é estorno de caixa: tem de ser feito no MV, por
    quem responde pelo caixa, não por uma tela de agenda.
    """
    if not gravacao_habilitada():
        return False, ("Cancelamento no MV desligado (SGC_CREDITO_MV=0); "
                       "o crédito foi cancelado só no SGC.")
    estado = situacoes([cd_contrato]).get(int(cd_contrato))
    if not estado:
        return False, f"Contrato {cd_contrato} não encontrado no MV."
    if estado["pago"]:
        return False, ("Este crédito já foi recebido na tesouraria. O estorno "
                       "tem de ser feito no MV, por quem responde pelo caixa.")
    if estado["cancelado"]:
        return True, None          # já estava cancelado lá: nada a fazer
    if estado["parcial"] or (estado.get("recebido") or 0) > 0.009:
        return False, ("Este crédito já tem recebimento em parte. O estorno "
                       "tem de ser feito no MV, por quem responde pelo caixa.")

    try:
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return False, f"Sem conexão com o MV: {e}"

    ds = (motivo or "Cancelado pelo SGC")[:60]
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [EMPRESA])
        cur.execute("""
            UPDATE DBAMV.CONTRATO_ADIANTAMENTO
               SET ST_CONTRATO_ADIANT = :st, DT_CANCELAMENTO = SYSDATE,
                   CD_USUARIO_CANCELAMENTO = :usr
             WHERE CD_CONTRATO_ADIANT = :cd AND DT_CANCELAMENTO IS NULL
        """, st=BAIXADO, usr=(usuario or _usuario_mv())[:20], cd=int(cd_contrato))
        if cur.rowcount == 0:
            con.rollback()
            return False, "O contrato já estava cancelado no MV."

        cur.execute("""
            UPDATE DBAMV.ITCON_REC
               SET TP_QUITACAO = :st, DT_CANCELAMENTO = SYSDATE,
                   DS_CANCELAMENTO = :ds, CD_PROCESSO_SEC = :proc
             WHERE CD_CON_REC IN (SELECT CD_CON_REC FROM DBAMV.CON_REC
                                   WHERE CD_CONTRATO_ADIANT = :cd)
               AND DT_CANCELAMENTO IS NULL
        """, st=BAIXADO, ds=ds, proc=CON_REC_PROCESSO_CANC, cd=int(cd_contrato))

        cur.execute("""
            UPDATE DBAMV.CON_REC
               SET DT_CANCELAMENTO = SYSDATE, DS_CANCELAMENTO = :ds
             WHERE CD_CONTRATO_ADIANT = :cd AND DT_CANCELAMENTO IS NULL
        """, ds=ds, cd=int(cd_contrato))

        con.commit()
        return True, None
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return False, f"Falha ao cancelar no MV: {str(e).splitlines()[0]}"
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass
