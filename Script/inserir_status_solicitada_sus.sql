-- ============================================================
-- Script para inserir status "Solicitada" (StatusID = 1) 
-- em todas as solicitações SUS que não possuem histórico
-- ============================================================

-- Verificar quantas solicitações SUS não têm histórico
SELECT 
    COUNT(*) AS total_sem_historico
FROM solicitacoes s
WHERE s.ConvenioCod IN (129, 130, 131, 132)
  AND NOT EXISTS (
      SELECT 1 
      FROM autorizacaostatushistorico h 
      WHERE h.SolicitacaoID = s.SolicitacaoID
  );

-- Inserir status "Solicitada" (StatusID = 1) para todas as solicitações SUS sem histórico
INSERT INTO autorizacaostatushistorico
    (SolicitacaoID, StatusID, Comentario, PendenciaID, DataRegistro, Posicao, DuracaoAnteriorSegundos)
SELECT 
    s.SolicitacaoID,
    1 AS StatusID,
    'Status inicial "Solicitada" inserido automaticamente para solicitações SUS' AS Comentario,
    NULL AS PendenciaID,
    COALESCE(s.DataSolicitacao, NOW()) AS DataRegistro,
    1 AS Posicao,
    NULL AS DuracaoAnteriorSegundos
FROM solicitacoes s
WHERE s.ConvenioCod IN (129, 130, 131, 132)
  AND NOT EXISTS (
      SELECT 1 
      FROM autorizacaostatushistorico h 
      WHERE h.SolicitacaoID = s.SolicitacaoID
  );

-- Verificar quantas foram inseridas
SELECT 
    COUNT(*) AS total_inseridas
FROM autorizacaostatushistorico h
JOIN solicitacoes s ON s.SolicitacaoID = h.SolicitacaoID
WHERE s.ConvenioCod IN (129, 130, 131, 132)
  AND h.StatusID = 1
  AND h.Posicao = 1;

-- Opcional: Atualizar tabela autorizacao se necessário
-- (Apenas se a tabela autorizacao existir e precisar ser atualizada)
/*
INSERT INTO autorizacao 
    (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
SELECT 
    h.SolicitacaoID,
    h.StatusHistoricoID,
    1 AS StatusID,
    h.DataRegistro,
    h.Comentario
FROM autorizacaostatushistorico h
JOIN solicitacoes s ON s.SolicitacaoID = h.SolicitacaoID
WHERE s.ConvenioCod IN (129, 130, 131, 132)
  AND h.StatusID = 1
  AND h.Posicao = 1
  AND NOT EXISTS (
      SELECT 1 
      FROM autorizacao a 
      WHERE a.SolicitacaoID = h.SolicitacaoID
  )
ON DUPLICATE KEY UPDATE
    StatusID = VALUES(StatusID),
    StatusHistoricoID = VALUES(StatusHistoricoID),
    DataRegistro = VALUES(DataRegistro),
    Comentario = VALUES(Comentario);
*/
