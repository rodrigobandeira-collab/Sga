-- SOLICITAÇÃO DE PROCEDIMENTOS do PEP (aba "Registro Médico > Solicitação de Procedimentos").
--
-- Localizada por engenharia reversa a partir do atendimento 33424 (17/08/2026), em produção:
-- a tela grava um pedido em PED_RX e um item por procedimento em ITPED_RX.
-- Exames laboratoriais seguem o mesmo desenho em PED_LAB / ITPED_LAB.
--
-- Cadeia:  ATENDIME -> PED_RX -> ITPED_RX -> EXA_RX (catálogo)
-- Bind: :dt_inicio
SELECT
    p.CD_PED_RX                     AS SolicitacaoID,
    i.CD_ITPED_RX                   AS SolicitacaoProcedID,
    p.DT_PEDIDO                     AS DataSolicitacao,
    p.HR_PEDIDO                     AS HoraSolicitacao,
    a.CD_PACIENTE                   AS PacienteID,
    pac.NM_PACIENTE                 AS PacienteNome,
    i.CD_EXA_RX                     AS ProcedimentoID,
    e.DS_EXA_RX                     AS ProcedimentoNome,
    e.EXA_RX_CD_PRO_FAT             AS ProcedimentoFaturamento,
    i.CD_LATERALIDADE               AS Lateralidade,
    p.CD_PRESTADOR                  AS MedicoCod,
    p.NM_PRESTADOR                  AS MedicoNome,
    p.NR_CRM_PRESTADOR              AS MedicoCRM,
    p.CD_CONVENIO                   AS ConvenioCod,
    conv.NM_CONVENIO                AS ConvenioNome,
    p.CD_ATENDIMENTO                AS Atendimento,
    p.CD_SET_EXA                    AS SetorExame,
    i.SN_REALIZADO                  AS Realizado,
    i.DT_REALIZADO                  AS DataRealizacao,
    -- Ponte para o catálogo de cirurgias: casa pelo procedimento de faturamento.
    -- Hoje quase nada casa — o que sai por aqui ainda é exame diagnóstico.
    cir.CD_CIRURGIA                 AS CirurgiaCod,
    cir.DS_CIRURGIA                 AS CirurgiaNome
FROM DBAMV.PED_RX p
JOIN      DBAMV.ITPED_RX  i    ON i.CD_PED_RX      = p.CD_PED_RX
JOIN      DBAMV.EXA_RX    e    ON e.CD_EXA_RX      = i.CD_EXA_RX
JOIN      DBAMV.ATENDIME  a    ON a.CD_ATENDIMENTO = p.CD_ATENDIMENTO
LEFT JOIN DBAMV.PACIENTE  pac  ON pac.CD_PACIENTE  = a.CD_PACIENTE
LEFT JOIN DBAMV.CONVENIO  conv ON conv.CD_CONVENIO = p.CD_CONVENIO
LEFT JOIN DBAMV.CIRURGIA  cir  ON cir.CD_PRO_FAT   = e.EXA_RX_CD_PRO_FAT
WHERE p.DT_PEDIDO >= :dt_inicio
ORDER BY p.CD_PED_RX, i.CD_ITPED_RX
