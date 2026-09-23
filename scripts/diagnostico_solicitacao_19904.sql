-- ============================================================
-- DIAGNÓSTICO: Por que a Solicitação 19904 não aparece na etapa?
-- Execute estas queries e compare os resultados.
-- ============================================================

-- 1. Dados da solicitação (Marca, Convênio - SUS ou não)
SELECT 
    SolicitacaoID, PacienteNome, PacienteID,
    Marca, ConvenioCod, ConvenioNome,
    CASE WHEN ConvenioCod IN (129, 130, 131, 132) THEN 'SUS - vai para tela autorizacao_sus' 
         ELSE 'Convênio - vai para tela autorizacao' END AS TelaEsperada
FROM Solicitacoes 
WHERE SolicitacaoID = 19904;

-- 2. Último status (o que define a etapa)
SELECT 
    h.SolicitacaoID, h.StatusHistoricoID, h.StatusID, h.DataRegistro,
    s.StatusNome
FROM AutorizacaoStatusHistorico h
JOIN statusautorizacao s ON s.StatusID = h.StatusID
WHERE h.SolicitacaoID = 19904
ORDER BY h.StatusHistoricoID DESC
LIMIT 1;

-- 3. Verificar se StatusID 4 (Documentação) está no menu da tela
-- Tela "autorizacao" (fallback): NÃO inclui 4!
-- Tela "autorizacao_orientador": inclui 4
-- Tela "autorizacao_sus": inclui 4
SELECT * FROM menu_etapa m
JOIN menu_etapa_status mes ON mes.MenuID = m.MenuID
WHERE m.Tela IN ('autorizacao', 'autorizacao_orientador', 'autorizacao_sus')
  AND mes.StatusID = 4
ORDER BY m.Tela;
