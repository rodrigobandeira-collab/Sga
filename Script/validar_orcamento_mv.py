#!/usr/bin/env python3
"""Valida a gravação de orçamento no MV — SEM gravar de verdade (faz ROLLBACK).

Executa a MESMA sequência que a tela usa (ATRIBUI_EMPRESA + sequência +
INSERT no cabeçalho VAL_PROC_ORCAMENTO + INSERT nos itens ITVAL_PROC_ORCAMENTO)
com dados reais, e no fim faz ROLLBACK: nada fica gravado. Serve para confirmar,
de ponta a ponta, que o INSERT funciona (colunas, tipos, sequência, triggers,
constraints) ANTES de ligar SGC_ORCAMENTO_MV=1.

Uso:
    .venv/bin/python Script/validar_orcamento_mv.py
    .venv/bin/python Script/validar_orcamento_mv.py --convenio 39 --pro 31501010 --valor 304.50
    .venv/bin/python Script/validar_orcamento_mv.py --commit   # grava DE VERDADE (pede confirmação)

Por padrão NÃO grava (rollback). --commit grava e pede "SIM" antes.
"""
import argparse
import os
import sys
from datetime import date, timedelta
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

EMPRESA = 1


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--convenio", type=int, default=39, help="CD_CONVENIO (padrão 39)")
    ap.add_argument("--pro", default="31501010", help="CD_PRO_FAT do item (padrão TRANSPLANTE DE CORNEA)")
    ap.add_argument("--valor", type=float, default=304.50, help="valor do item")
    ap.add_argument("--paciente", type=int, default=None, help="CD_PACIENTE (opcional)")
    ap.add_argument("--commit", action="store_true", help="grava de verdade (pede confirmação)")
    a = ap.parse_args()

    from conexao_mv import get_mv_connection

    con = get_mv_connection()
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [EMPRESA])
        cur.execute("SELECT DBAMV.SEQ_VAL_PROC_ORCAMENTO.NEXTVAL FROM DUAL")
        cd = int(cur.fetchone()[0])
        print(f"Sequência gerou CD_VAL_PROC_ORCAMENTO = {cd}")

        cur.execute("""
            INSERT INTO DBAMV.VAL_PROC_ORCAMENTO (
              CD_VAL_PROC_ORCAMENTO, DT_REFERENCIA, CD_PACIENTE, NM_PACIENTE,
              NR_TELEFONE, EMAIL, CD_CONVENIO, TP_ATENDIMENTO, CD_PRESTADOR,
              FORMA_PAGAMENTO, DT_VALIDADE_ORCAMENTO, DS_ESPECIFICACAO
            ) VALUES (
              :cd, SYSDATE, :cd_paciente, :nm_paciente,
              :nr_telefone, :email, :cd_convenio, :tp_atendimento, :cd_prestador,
              :forma_pagamento, :dt_validade, :ds_especificacao)
        """, {
            "cd": cd, "cd_paciente": a.paciente, "nm_paciente": "TESTE VALIDACAO ORCAMENTO",
            "nr_telefone": "81999999999", "email": None, "cd_convenio": a.convenio,
            "tp_atendimento": "I", "cd_prestador": None, "forma_pagamento": "PIX",
            "dt_validade": date.today() + timedelta(days=30),
            "ds_especificacao": "Validação automática — será desfeita (rollback).",
        })
        print("INSERT cabeçalho OK")

        cur.execute("""
            INSERT INTO DBAMV.ITVAL_PROC_ORCAMENTO (
              CD_VAL_PROC_ORCAMENTO, CD_PRO_FAT, QTDE, VL_PRO_FAT, VL_PORTE
            ) VALUES (:cd, :cd_pro_fat, :qtde, :vl_pro_fat, :vl_porte)
        """, {"cd": cd, "cd_pro_fat": a.pro, "qtde": 1, "vl_pro_fat": a.valor, "vl_porte": 0})
        print("INSERT item OK")

        if a.commit:
            if input("\nGRAVAR DE VERDADE? (SIM): ").strip().upper() != "SIM":
                con.rollback()
                print("Cancelado — rollback.")
                return 1
            con.commit()
            print(f"\nGRAVADO. Orçamento {cd} criado no MV.")
            return 0

        con.rollback()
        print("\nOK — INSERTs executaram sem erro. ROLLBACK feito, nada foi gravado.")
        print("Pode ligar SGC_ORCAMENTO_MV=1 no .env e reiniciar o serviço.")
        return 0
    except Exception as e:
        con.rollback()
        print(f"\nFALHOU: {str(e).splitlines()[0]}")
        return 1
    finally:
        cur.close()
        con.close()


if __name__ == "__main__":
    sys.exit(main())
