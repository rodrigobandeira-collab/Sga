-- ---------------------------------------------------------------------------
-- Quais convênios devem trazer solicitações
--
-- Coluna NOVA, separada de convenios.Ativo: Ativo espelha SN_ATIVO do MV e é
-- reescrito a cada sincronização — uma escolha da equipe gravada ali seria
-- desfeita na madrugada seguinte. TrazerSolicitacoes é só da equipe; nenhum
-- sincronizador escreve nela.
--
-- Default 1: ligando a coluna, nada muda de comportamento até alguém desmarcar
-- um convênio na tela de configuração.
--
-- Idempotente: pode rodar quantas vezes quiser.
-- ---------------------------------------------------------------------------

SET @existe := (SELECT COUNT(*) FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE()
                   AND TABLE_NAME = 'convenios'
                   AND COLUMN_NAME = 'TrazerSolicitacoes');
SET @sql := IF(@existe = 0,
  'ALTER TABLE convenios
     ADD COLUMN TrazerSolicitacoes TINYINT(1) NOT NULL DEFAULT 1
       COMMENT ''Escolha da equipe: 1 = solicitações deste convênio aparecem no sistema''
       AFTER Ativo',
  'SELECT ''coluna TrazerSolicitacoes já existe'' AS aviso');
PREPARE st FROM @sql; EXECUTE st; DEALLOCATE PREPARE st;

SET @existe := (SELECT COUNT(*) FROM information_schema.STATISTICS
                 WHERE TABLE_SCHEMA = DATABASE()
                   AND TABLE_NAME = 'convenios'
                   AND INDEX_NAME = 'idx_trazer');
SET @sql := IF(@existe = 0,
  'ALTER TABLE convenios ADD INDEX idx_trazer (TrazerSolicitacoes)',
  'SELECT ''índice idx_trazer já existe'' AS aviso');
PREPARE st FROM @sql; EXECUTE st; DEALLOCATE PREPARE st;

SELECT TrazerSolicitacoes, COUNT(*) AS Convenios
  FROM convenios GROUP BY TrazerSolicitacoes;
