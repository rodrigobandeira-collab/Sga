-- CID e código TUSS na solicitação.
-- CID: vem do atendimento do MV (ATENDIME.CD_CID) no sincronismo e pode ser
--      ajustado em "Ajustar dados" (lápis). Obrigatório para a guia entrar no
--      fluxo de autorização (app/utils/cid_tuss.py).
-- CodigoTUSS: por linha de procedimento, da tabela TUSS do MV pelo CD_PRO_FAT
--      da cirurgia (o do convênio, senão o geral).
ALTER TABLE solicitacoes
  ADD COLUMN CID VARCHAR(10) NULL AFTER IndicacaoClinica,
  ADD COLUMN CodigoTUSS VARCHAR(20) NULL AFTER CID;

-- CRM do médico solicitante (PRESTADOR.DS_CODIGO_CONSELHO + conselho/UF), ex.: "CRM 14130/PE".
ALTER TABLE solicitacoes ADD COLUMN MedicoCRM VARCHAR(30) NULL AFTER MedicoNome;
