-- Demanda de exames por dia e convênio.
--
-- Alimenta a tela "Exames não trazidos", que responde: o que está sendo pedido no
-- PEP e NÃO entra na fila do SGC, quanto no período, e por quais convênios.
--
-- O catálogo (04) traz só o total acumulado por exame, sem data nem convênio —
-- não dá para recortar período nem saber de quem veio o pedido. Aqui a
-- granularidade é (tipo, exame, convênio, dia), que é o mínimo para as três
-- perguntas e mantém a tabela local pequena: um pedido de exame não gera linha
-- nova se já houve outro igual no mesmo dia e convênio.
--
-- Mesmo desenho das demais: imagem em PED_RX, laboratório em PED_LAB.
SELECT 'IMAGEM'                AS TipoExame,
       e.CD_EXA_RX             AS CodigoExame,
       p.CD_CONVENIO           AS ConvenioCod,
       TRUNC(p.DT_PEDIDO)      AS DataPedido,
       COUNT(*)                AS Qtd
  FROM DBAMV.PED_RX p
  JOIN DBAMV.ITPED_RX i ON i.CD_PED_RX = p.CD_PED_RX
  JOIN DBAMV.EXA_RX   e ON e.CD_EXA_RX = i.CD_EXA_RX
 WHERE p.DT_PEDIDO >= :dt_inicio
 GROUP BY e.CD_EXA_RX, p.CD_CONVENIO, TRUNC(p.DT_PEDIDO)

UNION ALL

SELECT 'LABORATORIO'           AS TipoExame,
       e.CD_EXA_LAB            AS CodigoExame,
       p.CD_CONVENIO           AS ConvenioCod,
       TRUNC(p.DT_PEDIDO)      AS DataPedido,
       COUNT(*)                AS Qtd
  FROM DBAMV.PED_LAB p
  JOIN DBAMV.ITPED_LAB i ON i.CD_PED_LAB = p.CD_PED_LAB
  JOIN DBAMV.EXA_LAB   e ON e.CD_EXA_LAB = i.CD_EXA_LAB
 WHERE p.DT_PEDIDO >= :dt_inicio
 GROUP BY e.CD_EXA_LAB, p.CD_CONVENIO, TRUNC(p.DT_PEDIDO)
