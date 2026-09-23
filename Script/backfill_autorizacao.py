#!/usr/bin/env python3
"""Cria a linha em `autorizacao` (estado atual) para solicitações que têm
histórico mas ficaram sem essa linha — o que trava o move de status na tela
(a tela move por AutorizacaoID; sem a linha não há AutorizacaoID e nada anda).

A linha criada espelha o ÚLTIMO status do histórico (mesmo StatusHistoricoID,
StatusID, DataRegistro, Comentario). Não apaga nem altera histórico.

Por padrão IGNORA status 1 (imports crus do MV, que ainda não entraram no fluxo).
Use --incluir-1 para incluí-los também.

Uso:
    .venv/bin/python Script/backfill_autorizacao.py            # DRY-RUN (só mostra)
    .venv/bin/python Script/backfill_autorizacao.py --aplicar  # grava
    .venv/bin/python Script/backfill_autorizacao.py --aplicar --so M87910   # só uma
"""
import argparse
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from dotenv import load_dotenv
load_dotenv(RAIZ / ".env")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aplicar", action="store_true", help="grava (sem isto, só mostra)")
    ap.add_argument("--incluir-1", action="store_true", help="inclui status 1 (imports)")
    ap.add_argument("--so", help="processa só esta SolicitacaoID")
    a = ap.parse_args()

    from app.utils.database import get_mysql_connection
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)

    # Última linha do histórico de cada solicitação sem linha em `autorizacao`.
    filtro_so = " AND h.SolicitacaoID = %s" if a.so else ""
    params = (a.so,) if a.so else ()
    cur.execute(f"""
        SELECT h.SolicitacaoID, h.StatusHistoricoID, h.StatusID, h.Comentario, h.DataRegistro
          FROM autorizacaostatushistorico h
          JOIN (
              SELECT SolicitacaoID, MAX(StatusHistoricoID) AS MaxHid
                FROM autorizacaostatushistorico
               GROUP BY SolicitacaoID
          ) ult ON ult.SolicitacaoID = h.SolicitacaoID AND ult.MaxHid = h.StatusHistoricoID
          LEFT JOIN autorizacao a ON a.SolicitacaoID = h.SolicitacaoID
         WHERE a.SolicitacaoID IS NULL {filtro_so}
         ORDER BY h.SolicitacaoID
    """, params)
    linhas = cur.fetchall()

    if not a.incluir_1:
        linhas = [r for r in linhas if r["StatusID"] != 1]

    if not linhas:
        print("Nada a fazer — todas as solicitações já têm linha em `autorizacao`.")
        cur.close(); conn.close(); return 0

    print(f"{'APLICAR' if a.aplicar else 'DRY-RUN'} — {len(linhas)} solicitação(ões) a corrigir:")
    for r in linhas:
        print(f"   {r['SolicitacaoID']:<10} status {r['StatusID']:<3} hist {r['StatusHistoricoID']}")

    if not a.aplicar:
        print("\n(nada gravado; rode com --aplicar para criar as linhas)")
        cur.close(); conn.close(); return 0

    criados = 0
    try:
        for r in linhas:
            # dupla checagem (evita corrida): só insere se ainda não existir
            cur.execute("SELECT 1 FROM autorizacao WHERE SolicitacaoID=%s", (r["SolicitacaoID"],))
            if cur.fetchone():
                continue
            cur.execute("""
                INSERT INTO autorizacao
                    (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                VALUES (%s, %s, %s, %s, %s)
            """, (r["SolicitacaoID"], r["StatusHistoricoID"], r["StatusID"],
                  r["DataRegistro"], r["Comentario"] or "Backfill do estado atual"))
            criados += 1
        conn.commit()
        print(f"\nOK — {criados} linha(s) criada(s) em `autorizacao`.")
        return 0
    except Exception as e:
        conn.rollback()
        print(f"\nFALHOU (rollback): {e}")
        return 1
    finally:
        cur.close(); conn.close()


if __name__ == "__main__":
    sys.exit(main())
