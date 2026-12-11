"""Cria a etapa "Cirurgia Suspensa" (StatusID 40). Idempotente.

Pedido de 10/12/2026: o "Suspender cirurgia" do mapa cirúrgico suspende o aviso
no MV e leva a guia para esta etapa.

  - entra SÓ pela suspensão (central.cirurgia_acao_mv → mv_status_cirurgia.suspender_guias):
    nenhuma transição do status_transicao aponta para o 40;
  - sai para Documentação (4) ou Desistência (24) pelo "Enviar para", ou
    "Reagendar cirurgia", que é o mesmo agendar da Liberada (cria aviso novo no MV
    e leva a Cirurgia Agendada);
  - Geral (Fluxo Geral, fases do NEOH): sai para SOLICITADO (1) ou CANCELADO (16),
    ou reagenda;
  - aparece na tela do Orientador (status_etapas_tela + menu 1802), logo depois
    de Cirurgia Agendada;
  - prazo de alerta de 24 h (configuracoes_tempo), como a Liberada.

Os IDs fixos no código (historico._TOM_ETAPA, autorizacao.FASES_FLUXO,
fluxo_geral.ETAPAS, config_v2.js, quimio._POR_STATUS) usam o 40 — por isso o ID
é fixo aqui também.

    .venv/bin/python scripts/criar_status_cirurgia_suspensa.py          # mostra
    .venv/bin/python scripts/criar_status_cirurgia_suspensa.py --gravar # grava
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.utils.database import get_mysql_connection  # noqa: E402

STATUS_ID = 40
NOME = "Cirurgia Suspensa"
MODO = "cirurgia"
AGENDADA = 14
SAIDAS = (4, 24)              # Documentação, Desistência
SAIDAS_GERAL = (1, 16)        # SOLICITADO, CANCELADO (fases do NEOH)
TELA = "autorizacao_orientador"
MENU_ORIENTADOR = 1802
PRAZO_HORAS = 24


def _depois_de(cur, tabela, chave, valor_chave, ref):
    cur.execute(f"SELECT Ordem FROM {tabela} WHERE {chave} = %s AND StatusID = %s", (valor_chave, ref))
    r = cur.fetchone()
    ordem = (r["Ordem"] + 1) if r else 99
    cur.execute(f"SELECT 1 FROM {tabela} WHERE {chave} = %s AND StatusID = %s", (valor_chave, STATUS_ID))
    if cur.fetchone():
        return
    cur.execute(f"UPDATE {tabela} SET Ordem = Ordem + 1 WHERE {chave} = %s AND Ordem >= %s", (valor_chave, ordem))
    cur.execute(f"INSERT INTO {tabela} ({chave}, StatusID, Ordem) VALUES (%s, %s, %s)",
                (valor_chave, STATUS_ID, ordem))
    print(f"+ {tabela} {valor_chave} ordem {ordem}")


def main(gravar):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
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

        for d in SAIDAS:
            cur.execute("""INSERT IGNORE INTO status_transicao (StatusOrigemID, StatusDestinoID, Modo)
                           VALUES (%s, %s, %s)""", (STATUS_ID, d, MODO))
            if cur.rowcount:
                print(f"+ transição {STATUS_ID} -> {d} ({MODO})")
        cur.execute("SHOW TABLES LIKE 'status_transicao_geral'")
        if cur.fetchone():
            for d in SAIDAS_GERAL:
                cur.execute("""INSERT IGNORE INTO status_transicao_geral (StatusOrigemID, StatusDestinoID, Usos)
                               VALUES (%s, %s, 0)""", (STATUS_ID, d))
                if cur.rowcount:
                    print(f"+ transição Geral {STATUS_ID} -> {d}")

        _depois_de(cur, "status_etapas_tela", "Tela", TELA, AGENDADA)
        _depois_de(cur, "menu_etapa_status", "MenuID", MENU_ORIENTADOR, AGENDADA)

        cur.execute("SELECT 1 FROM configuracoes_tempo WHERE Chave = 'alerta' AND StatusID = %s", (STATUS_ID,))
        if not cur.fetchone():
            cur.execute("""INSERT INTO configuracoes_tempo (Chave, StatusID, Valor, AtualizadoPor)
                           VALUES ('alerta', %s, %s, 'Criação da etapa')""", (STATUS_ID, PRAZO_HORAS))
            print(f"+ prazo de alerta {PRAZO_HORAS} h")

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
