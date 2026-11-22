-- Completa a guia 49710 (aviso 24028, ABIDENEGO) no formato da guia 48769 que o
-- NEOH criou para o aviso 24030 (mesmo procedimento e convênio): paciente na guia
-- e o item do procedimento 30307147 ligado ao procedimento do aviso (57456).
-- Rodar no MV de produção (PRD4692) e conferir antes do COMMIT.

BEGIN DBAMV.PKG_MV2000.ATRIBUI_EMPRESA(1); END;
/

UPDATE DBAMV.GUIA SET CD_PACIENTE = 25363
 WHERE CD_GUIA = 49710 AND CD_PACIENTE IS NULL;

INSERT INTO DBAMV.IT_GUIA (CD_IT_GUIA, CD_GUIA, CD_PRO_FAT, QT_AUTORIZADO, DT_GERACAO, CD_USU_GERACAO,
                           TP_PRE_POS_CIRURGICO, SN_FATURA_DIRETO, TP_SITUACAO, CD_MVTO, CD_IT_MVTO,
                           TP_MVTO, SN_ALTO_CUSTO)
SELECT DBAMV.SEQ_IT_GUIA.NEXTVAL, 49710, '30307147', 1, SYSDATE, 'MARIA.LILIANE',
       'PRE', 'N', 'S', 24028, 57456, 'Cirurgia', 'N'
  FROM DUAL
 WHERE NOT EXISTS (SELECT 1 FROM DBAMV.IT_GUIA WHERE CD_GUIA = 49710);

-- Conferência: as duas guias devem ficar iguais (48769 = NEOH, referência)
SELECT g.CD_GUIA, g.CD_AVISO_CIRURGIA, g.CD_PACIENTE, g.TP_GUIA, g.TP_SITUACAO, g.CD_CONVENIO,
       (SELECT COUNT(*) FROM DBAMV.IT_GUIA i WHERE i.CD_GUIA = g.CD_GUIA) ITENS
  FROM DBAMV.GUIA g WHERE g.CD_GUIA IN (49710, 48769);

COMMIT;
