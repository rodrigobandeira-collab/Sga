"""Tratamento quimio ocular — a camada que amarra as aplicações.

O QUE FALTAVA
-------------
A aplicação intravítrea já percorre o sistema inteiro hoje: entra como
solicitação de cirurgia (CD_CIRURGIA 1596 e afins), passa pela autorização do
convênio, vira aviso no MV e volta realizada. Nada disso precisa ser reescrito.

O que não existia era o TRATAMENTO: o médico indica seis aplicações, e o sistema
só enxergava as que alguém já pediu. A sexta não aparecia em lugar nenhum — não
como pendência, não como atraso, não como nada. Ela simplesmente não existia até
alguém lembrar dela.

Este módulo cria as duas peças que faltavam e nada mais:

    tratamento_ocular    paciente + olho + medicamento + quantas previstas
    aplicacao_ocular     a 1ª, a 2ª, a 3ª... cada uma apontando para a
                         solicitação QUANDO houver

É o SolicitacaoID nulo que responde à pergunta central. "Não solicitada" não é
um status: é a ausência de solicitação. Gravá-la como status criaria uma linha
de autorização para algo que ninguém pediu ao convênio, e ela apareceria nas
filas de quem autoriza.

O QUE ESTE MÓDULO NÃO FAZ
-------------------------
Não cria status (os 36 existentes cobrem o ciclo), não cria fluxo de autorização,
não fala com o MV por conta própria e não guarda cópia do que já está em
`solicitacoes`. Uma aplicação solicitada é lida pela solicitação dela.
"""
from collections import OrderedDict

from app.utils.esquema import uma_vez

# ---------------------------------------------------------------------------
# Situação da aplicação, derivada do status da solicitação
# ---------------------------------------------------------------------------
# Os números são de statusautorizacao. Agrupados por PERGUNTA que o painel
# responde, não por nome: "aguardando o convênio" é uma coisa só para quem olha,
# ainda que por dentro sejam recebida, documentação, análise, pendência.
NAO_SOLICITADA = "nao_solicitada"
# Pedida, mas ainda com a EQUIPE: documentação, cotação, fila. O convênio nem
# viu. Separar isto de "aguardando convênio" foi pedido porque a mistura mentia
# nos dois sentidos — a equipe achava que a guia estava com a operadora e parava
# de agir, e a gerência via "aguardando convênio" onde o convênio nada devia.
EM_TRIAGEM = "em_triagem"
# Com a OPERADORA de verdade: a guia saiu daqui e a resposta é dela.
AGUARDANDO = "aguardando"
AUTORIZADA = "autorizada"
AGENDADA = "agendada"
REALIZADA = "realizada"
NEGADA = "negada"
CANCELADA = "cancelada"

SITUACOES = OrderedDict([
    (NAO_SOLICITADA, "Não solicitada"),
    (EM_TRIAGEM, "Em triagem"),
    (AGUARDANDO, "Aguardando convênio"),
    (AUTORIZADA, "Autorizada"),
    (AGENDADA, "Agendada no MV"),
    (REALIZADA, "Realizada"),
    (NEGADA, "Negada"),
    (CANCELADA, "Cancelada"),
])

_POR_STATUS = {
    # --- com a EQUIPE ---------------------------------------------------
    1: EM_TRIAGEM,    # Solicitação Recebida
    3: EM_TRIAGEM,    # Consulta Realizada
    4: EM_TRIAGEM,    # Documentação
    5: EM_TRIAGEM,    # Pré Autorização
    23: EM_TRIAGEM,   # Aguardando Pagamento - Particular (espera é do paciente)
    25: EM_TRIAGEM,   # Aguardando Exames
    26: EM_TRIAGEM,   # Fila de Espera
    28: EM_TRIAGEM, 29: EM_TRIAGEM, 30: EM_TRIAGEM,   # cotação / OPME
    33: EM_TRIAGEM, 34: EM_TRIAGEM,                   # orçamentos
    38: EM_TRIAGEM,   # Na Fila de Transplante
    # --- com a OPERADORA ------------------------------------------------
    6: AGUARDANDO,    # Em Analise
    7: AGUARDANDO,    # Pendente    (pendência levantada pelo convênio)
    8: AGUARDANDO,    # Exigência   (exigência do convênio)
    13: AGUARDANDO,   # Revalidação
    22: AGUARDANDO,   # Aguardando Autorização - Unimed
    # 31 é "Na operadora (Max Day Oftalmo)": a guia ESTÁ com a operadora, e o
    # par dela (32, "Autorizado (Max Day Oftalmo)") confirma o sentido. Fica
    # aguardando convênio, não triagem.
    31: AGUARDANDO,
    39: AGUARDANDO,   # Autorizado - Falta Guia MedSênior (aprovado, guia ainda não liberada)
    9: AUTORIZADA,    # Autorizada
    10: AUTORIZADA,   # Autorizada Parcialmente
    12: AUTORIZADA,   # Liberada
    40: AUTORIZADA,   # Cirurgia Suspensa (autorizada, falta reagendar)
    19: AUTORIZADA,   # Revalidado
    21: AUTORIZADA,   # Pendencia Resolvida
    32: AUTORIZADA,   # Autorizado (Max Day Oftalmo)
    14: AGENDADA,     # Cirurgia Agendada
    20: AGENDADA,     # Cirurgia Confirmada
    15: REALIZADA,    # Cirurgia Realizada
    11: NEGADA,       # Negada
    16: CANCELADA,    # Cirurgia Cancelada
    17: CANCELADA,    # Não Realizará
    18: CANCELADA,    # Faltou
    24: CANCELADA,    # Desistência
    # 37 "Tratando por outro sistema": a equipe declarou que esta guia é a
    # duplicada e o pedido segue em outra. Contá-la como triagem fazia a sessão
    # parecer pendente ("próxima: 2ª em triagem") para sempre. A linha da
    # aplicação continua viva no banco — a guia pode voltar para Documentação.
    37: CANCELADA,
}


def situacao(status_id, tem_aviso_mv=False, tem_solicitacao=None):
    """Em que pé está a aplicação, do ponto de vista de quem acompanha.

    `tem_aviso_mv` vem de solicitacoes.CirurgiaISN: o aviso existir no centro
    cirúrgico é o que prova o agendamento. O status pode ainda não ter andado —
    quem marca a cirurgia é o MV, e o SGC descobre depois (mv_status_cirurgia).

    `tem_solicitacao` separa duas coisas que o status nulo confundia: nunca foi
    pedida, e foi pedida mas ainda não entrou no fluxo de autorização (a linha
    em `autorizacao` só nasce no primeiro movimento). Dizer "não solicitada"
    para a segunda mandaria alguém pedir de novo o que já foi pedido.
    """
    if status_id is None:
        # Pedida e ainda sem etapa: está com a equipe, que nem a moveu. Dizer
        # "aguardando convênio" aqui é o erro que se veio corrigir.
        return EM_TRIAGEM if tem_solicitacao else NAO_SOLICITADA
    # Status novo, que ninguém mapeou: cai em triagem, não em convênio. Dos dois
    # enganos possíveis, dizer "está com a equipe" faz alguém olhar; dizer "está
    # com a operadora" faz todo mundo esperar por quem não recebeu nada.
    achado = _POR_STATUS.get(int(status_id), EM_TRIAGEM)
    if tem_aviso_mv and achado in (AUTORIZADA, AGUARDANDO, EM_TRIAGEM):
        return AGENDADA
    return achado


# ---------------------------------------------------------------------------
# Catálogo: quais procedimentos do MV são quimio ocular
# ---------------------------------------------------------------------------
# CD_CIRURGIA do MV. Fica em tabela, e não no código, porque o hospital cria
# procedimento novo sem avisar ninguém — e um código que falte aqui faz o
# tratamento inteiro passar despercebido.
# ---------------------------------------------------------------------------
# O bloco de três
# ---------------------------------------------------------------------------
# Regra do hospital: toda solicitação de quimio ocular é um bloco de TRÊS
# sessões, venha ela do MV ou do cadastro manual. Terminadas as três, o paciente
# volta à consulta, refaz exames e o médico solicita de novo — e aí começa um
# CICLO novo, com outras três.
#
# Por isso o médico que pede uma já vê as outras duas como "a pedir": não é o
# sistema inventando aplicação, é o bloco sendo o que o hospital combinou.
#
# O ciclo é um TRATAMENTO novo, não um contador no mesmo: cada bloco tem a sua
# autorização, o seu convênio na data em que foi pedido e o seu histórico. Somar
# tudo num registro só misturaria dois pedidos que o convênio tratou separados.
#
# Três é só o PADRÃO. Quem cadastra informa quantas sessões o médico indicou e
# em qual delas o paciente está (1/3, 3/3...), e o total pode ser ajustado na
# tela do tratamento. O tamanho do bloco é o QtdPrevista de cada tratamento;
# esta constante só vale para o bloco que nasce sozinho, detectado de uma guia
# do MV, enquanto ninguém disse outra coisa.
SESSOES_POR_BLOCO = 3

PROCEDIMENTOS_PADRAO = [
    ("1596", "Tratamento ocular quimioterápico com anti-angiogênico", None),
    ("2165", "Infusão intravítrea de medicação anti-inflamatória", None),
    ("2188", "Implante intravítreo de polímero (liberação lenta)", "Ozurdex"),
]

# O mesmo procedimento chega com DOIS códigos: a guia do MV traz o da cirurgia
# (CD_CIRURGIA, 1596) e a Nova solicitação externa traz o de faturamento, que
# é o TUSS (CD_PRO_FAT, 30307147). Conhecendo só o primeiro, a quimio pedida
# pela tela ficava em Solicitações e nunca virava tratamento. Conferido no MV:
# DBAMV.CIRURGIA.CD_PRO_FAT de cada um.
TUSS_PADRAO = {"1596": "30307147", "2165": "30307139", "2188": "30312132"}

