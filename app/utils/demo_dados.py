"""Dados FICTÍCIOS do modo demonstração (ver app/utils/demo.py).

Nada aqui veio de paciente, médico ou usuário real: nomes montados de listas
comuns, CPF com dígito verificador válido gerado a partir de uma semente fixa,
telefone na faixa (81) 9 0000-xxxx. A mesma semente gera sempre a mesma lista,
então o script de carga (scripts/demo/criar_base_demo.py) e as buscas da tela
falam dos mesmos pacientes.

Procedimentos e CIDs são de catálogo público (TUSS / CID-10), não de cadastro.
"""
import random
from datetime import date, timedelta

OFTALMO = "MAX DAY OFTALMO"
GERAL = "MAX DAY HOSPITAL"

_NOMES_F = ["ANA", "BEATRIZ", "CAMILA", "DANIELA", "ELIANE", "FERNANDA", "GABRIELA", "HELENA",
            "ISABELA", "JULIANA", "LARISSA", "MARIANA", "NATALIA", "PATRICIA", "RENATA",
            "SANDRA", "TATIANA", "VANESSA", "LUCIA", "MARLENE", "TEREZA", "ROSANGELA"]
_NOMES_M = ["ANTONIO", "BRUNO", "CARLOS", "DIEGO", "EDUARDO", "FABIO", "GUSTAVO", "HENRIQUE",
            "IGOR", "JOSE", "LUCAS", "MARCELO", "NELSON", "OTAVIO", "PAULO", "RAFAEL",
            "SERGIO", "THIAGO", "VALTER", "SEVERINO", "JOAO", "FRANCISCO"]
_SOBRENOMES = ["ALMEIDA", "BARBOSA", "CAVALCANTI", "DUARTE", "FERREIRA", "GOMES", "LIMA",
               "MACEDO", "NOGUEIRA", "OLIVEIRA", "PEREIRA", "QUEIROZ", "RIBEIRO", "SANTOS",
               "TAVARES", "VASCONCELOS", "ARAUJO", "BEZERRA", "CORREIA", "MONTEIRO",
               "PESSOA", "SIQUEIRA", "TORRES", "XAVIER"]
_RUAS = ["RUA DAS ACACIAS", "AVENIDA DOS COQUEIROS", "RUA DO SOL", "RUA DA AURORA DEMO",
         "TRAVESSA DAS FLORES", "RUA DOS GIRASSOIS", "AVENIDA BEIRA RIO DEMO"]
_BAIRROS = ["BOA VISTA", "CASA AMARELA", "MADALENA", "ESPINHEIRO", "GRAÇAS", "TORRE",
            "BOA VIAGEM", "AFLITOS"]


def _cpf(rnd):
    """CPF com dígitos verificadores válidos (o cadastro confere), de semente fixa."""
    base = [rnd.randint(0, 9) for _ in range(9)]
    for _ in range(2):
        peso = len(base) + 1
        soma = sum(d * (peso - i) for i, d in enumerate(base))
        dv = (soma * 10) % 11
        base.append(0 if dv == 10 else dv)
    return "".join(str(d) for d in base)


def _gerar_pacientes(qtd=90):
    rnd = random.Random(20261209)
    vistos, out = set(), []
    hoje = date(2026, 12, 1)
    while len(out) < qtd:
        sexo = rnd.choice("FM")
        primeiro = rnd.choice(_NOMES_F if sexo == "F" else _NOMES_M)
        nome = f"{primeiro} {rnd.choice(_SOBRENOMES)} {rnd.choice(_SOBRENOMES)}"
        if nome in vistos:
            continue
        vistos.add(nome)
        n = len(out) + 1
        # Catarata é doença de quem tem mais idade: a idade puxa para cima.
        idade = rnd.choice([rnd.randint(18, 50), rnd.randint(50, 88), rnd.randint(55, 85)])
        nasc = hoje - timedelta(days=idade * 365 + rnd.randint(0, 364))
        out.append({
            "PacienteID": str(900000 + n),
            "PacienteNome": nome,
            "PacienteCPF": _cpf(rnd),
            "Nascimento": nasc,
            "PacienteNascimento": nasc.strftime("%d/%m/%Y"),
            "PacienteTelefone": f"(81) 9 0000-{n:04d}",
            "Sexo": "Feminino" if sexo == "F" else "Masculino",
            "Mae": f"{rnd.choice(_NOMES_F)} {rnd.choice(_SOBRENOMES)} {rnd.choice(_SOBRENOMES)}",
            "Logradouro": rnd.choice(_RUAS),
            "Numero": str(rnd.randint(10, 990)),
            "Bairro": rnd.choice(_BAIRROS),
            "CEP": "50000-000",
            "Email": f"paciente{n:03d}@exemplo.com.br",
        })
    return out


PACIENTES = _gerar_pacientes()

