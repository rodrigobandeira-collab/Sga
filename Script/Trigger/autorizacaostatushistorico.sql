DELIMITER $$

CREATE TRIGGER trg_statushistorico_insert
AFTER INSERT ON autorizacaostatushistorico
FOR EACH ROW
BEGIN
  INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, CamposAlterados)
  VALUES (NEW.SolicitacaoID, @usuario_id, 'StatusHistorico', 'INSERT',
          CONCAT('Status alterado para ID ', NEW.StatusID),
          JSON_OBJECT('StatusID', NEW.StatusID, 'DataRegistro', NEW.DataRegistro));
END$$

DELIMITER ;
