-- ============================================================================
-- Índices para as telas de listagem
-- ----------------------------------------------------------------------------
-- `solicitacoes` é a tabela central do sistema e hoje só tem índice na chave e
-- em Origem. Todas as telas filtram por Marca e ConvenioCod, e os multiselects
-- filtram por MedicoNome, ConvenioNome, EmpresaNome — nenhuma dessas colunas é
-- indexada, então cada abertura de tela varre a tabela inteira.
--
-- Isso não aparece no ambiente de homologação (38 linhas); aparece em produção,
-- e piora à medida que a tabela cresce.
--
-- ATENÇÃO ao rodar em produção: criar índice bloqueia escrita na tabela pelo
-- tempo da criação. Em tabela grande, rode em janela de baixo movimento. O
-- MariaDB 10.11 faz ALGORITHM=INPLACE para índice secundário, o que reduz
-- bastante o bloqueio, mas não o elimina.
--
-- Confira o tamanho antes de decidir a janela:
--     SELECT COUNT(*) FROM solicitacoes;
--
-- Idempotente por construção: cada bloco checa se o índice já existe.
-- ============================================================================

DELIMITER //

DROP PROCEDURE IF EXISTS criar_indice_se_faltar //
CREATE PROCEDURE criar_indice_se_faltar(
    IN p_tabela VARCHAR(64), IN p_indice VARCHAR(64), IN p_colunas VARCHAR(255))
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.STATISTICS
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = p_tabela
                      AND INDEX_NAME = p_indice) THEN
        SET @sql = CONCAT('CREATE INDEX ', p_indice, ' ON ', p_tabela, ' (', p_colunas, ')');
        PREPARE st FROM @sql; EXECUTE st; DEALLOCATE PREPARE st;
        SELECT CONCAT('criado: ', p_tabela, '.', p_indice) AS resultado;
    ELSE
        SELECT CONCAT('já existia: ', p_tabela, '.', p_indice) AS resultado;
    END IF;
END //

DELIMITER ;

-- ----------------------------------------------------------------------------
-- solicitacoes — o WHERE base de toda tela é (Marca, ConvenioCod)
-- ----------------------------------------------------------------------------
CALL criar_indice_se_faltar('solicitacoes', 'idx_marca_convenio', 'Marca, ConvenioCod');

-- Multiselects de filtro: cada um monta um IN (...) sobre a coluna.
CALL criar_indice_se_faltar('solicitacoes', 'idx_medico',   'MedicoNome');
CALL criar_indice_se_faltar('solicitacoes', 'idx_convenio', 'ConvenioNome');
CALL criar_indice_se_faltar('solicitacoes', 'idx_empresa',  'EmpresaNome');

-- Busca por paciente e ordenação/filtro por data.
CALL criar_indice_se_faltar('solicitacoes', 'idx_paciente', 'PacienteNome');
CALL criar_indice_se_faltar('solicitacoes', 'idx_data_sol', 'DataSolicitacao');

-- ----------------------------------------------------------------------------
-- autorizacaostatushistorico
--
-- (SolicitacaoID, Posicao) cobre tanto o MAX(StatusHistoricoID) por solicitação
-- que as telas de autorização usam, quanto o FIRST_VALUE(... ORDER BY Posicao)
-- de calcular_duracao_etapas_em_lote. Só SolicitacaoID, como está hoje, obriga a
-- ordenar em memória a cada solicitação.
-- ----------------------------------------------------------------------------
CALL criar_indice_se_faltar('autorizacaostatushistorico', 'idx_solic_posicao',
                            'SolicitacaoID, Posicao');

DROP PROCEDURE IF EXISTS criar_indice_se_faltar;

-- ============================================================================
-- Conferência
-- ============================================================================
SELECT TABLE_NAME, INDEX_NAME, GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX) AS Colunas
  FROM information_schema.STATISTICS
 WHERE TABLE_SCHEMA = DATABASE()
   AND TABLE_NAME IN ('solicitacoes', 'autorizacaostatushistorico')
 GROUP BY TABLE_NAME, INDEX_NAME
 ORDER BY TABLE_NAME, INDEX_NAME;