# utf8mb4_unicode_ci não é enfeite: é a colação de `solicitacoes`,
# `autorizacao` e `agendamentos`. Com a colação padrão do servidor
# (utf8mb4_general_ci), o JOIN por SolicitacaoID morre com "Illegal mix of
# collations" — as tabelas novas precisam falar a mesma língua das antigas.
DDL = [
    """
    CREATE TABLE IF NOT EXISTS quimio_procedimentos (
        ProcedimentoID   VARCHAR(20)  NOT NULL PRIMARY KEY,
        Rotulo           VARCHAR(160) NULL,
        MedicamentoPadrao VARCHAR(80) NULL,
        Ativo            TINYINT(1)   NOT NULL DEFAULT 1
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS tratamento_ocular (
        TratamentoID     INT(11)      NOT NULL AUTO_INCREMENT PRIMARY KEY,
        Codigo           VARCHAR(24)  NOT NULL,
        PacienteID       VARCHAR(20)  NOT NULL,
        PacienteNome     VARCHAR(150) NULL,
        Olho             VARCHAR(4)   NULL,
        Diagnostico      VARCHAR(120) NULL,
        Medicamento      VARCHAR(80)  NULL,
        ProcedimentoID   VARCHAR(20)  NULL,
        ProcedimentoNome VARCHAR(160) NULL,
        MedicoCod        INT(11)      NULL,
        MedicoNome       VARCHAR(150) NULL,
        ConvenioCod      INT(11)      NULL,
        ConvenioNome     VARCHAR(120) NULL,
        PacienteTelefone VARCHAR(40)  NULL,
        EmpresaCod       INT(11)      NULL,
        EmpresaNome      VARCHAR(120) NULL,
        Marca            VARCHAR(60)  NULL,
        QtdPrevista      INT(11)      NOT NULL DEFAULT 3,
        Ciclo            INT(11)      NOT NULL DEFAULT 1,
        DataInicio       DATE         NULL,
        Situacao         VARCHAR(16)  NOT NULL DEFAULT 'ativo',
        Origem           VARCHAR(16)  NOT NULL DEFAULT 'manual',
        Observacao       VARCHAR(500) NULL,
        CriadoEm         DATETIME     NOT NULL,
        CriadoPor        VARCHAR(100) NULL,
        CanceladoEm      DATETIME     NULL,
        CanceladoPor     VARCHAR(100) NULL,
        MotivoCancelamento VARCHAR(300) NULL,
        UNIQUE KEY uq_codigo (Codigo),
        KEY idx_paciente (PacienteID),
        KEY idx_situacao (Situacao)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS aplicacao_ocular (
        AplicacaoID      INT(11)      NOT NULL AUTO_INCREMENT PRIMARY KEY,
        TratamentoID     INT(11)      NOT NULL,
        Ordem            INT(11)      NOT NULL,
        SolicitacaoID    VARCHAR(20)  NULL,
        -- A aplicação é a LINHA de procedimento, não a solicitação: em
        -- `solicitacoes` a PK é SolicitacaoProcedID, e uma solicitação com três
        -- linhas do mesmo procedimento É um pedido de três aplicações. Era só
        -- o que faltava para o Cenário A existir sem tabela de ligação.
        SolicitacaoProcedID VARCHAR(20) NULL,
        DataPrevista     DATE         NULL,
        -- Sessão feita ANTES de o tratamento existir no sistema (o paciente
        -- chegou já na 2ª ou na 3ª). Não tem guia: conta como realizada.
        Baixada          TINYINT(1)   NOT NULL DEFAULT 0,
        DataRealizada    DATE         NULL,
        Cancelada        TINYINT(1)   NOT NULL DEFAULT 0,
        MotivoCancelamento VARCHAR(200) NULL,
        Observacao       VARCHAR(500) NULL,
        CriadoEm         DATETIME     NOT NULL,
        UNIQUE KEY uq_ordem (TratamentoID, Ordem),
        UNIQUE KEY uq_proc (SolicitacaoProcedID),
        KEY idx_solicitacao (SolicitacaoID),
        CONSTRAINT fk_aplicacao_tratamento FOREIGN KEY (TratamentoID)
            REFERENCES tratamento_ocular (TratamentoID) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    # O PEDIDO de quimio feito aqui (Novo tratamento, Pedir, sessão seguinte).
    # É o registro próprio do módulo, com numeração própria (Q00001), separado
    # da Nova solicitação externa (E00001). A linha em `solicitacoes` continua
    # existindo como espelho: é nela que etapa, autorização, anexos, comentários
    # e histórico se penduram, por chave estrangeira.
    """
    CREATE TABLE IF NOT EXISTS solicitacoes_quimio (
        SolicitacaoProcedID VARCHAR(10)  NOT NULL PRIMARY KEY,
        SolicitacaoID       VARCHAR(20)  NOT NULL,
        TratamentoID        INT(11)      NOT NULL,
        Ordem               INT(11)      NOT NULL,
        PacienteID          VARCHAR(20)  NOT NULL,
        PacienteNome        VARCHAR(150) NULL,
        ProcedimentoID      VARCHAR(20)  NULL,
        ProcedimentoNome    VARCHAR(255) NULL,
        Lateralidade        VARCHAR(30)  NULL,
        MedicoCod           INT(11)      NULL,
        MedicoNome          VARCHAR(150) NULL,
        ConvenioCod         INT(11)      NULL,
        ConvenioNome        VARCHAR(120) NULL,
        CriadoEm            DATETIME     NOT NULL,
        CriadoPor           VARCHAR(100) NULL,
        KEY idx_solicitacao (SolicitacaoID),
        KEY idx_tratamento (TratamentoID)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
]


def _primeiro(linha):
    """O primeiro valor da linha, venha ela como tupla ou como dicionário.

    As duas formas circulam no projeto — as telas usam cursor de dicionário e os
    scripts usam o comum —, e um COUNT(*) lido do jeito errado explode com
    KeyError longe daqui.
    """
    if linha is None:
        return None
    if isinstance(linha, dict):
        return next(iter(linha.values()))
    return linha[0]


# Colunas acrescentadas depois que a tabela já estava em produção. Mantenha em
# sintonia com o CREATE acima: quem instala do zero vem pelo CREATE, quem já
# tinha vem por aqui, e as duas têm de dar no mesmo desenho.
#
# Telefone, unidade e marca não são enfeite do cadastro: são o que a GUIA
# precisa. Um tratamento criado à mão não tem solicitação anterior de onde
# copiá-los, e sem eles a primeira guia nascia com Empresa, Marca e Telefone
# em "—" — foi o que aconteceu na E00003.
COLUNAS_TARDIAS = [
    ("Ciclo", "INT(11) NOT NULL DEFAULT 1"),
    ("PacienteTelefone", "VARCHAR(40) NULL"),
    ("EmpresaCod", "INT(11) NULL"),
    ("EmpresaNome", "VARCHAR(120) NULL"),
    ("Marca", "VARCHAR(60) NULL"),
    # Cancelar / juntar tratamento (duplicidades): o tratamento sai das telas
    # (Situacao 'cancelado' ou 'unificado') e fica o registro de quem e por quê.
    ("CanceladoEm", "DATETIME NULL"),
    ("CanceladoPor", "VARCHAR(100) NULL"),
    ("MotivoCancelamento", "VARCHAR(300) NULL"),
]

# O mesmo, para aplicacao_ocular: a baixa das sessões feitas antes do sistema.
COLUNAS_TARDIAS_APLICACAO = [
    ("Baixada", "TINYINT(1) NOT NULL DEFAULT 0"),
    ("DataRealizada", "DATE NULL"),
]


def garantir_esquema(cur):
    """Cria o que falta. Idempotente, e UMA vez por processo.

    Rodava a cada abertura da tela: três CREATE, cinco SHOW COLUMNS e um COUNT
    antes de a primeira linha útil ser lida. Ver app/utils/esquema.py.
    """
    if not uma_vez("quimio"):
        return
    for ddl in DDL:
        cur.execute(ddl)
    # Colunas que nasceram depois da tabela. Quem já tem o módulo no ar não
    # recria a tabela, então o CREATE acima não as traz — o ALTER entra aqui.
    for nome, tipo in COLUNAS_TARDIAS:
        cur.execute(f"SHOW COLUMNS FROM tratamento_ocular LIKE '{nome}'")
        if not cur.fetchone():
            cur.execute(f"ALTER TABLE tratamento_ocular ADD COLUMN {nome} {tipo}")
    for nome, tipo in COLUNAS_TARDIAS_APLICACAO:
        cur.execute(f"SHOW COLUMNS FROM aplicacao_ocular LIKE '{nome}'")
        if not cur.fetchone():
            cur.execute(f"ALTER TABLE aplicacao_ocular ADD COLUMN {nome} {tipo}")
    cur.execute("SHOW COLUMNS FROM quimio_procedimentos LIKE 'CodigoTUSS'")
    if not cur.fetchone():
        cur.execute("ALTER TABLE quimio_procedimentos ADD COLUMN CodigoTUSS VARCHAR(20) NULL")
        # Só na criação da coluna: depois disso quem manda é Configurações.
        for pid, tuss in TUSS_PADRAO.items():
            cur.execute("""UPDATE quimio_procedimentos SET CodigoTUSS = %s
                            WHERE ProcedimentoID = %s AND CodigoTUSS IS NULL""", (tuss, pid))
    cur.execute("SELECT COUNT(*) FROM quimio_procedimentos")
    if _primeiro(cur.fetchone()) == 0:
        for pid, rotulo, medicamento in PROCEDIMENTOS_PADRAO:
            cur.execute("""INSERT INTO quimio_procedimentos
                              (ProcedimentoID, CodigoTUSS, Rotulo, MedicamentoPadrao, Ativo)
                           VALUES (%s, %s, %s, %s, 1)""",
                        (pid, TUSS_PADRAO.get(pid), rotulo, medicamento))


def procedimentos(cur):
    """{ProcedimentoID: {rotulo, medicamento}} dos ativos."""
    cur.execute("""SELECT ProcedimentoID, Rotulo, MedicamentoPadrao
                     FROM quimio_procedimentos WHERE Ativo = 1""")
    saida = {}
    for r in cur.fetchall():
        v = list(r.values()) if isinstance(r, dict) else list(r)
        saida[str(v[0])] = {"rotulo": v[1], "medicamento": v[2]}
    return saida


def codigos_catalogo(cur):
    """{código: ProcedimentoID do catálogo} — o da cirurgia E o TUSS, ativos.

    É por aqui que se reconhece uma solicitação de quimio, venha ela com um
    código ou com o outro. O valor é sempre o código da cirurgia: é ele que o
    tratamento guarda e que o aviso no MV entende.
    """
    garantir_esquema(cur)
    cur.execute("""SELECT ProcedimentoID, CodigoTUSS FROM quimio_procedimentos
                    WHERE Ativo = 1""")
    mapa = {}
    for r in cur.fetchall():
        pid, tuss = list(r.values()) if isinstance(r, dict) else list(r)
        mapa[str(pid)] = str(pid)
        if tuss and str(tuss).strip():
            mapa[str(tuss).strip()] = str(pid)
    return mapa


def proximo_codigo(cur):
    """TRAT-AAAA-NNNNNN, sequencial por ano."""
    from datetime import date
    ano = date.today().year
    cur.execute("""SELECT Codigo FROM tratamento_ocular
                    WHERE Codigo LIKE %s ORDER BY Codigo DESC LIMIT 1""",
                (f"TRAT-{ano}-%",))
    codigo = _primeiro(cur.fetchone())
    seq = (int(str(codigo).split("-")[-1]) + 1) if codigo else 1
    return f"TRAT-{ano}-{seq:06d}"


# ---------------------------------------------------------------------------
# Detecção: tratamentos que nascem sozinhos, das solicitações que já chegam
# ---------------------------------------------------------------------------
# O tratamento pode ser cadastrado à mão (o médico indicou seis aplicações e
# ainda não pediu nenhuma) ou descoberto (a solicitação já chegou do MV). Os
# dois caminhos existem porque os dois acontecem: esperar o cadastro manual
# deixaria de fora quem já está em tratamento hoje, e só detectar nunca saberia
# quantas aplicações foram previstas.
#
# Detectar NÃO inventa quantidade prevista: um tratamento descoberto nasce com
# as aplicações que já existem, e alguém informa o total depois. Chutar "são
# três" encheria o painel de pendências que ninguém indicou.
SQL_CANDIDATAS = """
SELECT s.SolicitacaoProcedID, s.SolicitacaoID, MIN(s.PacienteID) AS PacienteID,
       MIN(s.PacienteNome) AS PacienteNome, MIN(s.ProcedimentoID) AS ProcedimentoID,
       MIN(s.ProcedimentoNome) AS ProcedimentoNome, MIN(s.Lateralidade) AS Lateralidade,
       MIN(s.MedicoCod) AS MedicoCod, MIN(s.MedicoNome) AS MedicoNome,
       MIN(s.ConvenioCod) AS ConvenioCod, MIN(s.ConvenioNome) AS ConvenioNome,
       MIN(s.DataSolicitacao) AS DataSolicitacao,
       MIN(s.IndicacaoClinica) AS IndicacaoClinica
  FROM solicitacoes s
 WHERE s.ProcedimentoID IN ({lista})
   -- Quimio ocular é do Oftalmo. As guias do Geral (MAX DAY HOSPITAL, inclusive as
   -- migradas do NEOH em 09/12/2026) seguem no Fluxo Geral: em 10/12 a detecção
   -- puxou 25 delas e o "pedir próximas" abriu 13 guias Q para elas.
   AND COALESCE(s.Marca, '') NOT IN ('MAX DAY HOSPITAL', 'NEOH STAND BY')
   AND NOT EXISTS (SELECT 1 FROM aplicacao_ocular a
                    WHERE a.SolicitacaoProcedID = s.SolicitacaoProcedID)
 -- Uma aplicação por LINHA de procedimento. O GROUP BY continua porque a
 -- mesma linha pode vir repetida da origem; o que não se agrupa é a solicitação
 -- com várias linhas, que são várias aplicações de verdade.
 GROUP BY s.SolicitacaoProcedID, s.SolicitacaoID
 ORDER BY MIN(s.PacienteID), MIN(s.DataSolicitacao), s.SolicitacaoProcedID
"""


def _olho(lateralidade):
    """OD ou OE a partir do que a solicitação trouxer. None quando não diz.

    "AMBOS"/"AO"/"BILATERAL" contam como NÃO DIZ, de propósito. O hospital
    trata um olho por tratamento: cada olho tem o seu bloco de três sessões, a
    sua autorização e a sua contagem. Devolver "AO" aqui criava um bloco só com
    os dois olhos dentro — o paciente aparecia como "1 de 3" quando eram dois
    tratamentos em paralelo, que foi o caso da JOSILDA.

    Sem olho, a guia fica marcada como pendente de lateralidade e alguém separa
    as linhas em "Separar por olho". É mais trabalho do que herdar um "AO", e é
    o trabalho certo: quem separa sabe qual linha é de qual olho, e o "AO" só
    adiava a pergunta até depois de a contagem já estar errada.
    """
    import re

    texto = (lateralidade or "").strip().upper()
    if not texto:
        return None
    # Ambos vem primeiro: "AMBOS OS OLHOS" não pode virar olho nenhum por
    # tropeçar numa palavra mais adiante.
    if re.search(r"\bAO\b|AMB|BILAT", texto):
        return None
    # "OD"/"OE" como palavra, não como pedaço: há texto do MV em que elas
    # aparecem dentro de outra palavra. O nome por extenso vale em qualquer
    # posição — "OLHO DIREITO" saía como "OLHO" antes desta linha, e "OLHO"
    # virava um bloco à parte, ao lado do bloco OD do mesmo paciente.
    od = bool(re.search(r"\bOD\b|DIREIT", texto))
    oe = bool(re.search(r"\bOE\b|ESQUERD", texto))
    # "OD/OE" numa linha só é a mesma coisa que "ambos", escrita de outro jeito.
    if od and not oe:
        return "OD"
    if oe and not od:
        return "OE"
    # Não deu para reconhecer: melhor "não diz" do que um olho inventado, que
    # abriria um bloco de três sessões com um nome que ninguém escolheu.
    return None


def _tem_vaga(bloco):
    """O bloco ainda cabe mais uma sessão? Pelo total DELE, não pelo padrão."""
    return (bloco["Vivas"] or 0) < int(bloco.get("QtdPrevista") or SESSOES_POR_BLOCO)


def _acomodar_previstas(cur, tratamento_id):
    """Sobe o total previsto até o número de sessões vivas. Nunca desce."""
    cur.execute("""UPDATE tratamento_ocular t
                      SET QtdPrevista = GREATEST(QtdPrevista, (
                          SELECT COUNT(*) FROM aplicacao_ocular a
                           WHERE a.TratamentoID = t.TratamentoID AND a.Cancelada = 0))
                    WHERE TratamentoID = %s""", (tratamento_id,))


def detectar(cur, usuario=None):
    """Liga ao tratamento as solicitações de quimio ainda soltas.

    Agrupa por paciente + olho + procedimento: é o que define um tratamento.
    Dois olhos são dois tratamentos, porque a indicação, a contagem e a
    autorização andam separadas para cada um.

    Devolve (tratamentos_criados, aplicacoes_ligadas).
    """
    from datetime import datetime

    catalogo = procedimentos(cur)
    codigos = codigos_catalogo(cur)
    if not codigos:
        return 0, 0
    marcas = ", ".join(["%s"] * len(codigos))
    cur.execute(SQL_CANDIDATAS.format(lista=marcas), list(codigos))
    # Chegou pelo TUSS: o tratamento fica com o código da cirurgia, o mesmo das
    # guias do MV — senão o mesmo paciente teria dois tratamentos, um por código.
    soltas = [dict(s, ProcedimentoID=codigos.get(str(s["ProcedimentoID"]),
                                                 s["ProcedimentoID"]))
              for s in cur.fetchall()]
    if not soltas:
        return 0, 0

    criados = ligadas = 0
    agora = datetime.now()
    for s in soltas:
        olho = _olho(s["Lateralidade"])
        # Sem olho informado o tratamento ainda existe: a solicitação é real e
        # precisa aparecer. Alguém corrige o olho na tela depois.
        # O bloco ABERTO deste paciente: o de ciclo mais alto que ainda tem vaga
        # nas três sessões. Cheio, a solicitação nova não vira a 4ª do mesmo
        # bloco — ela abre o ciclo seguinte, que é o que o hospital faz quando o
        # paciente volta à consulta depois da terceira.
        cur.execute("""SELECT t.TratamentoID, t.Ciclo, t.QtdPrevista,
                              (SELECT COUNT(*) FROM aplicacao_ocular a
                                WHERE a.TratamentoID = t.TratamentoID
                                  AND a.Cancelada = 0) AS Vivas
                         FROM tratamento_ocular t
                        WHERE (CASE WHEN %s <> '' THEN TRIM(LEADING '0' FROM t.PacienteID) = %s
                                    ELSE t.PacienteID IN ('', 'None') AND t.PacienteNome = %s END)
                          AND t.ProcedimentoID = %s
                          AND (t.Olho <=> %s) AND t.Situacao = 'ativo'
                        ORDER BY t.Ciclo DESC, t.TratamentoID DESC""",
                    # O MV manda o prontuário com zeros ('018967'), o cadastro
                    # manual sem ('18967'): comparar cru criava um segundo
                    # tratamento para o mesmo paciente e olho. Sem prontuário,
                    # casa pelo nome (e nunca com outro paciente sem prontuário).
                    (chave_paciente(s["PacienteID"]), chave_paciente(s["PacienteID"]), s["PacienteNome"],
                     str(s["ProcedimentoID"]), olho))
        blocos = cur.fetchall()
        aberto = next((b for b in blocos if _tem_vaga(b)), None)
        ciclo = (max((b["Ciclo"] or 1) for b in blocos) + 1) if blocos else 1

        if aberto:
            tratamento_id = aberto["TratamentoID"]
        else:
            codigo = proximo_codigo(cur)
            info = catalogo.get(str(s["ProcedimentoID"]), {})
            cur.execute("""INSERT INTO tratamento_ocular
                    (Codigo, PacienteID, PacienteNome, Olho, Diagnostico, Medicamento,
                     ProcedimentoID, ProcedimentoNome, MedicoCod, MedicoNome,
                     ConvenioCod, ConvenioNome, QtdPrevista, Ciclo, DataInicio,
                     Situacao, Origem, CriadoEm, CriadoPor)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, 'ativo', 'detectado', %s, %s)""",
                        (codigo, prontuario(s["PacienteID"]), s["PacienteNome"], olho,
                         # Diagnostico é um resumo (120): a indicação inteira
                         # fica na solicitação. Sem o corte, uma indicação longa
                         # do MV derrubava a tela da Quimio (erro 500).
                         ((s["IndicacaoClinica"] or "").strip()[:120] or None), info.get("medicamento"),
                         str(s["ProcedimentoID"]), s["ProcedimentoNome"],
                         s["MedicoCod"], s["MedicoNome"],
                         s["ConvenioCod"], s["ConvenioNome"],
                         # O padrão, até alguém informar o total indicado
                         # (e em qual sessão o paciente está) na tela.
                         SESSOES_POR_BLOCO, ciclo,
                         (s["DataSolicitacao"].date() if s["DataSolicitacao"] else None),
                         agora, usuario))
            tratamento_id = cur.lastrowid
            criados += 1

        cur.execute("""SELECT COALESCE(MAX(Ordem), 0) + 1 FROM aplicacao_ocular
                        WHERE TratamentoID = %s""", (tratamento_id,))
        ordem = _primeiro(cur.fetchone()) or 1
        cur.execute("""INSERT INTO aplicacao_ocular
                          (TratamentoID, Ordem, SolicitacaoID, SolicitacaoProcedID,
                           CriadoEm)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (tratamento_id, ordem, s["SolicitacaoID"],
                     s["SolicitacaoProcedID"], agora))
        ligadas += 1
        # O previsto é o que foi informado. O GREATEST fica como rede: se entrar
        # uma sessão a mais no mesmo bloco (dado antigo, correção manual), o
        # painel não passa a dizer "4 de 3" nem a contar falta negativa.
        _acomodar_previstas(cur, tratamento_id)
    return criados, ligadas


# ---------------------------------------------------------------------------
# Leitura para as telas
# ---------------------------------------------------------------------------
# A situação de cada aplicação NÃO é guardada: é lida da solicitação, toda vez.
# Guardar seria manter duas verdades sobre a mesma coisa — e a que este módulo
# copiasse ficaria velha no instante em que alguém movesse a etapa na tela de
# autorização, que é onde o trabalho realmente acontece.
SQL_APLICACOES = """
SELECT ap.AplicacaoID, ap.TratamentoID, ap.Ordem, ap.SolicitacaoID,
       ap.SolicitacaoProcedID,
       ap.DataPrevista, ap.Cancelada, ap.MotivoCancelamento, ap.Observacao,
       ap.Baixada, ap.DataRealizada,
       s.DataSolicitacao, s.CirurgiaISN, s.Atendimento, s.DataCirurgia,
       s.CIR_HoraIni, s.ConvenioNome, s.MedicoNome,
       a.StatusID, a.DataRegistro AS StatusEm, a.Comentario,
       st.StatusNome,
       ag.DataAgendamento, ag.StatusAgendamento
  FROM aplicacao_ocular ap
  -- Pela linha de procedimento: juntar por SolicitacaoID traria todas as
  -- linhas da solicitação e repetiria a aplicação na tela.
  LEFT JOIN solicitacoes s  ON s.SolicitacaoProcedID = ap.SolicitacaoProcedID
  -- Pela ÚLTIMA linha de cada uma, não por todas: `autorizacao` e
  -- `agendamentos` têm mais de uma linha para a mesma solicitação neste banco,
  -- e o join direto multiplicava a aplicação na tela ("1ª" aparecendo duas
  -- vezes). O que vale é o estado corrente.
  LEFT JOIN autorizacao  a  ON a.AutorizacaoID = (
            SELECT MAX(a2.AutorizacaoID) FROM autorizacao a2
             WHERE a2.SolicitacaoID = ap.SolicitacaoID)
  LEFT JOIN statusautorizacao st ON st.StatusID = a.StatusID
  LEFT JOIN agendamentos ag ON ag.AgendamentoID = (
            SELECT MAX(g2.AgendamentoID) FROM agendamentos g2
             WHERE g2.SolicitacaoID = ap.SolicitacaoID
               AND g2.NovoAgendamentoID IS NULL)
 WHERE ap.TratamentoID IN ({lista})
 ORDER BY ap.TratamentoID, ap.Ordem
"""


def aplicacoes(cur, tratamento_ids):
    """As aplicações dos tratamentos, cada uma com a situação já derivada."""
    if not tratamento_ids:
        return {}
    marcas = ", ".join(["%s"] * len(tratamento_ids))
    cur.execute(SQL_APLICACOES.format(lista=marcas), list(tratamento_ids))
    por_tratamento = {}
    for r in cur.fetchall():
        r = dict(r)
        if r["Cancelada"]:
            r["Situacao"] = CANCELADA
        elif r["Baixada"]:
            # Feita antes do sistema: não tem guia nem etapa, só aconteceu.
            r["Situacao"] = REALIZADA
        else:
            r["Situacao"] = situacao(r["StatusID"], bool(r["CirurgiaISN"]),
                                     tem_solicitacao=bool(r["SolicitacaoID"]))
        r["SituacaoNome"] = SITUACOES[r["Situacao"]]
        if r["Baixada"] and not r["Cancelada"]:
            r["SituacaoNome"] = "Realizada antes do sistema"
        # A data que interessa a quem olha: a da cirurgia quando já marcada,
        # senão a do agendamento interno, senão a prevista pelo tratamento.
        r["Quando"] = (r["DataRealizada"] or r["DataCirurgia"] or r["DataAgendamento"]
                       or r["DataPrevista"])
        por_tratamento.setdefault(r["TratamentoID"], []).append(r)
    # Número que a TELA mostra: só as vivas contam (1ª, 2ª…). A cancelada não
    # ocupa lugar no bloco — com ela contando, uma 1ª pedida e uma cancelada
    # deixavam as que faltam como "4ª" e "5ª" num bloco de três.
    # OrdemBanco guarda o valor gravado; a cancelada leva Ordem 0.
    for lista in por_tratamento.values():
        lista.sort(key=lambda x: (x["Ordem"], x.get("AplicacaoID") or 0))
        n = 0
        for r in lista:
            r["OrdemBanco"] = r["Ordem"]
            if r["Cancelada"]:
                r["Ordem"] = 0
            else:
                n += 1
                r["Ordem"] = n
    return por_tratamento


def resumir(tratamento, itens):
    """Os números de um tratamento e qual é a próxima aplicação.

    As NÃO SOLICITADAS entram na conta mesmo sem linha em aplicacao_ocular: o
    tratamento prevê seis, existem quatro pedidas, então faltam duas — e é isso
    que precisa aparecer em vermelho. Uma aplicação prevista não some porque
    ninguém a pediu ainda (é a regra 1).
    """
    contagem = {chave: 0 for chave in SITUACOES}
    for i in itens:
        contagem[i["Situacao"]] += 1

    vivas = [i for i in itens if not i["Cancelada"]]
    previstas = max(int(tratamento["QtdPrevista"] or 0), len(vivas))
    contagem[NAO_SOLICITADA] += max(0, previstas - len(vivas))

    # A próxima é a primeira que ainda não aconteceu, na ordem do tratamento.
    pendentes = [i for i in vivas
                 if i["Situacao"] in (AGENDADA, AUTORIZADA, AGUARDANDO, EM_TRIAGEM)]
    proxima = None
    for i in sorted(pendentes, key=lambda x: x["Ordem"]):
        if i["Situacao"] == AGENDADA and i["Quando"]:
            proxima = i
            break
        proxima = proxima or i

    return {
        "previstas": previstas,
        "realizadas": contagem[REALIZADA],
        "contagem": contagem,
        "proxima": proxima,
        "faltam_solicitar": contagem[NAO_SOLICITADA],
        # O que a linha da tabela responde de relance.
        "progresso": f"{contagem[REALIZADA]}/{previstas}",
    }


# ---------------------------------------------------------------------------
# Medicamento: o MV sabe, mas em dois lugares e em momentos diferentes
# ---------------------------------------------------------------------------
# O procedimento (CD_CIRURGIA 1596) não diz qual anti-angiogênico é — Eylia e
# Lucentis entram pelo mesmo código. Quem diz é:
#
#   PROD_ATEND    o que foi REALMENTE consumido no atendimento. É a verdade,
#                 mas só existe depois da aplicação.
#   orçamento     o que se pretende usar (PRO_FAT "TRATAMENTO ANTIANGIOGENICO
#                 COM EYLIA"). Existe antes, e é o que vale enquanto não houve
#                 aplicação.
#
# Então: consumo quando houver, senão orçamento. Guardar a intenção como se
# fosse consumo faria o tratamento dizer "Eylia" para quem acabou recebendo
# outra coisa; por isso o consumo sobrescreve o orçamento quando aparece.
#
# Nada disso é obrigatório: o campo continua editável na tela, porque o MV pode
# simplesmente não ter o dado ainda.
SQL_MEDICAMENTO_MV = """
SELECT CD_ATENDIMENTO, DS, ORIGEM FROM (
    SELECT pa.CD_ATENDIMENTO, p.DS_PRODUTO AS DS, 'consumo' AS ORIGEM,
           -- PROD_ATEND não tem chave própria; a ordem é pelo que foi mais
           -- consumido, que é o medicamento da aplicação e não um insumo solto.
           ROW_NUMBER() OVER (PARTITION BY pa.CD_ATENDIMENTO
                              ORDER BY NVL(pa.QT_CONSUMIDA, 0) DESC, p.DS_PRODUTO) RN
      FROM DBAMV.PROD_ATEND pa
      JOIN DBAMV.PRODUTO p ON p.CD_PRODUTO = pa.CD_PRODUTO
     WHERE pa.CD_ATENDIMENTO IN ({lista})
       AND (UPPER(p.DS_PRODUTO) LIKE '%EYLIA%' OR UPPER(p.DS_PRODUTO) LIKE '%LUCENTIS%'
         OR UPPER(p.DS_PRODUTO) LIKE '%AFLIBERC%' OR UPPER(p.DS_PRODUTO) LIKE '%RANIBIZ%'
         OR UPPER(p.DS_PRODUTO) LIKE '%OZURDEX%'  OR UPPER(p.DS_PRODUTO) LIKE '%BEVACIZ%')
) WHERE RN = 1
"""

# Rótulo curto, para caber na tabela e ser o mesmo em todas as telas.
_MARCAS = [
    ("EYLIA 8", "Eylia 8mg"), ("EYLIA 2", "Eylia 2mg"), ("EYLIA", "Eylia"),
    ("AFLIBERC", "Aflibercepte"), ("LUCENTIS", "Lucentis"),
    ("RANIBIZ", "Ranibizumabe"), ("OZURDEX", "Ozurdex"), ("BEVACIZ", "Bevacizumabe"),
]


def rotulo_medicamento(texto):
    """'EYLIA 2MG - 40 MG/ML SOL. INJ...' -> 'Eylia 2mg'. None quando não bate."""
    alvo = (texto or "").upper()
    for marca, rotulo in _MARCAS:
        if marca in alvo:
            return rotulo
    return None


def medicamento_do_mv(atendimentos):
    """{atendimento: rótulo} do que o MV registrou. Silencioso quando falha.

    O medicamento é informação a mais: se o MV não responder, o tratamento
    continua aparecendo — só sem essa coluna preenchida.
    """
    numeros = [int(a) for a in atendimentos if a]
    if not numeros:
        return {}
    try:
        from conexao_mv import fetch_all
    except Exception:
        return {}
    achados = {}
    for n in range(0, len(numeros), 500):
        bloco = numeros[n:n + 500]
        binds = {f"a{i}": v for i, v in enumerate(bloco)}
        lista = ", ".join(f":{k}" for k in binds)
        try:
            linhas = fetch_all(SQL_MEDICAMENTO_MV.format(lista=lista), binds)
        except Exception as e:
            print(f"[QUIMIO] medicamento do MV indisponível: {str(e).splitlines()[0]}")
            return achados
        for r in linhas:
            rotulo = rotulo_medicamento(r["DS"])
            if rotulo:
                achados[int(r["CD_ATENDIMENTO"])] = rotulo
    return achados


def atualizar_medicamentos(cur):
    """Preenche o medicamento dos tratamentos que ainda não o têm.

    Só escreve onde está vazio: o campo é editável, e quem corrigiu à mão sabe
    mais que a dedução — sobrescrever apagaria a correção a cada abertura.
    """
    cur.execute("""SELECT t.TratamentoID, MIN(s.Atendimento) AS Atendimento
                     FROM tratamento_ocular t
                     JOIN aplicacao_ocular ap ON ap.TratamentoID = t.TratamentoID
                     JOIN solicitacoes s ON s.SolicitacaoProcedID = ap.SolicitacaoProcedID
                    WHERE (t.Medicamento IS NULL OR t.Medicamento = '')
                      AND s.Atendimento IS NOT NULL
                    GROUP BY t.TratamentoID""")
    pendentes = cur.fetchall()
    if not pendentes:
        return 0
    por_atendimento = medicamento_do_mv([p["Atendimento"] for p in pendentes])
    gravados = 0
    for p in pendentes:
        rotulo = por_atendimento.get(int(p["Atendimento"]))
        if not rotulo:
            continue
        cur.execute("""UPDATE tratamento_ocular SET Medicamento = %s
                        WHERE TratamentoID = %s
                          AND (Medicamento IS NULL OR Medicamento = '')""",
                    (rotulo, p["TratamentoID"]))
        gravados += cur.rowcount
    return gravados


# ---------------------------------------------------------------------------
# Etapa inicial: toda injeção entra em Solicitação Recebida
# ---------------------------------------------------------------------------
# Sem isto a aplicação existia sem etapa nenhuma: aparecia como "aguardando" no
# resumo e em aba nenhuma, porque as abas são por StatusID e ela não tinha um.
# Quem pede a injeção precisa vê-la na primeira etapa no mesmo instante, como
# qualquer outra solicitação.
STATUS_INICIAL = 1   # Solicitação Recebida


def garantir_etapa_inicial(cur, solicitacao_ids=None):
    """Põe em Solicitação Recebida o que ainda não entrou no fluxo.

    Grava nas DUAS tabelas, como o resto do sistema faz: o histórico alimenta a
    linha do tempo e `autorizacao` é o estado que as telas leem. Gravar só numa
    deixa a solicitação com uma etapa no histórico e outra na tela — sintoma de
    bugs antigos neste fluxo (ver app/utils/retorno_agenda.py).
    """
    from datetime import datetime

    filtro, params = "", []
    if solicitacao_ids:
        filtro = " AND ap.SolicitacaoID IN ({})".format(
            ", ".join(["%s"] * len(solicitacao_ids)))
        params = list(solicitacao_ids)

    cur.execute(f"""
        SELECT DISTINCT ap.SolicitacaoID
          FROM aplicacao_ocular ap
          JOIN tratamento_ocular t ON t.TratamentoID = ap.TratamentoID
         WHERE ap.SolicitacaoID IS NOT NULL
           AND ap.Cancelada = 0
           AND NOT EXISTS (SELECT 1 FROM autorizacao a
                            WHERE a.SolicitacaoID = ap.SolicitacaoID){filtro}
    """, params)
    pendentes = [_primeiro(r) for r in cur.fetchall()]
    if not pendentes:
        return 0

    agora = datetime.now()
    for sid in pendentes:
        cur.execute("""SELECT COALESCE(MAX(Posicao), 0) + 1 FROM autorizacaostatushistorico
                        WHERE SolicitacaoID = %s""", (sid,))
        posicao = _primeiro(cur.fetchone()) or 1
        cur.execute("""INSERT INTO autorizacaostatushistorico
                          (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (sid, STATUS_INICIAL, "Entrada automática — tratamento quimio ocular.",
                     agora, posicao))
        historico_id = cur.lastrowid
        cur.execute("""INSERT INTO autorizacao
                          (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (sid, historico_id, STATUS_INICIAL, agora,
                     "Entrada automática — tratamento quimio ocular."))
    return len(pendentes)


# ---------------------------------------------------------------------------
# Fora da tela de Solicitações
# ---------------------------------------------------------------------------
# A injeção intravítrea tem menu próprio, com o tratamento inteiro à vista. Na
# tela geral de Solicitações ela só fazia volume: cada aplicação aparecia como
# mais um card, sem dizer que são a 2ª e a 3ª do mesmo paciente — e quem trabalha
# ali não age sobre elas.
#
# Sai de UM lugar só, o catálogo `quimio_procedimentos`, para a exclusão e o
# módulo falarem da mesma lista: acrescentar um procedimento novo ao catálogo o
# tira da tela geral e o traz para o módulo no mesmo gesto.
def filtro_fora_das_solicitacoes(cur, alias="s"):
    """(fragmento SQL, params) que exclui os procedimentos de quimio.

    Devolve ("", []) quando não há catálogo — sem lista, nada a esconder, e a
    tela continua exatamente como era.
    """
    try:
        codigos = list(codigos_catalogo(cur))
    except Exception as e:
        print(f"[QUIMIO] catálogo indisponível, nada excluído: {e}")
        return "", []
    if not codigos:
        return "", []
    marcas = ", ".join(["%s"] * len(codigos))
    # IS NULL entra de propósito: solicitação sem procedimento não é quimio e
    # não pode sumir por causa de um NOT IN, que é nulo para NULL.
    return (f" AND ({alias}.ProcedimentoID IS NULL "
            f"OR {alias}.ProcedimentoID NOT IN ({marcas}))"), codigos


# ---------------------------------------------------------------------------
# As abas do módulo, configuráveis
# ---------------------------------------------------------------------------
# A tela `quimio` entra em status_etapas_tela como qualquer outra: quem ajusta
# Configurações › Etapas por tela ajusta as abas daqui.
#
# A semente NÃO é a da Autorização: aquela começa em Pré Autorização (5) e não
# tem Solicitação Recebida (1), porque a cirurgia entra ali já documentada. A
# injeção entra na primeira etapa — é onde o pedido novo aparece —, então a
# etapa 1 vem na frente. Sem ela, a aplicação recém-criada não caía em aba
# nenhuma e sumia da tela.
TELA = "quimio"
ETAPAS_PADRAO = [1, 4, 5, 6, 7, 8, 9, 10, 12, 13, 19, 11, 14, 20, 15, 16, 17, 24]   # 17 e 24: destinos da Cancelada (30/11/2026); 13 e 19: revalidação (04/12/2026)


# Marca de que a semente já foi plantada. Sem ela, "não tem etapa nenhuma" era
# lido como "ainda não semeei", e a tela voltava com as 14 etapas toda vez que
# alguém as removia em Configurações — o sistema desfazendo a decisão da pessoa
# a cada abertura, sem dizer nada. Semear é evento único, não estado.
CHAVE_SEMEADA = "quimio_etapas_semeadas"


def _ja_semeou(cur):
    try:
        cur.execute("""SELECT Valor FROM configuracoes_tempo
                        WHERE Chave = %s AND StatusID = 0""", (CHAVE_SEMEADA,))
        return bool(_primeiro(cur.fetchone()))
    except Exception:
        # Sem a tabela de configuração não dá para saber; não semear é o lado
        # seguro (no máximo a tela nasce sem abas, e alguém as configura).
        return True


def garantir_etapas_da_tela(cur):
    """Semeia as abas UMA vez. Removeu depois? Fica removido."""
    if _ja_semeou(cur):
        return 0
    dados = [(TELA, sid, i + 1) for i, sid in enumerate(ETAPAS_PADRAO)]
    cur.executemany("""INSERT IGNORE INTO status_etapas_tela (Tela, StatusID, Ordem)
                       VALUES (%s, %s, %s)""", dados)
    cur.execute("""INSERT INTO configuracoes_tempo (Chave, StatusID, Valor, AtualizadoEm,
                                                    AtualizadoPor)
                   VALUES (%s, 0, 1, NOW(), 'sistema')
                   ON DUPLICATE KEY UPDATE Valor = 1""", (CHAVE_SEMEADA,))
    return len(dados)


def etapas_da_tela(cur):
    """As abas, na ordem configurada. Cai na semente se a tabela não existir."""
    try:
        garantir_etapas_da_tela(cur)
        cur.execute("""SELECT s.StatusID, s.StatusNome
                         FROM status_etapas_tela e
                         JOIN statusautorizacao s ON s.StatusID = e.StatusID
                        WHERE e.Tela = %s ORDER BY e.Ordem""", (TELA,))
        # Lista vazia é resposta legítima: quem tirou as abas em Configurações
        # quis a tela sem elas. Só a FALHA da consulta cai na lista padrão.
        return cur.fetchall()
    except Exception as e:
        print(f"[QUIMIO] etapas da tela indisponíveis: {e}")
    marcas = ", ".join(["%s"] * len(ETAPAS_PADRAO))
    cur.execute(f"""SELECT StatusID, StatusNome FROM statusautorizacao
                     WHERE StatusID IN ({marcas})
                     ORDER BY FIELD(StatusID, {marcas})""",
                ETAPAS_PADRAO + ETAPAS_PADRAO)
    return cur.fetchall()


# ---------------------------------------------------------------------------
# Pedir as próximas aplicações
# ---------------------------------------------------------------------------
# Até aqui o fluxo era de mão única: a solicitação nascia no MV e o SGA
# detectava. A tela apontava "3 não solicitadas" em vermelho e não havia como
# agir — quem via o alerta tinha de ir ao MV, pedir lá, e esperar a detecção.
#
# Pedir daqui cria a solicitação pelo MESMO caminho da "solicitação externa" que
# já existe (app/routes/solicitacao.py, inserir_solicitacao_externa): IDs
# E00001/P00001, entrada em Solicitação Recebida, histórico e `autorizacao`
# criados juntos. Nada de formato novo — quem já sabe ler uma solicitação externa
# sabe ler estas.
#
# O que NÃO acontece aqui: nada é gravado no MV. A solicitação existe no SGA e
# percorre a autorização; o aviso de cirurgia continua sendo criado no passo de
# agendamento, como em qualquer cirurgia. Criar pedido no PEP a partir daqui
# seria escrever no prontuário por um caminho que ninguém combinou.
def _proximo_id_externo(cur):
    """Próximo par (SolicitacaoID, base de SolicitacaoProcedID), no formato E/P.

    Com FOR UPDATE, como a inserção externa faz: dois pedidos simultâneos sem
    isso pegariam o mesmo número e um deles perderia a solicitação.
    """
    cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED))
                     FROM solicitacoes WHERE SolicitacaoID REGEXP '^E[0-9]+$'
                    FOR UPDATE""")
    seq = (_primeiro(cur.fetchone()) or 0) + 1
    cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoProcedID, 2) AS UNSIGNED))
                     FROM solicitacoes WHERE SolicitacaoProcedID REGEXP '^P[0-9]+$'
                    FOR UPDATE""")
    proc = _primeiro(cur.fetchone()) or 0
    return f"E{seq:05d}", proc


def _proximo_id_quimio(cur):
    """Próximo par (SolicitacaoID, base de SolicitacaoProcedID), no formato Q/QP.

    Sequência própria da quimio: a E/P é da Nova solicitação externa. FOR
    UPDATE pelo mesmo motivo de lá — dois pedidos ao mesmo tempo.
    """
    cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED))
                     FROM solicitacoes WHERE SolicitacaoID REGEXP '^Q[0-9]+$'
                    FOR UPDATE""")
    seq = (_primeiro(cur.fetchone()) or 0) + 1
    cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoProcedID, 3) AS UNSIGNED))
                     FROM solicitacoes WHERE SolicitacaoProcedID REGEXP '^QP[0-9]+$'
                    FOR UPDATE""")
    proc = _primeiro(cur.fetchone()) or 0
    return f"Q{seq:05d}", proc


# Onde a aplicação acontece. Não é escolha de quem cadastra: a quimio ocular é
# feita no hospital, e todas as guias que vieram do MV dizem a mesma coisa
# (empresa 1 · MAX DAY HOSPITAL · marca MAX DAY OFTALMO). Por isso o formulário
# não pergunta — perguntar convidaria ao erro de digitar outra unidade.
UNIDADE_PADRAO = (1, "MAX DAY HOSPITAL", "MAX DAY OFTALMO")


def unidade_padrao(cur):
    """(EmpresaCod, EmpresaNome, Marca) para uma guia de quimio nova.

    Tira do que as guias de quimio REAIS usam, e não de um valor fixo: se o
    hospital mudar de unidade ou de marca, as guias que chegam do MV mudam
    primeiro e este padrão as acompanha sozinho. A constante só responde
    enquanto não houver nenhuma — no primeiro dia do módulo, por exemplo.
    """
    try:
        cur.execute("""SELECT s.EmpresaCod, s.EmpresaNome, s.Marca, COUNT(*) AS n
                         FROM solicitacoes s
                         JOIN aplicacao_ocular a
                           ON a.SolicitacaoProcedID = s.SolicitacaoProcedID
                        WHERE s.EmpresaCod IS NOT NULL AND s.Marca IS NOT NULL
                        GROUP BY s.EmpresaCod, s.EmpresaNome, s.Marca
                        ORDER BY n DESC LIMIT 1""")
        r = cur.fetchone()
        if r:
            v = list(r.values()) if isinstance(r, dict) else list(r)
            return v[0], v[1], v[2]
    except Exception as e:
        print(f"[QUIMIO] unidade padrão não lida ({e}); usando a constante.")
    return UNIDADE_PADRAO


def pedir(cur, tratamento, quantidade, usuario=None, guia=None):
    """Cria a solicitação das próximas `quantidade` aplicações não pedidas.

    UMA solicitação POR APLICAÇÃO: o card de autorização é a guia, e cada
    sessão precisa do seu card para andar no fluxo por conta própria. Com N
    linhas numa guia só, a 2ª e a 3ª viravam um card "2×" e se moviam juntas
    (foi o caso da MARIA DE LOURDES, E00002).

    `guia` põe a aplicação numa guia JÁ criada, em vez de abrir outra: é o
    caso dos dois olhos tratados na mesma sessão (ver pedir_proximas). Só com
    quantidade 1.

    Devolve (criadas, erro) — criadas = [{"ordem", "solicitacao_id"}].
    """
    from datetime import datetime

    if guia and quantidade != 1:
        return [], "Guia existente só recebe uma aplicação por vez."
    if quantidade < 1:
        return [], "Informe quantas aplicações pedir."

    cur.execute("""SELECT COALESCE(MAX(Ordem), 0) FROM aplicacao_ocular
                    WHERE TratamentoID = %s""", (tratamento["TratamentoID"],))
    ultima = _primeiro(cur.fetchone()) or 0
    cur.execute("""SELECT COUNT(*) FROM aplicacao_ocular
                    WHERE TratamentoID = %s AND Cancelada = 0""",
                (tratamento["TratamentoID"],))
    vivas = _primeiro(cur.fetchone()) or 0
    faltam = max(0, int(tratamento["QtdPrevista"] or 0) - vivas)
    if not faltam:
        return [], "Todas as aplicações previstas já foram solicitadas."
    if quantidade > faltam:
        return [], (f"Faltam {faltam} aplicação(ões) a pedir; "
                    f"não dá para pedir {quantidade}.")
    if not tratamento.get("ProcedimentoID"):
        return [], ("Este tratamento não tem procedimento do MV. "
                    "Informe o procedimento antes de pedir.")

    # A guia nova copia a ANTERIOR do mesmo tratamento: atendimento, observação
    # e a indicação clínica inteira moram na solicitação, e o tratamento só
    # guarda um resumo (a indicação sairia cortada em 120 caracteres — foi o
    # que aconteceu na E00003).
    #
    # Quando não há anterior — tratamento cadastrado à mão, primeira guia — o
    # que a copiar deixaria vazio vem do próprio tratamento, que agora guarda
    # telefone, unidade e marca. E o que nem ali existe vem do padrão da casa.
    base = _solicitacao_base(cur, tratamento)
    emp_cod, emp_nome, marca = unidade_padrao(cur)

    agora = datetime.now()
    criadas = []
    for k in range(quantidade):
        ordem = ultima + k + 1
        # Número novo a cada volta: a guia anterior já está inserida nesta
        # transação, então o MAX a enxerga.
        solicitacao_id, base_proc = _proximo_id_quimio(cur)
        solicitacao_id = guia or solicitacao_id
        proc_id = f"QP{base_proc + 1:05d}"
        cur.execute("""
            INSERT INTO solicitacoes
                (SolicitacaoID, SolicitacaoProcedID, DataSolicitacao, PacienteID,
                 PacienteNome, PacienteTelefone, ProcedimentoID, ProcedimentoNome,
                 Lateralidade, MedicoCod, MedicoNome, ConvenioCod, ConvenioNome,
                 EmpresaCod, EmpresaNome, Marca, Atendimento, Origem,
                 ObservacaoSolicitacao, IndicacaoClinica)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, 'QUIMIO', %s, %s)
        """, (solicitacao_id, proc_id, agora, tratamento["PacienteID"],
              tratamento["PacienteNome"],
              base.get("PacienteTelefone") or tratamento.get("PacienteTelefone"),
              str(tratamento["ProcedimentoID"]),
              base.get("ProcedimentoNome") or tratamento["ProcedimentoNome"],
              tratamento.get("Olho") or base.get("Lateralidade"),
              tratamento.get("MedicoCod") or base.get("MedicoCod"),
              tratamento.get("MedicoNome") or base.get("MedicoNome"),
              tratamento.get("ConvenioCod") or base.get("ConvenioCod"),
              tratamento.get("ConvenioNome") or base.get("ConvenioNome"),
              base.get("EmpresaCod") or tratamento.get("EmpresaCod") or emp_cod,
              base.get("EmpresaNome") or tratamento.get("EmpresaNome") or emp_nome,
              base.get("Marca") or tratamento.get("Marca") or marca,
              base.get("Atendimento"), base.get("ObservacaoSolicitacao"),
              base.get("IndicacaoClinica") or tratamento.get("Diagnostico")))
        cur.execute("""INSERT INTO aplicacao_ocular
                          (TratamentoID, Ordem, SolicitacaoID, SolicitacaoProcedID,
                           CriadoEm)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (tratamento["TratamentoID"], ordem, solicitacao_id, proc_id, agora))
        registrar_pedido(cur, proc_id, usuario)
        criadas.append({"ordem": ordem, "solicitacao_id": solicitacao_id,
                        "procedimento_id": proc_id})

    # Os documentos seguem o paciente, não a guia: quem já anexou o pedido
    # médico e a OCT no bloco anterior não precisa anexar de novo (era o item
    # "reaproveitar documentos" do desenho original).
    guias = [c["solicitacao_id"] for c in criadas]
    # Guia que já existia já recebeu os anexos quando nasceu.
    if base.get("SolicitacaoID") and not guia:
        for sid in guias:
            copiar_anexos(cur, base["SolicitacaoID"], sid)

    # A etapa inicial pelo mesmo caminho do resto do módulo: uma função só
    # decidindo onde a injeção entra, para não haver duas respostas.
    garantir_etapa_inicial(cur, guias)
    # CID (o da aplicação anterior do tratamento), CRM e TUSS da guia nova.
    from app.utils import cid_tuss
    for sid in guias:
        cid_tuss.completar(cur, sid)
    return criadas, None


