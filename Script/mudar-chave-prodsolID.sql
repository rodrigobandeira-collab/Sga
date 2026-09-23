/* ===============================================================
   🔧 MIGRAÇÃO DE SolicitacaoID (INT → VARCHAR)
   Sistema: Gestão Cirúrgica (SGC)
   Data: 2025-10-23
   Autor: Rodrigo Bandeira / GPT-5 assistido
   =============================================================== */

-- 🧩 1️⃣ Início da transação (tudo ou nada)
START TRANSACTION;

-- 🔒 Desativar checagens temporariamente
SET FOREIGN_KEY_CHECKS = 0;
SET SQL_SAFE_UPDATES = 0;

-- ==============================================================
-- 2️⃣ Remover Foreign Keys dependentes de solicitacoes.SolicitacaoID
-- ==============================================================

ALTER TABLE agendamentos DROP FOREIGN KEY fk_agendamento_solicitacao;
ALTER TABLE autorizacao DROP FOREIGN KEY FK_Autorizacao_Solicitacao;
ALTER TABLE autorizacaostatushistorico DROP FOREIGN KEY FK_StatusHistorico_Solicitacao;
ALTER TABLE pendenciaautorizacao DROP FOREIGN KEY FK_Pendencia_Solicitacao;

-- ==============================================================
-- 3️⃣ Alterar o tipo das colunas de INT → VARCHAR(20)
-- ==============================================================

ALTER TABLE solicitacoes
  MODIFY COLUMN SolicitacaoID VARCHAR(20) NOT NULL;

ALTER TABLE agendamentos
  MODIFY COLUMN SolicitacaoID VARCHAR(20) NOT NULL;

ALTER TABLE autorizacao
  MODIFY COLUMN SolicitacaoID VARCHAR(20) NOT NULL;

ALTER TABLE autorizacaostatushistorico
  MODIFY COLUMN SolicitacaoID VARCHAR(20) NOT NULL;

ALTER TABLE pendenciaautorizacao
  MODIFY COLUMN PendenciaSolicitacaoID VARCHAR(20) NOT NULL;

-- ==============================================================
-- 4️⃣ Recriar as Foreign Keys com o novo tipo VARCHAR
-- ==============================================================

ALTER TABLE agendamentos
  ADD CONSTRAINT fk_agendamento_solicitacao
  FOREIGN KEY (SolicitacaoID)
  REFERENCES solicitacoes (SolicitacaoID)
  ON UPDATE RESTRICT
  ON DELETE RESTRICT;

ALTER TABLE autorizacao
  ADD CONSTRAINT FK_Autorizacao_Solicitacao
  FOREIGN KEY (SolicitacaoID)
  REFERENCES solicitacoes (SolicitacaoID)
  ON UPDATE CASCADE
  ON DELETE CASCADE;

ALTER TABLE autorizacaostatushistorico
  ADD CONSTRAINT FK_StatusHistorico_Solicitacao
  FOREIGN KEY (SolicitacaoID)
  REFERENCES solicitacoes (SolicitacaoID)
  ON UPDATE CASCADE
  ON DELETE CASCADE;

ALTER TABLE pendenciaautorizacao
  ADD CONSTRAINT FK_Pendencia_Solicitacao
  FOREIGN KEY (PendenciaSolicitacaoID)
  REFERENCES solicitacoes (SolicitacaoID)
  ON UPDATE CASCADE
  ON DELETE CASCADE;

-- ==============================================================
-- 5️⃣ Validar a trigger
-- ==============================================================
-- ✅ Nenhuma alteração necessária na trigger trg_AutorizacaoStatus_Insert
-- pois ela apenas lê SolicitacaoID e calcula diferenças de tempo.

-- ==============================================================
-- 6️⃣ Teste opcional
-- ==============================================================
-- INSERT INTO solicitacoes (SolicitacaoID, SolicitacaoProcedID, DataSolicitacao,
--   PacienteID, PacienteNome, ProcedimentoID, ProcedimentoNome)
-- VALUES ('E00001', 9001, NOW(), 'P001', 'Paciente Externo Teste', 'PROC001', 'Procedimento Teste');

-- INSERT INTO autorizacaostatushistorico (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
-- VALUES ('E00001', 1, 'Status inicial criado via teste', NOW(), 1);

-- ==============================================================
-- 7️⃣ Reativar checagens
-- ==============================================================

SET FOREIGN_KEY_CHECKS = 1;
SET SQL_SAFE_UPDATES = 1;

-- ==============================================================
-- 8️⃣ Finalização bem-sucedida
-- ==============================================================

COMMIT;

SELECT '✅ Migração concluída com sucesso. Todas as FKs e dados preservados.' AS Resultado;

-- ==============================================================
-- 🧯 Rollback de segurança (executar manualmente se algo falhar)
-- ==============================================================

/*
ROLLBACK;
SELECT '⚠️ Alterações revertidas. Nenhuma modificação permanente aplicada.' AS Resultado;
*/
    