# Médicos fictícios. Cod na faixa 9001+ para nunca coincidir com prestador do MV.
MEDICOS = [
    {"MedicoCod": 9001, "MedicoNome": "HELENA MARQUES DUARTE", "MedicoConselho": "CRM 90001/PE", "area": "oftalmo", "esp": "OFTALMOLOGIA"},
    {"MedicoCod": 9002, "MedicoNome": "RICARDO ALVES NOGUEIRA", "MedicoConselho": "CRM 90002/PE", "area": "oftalmo", "esp": "OFTALMOLOGIA"},
    {"MedicoCod": 9003, "MedicoNome": "CAROLINA BEZERRA TAVARES", "MedicoConselho": "CRM 90003/PE", "area": "oftalmo", "esp": "OFTALMOLOGIA"},
    {"MedicoCod": 9004, "MedicoNome": "FELIPE MONTEIRO ARAUJO", "MedicoConselho": "CRM 90004/PE", "area": "oftalmo", "esp": "OFTALMOLOGIA"},
    {"MedicoCod": 9005, "MedicoNome": "LUANA SIQUEIRA PESSOA", "MedicoConselho": "CRM 90005/PE", "area": "oftalmo", "esp": "OFTALMOLOGIA"},
    {"MedicoCod": 9006, "MedicoNome": "MARCOS VINICIUS TORRES", "MedicoConselho": "CRM 90006/PE", "area": "geral", "esp": "CIRURGIA GERAL"},
    {"MedicoCod": 9007, "MedicoNome": "PRISCILA CORREIA LIMA", "MedicoConselho": "CRM 90007/PE", "area": "geral", "esp": "GINECOLOGIA"},
    {"MedicoCod": 9008, "MedicoNome": "ROBERTO XAVIER GOMES", "MedicoConselho": "CRM 90008/PE", "area": "geral", "esp": "UROLOGIA"},
    {"MedicoCod": 9009, "MedicoNome": "SIMONE CAVALCANTI RIBEIRO", "MedicoConselho": "CRM 90009/PE", "area": "geral", "esp": "ORTOPEDIA"},
    {"MedicoCod": 9010, "MedicoNome": "TIAGO QUEIROZ MACEDO", "MedicoConselho": "CRM 90010/PE", "area": "geral", "esp": "GASTROENTEROLOGIA"},
]
ANESTESISTAS = ["ANDRE LUIZ FERREIRA", "BIANCA OLIVEIRA SANTOS", "CLAUDIO BARBOSA LIMA"]

# Procedimentos: TUSS (catálogo público). id = código, cir = código da cirurgia no "MV" da demo.
PROCEDIMENTOS = [
    # oftalmologia
    {"id": "30306027", "nome": "FACECTOMIA COM LENTE INTRA-OCULAR COM FACOEMULSIFICACAO", "area": "oftalmo", "cid": "H25.1", "min": 45, "valor": 4200.0},
    {"id": "30310040", "nome": "TRABECULECTOMIA", "area": "oftalmo", "cid": "H40.1", "min": 60, "valor": 3800.0},
    {"id": "30307074", "nome": "VITRECTOMIA POSTERIOR COM INFUSAO DE PERFLUOCARBONO", "area": "oftalmo", "cid": "H33.0", "min": 90, "valor": 7900.0},
    {"id": "30301262", "nome": "EXERESE DE PTERIGIO COM ENXERTO CONJUNTIVAL", "area": "oftalmo", "cid": "H11.0", "min": 40, "valor": 2100.0},
    {"id": "30312051", "nome": "INJECAO INTRAVITREA DE MEDICAMENTO ANTIANGIOGENICO", "area": "oftalmo", "cid": "H35.3", "min": 20, "valor": 1500.0},
    {"id": "30304040", "nome": "TRANSPLANTE DE CORNEA (CERATOPLASTIA PENETRANTE)", "area": "oftalmo", "cid": "H18.6", "min": 90, "valor": 6500.0},
    {"id": "30305012", "nome": "CORRECAO CIRURGICA DE ESTRABISMO (ATE 2 MUSCULOS)", "area": "oftalmo", "cid": "H50.0", "min": 60, "valor": 3200.0},
    {"id": "30303060", "nome": "BLEFAROPLASTIA SUPERIOR", "area": "oftalmo", "cid": "H02.8", "min": 60, "valor": 3500.0},
    {"id": "30304105", "nome": "IMPLANTE DE ANEL INTRAESTROMAL", "area": "oftalmo", "cid": "H18.6", "min": 40, "valor": 4800.0},
    {"id": "30307090", "nome": "RETINOPEXIA COM INTROFLEXAO ESCLERAL", "area": "oftalmo", "cid": "H33.0", "min": 90, "valor": 6100.0},
    # cirurgia geral
    {"id": "31005497", "nome": "COLECISTECTOMIA COM OU SEM COLANGIOGRAFIA POR VIDEOLAPAROSCOPIA", "area": "geral", "cid": "K80.2", "min": 90, "valor": 9800.0},
    {"id": "31009336", "nome": "HERNIOPLASTIA INGUINAL UNILATERAL", "area": "geral", "cid": "K40.9", "min": 75, "valor": 6200.0},
    {"id": "31102360", "nome": "RESSECCAO ENDOSCOPICA DE PROSTATA", "area": "geral", "cid": "N40", "min": 90, "valor": 11200.0},
    {"id": "30715016", "nome": "ARTROSCOPIA DE JOELHO COM MENISCECTOMIA", "area": "geral", "cid": "M23.2", "min": 90, "valor": 8700.0},
    {"id": "31303080", "nome": "HISTEROSCOPIA CIRURGICA COM RESSECCAO DE POLIPO", "area": "geral", "cid": "N84.0", "min": 45, "valor": 4300.0},
    {"id": "40201120", "nome": "COLONOSCOPIA COM POLIPECTOMIA", "area": "geral", "cid": "K63.5", "min": 40, "valor": 2600.0},
    {"id": "30101018", "nome": "EXERESE DE LESAO DE PELE COM SUTURA", "area": "geral", "cid": "D22.9", "min": 30, "valor": 1200.0},
    {"id": "30501369", "nome": "SEPTOPLASTIA", "area": "geral", "cid": "J34.2", "min": 60, "valor": 5400.0},
]
for _i, _p in enumerate(PROCEDIMENTOS, 1):
    _p["cir"] = 7000 + _i