# ---------------------------------------------------------------------------
# A sessão seguinte nasce quando a anterior chega em Cirurgia Agendada
# ---------------------------------------------------------------------------
# Esperar alguém lembrar de clicar "Pedir ao convênio" deixava a 2ª sessão
# parada até o dia da 1ª. Agendada uma (etapa Cirurgia Agendada), a próxima do bloco já entra em
# Solicitação Recebida — uma por vez, para não pedir ao convênio o bloco
# inteiro de uma vez só.
#
# Os dois olhos tratados na mesma sessão (uma guia do MV com uma linha OD e
# outra OE, que viram dois tratamentos) seguem juntos: a sessão seguinte é UMA
# guia com uma linha por olho, e não uma guia por olho — duas guias pareciam a
# 2ª e a 3ª sessão (foi o caso da JOSILDA, E00004 e E00005).
#
# A seguinte só é lançada quando a anterior chega em CIRURGIA AGENDADA (pedido
# do hospital em 04/12/2026; antes bastava estar autorizada). Vale também o que
# já passou dela — Confirmada e Realizada —, para a sessão que andou rápido
# demais não ficar sem a seguinte. É a ETAPA que decide, não o aviso no MV.
ETAPAS_LIBERAM_SEGUINTE = (14, 20, 15)   # Cirurgia Agendada, Confirmada, Realizada


