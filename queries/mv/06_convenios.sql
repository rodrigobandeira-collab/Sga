-- Convênios cadastrados no MV.
--
-- Espelhados na tabela local `convenios` para que a tela de catálogo de exames
-- possa listar os convênios sem abrir conexão com o Oracle a cada abertura.
--
-- Traz inativos também: um exame pode ter sido marcado para um convênio que
-- depois saiu de operação, e a tela precisa conseguir nomear esse vínculo antigo
-- em vez de mostrar só o código. O filtro de ativos é feito na exibição.
SELECT c.CD_CONVENIO                              AS ConvenioCod,
       c.NM_CONVENIO                              AS ConvenioNome,
       CASE WHEN c.SN_ATIVO = 'S' THEN 1 ELSE 0 END AS Ativo
  FROM DBAMV.CONVENIO c
 ORDER BY c.NM_CONVENIO
