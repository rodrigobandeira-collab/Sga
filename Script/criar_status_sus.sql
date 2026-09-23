-- Script para criar os novos status específicos para fluxo SUS
-- Status: Aguardando Exames e Fila de Espera

-- Verifica se os status já existem antes de inserir
INSERT INTO statusautorizacao (StatusID, StatusNome)
SELECT 25, 'Aguardando Exames'
WHERE NOT EXISTS (
    SELECT 1 FROM statusautorizacao WHERE StatusID = 25
);

INSERT INTO statusautorizacao (StatusID, StatusNome)
SELECT 26, 'Fila de Espera'
WHERE NOT EXISTS (
    SELECT 1 FROM statusautorizacao WHERE StatusID = 26
);

-- Verifica se foram criados
SELECT StatusID, StatusNome 
FROM statusautorizacao 
WHERE StatusID IN (25, 26)
ORDER BY StatusID;
