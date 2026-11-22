-- Solicitações de EXAME que nascem na PRESCRIÇÃO do PEP.
--
-- Origem: SoulMV > Registro Médico > "Solicitação de Exame". O médico monta a
-- prescrição e os itens ficam em PRE_MED / ITPRE_MED. Esse caminho NÃO gera
-- PED_RX/PED_LAB enquanto a prescrição não for convertida, e por isso o exame
-- pedido por aqui era invisível para o SGA — a consulta 05 lê só os pedidos.
--
-- A ligação com o catálogo existe em TIP_PRESC, que guarda o CD_EXA_RX (ou
-- CD_EXA_LAB) do exame. É a mesma chave que o SGC usa em `exames_catalogo`,
-- então o item classifica pelas regras normais depois de importado.
--
-- Só o que é solicitação de exame de verdade:
--   CD_TIP_ESQ = 'EXI'     esquema de exame de imagem (os 'PMC' são
--                          procedimentos feitos na própria consulta)
--   SN_SOLICITACAO = 'S'   o tipo é solicitável
--   CD_EXA_RX/LAB preenchido — sem isso não há a que ligar no catálogo
--
-- PedidoID e PedidoItemID saem prefixados com 'PM-' porque o espelho é o mesmo
-- de 05 e os códigos de PRE_MED colidiriam com os de PED_RX.
--
-- EstadoPrescricao diz se ela já foi fechada. Prescrição aberta é rascunho: o
-- médico ainda pode apagar o item. Vem marcada em vez de excluída, para a
-- operação ver o que está sendo pedido antes mesmo de virar definitivo.
--
-- Binds: :dt_inicio, :incluir_teste
SELECT CASE WHEN tp.CD_EXA_RX IS NOT NULL THEN 'IMAGEM' ELSE 'LABORATORIO' END AS TipoExame,
       'PM-' || p.CD_PRE_MED           AS PedidoID,
       'PM-' || i.CD_ITPRE_MED         AS PedidoItemID,
       TO_DATE(TO_CHAR(p.DT_PRE_MED, 'DD/MM/YYYY') || ' ' ||
               TO_CHAR(NVL(i.DH_REGISTRO, NVL(p.HR_PRE_MED, p.DT_PRE_MED)), 'HH24:MI:SS'),
               'DD/MM/YYYY HH24:MI:SS') AS DataSolicitacao,
       a.CD_PACIENTE                   AS PacienteID,
       pac.NM_PACIENTE                 AS PacienteNome,
       TRIM(COALESCE(TO_CHAR(pac.NR_DDD_CELULAR), '') || COALESCE(pac.NR_CELULAR, ''))
                                       AS PacienteTelefone,
       COALESCE(tp.CD_EXA_RX, tp.CD_EXA_LAB) AS CodigoExame,
       tp.DS_TIP_PRESC                 AS NomeExame,
       NULL                            AS Lateralidade,
       p.CD_PRESTADOR                  AS MedicoCod,
       COALESCE(pre.NM_PRESTADOR, 'Prestador ' || p.CD_PRESTADOR) AS MedicoNome,
       a.CD_CONVENIO                   AS ConvenioCod,
       conv.NM_CONVENIO                AS ConvenioNome,
       p.CD_ATENDIMENTO                AS Atendimento,
       NULL                            AS Realizado,
       NULL                            AS DataRealizacao,
       NULL                            AS SenhaAutorizacao,
       i.CD_ITPRE_MED                  AS PrescricaoItemID,
       CASE WHEN NVL(p.SN_FECHADO, 'N') = 'S' THEN 'finalizada' ELSE 'aberta' END
                                       AS EstadoPrescricao
  FROM DBAMV.PRE_MED p
  JOIN      DBAMV.ITPRE_MED i   ON i.CD_PRE_MED     = p.CD_PRE_MED
  JOIN      DBAMV.TIP_PRESC tp  ON tp.CD_TIP_PRESC  = i.CD_TIP_PRESC
  JOIN      DBAMV.ATENDIME  a   ON a.CD_ATENDIMENTO = p.CD_ATENDIMENTO
  LEFT JOIN DBAMV.PACIENTE  pac ON pac.CD_PACIENTE  = a.CD_PACIENTE
  LEFT JOIN DBAMV.CONVENIO  conv ON conv.CD_CONVENIO = a.CD_CONVENIO
  LEFT JOIN DBAMV.PRESTADOR pre ON pre.CD_PRESTADOR = p.CD_PRESTADOR
 WHERE p.DT_PRE_MED >= :dt_inicio
   AND tp.CD_TIP_ESQ = 'EXI'
   AND tp.SN_SOLICITACAO = 'S'
   AND COALESCE(tp.CD_EXA_RX, tp.CD_EXA_LAB) IS NOT NULL
   AND NVL(i.SN_CANCELADO, 'N') = 'N'
   -- Item que JA virou pedido sai daqui e passa a ser lido pela consulta 05,
   -- pelo codigo real do pedido. Sem este corte o mesmo exame vinha duas vezes
   -- -- uma como 'PM-<itpre_med>' e outra como o item do pedido -- e a fila
   -- mostrava o exame em duplicidade (eram 120 casos quando isto foi visto).
   AND NOT EXISTS (SELECT 1 FROM DBAMV.ITPED_RX r
                    WHERE r.CD_ITPRE_MED = i.CD_ITPRE_MED)
   AND NOT EXISTS (SELECT 1 FROM DBAMV.ITPED_LAB l
                    WHERE l.CD_ITPRE_MED = i.CD_ITPRE_MED)
   AND (:incluir_teste = 1
        OR UPPER(COALESCE(pac.NM_PACIENTE, '')) NOT LIKE '%TESTE%')
 ORDER BY 4 DESC, 2, 3
