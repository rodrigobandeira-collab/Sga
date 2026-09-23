DELIMITER $$

CREATE TRIGGER trg_anexo_insert
AFTER INSERT ON anexossolicitacao
FOR EACH ROW
BEGIN
  INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, CamposAlterados)
  VALUES (NULL, @usuario_id, 'Anexo', 'INSERT',
          CONCAT('Anexo adicionado: ', NEW.AnexoNome),
          JSON_OBJECT('CaminhoAnexo', NEW.CaminhoAnexo, 'DataAnexo', NEW.DataAnexo));
END$$

DELIMITER ;
