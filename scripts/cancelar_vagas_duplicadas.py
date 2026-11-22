"""Cancela vaga repetida do mesmo exame, para o mesmo paciente, no mesmo dia.

DE ONDE VEM A SUJEIRA
---------------------
Até o agendamento do pedido virar tudo-ou-nada, cada exame era agendado por si e
com commit próprio (PRC_CONCLUI_AGENDAMENTO_WEB faz o commit por dentro). Num
pedido em que parte dava certo, o resto ficava gravado; o atendente via o erro,
tentava outra vez, e a tentativa nova reservava MAIS uma vaga para os exames que
já tinham entrado. Seis exames e três tentativas viraram dezessete vagas.

O agendamento já não produz mais isso. Este script limpa o que ficou.

VAGA REPETIDA NÃO É VAGA SEGUIDA
-------------------------------
Uma marcação só pode ocupar VÁRIAS vagas consecutivas: exame que leva 30 minutos
numa grade de 6 ocupa cinco. Contar vaga por vaga acusaria essas cinco como
"quatro duplicatas" e cancelar isso destruiria a consulta.

O que separa uma coisa da outra é DT_GRAVACAO. Exemplo real:

    IRACEMA, 22/10, US ABDOME: 14:00 14:06 14:12 14:18 14:24
        todas gravadas 24/09 19:08:21 por TD000248  -> UMA marcação, legítima

    TESTE, 01/10, MICROSCOPIA: três vagas
        gravadas 23:40:16, 23:43:09 e 23:48:06       -> TRÊS marcações, duplicata

Então o agrupamento é por DT_GRAVACAO: fica a marcação mais antiga, com todas as
suas vagas, e as marcações posteriores do mesmo exame no mesmo dia saem inteiras.

Sem essa distinção, uma passada no hospital todo acusava 99 vagas e só 10 eram
duplicata de verdade — as outras 89 eram consultas normais de exame longo.

Vaga que já passou não é tocada: o MV não cancela o passado
(PRC_EXCLUIR_AGD_WEB devolve 'D'), e reescrever história de agenda não ajuda.

O cancelamento é feito pela rotina do próprio MV, que além de liberar a vaga
limpa os equipamentos e os pendentes de pedido — um UPDATE à mão em
IT_AGENDA_CENTRAL deixaria esse rastro para trás. O motivo vai para o log do MV
(LOG_OPERA_AGENDA_CENTRAL.DS_MOTIVO), para quem olhar depois entender.

USO
---
    .venv/bin/python scripts/cancelar_vagas_duplicadas.py                 # só mostra
    .venv/bin/python scripts/cancelar_vagas_duplicadas.py --paciente 5566 # um paciente
    .venv/bin/python scripts/cancelar_vagas_duplicadas.py --aplicar       # cancela
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

MOTIVO = "SGA: DUPLICIDADE - VAGAS REPETIDAS DO MESMO EXAME NO MESMO DIA"

SQL_DUPLICADAS = """
SELECT * FROM (
    SELECT it.CD_IT_AGENDA_CENTRAL           AS SLOT,
           it.CD_AGENDA_CENTRAL              AS AGENDA,
           it.CD_PACIENTE                    AS PACIENTE,
           it.NM_PACIENTE                    AS NOME_NA_VAGA,
           pac.NM_PACIENTE                   AS NOME,
           it.CD_ITEM_AGENDAMENTO            AS ITEM,
           ia.DS_ITEM_AGENDAMENTO            AS ITEM_NOME,
           TO_CHAR(ac.DT_AGENDA, 'DD/MM/YYYY') AS DIA,
           TO_CHAR(it.HR_AGENDA, 'HH24:MI')  AS HR,
           TO_CHAR(it.DT_GRAVACAO, 'DD/MM/YYYY HH24:MI:SS') AS GRAVADO,
           it.CD_USUARIO                     AS USUARIO,
           -- DENSE_RANK e não ROW_NUMBER: vagas gravadas no mesmo instante são
           -- UMA marcação e recebem o mesmo número. Assim um exame longo, que
           -- ocupa cinco vagas seguidas, conta como uma — e não como quatro
           -- duplicatas.
           DENSE_RANK() OVER (PARTITION BY it.CD_PACIENTE, it.CD_ITEM_AGENDAMENTO,
                                          ac.DT_AGENDA
                             ORDER BY it.DT_GRAVACAO) AS ORDEM
      FROM DBAMV.IT_AGENDA_CENTRAL it
      JOIN DBAMV.AGENDA_CENTRAL ac ON ac.CD_AGENDA_CENTRAL = it.CD_AGENDA_CENTRAL
      LEFT JOIN DBAMV.PACIENTE pac ON pac.CD_PACIENTE = it.CD_PACIENTE
      LEFT JOIN DBAMV.ITEM_AGENDAMENTO ia
             ON ia.CD_ITEM_AGENDAMENTO = it.CD_ITEM_AGENDAMENTO
     WHERE it.CD_PACIENTE IS NOT NULL
       AND ac.TP_AGENDA = 'I'
       -- Só o futuro: o MV não cancela vaga que já passou.
       AND ac.DT_AGENDA >= TRUNC(SYSDATE)
       AND NVL(it.SN_ATENDIDO, 'N') <> 'S'
       {filtro_paciente}
) WHERE ORDEM > 1
ORDER BY PACIENTE, ITEM, DIA, HR
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true", help="cancela de verdade")
    ap.add_argument("--paciente", type=int, help="limita a um CD_PACIENTE")
    args = ap.parse_args()

    from conexao_mv import fetch_all

    sql = SQL_DUPLICADAS.format(
        filtro_paciente="AND it.CD_PACIENTE = :pac" if args.paciente else "")
    binds = {"pac": args.paciente} if args.paciente else {}
    linhas = fetch_all(sql, binds)

    if not linhas:
        print("Nenhuma vaga duplicada.")
        return

    print(f"{len(linhas)} vaga(s) duplicada(s):\n")
    for r in linhas:
        nome = (r["NOME"] or r["NOME_NA_VAGA"] or "?")[:28]
        print(f"  vaga {int(r['SLOT']):>9}  {r['DIA']} {r['HR']}  "
              f"{nome:<28} {str(r['ITEM_NOME'] or r['ITEM'])[:26]:<26} "
              f"marcada em {r['GRAVADO']} por {r['USUARIO'] or '?'} "
              f"(a {int(r['ORDEM'])}ª marcação do dia)")

    if not args.aplicar:
        print("\nNada foi alterado. Rode com --aplicar --paciente <cod> para cancelar.")
        return

    # Cancelar exige alvo. Uma varredura no hospital inteiro com --aplicar é
    # irreversível e grande demais para uma linha de comando: o critério de
    # duplicata é bom, mas não é perfeito, e aqui o erro custa a consulta de
    # alguém. Um paciente por vez, olhando a lista antes.
    if not args.paciente:
        print("\nPara cancelar, informe --paciente <cod>. Confira a lista acima "
              "antes: vaga repetida e exame longo se parecem.")
        return

    # Import só aqui: quem roda em seco não precisa do Flask.
    from app import create_app
    from app.utils.mv_agenda_exame import _desfazer_vaga
    from conexao_mv import get_mv_connection

    app = create_app()
    with app.test_request_context():
        con = get_mv_connection()
        cur = con.cursor()
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        saiu, ficou = [], []
        for r in linhas:
            slot = int(r["SLOT"])
            # Relê a vaga: entre a listagem e agora alguém pode tê-la mexido, e
            # cancelar a vaga de outro paciente seria o pior erro possível aqui.
            cur.execute("""SELECT CD_PACIENTE FROM DBAMV.IT_AGENDA_CENTRAL
                            WHERE CD_IT_AGENDA_CENTRAL = :s""", {"s": slot})
            atual = cur.fetchone()
            if not atual or atual[0] is None or int(atual[0]) != int(r["PACIENTE"]):
                ficou.append((slot, "a vaga mudou de dono desde a listagem"))
                continue
            try:
                ok, codigo = _desfazer_vaga(cur, slot, MOTIVO)
            except Exception as e:
                ok, codigo = False, str(e).splitlines()[0]
            if ok:
                saiu.append(slot)
            else:
                ficou.append((slot, f"retorno {codigo}"))
        con.commit()
        cur.close()
        con.close()

    print(f"\n{len(saiu)} cancelada(s): {saiu}")
    for slot, motivo in ficou:
        print(f"  NÃO saiu {slot}: {motivo}")


if __name__ == "__main__":
    main()
