-- ---------------------------------------------------------------------------
-- Etapas novas de cirurgia (design handoff_painel): grupos OPME e Max Day Oftalmo
--
-- Cria 7 status novos e os configura no Painel por etapa e nas telas de
-- Autorização (autorizacao e autorizacao_orientador), com transições no
-- "Enviar para". Idempotente: usa nomes para não duplicar.
-- ---------------------------------------------------------------------------

-- 1) Status novos (Ativo=1). Nome é a chave lógica para não duplicar.
INSERT INTO statusautorizacao (StatusNome, Ativo)
SELECT * FROM (
  SELECT 'Em cotação' AS n UNION ALL
  SELECT 'Cotação finalizada' UNION ALL
  SELECT 'Validação OPME' UNION ALL
  SELECT 'Na operadora (Max Day Oftalmo)' UNION ALL
  SELECT 'Autorizado (Max Day Oftalmo)' UNION ALL
  SELECT 'Orçamentos Max Day Oftalmo' UNION ALL
  SELECT 'Orçamentos lentes Max Day Oftalmo'
) novos
CROSS JOIN (SELECT 1 a) x
WHERE NOT EXISTS (SELECT 1 FROM statusautorizacao s WHERE s.StatusNome = novos.n);

-- 2) Configura nas telas de autorização (painel lê daqui). Ordem depois das atuais.
INSERT INTO status_etapas_tela (Tela, StatusID, Ordem)
SELECT t.Tela, s.StatusID,
       (SELECT COALESCE(MAX(e2.Ordem),0) FROM status_etapas_tela e2 WHERE e2.Tela=t.Tela) + reg.ord
  FROM statusautorizacao s
  JOIN (SELECT 'Em cotação' n, 1 ord UNION ALL
        SELECT 'Cotação finalizada', 2 UNION ALL
        SELECT 'Validação OPME', 3 UNION ALL
        SELECT 'Na operadora (Max Day Oftalmo)', 4 UNION ALL
        SELECT 'Autorizado (Max Day Oftalmo)', 5 UNION ALL
        SELECT 'Orçamentos Max Day Oftalmo', 6 UNION ALL
        SELECT 'Orçamentos lentes Max Day Oftalmo', 7) reg ON reg.n = s.StatusNome
  JOIN (SELECT 'autorizacao' Tela UNION ALL SELECT 'autorizacao_orientador') t
 WHERE NOT EXISTS (SELECT 1 FROM status_etapas_tela e
                    WHERE e.Tela=t.Tela AND e.StatusID=s.StatusID);

-- 3) Transições do "Enviar para". Monta por NOME para achar os IDs.
--    Cadeia OPME: Autorizada/Agendada -> Em cotação -> Cotação finalizada ->
--    Validação OPME -> Autorizada | Na operadora (oftalmo).
--    Cadeia Oftalmo: Na operadora -> Autorizado -> Orçamentos -> Orçamentos lentes
--    -> Cirurgia Agendada. Cada nova também pode ir para Cancelada/Desistência.
INSERT INTO status_transicao (StatusOrigemID, StatusDestinoID)
SELECT o.StatusID, d.StatusID FROM (
  SELECT 'Autorizada' o, 'Em cotação' d UNION ALL
  SELECT 'Cirurgia Agendada', 'Em cotação' UNION ALL
  SELECT 'Em cotação', 'Cotação finalizada' UNION ALL
  SELECT 'Cotação finalizada', 'Validação OPME' UNION ALL
  SELECT 'Validação OPME', 'Autorizada' UNION ALL
  SELECT 'Validação OPME', 'Na operadora (Max Day Oftalmo)' UNION ALL
  SELECT 'Autorizada', 'Na operadora (Max Day Oftalmo)' UNION ALL
  SELECT 'Na operadora (Max Day Oftalmo)', 'Autorizado (Max Day Oftalmo)' UNION ALL
  SELECT 'Autorizado (Max Day Oftalmo)', 'Orçamentos Max Day Oftalmo' UNION ALL
  SELECT 'Orçamentos Max Day Oftalmo', 'Orçamentos lentes Max Day Oftalmo' UNION ALL
  SELECT 'Orçamentos lentes Max Day Oftalmo', 'Cirurgia Agendada' UNION ALL
  SELECT 'Orçamentos Max Day Oftalmo', 'Cirurgia Agendada' UNION ALL
  SELECT 'Em cotação', 'Cirurgia Cancelada' UNION ALL
  SELECT 'Cotação finalizada', 'Cirurgia Cancelada' UNION ALL
  SELECT 'Validação OPME', 'Cirurgia Cancelada' UNION ALL
  SELECT 'Na operadora (Max Day Oftalmo)', 'Cirurgia Cancelada' UNION ALL
  SELECT 'Autorizado (Max Day Oftalmo)', 'Cirurgia Cancelada'
) m
JOIN statusautorizacao o ON o.StatusNome = m.o
JOIN statusautorizacao d ON d.StatusNome = m.d
WHERE NOT EXISTS (SELECT 1 FROM status_transicao t
                   WHERE t.StatusOrigemID=o.StatusID AND t.StatusDestinoID=d.StatusID);

SELECT StatusID, StatusNome FROM statusautorizacao WHERE StatusID > 27 ORDER BY StatusID;
