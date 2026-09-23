-- Script para criar tabela de associação perfil ↔ marca
-- Isso permite que perfis tenham marcas associadas, e todos os usuários com esse perfil
-- terão acesso automático às marcas do perfil

-- =====================================================
-- 🔹 1. Criação da tabela de associação perfil ↔ marca
-- =====================================================
CREATE TABLE IF NOT EXISTS perfil_marcas (
    PerfilMarcaID INT AUTO_INCREMENT PRIMARY KEY,
    PerfilID INT NOT NULL,
    Marca VARCHAR(100) NOT NULL COLLATE 'utf8mb4_uca1400_ai_ci',
    CONSTRAINT FK_PerfilMarca_Perfil FOREIGN KEY (PerfilID)
        REFERENCES perfis (PerfilID)
        ON DELETE CASCADE,
    UNIQUE KEY UK_PerfilMarca (PerfilID, Marca)
)
ENGINE=InnoDB
COLLATE='utf8mb4_uca1400_ai_ci';

-- =====================================================
-- 🔹 2. Exemplo: Associar marca SUS a um perfil específico
-- =====================================================
-- Primeiro, encontre o ID do perfil que você quer associar:
-- SELECT PerfilID, PerfilNome FROM perfis WHERE PerfilNome LIKE '%SUS%';

-- Depois, associe a marca SUS ao perfil (substitua <PerfilID> pelo ID correto):
-- INSERT INTO perfil_marcas (PerfilID, Marca) VALUES (<PerfilID>, 'SUS');

-- =====================================================
-- 🔹 3. Verificar associações existentes
-- =====================================================
-- SELECT p.PerfilID, p.PerfilNome, pm.Marca
-- FROM perfis p
-- LEFT JOIN perfil_marcas pm ON p.PerfilID = pm.PerfilID
-- ORDER BY p.PerfilNome, pm.Marca;
