-- Solicitações de EXAME do PEP do MV.
--
-- Origem: SoulMV > Registro Médico > "Solicitação de Procedimentos" e "Solicitação de
-- Exame". O que sai por aqui é exame diagnóstico; cirurgia segue por outro caminho
-- (PRE_MED / ITPRE_MED) e está em `03_solicitacao_cirurgia_pep.sql`.
--
--   imagem      ATENDIME -> PED_RX  -> ITPED_RX  -> EXA_RX
--   laboratório ATENDIME -> PED_LAB -> ITPED_LAB -> EXA_LAB
--
-- Traz tudo da janela; quem separa o que exige autorização é o SGC, comparando
-- CodigoExame + TipoExame com a tabela `exames_catalogo`. A marcação vive no SGC,
-- então filtrar aqui exigiria injetar a lista de códigos na consulta a cada rodada.
--
-- Bind: :dt_inicio
SELECT 'IMAGEM'                        AS TipoExame,
       p.CD_PED_RX                     AS PedidoID,
       i.CD_ITPED_RX                   AS PedidoItemID,
       TO_DATE(TO_CHAR(p.DT_PEDIDO, 'DD/MM/YYYY') || ' ' ||
               TO_CHAR(NVL(p.HR_PEDIDO, p.DT_PEDIDO), 'HH24:MI:SS'),
               'DD/MM/YYYY HH24:MI:SS') AS DataSolicitacao,
       a.CD_PACIENTE                   AS PacienteID,
       pac.NM_PACIENTE                 AS PacienteNome,
       TRIM(COALESCE(TO_CHAR(pac.NR_DDD_CELULAR), '') || COALESCE(pac.NR_CELULAR, ''))
                                       AS PacienteTelefone,
       i.CD_EXA_RX                     AS CodigoExame,
       e.DS_EXA_RX                     AS NomeExame,
       i.CD_LATERALIDADE               AS Lateralidade,
       p.CD_PRESTADOR                  AS MedicoCod,
       p.NM_PRESTADOR                  AS MedicoNome,
       p.CD_CONVENIO                   AS ConvenioCod,
       conv.NM_CONVENIO                AS ConvenioNome,
       p.CD_ATENDIMENTO                AS Atendimento,
       i.SN_REALIZADO                  AS Realizado,
       i.DT_REALIZADO                  AS DataRealizacao,
       i.SENHA                         AS SenhaAutorizacao
  FROM DBAMV.PED_RX p
  JOIN      DBAMV.ITPED_RX i    ON i.CD_PED_RX      = p.CD_PED_RX
  JOIN      DBAMV.EXA_RX   e    ON e.CD_EXA_RX      = i.CD_EXA_RX
  JOIN      DBAMV.ATENDIME a    ON a.CD_ATENDIMENTO = p.CD_ATENDIMENTO
  LEFT JOIN DBAMV.PACIENTE pac  ON pac.CD_PACIENTE  = a.CD_PACIENTE
  LEFT JOIN DBAMV.CONVENIO conv ON conv.CD_CONVENIO = p.CD_CONVENIO
 WHERE p.DT_PEDIDO >= :dt_inicio
   -- Só solicitação de verdade: exclui os pacientes de teste do cadastro do MV.
   AND UPPER(COALESCE(pac.NM_PACIENTE, '')) NOT LIKE '%TESTE%'

UNION ALL

SELECT 'LABORATORIO'                   AS TipoExame,
       p.CD_PED_LAB                    AS PedidoID,
       i.CD_ITPED_LAB                  AS PedidoItemID,
       TO_DATE(TO_CHAR(p.DT_PEDIDO, 'DD/MM/YYYY') || ' ' ||
               TO_CHAR(NVL(p.HR_PED_LAB, p.DT_PEDIDO), 'HH24:MI:SS'),
               'DD/MM/YYYY HH24:MI:SS') AS DataSolicitacao,
       a.CD_PACIENTE                   AS PacienteID,
       pac.NM_PACIENTE                 AS PacienteNome,
       TRIM(COALESCE(TO_CHAR(pac.NR_DDD_CELULAR), '') || COALESCE(pac.NR_CELULAR, ''))
                                       AS PacienteTelefone,
       i.CD_EXA_LAB                    AS CodigoExame,
       e.NM_EXA_LAB                    AS NomeExame,
       NULL                            AS Lateralidade,
       p.CD_PRESTADOR                  AS MedicoCod,
       p.NM_PRESTADOR                  AS MedicoNome,
       p.CD_CONVENIO                   AS ConvenioCod,
       conv.NM_CONVENIO                AS ConvenioNome,
       p.CD_ATENDIMENTO                AS Atendimento,
       i.SN_REALIZADO                  AS Realizado,
       NULL                            AS DataRealizacao,
       i.SENHA                         AS SenhaAutorizacao
  FROM DBAMV.PED_LAB p
  JOIN      DBAMV.ITPED_LAB i   ON i.CD_PED_LAB     = p.CD_PED_LAB
  JOIN      DBAMV.EXA_LAB   e   ON e.CD_EXA_LAB     = i.CD_EXA_LAB
  JOIN      DBAMV.ATENDIME  a   ON a.CD_ATENDIMENTO = p.CD_ATENDIMENTO
  LEFT JOIN DBAMV.PACIENTE  pac ON pac.CD_PACIENTE  = a.CD_PACIENTE
  LEFT JOIN DBAMV.CONVENIO  conv ON conv.CD_CONVENIO = p.CD_CONVENIO
 WHERE p.DT_PEDIDO >= :dt_inicio
   -- Só solicitação de verdade: exclui os pacientes de teste do cadastro do MV.
   AND UPPER(COALESCE(pac.NM_PACIENTE, '')) NOT LIKE '%TESTE%'

 ORDER BY 4 DESC, 2, 3
