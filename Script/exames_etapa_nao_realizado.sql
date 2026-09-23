-- Etapa "Exame Não Realizado" no fluxo de exames.
--
-- Faltava o desfecho negativo do agendamento: havia "Exame Realizado" (27), mas
-- o que não aconteceu ficava parado em "Solicitação Agendada" e sumia da conta.
-- Não reaproveita "Não Realizará" (17) nem "Faltou" (18): essas são de cirurgia
-- e o nome delas, nas abas de exame, confundiria as duas rotinas.
--
-- ID fixo (36) e não AUTO_INCREMENT: as telas e o sincronizador falam de etapa
-- por número, e o mesmo número tem de valer em qualquer instalação.
INSERT INTO statusautorizacao (StatusID, StatusNome, Ativo)
VALUES (36, 'Exame Não Realizado', 1)
ON DUPLICATE KEY UPDATE StatusNome = VALUES(StatusNome), Ativo = 1;

-- Aba nas duas telas de exame, no fim: é desfecho, vem depois de "Realizado".
INSERT INTO status_etapas_tela (Tela, StatusID, Ordem) VALUES
    ('exames_agendamento', 36, 4),
    ('exames', 36, 12)
ON DUPLICATE KEY UPDATE Ordem = VALUES(Ordem);

-- Caminhos: agendado que não aconteceu vai para cá; de cá, ou volta para a fila
-- de agendamento (remarcar) ou já sai remarcado.
INSERT INTO status_transicao (StatusOrigemID, StatusDestinoID) VALUES
    (2, 36),
    (36, 35),
    (36, 2)
ON DUPLICATE KEY UPDATE StatusDestinoID = VALUES(StatusDestinoID);
