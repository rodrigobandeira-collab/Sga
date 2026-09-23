-- Detalhe da demanda de exames: TODO pedido do PEP, item a item.
--
-- `exames_demanda` guarda só a contagem por (exame, convênio, dia) — serve para o
-- resumo, mas não responde "quem pediu, para qual paciente, com qual médico".
-- A tela "Todas as solicitações" precisa do pedido inteiro, paciente a paciente,
-- inclusive o que o SGC não importa (exame ou convênio não marcado), então o
-- detalhe vive aqui e não em `solicitacoes_exames`: aquela tabela é a FILA de
-- trabalho, com etapa, anexos e comentários; esta é espelho cru do MV.
--
-- Mesma chave natural de solicitacoes_exames (TipoExame + PedidoItemID), para o
-- LEFT JOIN entre as duas ser direto.
CREATE TABLE IF NOT EXISTS `exames_demanda_itens` (
  `TipoExame`        varchar(15)  NOT NULL,
  `PedidoID`         varchar(20)  NOT NULL COMMENT 'CD_PED_RX / CD_PED_LAB',
  `PedidoItemID`     varchar(20)  NOT NULL COMMENT 'CD_ITPED_RX / CD_ITPED_LAB',
  `DataSolicitacao`  datetime     NOT NULL,
  `PacienteID`       varchar(10)  DEFAULT NULL,
  `PacienteNome`     varchar(255) NOT NULL,
  `PacienteTelefone` varchar(50)  DEFAULT NULL,
  `CodigoExame`      varchar(20)  NOT NULL,
  `NomeExame`        varchar(255) NOT NULL,
  `Lateralidade`     varchar(30)  DEFAULT NULL,
  `MedicoCod`        int(11)      DEFAULT NULL,
  `MedicoNome`       varchar(255) DEFAULT NULL,
  `ConvenioCod`      int(11)      DEFAULT NULL,
  `ConvenioNome`     varchar(255) DEFAULT NULL,
  `Atendimento`      int(11)      DEFAULT NULL,
  `Realizado`        char(1)      DEFAULT NULL COMMENT 'S/N no MV',
  `DataRealizacao`   datetime     DEFAULT NULL,
  `SenhaAutorizacao` varchar(50)  DEFAULT NULL,
  `data_sincronizacao` timestamp  NOT NULL DEFAULT current_timestamp()
                                  ON UPDATE current_timestamp(),
  PRIMARY KEY (`TipoExame`, `PedidoItemID`),
  KEY `idx_dem_data` (`DataSolicitacao`),
  KEY `idx_dem_paciente` (`PacienteNome`),
  KEY `idx_dem_pedido` (`TipoExame`, `PedidoID`),
  KEY `idx_dem_exame` (`TipoExame`, `CodigoExame`),
  KEY `idx_dem_convenio` (`ConvenioCod`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
