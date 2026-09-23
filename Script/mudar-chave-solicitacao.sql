START TRANSACTION;

-- ===========================================
-- DESATIVA AS CHAVES ESTRANGEIRAS TEMPORARIAMENTE
-- ===========================================
SET FOREIGN_KEY_CHECKS = 0;

-- ===========================================
-- 1️⃣ DROPA TODAS AS FKs QUE REFERENCIAM solicitacoes
-- ===========================================
ALTER TABLE agendamentos DROP FOREIGN KEY fk_agendamento_solicitacao;
ALTER TABLE autorizacao DROP FOREIGN KEY FK_Autorizacao_Solicitacao;
ALTER TABLE autorizacaostatushistorico DROP FOREIGN KEY FK_StatusHistorico_Solicitacao;
ALTER TABLE pendenciaautorizacao DROP FOREIGN KEY FK_Pendencia_Solicitacao;

-- ===========================================
-- 2️⃣ ALTERA OS CAMPOS PARA VARCHAR(10)
-- ===========================================
ALTER TABLE solicitacoes 
  MODIFY SolicitacaoID VARCHAR(10) NOT NULL,
  MODIFY SolicitacaoProcedID VARCHAR(10) NOT NULL;

ALTER TABLE agendamentos 
  MODIFY SolicitacaoID VARCHAR(10) NOT NULL,
  MODIFY SolicitacaoProcedID VARCHAR(10) NULL;

ALTER TABLE autorizacao 
  MODIFY SolicitacaoID VARCHAR(10) NOT NULL;

ALTER TABLE autorizacaostatushistorico 
  MODIFY SolicitacaoID VARCHAR(10) NOT NULL;

ALTER TABLE pendenciaautorizacao 
  MODIFY PendenciaSolicitacaoID VARCHAR(10) NOT NULL;

-- ===========================================
-- 3️⃣ RECRIA AS FKs COM OS NOVOS TIPOS
-- ===========================================
ALTER TABLE agendamentos 
  ADD CONSTRAINT fk_agendamento_solicitacao
  FOREIGN KEY (SolicitacaoID) REFERENCES solicitacoes(SolicitacaoID)
  ON UPDATE RESTRICT ON DELETE RESTRICT;

ALTER TABLE autorizacao 
  ADD CONSTRAINT FK_Autorizacao_Solicitacao
  FOREIGN KEY (SolicitacaoID) REFERENCES solicitacoes(SolicitacaoID)
  ON UPDATE CASCADE ON DELETE CASCADE;

ALTER TABLE autorizacaostatushistorico 
  ADD CONSTRAINT FK_StatusHistorico_Solicitacao
  FOREIGN KEY (SolicitacaoID) REFERENCES solicitacoes(SolicitacaoID)
  ON UPDATE CASCADE ON DELETE CASCADE;

ALTER TABLE pendenciaautorizacao 
  ADD CONSTRAINT FK_Pendencia_Solicitacao
  FOREIGN KEY (PendenciaSolicitacaoID) REFERENCES solicitacoes(SolicitacaoID)
  ON UPDATE CASCADE ON DELETE CASCADE;

-- ===========================================
-- 4️⃣ REATIVA ESTRANGEIRAS E FINALIZA
-- ===========================================
SET FOREIGN_KEY_CHECKS = 1;

COMMIT;

SELECT '✅ Migração concluída com sucesso.' AS resultado;
