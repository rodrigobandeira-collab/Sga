"""Cria a etapa "Autorizado - Falta Guia MedSênior" (StatusID 39). Idempotente.

Na MedSênior o portal mostra "Autorização OK, pendente executante": o pedido foi aprovado, mas a guia
ainda não está liberada (falta o executante assumir / a senha). Só "Autorizado", com senha, é a guia
liberada. A automação (app/utils/medsenior_auto.py) põe a guia nesta etapa e a leva para Autorizada
quando o portal liberar.

Fluxo de Cirurgias:
  - entra de Em Análise (6);
  - sai para Autorizada (9), Autorizada Parcialmente (10), Negada (11), Pendente (7) e
    Tratando por outro sistema (37);
  - aparece nas telas de Autorização e Quimio e no menu 1801, logo antes de Autorizada.

    .venv/bin/python scripts/criar_status_falta_guia_medsenior.py          # mostra
    .venv/bin/python scripts/criar_status_falta_guia_medsenior.py --gravar # grava
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.utils.database import get_mysql_connection  # noqa: E402

STATUS_ID = 39
NOME = "Autorizado - Falta Guia MedSênior"
MODO = "cirurgia"
EM_ANALISE, AUTORIZADA = 6, 9
TRANSICOES = [(EM_ANALISE, STATUS_ID)] + [(STATUS_ID, d) for d in (9, 10, 11, 7, 37)]
TELAS = ("autorizacao", "quimio")
MENU = 1801


def _encaixar(cur, tabela, chave_col, chave, mostrar):
    """Põe a etapa logo antes de Autorizada na tela/menu (se a tela mostra Autorizada)."""
    cur.execute(f"SELECT Ordem FROM {tabela} WHERE {chave_col} = %s AND StatusID = %s", (chave, AUTORIZADA))
    r = cur.fetchone()
    if not r:
        return
    cur.execute(f"SELECT 1 FROM {tabela} WHERE {chave_col} = %s AND StatusID = %s", (chave, STATUS_ID))
    if cur.fetchone():
        return
    ordem = r["Ordem"]
    cur.execute(f"UPDATE {tabela} SET Ordem = Ordem + 1 WHERE {chave_col} = %s AND Ordem >= %s", (chave, ordem))
    cur.execute(f"INSERT INTO {tabela} ({chave_col}, StatusID, Ordem) VALUES (%s, %s, %s)", (chave, STATUS_ID, ordem))
    print(f"+ {tabela} {mostrar} ordem {ordem}")


def main(gravar):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("SELECT * FROM statusautorizacao WHERE StatusID = %s OR StatusNome = %s", (STATUS_ID, NOME))
        existentes = cur.fetchall()
        outro = [r for r in existentes if r["StatusID"] != STATUS_ID or r["StatusNome"] != NOME]
        if outro:
            print(f"ABORTADO: conflito com {outro} — o ID {STATUS_ID} ou o nome já são de outra etapa.")
            return 1
        if not existentes:
            print(f"+ statusautorizacao {STATUS_ID} '{NOME}' ({MODO})")
            cur.execute("""INSERT INTO statusautorizacao (StatusID, StatusNome, StatusCategoria, Ativo)
                           VALUES (%s, %s, %s, 1)""", (STATUS_ID, NOME, MODO))
        for o, d in TRANSICOES:
            cur.execute("""INSERT IGNORE INTO status_transicao (StatusOrigemID, StatusDestinoID, Modo)
                           VALUES (%s, %s, %s)""", (o, d, MODO))
            if cur.rowcount:
                print(f"+ transição {o} -> {d} ({MODO})")
        for tela in TELAS:
            _encaixar(cur, "status_etapas_tela", "Tela", tela, tela)
        _encaixar(cur, "menu_etapa_status", "MenuID", MENU, f"menu {MENU}")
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
