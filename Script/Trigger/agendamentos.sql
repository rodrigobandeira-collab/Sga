DELIMITER $$

CREATE TRIGGER trg_agendamento_insert
AFTER INSERT ON agendamentos
FOR EACH ROW
BEGIN
  INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, CamposAlterados)
  VALUES (NEW.SolicitacaoID, @usuario_id, 'Agendamento', 'INSERT',
          'Novo agendamento criado',
          JSON_OBJECT('DataAgendamento', NEW.DataAgendamento, 'OrientadorID', NEW.OrientadorID));
END$$

CREATE TRIGGER trg_agendamento_update
AFTER UPDATE ON agendamentos
FOR EACH ROW
BEGIN
  DECLARE campos JSON DEFAULT JSON_OBJECT();
  IF OLD.DataAgendamento <> NEW.DataAgendamento THEN
    SET campos = JSON_SET(campos, '$.DataAgendamento', JSON_ARRAY(OLD.DataAgendamento, NEW.DataAgendamento));
  END IF;
  IF OLD.OrientadorID <> NEW.OrientadorID THEN
    SET campos = JSON_SET(campos, '$.OrientadorID', JSON_ARRAY(OLD.OrientadorID, NEW.OrientadorID));
  END IF;

  INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, CamposAlterados)
  VALUES (NEW.SolicitacaoID, @usuario_id, 'Agendamento', 'UPDATE',
          'Agendamento alterado', campos);
END$$

DELIMITER ;
