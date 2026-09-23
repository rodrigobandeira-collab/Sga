"""Completa as escalas dos equipamentos de oftalmologia no MV.

Por que existe: as 120 escalas dos recursos 18–27 foram criadas por SQL, e a
tela do MV grava, junto com a escala, três coisas que o INSERT direto não
gravou — sem elas a rotina de geração não produz agenda nenhuma:

  ESCALA_CENTRAL_HORARIO      uma linha por posição do dia (origem dos horários)
  ESCALA_CENTRAL_CONVENIO     convênios que aquela escala atende
  ESCALA_CENTRAL_ITEM_AGENDA  exames que podem ser marcados nela

O molde é a escala 108 (EXAMES OFTALMOLOGICOS 01 L2), que já funciona: mesma
lista de convênios, horários com 1 vaga e visualização 'B'. Os itens saem de
ITEM_AGENDAMENTO_RECURSO — ou seja, os exames já vinculados àquele aparelho.

É repetível: pula escala que já tem as linhas. Não gera agenda — a geração
continua sendo pela tela do MV, com o usuário de vocês.

Uso:
    export LD_LIBRARY_PATH="/home/administrador/www/Repasse Médico/instantclient-basic-linux.x64-23.26.1.0.0/instantclient_23_26"
    .venv/bin/python scripts/completar_escalas_equipamentos.py
"""
import datetime
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from dotenv import load_dotenv

load_dotenv(BASE / ".env")

from conexao_mv import get_mv_connection  # noqa: E402

ESCALA_MOLDE = 108          # sala de exames da L2, escala que já gera agenda
RECURSO_INI, RECURSO_FIM = 18, 27


def main():
    conn = get_mv_connection()
    cur = conn.cursor()

    cur.execute("""SELECT CD_CONVENIO, QT_ATENDIMENTO FROM DBAMV.ESCALA_CENTRAL_CONVENIO
                    WHERE CD_ESCALA_CENTRAL = :e""", e=ESCALA_MOLDE)
    convenios = cur.fetchall()

    cur.execute("""SELECT CD_ESCALA_CENTRAL, CD_RECURSO_CENTRAL, QT_HORARIO, HR_INICIO, HR_FIM
                     FROM DBAMV.ESCALA_CENTRAL
                    WHERE CD_RECURSO_CENTRAL BETWEEN :a AND :b
                    ORDER BY CD_RECURSO_CENTRAL, TP_DIA_SEMANA, HR_INICIO""",
                a=RECURSO_INI, b=RECURSO_FIM)
    escalas = cur.fetchall()
    print(f"escalas: {len(escalas)} | convênios por escala: {len(convenios)}")

    n_hor = n_conv = n_item = 0
    for esc, rec, qth, hi, hf in escalas:
        passo = int((hf - hi).total_seconds() / 60 / qth)

        cur.execute("SELECT COUNT(*) FROM DBAMV.ESCALA_CENTRAL_HORARIO WHERE CD_ESCALA_CENTRAL = :e", e=esc)
        if cur.fetchone()[0] == 0:
            cur.executemany("""INSERT INTO DBAMV.ESCALA_CENTRAL_HORARIO
                               (CD_ESCALA_CENTRAL, HR_HORARIO, QT_VAGAS, TP_VISUALIZACAO)
                               VALUES (:1, :2, 1, 'B')""",
                            [(esc, hi + datetime.timedelta(minutes=passo * i)) for i in range(qth)])
            n_hor += qth

        cur.execute("SELECT COUNT(*) FROM DBAMV.ESCALA_CENTRAL_CONVENIO WHERE CD_ESCALA_CENTRAL = :e", e=esc)
        if cur.fetchone()[0] == 0:
            cur.executemany("""INSERT INTO DBAMV.ESCALA_CENTRAL_CONVENIO
                               (CD_ESCALA_CENTRAL, CD_CONVENIO, QT_ATENDIMENTO)
                               VALUES (:1, :2, :3)""",
                            [(esc, c, q) for c, q in convenios])
            n_conv += len(convenios)

        cur.execute("""INSERT INTO DBAMV.ESCALA_CENTRAL_ITEM_AGENDA
                         (CD_ESCALA_CENTRAL, CD_ITEM_AGENDAMENTO)
                       SELECT :e, r.CD_ITEM_AGENDAMENTO
                         FROM DBAMV.ITEM_AGENDAMENTO_RECURSO r
                        WHERE r.CD_RECURSO_CENTRAL = :rec
                          AND r.CD_ITEM_AGENDAMENTO NOT IN
                              (SELECT CD_ITEM_AGENDAMENTO FROM DBAMV.ESCALA_CENTRAL_ITEM_AGENDA
                                WHERE CD_ESCALA_CENTRAL = :e)""", e=esc, rec=rec)
        n_item += cur.rowcount

    conn.commit()
    print(f"horários criados: {n_hor} | convênios: {n_conv} | itens: {n_item}")

    cur.execute("""SELECT e.CD_RECURSO_CENTRAL, rc.DS_RECURSO_CENTRAL,
                          COUNT(DISTINCT e.CD_ESCALA_CENTRAL),
                          SUM((SELECT COUNT(*) FROM DBAMV.ESCALA_CENTRAL_HORARIO h
                                WHERE h.CD_ESCALA_CENTRAL = e.CD_ESCALA_CENTRAL)),
                          MIN((SELECT COUNT(*) FROM DBAMV.ESCALA_CENTRAL_CONVENIO c
                                WHERE c.CD_ESCALA_CENTRAL = e.CD_ESCALA_CENTRAL)),
                          MIN((SELECT COUNT(*) FROM DBAMV.ESCALA_CENTRAL_ITEM_AGENDA i
                                WHERE i.CD_ESCALA_CENTRAL = e.CD_ESCALA_CENTRAL))
                     FROM DBAMV.ESCALA_CENTRAL e
                     JOIN DBAMV.RECURSO_CENTRAL rc ON rc.CD_RECURSO_CENTRAL = e.CD_RECURSO_CENTRAL
                    WHERE e.CD_RECURSO_CENTRAL BETWEEN :a AND :b
                    GROUP BY e.CD_RECURSO_CENTRAL, rc.DS_RECURSO_CENTRAL
                    ORDER BY 1""", a=RECURSO_INI, b=RECURSO_FIM)
    for r in cur.fetchall():
        print(f"  recurso {r[0]:>2} {r[1]:<30} {r[2]:>2} escalas · {r[3]:>4} horários "
              f"· {r[4]} convênios · {r[5]} itens")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
