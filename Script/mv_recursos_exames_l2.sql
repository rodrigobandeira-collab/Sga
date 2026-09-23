-- Recursos de exame oftalmológico da L2 no MV (DBAMV.RECURSO_CENTRAL).
--
-- Tipo 'E' (Equipamento) — a constraint CNT_RECUR_CENTR_1_CK aceita E, S, P e O,
-- e o comentário da coluna define a ordem: Equipamento, Sala, Prestador, Outros.
-- Os recursos que já existiam são todos 'S' (salas e consultórios); estes são os
-- aparelhos em si, cada um com agenda própria.
--
-- O nome termina em "L2" como os demais recursos daquela unidade, e cabe nos 30
-- caracteres da coluna — por isso "OCT - COERENCIA OPTICA L2" e não o nome por
-- extenso do exame.
--
-- O código sai de SEQ_RECURSO_CENTRAL, a mesma sequência que a tela do MV usa.
-- O NOT EXISTS pelo nome torna o script repetível: rodar duas vezes não cria
-- recurso duplicado.
INSERT INTO DBAMV.RECURSO_CENTRAL
    (CD_RECURSO_CENTRAL, DS_RECURSO_CENTRAL, TP_RECURSO, SN_ATIVO, DS_SIGLA_AGENDAMENTO)
SELECT DBAMV.SEQ_RECURSO_CENTRAL.NEXTVAL, x.ds, 'E', 'S', x.sigla
  FROM (SELECT 'OCT - COERENCIA OPTICA L2' ds, 'OCT' sigla FROM DUAL UNION ALL
        SELECT 'PENTACAM L2',              'PEN' FROM DUAL UNION ALL
        SELECT 'TOPOGRAFIA CORNEANA L2',   'TOP' FROM DUAL UNION ALL
        SELECT 'BIOMETRIA OCULAR L2',      'BIO' FROM DUAL UNION ALL
        SELECT 'MICROSCOPIA ESPECULAR L2', 'MIC' FROM DUAL UNION ALL
        SELECT 'RETINOGRAFIA L2',          'RET' FROM DUAL UNION ALL
        SELECT 'PAQUIMETRIA CORNEANA L2',  'PAQ' FROM DUAL UNION ALL
        SELECT 'CAMPIMETRIA VISUAL L2',    'CAM' FROM DUAL UNION ALL
        SELECT 'TOPOLYZER L2',             'TPZ' FROM DUAL) x
 WHERE NOT EXISTS (SELECT 1 FROM DBAMV.RECURSO_CENTRAL r
                    WHERE UPPER(r.DS_RECURSO_CENTRAL) = UPPER(x.ds));
COMMIT;

-- ---------------------------------------------------------------------------
-- 23/09/2026: recurso do YAG e escalas dos equipamentos.
--
-- O YAG entrou depois: a capsulotomia tinha sido classificada como consultório,
-- e a clínica decidiu dar agenda própria ao aparelho (15 min por procedimento).
--
-- As escalas seguem o padrão da clínica: segunda a sábado, 08:00-12:00 e
-- 13:00-17:00 (o intervalo de 1h é o vão entre as duas faixas — o MV não tem
-- campo de almoço), setor 77 (Oftalmologia) e SEM prestador, porque a agenda é
-- da máquina: quem executou fica no registro da realização.
--
-- SN_AGENDA_DINAMICA='S' faz o MV respeitar o tempo de cada item; QT_HORARIO é
-- a grade base, calculada como 240 minutos / tempo do exame daquele aparelho —
-- assim um exame do tamanho da grade ocupa um horário exato.
--
--   recurso 18 OCT ............. 8 min -> 30 horários por faixa
--   recurso 19 Pentacam ....... 10 min -> 24
--   recurso 20 Topografia ...... 3 min -> 80
--   recurso 21 Biometria ....... 8 min -> 30
--   recurso 22 Microscopia ..... 3 min -> 80
--   recurso 23 Retinografia .... 3 min -> 80
--   recurso 24 Paquimetria ..... 3 min -> 80
--   recurso 25 Campimetria .... 10 min -> 24
--   recurso 26 Topolyzer ...... 10 min -> 24
--   recurso 27 YAG ............ 15 min -> 16
--
-- São 120 escalas (10 recursos x 6 dias x 2 faixas), criadas pelo script
-- Python desta data. Criar a escala NÃO libera horário: é preciso gerar e
-- liberar a agenda pela tela do MV, sempre informando a escala — gerar sem
-- filtro refaz a agenda de todos os prestadores.

-- 23/09/2026 (ajuste): as agendas dos equipamentos são por ORDEM DE CHEGADA.
--
-- TP_HORARIO = 'C' (chegada) em vez de 'M' (hora marcada) nas 120 escalas dos
-- recursos 18 a 27. Nenhuma agenda tinha sido gerada ainda, então a troca não
-- mexeu em marcação nenhuma.
--
-- QT_HORARIO ficou como estava (30/24/80/16 por faixa) de propósito. A única
-- escala 'C' que já existia aqui usava QT_HORARIO=1 e gerava UM horário por
-- dia — mas cada horário do MV (IT_AGENDA_CENTRAL) guarda UM paciente, então
-- um horário só significaria um paciente por dia. Mantendo a grade, cada
-- paciente ocupa uma posição da fila e o horário vira ordem de chegada, não
-- compromisso: é o que a recepção usa para ordenar e o que o SGC precisa para
-- oferecer vaga (ele lista horário sem paciente).
UPDATE DBAMV.ESCALA_CENTRAL SET TP_HORARIO = 'C'
 WHERE CD_RECURSO_CENTRAL BETWEEN 18 AND 27;
COMMIT;
