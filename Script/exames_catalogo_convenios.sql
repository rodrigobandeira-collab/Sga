-- ============================================================================
-- Catálogo de exames: código TUSS e exigência de autorização por convênio
-- ----------------------------------------------------------------------------
-- Duas mudanças:
--
--   1. TUSS na listagem. O código já existe: neste MV a tabela de faturamento é
--      a TUSS (tabela 22 do TISS) — todo CD_PRO_FAT tem 8 dígitos e bate com o
--      procedimento TUSS. Ele já vinha para exames de imagem, gravado em
--      CodigoFaturamento; para laboratório vinha NULL, embora EXA_LAB.CD_PRO_FAT
--      exista. A query 04_catalogo_exames.sql foi corrigida e agora traz os dois.
--      (DBAMV.PROCEDIMENTO_TUSS existe mas está vazia — não serve de fonte.)
--
--   2. A exigência de autorização passa a valer por convênio, e não mais para
--      todos indistintamente. Um exame marcado SEM convênio algum não exige
--      autorização de ninguém — é preciso escolher ao menos um.
--
-- ATENÇÃO na virada: exames hoje marcados com RequerAutorizacao = 1 ficam sem
-- efeito até receberem convênios. Rode a conferência do fim do arquivo antes de
-- dar por encerrado, e avise a equipe.
--
-- Rodar uma vez. É idempotente.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. Convênios
--
-- Espelho de DBAMV.CONVENIO, preenchido por
-- `python sincronizar_exames_mv.py --catalogo`. Existe para que a tela de
-- marcação não dependa do Oracle a cada abertura.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS convenios (
    ConvenioCod     INT          NOT NULL COMMENT 'CD_CONVENIO no MV',
    ConvenioNome    VARCHAR(150) NOT NULL,
    Ativo           TINYINT(1)   NOT NULL DEFAULT 1 COMMENT 'SN_ATIVO no MV',
    DataAtualizacao TIMESTAMP    NOT NULL DEFAULT current_timestamp()
                                 ON UPDATE current_timestamp(),
    PRIMARY KEY (ConvenioCod),
    KEY idx_ativo (Ativo),
    KEY idx_nome (ConvenioNome)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 2. Em quais convênios cada exame exige autorização
--
-- Sem linha aqui, o exame não exige autorização de ninguém — mesmo com
-- RequerAutorizacao = 1. As duas informações andam juntas: a flag diz "este
-- exame é controlado", as linhas dizem "para quem".
--
-- Sem FK para `convenios`: a lista vem do MV e um convênio pode sumir de lá
-- (desativado, fundido) sem que a marcação da equipe deva ser apagada em
-- silêncio. A tela mostra esses casos como convênio desconhecido.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS exames_catalogo_convenio (
    ExameCatalogoID INT       NOT NULL,
    ConvenioCod     INT       NOT NULL,
    DataInclusao    TIMESTAMP NOT NULL DEFAULT current_timestamp(),
    NomeUsuario     VARCHAR(100) NULL COMMENT 'Quem marcou, para auditoria',
    PRIMARY KEY (ExameCatalogoID, ConvenioCod),
    KEY idx_convenio (ConvenioCod),
    CONSTRAINT fk_ecc_exame FOREIGN KEY (ExameCatalogoID)
        REFERENCES exames_catalogo (ExameCatalogoID)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 3. O comentário da coluna dizia "Só imagem" — não é mais verdade.
-- ----------------------------------------------------------------------------
ALTER TABLE exames_catalogo
    MODIFY COLUMN CodigoFaturamento VARCHAR(20) DEFAULT NULL
    COMMENT 'Código TUSS: EXA_RX_CD_PRO_FAT (imagem) ou EXA_LAB.CD_PRO_FAT (lab)';

-- ============================================================================
-- Conferência pós-migração
-- ============================================================================

-- (a) Exames marcados que ficaram sem convênio — estes PARARAM de exigir
--     autorização. Se a lista vier vazia, a virada foi transparente.
SELECT e.ExameCatalogoID, e.TipoExame, e.CodigoExame, e.NomeExame,
       e.CodigoFaturamento AS TUSS
  FROM exames_catalogo e
  LEFT JOIN exames_catalogo_convenio c ON c.ExameCatalogoID = e.ExameCatalogoID
 WHERE e.RequerAutorizacao = 1
   AND c.ExameCatalogoID IS NULL
 ORDER BY e.QtdSolicitacoes DESC;

-- (b) Cobertura do TUSS no catálogo.
SELECT TipoExame,
       COUNT(*)                                                   AS Exames,
       SUM(CASE WHEN CodigoFaturamento IS NULL THEN 1 ELSE 0 END) AS SemTUSS
  FROM exames_catalogo
 GROUP BY TipoExame;
