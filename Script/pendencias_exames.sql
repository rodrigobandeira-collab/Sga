-- =============================================================================
-- Pendências em pedidos de exame
-- -----------------------------------------------------------------------------
-- Mesma situação dos comentários: pendencias_autorizacao.SolicitacaoID tem FK
-- para solicitacoes, e um pedido de exame não existe lá — o banco recusa.
--
-- Mesma solução, pelo mesmo motivo: um SEGUNDO ponto de amarração, usado só por
-- exames, em vez de derrubar a FK que protege o fluxo de cirurgia. As
-- pendências existentes continuam com SolicitacaoID preenchido.
--
-- A coluna guarda a chave do pedido (EXI3097 / EXL412), a mesma de anexos,
-- lembretes e comentários — ver exames.chave_pedido.
--
-- Idempotente: pode rodar mais de uma vez.
-- =============================================================================

-- 1) SolicitacaoID passa a aceitar nulo. A FK continua: coluna nula não é
--    verificada contra a tabela referenciada.
ALTER TABLE pendencias_autorizacao MODIFY COLUMN SolicitacaoID VARCHAR(20) NULL;

-- 2) Ponto de amarração dos exames.
SET @existe := (SELECT COUNT(*) FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE()
                   AND TABLE_NAME = 'pendencias_autorizacao'
                   AND COLUMN_NAME = 'PedidoChave');
SET @sql := IF(@existe = 0,
    'ALTER TABLE pendencias_autorizacao ADD COLUMN PedidoChave VARCHAR(20) NULL AFTER SolicitacaoID',
    'SELECT "PedidoChave já existe" AS aviso');
PREPARE cmd FROM @sql; EXECUTE cmd; DEALLOCATE PREPARE cmd;

SET @existe := (SELECT COUNT(*) FROM information_schema.STATISTICS
                 WHERE TABLE_SCHEMA = DATABASE()
                   AND TABLE_NAME = 'pendencias_autorizacao'
                   AND INDEX_NAME = 'IX_pendencias_PedidoChave');
SET @sql := IF(@existe = 0,
    'CREATE INDEX IX_pendencias_PedidoChave ON pendencias_autorizacao (PedidoChave)',
    'SELECT "índice já existe" AS aviso');
PREPARE cmd FROM @sql; EXECUTE cmd; DEALLOCATE PREPARE cmd;

-- 3) Conferência
SELECT COLUMN_NAME, IS_NULLABLE, COLUMN_TYPE
  FROM information_schema.COLUMNS
 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'pendencias_autorizacao'
 ORDER BY ORDINAL_POSITION;
