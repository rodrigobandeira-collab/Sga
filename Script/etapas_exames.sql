-- =============================================================================
-- Modo Exames — etapas da tela e transições entre elas
-- -----------------------------------------------------------------------------
-- Define as nove etapas pedidas para a fila de exames, na ordem em que devem
-- aparecer nas abas, e as transições que fazem os botões do card existirem.
--
-- As etapas da tela vivem em status_etapas_tela (Tela = 'exames'); os destinos
-- possíveis, em status_transicao. Sem a transição, a etapa aparece na aba mas o
-- card não oferece para onde ir.
--
-- MAPEAMENTO dos nomes pedidos para os status já cadastrados:
--     Solicitação Recebida -> 1  Solicitação Recebida
--     Documentação         -> 4  Documentação
--     Pré-autorização      -> 5  Pré Autorização
--     Em Analise           -> 6  Em Analise
--     Autorizado           -> 9  Autorizada
--     Negados              -> 11 Negada
--     Pendencia            -> 7  Pendente
--     Agendado             -> 2  Solicitação Agendada
--     Realizado            -> 27 Exame Realizado   (NOVO — ver abaixo)
--
-- "Realizado" não existia. O único status com esse sentido era 15, "Cirurgia
-- Realizada", que mostraria a palavra "Cirurgia" numa tela de exames. Por isso
-- entra um status próprio, 27, em vez de reaproveitar o da cirurgia.
--
-- NOTA sobre "Pendencia Resolvida" (21): não estava na lista pedida, mas o
-- fluxo de pendência do sistema é 7 (Pendente) -> 21 (Resolvida) -> 6 (Em
-- Analise), e é o mesmo código para cirurgia e exame. Sem a etapa 21 na tela,
-- resolver uma pendência jogaria o pedido para uma etapa sem aba: ele sumiria
-- da fila sem ter saído do fluxo. Por isso ela entra, entre Pendente e Agendado.
--
-- Idempotente: pode rodar mais de uma vez.
-- =============================================================================

-- 1) Status novo -------------------------------------------------------------
INSERT INTO statusautorizacao (StatusID, StatusNome, Ativo)
SELECT 27, 'Exame Realizado', 1
 WHERE NOT EXISTS (SELECT 1 FROM statusautorizacao WHERE StatusID = 27);

-- 2) Etapas da tela ----------------------------------------------------------
-- Regrava o conjunto inteiro: a ordem é a das abas, e calcular diferença aqui
-- só criaria chance de a tela ficar com uma etapa a mais que ninguém pediu.
DELETE FROM status_etapas_tela WHERE Tela = 'exames';

INSERT INTO status_etapas_tela (Tela, StatusID, Ordem) VALUES
    ('exames',  1, 1),   -- Solicitação Recebida
    ('exames',  4, 2),   -- Documentação
    ('exames',  5, 3),   -- Pré Autorização
    ('exames',  6, 4),   -- Em Analise
    ('exames',  9, 5),   -- Autorizada
    ('exames', 11, 6),   -- Negada
    ('exames',  7, 7),   -- Pendente
    ('exames', 21, 8),   -- Pendencia Resolvida  (ver nota)
    ('exames',  2, 9),   -- Solicitação Agendada
    ('exames', 27, 10);  -- Exame Realizado

-- 3) Transições --------------------------------------------------------------
-- O caminho normal, mais as saídas de exceção (pendência e negativa voltando
-- para a análise). Só insere o que falta: status_transicao é compartilhada com
-- as telas de cirurgia e não pode ser apagada por causa dos exames.
INSERT INTO status_transicao (StatusOrigemID, StatusDestinoID)
SELECT * FROM (
    SELECT  1 AS o,  4 AS d UNION ALL   -- Recebida      -> Documentação
    SELECT  1,  2 UNION ALL             -- Recebida      -> Agendado
    SELECT  4,  5 UNION ALL             -- Documentação  -> Pré Autorização
    SELECT  4,  7 UNION ALL             -- Documentação  -> Pendente
    SELECT  5,  6 UNION ALL             -- Pré Aut.      -> Em Analise
    SELECT  5,  7 UNION ALL             -- Pré Aut.      -> Pendente
    SELECT  6,  9 UNION ALL             -- Em Analise    -> Autorizada
    SELECT  6, 11 UNION ALL             -- Em Analise    -> Negada
    SELECT  6,  7 UNION ALL             -- Em Analise    -> Pendente
    SELECT  7,  5 UNION ALL             -- Pendente      -> Pré Autorização
    SELECT  7,  6 UNION ALL             -- Pendente      -> Em Analise
    SELECT  9,  2 UNION ALL             -- Autorizada    -> Agendado
    SELECT 11,  5 UNION ALL             -- Negada        -> Pré Autorização
    SELECT 11,  7 UNION ALL             -- Negada        -> Pendente
    SELECT  2, 27 UNION ALL             -- Agendado      -> Realizado
    SELECT  2,  7 UNION ALL             -- Agendado      -> Pendente
    SELECT 27,  2                       -- Realizado     -> Agendado (reabertura)
) novas
 WHERE NOT EXISTS (
     SELECT 1 FROM status_transicao t
      WHERE t.StatusOrigemID = novas.o AND t.StatusDestinoID = novas.d
 );

-- 4) Conferência -------------------------------------------------------------
SELECT e.Ordem, s.StatusID, s.StatusNome
  FROM status_etapas_tela e
  JOIN statusautorizacao s ON s.StatusID = e.StatusID
 WHERE e.Tela = 'exames'
 ORDER BY e.Ordem;
