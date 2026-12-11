"""Pedido cirúrgico completo — os mesmos campos do pedido do Neo (Intelectah).

POR QUE
-------
O hospital quer que a solicitação do SGA saia completa, como sai o pedido de
agendamento do Neo: paciente com ficha clínica, convênio com plano e carteira,
a cirurgia (bloco, regime, caráter, reserva de leito, CID, lado e região), a
internação, a equipe anestésica, a cobrança, os itens (procedimentos, equipe,
OPME, equipamentos, sangue, caixas, exames, materiais, lentes), os anexos e o
resumo. O levantamento campo a campo está em docs/neo-agendamento-campos.md.

COMO É GUARDADO
---------------
A guia continua nascendo em `solicitacoes` (uma linha por procedimento), com
a mesma numeração, histórico e auditoria da Nova solicitação de antes — o
resto do SGA (autorização, régua, aviso no MV) segue lendo dali. O que o Neo
pede a mais vai em `solicitacao_pedido`: uma linha por guia, os campos
principais em colunas (para filtrar e conferir) e o pedido inteiro em JSON
(`Dados`), que é o que a tela relê. Campo novo no Neo vira chave nova no JSON,
sem ALTER TABLE.

As listas fixas abaixo são as do Neo da Max Day em 25/11/2026. As que vêm do
MV (planos, CID, procedimentos, médicos, anestesistas, salas, produtos) são
buscadas ao vivo pelas rotas de app/routes/pedido_completo.py.
"""

import json

SIM_NAO = ["Não", "Sim"]
SIM_NAO_NI = ["Não", "Sim", "Não informado"]

