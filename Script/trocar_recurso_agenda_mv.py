#!/usr/bin/env python3
"""Troca o RECURSO de UMA agenda no MV (só aquele dia; não mexe na escala).

Muda AGENDA_CENTRAL.CD_RECURSO_CENTRAL da agenda para o recurso informado, depois
de checar que não há OUTRA agenda ATIVA no recurso de destino no mesmo dia com
horário sobreposto (o MV é 1 prestador por recurso/faixa). Reversível.

Uso:
    .venv/bin/python Script/trocar_recurso_agenda_mv.py --agenda 5012 --recurso 12
    .venv/bin/python Script/trocar_recurso_agenda_mv.py --agenda 5012 --recurso 10   # volta
"""
import argparse
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
from dotenv import load_dotenv
load_dotenv(RAIZ / ".env")


def _instant_client():
    if os.environ.get("SGC_IC_REEXEC") == "1":
        return
    from conexao_mv import _resolver_instant_client
    d = _resolver_instant_client(os.getenv("ORACLE_CLIENT_LIB_DIR", "").strip())
    if not d:
        return
    d = str(d)
    if d in [os.path.normpath(x) for x in os.environ.get("LD_LIBRARY_PATH", "").split(":") if x]:
        return
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = f"{d}:{os.environ.get('LD_LIBRARY_PATH','')}".rstrip(":")
    env["SGC_IC_REEXEC"] = "1"
    os.execve(sys.executable, [sys.executable] + sys.argv, env)


_instant_client()


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--agenda", type=int, required=True, help="CD_AGENDA_CENTRAL")
    ap.add_argument("--recurso", type=int, required=True, help="CD_RECURSO_CENTRAL destino")
    ap.add_argument("--sim", action="store_true", help="não perguntar")
    a = ap.parse_args()

    from conexao_mv import get_mv_connection, fetch_all

    ag = fetch_all("""SELECT ac.CD_AGENDA_CENTRAL, p.NM_PRESTADOR, TO_CHAR(ac.DT_AGENDA,'DD/MM/YYYY') DT,
                             ac.DT_AGENDA, ac.CD_SETOR, ac.CD_RECURSO_CENTRAL, ac.SN_ATIVO,
                             TO_CHAR(ac.HR_INICIO,'HH24MI') INI, TO_CHAR(ac.HR_FIM,'HH24MI') FIM
                        FROM DBAMV.AGENDA_CENTRAL ac
                        LEFT JOIN DBAMV.PRESTADOR p ON p.CD_PRESTADOR=ac.CD_PRESTADOR
                       WHERE ac.CD_AGENDA_CENTRAL=:c""", {"c": a.agenda})
    if not ag:
        print(f"Agenda {a.agenda} não encontrada."); return 1
    x = ag[0]
    print(f"Agenda {x['CD_AGENDA_CENTRAL']} — {x['NM_PRESTADOR']} — {x['DT']} "
          f"{x['INI'][:2]}:{x['INI'][2:]}-{x['FIM'][:2]}:{x['FIM'][2:]}")
    print(f"   recurso atual: {x['CD_RECURSO_CENTRAL']}  ->  novo: {a.recurso}")
    if x["CD_RECURSO_CENTRAL"] == a.recurso:
        print("Já está nesse recurso. Nada a fazer."); return 0

    # conflito: outra agenda ATIVA no recurso destino, mesmo dia, horário sobreposto
    conf = fetch_all("""SELECT CD_AGENDA_CENTRAL, CD_PRESTADOR
                          FROM DBAMV.AGENDA_CENTRAL
                         WHERE CD_RECURSO_CENTRAL=:r AND DT_AGENDA=:d AND SN_ATIVO='S'
                           AND CD_AGENDA_CENTRAL<>:c
                           AND TO_NUMBER(TO_CHAR(HR_INICIO,'HH24MI')) < :fim
                           AND TO_NUMBER(TO_CHAR(HR_FIM,'HH24MI')) > :ini""",
                     {"r": a.recurso, "d": x["DT_AGENDA"], "c": a.agenda,
                      "ini": int(x["INI"]), "fim": int(x["FIM"])})
    if conf:
        print(f"RECUSADO: já há agenda ATIVA no recurso {a.recurso} nesse dia/horário: {conf}. "
              f"Desative-a antes (ou escolha outro recurso).")
        return 1

    if not a.sim:
        if input(f"\nTrocar a agenda {a.agenda} para o recurso {a.recurso}? (SIM): ").strip().upper() != "SIM":
            print("Cancelado."); return 1

    con = get_mv_connection()
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        cur.execute("UPDATE DBAMV.AGENDA_CENTRAL SET CD_RECURSO_CENTRAL=:r WHERE CD_AGENDA_CENTRAL=:c",
                    {"r": a.recurso, "c": a.agenda})
        con.commit()
        print(f"\nOK. Agenda {a.agenda} agora no recurso {a.recurso}. "
              f"(Reverter: rode com --recurso {x['CD_RECURSO_CENTRAL']}.)")
        return 0
    except Exception as e:
        con.rollback()
        print(f"\nFALHOU: {str(e).splitlines()[0]}"); return 1
    finally:
        cur.close(); con.close()


if __name__ == "__main__":
    sys.exit(main())