def pedir_proximas(cur, solicitacao_ids=None, usuario=None):
    """Pede a sessão seguinte de cada tratamento cuja última sessão chegou em Cirurgia Agendada.

    Tratamentos que dividem a guia agendada ganham a seguinte numa guia só.
    Só pede se a seguinte ainda não existir (nenhuma aplicação viva de ordem
    maior) e se o bloco ainda tiver sessão prevista a pedir. Sem
    `solicitacao_ids`, varre todos os tratamentos ativos — é o que pega a
    autorização que chegou por outro caminho (sincronização, outra tela).
    Cursor de dicionário, como `pedir`.

    Devolve [{"codigo", "ordem", "solicitacao_id", "procedimento_id"}].
    """
    from collections import defaultdict

    filtro, params = "", []
    if solicitacao_ids:
        filtro = " AND ap.SolicitacaoID IN ({})".format(
            ", ".join(["%s"] * len(solicitacao_ids)))
        params = list(solicitacao_ids)

    cur.execute(f"""
        SELECT ap.SolicitacaoID, ap.TratamentoID, a.StatusID, s.CirurgiaISN
          FROM aplicacao_ocular ap
          JOIN tratamento_ocular t ON t.TratamentoID = ap.TratamentoID
          JOIN autorizacao a ON a.SolicitacaoID = ap.SolicitacaoID
          LEFT JOIN solicitacoes s ON s.SolicitacaoProcedID = ap.SolicitacaoProcedID
         WHERE ap.Cancelada = 0
           AND t.Situacao = 'ativo'
           AND NOT EXISTS (SELECT 1 FROM aplicacao_ocular x
                            WHERE x.TratamentoID = ap.TratamentoID
                              AND x.Cancelada = 0 AND x.Ordem > ap.Ordem){filtro}
    """, params)
    por_guia, vistos = defaultdict(list), set()
    for r in cur.fetchall():
        if (r["StatusID"] in ETAPAS_LIBERAM_SEGUINTE
                and r["TratamentoID"] not in vistos):
            vistos.add(r["TratamentoID"])
            por_guia[r["SolicitacaoID"]].append(r["TratamentoID"])

    criadas = []
    for tids in por_guia.values():
        nova = None
        for tid in sorted(tids):
            cur.execute("SELECT * FROM tratamento_ocular WHERE TratamentoID = %s", (tid,))
            linha = cur.fetchone()
            # Erro aqui é "nada a pedir" (bloco completo, sem procedimento): segue.
            novas, erro = pedir(cur, linha, 1, usuario=usuario, guia=nova)
            if erro:
                continue
            nova = novas[0]["solicitacao_id"]
            criadas += [dict(c, codigo=linha["Codigo"]) for c in novas]
    return criadas


