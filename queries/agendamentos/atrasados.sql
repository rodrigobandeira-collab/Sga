SELECT 
    s.SolicitacaoID,
    s.PacienteID,
    s.PacienteNome,
    s.ProcedimentoNome,
    s.ConvenioNome,
    s.MedicoNome,
    a.AgendamentoID,
    a.DataAgendamento,
    a.StatusAgendamento,
    o.OrientadorNome
FROM solicitacoes s
JOIN agendamentos a ON a.SolicitacaoID = s.SolicitacaoID
LEFT JOIN orientadores o ON o.OrientadorID = a.OrientadorID
WHERE DATE(a.DataAgendamento) < CURDATE()
  AND a.StatusAgendamento = 'Agendado'
  AND s.MarcaID IN ({marcas_usuario})  
