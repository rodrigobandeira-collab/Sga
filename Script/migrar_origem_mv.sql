-- ============================================================================
-- Migração para receber as solicitações vindas do MV.
--
-- Contexto: até aqui `solicitacoes` recebia do NAJA (IDs numéricos puros) e da
-- entrada manual (IDs prefixados: E = externa, S = SUS, P = procedimento).
-- O MV entra como uma quarta origem, com prefixo M.
--
-- Rodar uma vez, antes do primeiro sincronismo. É idempotente.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. Origem do registro
--
-- Por que: os códigos do MV caem na mesma faixa numérica dos IDs históricos do
-- NAJA, e a PK de `solicitacoes` é só `SolicitacaoProcedID`. O prefixo M resolve
-- a colisão; esta coluna deixa a origem explícita para filtro e relatório, em vez
-- de obrigar todo mundo a interpretar o primeiro caractere do ID.
-- ----------------------------------------------------------------------------
ALTER TABLE solicitacoes
    ADD COLUMN IF NOT EXISTS Origem VARCHAR(10) NOT NULL DEFAULT 'NAJA'
        COMMENT 'NAJA | MV | EXTERNA | SUS' AFTER Marca;

ALTER TABLE solicitacoes
    ADD INDEX IF NOT EXISTS idx_origem (Origem);

-- Classifica o que já existe, pelo prefixo que o próprio sistema já usava.
UPDATE solicitacoes SET Origem = 'EXTERNA' WHERE SolicitacaoID REGEXP '^E[0-9]+$';
UPDATE solicitacoes SET Origem = 'SUS'     WHERE SolicitacaoID REGEXP '^S[0-9]+$';
UPDATE solicitacoes SET Origem = 'NAJA'    WHERE SolicitacaoID REGEXP '^[0-9]+$';

-- ----------------------------------------------------------------------------
-- 2. PacienteID passa a aceitar nulo
--
-- Por que: no MV a solicitação nasce dentro de um atendimento que nem sempre tem
-- prontuário vinculado. O nome do paciente vem junto, mas o código pode faltar.
-- ----------------------------------------------------------------------------
ALTER TABLE solicitacoes
    MODIFY COLUMN PacienteID VARCHAR(10) NULL;

-- ----------------------------------------------------------------------------
-- 3. Textos livres que o médico preenche na tela do MV
--
-- Por que: `ITPRE_MED.DS_ITPRE_MED` (observação) e `DS_JUSTIFICATIVA` (indicação
-- clínica) são preenchidos na solicitação e não tinham para onde ir no SGC.
-- ----------------------------------------------------------------------------
ALTER TABLE solicitacoes
    ADD COLUMN IF NOT EXISTS ObservacaoSolicitacao VARCHAR(2000) NULL
        COMMENT 'Observação do médico na solicitação (MV: ITPRE_MED.DS_ITPRE_MED)';

ALTER TABLE solicitacoes
    ADD COLUMN IF NOT EXISTS IndicacaoClinica VARCHAR(2000) NULL
        COMMENT 'Indicação clínica / justificativa (MV: ITPRE_MED.DS_JUSTIFICATIVA)';

-- ----------------------------------------------------------------------------
-- 4. Marca comporta o nome real da unidade
--
-- Por que: `solicitacoes.Marca` era VARCHAR(10), mas `usuario_marcas.Marca` e
-- `orientador_marcas.Marca` são VARCHAR(100). Uma marca como 'MAX DAY OFTALMO'
-- (15 caracteres) não cabia no lado da solicitação, e o filtro de acesso compara
-- justamente esses dois lados.
-- ----------------------------------------------------------------------------
ALTER TABLE solicitacoes
    MODIFY COLUMN Marca VARCHAR(100) NULL;

-- O MV não tem o conceito de marca; as solicitações que vierem de lá recebem a
-- marca padrão da unidade, senão ficam invisíveis no filtro de acesso da tela.
UPDATE solicitacoes
   SET Marca = 'MAX DAY OFTALMO'
 WHERE Origem = 'MV'
   AND (Marca IS NULL OR Marca = '');

-- ----------------------------------------------------------------------------
-- 5. Conferência
-- ----------------------------------------------------------------------------
SELECT Origem, Marca, COUNT(*) AS Total FROM solicitacoes GROUP BY Origem, Marca ORDER BY Total DESC;