def pedir_proximas_apos_etapa(conn, cur, solicitacao_id, usuario_id=None, usuario=None):
    """pedir_proximas para quem acabou de mudar a etapa de uma guia.

    Roda DEPOIS do commit da mudança de etapa e nunca a derruba: a sessão
    seguinte não pedida agora é pedida pela varredura da tela de Quimio.
    """
    try:
        criadas = pedir_proximas(cur, [solicitacao_id], usuario=usuario)
        if not criadas:
            conn.rollback()
            return []
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"[QUIMIO] sessão seguinte não pedida para {solicitacao_id}: {e}")
        return []
    try:
        from app.routes.auditoria import registrar_auditoria
        for c in criadas:
            registrar_auditoria(
                usuario_id=usuario_id, modulo="QuimioOcular", acao="PEDIDO_AUTOMATICO",
                descricao=(f"{c['codigo']}: {solicitacao_id} em Cirurgia Agendada — "
                           f"{c['ordem']}ª sessão pedida ({c['solicitacao_id']})."),
                solicitacao_id=c["solicitacao_id"],
                campos={"Codigo": c["codigo"], "Autorizada": solicitacao_id,
                        "Ordem": c["ordem"]})
    except Exception as e:
        print(f"[QUIMIO] falha ao auditar pedido automático: {e}")
    return criadas


def sincronizar_da_guia(cur, solicitacao_id, convenio_cod, convenio_nome, telefone=None):
    """Leva ao tratamento o convênio (e o telefone) editados na guia.

    O tratamento guarda a sua cópia — é de onde a tela do tratamento lê e de
    onde a próxima sessão herda. Editar só a guia deixava o tratamento com o
    convênio antigo, ou vazio (LUCIA MARIA, TRAT-2026-000009), e a sessão
    seguinte nascia de novo sem ele.
    """
    if convenio_cod is None:
        return 0
    cur.execute("""UPDATE tratamento_ocular t
                      JOIN aplicacao_ocular ap ON ap.TratamentoID = t.TratamentoID
                      SET t.ConvenioCod = %s, t.ConvenioNome = %s,
                          t.PacienteTelefone = COALESCE(NULLIF(%s, ''), t.PacienteTelefone)
                    WHERE ap.SolicitacaoID = %s""",
                (convenio_cod, convenio_nome, (telefone or "").strip(), solicitacao_id))
    return cur.rowcount


def registrar_pedido(cur, proc_id, usuario=None):
    """Grava em solicitacoes_quimio o pedido da linha `proc_id` (já inserida)."""
    cur.execute("""
        INSERT INTO solicitacoes_quimio
            (SolicitacaoProcedID, SolicitacaoID, TratamentoID, Ordem, PacienteID,
             PacienteNome, ProcedimentoID, ProcedimentoNome, Lateralidade,
             MedicoCod, MedicoNome, ConvenioCod, ConvenioNome, CriadoEm, CriadoPor)
        SELECT s.SolicitacaoProcedID, s.SolicitacaoID, ap.TratamentoID, ap.Ordem,
               s.PacienteID, s.PacienteNome, s.ProcedimentoID, s.ProcedimentoNome,
               s.Lateralidade, s.MedicoCod, s.MedicoNome, s.ConvenioCod,
               s.ConvenioNome, COALESCE(ap.CriadoEm, s.DataSolicitacao), %s
          FROM solicitacoes s
          JOIN aplicacao_ocular ap ON ap.SolicitacaoProcedID = s.SolicitacaoProcedID
         WHERE s.SolicitacaoProcedID = %s
        ON DUPLICATE KEY UPDATE SolicitacaoID = VALUES(SolicitacaoID),
                                TratamentoID = VALUES(TratamentoID),
                                Ordem = VALUES(Ordem)
    """, ((usuario or "")[:100] or None, proc_id))


def _solicitacao_base(cur, tratamento):
    """A solicitação mais recente deste tratamento, para copiar os dados dela.

    Prefere a do mesmo olho — num paciente com OD e OE, a do outro olho traria
    a lateralidade errada em campos que a herdam.
    """
    cur.execute("""SELECT s.* FROM aplicacao_ocular ap
                     JOIN solicitacoes s ON s.SolicitacaoProcedID = ap.SolicitacaoProcedID
                    WHERE ap.TratamentoID = %s
                    ORDER BY (s.Lateralidade <=> %s) DESC, s.DataSolicitacao DESC,
                             s.SolicitacaoProcedID DESC
                    LIMIT 1""",
                (tratamento["TratamentoID"], tratamento.get("Olho")))
    return dict(cur.fetchone() or {})


def normalizar_blocos(cur):
    """Garante que nenhum bloco preveja MENOS sessões do que já tem. Idempotente.

    Antes forçava todo bloco a três. Agora o total é o que o usuário informou
    (2, 3, 6...), e forçar três desfaria a escolha dele a cada abertura da tela.
    Só corrige o que é contradição: previstas abaixo das sessões que existem.
    """
    cur.execute("""UPDATE tratamento_ocular t
                      SET QtdPrevista = (
                          SELECT COUNT(*) FROM aplicacao_ocular a
                           WHERE a.TratamentoID = t.TratamentoID AND a.Cancelada = 0)
                    WHERE QtdPrevista < (
                          SELECT COUNT(*) FROM aplicacao_ocular a
                           WHERE a.TratamentoID = t.TratamentoID AND a.Cancelada = 0)""")
    return cur.rowcount


# ---------------------------------------------------------------------------
# Separar por olho
# ---------------------------------------------------------------------------
# Uma guia do MV pode trazer duas linhas do mesmo procedimento que são, na
# verdade, um olho cada — e o MV manda as duas com lateralidade vazia. Sem olho,
# as duas caem no mesmo bloco e o paciente aparece como "2 de 3" quando são dois
# tratamentos de 3 correndo em paralelo.
#
# A correção é na LINHA, não na guia. Tentei antes mover a linha para uma guia
# nova e o banco recusou: agendamentos.SolicitacaoID é chave estrangeira de
# solicitacoes.SolicitacaoID, e guia com agendamento não deixa a linha sair.
# Contornar exigiria desligar checagem de chave em produção.
#
# E há razão melhor que a técnica: a guia é o que o CONVÊNIO tem. A operadora
# autorizou UM número com duas linhas; inventar um segundo número aqui faria a
# tela divergir da conversa com o convênio. Duas guias de verdade nascem no MV.
#
# Então: a lateralidade vai para cada linha (coluna que o sincronizador deixa em
# paz de propósito) e a APLICAÇÃO muda de bloco — bloco é tabela nossa, sem
# chave estrangeira no caminho. A guia continua uma; os blocos ficam dois.
def separar_por_olho(cur, solicitacao_id, lados, usuario=None):
    """Grava o olho de cada linha e põe a aplicação no bloco daquele olho.

    `lados`: {SolicitacaoProcedID: "OD"|"OE"}.
    Devolve (blocos, erro); blocos = [{olho, codigo, ciclo, pedidas, previstas}].

    Aceita todas as linhas com o MESMO olho: corrigir a lateralidade já vale por
    si, porque é dela que a detecção tira o bloco das PRÓXIMAS solicitações.
    """
    from datetime import datetime

    # Só OD e OE. O "AO" (ambos) foi tirado a pedido do hospital: quando os dois
    # olhos são tratados, são DUAS aplicações — uma linha de procedimento cada,
    # cada uma no seu bloco de três. "AO" numa linha só esconderia um tratamento
    # inteiro dentro do outro, que é o problema da JOSILDA por outro caminho.
    validos = {"OD", "OE"}
    lados = {str(k): (v or "").strip().upper() for k, v in (lados or {}).items()}
    if not lados:
        return [], "Informe o olho de cada linha."
    fora = [v for v in lados.values() if v not in validos]
    if fora:
        return [], "Olho inválido: use OD ou OE."

    cur.execute("""SELECT SolicitacaoProcedID, PacienteID, PacienteNome, ProcedimentoID,
                          ProcedimentoNome, MedicoCod, MedicoNome, ConvenioCod,
                          ConvenioNome, DataSolicitacao, IndicacaoClinica
                     FROM solicitacoes WHERE SolicitacaoID = %s
                     ORDER BY SolicitacaoProcedID""", (solicitacao_id,))
    linhas = {r["SolicitacaoProcedID"]: r for r in cur.fetchall()}
    if not linhas:
        return [], "Solicitação não encontrada."
    alheias = [k for k in lados if k not in linhas]
    if alheias:
        return [], f"Estas linhas não são desta guia: {', '.join(alheias)}."
    faltando = [k for k in linhas if k not in lados]
    if faltando:
        return [], "Informe o olho de todas as linhas da guia."

    agora = datetime.now()
    destino_do_olho = {}
    origens = set()
    blocos = []

    for proc_id in sorted(linhas):
        olho = lados[proc_id]
        linha = linhas[proc_id]
        cur.execute("""UPDATE solicitacoes SET Lateralidade = %s
                        WHERE SolicitacaoProcedID = %s""", (olho, proc_id))

        cur.execute("""SELECT AplicacaoID, TratamentoID FROM aplicacao_ocular
                        WHERE SolicitacaoProcedID = %s""", (proc_id,))
        aplicacao = cur.fetchone()
        if not aplicacao:
            continue          # linha sem tratamento: só a lateralidade valia
        origens.add(aplicacao["TratamentoID"])

        if olho not in destino_do_olho:
            # O primeiro olho fica no bloco onde a aplicação já está — mexer no
            # que não precisa é risco à toa, e o código do tratamento não muda
            # para quem já o conhecia. Os outros ganham bloco próprio.
            if not destino_do_olho:
                cur.execute("""UPDATE tratamento_ocular SET Olho = %s
                                WHERE TratamentoID = %s""",
                            (olho, aplicacao["TratamentoID"]))
                destino_do_olho[olho] = aplicacao["TratamentoID"]
            else:
                destino_do_olho[olho] = _bloco_do_olho(cur, linha, olho, agora, usuario)

        destino = destino_do_olho[olho]
        if destino != aplicacao["TratamentoID"]:
            cur.execute("""SELECT COALESCE(MAX(Ordem), 0) + 1 FROM aplicacao_ocular
                            WHERE TratamentoID = %s""", (destino,))
            ordem = _primeiro(cur.fetchone()) or 1
            cur.execute("""UPDATE aplicacao_ocular SET TratamentoID = %s, Ordem = %s
                            WHERE AplicacaoID = %s""",
                        (destino, ordem, aplicacao["AplicacaoID"]))

    # Bloco que ficou sem nenhuma aplicação some: um bloco vazio apareceria como
    # "0 de 3 · 3 por pedir", um alarme de trabalho que ninguém indicou.
    cur.execute("""DELETE FROM tratamento_ocular
                    WHERE TratamentoID NOT IN (SELECT DISTINCT TratamentoID
                                                 FROM aplicacao_ocular)
                      AND Origem = 'detectado'""")
    renumerar_sessoes(cur, {a for a in origens} | set(destino_do_olho.values()))

    for olho, tratamento_id in destino_do_olho.items():
        cur.execute("""SELECT t.Codigo, t.Ciclo, t.QtdPrevista,
                              (SELECT COUNT(*) FROM aplicacao_ocular a
                                WHERE a.TratamentoID = t.TratamentoID
                                  AND a.Cancelada = 0) AS Pedidas
                         FROM tratamento_ocular t WHERE t.TratamentoID = %s""",
                    (tratamento_id,))
        b = cur.fetchone()
        if b:
            blocos.append({"olho": olho, "codigo": b["Codigo"], "ciclo": b["Ciclo"],
                           "pedidas": b["Pedidas"], "previstas": b["QtdPrevista"]})
    return blocos, None


