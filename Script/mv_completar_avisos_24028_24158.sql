-- Completa os avisos 24028 (ABIDENEGO) e 24158 (DARCI), gravados pelo SGA, com
-- os campos que a tela do MV e o NEOH sempre preenchem e o SGA deixava vazios.
-- Sem eles o NEOH mostra o horário só como "Ocupado", sem paciente nem médico.
-- Só preenche o que está NULL (NVL); nada que já tenha valor é trocado.
-- Valores conferidos no MV em 13/10/2026 (idade pela DT_NASCIMENTO do paciente,
-- especialidade = principal do cirurgião 1510, porte do catálogo CIRURGIA 1596,
-- plano pelo CON_PLA do próprio aviso).

UPDATE DBAMV.AVISO_CIRURGIA
   SET SN_CONFIRMADO     = NVL(SN_CONFIRMADO, 'N'),
       SN_ANESTESISTA_CC = NVL(SN_ANESTESISTA_CC, 'N'),
       TP_CIRURGIAS      = NVL(TP_CIRURGIAS, 'E'),
       VL_IDADE          = NVL(VL_IDADE, 80),
       DS_IDADE          = NVL(DS_IDADE, '80'),
       TP_IDADE          = NVL(TP_IDADE, 'A')
 WHERE CD_AVISO_CIRURGIA = 24028;

UPDATE DBAMV.AVISO_CIRURGIA
   SET SN_CONFIRMADO     = NVL(SN_CONFIRMADO, 'N'),
       SN_ANESTESISTA_CC = NVL(SN_ANESTESISTA_CC, 'N'),
       TP_CIRURGIAS      = NVL(TP_CIRURGIAS, 'E'),
       VL_IDADE          = NVL(VL_IDADE, 87),
       DS_IDADE          = NVL(DS_IDADE, '87'),
       TP_IDADE          = NVL(TP_IDADE, 'A')
 WHERE CD_AVISO_CIRURGIA = 24158;

UPDATE DBAMV.CIRURGIA_AVISO ca
   SET CD_ESPECIALID = NVL(CD_ESPECIALID, 42),
       TP_CIRURGIA   = NVL(TP_CIRURGIA, 'P'),
       SN_REOP       = NVL(SN_REOP, 'N'),
       DS_CON_PLA    = NVL(DS_CON_PLA, (SELECT cp.DS_CON_PLA FROM DBAMV.CON_PLA cp
                                         WHERE cp.CD_CONVENIO = ca.CD_CONVENIO
                                           AND cp.CD_CON_PLA = ca.CD_CON_PLA))
 WHERE ca.CD_AVISO_CIRURGIA IN (24028, 24158);

-- A movimentação do centro cirúrgico das duas agendas criadas hoje ficou sem
-- empresa (a sessão não tinha ATRIBUI_EMPRESA); as do MV/NEOH têm 1.
UPDATE DBAMV.MOV_CENTRO_CIRURGICO
   SET CD_MULTI_EMPRESA = 1
 WHERE CD_AVISO_CIRURGIA IN (24028, 24158) AND CD_MULTI_EMPRESA IS NULL;

-- Conferência (24030 é o do NEOH, de referência)
SELECT a.CD_AVISO_CIRURGIA, a.SN_CONFIRMADO, a.TP_CIRURGIAS, a.VL_IDADE, a.TP_IDADE,
       ca.CD_ESPECIALID, ca.TP_CIRURGIA, ca.DS_CON_PLA, ca.SN_REOP,
       (SELECT MAX(m.CD_MULTI_EMPRESA) FROM DBAMV.MOV_CENTRO_CIRURGICO m
         WHERE m.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA) EMPRESA
  FROM DBAMV.AVISO_CIRURGIA a
  JOIN DBAMV.CIRURGIA_AVISO ca ON ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
 WHERE a.CD_AVISO_CIRURGIA IN (24028, 24158, 24030);

COMMIT;
