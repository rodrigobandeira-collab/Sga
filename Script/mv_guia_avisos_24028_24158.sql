-- Guia de autorização (GUIA) dos avisos 24028 (ABIDENEGO) e 24158 (DARCI),
-- no mesmo formato da que o NEOH cria para os avisos dele (ex.: guia 48769 do
-- aviso 24030): procedimento ('P'), pendente ('P'), convênio do procedimento
-- principal. Os gatilhos da GUIA no MV completam o resto (número, itens,
-- cobertura, log) — por isso a empresa da sessão precisa estar atribuída.
--
-- ATENÇÃO: a guia entra no fluxo de autorização/faturamento do convênio.
-- Confirme com o faturamento antes. Rodar no MV de produção (PRD4692).

BEGIN DBAMV.PKG_MV2000.ATRIBUI_EMPRESA(1); END;
/

INSERT INTO DBAMV.GUIA (CD_GUIA, TP_GUIA, CD_CONVENIO, SN_OBSERVACAO, DT_GERACAO,
                        CD_AVISO_CIRURGIA, TP_SITUACAO)
SELECT DBAMV.SEQ_GUIA.NEXTVAL, 'P', ca.CD_CONVENIO, 'N', SYSDATE, ca.CD_AVISO_CIRURGIA, 'P'
  FROM DBAMV.CIRURGIA_AVISO ca
 WHERE ca.CD_AVISO_CIRURGIA IN (24028, 24158)
   AND ca.SN_PRINCIPAL = 'S'
   AND NOT EXISTS (SELECT 1 FROM DBAMV.GUIA g WHERE g.CD_AVISO_CIRURGIA = ca.CD_AVISO_CIRURGIA);

-- Conferência: devem aparecer 3 guias (24030 é a do NEOH, de referência)
SELECT g.CD_AVISO_CIRURGIA, g.CD_GUIA, g.TP_GUIA, g.TP_SITUACAO, g.CD_CONVENIO, g.NR_GUIA,
       (SELECT COUNT(*) FROM DBAMV.IT_GUIA i WHERE i.CD_GUIA = g.CD_GUIA) ITENS
  FROM DBAMV.GUIA g
 WHERE g.CD_AVISO_CIRURGIA IN (24028, 24158, 24030)
 ORDER BY 1;

COMMIT;
