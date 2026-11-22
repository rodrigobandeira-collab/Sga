"""Cancela vagas do MV, uma a uma, pelo código.

Diferente de `cancelar_vagas_duplicadas.py`, aqui não há critério nenhum: as
vagas são as que você nomear. É para o caso em que alguém já decidiu quais saem
— desfazer um ensaio, limpar uma marcação errada — e quer que o SGA faça o
cancelamento pela rotina do MV em vez de à mão.

Cancela pelo PRC_EXCLUIR_AGD_WEB, a mesma rotina da tela do MV: além de liberar
a vaga ela solta os equipamentos e os pendentes de pedido. Um UPDATE à mão em
IT_AGENDA_CENTRAL deixaria esse rastro para trás.

NÃO MEXE NO SGA. É de propósito: quem devolve a solicitação para a fila é o
sincronizador, ao perceber que a vaga não é mais do paciente (ver
app/utils/retorno_exame_mv.py). Mexer aqui também esconderia se esse caminho
está funcionando.

USO
---
    .venv/bin/python scripts/cancelar_vaga_mv.py --vaga 2104801 --vaga 2099081
    .venv/bin/python scripts/cancelar_vaga_mv.py --vaga 2104801 --aplicar
    .venv/bin/python scripts/cancelar_vaga_mv.py --paciente 5566 --aplicar
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

MOTIVO = "SGA: CANCELAMENTO SOLICITADO"


def descrever(slots=None, paciente=None):
    """O que são essas vagas, para conferir antes de cancelar."""
    from conexao_mv import fetch_all
    if paciente:
        return fetch_all("""
            SELECT it.CD_IT_AGENDA_CENTRAL SLOT, it.CD_PACIENTE PACIENTE,
                   pac.NM_PACIENTE NOME, TO_CHAR(ac.DT_AGENDA,'DD/MM/YYYY') DIA,
                   TO_CHAR(it.HR_AGENDA,'HH24:MI') HR,
                   ia.DS_ITEM_AGENDAMENTO EXAME,
                   CASE WHEN ac.DT_AGENDA < TRUNC(SYSDATE) THEN 'S' ELSE 'N' END PASSADO
              FROM DBAMV.IT_AGENDA_CENTRAL it
              JOIN DBAMV.AGENDA_CENTRAL ac ON ac.CD_AGENDA_CENTRAL = it.CD_AGENDA_CENTRAL
              LEFT JOIN DBAMV.PACIENTE pac ON pac.CD_PACIENTE = it.CD_PACIENTE
              LEFT JOIN DBAMV.ITEM_AGENDAMENTO ia
                     ON ia.CD_ITEM_AGENDAMENTO = it.CD_ITEM_AGENDAMENTO
             WHERE it.CD_PACIENTE = :pac AND ac.DT_AGENDA >= TRUNC(SYSDATE)
             ORDER BY ac.DT_AGENDA, it.HR_AGENDA
        """, {"pac": int(paciente)})

    binds = {f"s{i}": int(v) for i, v in enumerate(slots)}
    lista = ", ".join(f":{k}" for k in binds)
    return fetch_all(f"""
        SELECT it.CD_IT_AGENDA_CENTRAL SLOT, it.CD_PACIENTE PACIENTE,
               pac.NM_PACIENTE NOME, TO_CHAR(ac.DT_AGENDA,'DD/MM/YYYY') DIA,
               TO_CHAR(it.HR_AGENDA,'HH24:MI') HR,
               ia.DS_ITEM_AGENDAMENTO EXAME,
               CASE WHEN ac.DT_AGENDA < TRUNC(SYSDATE) THEN 'S' ELSE 'N' END PASSADO
          FROM DBAMV.IT_AGENDA_CENTRAL it
          JOIN DBAMV.AGENDA_CENTRAL ac ON ac.CD_AGENDA_CENTRAL = it.CD_AGENDA_CENTRAL
          LEFT JOIN DBAMV.PACIENTE pac ON pac.CD_PACIENTE = it.CD_PACIENTE
          LEFT JOIN DBAMV.ITEM_AGENDAMENTO ia
                 ON ia.CD_ITEM_AGENDAMENTO = it.CD_ITEM_AGENDAMENTO
         WHERE it.CD_IT_AGENDA_CENTRAL IN ({lista})
         ORDER BY it.CD_IT_AGENDA_CENTRAL
    """, binds)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vaga", type=int, action="append", dest="vagas",
                    help="CD_IT_AGENDA_CENTRAL (pode repetir)")
    ap.add_argument("--paciente", type=int, help="todas as vagas futuras do paciente")
    ap.add_argument("--aplicar", action="store_true", help="cancela de verdade")
    args = ap.parse_args()

    if not args.vagas and not args.paciente:
        ap.error("informe --vaga (uma ou mais) ou --paciente")

    linhas = descrever(args.vagas, args.paciente)
    if not linhas:
        print("Nenhuma vaga encontrada.")
        return

    print(f"{len(linhas)} vaga(s):\n")
    for r in linhas:
        vazia = r["PACIENTE"] is None
        aviso = ("  <- vaga já está vazia" if vazia
                 else "  <- já passou, o MV não cancela" if r["PASSADO"] == "S" else "")
        print(f"  vaga {int(r['SLOT']):>9}  {r['DIA']} {r['HR']}  "
              f"{str(r['NOME'] or '(vazia)')[:26]:<26} "
              f"{str(r['EXAME'] or '')[:34]:<34}{aviso}")

    if not args.aplicar:
        print("\nNada foi cancelado. Rode com --aplicar para cancelar.")
        return

    from app import create_app
    from app.utils.mv_agenda_exame import _desfazer_vaga
    from conexao_mv import get_mv_connection

    app = create_app()
    with app.test_request_context():
        con = get_mv_connection()
        cur = con.cursor()
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        saiu, ficou = [], []
        for r in linhas:
            slot = int(r["SLOT"])
            if r["PACIENTE"] is None:
                ficou.append((slot, "já estava vazia"))
                continue
            try:
                ok, codigo = _desfazer_vaga(cur, slot, MOTIVO)
            except Exception as e:
                ok, codigo = False, str(e).splitlines()[0]
            if ok:
                saiu.append(slot)
            else:
                ficou.append((slot, f"retorno {codigo}"
                                    + (" (vaga no passado)" if codigo == "D" else "")))
        con.commit()
        cur.close()
        con.close()

    print(f"\n{len(saiu)} cancelada(s): {saiu}")
    for slot, motivo in ficou:
        print(f"  NÃO saiu {slot}: {motivo}")
    if saiu:
        print("\nO SGA devolve essas solicitações para a fila na próxima passada do "
              "sincronizador (até 5 min). Se nada voltar, confira se o serviço "
              "sgc-sync-exames está rodando o código novo.")


if __name__ == "__main__":
    main()
