-- ============================================================================
-- Login local — colunas de autenticação na tabela `usuarios`.
--
-- Por que: com a remoção do login por domínio (LDAP/AD), a autenticação passa a
-- ser só pelo usuário e senha cadastrados aqui. O `estrutura.sql` de 18/02/2026 é
-- anterior a essa funcionalidade e não tem as duas colunas — sem elas, a tela de
-- login quebra.
--
-- Rodar uma vez. É idempotente.
-- ============================================================================

ALTER TABLE usuarios
    ADD COLUMN IF NOT EXISTS Login VARCHAR(100) NULL
        COMMENT 'Usuário de login local' AFTER Nome;

ALTER TABLE usuarios
    ADD COLUMN IF NOT EXISTS SenhaHash VARCHAR(255) NULL
        COMMENT 'Hash da senha (werkzeug.security.generate_password_hash)' AFTER Login;

-- Login precisa ser único: é por ele que a autenticação busca o usuário.
-- Índice único aceita vários NULL, então quem ainda não tem login não atrapalha.
ALTER TABLE usuarios
    ADD UNIQUE INDEX IF NOT EXISTS uq_usuarios_login (Login);

-- Quem veio do AD tem SSO_Identificador preenchido e nenhum login local ainda.
-- Reaproveita o identificador como sugestão de usuário, sem definir senha —
-- a senha precisa ser criada pelo administrador (scripts/criar_usuario.py).
UPDATE usuarios
   SET Login = SSO_Identificador
 WHERE Login IS NULL
   AND SSO_Identificador IS NOT NULL
   AND SSO_Identificador <> '';

-- Conferência: quem já consegue entrar e quem ainda precisa de senha.
SELECT
    COUNT(*)                                             AS TotalUsuarios,
    SUM(CASE WHEN SenhaHash IS NOT NULL THEN 1 ELSE 0 END) AS ComSenha,
    SUM(CASE WHEN SenhaHash IS NULL     THEN 1 ELSE 0 END) AS SemSenha
FROM usuarios;
