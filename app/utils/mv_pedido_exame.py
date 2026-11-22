"""Pedido de exame de imagem no MV a partir de um item de prescrição do PEP.

POR QUE ISTO EXISTE
-------------------
O médico prescreve o exame no PEP e, enquanto ninguém transforma aquilo num
PEDIDO (PED_RX/ITPED_RX), o exame não existe para o setor: não entra na lista de
execução, não recebe laudo e não aparece no faturamento. A prescrição fica
parada. Foi assim que 1.325 itens ficaram invisíveis desde agosto.

Agendar pelo SGA fecha esse buraco: reserva a vaga e gera o pedido já amarrado
ao item prescrito (ITPED_RX.CD_ITPRE_MED). A amarração é o que dá o rastreio —
solicitação → execução — e é o próprio MV que a reconhece: existe a chave
estrangeira ITPED_RX_ITPRE_MED_FK para ela.

POR QUE O INSERT É NOSSO, E NÃO UMA ROTINA DO MV
------------------------------------------------
Procurei a rotina oficial no banco e ela não existe para imagem:

  - DBAMV.GERA_PED_EXA_LAB_AGENDAMENTO gera pedido a partir do agendamento, mas
    só de LABORATÓRIO — e mesmo ela grava CD_ITPRE_MED como null, isto é, nem o
    MV amarra o pedido à prescrição por ali.
  - Não há procedure/function equivalente para imagem (procurei por
    GERA_PED%, %PED_EXA%, %PED_RX% em ALL_OBJECTS).
  - DBAMV.SOLIC_AGENDAMENTO, que ligaria item de prescrição a vaga agendada,
    está VAZIA neste hospital — é do módulo de tratamento (PAGU), não do exame.

Os 302 itens que hoje têm essa amarração foram escritos pelo próprio PEP, em
código de aplicação. Então o caminho honesto é repetir a forma exata do que o
PEP grava, e não improvisar. Cada campo abaixo foi conferido contra um pedido
real feito pelo PEP (CD_PED_RX 1119 / CD_ITPED_RX 2602, de 04/06/2026): a
leitura em `dados_do_item` reproduz aquele pedido campo por campo, partindo só
do CD_ITPRE_MED.

De onde vem cada coisa:
    CD_SETOR      PRE_MED.CD_SETOR      — o setor onde o médico prescreveu
    CD_PRESTADOR  o médico da prescrição (do item, senão o do cabeçalho)
    CD_SET_EXA    EXA_SET               — o setor que executa aquele exame
    CD_CONVENIO   ATENDIME              — convênio e plano do atendimento
    CD_PRE_MED    a prescrição de origem, no cabeçalho do pedido
    CD_ITPRE_MED  o item prescrito, no item do pedido  <- o vínculo
    TP_LOCAL 'S'  TP_MOTIVO 'R'         — como o PEP grava (solicitado/rotina)

SÓ IMAGEM: dos 1.741 itens de exame já prescritos no PEP, 1.741 são de imagem e
nenhum é de laboratório. Laboratório fica de fora até existir caso real, porque
seria código sem quem o exercite — e o pedido de laboratório é outra tabela.

Gravação atrás de SGC_PEDIDO_PRESCRICAO_MV=1. Desligada, valida e não grava.
"""
import os


def gravacao_habilitada() -> bool:
    """Gravação liberada? Em treinamento sempre (ver app/utils/mv_modo.py)."""
    from app.utils import mv_modo
    return mv_modo.escrita_liberada("SGC_PEDIDO_PRESCRICAO_MV")


def usuario_mv() -> str:
    """Quem assina o pedido no MV. O mesmo que assina o resto do que o SGA grava."""
    return (os.getenv("SGC_MV_USUARIO") or "SGA").strip()[:20]


