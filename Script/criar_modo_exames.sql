-- ============================================================================
-- Modo Exames — solicitações de exame vindas do PEP do MV.
--
-- Duas tabelas:
--   exames_catalogo      o que a equipe marca como "exige autorização"
--   solicitacoes_exames  as solicitações que caem no filtro dessa marcação
--
-- Ficam separadas de `solicitacoes` (cirurgias) de propósito: em 2026 são ~11 mil
-- itens de exame contra 21 de cirurgia, e misturar afogaria as telas cirúrgicas.
--
-- Rodar uma vez. É idempotente.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. Catálogo de exames
--
-- Alimentado a partir do MV com o que já foi efetivamente solicitado. A coluna
-- RequerAutorizacao é o único campo editado pela equipe — o resto é espelho do MV
-- e é sobrescrito a cada atualização do catálogo.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS exames_catalogo (
    ExameCatalogoID    INT AUTO_INCREMENT PRIMARY KEY,
    TipoExame          VARCHAR(15)  NOT NULL COMMENT 'IMAGEM | LABORATORIO',
    CodigoExame        VARCHAR(20)  NOT NULL COMMENT 'CD_EXA_RX ou CD_EXA_LAB no MV',
    NomeExame          VARCHAR(255) NOT NULL,
    CodigoFaturamento  VARCHAR(20)  NULL COMMENT 'Só imagem: EXA_RX_CD_PRO_FAT',
    RequerAutorizacao  TINYINT(1)   NOT NULL DEFAULT 0,
    QtdSolicitacoes    INT          NOT NULL DEFAULT 0 COMMENT 'Quantas vezes foi pedido no MV',
    UltimaSolicitacao  DATETIME     NULL,
    DataAtualizacao    TIMESTAMP    NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp(),
    UNIQUE KEY uq_exame (TipoExame, CodigoExame),
    KEY idx_requer (RequerAutorizacao),
    KEY idx_nome (NomeExame)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 2. Solicitações de exame
--
-- Só entra aqui o que estiver marcado como RequerAutorizacao no catálogo — é o
-- filtro que mantém o volume administrável.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS solicitacoes_exames (
    SolicitacaoExameID INT AUTO_INCREMENT PRIMARY KEY,
    TipoExame          VARCHAR(15)  NOT NULL,
    PedidoID           VARCHAR(20)  NOT NULL COMMENT 'CD_PED_RX / CD_PED_LAB',
    PedidoItemID       VARCHAR(20)  NOT NULL COMMENT 'CD_ITPED_RX / CD_ITPED_LAB',
    DataSolicitacao    DATETIME     NOT NULL,
    PacienteID         VARCHAR(10)  NULL,
    PacienteNome       VARCHAR(255) NOT NULL,
    PacienteTelefone   VARCHAR(50)  NULL,
    CodigoExame        VARCHAR(20)  NOT NULL,
    NomeExame          VARCHAR(255) NOT NULL,
    Lateralidade       VARCHAR(30)  NULL,
    MedicoCod          INT          NULL,
    MedicoNome         VARCHAR(255) NULL,
    ConvenioCod        INT          NULL,
    ConvenioNome       VARCHAR(255) NULL,
    Atendimento        INT          NULL,
    Realizado          CHAR(1)      NULL COMMENT 'S/N no MV',
    DataRealizacao     DATETIME     NULL,
    SenhaAutorizacao   VARCHAR(50)  NULL COMMENT 'Senha da autorização, quando o MV já tem',
    StatusID           INT          NULL COMMENT 'Status no fluxo de autorização do SGC',
    Observacao         VARCHAR(2000) NULL,
    Marca              VARCHAR(100) NULL,
    Origem             VARCHAR(10)  NOT NULL DEFAULT 'MV',
    data_sincronizacao TIMESTAMP    NOT NULL DEFAULT current_timestamp(),
    -- O par tipo+item é a chave natural do MV; impede duplicar a cada rodada.
    UNIQUE KEY uq_pedido_item (TipoExame, PedidoItemID),
    KEY idx_data (DataSolicitacao),
    KEY idx_paciente (PacienteNome),
    KEY idx_status (StatusID),
    KEY idx_exame (TipoExame, CodigoExame),
    CONSTRAINT fk_solicexame_status FOREIGN KEY (StatusID)
        REFERENCES statusautorizacao (StatusID) ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 3. Módulo no controle de acesso por perfil
-- ----------------------------------------------------------------------------
INSERT IGNORE INTO perfil_modulo (PerfilID, Modulo)
SELECT PerfilID, 'Exames' FROM perfis WHERE PerfilID IN (1, 2);

-- ----------------------------------------------------------------------------
-- 4. Conferência
-- ----------------------------------------------------------------------------
SELECT
    (SELECT COUNT(*) FROM exames_catalogo)                                AS ExamesNoCatalogo,
    (SELECT COUNT(*) FROM exames_catalogo WHERE RequerAutorizacao = 1)    AS MarcadosParaAutorizacao,
    (SELECT COUNT(*) FROM solicitacoes_exames)                            AS SolicitacoesImportadas;

-- ----------------------------------------------------------------------------
-- 5. Etapas do fluxo de exames
--
-- Reaproveita o mecanismo que o SGC já usa nas telas de autorização:
--   status_etapas_tela  quais status viram aba na tela, e em que ordem
--   status_transicao    para onde cada etapa pode enviar
--
-- Atenção: `status_transicao` é compartilhada com o fluxo de cirurgia. As regras
-- abaixo usam os status do fluxo de exame; ao configurar a cirurgia, conferir se
-- alguma origem coincide.
-- ----------------------------------------------------------------------------
INSERT IGNORE INTO tela (TelaNome, TelaSlug, Ordem, Ativo) VALUES ('Fila de Exames', 'exames', 1, 1);

INSERT IGNORE INTO status_etapas_tela (Tela, StatusID, Ordem) VALUES
    ('exames', 1, 1),   -- Solicitada
    ('exames', 2, 2),   -- Em Análise
    ('exames', 4, 3),   -- Pendência
    ('exames', 3, 4),   -- Autorizada
    ('exames', 7, 5),   -- Realizada
    ('exames', 5, 6);   -- Negada

INSERT IGNORE INTO status_transicao (StatusOrigemID, StatusDestinoID) VALUES
    (1, 2), (1, 5),           -- Solicitada  -> Em Análise, Negada
    (2, 3), (2, 4), (2, 5),   -- Em Análise  -> Autorizada, Pendência, Negada
    (4, 2), (4, 5),           -- Pendência   -> Em Análise, Negada
    (3, 7), (3, 4),           -- Autorizada  -> Realizada, Pendência
    (5, 1);                   -- Negada      -> Solicitada (reabrir)
