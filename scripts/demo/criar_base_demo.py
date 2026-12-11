"""Monta (do zero) o banco do SGI Demo com dados FICTÍCIOS.

    .venv/bin/python scripts/demo/criar_base_demo.py            # recria tudo
    .venv/bin/python scripts/demo/criar_base_demo.py --so-dados # mantém a estrutura

O que faz:
  1. Lê do banco de produção SÓ a estrutura (SHOW CREATE TABLE/VIEW/TRIGGER) e
     as tabelas de CONFIGURAÇÃO da lista COPIAR (etapas, perfis, módulos,
     convênios, catálogo de exames, prazos…). Nunca escreve em produção.
  2. Apaga e recria o banco da demo (o de DEMO_MYSQL_*, ver deploy/sgi-demo/).
  3. Gera pacientes, médicos, usuários, guias em todas as etapas, histórico,
     comentários, agendamentos, avisos de cirurgia (mapa) e exames — tudo de
     app/utils/demo_dados.py, com semente fixa: rodar de novo dá o mesmo
     resultado, com as datas andando junto com o dia de hoje.

Nenhum dado de paciente, médico ou usuário de produção é copiado. Colunas de
"quem alterou" das tabelas copiadas viram "Demonstração".
"""
import argparse
import os
import random
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(RAIZ / ".env")
import mysql.connector  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

from app.utils import demo_dados as D  # noqa: E402

# Configuração: o que tem nome de gente fica fora (usuários, orientadores,
# autorizadores, recepcionistas, conhecimento do assistente…).
COPIAR = [
    "perfis", "perfil_modulo", "statusautorizacao", "status_transicao", "status_etapas_tela",
    "menu_etapa", "menu_etapa_status", "menu_etapa_perfil", "tela", "convenios", "convenio",
    "tipos_anexo", "tipos_anexo_convenio", "pendenciaautorizacao", "checklistcategoria",
    "checklistautorizacao", "configuracoes_tempo", "tempos_convenio", "regua_regras",
    "regua_regra_perfis", "catalogo_opme", "exames_catalogo", "exames_catalogo_convenio",
    "exames_grupos_fluxo", "exames_unificados", "exames_unificados_cadastro",
    "quimio_procedimentos", "sr_procedimento", "prot_config", "prot_convenio", "prot_item",
    "prot_regra", "integracao_opcao", "mvc_MOT_CANC", "status_transicao_geral",
]
QUEM_ALTEROU = {"AtualizadoPor", "alterado_por", "NomeUsuario", "UsuarioNome", "CriadoPor"}

CONVENIOS = [(61, "MEDSENIOR", 22), (39, "IRH SASSEPE", 20), (53, "SAUDE RECIFE", 12),
             (3, "PARTICULAR", 8), (41, "BRADESCO SAÚDE S/A", 7), (10, "UNIMED RECIFE", 7),
             (67, "AMIL", 6), (55, "CASSI", 4), (12, "GEAP", 3)]

# Etapa final -> caminho até ela (StatusID).
CAMINHOS = {
    1: [1], 4: [1, 4], 5: [1, 4, 5], 6: [1, 6], 7: [1, 6, 7], 9: [1, 6, 9], 11: [1, 6, 11],
    12: [1, 6, 9, 12], 13: [1, 6, 9, 13], 14: [1, 6, 9, 12, 14], 15: [1, 6, 9, 12, 14, 15],
    16: [1, 6, 9, 12, 14, 16], 17: [1, 6, 9, 17], 18: [1, 6, 9, 12, 14, 18], 22: [1, 22],
    23: [1, 23], 24: [1, 6, 24], 38: [1, 4, 38], 39: [1, 6, 39],
}
# Geral (MAX DAY HOSPITAL): as guias andam pelas fases do NEOH (app/utils/fluxo_geral.py),
# sem Liberada; a etapa sorteada vira a fase do NEOH mais próxima.
GERAL_FINAL = {4: 1, 5: 28, 7: 30, 12: 29, 17: 16, 18: 14, 22: 6, 23: 9, 24: 16, 38: 1, 39: 9}
CAMINHOS_GERAL = {
    1: [1], 28: [1, 28], 29: [1, 28, 29], 30: [1, 28, 29, 30], 6: [1, 6], 9: [1, 6, 9],
    11: [1, 6, 11], 13: [1, 6, 9, 13], 14: [1, 6, 9, 14], 15: [1, 6, 9, 14, 15], 16: [1, 6, 9, 14, 16],
}
# Guias a mais para o médico da demo.secretaria (Geral): N em cada etapa do Fluxo Geral.
EXTRA_SECRETARIA = 4
LADOS_GERAL = ["DIREITO", "ESQUERDO", "BILATERAL", "NAO SE APLICA", "NAO SE APLICA"]

