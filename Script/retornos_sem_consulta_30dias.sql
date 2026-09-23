-- ============================================================================
-- Retornos sem origem válida dentro de 30 dias
-- ----------------------------------------------------------------------------
-- Regra: um atendimento marcado como retorno (ATENDIME.SN_RETORNO = 'S') só é
-- legítimo se, nos 30 dias anteriores, o mesmo paciente teve:
--
--   (a) uma CONSULTA na MESMA ESPECIALIDADE  -- atendimento tipo 'A' ou 'E'
--       ou
--   (b) uma CIRURGIA REALIZADA               -- AVISO_CIRURGIA, TP_SITUACAO='R'
--
-- Esta consulta lista os retornos que não atendem nem (a) nem (b).
--
-- Sobre (b): o retorno pós-operatório é do cirurgião, e o aviso cirúrgico não
-- guarda especialidade própria — por isso a cirurgia vale como origem
-- independentemente da especialidade do retorno. Restringir à especialidade do
-- atendimento da cirurgia acusaria 1 caso a mais, e na dúvida não se acusa.
--
-- Internação ('I'), urgência ('U') e demais tipos não contam como consulta de
-- origem; a cirurgia entra pelo aviso cirúrgico, não pelo atendimento.
--
-- Para outro período, troque apenas as duas datas do bloco WHERE.
-- Somente leitura.
-- ============================================================================

SELECT R.CD_ATENDIMENTO,
       TO_CHAR(R.DT_ATENDIMENTO, 'DD/MM/YYYY')      AS DT_RETORNO,
       R.CD_PACIENTE,
       P.NM_PACIENTE,
       R.CD_PRESTADOR,
       PR.NM_PRESTADOR,
       R.CD_ESPECIALID,
       E.DS_ESPECIALID,
       R.CD_CONVENIO,
       CV.NM_CONVENIO,
       R.TP_ATENDIMENTO,
       -- Contexto 1: consulta anterior mais recente na mesma especialidade,
       -- mesmo fora da janela. Vazio = nunca houve nenhuma.
       (SELECT TO_CHAR(MAX(C.DT_ATENDIMENTO), 'DD/MM/YYYY')
          FROM DBAMV.ATENDIME C
         WHERE C.CD_PACIENTE    = R.CD_PACIENTE
           AND C.CD_ESPECIALID  = R.CD_ESPECIALID
           AND C.CD_ATENDIMENTO <> R.CD_ATENDIMENTO
           AND C.TP_ATENDIMENTO IN ('A','E')
           AND C.DT_ATENDIMENTO <  R.DT_ATENDIMENTO)          AS ULT_CONSULTA_ESPEC,
       (SELECT TRUNC(R.DT_ATENDIMENTO) - TRUNC(MAX(C.DT_ATENDIMENTO))
          FROM DBAMV.ATENDIME C
         WHERE C.CD_PACIENTE    = R.CD_PACIENTE
           AND C.CD_ESPECIALID  = R.CD_ESPECIALID
           AND C.CD_ATENDIMENTO <> R.CD_ATENDIMENTO
           AND C.TP_ATENDIMENTO IN ('A','E')
           AND C.DT_ATENDIMENTO <  R.DT_ATENDIMENTO)          AS DIAS_DESDE_ULT_CONSULTA,
       -- Contexto 2: cirurgia realizada mais recente antes do retorno,
       -- mesmo fora da janela.
       (SELECT TO_CHAR(MAX(AV.DT_REALIZACAO), 'DD/MM/YYYY')
          FROM DBAMV.AVISO_CIRURGIA AV
         WHERE AV.CD_PACIENTE  = R.CD_PACIENTE
           AND AV.TP_SITUACAO  = 'R'
           AND AV.DT_REALIZACAO < R.DT_ATENDIMENTO)           AS ULT_CIRURGIA,
       (SELECT TRUNC(R.DT_ATENDIMENTO) - TRUNC(MAX(AV.DT_REALIZACAO))
          FROM DBAMV.AVISO_CIRURGIA AV
         WHERE AV.CD_PACIENTE  = R.CD_PACIENTE
           AND AV.TP_SITUACAO  = 'R'
           AND AV.DT_REALIZACAO < R.DT_ATENDIMENTO)           AS DIAS_DESDE_ULT_CIRURGIA,
       -- Contexto 3: cirurgia realizada DEPOIS do retorno (até 60 dias).
       -- Preenchido = o "retorno" foi provavelmente uma consulta pré-operatória.
       (SELECT TO_CHAR(MIN(AV.DT_REALIZACAO), 'DD/MM/YYYY')
          FROM DBAMV.AVISO_CIRURGIA AV
         WHERE AV.CD_PACIENTE   = R.CD_PACIENTE
           AND AV.TP_SITUACAO   = 'R'
           AND TRUNC(AV.DT_REALIZACAO) >= TRUNC(R.DT_ATENDIMENTO)
           AND TRUNC(AV.DT_REALIZACAO) <= TRUNC(R.DT_ATENDIMENTO) + 60) AS CIRURGIA_POSTERIOR
  FROM DBAMV.ATENDIME R
  LEFT JOIN DBAMV.PACIENTE   P  ON P.CD_PACIENTE    = R.CD_PACIENTE
  LEFT JOIN DBAMV.PRESTADOR  PR ON PR.CD_PRESTADOR  = R.CD_PRESTADOR
  LEFT JOIN DBAMV.ESPECIALID E  ON E.CD_ESPECIALID  = R.CD_ESPECIALID
  LEFT JOIN DBAMV.CONVENIO   CV ON CV.CD_CONVENIO   = R.CD_CONVENIO
 WHERE R.SN_RETORNO      = 'S'
   AND R.TP_ATENDIMENTO IN ('A','E')
   AND R.DT_ATENDIMENTO >= DATE '2026-08-01'
   AND R.DT_ATENDIMENTO <  DATE '2026-09-01'
   -- (a) nenhuma consulta na mesma especialidade nos 30 dias anteriores
   AND NOT EXISTS (
         SELECT 1
           FROM DBAMV.ATENDIME C
          WHERE C.CD_PACIENTE    = R.CD_PACIENTE
            AND C.CD_ESPECIALID  = R.CD_ESPECIALID
            AND C.CD_ATENDIMENTO <> R.CD_ATENDIMENTO
            AND C.TP_ATENDIMENTO IN ('A','E')
            -- TRUNC compara dia-calendário. Hoje DT_ATENDIMENTO é sempre
            -- meia-noite e o resultado seria o mesmo sem ele; fica como garantia
            -- caso passem a gravar hora, senão a borda da janela erraria por horas.
            AND TRUNC(C.DT_ATENDIMENTO) <  TRUNC(R.DT_ATENDIMENTO)
            AND TRUNC(C.DT_ATENDIMENTO) >= TRUNC(R.DT_ATENDIMENTO) - 30
       )
   -- (b) nenhuma cirurgia realizada nos 30 dias anteriores
   AND NOT EXISTS (
         SELECT 1
           FROM DBAMV.AVISO_CIRURGIA AV
          WHERE AV.CD_PACIENTE = R.CD_PACIENTE
            AND AV.TP_SITUACAO = 'R'                          -- R = realizado
            AND TRUNC(AV.DT_REALIZACAO) <  TRUNC(R.DT_ATENDIMENTO)
            AND TRUNC(AV.DT_REALIZACAO) >= TRUNC(R.DT_ATENDIMENTO) - 30
       )
 ORDER BY R.DT_ATENDIMENTO, R.CD_ATENDIMENTO;
