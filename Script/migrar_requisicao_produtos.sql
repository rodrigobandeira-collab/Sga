-- ============================================================
-- MIGRAÇÃO: REQ_Produtos (JSON) -> solicitacao_requisicao_produto
-- Execute este script se sua tabela ainda tem a coluna REQ_Produtos
-- ============================================================

-- 1. Criar tabela de produtos (se não existir)
CREATE TABLE IF NOT EXISTS solicitacao_requisicao_produto (
    SolicitacaoID INT(11) NOT NULL,
    Ordem INT(11) NOT NULL DEFAULT 1,
    CD_Produto VARCHAR(50) NOT NULL,
    DS_Produto VARCHAR(500) NULL DEFAULT NULL,
    PRIMARY KEY (SolicitacaoID, Ordem) USING BTREE,
    INDEX idx_srp_solicitacao (SolicitacaoID) USING BTREE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;

-- 2. Remover produtos já migrados (evita duplicata)
DELETE srp FROM solicitacao_requisicao_produto srp
INNER JOIN solicitacao_requisicao sr ON sr.SolicitacaoID = srp.SolicitacaoID
WHERE sr.REQ_Produtos IS NOT NULL AND sr.REQ_Produtos != '' AND JSON_VALID(sr.REQ_Produtos) = 1;

-- 3. Migrar dados do JSON para a tabela separada (MySQL 8.0.4+)
INSERT INTO solicitacao_requisicao_produto (SolicitacaoID, Ordem, CD_Produto, DS_Produto)
SELECT 
    sr.SolicitacaoID,
    jt.ordem,
    COALESCE(NULLIF(TRIM(jt.CD_Produto), ''), '-'),
    COALESCE(TRIM(jt.DS_Produto), '')
FROM solicitacao_requisicao sr
CROSS JOIN JSON_TABLE(
    sr.REQ_Produtos,
    '$[*]' COLUMNS (
        ordem FOR ORDINALITY,
        CD_Produto VARCHAR(50) PATH '$.CD_Produto',
        DS_Produto VARCHAR(500) PATH '$.DS_Produto'
    )
) AS jt
WHERE sr.REQ_Produtos IS NOT NULL 
  AND JSON_VALID(sr.REQ_Produtos) = 1
  AND JSON_LENGTH(sr.REQ_Produtos) > 0;

-- 4. Remover coluna REQ_Produtos
-- OBS: Se der erro "Can't DROP CONSTRAINT", a constraint pode ter outro nome ou já foi removida.
--      Nesse caso, execute apenas o DROP COLUMN abaixo (pode funcionar).
--      Ou descubra o nome real: SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS 
--      WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='solicitacao_requisicao' AND CONSTRAINT_TYPE='CHECK';

-- Tentar apenas DROP COLUMN (em muitos MySQL a constraint é removida junto)
ALTER TABLE solicitacao_requisicao DROP COLUMN REQ_Produtos;
