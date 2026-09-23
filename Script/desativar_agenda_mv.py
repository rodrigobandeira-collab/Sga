#!/usr/bin/env python3
"""Desativa (ou reativa) UMA agenda no MV — sem excluir.

Só marca AGENDA_CENTRAL.SN_ATIVO = 'N' (ou 'S' com --reativar). Não apaga nada e
é reversível. Recusa se a agenda tiver paciente marcado (aí seria preciso
transferir antes). Serve para liberar um dia específico (a agenda) sem mexer na
escala recorrente.

Uso:
    .venv/bin/python Script/desativar_agenda_mv.py --agenda 4015
    .venv/bin/python Script/desativar_agenda_mv.py --agenda 4015 --reativar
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
    ap.add_argument("--reativar", action="store_true", help="volta SN_ATIVO='S'")
    ap.add_argument("--sim", action="store_true", help="não perguntar")
    a = ap.parse_args()

    from conexao_mv import get_mv_connection, fetch_all

    ag = fetch_all("""SELECT ac.CD_AGENDA_CENTRAL, ac.CD_PRESTADOR, p.NM_PRESTADOR,
                             TO_CHAR(ac.DT_AGENDA,'DD/MM/YYYY') DT, ac.SN_ATIVO,
                             ac.CD_SETOR, ac.CD_RECURSO_CENTRAL,
                             (SELECT COUNT(*) FROM DBAMV.IT_AGENDA_CENTRAL i
                               WHERE i.CD_AGENDA_CENTRAL=ac.CD_AGENDA_CENTRAL
                                 AND i.CD_PACIENTE IS NOT NULL) OCUP
                        FROM DBAMV.AGENDA_CENTRAL ac
                        LEFT JOIN DBAMV.PRESTADOR p ON p.CD_PRESTADOR=ac.CD_PRESTADOR
                       WHERE ac.CD_AGENDA_CENTRAL=:c""", {"c": a.agenda})
    if not ag:
        print(f"Agenda {a.agenda} não encontrada."); return 1
    x = ag[0]
    novo = "S" if a.reativar else "N"
    print(f"Agenda {x['CD_AGENDA_CENTRAL']} — {x['NM_PRESTADOR']} — {x['DT']} — "
          f"setor {x['CD_SETOR']}/rec {x['CD_RECURSO_CENTRAL']}")
    print(f"   SN_ATIVO atual: {x['SN_ATIVO']}  ->  novo: {novo}   | pacientes marcados: {x['OCUP']}")

    if x["SN_ATIVO"] == novo:
        print("Já está nesse estado. Nada a fazer."); return 0
    if not a.reativar and x["OCUP"]:
        print("RECUSADO: a agenda tem paciente(s) marcado(s). Transfira antes de desativar.")
        return 1

    if not a.sim:
        acao = "REATIVAR" if a.reativar else "DESATIVAR"
        if input(f"\n{acao} a agenda {a.agenda}? (SIM): ").strip().upper() != "SIM":
            print("Cancelado."); return 1

    con = get_mv_connection()
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        cur.execute("UPDATE DBAMV.AGENDA_CENTRAL SET SN_ATIVO=:s WHERE CD_AGENDA_CENTRAL=:c",
                    {"s": novo, "c": a.agenda})
        con.commit()
        print(f"\nOK. Agenda {a.agenda} agora com SN_ATIVO='{novo}'. "
              f"(Reverter: rode com {'--reativar' if not a.reativar else 'sem --reativar'}.)")
        return 0
    except Exception as e:
        con.rollback()
        print(f"\nFALHOU: {str(e).splitlines()[0]}"); return 1
    finally:
        cur.close(); con.close()


if __name__ == "__main__":
    sys.exit(main())
