DELIMITER $$

CREATE TRIGGER trg_comentario_insert
AFTER INSERT ON statuscomentario
FOR EACH ROW
BEGIN
  INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao)
  SELECT ash.SolicitacaoID, NEW.UsuarioID, 'Comentario', 'INSERT',
         CONCAT('Comentário adicionado: ', LEFT(NEW.ComentarioTexto, 100))
  FROM autorizacaostatushistorico AS ash
  WHERE ash.StatusHistoricoID = NEW.StatusHistoricoID;
END$$

DELIMITER ;
