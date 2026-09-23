-- Script para atribuir perfil SUS ao usuário
-- Execute este script no MySQL para atribuir o perfil SUS ao usuário

-- 1. Primeiro, verifique se existe um perfil SUS
SELECT PerfilID, PerfilNome FROM perfis WHERE PerfilNome LIKE '%SUS%' AND Ativo = 1;

-- 2. Se não existir, crie um perfil SUS
-- INSERT INTO perfis (PerfilNome, Ativo) VALUES ('SUS', 1);

-- 3. Para atribuir o perfil SUS ao usuário "Rodrigo Bandeira da Silva":
-- Substitua o UsuarioID pelo ID do usuário que você quer atualizar
-- Você pode encontrar o UsuarioID com:
SELECT UsuarioID, Nome, Email FROM usuarios WHERE Nome LIKE '%Rodrigo%' OR Email LIKE '%rodrigo%';

-- 4. Atualize o usuário com o perfil SUS (substitua o UsuarioID e PerfilID pelos valores corretos)
-- UPDATE usuarios SET PerfilID = (SELECT PerfilID FROM perfis WHERE PerfilNome LIKE '%SUS%' LIMIT 1) WHERE UsuarioID = <UsuarioID>;

-- Exemplo completo para o usuário específico:
-- UPDATE usuarios 
-- SET PerfilID = (SELECT PerfilID FROM perfis WHERE PerfilNome LIKE '%SUS%' AND Ativo = 1 LIMIT 1) 
-- WHERE Nome LIKE '%Rodrigo Bandeira%';

-- 5. Verifique se foi atualizado corretamente:
-- SELECT u.UsuarioID, u.Nome, p.PerfilNome 
-- FROM usuarios u 
-- LEFT JOIN perfis p ON u.PerfilID = p.PerfilID 
-- WHERE u.Nome LIKE '%Rodrigo%';
