"""Insere o COMPARTILHAMENTO que falta nas contas a receber geradas pelo SGC.

Serve para os créditos criados antes da correção: a conta a receber nasceu sem
a linha de RAT_CONREC e o financeiro acusa

    "A conta não possui compartilhamento. Motivo: Não foi inserida as
     informações do compartilhamento na geração do Contas a Receber."

A linha inserida é a mesma que a tela do MV grava (conferido no contrato 8319):
uma única linha com o item de resultado 99 'ADIANTAMENTO DE CLIENTE', o setor do
rateio, a conta reduzida 160 e o valor inteiro do título.

    export LD_LIBRARY_PATH=".../instantclient_23_26"
    .venv/bin/python scripts/corrigir_rateio_credito.py [--dry-run]
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from dotenv import load_dotenv

load_dotenv(BASE / ".env")

from app.utils import mv_credito  # noqa: E402
from conexao_mv import get_mv_connection  # noqa: E402

# Só contas de adiantamento sem rateio e ainda EM ABERTO: título já recebido ou
# cancelado não se mexe.
SQL_PENDENTES = """
    SELECT c.CD_CON_REC, c.CD_CONTRATO_ADIANT, c.NM_CLIENTE, c.VL_PREVISTO
      FROM DBAMV.CON_REC c
      JOIN DBAMV.CONTRATO_ADIANTAMENTO ca
        ON ca.CD_CONTRATO_ADIANT = c.CD_CONTRATO_ADIANT
     WHERE c.CD_CONTRATO_ADIANT IS NOT NULL
       AND ca.ST_CONTRATO_ADIANT = 'C'
       AND ca.DT_CANCELAMENTO IS NULL
       AND NOT EXISTS (SELECT 1 FROM DBAMV.RAT_CONREC r
                        WHERE r.CD_CON_REC = c.CD_CON_REC)
     ORDER BY c.CD_CON_REC
"""

SQL_INSERE = """
    INSERT INTO DBAMV.RAT_CONREC
        (CD_CON_REC, NR_LINHA, CD_ITEM_RES, CD_SETOR, VL_RATEIO, CD_REDUZIDO)
    VALUES (:cr, 1, :item, :setor, :vl, :red)
"""


def main():
    dry = "--dry-run" in sys.argv
    setor = mv_credito._setor_rateio()
    con = get_mv_connection()
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [mv_credito.EMPRESA])
        cur.execute(SQL_PENDENTES)
        pendentes = cur.fetchall()
        print(f"contas sem compartilhamento: {len(pendentes)} | setor do rateio: {setor}")
        for cr, contrato, nome, vl in pendentes:
            print(f"  conta {cr} · contrato {contrato} · {nome} · R$ {vl:,.2f}"
                  .replace(",", "X").replace(".", ",").replace("X", "."))
            if not dry:
                cur.execute(SQL_INSERE, cr=cr, item=mv_credito.ITEM_RES_ADIANTAMENTO,
                            setor=setor, vl=float(vl), red=mv_credito.CON_REC_REDUZIDO)
        if dry:
            con.rollback()
            print("(dry-run: nada gravado)")
        else:
            con.commit()
            print(f"compartilhamentos inseridos: {len(pendentes)}")
        return 0
    except Exception as e:
        con.rollback()
        print(f"[ERRO] {str(e).splitlines()[0]}")
        return 1
    finally:
        cur.close()
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())
