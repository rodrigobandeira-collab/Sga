-- Alarga para 50 as colunas que guardam a chave do pedido de exame ("EXI" + PedidoID).
--
-- Por quê: o pedido avulso AV2610061057478337 gera a chave EXIAV2610061057478337
-- (21 caracteres) e estas colunas eram VARCHAR(20): comentar e anexar nesse
-- pedido dava "1406 Data too long for column 'PedidoChave' / 'SolicitacaoID'".
-- O código já passou a gerar PedidoID menor (17), mas o pedido acima continua
-- precisando das colunas maiores.
--
-- Só aumenta o tamanho: nenhum dado muda. As colunas ligadas por chave
-- estrangeira a solicitacoes (cirurgias) ficam como estão.
-- Definições (NULL/NOT NULL, collation, comentário) copiadas das colunas atuais.

ALTER TABLE `auditoria` MODIFY `SolicitacaoID` VARCHAR(50) COLLATE utf8mb4_unicode_ci NULL;
ALTER TABLE `statuscomentario` MODIFY `PedidoChave` VARCHAR(50) COLLATE utf8mb4_unicode_ci NULL;
ALTER TABLE `pendencias_autorizacao` MODIFY `PedidoChave` VARCHAR(50) COLLATE utf8mb4_unicode_ci NULL;
ALTER TABLE `lembretes_autorizacao` MODIFY `SolicitacaoID` VARCHAR(50) COLLATE utf8mb4_unicode_ci NOT NULL;
ALTER TABLE `regua_disparos` MODIFY `SolicitacaoID` VARCHAR(50) COLLATE utf8mb4_unicode_ci NOT NULL;
ALTER TABLE `agenda_contatos` MODIFY `SolicitacaoID` VARCHAR(50) COLLATE utf8mb4_unicode_ci NULL;
ALTER TABLE `solicitacao_operadora` MODIFY `SolicitacaoID` VARCHAR(50) COLLATE utf8mb4_unicode_ci NOT NULL;
ALTER TABLE `exames_demanda_itens` MODIFY `PedidoID` VARCHAR(50) COLLATE utf8mb4_unicode_ci NOT NULL COMMENT 'CD_PED_RX / CD_PED_LAB';
ALTER TABLE `solicitacoes_exclusoes` MODIFY `SolicitacaoID` VARCHAR(50) COLLATE utf8mb4_unicode_ci NOT NULL;
ALTER TABLE `solicitacoes_itens_excluidos` MODIFY `SolicitacaoID` VARCHAR(50) COLLATE utf8mb4_unicode_ci NOT NULL;
