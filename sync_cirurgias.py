# sync_cirurgias.py
import time
from datetime import datetime
from conexao_mysql import get_mysql_connection
from conexao_sqlserver import get_sqlserver_connection


def log(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}")


def sync_cirurgias():
    log("🔄 Iniciando sincronização de cirurgias...")

    sql = None
    mysql = None

    try:
        sql = get_sqlserver_connection()
        mysql = get_mysql_connection()

        cur_sql = sql.cursor()
        cur_mysql = mysql.cursor()

        # Buscar solicitações no SGC com CirurgiaISN preenchido
        cur_mysql.execute("""
            SELECT SolicitacaoID, CirurgiaISN
            FROM solicitacoes
            WHERE CirurgiaISN IS NOT NULL
        """)
        solicitacoes = cur_mysql.fetchall()

        if not solicitacoes:
            log("Nenhuma solicitação com CirurgiaISN encontrada.")
            return

        for sol_id, cir_isn in solicitacoes:

            # Buscar cirurgia no SQL Server
            cur_sql.execute("""
                SELECT 
                    CIR_Data,
                    CIR_IniPrev,
                    CIR_FimPrev
                FROM Cirurgia
                WHERE CIR_Num = ?
            """, (cir_isn,))

            row = cur_sql.fetchone()

            if not row:
                log(f"⚠ Cirurgia {cir_isn} não encontrada no SQL Server (Solicitação {sol_id}).")
                continue

            data_cirurgia, hora_ini, hora_fim = row

            # Converter apenas a DataCirurgia para datetime
            mysql_data = data_cirurgia if isinstance(data_cirurgia, datetime) else None

            # Atualizar no MySQL
            cur_mysql.execute("""
                UPDATE solicitacoes
                SET 
                    DataCirurgia = %s,
                    CIR_HoraIni = %s,
                    CIR_HoraFim = %s,
                    data_sincronizacao = NOW()
                WHERE SolicitacaoID = %s
            """, (
                mysql_data,
                hora_ini,
                hora_fim,
                sol_id
            ))

            mysql.commit()

            log(f"✔ Atualizado SolicitacaoID {sol_id} — CIR {cir_isn}")

    except Exception as e:
        log(f"❌ ERRO: {e}")

    finally:
        if sql: sql.close()
        if mysql: mysql.close()


if __name__ == "__main__":
    while True:
        sync_cirurgias()
        log("⏳ Aguardando 5 minutos para nova atualização...\n")
        time.sleep(300)
