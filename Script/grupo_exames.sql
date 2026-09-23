-- =============================================================================
-- Grupo do procedimento no catálogo de exames
-- -----------------------------------------------------------------------------
-- O MV classifica cada procedimento faturável em um grupo
-- (DBAMV.GRU_PRO.DS_GRU_PRO): "OFTALMOLOGIA AMBULATORIO", "ULTRASSONOGRAFIA
-- DIAGNOSTICA", "METODOS DIAGNOSTICOS POR IMAGEM"...
--
-- O caminho até ele é o código de faturamento que o catálogo já guarda:
--     EXA_RX.EXA_RX_CD_PRO_FAT -> PRO_FAT.CD_PRO_FAT -> PRO_FAT.CD_GRU_PRO -> GRU_PRO
--     EXA_LAB.CD_PRO_FAT       -> idem
--
-- As colunas entram como nulas e são preenchidas pelo sincronizador
-- (sincronizar_exames_mv.py --catalogo).
--
-- Idempotente: pode rodar mais de uma vez.
-- =============================================================================

SET @existe := (SELECT COUNT(*) FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'exames_catalogo'
                   AND COLUMN_NAME = 'GrupoNome');
SET @sql := IF(@existe = 0,
    'ALTER TABLE exames_catalogo
        ADD COLUMN GrupoCod INT NULL AFTER CodigoFaturamento,
        ADD COLUMN GrupoNome VARCHAR(120) NULL AFTER GrupoCod',
    'SELECT "GrupoNome já existe" AS aviso');
PREPARE cmd FROM @sql; EXECUTE cmd; DEALLOCATE PREPARE cmd;

SET @existe := (SELECT COUNT(*) FROM information_schema.STATISTICS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'exames_catalogo'
                   AND INDEX_NAME = 'IX_exames_catalogo_Grupo');
SET @sql := IF(@existe = 0,
    'CREATE INDEX IX_exames_catalogo_Grupo ON exames_catalogo (GrupoNome)',
    'SELECT "índice já existe" AS aviso');
PREPARE cmd FROM @sql; EXECUTE cmd; DEALLOCATE PREPARE cmd;

SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE
  FROM information_schema.COLUMNS
 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'exames_catalogo'
 ORDER BY ORDINAL_POSITION;
