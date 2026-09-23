select
    Distinct CIR_Data AS 'Data',
    PAC_Cod AS 'Prontuário',
    PAC_nome 'Paciente',
    CON_NomeFant AS 'Convenio',
    CASE
        When CIR_Status = 'A' Then 'Agendado'
        When CIR_Status = 'C' Then 'Confirmado'
        When CIR_Status = 'X' Then 'Cancelado'
        When CIR_Status = 'R' Then 'Realizado'
        Else '',
        (
            SELECT
                CONCAT(
                    COALESCE(
                        (
                            SELECT
                                TOP 1 FNE_DDD + FNE_NumFon
                            FROM
                                FoneCont
                            WHERE
                                FNE_Tipo = 1
                                AND FNE_NumFon IS NOT NULL
                                AND FNE_PAC_Cod = PAC_Cod
                        ),
                        ''
                    ),
                    CASE
                        WHEN EXISTS(
                            SELECT
                                1
                            FROM
                                FoneCont
                            WHERE
                                FNE_Tipo = 1
                                AND FNE_NumFon IS NOT NULL
                                AND FNE_PAC_Cod = PAC_Cod
                        ) THEN ' / '
                        ELSE ''
                    END,
                    COALESCE(
                        (
                            SELECT
                                TOP 1 FNE_DDD + FNE_NumFon
                            FROM
                                FoneCont
                            WHERE
                                FNE_Tipo = 2
                                AND FNE_NumFon IS NOT NULL
                                AND FNE_PAC_Cod = PAC_Cod
                        ),
                        ''
                    ),
                    CASE
                        WHEN EXISTS(
                            SELECT
                                1
                            FROM
                                FoneCont
                            WHERE
                                FNE_Tipo = 2
                                AND FNE_NumFon IS NOT NULL
                                AND FNE_PAC_Cod = PAC_Cod
                        ) THEN ' / '
                        ELSE ''
                    END,
                    COALESCE(
                        (
                            SELECT
                                TOP 1 FNE_DDD + FNE_NumFon
                            FROM
                                FoneCont
                            WHERE
                                FNE_Tipo = 3
                                AND FNE_NumFon IS NOT NULL
                                AND FNE_PAC_Cod = PAC_Cod
                        ),
                        ''
                    )
                )
        ) AS PacienteTelefone
        from
            cirurgia
            JOIN paciente ON PAC_cod = CIR_PAC_Cod
            JOIN SalaCirurgia ON SCI_Cod = CIR_SCI_Cod
            JOIN Convenio ON CON_Cod = CIR_CON_Cod
        where
            CIR_Data between '20250101'
            AND '20251201'
            AND CIR_SCI_Cod IN (
                'CL',
                'ERMA',
                'EXTE',
                'HENR',
                'JOAN',
                'MARI',
                'PJ',
                'PSUA',
                'STAF',
                'SAND',
                'VISAO CENTER',
                '04',
                'FACO'
            )
            AND CIR_CON_Cod NOT IN (73, 20, 1)
            AND CIR_Status <> 'X'