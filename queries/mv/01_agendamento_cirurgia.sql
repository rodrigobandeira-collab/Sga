-- AGENDAMENTO da cirurgia no MV (aviso cirúrgico).
--
-- ATENÇÃO: o aviso NÃO é a solicitação. No MV o aviso já é a etapa de agendamento —
-- a solicitação nasce antes, no PEP, e ainda não foi localizada no banco.
-- Esta query serve à etapa de agendamento/status, não ao passo 1.
--
-- Equivalência com o NAJA:
--   ConsultaSolCirurgia (CCR_Isn) -> AVISO_CIRURGIA  (CD_AVISO_CIRURGIA)
--   ConsultaProcCir     (CIC_Isn) -> CIRURGIA_AVISO  (CD_CIRURGIA_AVISO)
--
-- Validada em 18/08/2026 contra o MV de homologação (TST14692), schema DBAMV.
-- Bind: :dt_inicio (datetime) — janela de leitura incremental.
SELECT
    av.CD_AVISO_CIRURGIA                          AS SolicitacaoID,
    ca.CD_CIRURGIA_AVISO                          AS SolicitacaoProcedID,
    av.DT_AVISO_CIRURGIA                          AS DataSolicitacao,
    av.CD_PACIENTE                                AS PacienteID,
    -- 16% dos avisos não têm prontuário vinculado; nesses casos o nome
    -- vem do próprio aviso (conferido: 100% dos casos têm NM_PACIENTE).
    COALESCE(pac.NM_PACIENTE, av.NM_PACIENTE)     AS PacienteNome,
    TRIM(COALESCE(TO_CHAR(av.NR_DDD_TELEFONE_CONTATO), '')
         || COALESCE(av.NR_TELEFONE_CONTATO, ''))  AS PacienteTelefone,
    ca.CD_CIRURGIA                                AS ProcedimentoID,
    cir.DS_CIRURGIA                               AS ProcedimentoNome,
    -- D/E/B/N no MV; o de-para para texto é feito na aplicação.
    ca.DS_LATERALIDADE                            AS Lateralidade,
    med.CD_PRESTADOR                              AS MedicoCod,
    COALESCE(pre.NM_PRESTADOR, med.NM_PRESTADOR)  AS MedicoNome,
    ca.CD_CONVENIO                                AS ConvenioCod,
    conv.NM_CONVENIO                              AS ConvenioNome,
    av.CD_MULTI_EMPRESA                           AS EmpresaCod,
    emp.DS_MULTI_EMPRESA                          AS EmpresaNome,
    av.DT_AGENDAMENTO                             AS DataCirurgia,
    av.CD_ATENDIMENTO                             AS Atendimento,
    -- R=realizado, G=agendado, P=pré-agendado, C=cancelado (A e T são residuais).
    av.TP_SITUACAO                                AS SituacaoMV,
    ca.SN_PRINCIPAL                               AS ProcedimentoPrincipal
FROM DBAMV.AVISO_CIRURGIA av
JOIN      DBAMV.CIRURGIA_AVISO  ca   ON ca.CD_AVISO_CIRURGIA   = av.CD_AVISO_CIRURGIA
JOIN      DBAMV.CIRURGIA        cir  ON cir.CD_CIRURGIA        = ca.CD_CIRURGIA
LEFT JOIN DBAMV.PACIENTE        pac  ON pac.CD_PACIENTE        = av.CD_PACIENTE
LEFT JOIN DBAMV.CONVENIO        conv ON conv.CD_CONVENIO       = ca.CD_CONVENIO
LEFT JOIN DBAMV.MULTI_EMPRESAS  emp  ON emp.CD_MULTI_EMPRESA   = av.CD_MULTI_EMPRESA
-- CD_ATI_MED '01' = CIRURGIAO (confirmado em DBAMV.ATI_MED).
LEFT JOIN DBAMV.PRESTADOR_AVISO med  ON med.CD_CIRURGIA_AVISO  = ca.CD_CIRURGIA_AVISO
                                    AND med.CD_ATI_MED         = '01'
                                    AND med.SN_PRINCIPAL       = 'S'
LEFT JOIN DBAMV.PRESTADOR       pre  ON pre.CD_PRESTADOR       = med.CD_PRESTADOR
WHERE av.DT_AVISO_CIRURGIA >= :dt_inicio
  AND av.TP_SITUACAO <> 'C'
ORDER BY av.CD_AVISO_CIRURGIA, ca.CD_CIRURGIA_AVISO
