DELIMITER $$

CREATE TRIGGER trg_autorizacao_update
AFTER UPDATE ON autorizacao
FOR EACH ROW
BEGIN
  DECLARE campos JSON DEFAULT JSON_OBJECT();
  IF OLD.StatusID <> NEW.StatusID THEN
    SET campos = JSON_SET(campos, '$.StatusID', JSON_ARRAY(OLD.StatusID, NEW.StatusID));
  END IF;
  IF OLD.Comentario <> NEW.Comentario THEN
    SET campos = JSON_SET(campos, '$.Comentario', JSON_ARRAY(OLD.Comentario, NEW.Comentario));
  END IF;

  INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, CamposAlterados)
  VALUES (NEW.SolicitacaoID, @usuario_id, 'Autorizacao', 'UPDATE',
          'Atualização de autorização', campos);
END$$

DELIMITER ;
