-- =============================================================================
-- Comentários em pedidos de exame
-- -----------------------------------------------------------------------------
-- statuscomentario amarra o comentário em StatusHistoricoID, que tem FK para
-- autorizacaostatushistorico, que por sua vez tem FK para solicitacoes. Um
-- pedido de exame não existe em solicitacoes — logo, o banco RECUSA o insert.
-- Não era o botão que faltava: era onde gravar.
--
-- Duas saídas foram consideradas:
--
--   (a) derrubar a FK de autorizacaostatushistorico.SolicitacaoID, deixando
--       exames criarem histórico de etapa como as cirurgias. Resolveria
--       comentário, desfazer e painel de uma vez — mas tira do banco a garantia
--       de que todo histórico pertence a uma solicitação real, e essa garantia
--       protege o fluxo de cirurgia, que é o principal.
--
--   (b) dar ao comentário um SEGUNDO ponto de amarração, usado só por exames.
--       É o que este script faz. Nada muda para cirurgias: os comentários
--       existentes continuam com StatusHistoricoID preenchido e a FK intacta.
--
-- A coluna guarda a chave do pedido (EXI3097 / EXL412), a mesma que anexos e
-- lembretes já usam — ver exames.chave_pedido.
--
-- Idempotente: pode rodar mais de uma vez.
-- =============================================================================

-- 1) StatusHistoricoID passa a aceitar nulo (comentário de exame não tem etapa
--    na tabela de histórico de cirurgia).
ALTER TABLE statuscomentario MODIFY COLUMN StatusHistoricoID INT NULL;

-- 2) Ponto de amarração dos exames.
SET @existe := (SELECT COUNT(*) FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE()
                   AND TABLE_NAME = 'statuscomentario'
                   AND COLUMN_NAME = 'PedidoChave');
SET @sql := IF(@existe = 0,
    'ALTER TABLE statuscomentario ADD COLUMN PedidoChave VARCHAR(20) NULL AFTER StatusHistoricoID',
    'SELECT "PedidoChave já existe" AS aviso');
PREPARE cmd FROM @sql; EXECUTE cmd; DEALLOCATE PREPARE cmd;

SET @existe := (SELECT COUNT(*) FROM information_schema.STATISTICS
                 WHERE TABLE_SCHEMA = DATABASE()
                   AND TABLE_NAME = 'statuscomentario'
                   AND INDEX_NAME = 'IX_statuscomentario_PedidoChave');
SET @sql := IF(@existe = 0,
    'CREATE INDEX IX_statuscomentario_PedidoChave ON statuscomentario (PedidoChave)',
    'SELECT "índice já existe" AS aviso');
PREPARE cmd FROM @sql; EXECUTE cmd; DEALLOCATE PREPARE cmd;

-- 3) Conferência
SELECT COLUMN_NAME, IS_NULLABLE, COLUMN_TYPE
  FROM information_schema.COLUMNS
 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'statuscomentario'
 ORDER BY ORDINAL_POSITION;
