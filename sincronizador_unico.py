an# ============================================================
# 🔄 SINCRONIZADOR ÚNICO DE PROCEDIMENTOS (CIC)
# Mantém Convenio / Empresa / Marca IGUAIS à Solicitação no SGC
# ============================================================

from conexao_sqlserver import get_sqlserver_connection
from conexao_mysql import get_mysql_connection


def sync_one_solicitacao(solicitacao_id, cic_list):
    print(f"🔄 Sincronizando Solicitação {solicitacao_id} | CICs: {cic_list}")

    if not cic_list:
        print("⚠ Nenhum CIC recebido. Nada para sincronizar.")
        return

    cic_placeholders = ",".join(["?"] * len(cic_list))

    SYNC_QUERY = f"""
    SELECT
        CCR_Isn AS SolicitacaoID,
        CIC_Isn AS SolicitacaoProcedID,
        CST_Data AS DataSolicitacao,
        PAC_cod AS PacienteID,
        PAC_nome AS PacienteNome,

        (
            SELECT CONCAT(
                COALESCE((SELECT TOP 1 FNE_DDD + FNE_NumFon 
                          FROM FoneCont WHERE FNE_Tipo = 1 
                          AND FNE_NumFon IS NOT NULL AND FNE_PAC_Cod = PAC_Cod), ''),
                ' / ',
                COALESCE((SELECT TOP 1 FNE_DDD + FNE_NumFon 
                          FROM FoneCont WHERE FNE_Tipo = 2 
                          AND FNE_NumFon IS NOT NULL AND FNE_PAC_Cod = PAC_Cod), '')
            )
        ) AS PacienteTelefone,

        Pro_cod AS ProcedimentoID,
        Pro_nome AS ProcedimentoNome,
        CIC_CPO_Cod AS Lateralidade,
        Med_cod AS MedicoCod,
        Med_nome AS MedicoNome,

        CON_Cod,
        CON_NomeFant,
        EMP_Cod,
        EMP_NomFan,
        EMP_Sigla

    FROM ConsultaProcCir
    JOIN ConsultaSolCirurgia ON CIC_CCR_Isn = CCR_Isn
    JOIN Consulta ON CST_Isn = CCR_CST_Isn
    LEFT JOIN AgendaExame ON AEX_Isn = CST_AEX_Isn
    LEFT JOIN Convenio ON CON_Cod = AEX_CON_Cod
    LEFT JOIN Empresa ON EMP_Cod = CST_EMP_Cod
    JOIN Paciente ON PAC_Cod = CST_PAC_Cod
    JOIN Medico ON MED_Cod = CST_MED_Cod
    JOIN Produto ON PRO_Cod = CIC_PRO_Cod

    WHERE CCR_Isn = ?
      AND CIC_Isn IN ({cic_placeholders})

    ORDER BY CIC_Isn;
    """

    sql_conn = mysql_conn = None
    try:
        sql_conn = get_sqlserver_connection()
        mysql_conn = get_mysql_connection()

        sql_cur = sql_conn.cursor()
        mysql_cur = mysql_conn.cursor()

        # ► Primeiro buscamos os valores corretos da solicitação já salva no SGC
        mysql_cur.execute("""
            SELECT ConvenioCod, ConvenioNome, EmpresaCod, EmpresaNome, Marca
            FROM solicitacoes
            WHERE SolicitacaoID = %s
            LIMIT 1
        """, (solicitacao_id,))
        
        row_sgc = mysql_cur.fetchone()

        if row_sgc:
            sgc_convenio_cod     = row_sgc[0]
            sgc_convenio_nome    = row_sgc[1]
            sgc_empresa_cod      = row_sgc[2]
            sgc_empresa_nome     = row_sgc[3]
            sgc_marca            = row_sgc[4]
        else:
            print("⚠ Solicitação não encontrada no SGC — usando dados do SQL Server.")
            sgc_convenio_cod = sgc_convenio_nome = None
            sgc_empresa_cod = sgc_empresa_nome = None
            sgc_marca = None

        # ► Sincronizamos apenas os CICs indicados
        params = [solicitacao_id] + cic_list
        sql_cur.execute(SYNC_QUERY, params)
        rows = sql_cur.fetchall()

        for row in rows:

            # ---------------------------
            # 🔧 TRATAMENTO E CORREÇÃO
            # ---------------------------
            data = (
                row[0],  # SolicitacaoID
                row[1],  # SolicitacaoProcedID
                row[2],  # DataSolicitacao
                str(row[3]).zfill(6) if row[3] else None,  # PacienteID
                row[4] or "",  # PacienteNome
                row[5] or "",  # Telefones

                row[6],  # ProcedimentoID
                row[7],  # ProcedimentoNome
                row[8],  # Lateralidade

                row[9],       # MedicoCod
                row[10] or "",# MedicoNome

                sgc_convenio_cod,   # <-- SEMPRE PUXA DO SGC
                sgc_convenio_nome,  # <-- SEMPRE PUXA DO SGC
                sgc_empresa_cod,    # <-- SEMPRE PUXA DO SGC
                sgc_empresa_nome,   # <-- SEMPRE PUXA DO SGC
                sgc_marca           # <-- SEMPRE PUXA DO SGC
            )

            mysql_cur.execute("""
                INSERT INTO solicitacoes (
                    SolicitacaoID, SolicitacaoProcedID, DataSolicitacao,
                    PacienteID, PacienteNome, PacienteTelefone,
                    ProcedimentoID, ProcedimentoNome, Lateralidade,
                    MedicoCod, MedicoNome, ConvenioCod, ConvenioNome,
                    EmpresaCod, EmpresaNome, Marca
                )
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE
                    ProcedimentoNome = VALUES(ProcedimentoNome),
                    Lateralidade = VALUES(Lateralidade),
                    MedicoNome = VALUES(MedicoNome),
                    ConvenioCod = VALUES(ConvenioCod),
                    ConvenioNome = VALUES(ConvenioNome),
                    EmpresaCod = VALUES(EmpresaCod),
                    EmpresaNome = VALUES(EmpresaNome),
                    Marca = VALUES(Marca);
            """, data)

        mysql_conn.commit()
        print(f"✅ CICs sincronizados com dados padronizados do SGC!")

    except Exception as e:
        print("❌ ERRO AO SINCRONIZAR:", e)
        if mysql_conn:
            mysql_conn.rollback()

    finally:
        if sql_conn: sql_conn.close()
        if mysql_conn: mysql_conn.close()
