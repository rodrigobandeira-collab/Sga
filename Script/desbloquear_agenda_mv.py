#!/usr/bin/env python3
"""Desbloqueia (ou bloqueia) os horários de UMA agenda no MV.

Marca IT_AGENDA_CENTRAL.SN_BLOQUEADO = 'N' (livre) ou 'S' (bloqueado) para todos
os horários da agenda. Não mexe em horário com paciente marcado. Reversível.
Serve para liberar uma agenda que existe mas está com os horários travados.

Uso:
    .venv/bin/python Script/desbloquear_agenda_mv.py --agenda 5012            # desbloqueia
    .venv/bin/python Script/desbloquear_agenda_mv.py --agenda 5012 --bloquear # volta a bloquear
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
    ap.add_argument("--bloquear", action="store_true", help="bloqueia em vez de desbloquear")
    ap.add_argument("--sim", action="store_true", help="não perguntar")
    a = ap.parse_args()

    from conexao_mv import get_mv_connection, fetch_all

    ag = fetch_all("""SELECT ac.CD_AGENDA_CENTRAL, p.NM_PRESTADOR, TO_CHAR(ac.DT_AGENDA,'DD/MM/YYYY') DT,
                             ac.CD_SETOR, ac.CD_RECURSO_CENTRAL, ac.SN_ATIVO,
                             (SELECT COUNT(*) FROM DBAMV.IT_AGENDA_CENTRAL i WHERE i.CD_AGENDA_CENTRAL=ac.CD_AGENDA_CENTRAL) TOT,
                             (SELECT COUNT(*) FROM DBAMV.IT_AGENDA_CENTRAL i WHERE i.CD_AGENDA_CENTRAL=ac.CD_AGENDA_CENTRAL AND i.SN_BLOQUEADO='S') BLOQ,
                             (SELECT COUNT(*) FROM DBAMV.IT_AGENDA_CENTRAL i WHERE i.CD_AGENDA_CENTRAL=ac.CD_AGENDA_CENTRAL AND i.CD_PACIENTE IS NOT NULL) OCUP
                        FROM DBAMV.AGENDA_CENTRAL ac
                        LEFT JOIN DBAMV.PRESTADOR p ON p.CD_PRESTADOR=ac.CD_PRESTADOR
                       WHERE ac.CD_AGENDA_CENTRAL=:c""", {"c": a.agenda})
    if not ag:
        print(f"Agenda {a.agenda} não encontrada."); return 1
    x = ag[0]
    novo = "S" if a.bloquear else "N"
    print(f"Agenda {x['CD_AGENDA_CENTRAL']} — {x['NM_PRESTADOR']} — {x['DT']} — "
          f"setor {x['CD_SETOR']}/rec {x['CD_RECURSO_CENTRAL']} (ativa={x['SN_ATIVO']})")
    print(f"   horários: {x['TOT']} | bloqueados: {x['BLOQ']} | com paciente: {x['OCUP']}")
    print(f"   ação: SN_BLOQUEADO -> '{novo}' ({'BLOQUEAR' if a.bloquear else 'LIBERAR'}) "
          f"nos horários SEM paciente")

    if x["SN_ATIVO"] != "S":
        print("AVISO: a agenda está inativa (SN_ATIVO<>'S'); mesmo desbloqueando, ela "
              "não aparece até ser reativada.")

    if not a.sim:
        if input(f"\nConfirmar? (SIM): ").strip().upper() != "SIM":
            print("Cancelado."); return 1

    con = get_mv_connection()
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        # só horários sem paciente (não mexe em quem já está marcado)
        cur.execute("""UPDATE DBAMV.IT_AGENDA_CENTRAL
                          SET SN_BLOQUEADO=:s
                        WHERE CD_AGENDA_CENTRAL=:c AND CD_PACIENTE IS NULL""",
                    {"s": novo, "c": a.agenda})
        n = cur.rowcount
        con.commit()
        print(f"\nOK. {n} horário(s) com SN_BLOQUEADO='{novo}'. "
              f"(Reverter: rode com {'--bloquear' if not a.bloquear else 'sem --bloquear'}.)")
        return 0
    except Exception as e:
        con.rollback()
        print(f"\nFALHOU: {str(e).splitlines()[0]}"); return 1
    finally:
        cur.close(); con.close()


if __name__ == "__main__":
    sys.exit(main())