OPCOES = {
    # ---------------------------------------------------------------- paciente
    "sexo": ["Masculino", "Feminino", "Ignorado", "Indefinido", "Não-binário"],
    "tipo_idade": ["Ano", "Mês", "Dia"],
    "recem_nascido": SIM_NAO,
    # ficha clínica
    "alergico_latex": SIM_NAO_NI,
    "restricao_transfusao": SIM_NAO_NI,
    "dialitico": SIM_NAO_NI,
    "hipertermia_maligna": SIM_NAO,
    "obeso": SIM_NAO_NI,
    "necessidades_especiais": SIM_NAO_NI,
    "medicacao_continua": SIM_NAO,
    "classificacao_risco": ["Baixo risco cirúrgico (simples)", "Procedimentos de média complexidade",
                            "Procedimentos de alta complexidade", "Máxima complexidade"],
    "oncologico": SIM_NAO,
    "jejum_abreviado": SIM_NAO,
    "marca_passo": SIM_NAO,
    "autista": SIM_NAO,
    "preparo_manitol": SIM_NAO_NI,
    "marcacao_pre_operatoria": SIM_NAO_NI,
    "sistema_verion": SIM_NAO_NI,

    # ---------------------------------------------------------------- cirurgia
    "guia_autorizada": SIM_NAO,
    "possui_opme": SIM_NAO,
    "origem_opme": ["CASA", "FORNECEDOR"],
    "possui_caixa": SIM_NAO,
    "preferencia_agendamento": ["Agendar já (sem aguardar autorização)", "Agendar só após a autorização"],
    "bloco": ["CENTRO CIRURGICO", "ENDOSCOPIA"],
    "tecnica": ["Convencional", "Vídeo", "Robótica", "Holep"],
    "reserva_leito": ["APARTAMENTO", "ENFERMARIA", "ENFERMARIA COM UTI", "ENFERMARIA SEM UTI",
                      "NÃO NECESSÁRIO", "SIM, NECESSÁRIO", "UCO", "UTI", "UTI NEO", "UTI PEDIÁTRICA"],
    "clinica": ["CLINICO", "GINECOLOGICA_OBSTETRICA", "PEDIATRICA", "ORTOPEDICA", "EXAMES",
                "GERAL", "ENDOVASCULAR"],
    # Lado: os do Neo. OD/OE/AO continuam valendo na oftalmologia (lateralidade.py).
    "lateralidade": ["Esquerdo", "Direito", "Bilateral", "Não se aplica", "Superior", "Inferior"],
    "congelacao": SIM_NAO,
    "paciente_de_acordo": SIM_NAO,
    "intubacao_dificil": SIM_NAO,
    "pedido_conjunto": SIM_NAO_NI,
    "arco_cirurgico": SIM_NAO,
    "exames_pre_operatorio": ["Pendente p/ agendamento", "Agendado", "Realizado", "Suspenso", "Cancelado"],
    "fast_tracking": SIM_NAO,
    "solicitacao_esportiva": SIM_NAO,
    "prioridade": ["Alta", "Média", "Baixa"],
    "liminar_judicial": SIM_NAO_NI,
    "biopsia_anatomo": SIM_NAO,
    "contem_demarcacao": SIM_NAO,
    "local_demarcacao": ["Interno", "Externo"],
    "tipagem_sanguinea": ["A", "B", "O", "AB"],
    "fator_rh": ["Positivo (+)", "Negativo (-)"],
    "biopsia": SIM_NAO_NI,
    "caracteristica": ["Benigno", "Maligno"],
    "uso_imagem": ["Não será necessário", "Sim, para fins acadêmicos", "Sim, para fins de divulgação"],
    "isolamento": SIM_NAO,

    # ---------------------------------------------------------------- internação
    "tipo_atendimento": ["INTERNADO", "EXTERNO", "SADT"],
    "carater": ["Eletiva", "Eletiva Sem Autorização", "Urgência", "Emergência", "Guia incorreta",
                "Guia negada", "Guia vencida", "Guia de urgência", "Guia cancelada", "Guia autorizada",
                "Sem guia", "Guia em auditoria", "Encaixe CC", "Encaixe Urgência", "Encaixe Eletivo",
                "Exame", "Internação clínica"],
    "regime": ["Hospitalar", "Hospital dia", "Ambulatorial"],
    "acomodacao": ["APARTAMENTO SIMPLES", "APARTAMENTO SUITE", "ENFERMARIA 2 LEITOS COM WC",
                   "ENFERMARIA 4 LEITOS", "APARTAMENTO STANDARD", "APARTAMENTO MAIS",
                   "APARTAMENTO EXCLUSIVO", "HOSPITAL DIA APARTAMENTO", "UTI ADULTO",
                   "UTI CARDIOVASCULAR", "Apartamento", "Enfermaria", "UTI"],
    "reserva_uti": SIM_NAO,
    "tipo_leito": ["Quarto", "Box"],
    "antibiotico": SIM_NAO,
    "tricotomia": SIM_NAO,
    "tipo_vaga": ["UTI", "Clínica", "Cirúrgica", "Oncologia", "Iodoterapia e Gama Knife", "Paciente de PS",
                  "Vaga Cedida", "Obstetrícia", "Pediatria", "Unidade cardio neuro vascular", "Day clinic",
                  "UCNV/SEMI INT", "UCNV/UTI"],
    "instrumentador": SIM_NAO,
    "classificacao_gestacional": ["Gestante", "Lactente", "Gestação gemelar", "Gestação trigemelar",
                                  "Gestação quadrigemelar", "Gestação única"],
    "internacao_vespera": SIM_NAO,

    # ---------------------------------------------------------------- anestesia
    "origem_anestesia": ["EQUIPE", "PLANTÃO DA CASA", "PRÓPRIO MÉDICO", "NÃO INFORMAR"],
    "apoa": ["LIBERADO", "À LIBERAR", "NÃO LIBERADO", "NÃO SE APLICA"],
    "tipo_anestesia": [
        "BIER", "BLOQUEIO COMBINADO (RAQUI+PERIDURAL)", "BLOQUEIO DA MAO", "BLOQUEIO DE NERVOS DE MMII",
        "BLOQUEIO DE NERVOS DE MMSS", "BLOQUEIO DE NERVOS DO CRANIO - FACE",
        "BLOQUEIO DE NERVOS FEMORAL E CIATICO", "BLOQUEIO DE PLEXO BRAQUIAL + SEDACAO",
        "BLOQUEIO DO GANGLIO CELIACO", "BLOQUEIO DO PE", "BLOQUEIO DOS NERVOS PLEXO CERVICAL",
        "BLOQUEIO GANGLIO ESTRELADO", "BLOQUEIO ILEO INGUINAL", "BLOQUEIO INTERCOSTAL",
        "BLOQUEIO LOCAL + SEDACAO", "BLOQUEIO OFTALMOLOGICO", "BLOQUEIO PARA CERVICAL UTERINO",
        "BLOQUEIO PARA TERAPIA DA DOR", "BLOQUEIO PENIANO", "BLOQUEIO PERIDURAL + SEDACAO",
        "BLOQUEIO PLEXO BRAQUIAL", "BLOQUEIO PLEXO BRAQUIAL AXILAR",
        "BLOQUEIO PLEXO BRAQUIAL INFRA CLAVICULAR CONTINUO", "BLOQUEIO PLEXO BRAQUIAL INFRA CLAVICULAR SIMPLES",
        "BLOQUEIO PLEXO BRAQUIAL SUPRA CLAVICULAR CONTINUO", "BLOQUEIO PLEXO BRAQUIAL SUPRA CLAVICULAR SIMPLES",
        "BLOQUEIO PLEXO CERVICAL + GERAL VENOSA", "GERAL ENDOVENOSA + INALATORIA COM REINALACAO",
        "GERAL ENDOVENOSA + INALATORIA SEM REINALACAO", "GERAL ENDOVENOSA PURA",
        "GERAL INALATORIA COM REINALACAO", "GERAL INALATORIA SEM REINALACAO", "GERAL VENOSA + PERIDURAL",
        "GERAL VENOSA + PLEXO BRAQUIAL", "LOCAL", "PERIDURAL CAUDAL CONTINUO", "PERIDURAL CAUDAL SIMPLES",
        "PERIDURAL CERVICAL CONTINUO", "PERIDURAL CERVICAL SIMPLES", "PERIDURAL LOMBAR CONTINUO",
        "PERIDURAL LOMBAR SIMPLES", "PERIDURAL TORAXICO CONTINUO", "PERIDURAL TORAXICO SIMPLES",
        "RAQUI ANESTESIA", "RAQUI ANESTESIA CONTINUA", "SEDACAO", "SEDACAO + ANESTESIA LOCAL",
        "SEDACAO + BLOQUEIO PERIDURAL"],

    # ---------------------------------------------------------------- cobrança
    "honorarios_medicos": ["PARTICULAR", "CONSULTÓRIO/CLÍNICA", "HOSPITAL", "MÉDICO CREDENCIADO"],
    "honorarios_anestesista": ["PARTICULAR", "CONSULTÓRIO", "HOSPITAL"],
    "procedimentos_concomitantes": ["Via hospital", "Via paciente", "Via operadora"],
    "opme_cobranca": ["OPERADORA", "PACIENTE", "HOSPITAL"],

    # ---------------------------------------------------------------- itens
    "atividade_medica": ["1 AUXILIAR", "2 AUXILIAR", "3 AUXILIAR", "OUTROS AUXILIARES", "CLINICO",
                         "PERFUNSIONISTA", "INSTRUMENTADOR", "CONSULTOR", "ANESTESISTA AUXILIAR",
                         "PEDIATRA NA SALA DE PARTO", "AUXILIAR SADT", "INTENSIVISTA", "ENFERMAGEM"],
    "hemocomponente": [
        "CONCENTRADO DE GRANULOCITOS (BOLSA)", "CONCENTRADO DE HEMACIAS (BOLSA)",
        "CONCENTRADO DE HEMACIAS LAVADAS (BOLSA)", "CONCENTRADO DE HEMACIAS RARAS CONGELADAS (UNID)",
        "CONCENTRADO DE PLAQUETAS (DUPLA CENTRIF) (BOLSA)", "CONCENTRADO DE PLAQUETAS POR AFERESE (BOLSA)",
        "CONCENTRADO DE PLAQUETAS RANDOMICAS (BOLSA)", "CRIOPRECIPITADO DE FATOR ANTI-HEMOFILICO (BOLSA)",
        "DELEUCOTIZACAO CONCENTRADO DE HEMACIAS (UNID)", "DELEUCOTIZACAO CONCENTRADO DE PLAQUETAS (UNID)",
        "IRRADIACAO DE COMPONENTES HEMOTERAPICOS (UNID)", "PLASMA FRESCO (BOLSA)", "SANGRIA TERAPEUTICA (ATO)",
        "SANGUE TOTAL (BOLSA)", "TRANSFUSAO (ATO MEDICO DE ACOMPANHAM.) (ATO)", "TRANSFUSAO (ATO MEDICO) (ATO)"],
}

