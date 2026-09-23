-- ============================================================
-- Requisição Vinculada: tabela principal + produtos separados
-- ============================================================

-- 1. Tabela principal (sem REQ_Produtos - produtos vão para tabela separada)
CREATE TABLE IF NOT EXISTS solicitacao_requisicao (
    SolicitacaoID INT(11) NOT NULL,
    REQ_Num INT(11) NOT NULL,
    REQ_Data DATETIME NULL DEFAULT NULL,
    REQ_DtAtend DATETIME NULL DEFAULT NULL,
    REQ_Obs TEXT NULL DEFAULT NULL,
    UsuarioID INT(11) NULL DEFAULT NULL,
    DataVinculacao DATETIME NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (SolicitacaoID) USING BTREE,
    INDEX idx_req_num (REQ_Num) USING BTREE,
    INDEX idx_req_data (REQ_Data) USING BTREE,
    INDEX idx_req_dt_atend (REQ_DtAtend) USING BTREE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;

-- 2. Tabela de produtos (um registro por produto, separado)
CREATE TABLE IF NOT EXISTS solicitacao_requisicao_produto (
    SolicitacaoID INT(11) NOT NULL,
    Ordem INT(11) NOT NULL DEFAULT 1,
    CD_Produto VARCHAR(50) NOT NULL,
    DS_Produto VARCHAR(500) NULL DEFAULT NULL,
    PRIMARY KEY (SolicitacaoID, Ordem) USING BTREE,
    INDEX idx_srp_solicitacao (SolicitacaoID) USING BTREE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;

-- ============================================================
-- MIGRAÇÃO: Se a tabela já tem REQ_Produtos (JSON), executar:
-- ============================================================

-- Passo 1: Migrar produtos do JSON para a tabela separada (MySQL 8+)
-- INSERT INTO solicitacao_requisicao_produto (SolicitacaoID, Ordem, CD_Produto, DS_Produto)
-- SELECT 
--     sr.SolicitacaoID,
--     jt.ordem,
--     COALESCE(NULLIF(TRIM(jt.CD_Produto), ''), '-'),
--     COALESCE(TRIM(jt.DS_Produto), '')
-- FROM solicitacao_requisicao sr
-- CROSS JOIN JSON_TABLE(
--     sr.REQ_Produtos,
--     '$[*]' COLUMNS (
--         ordem FOR ORDINALITY,
--         CD_Produto VARCHAR(50) PATH '$.CD_Produto',
--         DS_Produto VARCHAR(500) PATH '$.DS_Produto'
--     )
-- ) AS jt
-- WHERE sr.REQ_Produtos IS NOT NULL 
--   AND JSON_VALID(sr.REQ_Produtos) = 1
--   AND JSON_LENGTH(sr.REQ_Produtos) > 0
-- ON DUPLICATE KEY UPDATE CD_Produto = VALUES(CD_Produto), DS_Produto = VALUES(DS_Produto);

-- Passo 2: Remover constraint CHECK (se existir)
-- ALTER TABLE solicitacao_requisicao DROP CONSTRAINT REQ_Produtos;

-- Passo 3: Remover coluna REQ_Produtos
-- ALTER TABLE solicitacao_requisicao DROP COLUMN REQ_Produtos;

-- ============================================================
-- MIGRAÇÃO ALTERNATIVA (MySQL 5.7 ou sem JSON_TABLE):
-- Executar o script Python ou rodar a aplicação - a migração
-- é feita automaticamente pelo _ensure_solicitacao_requisicao_table
-- ============================================================

-- ============================================================
-- Adicionar UsuarioID (usuário que fez o vínculo) se não existir:
-- ============================================================
-- ALTER TABLE solicitacao_requisicao ADD COLUMN UsuarioID INT(11) NULL DEFAULT NULL AFTER REQ_Obs;
