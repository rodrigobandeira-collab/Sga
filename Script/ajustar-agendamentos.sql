ALTER TABLE `agendamentos`
    ADD COLUMN `NovoAgendamentoID` INT(11) NULL DEFAULT NULL AFTER `StatusAgendamento`;

ALTER TABLE `agendamentos`
    MODIFY COLUMN `SolicitacaoID` VARCHAR(20) NOT NULL COLLATE 'utf8mb4_uca1400_ai_ci',
    MODIFY COLUMN `Lateralidade` VARCHAR(30) NULL DEFAULT NULL COLLATE 'utf8mb4_uca1400_ai_ci';

ALTER TABLE `solicitacoes`
    ADD COLUMN `Atendimento` INT(11) NULL DEFAULT NULL AFTER `CirurgiaISN`;

ALTER TABLE `solicitacoes`
    MODIFY COLUMN `SolicitacaoID` VARCHAR(20) NOT NULL COLLATE 'utf8mb4_uca1400_ai_ci',
    MODIFY COLUMN `Marca` VARCHAR(10) NULL DEFAULT NULL COLLATE 'utf8mb4_uca1400_ai_ci',
    MODIFY COLUMN `CirurgiaISN` VARCHAR(20) NULL DEFAULT NULL COLLATE 'utf8mb4_uca1400_ai_ci';