def renumerar_sessoes(cur, tratamento_ids):
    """1ª, 2ª, 3ª sem buraco em cada bloco, na ordem em que já estavam.

    Tirar uma aplicação do bloco (foi para o outro olho) deixava a sequência
    1ª, 3ª — e a tela dizia "3ª aplicação" de uma guia que é a 2ª.
    Duas passadas por causa da chave única (TratamentoID, Ordem).
    """
    for tid in {t for t in (tratamento_ids or []) if t}:
        cur.execute("""SELECT AplicacaoID FROM aplicacao_ocular
                        WHERE TratamentoID = %s ORDER BY Ordem, AplicacaoID""", (tid,))
        ids = [_primeiro(r) for r in cur.fetchall()]
        cur.execute("UPDATE aplicacao_ocular SET Ordem = Ordem + 1000 WHERE TratamentoID = %s", (tid,))
        for n, aid in enumerate(ids, start=1):
            cur.execute("UPDATE aplicacao_ocular SET Ordem = %s WHERE AplicacaoID = %s", (n, aid))


# ---------------------------------------------------------------------------
# Sessões feitas antes do sistema
# ---------------------------------------------------------------------------
# Há paciente que entrou no SGA já na 2ª ou na 3ª sessão: as anteriores foram
# feitas antes de o módulo existir e não têm guia aqui. Sem a baixa, a guia que
# chegou do MV aparecia como "1ª de 3" e o painel cobrava duas sessões a pedir
# que o paciente já tinha feito.
#
# A baixa é uma linha em aplicacao_ocular SEM solicitação e com Baixada = 1:
# conta como realizada e ocupa o seu lugar na numeração, mas não entra em fluxo
# de autorização nenhum — não há o que autorizar no que já aconteceu.
def _sincronizar_ordem_espelho(cur, tratamento_id):
    """Leva a numeração de aplicacao_ocular para o espelho solicitacoes_quimio."""
    cur.execute("""UPDATE solicitacoes_quimio q
                      JOIN aplicacao_ocular ap ON ap.SolicitacaoProcedID = q.SolicitacaoProcedID
                      SET q.Ordem = ap.Ordem
                    WHERE ap.TratamentoID = %s""", (tratamento_id,))


def baixar_anteriores(cur, tratamento, quantidade, datas=None, usuario=None):
    """Lança `quantidade` sessões como realizadas antes do sistema.

    Elas entram ANTES de todas as que já existem (são as primeiras do bloco): a
    guia que veio do MV como "1ª" passa a ser a 3ª, se duas foram baixadas.
    `datas` é opcional, uma por sessão, na ordem (None onde não se sabe).

    Não faz commit. Devolve (quantidade_baixada, erro).
    """
    from datetime import datetime

    tid = tratamento["TratamentoID"]
    if quantidade < 1:
        return 0, "Informe quantas sessões já foram feitas."
    cur.execute("""SELECT COUNT(*) FROM aplicacao_ocular
                    WHERE TratamentoID = %s AND Cancelada = 0""", (tid,))
    vivas = _primeiro(cur.fetchone()) or 0
    previstas = int(tratamento["QtdPrevista"] or 0)
    if vivas + quantidade > previstas:
        cabe = max(0, previstas - vivas)
        return 0, (f"O tratamento prevê {previstas} sessões e já tem {vivas}. "
                   + (f"Cabem mais {cabe}. " if cabe else "")
                   + "Aumente o total de sessões antes de dar baixa em mais.")

    # Abre espaço no começo: todas andam `quantidade` casas. Duas passadas por
    # causa da chave única (TratamentoID, Ordem).
    cur.execute("UPDATE aplicacao_ocular SET Ordem = Ordem + 1000 WHERE TratamentoID = %s",
                (tid,))
    cur.execute("""UPDATE aplicacao_ocular SET Ordem = Ordem - 1000 + %s
                    WHERE TratamentoID = %s""", (quantidade, tid))

    datas = list(datas or [])
    agora = datetime.now()
    obs = f"Realizada antes do sistema — baixa por {usuario}" if usuario else \
        "Realizada antes do sistema"
    for n in range(1, quantidade + 1):
        data = datas[n - 1] if n - 1 < len(datas) else None
        cur.execute("""INSERT INTO aplicacao_ocular
                          (TratamentoID, Ordem, Baixada, DataRealizada, Observacao, CriadoEm)
                       VALUES (%s, %s, 1, %s, %s, %s)""",
                    (tid, n, data or None, obs[:500], agora))
    _sincronizar_ordem_espelho(cur, tid)
    return quantidade, None


# Etapa em que a guia de uma sessão marcada como "feita antes" vai parar: sai
# das abas de trabalho, com o motivo no histórico. Não é "Realizada" porque a
# sessão não aconteceu POR esta guia — dizer isso mentiria para o faturamento.
STATUS_FEITA_ANTES = 17   # Não Realizará
COMENTARIO_FEITA_ANTES = "Sessão já realizada antes do sistema — guia retirada do fluxo."


def _reordenar_baixadas_primeiro(cur, tratamento_id):
    """Baixadas na frente (são as primeiras do bloco), o resto na ordem que tinha."""
    cur.execute("""SELECT AplicacaoID FROM aplicacao_ocular WHERE TratamentoID = %s
                    ORDER BY Baixada DESC, Ordem, AplicacaoID""", (tratamento_id,))
    ids = [_primeiro(r) for r in cur.fetchall()]
    cur.execute("UPDATE aplicacao_ocular SET Ordem = Ordem + 1000 WHERE TratamentoID = %s",
                (tratamento_id,))
    for n, aid in enumerate(ids, start=1):
        cur.execute("UPDATE aplicacao_ocular SET Ordem = %s WHERE AplicacaoID = %s", (n, aid))
    _sincronizar_ordem_espelho(cur, tratamento_id)


def marcar_feita_antes(cur, aplicacao_id, data=None, usuario=None):
    """Uma sessão que JÁ TEM guia no sistema, mas foi feita antes dele.

    É o paciente cadastrado como 1/3 que, na verdade, estava na 3ª: o sistema
    abriu guias para a 1ª e a 2ª que ninguém vai pedir ao convênio. A aplicação
    vira baixada (conta como realizada) e a guia sai do fluxo em "Não
    Realizará", com o motivo no histórico. A ligação com a guia fica — sem ela
    a detecção acharia a guia solta e criaria a aplicação de novo.

    Não faz commit. Devolve (TratamentoID, erro).
    """
    from app.utils.retorno_agenda import _mover

    cur.execute("SELECT * FROM aplicacao_ocular WHERE AplicacaoID = %s", (aplicacao_id,))
    ap = cur.fetchone()
    if not ap or ap["Cancelada"]:
        return None, "Aplicação não encontrada ou cancelada."
    if ap["Baixada"]:
        return None, "Esta sessão já está marcada como feita antes do sistema."
    item = aplicacoes(cur, [ap["TratamentoID"]])[ap["TratamentoID"]]
    item = next(i for i in item if i["AplicacaoID"] == aplicacao_id)
    if item["Situacao"] in (AGENDADA, REALIZADA):
        return None, (f"A sessão está {item['SituacaoNome'].lower()} no sistema; "
                      "não dá para marcá-la como feita antes dele.")
    guia = ap["SolicitacaoID"]
    if guia:
        cur.execute("""SELECT COUNT(*) FROM aplicacao_ocular
                        WHERE SolicitacaoID = %s AND Cancelada = 0 AND Baixada = 0
                          AND AplicacaoID <> %s""", (guia, aplicacao_id))
        if _primeiro(cur.fetchone()):
            return None, (f"A guia {guia} leva outras sessões. Separe as sessões da "
                          "guia antes de marcar só esta.")
        cur.execute("SELECT COUNT(*) FROM agendamentos WHERE SolicitacaoID = %s", (guia,))
        if _primeiro(cur.fetchone()):
            return None, f"A guia {guia} tem agendamento; cancele o agendamento antes."

    obs = "Realizada antes do sistema" + (f" — marcada por {usuario}" if usuario else "")
    cur.execute("""UPDATE aplicacao_ocular
                      SET Baixada = 1, DataRealizada = %s, Observacao = %s
                    WHERE AplicacaoID = %s""", (data or None, obs[:500], aplicacao_id))
    if guia:
        _mover(cur, guia, STATUS_FEITA_ANTES, COMENTARIO_FEITA_ANTES)
    _reordenar_baixadas_primeiro(cur, ap["TratamentoID"])
    return ap["TratamentoID"], None


def remover_baixa(cur, aplicacao_id):
    """Desfaz a baixa de UMA sessão. Devolve o TratamentoID, ou None.

    Baixa lançada sem guia é apagada: não foi pedido nem guia — foi um
    lançamento, e lançamento errado se desfaz. A auditoria guarda que houve.

    Baixa de uma guia que já existia (marcar_feita_antes) volta a ser sessão
    normal, e a guia volta à etapa em que estava antes de sair do fluxo.
    """
    from app.utils.retorno_agenda import _mover

    cur.execute("""SELECT TratamentoID, SolicitacaoID FROM aplicacao_ocular
                    WHERE AplicacaoID = %s AND Baixada = 1""", (aplicacao_id,))
    linha = cur.fetchone()
    if not linha:
        return None
    tid, guia = linha["TratamentoID"], linha["SolicitacaoID"]
    if not guia:
        cur.execute("DELETE FROM aplicacao_ocular WHERE AplicacaoID = %s", (aplicacao_id,))
        renumerar_sessoes(cur, [tid])
        _sincronizar_ordem_espelho(cur, tid)
        return tid

    cur.execute("""UPDATE aplicacao_ocular SET Baixada = 0, DataRealizada = NULL,
                          Observacao = NULL WHERE AplicacaoID = %s""", (aplicacao_id,))
    # A etapa de antes da saída: a última do histórico que não seja a saída.
    cur.execute("""SELECT StatusID FROM autorizacaostatushistorico
                    WHERE SolicitacaoID = %s
                      AND NOT (StatusID = %s AND Comentario = %s)
                    ORDER BY StatusHistoricoID DESC LIMIT 1""",
                (guia, STATUS_FEITA_ANTES, COMENTARIO_FEITA_ANTES))
    anterior = _primeiro(cur.fetchone()) or STATUS_INICIAL
    _mover(cur, guia, anterior, "Baixa desfeita — guia volta ao fluxo.")
    # Volta para depois das que continuam baixadas.
    _reordenar_baixadas_primeiro(cur, tid)
    return tid


def separar_em_sessoes(cur, solicitacao_id, olho, usuario=None):
    """Guia com N linhas do MESMO olho = N sessões: um card (guia) por sessão.

    É o outro caso da guia com dois procedimentos: não são dois olhos, é a
    quantidade de aplicações pedida junta. A 1ª linha fica com o número
    original; cada outra ganha o número dele com letra (M95803 → M95803B), na
    MESMA etapa, e passa a andar sozinha no fluxo. O olho vai para todas as
    linhas e para o bloco (separar_por_olho).

    Não faz commit. Devolve (novas_guias, erro). Os anexos são copiados por
    quem chama, depois do commit (arquivo não volta com rollback).
    """
    olho = (olho or "").strip().upper()
    if olho not in ("OD", "OE"):
        return [], "Escolha o olho: OD ou OE."
    cur.execute("""SELECT SolicitacaoProcedID, CirurgiaISN FROM solicitacoes
                    WHERE SolicitacaoID = %s ORDER BY SolicitacaoProcedID""", (solicitacao_id,))
    linhas = cur.fetchall()
    if len(linhas) < 2:
        return [], "A guia tem uma aplicação só."
    cur.execute("SELECT COUNT(*) AS n FROM agendamentos WHERE SolicitacaoID = %s", (solicitacao_id,))
    if _primeiro(cur.fetchone()) or any(l["CirurgiaISN"] for l in linhas):
        return [], "A guia já tem agendamento; não dá para separar por aqui."

    _blocos, erro = separar_por_olho(cur, solicitacao_id,
                                     {l["SolicitacaoProcedID"]: olho for l in linhas}, usuario)
    if erro:
        return [], erro

    cur.execute("SELECT StatusID FROM autorizacao WHERE SolicitacaoID = %s", (solicitacao_id,))
    aut = cur.fetchone()
    status_id = aut["StatusID"] if aut else None

    novas = []
    letras = iter("BCDEFGHIJKLMNOPQRSTUVWXYZ")
    for linha in linhas[1:]:
        nova = None
        for letra in letras:
            cur.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1",
                        (solicitacao_id + letra,))
            if not cur.fetchone():
                nova = solicitacao_id + letra
                break
        if not nova:
            return [], "Não há número livre para a guia nova."
        # Chaves em cascata levariam a etapa da guia inteira para o número
        # novo (ver desmembrar_solicitacao): checagem desligada só aqui.
        cur.execute("SET FOREIGN_KEY_CHECKS = 0")
        try:
            cur.execute("""UPDATE solicitacoes SET SolicitacaoID = %s
                            WHERE SolicitacaoProcedID = %s""", (nova, linha["SolicitacaoProcedID"]))
        finally:
            cur.execute("SET FOREIGN_KEY_CHECKS = 1")
        cur.execute("""UPDATE aplicacao_ocular SET SolicitacaoID = %s
                        WHERE SolicitacaoProcedID = %s""", (nova, linha["SolicitacaoProcedID"]))
        if status_id is not None:
            comentario = f"Sessão separada da guia {solicitacao_id}"
            cur.execute("""INSERT INTO autorizacaostatushistorico
                              (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                           VALUES (%s, %s, %s, NOW(), 1)""", (nova, status_id, comentario))
            cur.execute("""INSERT INTO autorizacao
                              (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                           VALUES (%s, %s, %s, NOW(), %s)""",
                        (nova, cur.lastrowid, status_id, comentario))
        novas.append(nova)
    return novas, None


