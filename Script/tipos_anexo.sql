-- ---------------------------------------------------------------------------
-- Tipos de anexo (documentos) + vínculo no anexo
--
-- Espelha a tela de "Tipos de Anexo" do MV: cada anexo enviado passa a ter um
-- tipo (Carteirinha, Guia autorizada, Pedido médico...), e a equipe pode criar
-- novos tipos e marcar quais são obrigatórios.
--
-- O gate de Documentação -> Pré-autorização usa Obrigatorio=1: só deixa avançar
-- quando todos os tipos obrigatórios (e ativos) têm anexo naquela solicitação.
--
-- Idempotente.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS tipos_anexo (
    TipoAnexoID        INT AUTO_INCREMENT PRIMARY KEY,
    Nome               VARCHAR(120) NOT NULL,
    Descricao          VARCHAR(255) NULL,
    CodigoIntegracao   VARCHAR(60)  NULL COMMENT 'Cód. integração com o MV',
    Carater            VARCHAR(60)  NULL,
    Obrigatorio        TINYINT(1) NOT NULL DEFAULT 0,
    ObrigatorioMedico  TINYINT(1) NOT NULL DEFAULT 0,
    GeraPendencia      TINYINT(1) NOT NULL DEFAULT 0,
    Ativo              TINYINT(1) NOT NULL DEFAULT 1,
    Ordem              INT NOT NULL DEFAULT 0,
    DataCriacao        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_tipos_anexo_nome (Nome),
    KEY idx_ativo (Ativo),
    KEY idx_obrigatorio (Obrigatorio)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Coluna de vínculo no anexo (nullable: anexos antigos ficam sem tipo).
SET @existe := (SELECT COUNT(*) FROM information_schema.COLUMNS
                 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'anexossolicitacao'
                   AND COLUMN_NAME = 'TipoAnexoID');
SET @sql := IF(@existe = 0,
  'ALTER TABLE anexossolicitacao ADD COLUMN TipoAnexoID INT NULL AFTER AnexoNome,
     ADD KEY idx_tipo (TipoAnexoID)',
  'SELECT ''coluna TipoAnexoID já existe'' AS aviso');
PREPARE st FROM @sql; EXECUTE st; DEALLOCATE PREPARE st;

-- Semente: os tipos do print (todos ativos, nenhum obrigatório por padrão —
-- a equipe marca depois quais são obrigatórios).
INSERT INTO tipos_anexo (Nome, Ativo, Ordem) VALUES
  ('CARTEIRINHA DO PACIENTE', 1, 1),
  ('COTAÇÃO OPME 1',          1, 2),
  ('COTAÇÃO OPME 2',          1, 3),
  ('COTAÇÃO OPME 3',          1, 4),
  ('GUIA AUTORIZADA',         1, 5),
  ('ORÇAMENTO PARTICULAR',    1, 6),
  ('PEDIDO MÉDICO',           1, 7),
  ('RELATÓRIO/EXAMES',        1, 8)
ON DUPLICATE KEY UPDATE Nome = VALUES(Nome);

SELECT COUNT(*) AS TiposCadastrados FROM tipos_anexo;
