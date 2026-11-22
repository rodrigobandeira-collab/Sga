-- Avisos 24028 e 24158 (gravados pelo SGA): tira a marca de integração do item
-- e preenche a observação do item, como a tela do MV e o NEOH gravam.
-- Em 5.136 itens de aviso dos últimos 60 dias, só estes 2 têm
-- CD_AVISO_CIRURGIA_INTEGRA preenchido — suspeita de o NEOH os tratar como de
-- outra integração e mostrar só "Ocupado".

UPDATE DBAMV.CIRURGIA_AVISO ca
   SET ca.CD_AVISO_CIRURGIA_INTEGRA = NULL,
       ca.CD_SEQ_INTEGRA = NULL,
       ca.DT_INTEGRA = NULL,
       ca.DS_OBSERVACAO = NVL(ca.DS_OBSERVACAO,
           SUBSTR('Observações:' || (SELECT a.DS_OBS_AVISO FROM DBAMV.AVISO_CIRURGIA a
                                      WHERE a.CD_AVISO_CIRURGIA = ca.CD_AVISO_CIRURGIA), 1, 4000))
 WHERE ca.CD_AVISO_CIRURGIA IN (24028, 24158);

SELECT CD_AVISO_CIRURGIA, CD_AVISO_CIRURGIA_INTEGRA, CD_SEQ_INTEGRA, DT_INTEGRA,
       SUBSTR(DS_OBSERVACAO, 1, 60) OBS
  FROM DBAMV.CIRURGIA_AVISO
 WHERE CD_AVISO_CIRURGIA IN (24028, 24158, 24030);

COMMIT;
