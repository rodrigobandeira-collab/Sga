"""Cria a etapa "Tratando por outro sistema" (StatusID 37). Idempotente.

Para a guia que está sendo conduzida fora do SGA: sai do fluxo como as
encerradas (não conta como parada, não dispara régua), mas pode voltar para
Documentação se o tratamento retornar para cá.

Fluxo de Cirurgias:
  - toda etapa em andamento pode ir para ela;
  - ela volta só para Documentação (4), como Não Realizará e Desistência;
  - aparece na tela do Orientador (status_etapas_tela + menu 1802), logo
    depois de Não Realizará.

Os IDs fixos no código (historico.STATUS_FINAIS, regua.TERMINAIS etc.) usam o
37 — por isso o ID é fixo aqui também.

    .venv/bin/python scripts/criar_status_outro_sistema.py          # mostra
    .venv/bin/python scripts/criar_status_outro_sistema.py --gravar # grava
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.utils.database import get_mysql_connection  # noqa: E402

STATUS_ID = 37
NOME = "Tratando por outro sistema"
MODO = "cirurgia"
VOLTA_PARA = 4                       # Documentação
# Etapas de onde NÃO se vai para ela: já terminaram, ou é ela mesma.
SEM_SAIDA = {15, 16, 17, 18, 24, STATUS_ID}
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

        # Origens: etapas usadas no fluxo de cirurgias (têm transição ou tela).
        cur.execute("""SELECT DISTINCT StatusOrigemID AS id FROM status_transicao WHERE Modo = %s
                       UNION SELECT DISTINCT StatusDestinoID FROM status_transicao WHERE Modo = %s
                       UNION SELECT DISTINCT StatusID FROM status_etapas_tela
                              WHERE Tela IN ('autorizacao', 'autorizacao_orientador',
                                             'autorizacao_sus', 'autorizacao_sus_orientador')""",
                    (MODO, MODO))
        origens = sorted({r["id"] for r in cur.fetchall()} - SEM_SAIDA)
        novas = [(o, STATUS_ID) for o in origens] + [(STATUS_ID, VOLTA_PARA)]
        for o, d in novas:
            cur.execute("""INSERT IGNORE INTO status_transicao (StatusOrigemID, StatusDestinoID, Modo)
                           VALUES (%s, %s, %s)""", (o, d, MODO))
            if cur.rowcount:
                print(f"+ transição {o} -> {d} ({MODO})")

        # Na tela do Orientador, logo depois de Não Realizará (17).
        cur.execute("SELECT Ordem FROM status_etapas_tela WHERE Tela = %s AND StatusID = 17", (TELA,))
        r = cur.fetchone()
        ordem = (r["Ordem"] + 1) if r else 99
        cur.execute("SELECT 1 FROM status_etapas_tela WHERE Tela = %s AND StatusID = %s", (TELA, STATUS_ID))
        if not cur.fetchone():
            cur.execute("UPDATE status_etapas_tela SET Ordem = Ordem + 1 WHERE Tela = %s AND Ordem >= %s",
                        (TELA, ordem))
            cur.execute("INSERT INTO status_etapas_tela (Tela, StatusID, Ordem) VALUES (%s, %s, %s)",
                        (TELA, STATUS_ID, ordem))
            print(f"+ status_etapas_tela {TELA} ordem {ordem}")

        cur.execute("SELECT Ordem FROM menu_etapa_status WHERE MenuID = %s AND StatusID = 17",
                    (MENU_ORIENTADOR,))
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
