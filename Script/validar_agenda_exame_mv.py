#!/usr/bin/env python3
"""Valida o agendamento de exame no MV (AGENDA_CENTRAL).

Modo padrão (SEGURO, não grava nada): mapeia o exame -> item de agendamento,
acha um horário livre real e mostra o que SERIA agendado. Não chama a procedure.

Modo --commit: agenda DE VERDADE um exame (pede confirmação "SIM"), usando a
procedure oficial PKG_AGENDAMENTO_WEB.PRC_CONCLUI_AGENDAMENTO_WEB, e mostra como
cancelar. Use só para o teste controlado, com um paciente de teste.

Uso:
    .venv/bin/python Script/validar_agenda_exame_mv.py --tipo IMAGEM --codigo 521 --paciente 26091
    .venv/bin/python Script/validar_agenda_exame_mv.py --tipo IMAGEM --codigo 521 --paciente 26091 --commit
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
    ap.add_argument("--tipo", default="IMAGEM", help="TipoExame (IMAGEM/LABORATORIO)")
    ap.add_argument("--codigo", default="521", help="CodigoExame do SGC (= CD_EXA_RX/CD_EXA_LAB)")
    ap.add_argument("--paciente", type=int, required=True, help="CD_PACIENTE no MV")
    ap.add_argument("--solicitante", type=int, default=None,
                    help="CD_PRESTADOR do médico solicitante (opcional)")
    ap.add_argument("--commit", action="store_true", help="agenda de verdade (pede confirmação)")
    a = ap.parse_args()

    from app.utils import mv_agenda_exame as A

    res = A.agendas_livres(a.tipo, a.codigo)
    item = res["item"]
    if not item:
        print(f"Exame {a.tipo}/{a.codigo}: sem item de agendamento no MV.")
        return 1
    print(f"Exame: {item['ds_item']}  (item {item['cd_item_agendamento']}, tp {item['tp_item']})")
    if not res["agendas"]:
        print("Sem horários livres nos próximos dias.")
        return 1

    ag = res["agendas"][0]
    d = ag["datas"][0]
    h = d["horarios"][0]
    print(f"Agenda: {ag['agenda_nome']} (setor {ag['setor']}/rec {ag['recurso']})")
    print(f"Primeiro horário livre: {d['data_fmt']} {h['hora']}  "
          f"(agenda {d['agenda_central']}, slot {h['slot_id']})")

    if not a.commit:
        print("\nDRY-RUN — nada foi agendado. Rode com --commit para o teste real.")
        return 0

    print(f"\nVAI AGENDAR paciente {a.paciente} em {d['data_fmt']} {h['hora']} (de verdade).")
    if input("Confirmar? (SIM): ").strip().upper() != "SIM":
        print("Cancelado.")
        return 1

    # liga temporariamente a gravação só para este processo
    os.environ["SGC_AGENDA_EXAME_MV"] = "1"
    ok, msg = A.agendar(
        cd_paciente=a.paciente,
        cd_item_agendamento=item["cd_item_agendamento"],
        tp_item=item["tp_item"],
        cd_agenda_central=d["agenda_central"],
        slot_id=h["slot_id"],
        cd_prestador_solicitante=a.solicitante,
    )
    print(("OK: " if ok else "FALHOU: ") + msg)

    if ok:
        # Dump do registro criado, para comparar com um agendamento real do MV e
        # ver o que a procedure preencheu (convênio/plano/atendimento/solicitante).
        from conexao_mv import fetch_all
        row = fetch_all("SELECT * FROM DBAMV.IT_AGENDA_CENTRAL WHERE CD_IT_AGENDA_CENTRAL = :s",
                        {"s": h["slot_id"]})
        print("\n--- registro criado (IT_AGENDA_CENTRAL, campos preenchidos) ---")
        if row:
            for k, v in row[0].items():
                if v is not None:
                    print(f"   {k} = {v}")
        chaves = ["CD_CONVENIO", "CD_CON_PLA", "CD_ATENDIMENTO", "CD_PRESTADOR_SOLICITANTE"]
        faltando = [k for k in chaves if not row or row[0].get(k) is None]
        print("\nCampos-chave AUSENTES (precisam ser preenchidos):",
              faltando or "nenhum — completo!")
        print("\nConfira no MV e cancele o teste se necessário "
              "(PKG_AGENDAMENTO_WEB.PRC_EXCLUIR_AGD_WEB ou pela tela de agenda do MV).")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
