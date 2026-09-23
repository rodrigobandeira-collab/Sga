/*M!999999\- enable the sandbox mode */ 
-- MariaDB dump 10.19-12.0.2-MariaDB, for Win64 (AMD64)
--
-- Host: localhost    Database: gestaocirurgias
-- ------------------------------------------------------
-- Server version	12.0.2-MariaDB

/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!40101 SET NAMES utf8mb4 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*M!100616 SET @OLD_NOTE_VERBOSITY=@@NOTE_VERBOSITY, NOTE_VERBOSITY=0 */;

--
-- Table structure for table `agendamentos`
--

DROP TABLE IF EXISTS `agendamentos`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `agendamentos` (
  `AgendamentoID` int(11) NOT NULL AUTO_INCREMENT,
  `SolicitacaoID` varchar(20) NOT NULL,
  `OrientadorID` int(11) NOT NULL,
  `DataAgendamento` datetime NOT NULL,
  `StatusAgendamento` varchar(50) NOT NULL DEFAULT 'Agendado',
  `NovoAgendamentoID` int(11) DEFAULT NULL,
  `Observacoes` text DEFAULT NULL,
  `ProntuarioID` int(11) DEFAULT NULL,
  `SolicitacaoProcedID` varchar(10) DEFAULT NULL,
  `Lateralidade` varchar(30) DEFAULT NULL,
  PRIMARY KEY (`AgendamentoID`),
  KEY `idx_solicitacao` (`SolicitacaoID`),
  KEY `idx_orientador` (`OrientadorID`),
  CONSTRAINT `fk_agendamento_orientador` FOREIGN KEY (`OrientadorID`) REFERENCES `orientadores` (`OrientadorID`),
  CONSTRAINT `fk_agendamento_solicitacao` FOREIGN KEY (`SolicitacaoID`) REFERENCES `solicitacoes` (`SolicitacaoID`) ON DELETE NO ACTION ON UPDATE NO ACTION
) ENGINE=InnoDB AUTO_INCREMENT=2488 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `anexossolicitacao`
--

DROP TABLE IF EXISTS `anexossolicitacao`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `anexossolicitacao` (
  `AnexoSolicitacaoID` varchar(50) NOT NULL,
  `AnexoNome` varchar(255) NOT NULL,
  `CaminhoAnexo` varchar(500) NOT NULL,
  `DataAnexo` datetime NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`AnexoSolicitacaoID`) USING BTREE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `auditoria`
--

DROP TABLE IF EXISTS `auditoria`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `auditoria` (
  `AuditoriaID` int(11) NOT NULL AUTO_INCREMENT,
  `SolicitacaoID` varchar(20) DEFAULT NULL,
  `AutorizacaoID` int(11) DEFAULT NULL,
  `CirurgiaID` int(11) DEFAULT NULL,
  `UsuarioID` int(11) DEFAULT NULL,
  `Modulo` varchar(50) DEFAULT NULL,
  `Acao` varchar(50) DEFAULT NULL,
  `Descricao` text DEFAULT NULL,
  `CamposAlterados` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin DEFAULT NULL,
  `DataHora` datetime DEFAULT current_timestamp(),
  `Origem` varchar(50) DEFAULT 'SGC',
  PRIMARY KEY (`AuditoriaID`) USING BTREE,
  KEY `idx_solicitacao` (`SolicitacaoID`) USING BTREE,
  KEY `idx_autorizacao` (`AutorizacaoID`) USING BTREE,
  KEY `idx_modulo` (`Modulo`) USING BTREE,
  CONSTRAINT `CamposAlterados` CHECK (json_valid(`CamposAlterados`))
) ENGINE=InnoDB AUTO_INCREMENT=12929 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `autorizacao`
--

