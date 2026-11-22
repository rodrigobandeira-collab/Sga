"""Cria a etapa "Na Fila de Transplante" (StatusID 38). Idempotente.

Para a guia que aguarda na fila de transplante antes de seguir à autorização.

Fluxo de Cirurgias:
  - entra só a partir de Documentação (4);
  - sai só para Pré Autorização (5);
  - aparece na tela do Orientador (status_etapas_tela + menu 1802), logo
    depois de Documentação.

Os IDs fixos no código (historico._TOM_ETAPA, autorizacao.FASES_FLUXO etc.) usam
o 38 — por isso o ID é fixo aqui também.

    .venv/bin/python scripts/criar_status_fila_transplante.py          # mostra
    .venv/bin/python scripts/criar_status_fila_transplante.py --gravar # grava
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.utils.database import get_mysql_connection  # noqa: E402

STATUS_ID = 38
NOME = "Na Fila de Transplante"
MODO = "cirurgia"
DOCUMENTACAO = 4
PRE_AUTORIZACAO = 5
TELA = "autorizacao_orientador"
MENU_ORIENTADOR = 1802


def main(gravar):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM statusautorizacao WHERE StatusID = %s OR StatusNome = %s",
                    (STATUS_ID, NOME))
        existentes = cur.fetchall()
        outro = [r for r in existentes if r["StatusID"] != STATUS_ID or r["StatusNome"] != NOME]
        if outro:
            print(f"ABORTADO: conflito com {outro} — o ID {STATUS_ID} ou o nome já são de outra etapa.")
            return 1
        if not existentes:
            print(f"+ statusautorizacao {STATUS_ID} '{NOME}' ({MODO})")
            cur.execute("""INSERT INTO statusautorizacao (StatusID, StatusNome, StatusCategoria, Ativo)
                           VALUES (%s, %s, %s, 1)""", (STATUS_ID, NOME, MODO))

        for o, d in ((DOCUMENTACAO, STATUS_ID), (STATUS_ID, PRE_AUTORIZACAO)):
            cur.execute("""INSERT IGNORE INTO status_transicao (StatusOrigemID, StatusDestinoID, Modo)
                           VALUES (%s, %s, %s)""", (o, d, MODO))
            if cur.rowcount:
                print(f"+ transição {o} -> {d} ({MODO})")

        # Na tela do Orientador, logo depois de Documentação.
        cur.execute("SELECT Ordem FROM status_etapas_tela WHERE Tela = %s AND StatusID = %s",
                    (TELA, DOCUMENTACAO))
        r = cur.fetchone()
        ordem = (r["Ordem"] + 1) if r else 99
        cur.execute("SELECT 1 FROM status_etapas_tela WHERE Tela = %s AND StatusID = %s", (TELA, STATUS_ID))
        if not cur.fetchone():
            cur.execute("UPDATE status_etapas_tela SET Ordem = Ordem + 1 WHERE Tela = %s AND Ordem >= %s",
                        (TELA, ordem))
            cur.execute("INSERT INTO status_etapas_tela (Tela, StatusID, Ordem) VALUES (%s, %s, %s)",
                        (TELA, STATUS_ID, ordem))
            print(f"+ status_etapas_tela {TELA} ordem {ordem}")

        cur.execute("SELECT Ordem FROM menu_etapa_status WHERE MenuID = %s AND StatusID = %s",
                    (MENU_ORIENTADOR, DOCUMENTACAO))
        r = cur.fetchone()
        ordem = (r["Ordem"] + 1) if r else 99
        cur.execute("SELECT 1 FROM menu_etapa_status WHERE MenuID = %s AND StatusID = %s",
                    (MENU_ORIENTADOR, STATUS_ID))
        if not cur.fetchone():
            cur.execute("UPDATE menu_etapa_status SET Ordem = Ordem + 1 WHERE MenuID = %s AND Ordem >= %s",
                        (MENU_ORIENTADOR, ordem))
            cur.execute("INSERT INTO menu_etapa_status (MenuID, StatusID, Ordem) VALUES (%s, %s, %s)",
                        (MENU_ORIENTADOR, STATUS_ID, ordem))
            print(f"+ menu_etapa_status {MENU_ORIENTADOR} ordem {ordem}")

        if gravar:
            conn.commit()
            print("Gravado.")
        else:
            conn.rollback()
            print("Simulação — nada gravado. Rode com --gravar.")
        return 0
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    sys.exit(main("--gravar" in sys.argv))