# Horários do Neo: de 30 em 30 minutos; duração de 00:30 a 20:00.
OPCOES["hora"] = [f"{h:02d}:{m:02d}" for h in range(24) for m in (0, 30)]
OPCOES["duracao"] = [f"{(i * 30) // 60:02d}:{(i * 30) % 60:02d}" for i in range(1, 41)]

# O que o Neo exige (formulário dinâmico da Max Day + validações do wizard.js).
# chave do JSON → rótulo da tela. Condicionais ficam em `faltando()`.
OBRIGATORIOS = {
    "sexo": "Sexo",
    "telefone": "Telefone",
    "cpf": "CPF",
    "plano": "Plano",
    "tipo_atendimento": "Tipo de atendimento",
    "bloco": "Bloco",
    "reserva_leito": "Reserva de leito",
    "cid_01": "CID 01",
    "regime": "Regime",
    "carater": "Caráter",
}


def faltando(d):
    """Rótulos do que falta no pedido `d` (dict do JSON). Mesmas regras do Neo."""
    d = d or {}
    v = lambda k: str(d.get(k) or "").strip()
    procs = [p for p in (d.get("procedimentos") or []) if str(p.get("codigo") or "").strip()]
    # Pedido simplificado (como o do Neo): só o que a guia não nasce sem.
    if d.get("modo") == "simplificado":
        falta = [] if v("telefone") else ["Telefone"]
        if not v("cpf"):
            falta.append("CPF")
        if not v("tipo_atendimento"):
            falta.append("Tipo de atendimento")
        if not procs:
            falta.append("Procedimento")
        falta += [f"Lateralidade de {p.get('codigo')}" for p in procs if not str(p.get("lateralidade") or "").strip()]
        return falta
    falta = [rot for k, rot in OBRIGATORIOS.items() if not v(k)]
    if v("tem_sub_plano") == "1" and not v("sub_plano"):
        falta.append("Subplano")
    if v("medicacao_continua") == "Sim" and not v("medicamento"):
        falta.append("Medicamento em uso")
    if v("necessidades_especiais") == "Sim" and not v("necessidade_especial"):
        falta.append("Qual necessidade especial")
    if v("congelacao") == "Sim" and not v("laboratorio_congelacao"):
        falta.append("Laboratório de congelação")
    if v("origem_anestesia") == "EQUIPE" and not v("anestesista"):
        falta.append("Anestesista")
    if v("honorarios_medicos") in ("CONSULTÓRIO/CLÍNICA", "MÉDICO CREDENCIADO") and not v("codigo_referenciado"):
        falta.append("Código referenciado do médico")
    if v("honorarios_anestesista") == "CONSULTÓRIO" and not v("codigo_referenciado_anestesista"):
        falta.append("Código referenciado do anestesista")
    if not procs:
        falta.append("Procedimento")
    else:
        if not any(p.get("principal") for p in procs):
            falta.append("Procedimento principal")
        for p in procs:
            lado = str(p.get("lateralidade") or "").strip()
            if not lado:
                falta.append(f"Lateralidade de {p.get('codigo')}")
            elif lado not in ("Não se aplica", "NAO SE APLICA") and not str(p.get("regiao") or "").strip():
                falta.append(f"Região de {p.get('codigo')}")
    if v("possui_opme") == "Sim" and not (d.get("opme") or []):
        falta.append("OPME (marcou que possui)")
    if v("possui_caixa") == "Sim" and not (d.get("caixas") or []):
        falta.append("Caixa (marcou que possui)")
    return falta