DROP TABLE IF EXISTS `autorizacao`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `autorizacao` (
  `AutorizacaoID` int(11) NOT NULL AUTO_INCREMENT,
  `SolicitacaoID` varchar(20) NOT NULL,
  `StatusHistoricoID` int(11) NOT NULL,
  `StatusID` int(11) NOT NULL,
  `DataRegistro` datetime NOT NULL,
  `Comentario` varchar(1000) DEFAULT NULL,
  `PendenciaID` int(11) DEFAULT NULL,
  PRIMARY KEY (`AutorizacaoID`),
  UNIQUE KEY `SolicitacaoID` (`SolicitacaoID`),
  UNIQUE KEY `unq_autorizacao_solicitacao` (`SolicitacaoID`),
  KEY `FK_Autorizacao_StatusHistorico` (`StatusHistoricoID`),
  KEY `FK_Autorizacao_Status` (`StatusID`),
  KEY `FK_Autorizacao_Pendencia` (`PendenciaID`),
  CONSTRAINT `FK_Autorizacao_Pendencia` FOREIGN KEY (`PendenciaID`) REFERENCES `pendenciaautorizacao` (`PendenciaID`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `FK_Autorizacao_Solicitacao` FOREIGN KEY (`SolicitacaoID`) REFERENCES `solicitacoes` (`SolicitacaoID`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `FK_Autorizacao_Status` FOREIGN KEY (`StatusID`) REFERENCES `statusautorizacao` (`StatusID`) ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=1508 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `autorizacaostatushistorico`
--

DROP TABLE IF EXISTS `autorizacaostatushistorico`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `autorizacaostatushistorico` (
  `StatusHistoricoID` int(11) NOT NULL AUTO_INCREMENT,
  `SolicitacaoID` varchar(20) NOT NULL,
  `StatusID` int(11) NOT NULL,
  `Comentario` varchar(1000) DEFAULT NULL,
  `PendenciaID` int(11) DEFAULT NULL,
  `DataRegistro` datetime NOT NULL DEFAULT current_timestamp(),
  `Posicao` int(11) NOT NULL,
  `DuracaoAnteriorSegundos` int(11) DEFAULT NULL,
  PRIMARY KEY (`StatusHistoricoID`),
  KEY `FK_StatusHistorico_Solicitacao` (`SolicitacaoID`),
  KEY `FK_StatusHistorico_Status` (`StatusID`),
  KEY `FK_StatusHistorico_Pendencia` (`PendenciaID`),
  CONSTRAINT `FK_StatusHistorico_Pendencia` FOREIGN KEY (`PendenciaID`) REFERENCES `pendenciaautorizacao` (`PendenciaID`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `FK_StatusHistorico_Solicitacao` FOREIGN KEY (`SolicitacaoID`) REFERENCES `solicitacoes` (`SolicitacaoID`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `FK_StatusHistorico_Status` FOREIGN KEY (`StatusID`) REFERENCES `statusautorizacao` (`StatusID`) ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=8952 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!50003 SET @saved_cs_client      = @@character_set_client */ ;
/*!50003 SET @saved_cs_results     = @@character_set_results */ ;
/*!50003 SET @saved_col_connection = @@collation_connection */ ;
/*!50003 SET character_set_client  = utf8mb4 */ ;
/*!50003 SET character_set_results = utf8mb4 */ ;
/*!50003 SET collation_connection  = utf8mb4_uca1400_ai_ci */ ;
/*!50003 SET @saved_sql_mode       = @@sql_mode */ ;
/*!50003 SET sql_mode              = 'STRICT_TRANS_TABLES,ERROR_FOR_DIVISION_BY_ZERO,NO_AUTO_CREATE_USER,NO_ENGINE_SUBSTITUTION' */ ;
DELIMITER ;;
/*!50003 CREATE*/ /*!50017 DEFINER=`root`@`localhost`*/ /*!50003 TRIGGER trg_AutorizacaoStatus_Insert
BEFORE INSERT ON AutorizacaoStatusHistorico
FOR EACH ROW
BEGIN
    DECLARE ultimaPosicao INT DEFAULT 0;
    DECLARE ultimaData DATETIME;

    SELECT Posicao, DataRegistro
    INTO ultimaPosicao, ultimaData
    FROM AutorizacaoStatusHistorico
    WHERE SolicitacaoID = NEW.SolicitacaoID
    ORDER BY Posicao DESC
    LIMIT 1;

    IF ultimaPosicao IS NULL THEN
        SET NEW.Posicao = 1;
        SET NEW.DuracaoAnteriorSegundos = NULL;
    ELSE
        SET NEW.Posicao = ultimaPosicao + 1;
        SET NEW.DuracaoAnteriorSegundos = TIMESTAMPDIFF(SECOND, ultimaData, NEW.DataRegistro);
    END IF;
END */;;
DELIMITER ;
/*!50003 SET sql_mode              = @saved_sql_mode */ ;
/*!50003 SET character_set_client  = @saved_cs_client */ ;
/*!50003 SET character_set_results = @saved_cs_results */ ;
/*!50003 SET collation_connection  = @saved_col_connection */ ;

--
-- Table structure for table `autorizadores`
--

DROP TABLE IF EXISTS `autorizadores`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `autorizadores` (
  `AutorizadorID` int(11) NOT NULL AUTO_INCREMENT,
  `AutorizadorNome` varchar(255) NOT NULL,
  `Ativo` tinyint(1) NOT NULL DEFAULT 1 COMMENT '1 = ativo, 0 = inativo',
  PRIMARY KEY (`AutorizadorID`) USING BTREE
) ENGINE=InnoDB AUTO_INCREMENT=19 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `checklistautorizacao`
--

DROP TABLE IF EXISTS `checklistautorizacao`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `checklistautorizacao` (
  `ChecklistAutID` int(11) NOT NULL AUTO_INCREMENT,
  `CategoriaID` int(11) NOT NULL,
  `ChecklistNome` varchar(200) NOT NULL,
  PRIMARY KEY (`ChecklistAutID`),
  KEY `FK_ChecklistCategoria` (`CategoriaID`),
  CONSTRAINT `FK_ChecklistCategoria` FOREIGN KEY (`CategoriaID`) REFERENCES `checklistcategoria` (`CategoriaID`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=63 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `checklistcategoria`
--

DROP TABLE IF EXISTS `checklistcategoria`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `checklistcategoria` (
  `CategoriaID` int(11) NOT NULL AUTO_INCREMENT,
  `CategoriaNome` varchar(200) NOT NULL,
  PRIMARY KEY (`CategoriaID`)
) ENGINE=InnoDB AUTO_INCREMENT=17 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `checklistpendencia`
--

DROP TABLE IF EXISTS `checklistpendencia`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `checklistpendencia` (
  `ChecklistPendenciaID` int(11) NOT NULL AUTO_INCREMENT,
  `PendenciaID` int(11) NOT NULL,
  `ChecklistAutID` int(11) NOT NULL,
  PRIMARY KEY (`ChecklistPendenciaID`),
  KEY `FK_ChecklistPendencia_Pendencia` (`PendenciaID`),
  KEY `FK_ChecklistPendencia_Checklist` (`ChecklistAutID`),
  CONSTRAINT `FK_ChecklistPendencia_Checklist` FOREIGN KEY (`ChecklistAutID`) REFERENCES `checklistautorizacao` (`ChecklistAutID`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `FK_ChecklistPendencia_Pendencia` FOREIGN KEY (`PendenciaID`) REFERENCES `pendenciaautorizacao` (`PendenciaID`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `lembretes_autorizacao`
--

DROP TABLE IF EXISTS `lembretes_autorizacao`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `lembretes_autorizacao` (
  `LembreteID` int(11) NOT NULL AUTO_INCREMENT,
  `UsuarioID` int(11) NOT NULL,
  `SolicitacaoID` varchar(20) NOT NULL,
  `DataHora` datetime NOT NULL,
  `Mensagem` varchar(255) DEFAULT NULL,
  `Concluido` tinyint(1) DEFAULT 0,
  `DataCriacao` datetime DEFAULT current_timestamp(),
  PRIMARY KEY (`LembreteID`) USING BTREE,
  KEY `UsuarioID` (`UsuarioID`) USING BTREE,
  CONSTRAINT `lembretes_autorizacao_ibfk_1` FOREIGN KEY (`UsuarioID`) REFERENCES `usuarios` (`UsuarioID`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=148 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `orientador_marcas`
--

DROP TABLE IF EXISTS `orientador_marcas`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `orientador_marcas` (
  `OrientadorMarcaID` int(11) NOT NULL AUTO_INCREMENT,
  `OrientadorID` int(11) NOT NULL,
  `Marca` varchar(100) NOT NULL,
  PRIMARY KEY (`OrientadorMarcaID`),
  KEY `FK_OrientadorMarca_Orientador` (`OrientadorID`),
  CONSTRAINT `FK_OrientadorMarca_Orientador` FOREIGN KEY (`OrientadorID`) REFERENCES `orientadores` (`OrientadorID`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=59 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `orientadores`
--

DROP TABLE IF EXISTS `orientadores`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `orientadores` (
  `OrientadorID` int(11) NOT NULL AUTO_INCREMENT,
  `OrientadorNome` varchar(255) NOT NULL,
  `Ativo` tinyint(1) NOT NULL DEFAULT 1 COMMENT '1 = ativo, 0 = inativo',
  PRIMARY KEY (`OrientadorID`)
) ENGINE=InnoDB AUTO_INCREMENT=20 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `pacientes_resgate_cirurgia`
--

DROP TABLE IF EXISTS `pacientes_resgate_cirurgia`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `pacientes_resgate_cirurgia` (
  `PacienteID` varchar(20) NOT NULL,
  `NomePaciente` varchar(150) NOT NULL,
  `Convenio` varchar(100) DEFAULT NULL,
  `Telefone` varchar(255) DEFAULT NULL,
  PRIMARY KEY (`PacienteID`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `pacientes_resgate_resultados`
--

DROP TABLE IF EXISTS `pacientes_resgate_resultados`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `pacientes_resgate_resultados` (
  `ID` int(11) NOT NULL AUTO_INCREMENT,
  `ISN` int(11) DEFAULT NULL,
  `Data` date NOT NULL,
  `TipoAgendamento` varchar(30) DEFAULT NULL,
  `PacienteID` varchar(20) NOT NULL,
  `Paciente` varchar(150) NOT NULL,
  `CodigoProcedimento` varchar(50) DEFAULT NULL,
  `Procedimento` varchar(200) DEFAULT NULL,
  `Convenio` varchar(100) DEFAULT NULL,
  `DataSicronizacao` timestamp NULL DEFAULT current_timestamp(),
  `PRC_Isn` int(11) DEFAULT NULL,
  PRIMARY KEY (`ID`),
  UNIQUE KEY `PRC_Isn` (`PRC_Isn`)
) ENGINE=InnoDB AUTO_INCREMENT=2279 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `pendenciaautorizacao`
--

DROP TABLE IF EXISTS `pendenciaautorizacao`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `pendenciaautorizacao` (
  `PendenciaID` int(11) NOT NULL AUTO_INCREMENT,
  `PendenciaNome` varchar(200) NOT NULL,
  `PendenciaDataHora` datetime NOT NULL DEFAULT current_timestamp(),
  `PendenciaStatus` varchar(50) NOT NULL,
  `PendenciaSolicitacaoID` varchar(20) NOT NULL,
  PRIMARY KEY (`PendenciaID`),
  KEY `FK_Pendencia_Solicitacao` (`PendenciaSolicitacaoID`),
  CONSTRAINT `FK_Pendencia_Solicitacao` FOREIGN KEY (`PendenciaSolicitacaoID`) REFERENCES `solicitacoes` (`SolicitacaoID`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `pendencias_autorizacao`
--

DROP TABLE IF EXISTS `pendencias_autorizacao`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `pendencias_autorizacao` (
  `PendenciaID` int(11) NOT NULL AUTO_INCREMENT,
  `UsuarioID` int(11) NOT NULL,
  `SolicitacaoID` varchar(20) NOT NULL,
  `DataHora` datetime NOT NULL DEFAULT current_timestamp(),
  `Descricao` varchar(255) DEFAULT NULL,
  `Concluido` tinyint(1) NOT NULL DEFAULT 0,
  `DataConclusao` datetime DEFAULT NULL,
  `Confirmada` tinyint(1) DEFAULT 0,
  `DataConfirmacao` datetime DEFAULT NULL,
  PRIMARY KEY (`PendenciaID`) USING BTREE,
  KEY `IDX_Solicitacao` (`SolicitacaoID`) USING BTREE,
  KEY `IDX_Usuario` (`UsuarioID`) USING BTREE,
  CONSTRAINT `FK_Pendencias_Solicitacao` FOREIGN KEY (`SolicitacaoID`) REFERENCES `solicitacoes` (`SolicitacaoID`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `FK_Pendencias_Usuario` FOREIGN KEY (`UsuarioID`) REFERENCES `usuarios` (`UsuarioID`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=110 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `perfil_modulo`
--

DROP TABLE IF EXISTS `perfil_modulo`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `perfil_modulo` (
  `PerfilModuloID` int(11) NOT NULL AUTO_INCREMENT,
  `PerfilID` int(11) NOT NULL,
  `Modulo` varchar(50) NOT NULL,
  PRIMARY KEY (`PerfilModuloID`),
  KEY `PerfilID` (`PerfilID`),
  CONSTRAINT `perfil_modulo_ibfk_1` FOREIGN KEY (`PerfilID`) REFERENCES `perfis` (`PerfilID`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=41 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `perfis`
--

DROP TABLE IF EXISTS `perfis`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `perfis` (
  `PerfilID` int(11) NOT NULL AUTO_INCREMENT,
  `PerfilNome` varchar(100) NOT NULL,
  `Ativo` tinyint(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`PerfilID`)
) ENGINE=InnoDB AUTO_INCREMENT=7 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `sincronizacao_log`
--

DROP TABLE IF EXISTS `sincronizacao_log`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `sincronizacao_log` (
  `LogID` int(11) NOT NULL AUTO_INCREMENT,
  `DataExecucao` datetime NOT NULL DEFAULT current_timestamp(),
  `TotalVerificados` int(11) DEFAULT 0,
  `TotalAtualizados` int(11) DEFAULT 0,
  `Erro` text DEFAULT NULL,
  `DuracaoSegundos` decimal(10,2) DEFAULT 0.00,
  PRIMARY KEY (`LogID`),
  KEY `idx_data` (`DataExecucao`)
) ENGINE=InnoDB AUTO_INCREMENT=621 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `sincronizacao_resgate`
--

DROP TABLE IF EXISTS `sincronizacao_resgate`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `sincronizacao_resgate` (
  `ID` int(11) NOT NULL AUTO_INCREMENT,
  `UltimoExameSync` datetime DEFAULT NULL,
  `DataRegistro` timestamp NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`ID`)
) ENGINE=InnoDB AUTO_INCREMENT=4 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `solicitacao_vinculos`
--

DROP TABLE IF EXISTS `solicitacao_vinculos`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `solicitacao_vinculos` (
  `VinculoID` int(11) NOT NULL AUTO_INCREMENT,
  `SolicitacaoID` varchar(50) NOT NULL,
  `Tipo` enum('orientador','autorizador') NOT NULL,
  `OrientadorID` int(11) DEFAULT NULL,
  `AutorizadorID` int(11) DEFAULT NULL,
  `Ativo` tinyint(1) NOT NULL DEFAULT 1 COMMENT '1 = ativo, 0 = inativo',
  `DataHoraInicio` datetime NOT NULL DEFAULT current_timestamp(),
  `DataHoraFim` datetime DEFAULT NULL,
  PRIMARY KEY (`VinculoID`),
  UNIQUE KEY `UK_Solicitacao_Tipo_Ativo` (`SolicitacaoID`,`Tipo`,`Ativo`),
  KEY `IDX_Tipo` (`Tipo`),
  KEY `IDX_SolicitacaoID` (`SolicitacaoID`),
  KEY `FK_Vinculo_Orientador` (`OrientadorID`),
  KEY `FK_Vinculo_Autorizador` (`AutorizadorID`),
  CONSTRAINT `FK_Vinculo_Autorizador` FOREIGN KEY (`AutorizadorID`) REFERENCES `autorizadores` (`AutorizadorID`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `FK_Vinculo_Orientador` FOREIGN KEY (`OrientadorID`) REFERENCES `orientadores` (`OrientadorID`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=42 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `solicitacoes`
--

DROP TABLE IF EXISTS `solicitacoes`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `solicitacoes` (
  `SolicitacaoID` varchar(20) NOT NULL,
  `SolicitacaoProcedID` varchar(10) NOT NULL,
  `DataSolicitacao` datetime NOT NULL,
  `PacienteID` varchar(10) NOT NULL,
  `PacienteNome` varchar(255) NOT NULL,
  `PacienteTelefone` varchar(50) DEFAULT NULL,
  `ProcedimentoID` varchar(10) NOT NULL,
  `ProcedimentoNome` varchar(255) NOT NULL,
  `Lateralidade` varchar(30) DEFAULT NULL,
  `MedicoCod` int(11) DEFAULT NULL,
  `MedicoNome` varchar(255) DEFAULT NULL,
  `ConvenioCod` int(11) DEFAULT NULL,
  `ConvenioNome` varchar(255) DEFAULT NULL,
  `EmpresaCod` int(11) DEFAULT NULL,
  `EmpresaNome` varchar(255) DEFAULT NULL,
  `DataCirurgia` datetime DEFAULT NULL,
  `data_sincronizacao` timestamp NOT NULL DEFAULT current_timestamp(),
  `Marca` varchar(10) DEFAULT NULL,
  `CirurgiaISN` int(11) DEFAULT NULL,
  `Atendimento` int(11) DEFAULT NULL,
  `CIR_HoraIni` char(50) DEFAULT NULL,
  `CIR_HoraFim` char(50) DEFAULT NULL,
  PRIMARY KEY (`SolicitacaoProcedID`),
  UNIQUE KEY `uk_solicitacao` (`SolicitacaoID`,`SolicitacaoProcedID`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `statusautorizacao`
--

DROP TABLE IF EXISTS `statusautorizacao`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `statusautorizacao` (
  `StatusID` int(11) NOT NULL,
  `StatusNome` varchar(100) NOT NULL,
  `Ativo` tinyint(1) NOT NULL DEFAULT 1,
  `StatusCategoria` varchar(50) DEFAULT NULL,
  PRIMARY KEY (`StatusID`) USING BTREE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `statuscomentario`
--

DROP TABLE IF EXISTS `statuscomentario`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `statuscomentario` (
  `ComentarioID` int(11) NOT NULL AUTO_INCREMENT,
  `StatusHistoricoID` int(11) NOT NULL,
  `UsuarioID` int(11) DEFAULT NULL,
  `ComentarioTexto` varchar(1000) NOT NULL,
  `DataRegistro` datetime NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`ComentarioID`) USING BTREE,
  KEY `FK_Comentario_StatusHistorico` (`StatusHistoricoID`) USING BTREE,
  KEY `FK_Comentario_Usuario` (`UsuarioID`) USING BTREE,
  CONSTRAINT `FK_Comentario_StatusHistorico` FOREIGN KEY (`StatusHistoricoID`) REFERENCES `autorizacaostatushistorico` (`StatusHistoricoID`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `FK_Comentario_Usuario` FOREIGN KEY (`UsuarioID`) REFERENCES `usuarios` (`UsuarioID`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=3876 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `tratamentoautorizacoes`
--

DROP TABLE IF EXISTS `tratamentoautorizacoes`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `tratamentoautorizacoes` (
  `TratamentoID` int(11) NOT NULL AUTO_INCREMENT,
  `AutorizacaoID` int(11) NOT NULL,
  `UsuarioID` int(11) NOT NULL,
  `UsuarioNome` varchar(100) NOT NULL,
  `DataTratamento` datetime NOT NULL DEFAULT current_timestamp(),
  `Mensagem` text NOT NULL,
  `UltimoTexto` text DEFAULT NULL,
  `Renovacao` int(11) DEFAULT 1,
  `StatusID` int(11) DEFAULT NULL,
  `DuracaoDesdeUltimo` int(11) DEFAULT NULL,
  `NecessitaRenovacao` tinyint(1) DEFAULT 0,
  PRIMARY KEY (`TratamentoID`),
  KEY `IDX_AutorizacaoID` (`AutorizacaoID`),
  CONSTRAINT `FK_Tratamento_Autorizacao` FOREIGN KEY (`AutorizacaoID`) REFERENCES `autorizacao` (`AutorizacaoID`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=11 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!50003 SET @saved_cs_client      = @@character_set_client */ ;
/*!50003 SET @saved_cs_results     = @@character_set_results */ ;
/*!50003 SET @saved_col_connection = @@collation_connection */ ;
/*!50003 SET character_set_client  = utf8mb4 */ ;
/*!50003 SET character_set_results = utf8mb4 */ ;
/*!50003 SET collation_connection  = utf8mb4_uca1400_ai_ci */ ;
/*!50003 SET @saved_sql_mode       = @@sql_mode */ ;
/*!50003 SET sql_mode              = 'STRICT_TRANS_TABLES,ERROR_FOR_DIVISION_BY_ZERO,NO_AUTO_CREATE_USER,NO_ENGINE_SUBSTITUTION' */ ;
DELIMITER ;;
/*!50003 CREATE*/ /*!50017 DEFINER=`root`@`localhost`*/ /*!50003 TRIGGER trg_tratamentoautorizacoes_before_insert
BEFORE INSERT ON tratamentoautorizacoes
FOR EACH ROW
BEGIN
    DECLARE ultimo_dia DATETIME;
    DECLARE ultimo_id INT;
    DECLARE contador INT;

    
    SELECT 
        DataTratamento, TratamentoID
    INTO 
        ultimo_dia, ultimo_id
    FROM tratamentoautorizacoes
    WHERE AutorizacaoID = NEW.AutorizacaoID
    ORDER BY DataTratamento DESC
    LIMIT 1;

    
    SELECT COUNT(*) + 1 INTO contador
    FROM tratamentoautorizacoes
    WHERE AutorizacaoID = NEW.AutorizacaoID;

    SET NEW.Renovacao = contador;

    
    IF ultimo_dia IS NOT NULL THEN
        SET NEW.DuracaoDesdeUltimo = TIMESTAMPDIFF(DAY, ultimo_dia, NOW());
    ELSE
        SET NEW.DuracaoDesdeUltimo = 0;
    END IF;

END */;;
DELIMITER ;
/*!50003 SET sql_mode              = @saved_sql_mode */ ;
/*!50003 SET character_set_client  = @saved_cs_client */ ;
/*!50003 SET character_set_results = @saved_cs_results */ ;
/*!50003 SET collation_connection  = @saved_col_connection */ ;

--
-- Table structure for table `usuario_marcas`
--

DROP TABLE IF EXISTS `usuario_marcas`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `usuario_marcas` (
  `UsuarioMarcaID` int(11) NOT NULL AUTO_INCREMENT,
  `UsuarioID` int(11) NOT NULL,
  `Marca` varchar(100) NOT NULL,
  PRIMARY KEY (`UsuarioMarcaID`),
  KEY `FK_UsuarioMarca_Usuario` (`UsuarioID`),
  CONSTRAINT `FK_UsuarioMarca_Usuario` FOREIGN KEY (`UsuarioID`) REFERENCES `usuarios` (`UsuarioID`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=109 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `usuario_medico`
--

DROP TABLE IF EXISTS `usuario_medico`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `usuario_medico` (
  `UsuarioMedicoID` int(11) NOT NULL AUTO_INCREMENT,
  `UsuarioID` int(11) NOT NULL,
  `MedicoNome` varchar(255) NOT NULL,
  PRIMARY KEY (`UsuarioMedicoID`),
  KEY `idx_usuario_medico` (`UsuarioID`,`MedicoNome`),
  CONSTRAINT `usuario_medico_ibfk_1` FOREIGN KEY (`UsuarioID`) REFERENCES `usuarios` (`UsuarioID`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Table structure for table `usuarios`
--

DROP TABLE IF EXISTS `usuarios`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8mb4 */;
CREATE TABLE `usuarios` (
  `UsuarioID` int(11) NOT NULL AUTO_INCREMENT,
  `Nome` varchar(255) NOT NULL,
  `Email` varchar(255) DEFAULT NULL,
  `Telefone` varchar(50) DEFAULT NULL,
  `SSO_Identificador` varchar(255) NOT NULL,
  `PerfilID` int(11) DEFAULT NULL,
  `OrientadorID` int(11) DEFAULT NULL,
  `AutorizadorID` int(11) DEFAULT NULL,
  `Ativo` tinyint(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`UsuarioID`),
  UNIQUE KEY `UQ_Usuarios_SSO` (`SSO_Identificador`),
  KEY `FK_Usuario_Perfil` (`PerfilID`),
  KEY `FK_Usuario_Orientador` (`OrientadorID`),
  KEY `FK_Usuario_Autorizador` (`AutorizadorID`),
  CONSTRAINT `FK_Usuario_Autorizador` FOREIGN KEY (`AutorizadorID`) REFERENCES `autorizadores` (`AutorizadorID`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `FK_Usuario_Orientador` FOREIGN KEY (`OrientadorID`) REFERENCES `orientadores` (`OrientadorID`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=64 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;

--
-- Temporary table structure for view `vw_tratamento_ultimo`
--

DROP TABLE IF EXISTS `vw_tratamento_ultimo`;
/*!50001 DROP VIEW IF EXISTS `vw_tratamento_ultimo`*/;
SET @saved_cs_client     = @@character_set_client;
SET character_set_client = utf8mb4;
/*!50001 CREATE VIEW `vw_tratamento_ultimo` AS SELECT
 1 AS `AutorizacaoID`,
  1 AS `TratamentoID`,
  1 AS `UsuarioID`,
  1 AS `UsuarioNome`,
  1 AS `DataTratamento`,
  1 AS `Mensagem`,
  1 AS `Renovacao`,
  1 AS `StatusID`,
  1 AS `DuracaoDesdeUltimo`,
  1 AS `NecessitaRenovacao` */;
SET character_set_client = @saved_cs_client;

--
-- Final view structure for view `vw_tratamento_ultimo`
--

/*!50001 DROP VIEW IF EXISTS `vw_tratamento_ultimo`*/;
/*!50001 SET @saved_cs_client          = @@character_set_client */;
/*!50001 SET @saved_cs_results         = @@character_set_results */;
/*!50001 SET @saved_col_connection     = @@collation_connection */;
/*!50001 SET character_set_client      = utf8mb4 */;
/*!50001 SET character_set_results     = utf8mb4 */;
/*!50001 SET collation_connection      = utf8mb4_uca1400_ai_ci */;
/*!50001 CREATE ALGORITHM=UNDEFINED */
/*!50013 DEFINER=`root`@`localhost` SQL SECURITY DEFINER */
/*!50001 VIEW `vw_tratamento_ultimo` AS select `t1`.`AutorizacaoID` AS `AutorizacaoID`,`t1`.`TratamentoID` AS `TratamentoID`,`t1`.`UsuarioID` AS `UsuarioID`,`t1`.`UsuarioNome` AS `UsuarioNome`,`t1`.`DataTratamento` AS `DataTratamento`,`t1`.`Mensagem` AS `Mensagem`,`t1`.`Renovacao` AS `Renovacao`,`t1`.`StatusID` AS `StatusID`,`t1`.`DuracaoDesdeUltimo` AS `DuracaoDesdeUltimo`,`t1`.`NecessitaRenovacao` AS `NecessitaRenovacao` from `tratamentoautorizacoes` `t1` where `t1`.`TratamentoID` = (select max(`t2`.`TratamentoID`) from `tratamentoautorizacoes` `t2` where `t2`.`AutorizacaoID` = `t1`.`AutorizacaoID`) */;
/*!50001 SET character_set_client      = @saved_cs_client */;
/*!50001 SET character_set_results     = @saved_cs_results */;
/*!50001 SET collation_connection      = @saved_col_connection */;
/*!40103 SET TIME_ZONE=@OLD_TIME_ZONE */;

/*!40101 SET SQL_MODE=@OLD_SQL_MODE */;
/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
/*M!100616 SET NOTE_VERBOSITY=@OLD_NOTE_VERBOSITY */;

-- Dump completed on 2026-02-18 23:29:45