# Quantas guias terminam em cada etapa.
QUANTAS = {1: 16, 4: 6, 5: 4, 6: 14, 7: 6, 9: 11, 11: 4, 12: 5, 13: 1, 14: 14, 15: 22,
           16: 2, 17: 3, 18: 2, 22: 3, 23: 3, 24: 3, 38: 3, 39: 3}

COMENTARIOS = {
    1: ["Solicitação recebida do consultório.", "Pedido médico conferido."],
    4: ["Aguardando carteirinha atualizada do paciente.", "Falta laudo da biometria."],
    5: ["Documentação completa, preparando o pedido."],
    6: ["Pedido enviado ao portal do convênio.", "Convênio confirmou recebimento do pedido."],
    7: ["Convênio pediu relatório médico complementar.", "Pendência: exame de OCT recente."],
    28: ["OPME enviada para cotação com três fornecedores."],
    29: ["Cotação finalizada; menor valor selecionado."],
    30: ["OPME em validação com o cirurgião."],
    9: ["Autorizada pelo convênio. Senha registrada.", "Autorização recebida por e-mail do convênio."],
    11: ["Negada: convênio alega carência contratual.", "Negada por falta de cobertura do procedimento."],
    12: ["Paciente liberado para agendar."],
    14: ["Cirurgia agendada e paciente avisado por telefone."],
    15: ["Cirurgia realizada sem intercorrências."],
    16: ["Cirurgia cancelada a pedido do paciente."],
    17: ["Paciente optou por não realizar o procedimento."],
    18: ["Paciente não compareceu no dia da cirurgia."],
    22: ["Guia aberta no portal da Unimed, aguardando análise."],
    23: ["Orçamento enviado; aguardando pagamento."],
    24: ["Paciente desistiu do procedimento."],
    38: ["Paciente incluído na fila de transplante de córnea."],
    39: ["Autorizado no portal; aguardando emissão da guia MedSênior."],
}


def conectar_producao():
    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "127.0.0.1"), port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER"), password=os.getenv("MYSQL_PASSWORD"),
        database=os.getenv("MYSQL_DATABASE") or os.getenv("MYSQL_DB") or "gestaocirurgias")


def conectar_demo(com_banco=True):
    senha = os.getenv("DEMO_MYSQL_PASSWORD") or Path(
        os.getenv("DEMO_SENHA_ARQUIVO", "/home/administrador/sgi-demo/.db_senha")).read_text().strip()
    kw = dict(host=os.getenv("DEMO_MYSQL_HOST", "127.0.0.1"),
              port=int(os.getenv("DEMO_MYSQL_PORT", "3317")),
              user=os.getenv("DEMO_MYSQL_USER", "sgi_demo"), password=senha)
    if com_banco:
        kw["database"] = os.getenv("DEMO_MYSQL_DATABASE", "gestaocirurgias_demo")
    return mysql.connector.connect(**kw)


def _sem_definer(sql):
    return re.sub(r"DEFINER=`[^`]+`@`[^`]+`\s*", "", sql)