CIDS = [
    ("H25.1", "CATARATA SENIL TIPO NUCLEAR"), ("H25.9", "CATARATA SENIL NAO ESPECIFICADA"),
    ("H40.1", "GLAUCOMA PRIMARIO DE ANGULO ABERTO"), ("H33.0", "DESCOLAMENTO DA RETINA COM DEFEITO RETINIANO"),
    ("H11.0", "PTERIGIO"), ("H35.3", "DEGENERACAO DA MACULA E DO POLO POSTERIOR"),
    ("H18.6", "CERATOCONE"), ("H50.0", "ESTRABISMO CONVERGENTE CONCOMITANTE"),
    ("H02.8", "OUTROS TRANSTORNOS ESPECIFICADOS DA PALPEBRA"), ("H52.0", "HIPERMETROPIA"),
    ("K80.2", "CALCULOSE DA VESICULA BILIAR SEM COLECISTITE"), ("K40.9", "HERNIA INGUINAL UNILATERAL"),
    ("N40", "HIPERPLASIA DA PROSTATA"), ("M23.2", "TRANSTORNO DO MENISCO DEVIDO A RUPTURA"),
    ("N84.0", "POLIPO DO CORPO DO UTERO"), ("K63.5", "POLIPO DO COLON"),
    ("D22.9", "NEVO MELANOCITICO NAO ESPECIFICADO"), ("J34.2", "DESVIO DO SEPTO NASAL"),
]

SALAS = [
    {"COD": 1, "NOME": "SALA 01 - OFTALMO", "CENTRO": 1, "CENTRO_NOME": "CENTRO CIRURGICO DEMO"},
    {"COD": 2, "NOME": "SALA 02 - OFTALMO", "CENTRO": 1, "CENTRO_NOME": "CENTRO CIRURGICO DEMO"},
    {"COD": 3, "NOME": "SALA 03 - GERAL", "CENTRO": 1, "CENTRO_NOME": "CENTRO CIRURGICO DEMO"},
    {"COD": 4, "NOME": "SALA 04 - GERAL", "CENTRO": 1, "CENTRO_NOME": "CENTRO CIRURGICO DEMO"},
]

# Usuários da demonstração: um por perfil, todos com a mesma senha (é vitrine).
SENHA_DEMO = "demo@2026"
USUARIOS = [
    # login, nome, PerfilID, perfil (rótulo), marcas
    ("demo.admin", "ADMINISTRADOR DEMO", 1, "Administrador", [OFTALMO, GERAL]),
    ("demo.gestor", "GESTORA DEMO", 2, "Gestor", [OFTALMO, GERAL]),
    ("demo.autorizador", "AUTORIZADOR DEMO", 9, "Autorizador de cirurgias", [OFTALMO, GERAL]),
    ("demo.orientador", "ORIENTADORA DEMO", 8, "Orientador", [OFTALMO]),
    ("demo.recepcao", "RECEPÇÃO DEMO", 10, "Recepcionista", [OFTALMO, GERAL]),
    ("demo.medico", "HELENA MARQUES DUARTE", 7, "Médico", [OFTALMO]),
    ("demo.secretaria", "SECRETÁRIA DEMO", 12, "Secretária de médico", [GERAL]),
    ("demo.enfermeiro", "ENFERMEIRO DEMO", 13, "Enfermeiro", [OFTALMO, GERAL]),
    ("demo.anestesista", "ANESTESISTA DEMO", 11, "Anestesista", [OFTALMO, GERAL]),
]