DDL = """
CREATE TABLE IF NOT EXISTS solicitacao_pedido (
    SolicitacaoID   VARCHAR(20)  NOT NULL PRIMARY KEY,
    Sexo            VARCHAR(20)  NULL,
    PlanoCod        VARCHAR(20)  NULL,
    PlanoNome       VARCHAR(120) NULL,
    Bloco           VARCHAR(40)  NULL,
    Regime          VARCHAR(30)  NULL,
    Carater         VARCHAR(40)  NULL,
    ReservaLeito    VARCHAR(40)  NULL,
    CID             VARCHAR(10)  NULL,
    DataPrevista    DATE         NULL,
    HoraPrevista    VARCHAR(5)   NULL,
    Dados           LONGTEXT     NOT NULL,
    CriadoPor       INT          NULL,
    CriadoEm        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    AtualizadoEm    DATETIME     NULL ON UPDATE CURRENT_TIMESTAMP
) DEFAULT CHARSET=utf8mb4
"""

_tabela_ok = False


def garantir_tabela(cur):
    global _tabela_ok
    if not _tabela_ok:
        cur.execute(DDL)
        _tabela_ok = True


def gravar(cur, solicitacao_id, d, usuario_id=None):
    """Grava (ou regrava) o pedido completo da guia."""
    garantir_tabela(cur)
    s = lambda k, n: (str(d.get(k) or "").strip()[:n] or None)
    cur.execute("""
        INSERT INTO solicitacao_pedido
            (SolicitacaoID, Sexo, PlanoCod, PlanoNome, Bloco, Regime, Carater, ReservaLeito, CID,
             DataPrevista, HoraPrevista, Dados, CriadoPor)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE Sexo=VALUES(Sexo), PlanoCod=VALUES(PlanoCod), PlanoNome=VALUES(PlanoNome),
            Bloco=VALUES(Bloco), Regime=VALUES(Regime), Carater=VALUES(Carater),
            ReservaLeito=VALUES(ReservaLeito), CID=VALUES(CID), DataPrevista=VALUES(DataPrevista),
            HoraPrevista=VALUES(HoraPrevista), Dados=VALUES(Dados)
    """, (solicitacao_id, s("sexo", 20), s("plano", 20), s("plano_nome", 120), s("bloco", 40),
          s("regime", 30), s("carater", 40), s("reserva_leito", 40), s("cid_01", 10),
          s("data_prevista", 10), s("hora_prevista", 5), json.dumps(d, ensure_ascii=False), usuario_id))


def ler(cur, solicitacao_id):
    """O pedido completo da guia (dict) ou None."""
    try:
        garantir_tabela(cur)
        cur.execute("SELECT Dados FROM solicitacao_pedido WHERE SolicitacaoID = %s", (solicitacao_id,))
        r = cur.fetchone()
    except Exception as e:
        print(f"[PEDIDO] não lido ({solicitacao_id}): {e}")
        return None
    if not r:
        return None
    raw = r["Dados"] if isinstance(r, dict) else r[0]
    try:
        return json.loads(raw)
    except Exception:
        return None