def separar_guia_por_olho(cur, solicitacao_id):
    """Guia com aplicações dos DOIS olhos vira duas guias: uma por olho.

    Antes os dois olhos ficavam numa solicitação só, mostrada como dois cards
    (`_um_card_por_olho`) — e mover um card movia o outro, porque a etapa é da
    solicitação (M95803, TEREZA: OD e OE andavam juntos). Cada olho tem a sua
    autorização e o seu ritmo, então cada um precisa do seu número para andar
    sozinho. O olho da 1ª linha fica com o número original; o outro ganha o
    número com letra (M95803 → M95803B), na MESMA etapa, como em
    `separar_em_sessoes`.

    Não faz commit. Devolve (nova_guia | None, erro | None). Sem nada a separar
    devolve (None, None). Anexos: copiados por quem chama, depois do commit.
    """
    cur.execute("""SELECT s.SolicitacaoProcedID, s.CirurgiaISN, t.Olho
                     FROM solicitacoes s
                     JOIN aplicacao_ocular ap ON ap.SolicitacaoProcedID = s.SolicitacaoProcedID
                                             AND ap.Cancelada = 0
                     JOIN tratamento_ocular t ON t.TratamentoID = ap.TratamentoID
                    WHERE s.SolicitacaoID = %s
                    ORDER BY s.SolicitacaoProcedID""", (solicitacao_id,))
    linhas = [l for l in cur.fetchall() if (l["Olho"] or "").upper() in ("OD", "OE")]
    olhos = {l["Olho"].upper() for l in linhas}
    if len(olhos) < 2:
        return None, None
    cur.execute("SELECT COUNT(*) AS n FROM agendamentos WHERE SolicitacaoID = %s", (solicitacao_id,))
    if _primeiro(cur.fetchone()) or any(l["CirurgiaISN"] for l in linhas):
        return None, "A guia já tem agendamento; os dois olhos seguem juntos."

    fica = linhas[0]["Olho"].upper()
    saem = [l["SolicitacaoProcedID"] for l in linhas if l["Olho"].upper() != fica]

    cur.execute("SELECT StatusID FROM autorizacao WHERE SolicitacaoID = %s", (solicitacao_id,))
    aut = cur.fetchone()
    status_id = aut["StatusID"] if aut else None
    if status_id is None:
        cur.execute("""SELECT StatusID FROM autorizacaostatushistorico
                        WHERE SolicitacaoID = %s
                        ORDER BY Posicao DESC, StatusHistoricoID DESC LIMIT 1""",
                    (solicitacao_id,))
        hist = cur.fetchone()
        status_id = hist["StatusID"] if hist else None

    nova = None
    for letra in "BCDEFGHIJKLMNOPQRSTUVWXYZ":
        cur.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1",
                    (solicitacao_id + letra,))
        if not cur.fetchone():
            nova = solicitacao_id + letra
            break
    if not nova:
        return None, "Não há número livre para a guia nova."

    marcas = ", ".join(["%s"] * len(saem))
    # Chaves em cascata levariam a etapa da guia inteira para o número novo
    # (ver desmembrar_solicitacao): checagem desligada só aqui.
    cur.execute("SET FOREIGN_KEY_CHECKS = 0")
    try:
        cur.execute(f"""UPDATE solicitacoes SET SolicitacaoID = %s
                         WHERE SolicitacaoID = %s AND SolicitacaoProcedID IN ({marcas})""",
                    [nova, solicitacao_id] + saem)
    finally:
        cur.execute("SET FOREIGN_KEY_CHECKS = 1")
    cur.execute(f"""UPDATE aplicacao_ocular SET SolicitacaoID = %s
                     WHERE SolicitacaoProcedID IN ({marcas})""", [nova] + saem)

    if status_id is not None:
        outro = "OE" if fica == "OD" else "OD"
        comentario = f"Olho {outro} separado da guia {solicitacao_id}"
        cur.execute("""INSERT INTO autorizacaostatushistorico
                          (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                       VALUES (%s, %s, %s, NOW(), 1)""", (nova, status_id, comentario))
        if aut:
            cur.execute("""INSERT INTO autorizacao
                              (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                           VALUES (%s, %s, %s, NOW(), %s)""",
                        (nova, cur.lastrowid, status_id, comentario))
    return nova, None


def _bloco_do_olho(cur, linha, olho, agora, usuario):
    """Bloco aberto daquele olho, ou um novo. Devolve o TratamentoID."""
    cur.execute("""SELECT t.TratamentoID, t.Ciclo, t.QtdPrevista,
                          (SELECT COUNT(*) FROM aplicacao_ocular a
                            WHERE a.TratamentoID = t.TratamentoID
                              AND a.Cancelada = 0) AS Vivas
                     FROM tratamento_ocular t
                    WHERE (CASE WHEN %s <> '' THEN TRIM(LEADING '0' FROM t.PacienteID) = %s
                                ELSE t.PacienteID IN ('', 'None') AND t.PacienteNome = %s END)
                      AND t.ProcedimentoID = %s
                      AND t.Olho = %s AND t.Situacao = 'ativo'
                    ORDER BY t.Ciclo DESC""",
                # Sem os zeros: '018967' (MV) e '18967' (manual) são o mesmo paciente —
                # comparar cru abriu o 2º bloco OE da ELIETE (TRAT-2026-000093).
                (chave_paciente(linha["PacienteID"]), chave_paciente(linha["PacienteID"]), linha["PacienteNome"],
                 str(linha["ProcedimentoID"]), olho))
    blocos = cur.fetchall()
    aberto = next((b for b in blocos if _tem_vaga(b)), None)
    if aberto:
        return aberto["TratamentoID"]

    cur.execute("""SELECT COALESCE(MAX(Ciclo), 0) + 1 FROM tratamento_ocular
                    WHERE TRIM(LEADING '0' FROM PacienteID) = %s AND (ProcedimentoID <=> %s) AND Olho = %s
                      AND Situacao = 'ativo'""",
                (chave_paciente(linha["PacienteID"]) or "-", str(linha["ProcedimentoID"]), olho))
    ciclo = _primeiro(cur.fetchone()) or 1
    cur.execute("""INSERT INTO tratamento_ocular
            (Codigo, PacienteID, PacienteNome, Olho, Diagnostico, ProcedimentoID,
             ProcedimentoNome, MedicoCod, MedicoNome, ConvenioCod, ConvenioNome,
             QtdPrevista, Ciclo, DataInicio, Situacao, Origem, CriadoEm, CriadoPor)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    'ativo', 'detectado', %s, %s)""",
                (proximo_codigo(cur), prontuario(linha["PacienteID"]), linha["PacienteNome"],
                 olho, ((linha["IndicacaoClinica"] or "").strip()[:120] or None), str(linha["ProcedimentoID"]),
                 linha["ProcedimentoNome"], linha["MedicoCod"], linha["MedicoNome"],
                 linha["ConvenioCod"], linha["ConvenioNome"],
                 SESSOES_POR_BLOCO, ciclo,
                 (linha["DataSolicitacao"].date() if linha["DataSolicitacao"] else None),
                 agora, usuario))
    return cur.lastrowid


def reorganizar_por_olho(cur, solicitacao_id, usuario=None):
    """Põe cada aplicação da guia no bloco do olho que a LINHA diz.

    `separar_por_olho` resolve a guia com várias linhas. Aqui é o caso das
    guias de uma linha só, cada uma de um olho (JACEA: M94730 OD e M94731 OE),
    que a detecção pôs no mesmo bloco porque vieram sem olho do MV — e a tela
    contava "1ª de 3" e "2ª de 3" quando cada uma é a 1ª do seu olho.

    Chamada depois de gravar a lateralidade de uma guia (Ajustar dados). O
    bloco sem olho assume o olho da sua primeira aplicação com olho; a
    aplicação de outro olho vai para o bloco aberto daquele olho (ou um novo).
    Idempotente. Devolve quantas aplicações mudaram de bloco.
    """
    from datetime import datetime
    agora = datetime.now()
    cur.execute("""SELECT DISTINCT TratamentoID FROM aplicacao_ocular
                    WHERE SolicitacaoID = %s AND Cancelada = 0""", (solicitacao_id,))
    tratamentos = [_primeiro(r) for r in cur.fetchall()]
    movidas = 0
    for tid in tratamentos:
        cur.execute("SELECT Olho FROM tratamento_ocular WHERE TratamentoID = %s", (tid,))
        olho_bloco = _primeiro(cur.fetchone())
        cur.execute("""SELECT a.AplicacaoID, a.Ordem, s.*
                         FROM aplicacao_ocular a
                         JOIN solicitacoes s ON s.SolicitacaoProcedID = a.SolicitacaoProcedID
                        WHERE a.TratamentoID = %s AND a.Cancelada = 0
                        ORDER BY a.Ordem""", (tid,))
        itens = cur.fetchall()
        olhos = [(i, (i["Lateralidade"] or "").upper()) for i in itens]
        if not olho_bloco:
            primeiro = next((o for _, o in olhos if o in ("OD", "OE")), None)
            if not primeiro:
                continue
            cur.execute("UPDATE tratamento_ocular SET Olho = %s WHERE TratamentoID = %s",
                        (primeiro, tid))
            olho_bloco = primeiro
        for item, olho in olhos:
            if olho not in ("OD", "OE") or olho == olho_bloco:
                continue
            destino = _bloco_do_olho(cur, item, olho, agora, usuario)
            cur.execute("""SELECT COALESCE(MAX(Ordem), 0) + 1 FROM aplicacao_ocular
                            WHERE TratamentoID = %s""", (destino,))
            ordem = _primeiro(cur.fetchone()) or 1
            cur.execute("""UPDATE aplicacao_ocular SET TratamentoID = %s, Ordem = %s
                            WHERE AplicacaoID = %s""", (destino, ordem, item["AplicacaoID"]))
            movidas += 1
        if movidas:
            # Fecha o buraco na numeração do bloco de origem (1, 3 → 1, 2).
            cur.execute("""SELECT AplicacaoID FROM aplicacao_ocular
                            WHERE TratamentoID = %s ORDER BY Ordem""", (tid,))
            for n, (aid,) in enumerate([(_primeiro(r),) for r in cur.fetchall()], start=1):
                cur.execute("UPDATE aplicacao_ocular SET Ordem = %s WHERE AplicacaoID = %s",
                            (n, aid))
    if movidas:
        cur.execute("""DELETE FROM tratamento_ocular
                        WHERE TratamentoID NOT IN (SELECT DISTINCT TratamentoID
                                                     FROM aplicacao_ocular)
                          AND Origem = 'detectado'""")
    return movidas


# ---------------------------------------------------------------------------
# Trava: guia de quimio não anda sem o olho
# ---------------------------------------------------------------------------
# Regra do hospital. O motivo é prático: sem a lateralidade em cada linha, duas
# aplicações que são um olho cada caem no mesmo bloco, e o paciente aparece como
# "2 de 3" quando na verdade são dois tratamentos de 3 correndo em paralelo. Foi
# o que aconteceu com a JOSILDA. Depois de a guia andar, corrigir dá mais
# trabalho — então o sistema cobra antes.
#
# Vale só para quimio: o resto das cirurgias segue sem essa exigência, porque lá
# a lateralidade não parte tratamento nenhum ao meio.
def sem_lateralidade(cur, solicitacao_ids):
    """Quais destas guias têm linha de quimio sem olho. Devolve um set.

    Falha silenciosa devolve set() — a trava é uma precaução, e derrubar a tela
    de autorização inteira porque ela não pôde ser avaliada seria pior que
    deixar uma guia andar sem o olho.
    """
    ids = [i for i in (solicitacao_ids or []) if i]
    if not ids:
        return set()
    try:
        codigos = list(procedimentos(cur))
        if not codigos:
            return set()
        marcas_id = ", ".join(["%s"] * len(ids))
        marcas_proc = ", ".join(["%s"] * len(codigos))
        cur.execute(f"""
            SELECT DISTINCT SolicitacaoID FROM solicitacoes
             WHERE SolicitacaoID IN ({marcas_id})
               AND ProcedimentoID IN ({marcas_proc})
               AND (Lateralidade IS NULL OR TRIM(Lateralidade) = '')
        """, ids + codigos)
        return {_primeiro(r) for r in cur.fetchall()}
    except Exception as e:
        print(f"[QUIMIO] trava de lateralidade não avaliada: {e}")
        return set()


MSG_SEM_LATERALIDADE = ("Informe o olho (OD/OE) de cada aplicação em "
                        "Ajustar dados antes de mover a guia.")


def travada_por_lateralidade(cur, solicitacao_id):
    """A guia está travada? Atalho para quem checa uma só."""
    return solicitacao_id in sem_lateralidade(cur, [solicitacao_id])


