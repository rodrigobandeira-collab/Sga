-- Obrigatoriedade de tipo de anexo POR convênio.
-- Se um tipo tem linhas aqui, ele é obrigatório só para esses convênios.
-- Se o tipo tem Obrigatorio=1 (global), é obrigatório para todos.
CREATE TABLE IF NOT EXISTS tipos_anexo_convenio (
    TipoAnexoID  INT NOT NULL,
    ConvenioCod  INT NOT NULL,
    PRIMARY KEY (TipoAnexoID, ConvenioCod),
    KEY idx_convenio (ConvenioCod),
    CONSTRAINT fk_tac_tipo FOREIGN KEY (TipoAnexoID)
        REFERENCES tipos_anexo (TipoAnexoID) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
SELECT COUNT(*) AS N FROM tipos_anexo_convenio;
