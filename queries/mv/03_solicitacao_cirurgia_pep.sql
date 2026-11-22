-- PASSO 1 — Solicitação de cirurgia no PEP do MV.
--
-- Origem: SoulMV > Registro Médico > aba "Solicitação de Procedimentos", grupo
-- "Proced.Cirúrgico". Localizada pela solicitação de teste do atendimento 33524
-- (18/08/2026 17:27), que gerou PRE_MED 89763 com os itens 91776 e 91777.
--
-- Cadeia:
--   ATENDIME -> PRE_MED (cabeçalho) -> ITPRE_MED (um item por procedimento)
--            -> TIP_PRESC (catálogo prescritível) -> CIRURGIA (catálogo cirúrgico)
--
-- O que separa cirurgia de exame é TIP_PRESC.CD_CIRURGIA estar preenchido — é isso que
-- o MV usa para montar o grupo "Proced.Cirúrgico" na tela. Exame diagnóstico sai por
-- outro caminho (PED_RX / PED_LAB) e não entra aqui.
--
-- Bind: :dt_inicio
SELECT
    p.CD_PRE_MED                                  AS SolicitacaoID,
    i.CD_ITPRE_MED                                AS SolicitacaoProcedID,
    -- DT_PRE_MED guarda só a data e HR_PRE_MED só a hora; o SGC precisa das duas juntas.
    TO_DATE(TO_CHAR(p.DT_PRE_MED, 'DD/MM/YYYY') || ' ' ||
            TO_CHAR(NVL(p.HR_PRE_MED, p.DT_PRE_MED), 'HH24:MI:SS'),
            'DD/MM/YYYY HH24:MI:SS')              AS DataSolicitacao,
    a.CD_PACIENTE                                 AS PacienteID,
    pac.NM_PACIENTE                               AS PacienteNome,
    TRIM(COALESCE(TO_CHAR(pac.NR_DDD_CELULAR), '') || COALESCE(pac.NR_CELULAR, '')
         || CASE WHEN pac.NR_CELULAR IS NOT NULL AND pac.NR_FONE IS NOT NULL
                 THEN ' / ' ELSE '' END
         || COALESCE(TO_CHAR(pac.NR_DDD_FONE), '') || COALESCE(pac.NR_FONE, ''))
                                                  AS PacienteTelefone,
    t.CD_CIRURGIA                                 AS ProcedimentoID,
    COALESCE(cir.DS_CIRURGIA, t.DS_TIP_PRESC)     AS ProcedimentoNome,
    p.CD_PRESTADOR                                AS MedicoCod,
    pre.NM_PRESTADOR                              AS MedicoNome,
    -- CRM do solicitante, no formato da guia: "CRM 14130/PE".
    CASE WHEN pre.DS_CODIGO_CONSELHO IS NOT NULL
         THEN NVL(cons.DS_CONSELHO, 'CRM') || ' ' || TRIM(pre.DS_CODIGO_CONSELHO)
              || NVL2(cons.CD_UF, '/' || cons.CD_UF, '') END
                                                  AS MedicoCrm,
    a.CD_CONVENIO                                 AS ConvenioCod,
    conv.NM_CONVENIO                              AS ConvenioNome,
    a.CD_MULTI_EMPRESA                            AS EmpresaCod,
    emp.DS_MULTI_EMPRESA                          AS EmpresaNome,
    p.CD_ATENDIMENTO                              AS Atendimento,
    -- Texto livre digitado pelo médico na tela.
    i.DS_ITPRE_MED                                AS Observacao,
    i.DS_JUSTIFICATIVA                            AS IndicacaoClinica,
    -- CID do atendimento: o do item (ITPRE_MED.CD_CID) vem sempre vazio.
    COALESCE(i.CD_CID, a.CD_CID)                  AS Cid,
    -- TUSS do procedimento: o do convênio, senão o geral, senão o CD_PRO_FAT
    -- (que na tabela cirúrgica já é o código TUSS).
    COALESCE(
      (SELECT MIN(tu.CD_TUSS) FROM DBAMV.TUSS tu
        WHERE tu.CD_PRO_FAT = cir.CD_PRO_FAT AND tu.CD_CONVENIO = a.CD_CONVENIO
          AND (tu.DT_FIM_VIGENCIA IS NULL OR tu.DT_FIM_VIGENCIA > SYSDATE)),
      (SELECT MIN(tu.CD_TUSS) FROM DBAMV.TUSS tu
        WHERE tu.CD_PRO_FAT = cir.CD_PRO_FAT AND tu.CD_CONVENIO IS NULL
          AND (tu.DT_FIM_VIGENCIA IS NULL OR tu.DT_FIM_VIGENCIA > SYSDATE)),
      cir.CD_PRO_FAT)                             AS CodigoTuss,
    i.TP_SITUACAO                                 AS SituacaoItem,
    p.SN_FECHADO                                  AS PrescricaoFechada,
    t.CD_TIP_PRESC                                AS ItemCatalogoMV
FROM DBAMV.ITPRE_MED i
JOIN      DBAMV.PRE_MED        p    ON p.CD_PRE_MED       = i.CD_PRE_MED
JOIN      DBAMV.TIP_PRESC      t    ON t.CD_TIP_PRESC     = i.CD_TIP_PRESC
JOIN      DBAMV.ATENDIME       a    ON a.CD_ATENDIMENTO   = p.CD_ATENDIMENTO
LEFT JOIN DBAMV.CIRURGIA       cir  ON cir.CD_CIRURGIA    = t.CD_CIRURGIA
LEFT JOIN DBAMV.PACIENTE       pac  ON pac.CD_PACIENTE    = a.CD_PACIENTE
LEFT JOIN DBAMV.PRESTADOR      pre  ON pre.CD_PRESTADOR   = p.CD_PRESTADOR
LEFT JOIN DBAMV.CONSELHO       cons ON cons.CD_CONSELHO   = pre.CD_CONSELHO
LEFT JOIN DBAMV.CONVENIO       conv ON conv.CD_CONVENIO   = a.CD_CONVENIO
LEFT JOIN DBAMV.MULTI_EMPRESAS emp  ON emp.CD_MULTI_EMPRESA = a.CD_MULTI_EMPRESA
WHERE t.CD_CIRURGIA IS NOT NULL
  -- Só solicitação de verdade: o MV tem pacientes de cadastro/treinamento
  -- ("PACIENTE TESTE", "TESTE") que não podem entrar na fila de autorização.
  AND UPPER(COALESCE(pac.NM_PACIENTE, '')) NOT LIKE '%TESTE%'
  -- SN_CANCELADO vem nulo em parte dos itens; NULL = 'N' não casa e some com eles.
  AND COALESCE(i.SN_CANCELADO, 'N') = 'N'
  AND p.DT_PRE_MED >= :dt_inicio
ORDER BY p.CD_PRE_MED, i.CD_ITPRE_MED
