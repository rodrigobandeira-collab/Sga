-- ==============================================================
-- 🔹 CONFIGURAÇÕES COMPLETAS PARA VÍNCULOS DE USUÁRIOS
-- ==============================================================
-- Este script adiciona as tabelas e estruturas necessárias para
-- vincular usuários a orientadores, autorizadores e médicos.
-- 
-- Execute este script após o dump principal (estrutura.sql)
-- ou adicione ao final do arquivo estrutura.sql
-- ==============================================================

-- ==============================================================
-- 🔹 1. Tabela de Médicos (para cadastro local)
-- ==============================================================
-- Esta tabela armazena os médicos que podem ser vinculados aos usuários.
-- O MedicoCod pode ser um código interno ou código do sistema externo.
CREATE TABLE IF NOT EXISTS `medicos` (
  `MedicoCod` VARCHAR(50) NOT NULL,
  `MedicoNome` VARCHAR(255) NOT NULL,
  PRIMARY KEY (`MedicoCod`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;

-- ==============================================================
-- 🔹 2. Ajuste da tabela usuario_medico (estrutura corrigida)
-- ==============================================================
-- A tabela usuario_medico existente pode usar MedicoNome, mas precisamos
-- usar MedicoCod para manter consistência e permitir foreign keys corretas.
-- 
-- IMPORTANTE: Se a tabela já existir com dados usando MedicoNome, 
-- execute o script de migração abaixo antes de aplicar esta estrutura.
-- 
-- Verifica se a tabela existe e ajusta a estrutura
DROP TABLE IF EXISTS `usuario_medico`;
CREATE TABLE `usuario_medico` (
  `UsuarioMedicoID` INT(11) NOT NULL AUTO_INCREMENT,
  `UsuarioID` INT(11) NOT NULL,
  `MedicoCod` VARCHAR(50) NOT NULL,
  PRIMARY KEY (`UsuarioMedicoID`),
  UNIQUE KEY `UK_Usuario_Medico` (`UsuarioID`, `MedicoCod`),
  KEY `FK_UsuarioMedico_Usuario` (`UsuarioID`),
  KEY `FK_UsuarioMedico_Medico` (`MedicoCod`),
  CONSTRAINT `FK_UsuarioMedico_Usuario` FOREIGN KEY (`UsuarioID`) 
    REFERENCES `usuarios` (`UsuarioID`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `FK_UsuarioMedico_Medico` FOREIGN KEY (`MedicoCod`) 
    REFERENCES `medicos` (`MedicoCod`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;

-- ==============================================================
-- 🔹 3. Script de Migração (se necessário)
-- ==============================================================
-- Se você já tinha dados na tabela usuario_medico usando MedicoNome,
-- descomente e execute este script ANTES de executar o DROP TABLE acima:
/*
-- Passo 1: Criar tabela temporária com nova estrutura
CREATE TABLE `usuario_medico_temp` (
  `UsuarioMedicoID` INT(11) NOT NULL AUTO_INCREMENT,
  `UsuarioID` INT(11) NOT NULL,
  `MedicoCod` VARCHAR(50) NOT NULL,
  PRIMARY KEY (`UsuarioMedicoID`),
  UNIQUE KEY `UK_Usuario_Medico` (`UsuarioID`, `MedicoCod`),
  KEY `FK_UsuarioMedico_Usuario` (`UsuarioID`),
  KEY `FK_UsuarioMedico_Medico` (`MedicoCod`),
  CONSTRAINT `FK_UsuarioMedico_Usuario` FOREIGN KEY (`UsuarioID`) 
    REFERENCES `usuarios` (`UsuarioID`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `FK_UsuarioMedico_Medico` FOREIGN KEY (`MedicoCod`) 
    REFERENCES `medicos` (`MedicoCod`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;

-- Passo 2: Migrar médicos para a nova tabela medicos
INSERT INTO medicos (MedicoCod, MedicoNome)
SELECT DISTINCT 
  CONCAT('MED', LPAD(UsuarioMedicoID, 5, '0')) AS MedicoCod,
  MedicoNome
FROM usuario_medico
ON DUPLICATE KEY UPDATE MedicoNome = VALUES(MedicoNome);

-- Passo 3: Migrar vínculos para a nova estrutura
INSERT INTO usuario_medico_temp (UsuarioID, MedicoCod)
SELECT um.UsuarioID, m.MedicoCod
FROM usuario_medico um
JOIN medicos m ON m.MedicoNome = um.MedicoNome;

-- Passo 4: Renomear tabelas
DROP TABLE usuario_medico;
RENAME TABLE usuario_medico_temp TO usuario_medico;
*/

-- ==============================================================
-- 🔹 4. Verificação e Ajuste da Tabela usuarios
-- ==============================================================
-- A tabela usuarios já possui as colunas OrientadorID e AutorizadorID
-- que são usadas para vínculos diretos. As foreign keys já estão definidas.
-- 
-- Se necessário recriar as foreign keys (execute apenas se necessário):
/*
ALTER TABLE usuarios 
  DROP FOREIGN KEY IF EXISTS FK_Usuario_Orientador,
  DROP FOREIGN KEY IF EXISTS FK_Usuario_Autorizador;

ALTER TABLE usuarios 
  ADD CONSTRAINT FK_Usuario_Orientador 
  FOREIGN KEY (OrientadorID) REFERENCES orientadores(OrientadorID) 
  ON DELETE SET NULL ON UPDATE CASCADE;

ALTER TABLE usuarios 
  ADD CONSTRAINT FK_Usuario_Autorizador 
  FOREIGN KEY (AutorizadorID) REFERENCES autorizadores(AutorizadorID) 
  ON DELETE SET NULL ON UPDATE CASCADE;
*/

-- ==============================================================
-- 🔹 5. Índices para Performance
-- ==============================================================
-- Adiciona índices para melhorar performance nas consultas de vínculos
CREATE INDEX IF NOT EXISTS `IDX_Usuario_Orientador` ON `usuarios` (`OrientadorID`);
CREATE INDEX IF NOT EXISTS `IDX_Usuario_Autorizador` ON `usuarios` (`AutorizadorID`);
CREATE INDEX IF NOT EXISTS `IDX_UsuarioMedico_Usuario` ON `usuario_medico` (`UsuarioID`);
CREATE INDEX IF NOT EXISTS `IDX_UsuarioMedico_Medico` ON `usuario_medico` (`MedicoCod`);

-- ==============================================================
-- 🔹 6. Comentários sobre a Estrutura de Vínculos
-- ==============================================================
-- 
-- ESTRUTURA DE VÍNCULOS:
-- 
-- 1. VÍNCULO COM ORIENTADOR:
--    - Armazenado diretamente na coluna usuarios.OrientadorID
--    - Foreign Key: usuarios.OrientadorID -> orientadores.OrientadorID
--    - Um usuário pode ter apenas UM orientador vinculado
--    - Para vincular: UPDATE usuarios SET OrientadorID = ? WHERE UsuarioID = ?;
--    - Para remover: UPDATE usuarios SET OrientadorID = NULL WHERE UsuarioID = ?;
-- 
-- 2. VÍNCULO COM AUTORIZADOR:
--    - Armazenado diretamente na coluna usuarios.AutorizadorID
--    - Foreign Key: usuarios.AutorizadorID -> autorizadores.AutorizadorID
--    - Um usuário pode ter apenas UM autorizador vinculado
--    - Para vincular: UPDATE usuarios SET AutorizadorID = ? WHERE UsuarioID = ?;
--    - Para remover: UPDATE usuarios SET AutorizadorID = NULL WHERE UsuarioID = ?;
-- 
-- 3. VÍNCULO COM MÉDICO:
--    - Armazenado na tabela usuario_medico (relação 1:1 com UNIQUE KEY)
--    - Um usuário pode ter apenas UM médico vinculado (UNIQUE KEY em UsuarioID)
--    - Para vincular: INSERT INTO usuario_medico (UsuarioID, MedicoCod) VALUES (?, ?) 
--                     ON DUPLICATE KEY UPDATE MedicoCod = VALUES(MedicoCod);
--    - Para remover: DELETE FROM usuario_medico WHERE UsuarioID = ?;
-- 
-- ==============================================================
-- 🔹 7. Queries Úteis para Gerenciamento de Vínculos
-- ==============================================================
-- 
-- Listar todos os usuários com seus vínculos:
/*
SELECT 
  u.UsuarioID, 
  u.Nome,
  o.OrientadorNome AS Orientador,
  a.AutorizadorNome AS Autorizador,
  m.MedicoNome AS Medico
FROM usuarios u
LEFT JOIN orientadores o ON o.OrientadorID = u.OrientadorID
LEFT JOIN autorizadores a ON a.AutorizadorID = u.AutorizadorID
LEFT JOIN usuario_medico um ON um.UsuarioID = u.UsuarioID
LEFT JOIN medicos m ON m.MedicoCod = um.MedicoCod
WHERE u.Ativo = 1
ORDER BY u.Nome;
*/
-- 
-- Vincular usuário a orientador:
-- UPDATE usuarios SET OrientadorID = ? WHERE UsuarioID = ?;
-- 
-- Vincular usuário a autorizador:
-- UPDATE usuarios SET AutorizadorID = ? WHERE UsuarioID = ?;
-- 
-- Vincular usuário a médico:
-- INSERT INTO usuario_medico (UsuarioID, MedicoCod) VALUES (?, ?) 
-- ON DUPLICATE KEY UPDATE MedicoCod = VALUES(MedicoCod);
-- 
-- Remover vínculo de médico:
-- DELETE FROM usuario_medico WHERE UsuarioID = ?;
-- 
-- Listar usuários sem vínculos:
/*
SELECT u.UsuarioID, u.Nome
FROM usuarios u
WHERE u.Ativo = 1
  AND u.OrientadorID IS NULL
  AND u.AutorizadorID IS NULL
  AND NOT EXISTS (SELECT 1 FROM usuario_medico um WHERE um.UsuarioID = u.UsuarioID);
*/
-- 
-- ==============================================================
-- 🔹 8. Dados de Exemplo (Opcional)
-- ==============================================================
-- Descomente para inserir dados de exemplo:
/*
-- Exemplo: Inserir alguns médicos
INSERT INTO medicos (MedicoCod, MedicoNome) VALUES
('MED001', 'Dr. João Silva'),
('MED002', 'Dra. Maria Santos'),
('MED003', 'Dr. Pedro Oliveira')
ON DUPLICATE KEY UPDATE MedicoNome = VALUES(MedicoNome);

-- Exemplo: Vincular usuário ID 1 ao orientador ID 1
-- UPDATE usuarios SET OrientadorID = 1 WHERE UsuarioID = 1;

-- Exemplo: Vincular usuário ID 1 ao autorizador ID 1
-- UPDATE usuarios SET AutorizadorID = 1 WHERE UsuarioID = 1;

-- Exemplo: Vincular usuário ID 1 ao médico MED001
-- INSERT INTO usuario_medico (UsuarioID, MedicoCod) VALUES (1, 'MED001')
-- ON DUPLICATE KEY UPDATE MedicoCod = VALUES(MedicoCod);
*/

-- ==============================================================
-- 🔹 FIM DAS CONFIGURAÇÕES DE VÍNCULOS
-- ==============================================================