def recriar_estrutura(prod, demo):
    pc, dc = prod.cursor(), demo.cursor()
    nome_demo = os.getenv("DEMO_MYSQL_DATABASE", "gestaocirurgias_demo")
    if nome_demo == (os.getenv("MYSQL_DATABASE") or "gestaocirurgias") and \
            os.getenv("DEMO_MYSQL_PORT", "3317") == os.getenv("MYSQL_PORT", "3306"):
        raise SystemExit("Recusado: o banco da demo é o mesmo de produção.")
    dc.execute("SET FOREIGN_KEY_CHECKS = 0")
    dc.execute("SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.tables WHERE TABLE_SCHEMA = DATABASE()")
    for nome, tipo in dc.fetchall():
        dc.execute(f"DROP {'VIEW' if tipo == 'VIEW' else 'TABLE'} IF EXISTS `{nome}`")

    pc.execute("SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.tables "
               "WHERE TABLE_SCHEMA = DATABASE() ORDER BY TABLE_NAME")
    tabelas = pc.fetchall()
    for nome, tipo in tabelas:
        if tipo == "VIEW":
            continue
        pc.execute(f"SHOW CREATE TABLE `{nome}`")
        ddl = re.sub(r" AUTO_INCREMENT=\d+", "", pc.fetchone()[1])
        dc.execute(ddl)
    for nome, tipo in tabelas:
        if tipo == "VIEW":
            pc.execute(f"SHOW CREATE VIEW `{nome}`")
            dc.execute(_sem_definer(pc.fetchone()[1]))
    pc.execute("SELECT TRIGGER_NAME FROM information_schema.triggers WHERE TRIGGER_SCHEMA = DATABASE()")
    for (trg,) in pc.fetchall():
        pc.execute(f"SHOW CREATE TRIGGER `{trg}`")
        dc.execute(_sem_definer(pc.fetchone()[2]))
    dc.execute("SET FOREIGN_KEY_CHECKS = 1")
    print(f"estrutura: {len(tabelas)} tabelas/visões recriadas")

    for t in COPIAR:
        pc.execute(f"SELECT * FROM `{t}`")
        cols = [d[0] for d in pc.description]
        linhas = []
        for r in pc.fetchall():
            linhas.append(tuple("Demonstração" if (c in QUEM_ALTEROU and v) else v for c, v in zip(cols, r)))
        if linhas:
            dc.execute("SET FOREIGN_KEY_CHECKS = 0")
            dc.executemany(f"INSERT INTO `{t}` ({', '.join(f'`{c}`' for c in cols)}) "
                           f"VALUES ({', '.join(['%s'] * len(cols))})", linhas)
            dc.execute("SET FOREIGN_KEY_CHECKS = 1")
    # Nenhuma automação de portal liga na demo, mesmo que alguém abra a tela.
    dc.execute("UPDATE integracao_opcao SET Ligada = 0, AtualizadoPor = 'Demonstração'")
    demo.commit()
    print(f"configuração copiada: {len(COPIAR)} tabelas")


def tabelas_da_demo(dc):
    dc.execute("""CREATE TABLE IF NOT EXISTS demo_aviso (
        CdAviso INT AUTO_INCREMENT PRIMARY KEY,
        SolicitacaoID VARCHAR(20), CdPaciente VARCHAR(10), Paciente VARCHAR(255),
        Sala INT NOT NULL, Inicio DATETIME NOT NULL, Minutos INT NOT NULL DEFAULT 60,
        Situacao CHAR(1) NOT NULL DEFAULT 'G', CirurgiaoCod INT, Cirurgiao VARCHAR(255),
        CRM VARCHAR(40), Anestesista VARCHAR(255), Procedimentos VARCHAR(1000),
        CdConvenio INT, Convenio VARCHAR(255), Obs VARCHAR(500), Atendimento INT,
        KEY (Inicio), KEY (SolicitacaoID)
    ) AUTO_INCREMENT = 30001""")
    dc.execute("""CREATE TABLE IF NOT EXISTS demo_paciente (
        PacienteID INT AUTO_INCREMENT PRIMARY KEY, Nome VARCHAR(255) NOT NULL, CPF VARCHAR(14),
        Nascimento DATE, Telefone VARCHAR(50), Sexo VARCHAR(20), Mae VARCHAR(255),
        Endereco VARCHAR(255), Bairro VARCHAR(100), CEP VARCHAR(10), Email VARCHAR(255)
    ) AUTO_INCREMENT = 950001""")


def limpar_dados(dc):
    dc.execute("SET FOREIGN_KEY_CHECKS = 0")
    for t in ("statuscomentario", "autorizacao", "autorizacaostatushistorico", "agendamentos",
              "solicitacao_vinculos", "solicitacao_operadora", "avisos_sga", "solicitacoes",
              "solicitacoes_exames", "pendencias_autorizacao", "lembretes_autorizacao", "auditoria",
              "usuario_marcas", "usuario_medico", "usuarios", "orientador_marcas", "orientadores",
              "autorizadores", "demo_aviso", "demo_paciente"):
        dc.execute(f"DELETE FROM `{t}`")
    dc.execute("SET FOREIGN_KEY_CHECKS = 1")


