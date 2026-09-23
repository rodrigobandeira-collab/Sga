-- =============================================================================
-- Demanda de exames — o que é pedido no PEP, por dia e convênio
-- -----------------------------------------------------------------------------
-- Alimenta a tela "Exames não trazidos". O catálogo guarda só o total acumulado
-- por exame; sem data e sem convênio não há como responder "quanto foi pedido
-- neste período" nem "por quais convênios".
--
-- A granularidade é (tipo, exame, convênio, dia): o mínimo para essas duas
-- perguntas, e o suficiente para a tabela ficar pequena — cerca de 9 mil linhas
-- para doze meses de movimento.
--
-- Preenchida por: sincronizar_exames_mv.py --demanda
-- Idempotente: pode rodar mais de uma vez.
-- =============================================================================
CREATE TABLE IF NOT EXISTS exames_demanda (
    TipoExame    VARCHAR(15)  NOT NULL,
    CodigoExame  VARCHAR(20)  NOT NULL,
    ConvenioCod  INT          NOT NULL,
    DataPedido   DATE         NOT NULL,
    Qtd          INT          NOT NULL DEFAULT 0,
    PRIMARY KEY (TipoExame, CodigoExame, ConvenioCod, DataPedido),
    KEY IX_exames_demanda_Data (DataPedido),
    KEY IX_exames_demanda_Exame (TipoExame, CodigoExame)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- A colação precisa ser a MESMA de exames_catalogo e convenios: sem isto, o
-- JOIN por TipoExame/CodigoExame estoura com
-- "Illegal mix of collations (utf8mb4_unicode_ci) and (utf8mb4_general_ci)".
-- Para bases onde a tabela já existe com a colação padrão do servidor:
ALTER TABLE exames_demanda CONVERT TO CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

SELECT COUNT(*) AS linhas FROM exames_demanda;
