"""Gera no MV o pedido de exame de um item que só existe na prescrição do PEP.

PARA QUE SERVE
--------------
É a mesma operação que o botão de agendar faz, isolada, para poder ser ensaiada
num item escolhido a dedo antes de ficar ligada na tela. Enquanto o exame
prescrito não vira PED_RX, ele não existe para o setor: não entra na lista de
execução, não recebe laudo, não aparece no faturamento.

Também serve para os casos em que o exame já foi agendado sem que o pedido
tivesse sido gerado — foi o que aconteceu com os itens do ensaio, agendados
antes de a conversão existir.

O QUE ELE FAZ
-------------
1. Lê o item prescrito e monta o pedido pela forma exata que o PEP grava
   (ver app/utils/mv_pedido_exame.py, que explica de onde vem cada campo).
2. Grava PED_RX + ITPED_RX com ITPED_RX.CD_ITPRE_MED apontando para o item —
   é esse vínculo que dá o rastreio solicitação → execução.
3. Aponta a linha do SGA para o pedido novo, para a sincronização seguinte
   reconhecer a MESMA linha e escrever nela a realização, em vez de inserir uma
   segunda.

Precisa de SGC_PEDIDO_PRESCRICAO_MV=1 no .env. Sem isso ele valida e não grava.

USO
---
    .venv/bin/python scripts/gerar_pedido_prescricao.py --item 97741
    .venv/bin/python scripts/gerar_pedido_prescricao.py --item 97741 --aplicar
    .venv/bin/python scripts/gerar_pedido_prescricao.py --pedido PM-95093 --aplicar
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))


def itens_do_pedido(pedido_id):
    """Os CD_ITPRE_MED das linhas 'PM-...' daquele pedido, na ordem da tela."""
    from app.utils.database import get_mysql_connection
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("""SELECT SolicitacaoExameID, PedidoItemID, NomeExame, StatusID
                     FROM solicitacoes_exames
                    WHERE PedidoID = %s AND PedidoItemID LIKE 'PM-%%'
                    ORDER BY PedidoItemID""", (pedido_id,))
    linhas = cur.fetchall()
    cur.close()
    conn.close()
    return linhas


def apontar_para_o_pedido(cd_itpre_med, cd_ped_rx, cd_itped_rx):
    """A linha do SGA passa a ser o pedido de verdade."""
    from app.utils.database import get_mysql_connection
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("""UPDATE solicitacoes_exames
                          SET PedidoID = COALESCE(%s, PedidoID),
                              PedidoItemID = %s,
                              OrigemPedido = 'prescricao',
                              EstadoPrescricao = 'finalizada'
                        WHERE PedidoItemID = %s""",
                    (str(cd_ped_rx) if cd_ped_rx else None,
                     str(cd_itped_rx), f"PM-{cd_itpre_med}"))
        conn.commit()
        return cur.rowcount
    finally:
        cur.close()
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--item", type=int, help="CD_ITPRE_MED do item prescrito")
    ap.add_argument("--pedido", help="PedidoID 'PM-...' — faz todos os itens dele")
    ap.add_argument("--aplicar", action="store_true", help="grava no MV")
    args = ap.parse_args()

    if not args.item and not args.pedido:
        ap.error("informe --item ou --pedido")

    from app import create_app
    from app.utils import mv_pedido_exame

    app = create_app()

    if args.item:
        alvos = [{"PedidoItemID": f"PM-{args.item}", "NomeExame": None, "StatusID": None}]
    else:
        alvos = itens_do_pedido(args.pedido)
        if not alvos:
            print(f"Nenhum item 'PM-...' no pedido {args.pedido}.")
            return
        print(f"{len(alvos)} item(ns) em {args.pedido}.\n")

    with app.test_request_context():
        ligado = mv_pedido_exame.gravacao_habilitada()
        print(f"SGC_PEDIDO_PRESCRICAO_MV ligado: {ligado} | "
              f"assina como: {mv_pedido_exame.usuario_mv()}\n")

        for alvo in alvos:
            item = int(alvo["PedidoItemID"][3:])
            nome = str(alvo.get("NomeExame") or item)[:40]

            pode, motivo, d = mv_pedido_exame.conferir(item)
            if not pode:
                print(f"  {item:>7} {nome:<40} NÃO: {motivo}")
                continue
            print(f"  {item:>7} {nome:<40} pode gerar "
                  f"(setor {d['CD_SETOR']} -> executor {d['CD_SET_EXA']}, "
                  f"exame {d['CD_EXA_RX']}, atend {d['CD_ATENDIMENTO']}, "
                  f"conv {d['CD_CONVENIO']})")

            if not args.aplicar:
                continue

            ok, msg, dados = mv_pedido_exame.gerar(item)
            print(f"          -> {msg}")
            if ok and dados and dados.get("cd_itped_rx"):
                n = apontar_para_o_pedido(item, dados.get("cd_ped_rx"),
                                          dados["cd_itped_rx"])
                print(f"          -> linha do SGA apontando para o pedido "
                      f"({n} atualizada)")

    if not args.aplicar:
        print("\nNada foi gravado. Rode com --aplicar para gerar os pedidos.")


if __name__ == "__main__":
    main()