def copiar_anexos(cur, de_solicitacao, para_solicitacao):
    """Leva os anexos de uma guia para a outra, COPIANDO o arquivo.

    Copia o arquivo, e não só a linha apontando para o mesmo caminho, porque
    `remover_anexo` MOVE o arquivo para uma lixeira antes de apagar o registro
    (app/routes/anexos.py). Duas linhas no mesmo caminho significariam: quem
    apagasse numa deixaria a outra apontando para um arquivo que saiu do lugar,
    e o erro só apareceria quando alguém tentasse abrir o documento — no meio da
    autorização, que é o pior momento.

    Duplica bytes. São PDFs e fotos de exame, e correção vale mais que disco.

    Falha de arquivo não derruba o pedido: a guia é criada de qualquer forma e o
    documento pode ser anexado à mão. Perder a solicitação por causa de uma
    cópia seria desproporcional.
    """
    import os
    import shutil
    from datetime import datetime

    try:
        from app.routes.anexos import (build_unc_dest, caminho_local,
                                       ensure_unique_path, resolve_storage_path)
    except Exception as e:
        print(f"[QUIMIO] anexos não copiados (import): {e}")
        return 0

    cur.execute("""SELECT a.AnexoSolicitacaoID, a.AnexoNome, a.TipoAnexoID, a.CaminhoAnexo
                     FROM anexossolicitacao a
                    WHERE a.AnexoSolicitacaoID LIKE %s
                    ORDER BY a.DataAnexo""", (f"{de_solicitacao}-%",))
    origem = cur.fetchall()
    if not origem:
        return 0

    cur.execute("SELECT PacienteID FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1",
                (para_solicitacao,))
    paciente = _primeiro(cur.fetchone())
    agora = datetime.now()
    copiados = 0

    for i, a in enumerate(origem):
        try:
            de_path = resolve_storage_path(a["CaminhoAnexo"])
            nome = de_path.name
            destino = ensure_unique_path(
                build_unc_dest(paciente, para_solicitacao) / nome)
            origem_local, destino_local = caminho_local(de_path), caminho_local(destino)
            if not os.path.exists(origem_local):
                print(f"[QUIMIO] anexo sem arquivo, não copiado: {a['CaminhoAnexo']}")
                continue
            os.makedirs(os.path.dirname(destino_local), exist_ok=True)
            shutil.copy2(origem_local, destino_local)
            cur.execute("""INSERT INTO anexossolicitacao
                              (AnexoSolicitacaoID, AnexoNome, TipoAnexoID,
                               CaminhoAnexo, DataAnexo)
                           VALUES (%s, %s, %s, %s, %s)""",
                        (f"{para_solicitacao}-{int(agora.timestamp())}-{i}",
                         a["AnexoNome"], a["TipoAnexoID"], str(destino), agora))
            copiados += 1
        except Exception as e:
            print(f"[QUIMIO] falha ao copiar anexo {a['AnexoSolicitacaoID']}: {e}")
    return copiados


def completar_guias_do_pedir(cur):
    """Preenche o que ficou faltando nas guias criadas antes desta correção.

    As primeiras guias do "Pedir" nasceram só com os campos do tratamento:
    sem telefone, empresa, marca, atendimento e com a indicação clínica cortada.
    Isto as completa a partir da solicitação de origem do mesmo tratamento, e
    leva os anexos. Idempotente — só toca no que está vazio.
    """
    cur.execute("""SELECT DISTINCT s.SolicitacaoID, ap.TratamentoID
                     FROM solicitacoes s
                     JOIN aplicacao_ocular ap
                       ON ap.SolicitacaoProcedID = s.SolicitacaoProcedID
                    WHERE s.Origem IN ('SGC', 'QUIMIO')
                      AND (s.EmpresaCod IS NULL OR s.Marca IS NULL
                           OR s.PacienteTelefone IS NULL
                           OR NOT EXISTS (SELECT 1 FROM anexossolicitacao an
                                           WHERE an.AnexoSolicitacaoID
                                                 LIKE CONCAT(s.SolicitacaoID, '-%')))""")
    pendentes = cur.fetchall()
    ajustadas = 0
    for p in pendentes:
        cur.execute("SELECT * FROM tratamento_ocular WHERE TratamentoID = %s",
                    (p["TratamentoID"],))
        tratamento = cur.fetchone()
        if not tratamento:
            continue
        # A base é uma solicitação do MV do mesmo tratamento — nunca outra 'SGC',
        # senão copiaria o vazio de uma para a outra.
        cur.execute("""SELECT s.* FROM aplicacao_ocular ap
                         JOIN solicitacoes s ON s.SolicitacaoProcedID = ap.SolicitacaoProcedID
                        WHERE ap.TratamentoID = %s AND s.Origem NOT IN ('SGC', 'QUIMIO')
                        ORDER BY s.DataSolicitacao DESC LIMIT 1""",
                    (p["TratamentoID"],))
        base = cur.fetchone()
        if not base:
            continue
        cur.execute("""UPDATE solicitacoes
                          SET PacienteTelefone = COALESCE(PacienteTelefone, %s),
                              EmpresaCod = COALESCE(EmpresaCod, %s),
                              EmpresaNome = COALESCE(EmpresaNome, %s),
                              Marca = COALESCE(Marca, %s),
                              Atendimento = COALESCE(Atendimento, %s),
                              ObservacaoSolicitacao = COALESCE(ObservacaoSolicitacao, %s),
                              -- A indicação da guia nova vinha do Diagnostico do
                              -- tratamento, cortado em 120. Se a da origem é
                              -- maior, ela é a completa e vale mais.
                              IndicacaoClinica = IF(CHAR_LENGTH(COALESCE(%s,'')) >
                                                    CHAR_LENGTH(COALESCE(IndicacaoClinica,'')),
                                                    %s, IndicacaoClinica)
                        WHERE SolicitacaoID = %s""",
                    (base["PacienteTelefone"], base["EmpresaCod"], base["EmpresaNome"],
                     base["Marca"], base["Atendimento"], base["ObservacaoSolicitacao"],
                     base["IndicacaoClinica"], base["IndicacaoClinica"],
                     p["SolicitacaoID"]))
        ajustadas += 1
        copiar_anexos(cur, base["SolicitacaoID"], p["SolicitacaoID"])
    return ajustadas


# ---------------------------------------------------------------------------
# Duplicidades: cancelar, juntar e excluir tratamento
# ---------------------------------------------------------------------------
# Tratamento em dobro nasceu de três jeitos: cadastro manual de um "ciclo 2"
# com o ciclo 1 ainda aberto, prontuário com e sem zero à esquerda (MV × manual)
# e guia do MV que chegou depois de o tratamento já ter sido cadastrado à mão.
#
# Nada aqui apaga o que tem guia: a linha em aplicacao_ocular é o que impede a
# detecção de criar o tratamento de novo na próxima abertura da tela, e é o
# histórico de uma guia que existiu. Excluir só vale para tratamento sem guia.

def prontuario(paciente_id):
    """O prontuário como texto, ou '' quando não há. 'None'/'null' contam como
    não há: em 10/12/2026 doze tratamentos nasceram com PacienteID 'None'
    (str(None) de guias sem prontuário) e a tela juntou onze pacientes numa
    linha só, todos "duplicados" entre si."""
    v = str(paciente_id or "").strip()
    return "" if v.lower() in ("none", "null") else v


def chave_paciente(paciente_id):
    """O prontuário sem os zeros à esquerda: '018967' e '18967' são o mesmo.
    Sem prontuário devolve '' — quem agrupa usa o nome no lugar."""
    v = prontuario(paciente_id)
    return (v.lstrip("0") or "0") if v else ""


def chave_tela(linha):
    """Chave do paciente para agrupar e achar duplicidade: o prontuário ou, sem
    ele, o nome. Nunca junta dois pacientes sem prontuário."""
    return chave_paciente(linha.get("PacienteID")) or ("nome:" + (linha.get("PacienteNome") or linha.get("Codigo") or "").strip().upper())


def _fechado(resumo):
    """Bloco sem nada por fazer: todas as previstas realizadas."""
    return resumo["realizadas"] >= resumo["previstas"]


def marcar_duplicados(linhas):
    """Marca em cada linha (tratamento com `resumo`) os outros tratamentos
    ABERTOS do mesmo paciente, olho e procedimento — `l["duplicado_com"]`.

    Dois ciclos não são duplicidade quando o anterior está fechado (todas as
    sessões realizadas): é o paciente que voltou da consulta. Devolve o número
    de pacientes com duplicidade.
    """
    grupos = {}
    for l in linhas:
        l["duplicado_com"] = []
        if _fechado(l["resumo"]):
            continue
        k = (chave_tela(l), l.get("Olho") or "", str(l.get("ProcedimentoID") or ""))
        grupos.setdefault(k, []).append(l)
    pacientes = set()
    for k, ls in grupos.items():
        if len(ls) < 2:
            continue
        pacientes.add(k[0])
        for l in ls:
            l["duplicado_com"] = [o["Codigo"] for o in ls if o is not l]
    return len(pacientes)


def irmaos(cur, tratamento):
    """Os outros tratamentos ATIVOS do mesmo paciente (com ou sem zero à
    esquerda no prontuário), para a tela do tratamento oferecer a junção."""
    cur.execute("""SELECT * FROM tratamento_ocular
                    WHERE TRIM(LEADING '0' FROM PacienteID) = %s
                      AND TratamentoID <> %s AND Situacao = 'ativo'
                    ORDER BY (Olho <=> %s) DESC, (ProcedimentoID <=> %s) DESC,
                             Ciclo, TratamentoID""",
                (chave_paciente(tratamento["PacienteID"]) or "-", tratamento["TratamentoID"],
                 tratamento["Olho"], tratamento["ProcedimentoID"]))
    outros = cur.fetchall()
    itens = aplicacoes(cur, [o["TratamentoID"] for o in outros])
    for o in outros:
        o["resumo"] = resumir(o, itens.get(o["TratamentoID"], []))
        o["mesmo_olho"] = (o["Olho"] or None) == (tratamento["Olho"] or None)
        o["mesmo_proc"] = str(o["ProcedimentoID"] or "") == str(tratamento["ProcedimentoID"] or "")
        o["aberto"] = not _fechado(o["resumo"])
    return outros


def _encerrar(cur, tratamento_id, situacao_nova, motivo, usuario):
    from datetime import datetime
    cur.execute("""UPDATE tratamento_ocular
                      SET Situacao = %s, CanceladoEm = %s, CanceladoPor = %s,
                          MotivoCancelamento = %s
                    WHERE TratamentoID = %s""",
                (situacao_nova, datetime.now(), (usuario or "")[:100] or None,
                 (motivo or "")[:300] or None, tratamento_id))


def cancelar_tratamento(cur, tratamento, motivo, usuario=None):
    """Tira o tratamento das telas e cancela as sessões que não aconteceram.

    - sessão realizada (pela guia) fica como está: aconteceu;
    - baixa ("feita antes do sistema") e sessão pendente são canceladas;
    - a guia que fica sem nenhuma sessão viva vai para Cirurgia Cancelada
      (quem decide isso é `encerrar_guia`, passado pela rota, que já sabe
      mover etapa e registrar histórico).

    Devolve a lista de AplicacaoID canceladas.
    """
    itens = aplicacoes(cur, [tratamento["TratamentoID"]]).get(tratamento["TratamentoID"], [])
    canceladas = []
    for i in itens:
        if i["Cancelada"]:
            continue
        if not i["Baixada"] and i["Situacao"] == REALIZADA:
            continue
        cur.execute("""UPDATE aplicacao_ocular SET Cancelada = 1, MotivoCancelamento = %s
                        WHERE AplicacaoID = %s AND Cancelada = 0""",
                    ((f"Tratamento cancelado: {motivo}")[:200], i["AplicacaoID"]))
        canceladas.append(i["AplicacaoID"])
    _encerrar(cur, tratamento["TratamentoID"], "cancelado", motivo, usuario)
    return canceladas


def juntar_tratamentos(cur, origem, destino, usuario=None):
    """Leva as sessões de `origem` para `destino` e encerra a origem.

    É o conserto da duplicidade sem perder guia nenhuma: a guia continua a
    mesma, só passa a contar no tratamento certo.

    As baixas ("feitas antes do sistema") da origem só vão junto se o destino
    não tiver baixa nenhuma; tendo, são as mesmas sessões contadas duas vezes
    (é o "ciclo 2" cadastrado com 2 baixas para um paciente que já estava no
    ciclo 1) e ficam canceladas. A ordem final: baixas primeiro, depois as
    guias pela data da solicitação.

    Devolve (movidas, baixas_descartadas).
    """
    oid, did = origem["TratamentoID"], destino["TratamentoID"]
    cur.execute("""SELECT COUNT(*) AS n FROM aplicacao_ocular
                    WHERE TratamentoID = %s AND Baixada = 1 AND Cancelada = 0""", (did,))
    destino_tem_baixa = bool(_primeiro(cur.fetchone()))
    descartadas = 0
    if destino_tem_baixa:
        cur.execute("""UPDATE aplicacao_ocular
                          SET Cancelada = 1,
                              MotivoCancelamento = %s
                        WHERE TratamentoID = %s AND Baixada = 1 AND Cancelada = 0""",
                    (f"Repetida ao juntar {origem['Codigo']} em {destino['Codigo']}"[:200], oid))
        descartadas = cur.rowcount
    # Muda de bloco sem esbarrar na chave única (TratamentoID, Ordem).
    cur.execute("UPDATE aplicacao_ocular SET Ordem = Ordem + 2000 WHERE TratamentoID = %s", (oid,))
    cur.execute("SELECT COUNT(*) AS n FROM aplicacao_ocular WHERE TratamentoID = %s", (oid,))
    movidas = _primeiro(cur.fetchone()) or 0
    cur.execute("UPDATE aplicacao_ocular SET TratamentoID = %s WHERE TratamentoID = %s", (did, oid))
    cur.execute("UPDATE solicitacoes_quimio SET TratamentoID = %s WHERE TratamentoID = %s", (did, oid))
    # Nova ordem do destino: baixas, depois por data da guia; canceladas ao fim.
    cur.execute("""SELECT ap.AplicacaoID FROM aplicacao_ocular ap
                     LEFT JOIN solicitacoes s ON s.SolicitacaoProcedID = ap.SolicitacaoProcedID
                    WHERE ap.TratamentoID = %s
                    ORDER BY ap.Cancelada, ap.Baixada DESC,
                             COALESCE(s.DataSolicitacao, ap.CriadoEm), ap.AplicacaoID""", (did,))
    ids = [_primeiro(r) for r in cur.fetchall()]
    cur.execute("UPDATE aplicacao_ocular SET Ordem = Ordem + 5000 WHERE TratamentoID = %s", (did,))
    for n, aid in enumerate(ids, start=1):
        cur.execute("UPDATE aplicacao_ocular SET Ordem = %s WHERE AplicacaoID = %s", (n, aid))
    _sincronizar_ordem_espelho(cur, did)
    _acomodar_previstas(cur, did)
    _encerrar(cur, oid, "unificado", f"Juntado em {destino['Codigo']}", usuario)
    return movidas - descartadas, descartadas


def pode_excluir(cur, tratamento_id):
    """Só se exclui tratamento que nunca teve guia (só baixas ou nada)."""
    cur.execute("""SELECT COUNT(*) AS n FROM aplicacao_ocular
                    WHERE TratamentoID = %s AND SolicitacaoID IS NOT NULL""", (tratamento_id,))
    if _primeiro(cur.fetchone()):
        return False
    cur.execute("SELECT COUNT(*) AS n FROM solicitacoes_quimio WHERE TratamentoID = %s", (tratamento_id,))
    return not _primeiro(cur.fetchone())


def excluir_tratamento(cur, tratamento_id):
    cur.execute("DELETE FROM aplicacao_ocular WHERE TratamentoID = %s", (tratamento_id,))
    cur.execute("DELETE FROM tratamento_ocular WHERE TratamentoID = %s", (tratamento_id,))
    return cur.rowcount
