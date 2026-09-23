-- ============================================================================
-- Documentação (StatusID 4) entra nas etapas da tela /autorizacao
-- ----------------------------------------------------------------------------
-- "Autorizar agora", na tela de Solicitações, envia a solicitação para o status
-- 4 (Documentação). Só que /autorizacao não tinha essa etapa configurada — as
-- abas começavam em Pré Autorização — e o paciente sumia das duas telas: saía
-- de Solicitações e não aparecia em Autorização.
--
-- A etapa entra na ordem 1, antes de Pré Autorização, que é a posição dela no
-- fluxo. As demais são reordenadas para abrir espaço.
--
-- Idempotente.
-- ============================================================================

-- Abre espaço: tudo que já existe desce uma posição.
UPDATE status_etapas_tela
   SET Ordem = Ordem + 1
 WHERE Tela = 'autorizacao'
   AND StatusID <> 4
   AND Ordem >= 1
   AND NOT EXISTS (SELECT 1 FROM (SELECT 1) x
                    WHERE (SELECT COUNT(*) FROM (SELECT * FROM status_etapas_tela) y
                            WHERE y.Tela = 'autorizacao' AND y.StatusID = 4) > 0);

INSERT INTO status_etapas_tela (Tela, StatusID, Ordem)
VALUES ('autorizacao', 4, 1)
ON DUPLICATE KEY UPDATE Ordem = VALUES(Ordem);

-- Conferência: a ordem final das abas de /autorizacao.
SELECT e.Ordem, e.StatusID, s.StatusNome
  FROM status_etapas_tela e
  JOIN statusautorizacao s ON s.StatusID = e.StatusID
 WHERE e.Tela = 'autorizacao'
 ORDER BY e.Ordem;