# Tudo o que o pedido precisa sai daqui, do item prescrito. A consulta é a
# mesma que reproduz, campo a campo, um pedido que o PEP fez.
SQL_ITEM = """
SELECT i.CD_ITPRE_MED,
       i.CD_PRE_MED,
       p.CD_SETOR,
       COALESCE(i.CD_PRESTADOR, p.CD_PRESTADOR)      AS CD_PRESTADOR,
       tp.CD_EXA_RX,
       a.CD_ATENDIMENTO,
       a.CD_CONVENIO,
       a.CD_CON_PLA,
       pr.DS_CODIGO_CONSELHO                         AS CRM,
       (SELECT MIN(es.CD_SET_EXA) FROM DBAMV.EXA_SET es
         WHERE es.CD_EXA_RX = tp.CD_EXA_RX AND es.SN_ATIVO = 'S') AS CD_SET_EXA,
       (SELECT MIN(r.CD_ITPED_RX) FROM DBAMV.ITPED_RX r
         WHERE r.CD_ITPRE_MED = i.CD_ITPRE_MED)      AS ITPED_RX_EXISTENTE,
       NVL(i.SN_CANCELADO, 'N')                      AS SN_CANCELADO
  FROM DBAMV.ITPRE_MED i
  JOIN DBAMV.PRE_MED   p  ON p.CD_PRE_MED   = i.CD_PRE_MED
  JOIN DBAMV.TIP_PRESC tp ON tp.CD_TIP_PRESC = i.CD_TIP_PRESC
  JOIN DBAMV.ATENDIME  a  ON a.CD_ATENDIMENTO = p.CD_ATENDIMENTO
  LEFT JOIN DBAMV.PRESTADOR pr
         ON pr.CD_PRESTADOR = COALESCE(i.CD_PRESTADOR, p.CD_PRESTADOR)
 WHERE i.CD_ITPRE_MED = :it
"""


def dados_do_item(cd_itpre_med):
    """O que o pedido precisa, lido do item prescrito. None se não achar."""
    try:
        from conexao_mv import fetch_all
        linhas = fetch_all(SQL_ITEM, {"it": int(cd_itpre_med)})
    except Exception as e:
        print(f"[MV_PEDIDO_EXAME] {str(e).splitlines()[0]}")
        return None
    return linhas[0] if linhas else None


def _faltando(d):
    """Campos sem os quais o MV recusaria o pedido (NOT NULL na PED_RX)."""
    obrigatorios = {
        "atendimento": d.get("CD_ATENDIMENTO"),
        "setor solicitante": d.get("CD_SETOR"),
        "setor executor do exame": d.get("CD_SET_EXA"),
        "convênio": d.get("CD_CONVENIO"),
        "exame de imagem": d.get("CD_EXA_RX"),
    }
    return [nome for nome, valor in obrigatorios.items() if not valor]


def conferir(cd_itpre_med):
    """Dá para gerar o pedido deste item? Devolve (pode, motivo, dados).

    Separado de `gerar` para a tela poder avisar ANTES de agendar: agendar a
    vaga e só então descobrir que o pedido não sai deixaria o paciente com
    horário e o setor sem o exame na lista.
    """
    d = dados_do_item(cd_itpre_med)
    if not d:
        return False, "Item de prescrição não encontrado no MV.", None
    if (d.get("SN_CANCELADO") or "N") == "S":
        return False, "O médico cancelou este item na prescrição.", d
    if d.get("ITPED_RX_EXISTENTE"):
        return False, (f"Já existe pedido no MV para este item "
                       f"(ITPED_RX {int(d['ITPED_RX_EXISTENTE'])})."), d
    faltando = _faltando(d)
    if faltando:
        return False, "Falta no MV: " + ", ".join(faltando) + ".", d
    return True, "", d


SQL_PED_RX = """
INSERT INTO DBAMV.PED_RX
    (CD_PED_RX, CD_SETOR, CD_PRESTADOR, CD_ATENDIMENTO, CD_SET_EXA,
     DT_PEDIDO, HR_PEDIDO, TP_LOCAL, TP_MOTIVO, CD_CONVENIO, CD_CON_PLA,
     NM_USUARIO, NR_CRM_PRESTADOR, SN_IMPRESSO, CD_PRE_MED,
     SN_IMPORTADO_INTEGRACAO, DT_SOLICITACAO)
VALUES
    (:ped, :setor, :prestador, :atendimento, :set_exa,
     TRUNC(SYSDATE), SYSDATE, 'S', 'R', :convenio, :con_pla,
     :usuario, :crm, 'N', :pre_med,
     'N', TRUNC(SYSDATE))
"""

