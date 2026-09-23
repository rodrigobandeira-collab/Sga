-- Catálogo de exames que já foram efetivamente solicitados no PEP.
--
-- Alimenta a tela onde a equipe marca quais exames exigem autorização. Traz só o que
-- realmente aparece em pedido (≈90 de imagem) em vez dos 917+880 itens de catálogo,
-- e devolve a contagem para a lista sair ordenada por relevância.
--
-- Imagem e laboratório têm o mesmo desenho, mudando só os nomes:
--   imagem      PED_RX  -> ITPED_RX  -> EXA_RX  (descrição em DS_EXA_RX)
--   laboratório PED_LAB -> ITPED_LAB -> EXA_LAB (descrição em NM_EXA_LAB)
--
-- CodigoFaturamento é o código TUSS. Neste MV a tabela de faturamento é a TUSS
-- (tabela 22 do TISS): todo CD_PRO_FAT tem 8 dígitos e casa com o procedimento.
-- DBAMV.PROCEDIMENTO_TUSS está vazia, então não serve de fonte.
-- Cobertura conferida em 09/09/2026: imagem 93/94, laboratório 282/282.
--
-- GRUPO DO PROCEDIMENTO: o MV classifica cada item faturável em um grupo
-- (GRU_PRO.DS_GRU_PRO — "OFTALMOLOGIA AMBULATORIO", "ULTRASSONOGRAFIA
-- DIAGNOSTICA"...). Chega-se a ele pelo mesmo código de faturamento que já é
-- lido aqui: PRO_FAT.CD_PRO_FAT -> PRO_FAT.CD_GRU_PRO -> GRU_PRO. Os JOINs são
-- LEFT porque nem todo exame tem faturável casado.
SELECT 'IMAGEM'                   AS TipoExame,
       e.CD_EXA_RX                AS CodigoExame,
       e.DS_EXA_RX                AS NomeExame,
       e.EXA_RX_CD_PRO_FAT        AS CodigoFaturamento,
       g.CD_GRU_PRO               AS GrupoCod,
       g.DS_GRU_PRO               AS GrupoNome,
       COUNT(*)                   AS QtdSolicitacoes,
       MAX(p.DT_PEDIDO)           AS UltimaSolicitacao
  FROM DBAMV.PED_RX p
  JOIN DBAMV.ITPED_RX i ON i.CD_PED_RX = p.CD_PED_RX
  JOIN DBAMV.EXA_RX   e ON e.CD_EXA_RX = i.CD_EXA_RX
  LEFT JOIN DBAMV.PRO_FAT f ON f.CD_PRO_FAT = e.EXA_RX_CD_PRO_FAT
  LEFT JOIN DBAMV.GRU_PRO g ON g.CD_GRU_PRO = f.CD_GRU_PRO
 GROUP BY e.CD_EXA_RX, e.DS_EXA_RX, e.EXA_RX_CD_PRO_FAT, g.CD_GRU_PRO, g.DS_GRU_PRO

UNION ALL

SELECT 'LABORATORIO'              AS TipoExame,
       e.CD_EXA_LAB               AS CodigoExame,
       e.NM_EXA_LAB               AS NomeExame,
       e.CD_PRO_FAT               AS CodigoFaturamento,
       g.CD_GRU_PRO               AS GrupoCod,
       g.DS_GRU_PRO               AS GrupoNome,
       COUNT(*)                   AS QtdSolicitacoes,
       MAX(p.DT_PEDIDO)           AS UltimaSolicitacao
  FROM DBAMV.PED_LAB p
  JOIN DBAMV.ITPED_LAB i ON i.CD_PED_LAB = p.CD_PED_LAB
  JOIN DBAMV.EXA_LAB   e ON e.CD_EXA_LAB = i.CD_EXA_LAB
  LEFT JOIN DBAMV.PRO_FAT f ON f.CD_PRO_FAT = e.CD_PRO_FAT
  LEFT JOIN DBAMV.GRU_PRO g ON g.CD_GRU_PRO = f.CD_GRU_PRO
 GROUP BY e.CD_EXA_LAB, e.NM_EXA_LAB, e.CD_PRO_FAT, g.CD_GRU_PRO, g.DS_GRU_PRO

 ORDER BY 7 DESC
