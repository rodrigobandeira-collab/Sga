"""Tira da fila o item de prescrição que já virou pedido no MV.

O PROBLEMA
----------
Até a consulta 08 ganhar o corte de `NOT EXISTS`, um exame que nasceu na
prescrição e depois virou pedido entrava DUAS vezes no SGA:

    PM-97344   <- pela consulta 08, pelo código do item prescrito
    8162       <- pela consulta 05, pelo código do item do pedido

Mesmo paciente, mesmo exame, mesmo dia, duas linhas na fila. A consulta já não
cria mais casos novos; este script resolve os que ficaram.

QUEM SAI
--------
Sai a linha 'PM-...' cujo item de prescrição já tem pedido no MV. Ela é a cópia
pobre: a linha do pedido tem o código de verdade, recebe a baixa de realização
e é a que o setor enxerga. A linha 'PM-' não recebe nada e só duplica a fila.

Antes de apagar, cada caso é conferido no MV — não no palpite de "mesmo
paciente e mesmo exame". O critério é o vínculo: ITPED_RX.CD_ITPRE_MED (ou
ITPED_LAB.CD_ITPRE_MED) apontando para aquele item prescrito.

Também não sai nada sem que a linha do pedido exista mesmo aqui no SGA: apagar
a 'PM-' sem a outra no lugar tiraria o exame da frente de quem precisa agendar.

USO
---
    .venv/bin/python scripts/limpar_prescricao_duplicada.py            # só mostra
    .venv/bin/python scripts/limpar_prescricao_duplicada.py --aplicar  # apaga
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from app.utils.database import get_mysql_connection  # noqa: E402
from conexao_mv import fetch_all  # noqa: E402

SQL_VINCULO = """
SELECT i.CD_ITPRE_MED,
       (SELECT MIN(r.CD_ITPED_RX) FROM DBAMV.ITPED_RX r
         WHERE r.CD_ITPRE_MED = i.CD_ITPRE_MED)  AS ITPED_RX,
       (SELECT MIN(l.CD_ITPED_LAB) FROM DBAMV.ITPED_LAB l
         WHERE l.CD_ITPRE_MED = i.CD_ITPRE_MED)  AS ITPED_LAB
  FROM DBAMV.ITPRE_MED i
 WHERE i.CD_ITPRE_MED IN ({lista})
"""


def em_blocos(seq, n=300):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def main():
    aplicar = "--aplicar" in sys.argv

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("""SELECT SolicitacaoExameID, TipoExame, PedidoItemID, PacienteID,
                          PacienteNome, CodigoExame, NomeExame, StatusID, DataSolicitacao
                     FROM solicitacoes_exames
                    WHERE PedidoItemID LIKE 'PM-%'""")
    linhas = cur.fetchall()
    print(f"{len(linhas)} linha(s) de prescrição na fila.")

    # Quais itens prescritos já têm pedido no MV.
    itens = []
    for r in linhas:
        try:
            itens.append(int(r["PedidoItemID"][3:]))
        except ValueError:
            pass
    vinculo = {}
    for bloco in em_blocos(sorted(set(itens))):
        binds = {f"i{n}": v for n, v in enumerate(bloco)}
        sql = SQL_VINCULO.format(lista=", ".join(f":{k}" for k in binds))
        for x in fetch_all(sql, binds):
            item = x["ITPED_RX"] or x["ITPED_LAB"]
            if item:
                vinculo[int(x["CD_ITPRE_MED"])] = int(item)
    print(f"{len(vinculo)} desses já viraram pedido no MV.")

    sair, sem_par = [], []
    for r in linhas:
        try:
            item = int(r["PedidoItemID"][3:])
        except ValueError:
            continue
        real = vinculo.get(item)
        if not real:
            continue
        # A linha do pedido tem de existir aqui, senão o exame sairia da frente.
        cur.execute("""SELECT SolicitacaoExameID, StatusID FROM solicitacoes_exames
                        WHERE TipoExame = %s AND PedidoItemID = %s""",
                    (r["TipoExame"], str(real)))
        par = cur.fetchone()
        (sair if par else sem_par).append((r, real, par))

    for r, real, par in sair:
        print(f"  sai #{r['SolicitacaoExameID']:>8} {r['PedidoItemID']:<11} "
              f"status {r['StatusID']:<3} {str(r['PacienteNome'])[:28]:<28} "
              f"{str(r['NomeExame'])[:26]:<26} -> fica #{par['SolicitacaoExameID']} "
              f"(item {real}, status {par['StatusID']})")
    for r, real, _ in sem_par:
        print(f"  MANTIDA #{r['SolicitacaoExameID']} {r['PedidoItemID']}: o pedido "
              f"{real} existe no MV mas ainda não foi importado para cá.")

    print(f"\n{len(sair)} para apagar, {len(sem_par)} mantida(s) por falta do par.")
    if not aplicar:
        print("Nada foi alterado. Rode com --aplicar para apagar.")
        return

    for r, _, _ in sair:
        cur.execute("DELETE FROM solicitacoes_exames WHERE SolicitacaoExameID = %s",
                    (r["SolicitacaoExameID"],))
    conn.commit()
    print(f"{len(sair)} linha(s) apagada(s).")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
