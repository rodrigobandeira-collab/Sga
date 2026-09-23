-- ============================================================================
-- Repopula `statusautorizacao` com o catálogo real do fluxo (IDs 1–26).
--
-- Motivo: o banco local ficou com apenas 7 status genéricos (IDs 1–7, nomes
-- trocados), enquanto `status_etapas_tela` e `status_transicao` referenciam
-- IDs até 26. Como get_status_etapas_tela() faz INNER JOIN em statusautorizacao,
-- toda etapa cujo StatusID não existe é descartada silenciosamente e as abas
-- somem das telas de autorização.
--
-- Nomes conforme a lista canônica em app/static/js/modal-status-orientacao.js.
-- Idempotente: pode rodar mais de uma vez.
-- ============================================================================

INSERT INTO statusautorizacao (StatusID, StatusNome, Ativo) VALUES
    (1,  'Solicitação Recebida',              1),
    (2,  'Solicitação Agendada',              1),
    (3,  'Consulta Realizada',                1),
    (4,  'Documentação',                      1),
    (5,  'Pré Autorização',                   1),
    (6,  'Em Analise',                        1),
    (7,  'Pendente',                          1),
    (8,  'Exigência',                         1),
    (9,  'Autorizada',                        1),
    (10, 'Autorizada Parcialmente',           1),
    (11, 'Negada',                            1),
    (12, 'Liberada',                          1),
    (13, 'Revalidação',                       1),
    (14, 'Cirurgia Agendada',                 1),
    (15, 'Cirurgia Realizada',                1),
    (16, 'Cirurgia Cancelada',                1),
    (17, 'Não Realizará',                     1),
    (18, 'Faltou',                            1),
    (19, 'Revalidado',                        1),
    (20, 'Cirurgia Confirmada',               1),
    (21, 'Pendencia Resolvida',               1),
    (22, 'Aguardando Autorização - Unimed',   1),
    (23, 'Aguardando Pagamento - Particular', 1),
    (24, 'Desistência',                       1),
    (25, 'Aguardando Exames',                 1),
    (26, 'Fila de Espera',                    1)
ON DUPLICATE KEY UPDATE
    StatusNome = VALUES(StatusNome),
    Ativo      = VALUES(Ativo);

-- Conferência: nenhuma etapa configurada pode ficar sem status correspondente.
SELECT e.Tela, e.StatusID, s.StatusNome
  FROM status_etapas_tela e
  LEFT JOIN statusautorizacao s ON s.StatusID = e.StatusID
 WHERE s.StatusID IS NULL;