def semear(demo):
    rnd = random.Random(42)
    dc = demo.cursor()
    tabelas_da_demo(dc)
    limpar_dados(dc)
    agora = datetime.now().replace(second=0, microsecond=0)
    hoje = agora.date()

    # Equipe ------------------------------------------------------------
    dc.execute("INSERT INTO orientadores (OrientadorID, OrientadorNome, Ativo) VALUES "
               "(1,'ORIENTADORA DEMO',1),(2,'JULIA ORIENTADORA FICTICIA',1)")
    dc.execute("INSERT INTO orientador_marcas (OrientadorID, Marca) VALUES (1,%s),(1,%s),(2,%s)",
               (D.OFTALMO, D.GERAL, D.OFTALMO))
    dc.execute("INSERT INTO autorizadores (AutorizadorID, AutorizadorNome, Ativo) VALUES "
               "(1,'AUTORIZADOR DEMO',1),(2,'CAIO AUTORIZADOR FICTICIO',1)")
    # Na demo a secretária também abre Histórico e Relatórios (na produção o perfil 12 é só o fluxo).
    dc.execute("DELETE FROM perfil_modulo WHERE PerfilID = 12 AND Modulo IN ('Historico', 'Relatorios')")
    dc.execute("INSERT INTO perfil_modulo (PerfilID, Modulo) VALUES (12, 'Historico'), (12, 'Relatorios')")
    senha = generate_password_hash(D.SENHA_DEMO)
    usuarios = {}
    for i, (login, nome, perfil, _rot, marcas) in enumerate(D.USUARIOS, 1):
        uid = 1000 + i
        dc.execute("""INSERT INTO usuarios (UsuarioID, Nome, Login, SenhaHash, Email, Telefone, PerfilID,
                                             OrientadorID, AutorizadorID, Ativo)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,1)""",
                   (uid, nome, login, senha, f"{login}@exemplo.com.br", f"(81) 9 0000-{9000 + i:04d}",
                    perfil, 1 if perfil == 8 else None, 1 if perfil == 9 else None))
        for m in marcas:
            dc.execute("INSERT INTO usuario_marcas (UsuarioID, Marca) VALUES (%s,%s)", (uid, m))
        if perfil in (7, 12):
            # Médico: a 1ª do Oftalmo; secretária: o 1º médico da área da marca dela (Geral).
            area = "geral" if D.GERAL in marcas and D.OFTALMO not in marcas else "oftalmo"
            med = next(m for m in D.MEDICOS if m["area"] == area)
            dc.execute("INSERT INTO usuario_medico (UsuarioID, MedicoCod, MedicoNome) VALUES (%s,%s,%s)",
                       (uid, str(med["MedicoCod"]), med["MedicoNome"]))
        usuarios[login] = uid
    equipe = [usuarios["demo.autorizador"], usuarios["demo.orientador"], usuarios["demo.gestor"],
              usuarios["demo.recepcao"]]

    # Guias -------------------------------------------------------------
    finais = [(s, None) for s, n in QUANTAS.items() for _ in range(n)]
    # A secretária da demo (Geral) precisa de guias do médico dela em todas as etapas.
    med_sec = next(m for m in D.MEDICOS if m["area"] == "geral")
    finais += [(s, med_sec) for s in CAMINHOS_GERAL for _ in range(EXTRA_SECRETARIA)]
    rnd.shuffle(finais)
    conv_peso = [c for c in CONVENIOS for _ in range(c[2])]
    seq = {"M": 70000, "E": 1, "I": 1}
    proc_seq = {"M": 80000, "P": 1}
    pacientes = list(D.PACIENTES)
    rnd.shuffle(pacientes)
    salas_dia = {}
    n_hist = n_coment = n_aviso = 0

    for n, (final, med_fixo) in enumerate(finais):
        pac = pacientes[n % len(pacientes)]
        area = "geral" if med_fixo or rnd.random() < 0.3 else "oftalmo"
        marca = D.GERAL if area == "geral" else D.OFTALMO
        med = med_fixo or rnd.choice([m for m in D.MEDICOS if m["area"] == area])
        procs_area = [p for p in D.PROCEDIMENTOS if p["area"] == area]
        procs = [rnd.choice(procs_area)]
        if area == "oftalmo" and rnd.random() < 0.2:
            procs.append(rnd.choice(procs_area))
        cod_conv, nome_conv, _ = rnd.choice(conv_peso)
        origem = rnd.choices(["MV", "SGC", "INTERNA"], [6, 3, 2])[0]
        if origem == "MV":
            sid = f"M{seq['M']}"; seq["M"] += 1
        elif origem == "SGC":
            sid = f"E{seq['E']:05d}"; seq["E"] += 1
        else:
            sid = f"I{seq['I']:05d}"; seq["I"] += 1

        if area == "geral":
            final = GERAL_FINAL.get(final, final)
            caminho = CAMINHOS_GERAL[final]
        else:
            caminho = CAMINHOS[final]
        # Etapas andam 1–4 dias cada; a guia nasce cedo o bastante para caber.
        passos = [rnd.randint(1, 4) for _ in caminho[1:]]
        if final in (14,):
            passos = passos[:-1] + [rnd.randint(0, 2)]
        inicio = agora - timedelta(days=sum(passos) + rnd.randint(0, 6), hours=rnd.randint(0, 8))
        datas = [inicio]
        for d in passos:
            datas.append(min(datas[-1] + timedelta(days=d, hours=rnd.randint(-3, 5)), agora - timedelta(minutes=30)))

        # Data da cirurgia: agendadas no futuro próximo (algumas hoje), realizadas no passado.
        data_cir = None
        if final == 14:
            dia = hoje + timedelta(days=rnd.choice([0, 0, 0, 1, 1, 2, 3, 5, 6, 7, 8, 10, 13, 15]))
            while dia.weekday() == 6:
                dia += timedelta(days=1)
            data_cir = dia
        elif final in (15, 16, 18):
            data_cir = datas[-1].date()
            while data_cir.weekday() == 6:
                data_cir -= timedelta(days=1)

        lado = rnd.choice(["OD", "OE", "OD", "OE", "AO"]) if area == "oftalmo" else rnd.choice(LADOS_GERAL)
        obs = "Paciente com baixa acuidade visual progressiva." if area == "oftalmo" else "Indicação cirúrgica eletiva."
        for p in procs:
            if origem == "MV":
                pid = f"M{proc_seq['M']}"; proc_seq["M"] += 1
            else:
                pid = f"P{proc_seq['P']:05d}"; proc_seq["P"] += 1
            dc.execute("""INSERT INTO solicitacoes (SolicitacaoID, SolicitacaoProcedID, DataSolicitacao, PacienteID,
                              PacienteNome, PacienteTelefone, ProcedimentoID, ProcedimentoNome, Lateralidade,
                              MedicoCod, MedicoNome, MedicoCRM, ConvenioCod, ConvenioNome, EmpresaCod, EmpresaNome,
                              DataCirurgia, Marca, Origem, ObservacaoSolicitacao, IndicacaoClinica, CID, CodigoTUSS)
                          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,1,'MAX DAY HOSPITAL',%s,%s,%s,%s,%s,%s,%s)""",
                       (sid, pid, inicio, pac["PacienteID"], pac["PacienteNome"], pac["PacienteTelefone"],
                        p["id"], p["nome"], lado, med["MedicoCod"], med["MedicoNome"], med["MedicoConselho"],
                        cod_conv, nome_conv,
                        datetime.combine(data_cir, datetime.min.time()) if data_cir else None,
                        marca, origem, obs, "Conduta cirúrgica indicada após avaliação.",
                        p["cid"].replace(".", ""), p["id"]))

        # Histórico de etapas + comentários
        ultimo_hist = None
        for status, quando in zip(caminho, datas):
            dc.execute("SET @usuario_id = %s", (rnd.choice(equipe),))
            dc.execute("""INSERT INTO autorizacaostatushistorico (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                          VALUES (%s,%s,NULL,%s,0)""", (sid, status, quando))
            ultimo_hist = dc.lastrowid
            n_hist += 1
            if status in COMENTARIOS and rnd.random() < 0.75:
                dc.execute("""INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro)
                              VALUES (%s,%s,%s,%s)""",
                           (ultimo_hist, rnd.choice(equipe), rnd.choice(COMENTARIOS[status]),
                            quando + timedelta(minutes=rnd.randint(5, 240))))
                n_coment += 1
        dc.execute("""INSERT INTO autorizacao (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                      VALUES (%s,%s,%s,%s,NULL)""", (sid, ultimo_hist, final, datas[-1]))

        # Vínculos (orientador/autorizador) e números da operadora
        if marca == D.OFTALMO:   # Geral não tem orientador vinculado (Fluxo Geral)
            dc.execute("INSERT INTO solicitacao_vinculos (SolicitacaoID, Tipo, OrientadorID, Ativo, DataHoraInicio) "
                       "VALUES (%s,'orientador',%s,1,%s)", (sid, rnd.choice([1, 2]), inicio))
        if 6 in caminho or final in (22,):
            dc.execute("INSERT INTO solicitacao_vinculos (SolicitacaoID, Tipo, AutorizadorID, Ativo, DataHoraInicio) "
                       "VALUES (%s,'autorizador',%s,1,%s)", (sid, rnd.choice([1, 2]), datas[1] if len(datas) > 1 else inicio))
            if cod_conv != 3:
                autorizado = any(s in caminho for s in (9, 12, 14, 15, 39))
                dc.execute("""INSERT INTO solicitacao_operadora (SolicitacaoID, NumeroPedido, NumeroAutorizacao,
                                     AtualizadoEm, AtualizadoPor) VALUES (%s,%s,%s,%s,'Demonstração')""",
                           (sid, str(20600000 + n * 37), str(880000 + n * 13) if autorizado else None, datas[-1]))

        # Consulta com o orientador. A realizada já sai carimbada (DevolvidoEm):
        # sem isso retorno_agenda.aplicar a empurraria de novo para Documentação.
        if final not in (1, 22, 23):
            consulta = datas[1] if len(datas) > 1 else inicio
            dc.execute("SET @usuario_id = %s", (usuarios["demo.orientador"],))
            dc.execute("""INSERT INTO agendamentos (SolicitacaoID, OrientadorID, DataAgendamento, StatusAgendamento,
                                  Lateralidade, DevolvidoEm, DevolvidoMotivo) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                       (sid, 1, consulta, "Não compareceu" if final == 18 else "Realizado", lado,
                        consulta + timedelta(hours=1), "falta" if final == 18 else "concluido"))
        elif final == 1 and rnd.random() < 0.5:
            # Recebidas com consulta marcada: enchem a Agenda de orientação dos próximos dias.
            dia = hoje + timedelta(days=rnd.choice([0, 0, 1, 2, 3, 4]))
            while dia.weekday() >= 5:
                dia += timedelta(days=1)
            hora = datetime.combine(dia, datetime.min.time()).replace(hour=rnd.choice([8, 9, 10, 14, 15]),
                                                                       minute=rnd.choice([0, 30]))
            dc.execute("SET @usuario_id = %s", (usuarios["demo.recepcao"],))
            dc.execute("""INSERT INTO agendamentos (SolicitacaoID, OrientadorID, DataAgendamento, StatusAgendamento,
                                  Lateralidade) VALUES (%s,%s,%s,'Agendado',%s)""",
                       (sid, rnd.choice([1, 2]), max(hora, agora + timedelta(hours=1)), lado))

        # Aviso de cirurgia (o "MV" da demo) para o mapa cirúrgico
        if data_cir:
            sala = (rnd.choice([1, 2]) if area == "oftalmo" else rnd.choice([3, 4]))
            minutos = max(p["min"] for p in procs) + (15 if len(procs) > 1 else 0)
            chave = (data_cir, sala)
            hora = salas_dia.get(chave, datetime.combine(data_cir, datetime.min.time()).replace(hour=7))
            salas_dia[chave] = hora + timedelta(minutes=minutos + 15)
            situ = {14: "G", 15: "R", 16: "C", 18: "C"}[final]
            dc.execute("""INSERT INTO demo_aviso (SolicitacaoID, CdPaciente, Paciente, Sala, Inicio, Minutos, Situacao,
                              CirurgiaoCod, Cirurgiao, CRM, Anestesista, Procedimentos, CdConvenio, Convenio, Obs,
                              Atendimento)
                          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                       (sid, pac["PacienteID"], pac["PacienteNome"], sala, hora, minutos, situ, med["MedicoCod"],
                        med["MedicoNome"], med["MedicoConselho"], rnd.choice(D.ANESTESISTAS),
                        " + ".join(p["nome"] for p in procs), cod_conv, nome_conv,
                        f"{procs[0]['nome'][:40]} {lado or ''}".strip(), 500000 + n if final == 15 else None))
            cd = dc.lastrowid
            n_aviso += 1
            dc.execute("INSERT INTO avisos_sga (CdAviso, SolicitacaoID, CriadoEm, CriadoPor) VALUES (%s,%s,%s,%s)",
                       (cd, sid, datas[-2] if len(datas) > 1 else inicio, "AUTORIZADOR DEMO"))
            dc.execute("UPDATE solicitacoes SET CIR_HoraIni = %s, CIR_HoraFim = %s WHERE SolicitacaoID = %s",
                       (hora.strftime("%H:%M"), (hora + timedelta(minutes=minutos)).strftime("%H:%M"), sid))

    # Exames pedidos pelo médico (fila de exames) ---------------------------
    dc.execute("SELECT CodigoExame, NomeExame FROM exames_catalogo WHERE TipoExame = 'IMAGEM' LIMIT 40")
    exames = dc.fetchall() or [("244", "CAMPIMETRIA COMPUTADORIZADA MONOCULAR")]
    n_ex = 0
    for k in range(45):
        pac = rnd.choice(D.PACIENTES)
        med = rnd.choice([m for m in D.MEDICOS if m["area"] == "oftalmo"])
        cod_conv, nome_conv, _ = rnd.choice(conv_peso)
        cod, nome = rnd.choice(exames)
        quando = agora - timedelta(days=rnd.randint(0, 35), hours=rnd.randint(0, 9))
        status = rnd.choices([1, 6, 9, 35, 2, 27, 7, 11], [8, 5, 6, 5, 5, 6, 2, 1])[0]
        dc.execute("""INSERT INTO solicitacoes_exames (TipoExame, PedidoID, PedidoItemID, DataSolicitacao, PacienteID,
                          PacienteNome, PacienteTelefone, CodigoExame, NomeExame, Lateralidade, MedicoCod, MedicoNome,
                          ConvenioCod, ConvenioNome, StatusID, Marca, Origem, OrigemPedido, EstadoPrescricao)
                      VALUES ('IMAGEM',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'MV','prescricao_pep','aberta')""",
                   (f"PM-7{k:04d}", f"PM-8{k:04d}", quando, pac["PacienteID"], pac["PacienteNome"],
                    pac["PacienteTelefone"], cod, nome, rnd.choice(["OD", "OE", "AO"]), med["MedicoCod"],
                    med["MedicoNome"], cod_conv, nome_conv, status, D.OFTALMO))
        n_ex += 1

    # Lembretes e pendências na tela do autorizador --------------------------
    dc.execute("SELECT SolicitacaoID FROM autorizacao WHERE StatusID IN (6, 7) ORDER BY SolicitacaoID LIMIT 4")
    for (sid,) in dc.fetchall():
        dc.execute("""INSERT INTO lembretes_autorizacao (UsuarioID, SolicitacaoID, DataHora, Mensagem, Concluido, DataCriacao)
                      VALUES (%s,%s,%s,%s,0,%s)""",
                   (usuarios["demo.autorizador"], sid, agora + timedelta(hours=rnd.randint(1, 30)),
                    "Ligar para o convênio e cobrar retorno.", agora))
    demo.commit()
    print(f"guias: {len(finais)} · histórico: {n_hist} · comentários: {n_coment} · avisos: {n_aviso} · exames: {n_ex}")
    print(f"usuários: {', '.join(u[0] for u in D.USUARIOS)} (senha {D.SENHA_DEMO})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--so-dados", action="store_true", help="não recria a estrutura, só os dados fictícios")
    args = ap.parse_args()
    demo = conectar_demo()
    if not args.so_dados:
        prod = conectar_producao()
        try:
            prod.cursor().execute("SET SESSION TRANSACTION READ ONLY")
            recriar_estrutura(prod, demo)
        finally:
            prod.close()
    semear(demo)
    demo.close()


if __name__ == "__main__":
    main()