SQL_ITPED_RX = """
INSERT INTO DBAMV.ITPED_RX
    (CD_ITPED_RX, CD_PED_RX, CD_EXA_RX, CD_ITPRE_MED,
     SN_COBRADO, SN_REALIZADO, NR_INCIDENCIAS, NR_FATURADO,
     SN_IMPORT_AIH, SN_IMAGEM_LIBERADA, SN_ENTREGA_LAUDO, DT_ENTREGA)
VALUES
    (:item, :ped, :exa_rx, :itpre_med,
     'S', 'N', 0, 1,
     'N', 'N', 'N', SYSDATE + 1)
"""


def gerar(cd_itpre_med):
    """Gera o pedido de imagem no MV amarrado ao item prescrito.

    Devolve (ok, mensagem, dados) com dados = {"cd_ped_rx", "cd_itped_rx"}.

    Um pedido por item, e não um pedido com vários itens: os exames de uma
    mesma prescrição podem ser de setores executores diferentes, e o setor
    executor mora no CABEÇALHO do pedido (PED_RX.CD_SET_EXA). Agrupar mandaria
    exame para o setor errado. É também o que o PEP faz — os 302 pedidos que
    ele criou têm um item cada, com duas exceções.
    """
    pode, motivo, d = conferir(cd_itpre_med)
    if not pode:
        # "Já existe" não é falha: o pedido está lá, o vínculo está lá. Devolve
        # os códigos para quem chamou poder gravar a referência do mesmo jeito.
        if d and d.get("ITPED_RX_EXISTENTE"):
            return True, motivo, {"cd_itped_rx": int(d["ITPED_RX_EXISTENTE"]),
                                  "cd_ped_rx": None, "existente": True}
        return False, motivo, None

    if not gravacao_habilitada():
        return False, ("Pedido validado, mas a gravação no MV está desligada "
                       "(SGC_PEDIDO_PRESCRICAO_MV=0). Nada foi gravado."), None

    try:
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return False, f"Sem conexão com o MV: {e}", None

    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])

        cur.execute("SELECT DBAMV.SEQ_PED_RX.NEXTVAL FROM DUAL")
        cd_ped_rx = int(cur.fetchone()[0])
        cur.execute("SELECT DBAMV.SEQ_ITPED_RX.NEXTVAL FROM DUAL")
        cd_itped_rx = int(cur.fetchone()[0])

        crm = d.get("CRM")
        cur.execute(SQL_PED_RX, {
            "ped": cd_ped_rx,
            "setor": int(d["CD_SETOR"]),
            "prestador": int(d["CD_PRESTADOR"]) if d.get("CD_PRESTADOR") else None,
            "atendimento": int(d["CD_ATENDIMENTO"]),
            "set_exa": int(d["CD_SET_EXA"]),
            "convenio": int(d["CD_CONVENIO"]),
            "con_pla": int(d["CD_CON_PLA"]) if d.get("CD_CON_PLA") else None,
            "usuario": usuario_mv(),
            "crm": str(crm)[:20] if crm else None,
            "pre_med": int(d["CD_PRE_MED"]),
        })
        cur.execute(SQL_ITPED_RX, {
            "item": cd_itped_rx,
            "ped": cd_ped_rx,
            "exa_rx": int(d["CD_EXA_RX"]),
            "itpre_med": int(cd_itpre_med),
        })
        con.commit()

        # Conferência depois do commit: quem manda é o que ficou gravado. Sem
        # isto, um gatilho do MV que desfizesse a gravação passaria por sucesso
        # e o item sairia da fila do SGA sem existir pedido nenhum.
        cur.execute("""SELECT CD_PED_RX, CD_ITPRE_MED FROM DBAMV.ITPED_RX
                        WHERE CD_ITPED_RX = :i""", {"i": cd_itped_rx})
        linha = cur.fetchone()
        if not linha or int(linha[0]) != cd_ped_rx or int(linha[1] or 0) != int(cd_itpre_med):
            return False, ("O MV aceitou a gravação, mas o pedido não está lá com o "
                           "vínculo da prescrição. Nada foi confirmado."), None

        return True, f"Pedido {cd_ped_rx} gerado no MV a partir da prescrição.", {
            "cd_ped_rx": cd_ped_rx, "cd_itped_rx": cd_itped_rx, "existente": False}
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return False, f"Falha ao gerar o pedido no MV: {str(e).splitlines()[0]}", None
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass
