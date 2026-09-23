#!/usr/bin/env python3
"""Grava o endereço de um paciente na tabela ENDERECO_PACIENTE do MV.

Serve para pacientes criados antes da correção, cujo endereço ficou só nas
colunas da PACIENTE (a tela do MV lê de ENDERECO_PACIENTE). Lê o endereço que já
está na PACIENTE e o replica em ENDERECO_PACIENTE, como residencial (R) e padrão
(S). Não cria endereço duplicado: se o paciente já tiver um, não faz nada.

    .venv/bin/python Script/corrigir_endereco_paciente_mv.py --cd 26332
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
    ap.add_argument("--cd", required=True, type=int, help="CD_PACIENTE no MV")
    ap.add_argument("--sim", action="store_true", help="não perguntar")
    a = ap.parse_args()

    from conexao_mv import get_mv_connection, fetch_all

    # endereço que já está na PACIENTE
    pac = fetch_all("""SELECT NM_PACIENTE, DS_ENDERECO, NR_ENDERECO, NM_BAIRRO,
                              CD_CIDADE, NR_CEP, CD_PAIS
                         FROM DBAMV.PACIENTE WHERE CD_PACIENTE = :c""", {"c": a.cd})
    if not pac:
        print(f"Paciente {a.cd} não encontrado."); return 1
    p = pac[0]
    if not p["DS_ENDERECO"]:
        print(f"Paciente {a.cd} não tem endereço na PACIENTE — nada a copiar."); return 1

    ja = fetch_all("""SELECT COUNT(*) N FROM DBAMV.ENDERECO_PACIENTE
                       WHERE CD_PACIENTE = :c""", {"c": a.cd})
    if ja[0]["N"]:
        print(f"Paciente {a.cd} já tem endereço em ENDERECO_PACIENTE. Nada a fazer.")
        return 0

    print(f"Paciente {a.cd} ({p['NM_PACIENTE']})")
    print(f"   Endereço: {p['DS_ENDERECO']}, {p['NR_ENDERECO'] or 's/n'} - "
          f"{p['NM_BAIRRO']}  CEP {p['NR_CEP']}  (cidade {p['CD_CIDADE']})")
    if not a.sim and input("\nGravar em ENDERECO_PACIENTE? (SIM): ").strip().upper() != "SIM":
        print("Cancelado."); return 1

    conn = get_mv_connection()
    try:
        with conn.cursor() as cur:
            cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
            # CD_ENDERECO_PACIENTE NULL => a rotina INSERE endereço novo (gera a
            # sequência). Passar um código faria ela tentar ATUALIZAR (ORA-20997).
            cur.callproc("DBAMV.PKG_PACIENTE.PERSISTIRENDERECOPACIENTE", keyword_parameters={
                "CD_PACIENTE": a.cd,
                "NR_CEP": p["NR_CEP"],
                "DS_ENDERECO": p["DS_ENDERECO"],
                "NR_ENDERECO": p["NR_ENDERECO"],
                "NM_BAIRRO": p["NM_BAIRRO"],
                "CD_CIDADE": p["CD_CIDADE"],
                "CD_PAIS": p["CD_PAIS"] or 76,
                "TP_ENDERECO": "R",
                "SN_PADRAO": "S",
            })
        conn.commit()
        print("\nGRAVADO. Endereço criado em ENDERECO_PACIENTE.")
        return 0
    except Exception as e:
        conn.rollback()
        print(f"\nFALHOU: {str(e).splitlines()[0]}")
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
