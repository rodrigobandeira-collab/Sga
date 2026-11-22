"""
Sincronizador de exames do MV para o SGC (Modo Exames).

Faz duas coisas, independentes:

  --catalogo    atualiza `exames_catalogo` com os exames que já foram solicitados no
                MV, para a equipe marcar quais exigem autorização, e espelha
                `convenios` a partir de DBAMV.CONVENIO. Não mexe em
                RequerAutorizacao nem em exames_catalogo_convenio — essas são
                da equipe.

  (padrão)      importa as solicitações de exame PEDIDAS PELO MÉDICO (prescrição
                no PEP; o lançado direto pela recepção fica de fora), mas só quando o exame está
                marcado como RequerAutorizacao E o convênio do pedido está entre
                os convênios definidos para ele. Sem nada marcado, não importa
                nada — é o filtro que segura o volume (≈11 mil itens por ano
                contra 21 de cirurgia).

Uso:
    python sincronizar_exames_mv.py --catalogo        # atualiza o catálogo
    python sincronizar_exames_mv.py                   # importa as solicitações
    python sincronizar_exames_mv.py --daemon          # a cada MV_SYNC_INTERVAL segundos
    python sincronizar_exames_mv.py --desde 2026-01-01
    python sincronizar_exames_mv.py --dry-run

Pré-requisitos: `Script/criar_modo_exames.sql` e
`Script/exames_catalogo_convenios.sql`.
"""
import argparse
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

load_dotenv(BASE_DIR / ".env")

from conexao_mv import fetch_all  # noqa: E402  (precisa do .env carregado antes)

SQL_CATALOGO = BASE_DIR / "queries" / "mv" / "04_catalogo_exames.sql"
SQL_SOLICITACOES = BASE_DIR / "queries" / "mv" / "05_solicitacao_exames_pep.sql"
SQL_CONVENIOS = BASE_DIR / "queries" / "mv" / "06_convenios.sql"
SQL_DEMANDA = BASE_DIR / "queries" / "mv" / "07_demanda_exames.sql"
# Exames que nascem na PRESCRIÇÃO do PEP e nunca viram pedido. Ver o
# cabeçalho da consulta: sem ela, o que o médico pede por "Solicitação de
# Exame" no Registro Médico fica invisível para o SGC.
SQL_PRESCRICAO = BASE_DIR / "queries" / "mv" / "08_solicitacao_exames_prescricao.sql"

# Mesma marca das cirurgias: o MV não tem esse conceito, e é a marca que governa o
# acesso às telas do SGC.
MARCA_PADRAO = os.getenv("MV_MARCA_PADRAO", "MAX DAY OFTALMO")

STATUS_INICIAL = 1
# Exame que NÃO exige autorização entra na fila de agendamento (rotina separada),
# no status "Para Agendar" (35) — não passa pelo fluxo de autorização.
STATUS_PARA_AGENDAR = 35
# Exame já feito no MV. O desfecho vem de lá, como o da cirurgia: não é etapa
# que alguém move na tela, é fato consumado no hospital.
STATUS_REALIZADO = 27


def _importar_prescricao():
    """Trazer também os exames pedidos por prescrição do PEP?

    Nasce LIGADA: é o fluxo acordado — tudo que é solicitação de exame entra no
    SGC, venha do pedido da recepção ou da prescrição do médico. A chave existe
    para desligar rápido se o volume surpreender, sem precisar de deploy.
    """
    return os.getenv("SGC_IMPORTAR_PRESCRICAO", "1").strip().lower() in ("1", "true", "sim", "on")


def _incluir_teste():
    """Trazer também o paciente TESTE do cadastro do MV?

    Nasce desligado. Existe para ensaiar o fluxo inteiro — pedido, fila,
    agendamento — sem usar o dado de um paciente de verdade. Ligar em produção
    por engano só faz aparecer o TESTE nas telas; desligar o tira na rodada
    seguinte, porque o filtro vale na leitura e não no que já foi gravado.
    """
    return os.getenv("SGC_IMPORTAR_TESTE", "0").strip().lower() in ("1", "true", "sim", "on")


def log(msg):
    """Escreve só na saída padrão; o arquivo é responsabilidade do serviço."""
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def registrar_heartbeat(origem, intervalo):
    """Marca em `sync_status` quando este sincronizador rodou (última/próxima na
    tela). Falha aqui é só aviso — não pode derrubar o sincronizador."""
    try:
        conn = get_mysql_connection()
        cur = conn.cursor()
        cur.execute("""INSERT INTO sync_status (Origem, UltimaExecucao, IntervaloSeg)
                       VALUES (%s, NOW(), %s)
                       ON DUPLICATE KEY UPDATE UltimaExecucao = NOW(), IntervaloSeg = VALUES(IntervaloSeg)""",
                    (origem, intervalo))
        conn.commit()
        cur.close(); conn.close()
    except Exception as e:
        log(f"[aviso] heartbeat {origem} falhou: {e}")


def get_mysql_connection():
    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", ""),
        database=os.getenv("MYSQL_DB") or os.getenv("MYSQL_DATABASE", "gestaocirurgias"),
        connection_timeout=15,
        autocommit=False,
    )


def _texto(valor, limite=None):
    if valor is None:
        return None
    s = str(valor).strip()
    if not s:
        return None
    return s[:limite] if limite else s


# ---------------------------------------------------------------- catálogo

SQL_UPSERT_CATALOGO = """
INSERT INTO exames_catalogo
    (TipoExame, CodigoExame, NomeExame, CodigoFaturamento, GrupoCod, GrupoNome,
     QtdSolicitacoes, UltimaSolicitacao)
VALUES (%(TipoExame)s, %(CodigoExame)s, %(NomeExame)s, %(CodigoFaturamento)s,
        %(GrupoCod)s, %(GrupoNome)s, %(QtdSolicitacoes)s, %(UltimaSolicitacao)s)
ON DUPLICATE KEY UPDATE
    NomeExame         = VALUES(NomeExame),
    CodigoFaturamento = VALUES(CodigoFaturamento),
    GrupoCod          = VALUES(GrupoCod),
    GrupoNome         = VALUES(GrupoNome),
    QtdSolicitacoes   = VALUES(QtdSolicitacoes),
    UltimaSolicitacao = VALUES(UltimaSolicitacao)
"""
# RequerAutorizacao fica fora do UPDATE: é a marcação da equipe, o MV não opina.

SQL_UPSERT_CONVENIO = """
INSERT INTO convenios (ConvenioCod, ConvenioNome, Ativo)
VALUES (%(ConvenioCod)s, %(ConvenioNome)s, %(Ativo)s)
ON DUPLICATE KEY UPDATE
    ConvenioNome = VALUES(ConvenioNome),
    Ativo        = VALUES(Ativo)
"""


def atualizar_convenios(dry_run=False):
    """Espelha DBAMV.CONVENIO na tabela local, para a tela de catálogo listar
    os convênios sem depender do Oracle."""
    sql = SQL_CONVENIOS.read_text(encoding="utf-8").rstrip().rstrip(";")
    log("Lendo convênios do MV...")
    linhas = fetch_all(sql)
    ativos = sum(1 for l in linhas if l["ATIVO"])
    log(f"{len(linhas)} convênios ({ativos} ativos).")

    if dry_run:
        return len(linhas), 0

    conn = get_mysql_connection()
    cur = conn.cursor()
    gravados = 0
    try:
        for l in linhas:
            cur.execute(SQL_UPSERT_CONVENIO, {
                "ConvenioCod": l["CONVENIOCOD"],
                "ConvenioNome": _texto(l["CONVENIONOME"], 150) or f"Convênio {l['CONVENIOCOD']}",
                "Ativo": 1 if l["ATIVO"] else 0,
            })
            if cur.rowcount:
                gravados += 1
        conn.commit()
        log(f"OK: {gravados} convênio(s) gravados.")
        return len(linhas), gravados
    except Exception as e:
        conn.rollback()
        log(f"ERRO ao gravar convênios: {e}")
        raise
    finally:
        cur.close()
        conn.close()


# Quantos exames o catálogo recebe do MV, do mais pedido para o menos.
# O MV tem centenas de exames já solicitados alguma vez, e trazer todos enche a
# tela de configuração com coisas que ninguém pede: a equipe tem de achar, no
# meio de 380 linhas, as que precisa marcar. A demanda é muito concentrada —
# medido neste hospital: os 50 mais pedidos são 89% dos pedidos, os 150 são
# 97,7%. O resto é cauda longa.
#
# SGC_CATALOGO_TOP=0 traz todos, para quando se quiser o catálogo inteiro.
CATALOGO_TOP_PADRAO = 150


def _exames_configurados(cur):
    """Os que a equipe já ajustou. Entram sempre, estejam no ranking ou não.

    Sem isto, um exame configurado e pouco pedido cairia do ranking e pararia de
    receber nome, grupo e contagem — congelado no que era no dia em que saiu, sem
    ninguém perceber. Trabalho de configuração não se perde por falta de volume.
    """
    cur.execute("""
        SELECT DISTINCT e.TipoExame, e.CodigoExame
          FROM exames_catalogo e
          LEFT JOIN exames_catalogo_convenio ec
                 ON ec.ExameCatalogoID = e.ExameCatalogoID
         WHERE e.RequerAutorizacao = 1
            OR e.AgendaSetor IS NOT NULL
            OR ec.ExameCatalogoID IS NOT NULL
    """)
    configurados = {(r[0], str(r[1])) for r in cur.fetchall()}
    # Desligado do fluxo também é configuração da equipe.
    return configurados | _fora_do_fluxo(cur)


def _fora_do_fluxo(cur):
    """(TipoExame, CodigoExame) desligados no catálogo — pelo exame ou pelo grupo
    de procedimento (app/utils/exames_fluxo.py). Antes de a tela criar a coluna e
    a tabela, nada está desligado."""
    cur.execute("SHOW COLUMNS FROM exames_catalogo LIKE 'NoFluxo'")
    if not cur.fetchall():
        return set()
    cur.execute("SHOW TABLES LIKE 'exames_grupos_fluxo'")
    grupos = ("OR e.GrupoNome IN (SELECT GrupoNome FROM exames_grupos_fluxo WHERE NoFluxo = 0)"
              if cur.fetchall() else "")
    cur.execute(f"SELECT e.TipoExame, e.CodigoExame FROM exames_catalogo e WHERE e.NoFluxo = 0 {grupos}")
    return {(r[0], str(r[1])) for r in cur.fetchall()}


def _recortar_por_ranking(linhas, configurados, topo):
    """Os `topo` mais pedidos, mais tudo o que já está configurado."""
    if topo <= 0:
        return linhas, 0
    # A consulta já vem ordenada por quantidade (ORDER BY 7 DESC), mas ordenar
    # aqui também deixa a regra explícita e imune a uma mudança na consulta.
    ordenadas = sorted(linhas, key=lambda l: l["QTDSOLICITACOES"] or 0, reverse=True)
    escolhidas, vistos = [], set()
    for n, l in enumerate(ordenadas):
        chave = (l["TIPOEXAME"], str(l["CODIGOEXAME"]))
        if n < topo or chave in configurados:
            escolhidas.append(l)
            vistos.add(chave)
    return escolhidas, len(linhas) - len(escolhidas)


def atualizar_catalogo(dry_run=False):
    sql = SQL_CATALOGO.read_text(encoding="utf-8").rstrip().rstrip(";")
    log("Lendo o catálogo de exames solicitados no MV...")
    linhas = fetch_all(sql)
    log(f"{len(linhas)} exames distintos encontrados.")

    topo = int(os.getenv("SGC_CATALOGO_TOP", str(CATALOGO_TOP_PADRAO)))
    conn_cfg = get_mysql_connection()
    cur_cfg = conn_cfg.cursor()
    try:
        configurados = _exames_configurados(cur_cfg)
    finally:
        cur_cfg.close(); conn_cfg.close()
    linhas, fora = _recortar_por_ranking(linhas, configurados, topo)
    if fora:
        log(f"Ranking: ficam os {topo} mais pedidos e os já configurados "
            f"({len(configurados)}) — {len(linhas)} no catálogo, {fora} de fora.")

    if dry_run:
        for l in linhas[:20]:
            log(f"  [dry-run] {l['TIPOEXAME']:<11} {l['CODIGOEXAME']:<7} "
                f"{str(l['NOMEEXAME'])[:44]:<44} {l['QTDSOLICITACOES']} pedidos")
        return len(linhas), 0

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        for l in linhas:
            cur.execute(SQL_UPSERT_CATALOGO, {
                "TipoExame": l["TIPOEXAME"],
                "CodigoExame": str(l["CODIGOEXAME"]),
                "NomeExame": _texto(l["NOMEEXAME"], 255) or "(sem nome)",
                "CodigoFaturamento": _texto(l["CODIGOFATURAMENTO"], 20),
                "GrupoCod": l.get("GRUPOCOD"),
                "GrupoNome": _texto(l.get("GRUPONOME"), 120),
                "QtdSolicitacoes": l["QTDSOLICITACOES"] or 0,
                "UltimaSolicitacao": l["ULTIMASOLICITACAO"],
            })
        conn.commit()
        cur.execute("SELECT COUNT(*) FROM exames_catalogo WHERE RequerAutorizacao = 1")
        marcados = cur.fetchone()[0]
        log(f"OK: catálogo atualizado. {marcados} exame(s) marcados como exigindo autorização.")
        return len(linhas), marcados
    except Exception as e:
        conn.rollback()
        log(f"ERRO ao atualizar catálogo: {e}")
        raise
    finally:
        cur.close()
        conn.close()


SQL_UPSERT_DEMANDA = """
INSERT INTO exames_demanda (TipoExame, CodigoExame, ConvenioCod, DataPedido, Qtd)
VALUES (%(TipoExame)s, %(CodigoExame)s, %(ConvenioCod)s, %(DataPedido)s, %(Qtd)s)
ON DUPLICATE KEY UPDATE Qtd = VALUES(Qtd)
"""


SQL_UPSERT_DEMANDA_ITEM = """
INSERT INTO exames_demanda_itens (
    TipoExame, PedidoID, PedidoItemID, DataSolicitacao,
    PacienteID, PacienteNome, PacienteTelefone,
    CodigoExame, NomeExame, Lateralidade,
    MedicoCod, MedicoNome, ConvenioCod, ConvenioNome,
    Atendimento, Realizado, DataRealizacao, SenhaAutorizacao,
    PrescricaoItemID, OrigemPedido, EstadoPrescricao
) VALUES (
    %(TipoExame)s, %(PedidoID)s, %(PedidoItemID)s, %(DataSolicitacao)s,
    %(PacienteID)s, %(PacienteNome)s, %(PacienteTelefone)s,
    %(CodigoExame)s, %(NomeExame)s, %(Lateralidade)s,
    %(MedicoCod)s, %(MedicoNome)s, %(ConvenioCod)s, %(ConvenioNome)s,
    %(Atendimento)s, %(Realizado)s, %(DataRealizacao)s, %(SenhaAutorizacao)s,
    %(PrescricaoItemID)s, %(OrigemPedido)s, %(EstadoPrescricao)s
)
ON DUPLICATE KEY UPDATE
    DataSolicitacao  = VALUES(DataSolicitacao),
    PacienteID       = VALUES(PacienteID),
    PacienteNome     = VALUES(PacienteNome),
    PacienteTelefone = VALUES(PacienteTelefone),
    NomeExame        = VALUES(NomeExame),
    Lateralidade     = VALUES(Lateralidade),
    MedicoCod        = VALUES(MedicoCod),
    MedicoNome       = VALUES(MedicoNome),
    ConvenioCod      = VALUES(ConvenioCod),
    ConvenioNome     = VALUES(ConvenioNome),
    Atendimento      = VALUES(Atendimento),
    Realizado        = VALUES(Realizado),
    DataRealizacao   = VALUES(DataRealizacao),
    SenhaAutorizacao = VALUES(SenhaAutorizacao),
    PrescricaoItemID = VALUES(PrescricaoItemID),
    OrigemPedido     = VALUES(OrigemPedido),
    EstadoPrescricao = VALUES(EstadoPrescricao)
"""


def _garantir_coluna_estado(cur, tabela):
    """EstadoPrescricao (finalizada/aberta) e OrigemPedido na tabela pedida.

    Idempotente, e no sincronizador pelo mesmo motivo das outras: é ele quem
    grava, e coluna faltando derruba a rodada inteira.
    """
    cur.execute(f"SHOW COLUMNS FROM {tabela} LIKE 'EstadoPrescricao'")
    if not cur.fetchone():
        cur.execute(f"ALTER TABLE {tabela} ADD COLUMN EstadoPrescricao VARCHAR(12) NULL")
        log(f"OK: {tabela} ganhou EstadoPrescricao.")
    cur.execute(f"SHOW COLUMNS FROM {tabela} LIKE 'OrigemPedido'")
    if not cur.fetchone():
        cur.execute(f"ALTER TABLE {tabela} ADD COLUMN OrigemPedido VARCHAR(16) NULL")
        log(f"OK: {tabela} ganhou OrigemPedido.")
    else:
        # 'prescricao_pep' tem 14 caracteres e não cabia no VARCHAR(12) original.
        cur.execute(f"ALTER TABLE {tabela} MODIFY COLUMN OrigemPedido VARCHAR(16) NULL")


def _garantir_colunas_origem(cur):
    """Colunas da origem do item no espelho. Idempotente.

    Vive no sincronizador, e não numa migração à parte, porque é ele quem grava
    os valores: se a coluna não existir quando a primeira leva chegar, a rodada
    inteira falha por erro de SQL.
    """
    cur.execute("SHOW COLUMNS FROM exames_demanda_itens LIKE 'OrigemPedido'")
    if cur.fetchone():
        return
    cur.execute("""ALTER TABLE exames_demanda_itens
                     ADD COLUMN PrescricaoItemID BIGINT NULL,
                     ADD COLUMN OrigemPedido VARCHAR(16) NULL,
                     ADD INDEX idx_demanda_origem (OrigemPedido)""")
    log("OK: exames_demanda_itens ganhou PrescricaoItemID e OrigemPedido.")


def atualizar_demanda_itens(desde, dry_run=False):
    """Espelha em `exames_demanda_itens` TODO pedido de exame do PEP na janela.

    É a mesma consulta da importação (05), mas sem o filtro de marcação: aqui
    entra o que o SGC importa e também o que ele deixa de fora. É o que a tela
    "Todas as solicitações" mostra, paciente a paciente.

    Reprocessar a mesma janela não duplica (chave TipoExame + PedidoItemID) e
    atualiza o que mudou no MV — senha, realização, troca de convênio.
    """
    binds = {"dt_inicio": desde, "incluir_teste": 1 if _incluir_teste() else 0}
    sql = SQL_SOLICITACOES.read_text(encoding="utf-8").rstrip().rstrip(";")
    log(f"Lendo o detalhe das solicitações de exame desde {desde:%d/%m/%Y}...")
    linhas = fetch_all(sql, binds)
    log(f"{len(linhas)} itens de pedido na janela.")
    linhas += _linhas_prescricao(binds)

    if dry_run:
        for l in linhas[:15]:
            r = montar_registro(l)
            log(f"  [dry-run] {r['TipoExame']:<11} {r['PedidoID']}/{r['PedidoItemID']} "
                f"{r['PacienteNome'][:26]:<26} {r['NomeExame'][:34]}")
        return len(linhas)

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        _garantir_colunas_origem(cur)
        _garantir_coluna_estado(cur, "exames_demanda_itens")
        for l in linhas:
            r = montar_registro(l)
            # StatusID/Marca/Origem são da fila de trabalho, não do espelho.
            for campo in ("StatusID", "Marca", "Origem"):
                r.pop(campo, None)
            cur.execute(SQL_UPSERT_DEMANDA_ITEM, r)
        conn.commit()
        log(f"OK: detalhe da demanda atualizado ({len(linhas)} itens).")
        return len(linhas)
    except Exception as e:
        conn.rollback()
        log(f"ERRO ao atualizar o detalhe da demanda: {e}")
        raise
    finally:
        cur.close()
        conn.close()


def atualizar_demanda(desde, dry_run=False):
    """Recarrega a demanda de exames (pedido por dia e convênio) desde uma data.

    Alimenta a tela "Exames não trazidos". A leitura é sempre uma janela: o
    UPSERT regrava a quantidade do dia, então reprocessar o mesmo período não
    duplica nada e corrige pedidos lançados com atraso no PEP.
    """
    sql = SQL_DEMANDA.read_text(encoding="utf-8").rstrip().rstrip(";")
    log(f"Lendo a demanda de exames desde {desde:%d/%m/%Y}...")
    linhas = fetch_all(sql, {"dt_inicio": desde})
    log(f"{len(linhas)} combinações (exame x convênio x dia) encontradas.")

    if dry_run:
        for l in linhas[:15]:
            log(f"  [dry-run] {l['TIPOEXAME']:<11} exame {l['CODIGOEXAME']:<7} "
                f"convênio {l['CONVENIOCOD']:<5} {l['DATAPEDIDO']:%d/%m/%Y} -> {l['QTD']}")
        return len(linhas)

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        for l in linhas:
            cur.execute(SQL_UPSERT_DEMANDA, {
                "TipoExame": l["TIPOEXAME"],
                "CodigoExame": str(l["CODIGOEXAME"]),
                "ConvenioCod": l["CONVENIOCOD"] or 0,
                "DataPedido": l["DATAPEDIDO"],
                "Qtd": l["QTD"] or 0,
            })
        conn.commit()
        log(f"OK: demanda atualizada ({len(linhas)} linhas).")
        return len(linhas)
    except Exception as e:
        conn.rollback()
        log(f"ERRO ao atualizar a demanda: {e}")
        raise
    finally:
        cur.close()
        conn.close()


# ---------------------------------------------------------------- solicitações

SQL_UPSERT_SOLICITACAO = """
INSERT INTO solicitacoes_exames (
    TipoExame, PedidoID, PedidoItemID, DataSolicitacao,
    PacienteID, PacienteNome, PacienteTelefone,
    CodigoExame, NomeExame, Lateralidade,
    MedicoCod, MedicoNome, ConvenioCod, ConvenioNome,
    Atendimento, Realizado, DataRealizacao, SenhaAutorizacao,
    StatusID, Marca, Origem, OrigemPedido, EstadoPrescricao
) VALUES (
    %(TipoExame)s, %(PedidoID)s, %(PedidoItemID)s, %(DataSolicitacao)s,
    %(PacienteID)s, %(PacienteNome)s, %(PacienteTelefone)s,
    %(CodigoExame)s, %(NomeExame)s, %(Lateralidade)s,
    %(MedicoCod)s, %(MedicoNome)s, %(ConvenioCod)s, %(ConvenioNome)s,
    %(Atendimento)s, %(Realizado)s, %(DataRealizacao)s, %(SenhaAutorizacao)s,
    %(StatusID)s, %(Marca)s, %(Origem)s, %(OrigemPedido)s, %(EstadoPrescricao)s
)
ON DUPLICATE KEY UPDATE
    PacienteNome     = VALUES(PacienteNome),
    PacienteTelefone = VALUES(PacienteTelefone),
    NomeExame        = VALUES(NomeExame),
    MedicoCod        = VALUES(MedicoCod),
    MedicoNome       = VALUES(MedicoNome),
    ConvenioCod      = VALUES(ConvenioCod),
    ConvenioNome     = VALUES(ConvenioNome),
    Atendimento      = VALUES(Atendimento),
    Realizado        = VALUES(Realizado),
    DataRealizacao   = VALUES(DataRealizacao),
    SenhaAutorizacao = VALUES(SenhaAutorizacao),
    OrigemPedido     = VALUES(OrigemPedido),
    EstadoPrescricao = VALUES(EstadoPrescricao)
"""
# StatusID, Marca e Observacao ficam fora do UPDATE: são o trabalho da equipe no SGC.


def _linhas_prescricao(binds):
    """Itens de exame que estão só na prescrição do PEP.

    Vêm com PedidoID/PedidoItemID prefixados com 'PM-' (ver a consulta 08), o
    que os mantém separados dos pedidos no mesmo espelho e na mesma fila. Dali
    em diante seguem as mesmas regras: catálogo, convênio, autorização.
    """
    if not _importar_prescricao():
        return []
    try:
        sql = SQL_PRESCRICAO.read_text(encoding="utf-8").rstrip().rstrip(";")
        linhas = fetch_all(sql, binds)
    except Exception as e:
        # Falha aqui não pode derrubar a importação do que já funciona.
        log(f"AVISO: não foi possível ler as prescrições: {e}")
        return []
    log(f"{len(linhas)} itens de exame vindos de PRESCRIÇÃO do PEP.")
    return linhas


def montar_registro(linha, status=STATUS_INICIAL):
    paciente_id = linha["PACIENTEID"]
    return {
        "TipoExame": linha["TIPOEXAME"],
        "PedidoID": str(linha["PEDIDOID"]),
        "PedidoItemID": str(linha["PEDIDOITEMID"]),
        "DataSolicitacao": linha["DATASOLICITACAO"],
        "PacienteID": str(paciente_id).zfill(6) if paciente_id is not None else None,
        "PacienteNome": _texto(linha["PACIENTENOME"], 255) or "",
        "PacienteTelefone": _texto(linha["PACIENTETELEFONE"], 50),
        "CodigoExame": str(linha["CODIGOEXAME"]),
        "NomeExame": _texto(linha["NOMEEXAME"], 255) or "",
        "Lateralidade": _texto(linha["LATERALIDADE"], 30),
        "MedicoCod": linha["MEDICOCOD"],
        "MedicoNome": _texto(linha["MEDICONOME"], 255),
        "ConvenioCod": linha["CONVENIOCOD"],
        "ConvenioNome": _texto(linha["CONVENIONOME"], 255),
        "Atendimento": linha["ATENDIMENTO"],
        "Realizado": _texto(linha["REALIZADO"], 1),
        "DataRealizacao": linha["DATAREALIZACAO"],
        "SenhaAutorizacao": _texto(linha["SENHAAUTORIZACAO"], 50),
        # De onde o ITEM veio: prescrição do médico no PEP ou lançado direto no
        # pedido, pela recepção. É o único campo que separa os dois — o médico
        # fica no cabeçalho do pedido e todo item o herda, inclusive os
        # acrescentados depois. Ver o comentário em queries/mv/05.
        "PrescricaoItemID": linha.get("PRESCRICAOITEMID"),
        # Três origens, e elas dizem coisas diferentes:
        #   prescricao_pep  veio da prescrição e AINDA não é pedido no MV
        #   prescricao      é pedido, e nasceu de uma prescrição
        #   direto          é pedido lançado direto, pela recepção
        "OrigemPedido": ("prescricao_pep" if linha.get("ESTADOPRESCRICAO")
                         else ("prescricao" if linha.get("PRESCRICAOITEMID") else "direto")),
        "EstadoPrescricao": linha.get("ESTADOPRESCRICAO"),
        "StatusID": status,
        "Marca": MARCA_PADRAO,
        "Origem": "MV",
    }


def sincronizar(desde, dry_run=False):
    conn = get_mysql_connection()
    cur = conn.cursor()
    # A exigência vale por convênio: a flag diz que o exame é controlado, as
    # linhas de exames_catalogo_convenio dizem para quem. Exame marcado sem
    # nenhum convênio não exige autorização de ninguém, e o INNER JOIN o
    # descarta — é o que a equipe escolheu ao configurar a regra.
    # O convênio ainda precisa estar ligado em Configurações > Convênios. Sem
    # este JOIN, um convênio desmarcado sumia das telas mas continuava sendo
    # importado a cada 5 minutos — e voltava sozinho depois de qualquer limpeza.
    cur.execute("""
        SELECT e.TipoExame, e.CodigoExame, c.ConvenioCod
          FROM exames_catalogo e
          JOIN exames_catalogo_convenio c ON c.ExameCatalogoID = e.ExameCatalogoID
          JOIN convenios cv ON cv.ConvenioCod = c.ConvenioCod
                           AND cv.TrazerSolicitacoes = 1
         WHERE e.RequerAutorizacao = 1
    """)
    marcados = {(t, str(cod), int(conv)) for t, cod, conv in cur.fetchall()}
    fora_do_fluxo = _fora_do_fluxo(cur)

    # Regra do "agendar direto": todo exame que NÃO exige autorização para o
    # convênio do pedido sobe para a fila de agendamento (status Liberada). Não é
    # um marcador próprio — é o complemento da autorização: o que não está em
    # `marcados` (para aquele convênio) e é de convênio ativo entra para agendar.
    cur.execute("SELECT ConvenioCod FROM convenios WHERE TrazerSolicitacoes = 1")
    convenios_ativos = {int(r[0]) for r in cur.fetchall() if r[0] is not None}

    # Só para a mensagem: exames marcados que ficaram sem convênio nenhum não
    # importam nada, e isso é fácil de confundir com "o sincronizador quebrou".
    cur.execute("""
        SELECT COUNT(*) FROM exames_catalogo e
         WHERE e.RequerAutorizacao = 1
           AND NOT EXISTS (SELECT 1 FROM exames_catalogo_convenio c
                            WHERE c.ExameCatalogoID = e.ExameCatalogoID)
    """)
    sem_convenio = cur.fetchone()[0]
    cur.close()
    conn.close()

    if sem_convenio:
        log(f"Aviso: {sem_convenio} exame(s) marcados como exigindo autorização "
            f"estão sem convênio e por isso não importam nada. "
            f"Defina os convênios em Exames > Catálogo.")

    if not convenios_ativos:
        log("Nenhum convênio ativo (TrazerSolicitacoes=1) — nada a importar. "
            "Ative convênios em Configurações > Convênios.")
        return 0, 0

    sql = SQL_SOLICITACOES.read_text(encoding="utf-8").rstrip().rstrip(";")
    log(f"Lendo solicitações de exame desde {desde:%d/%m/%Y} "
        f"({len(marcados)} exame+convênio exigem autorização; o resto de convênio "
        f"ativo vai para agendamento)...")
    binds = {"dt_inicio": desde, "incluir_teste": 1 if _incluir_teste() else 0}
    linhas = fetch_all(sql, binds)
    linhas += _linhas_prescricao(binds)
    if _incluir_teste():
        log("Aviso: SGC_IMPORTAR_TESTE=1 — o paciente TESTE do MV está sendo importado.")

    # Roteia cada pedido: exige autorização no convênio -> status inicial (fila de
    # autorização); senão, convênio ativo e ainda não realizado -> "Liberada"
    # (fila de agendamento). Pedido sem convênio, ou de convênio inativo, fica de
    # fora.
    def status_do(l):
        # Só o que o médico pediu: item que nasceu de prescrição no PEP. O que a
        # recepção lança direto no pedido (o exame que o paciente veio fazer)
        # não é solicitação para autorizar/agendar — entrava na fila e a
        # enchia de exame já em realização. O agendamento avulso do SGA grava a
        # própria linha (Origem 'Avulso') e não depende deste filtro.
        if not (l.get("ESTADOPRESCRICAO") or l.get("PRESCRICAOITEMID")):
            return None
        conv = l.get("CONVENIOCOD")
        if conv is None:
            return None
        conv = int(conv)
        tipo, cod = l["TIPOEXAME"], str(l["CODIGOEXAME"])
        # Exame ou grupo desligado no catálogo: não entra na fila.
        if (tipo, cod) in fora_do_fluxo:
            return None
        if (tipo, cod, conv) in marcados:
            return STATUS_INICIAL
        if conv in convenios_ativos and (l.get("REALIZADO") or "").upper() != "S":
            return STATUS_PARA_AGENDAR
        return None

    relevantes = [(l, s) for l in linhas for s in [status_do(l)] if s is not None]
    n_auth = sum(1 for _, s in relevantes if s == STATUS_INICIAL)
    n_dir = sum(1 for _, s in relevantes if s == STATUS_PARA_AGENDAR)
    log(f"{len(linhas)} itens na janela: {n_auth} para autorização, "
        f"{n_dir} para agendar direto (Para Agendar).")

    if dry_run:
        for l, s in relevantes[:20]:
            r = montar_registro(l, s)
            etapa = "autorização" if s == STATUS_INICIAL else "AGENDAR"
            log(f"  [dry-run] [{etapa:<11}] {r['TipoExame']:<11} {r['PedidoID']}/{r['PedidoItemID']} "
                f"{r['PacienteNome'][:26]:<26} {r['NomeExame'][:34]}")
        return len(relevantes), 0

    conn = get_mysql_connection()
    cur = conn.cursor()
    gravados = 0
    try:
        _garantir_coluna_estado(cur, "solicitacoes_exames")
        for l, s in relevantes:
            cur.execute(SQL_UPSERT_SOLICITACAO, montar_registro(l, s))
            if cur.rowcount:
                gravados += 1
        conn.commit()
        log(f"OK: {gravados} solicitação(ões) de exame gravadas.")
        _fechar_realizados(cur, conn, linhas)
        _devolver_cancelados_no_mv(conn)
        return len(relevantes), gravados
    except Exception as e:
        conn.rollback()
        log(f"ERRO: {e}")
        raise
    finally:
        cur.close()
        conn.close()


def _fechar_realizados(cur, conn, linhas):
    """Exame realizado no MV sai da fila de trabalho.

    Duas coisas deixavam exame feito parado em "Para Agendar":

      1. o StatusID ficava fora do UPDATE do upsert — "é o trabalho da equipe
         no SGC". Vale para as etapas que a equipe move; não vale para o
         desfecho, que é fato do hospital, como o da cirurgia;

      2. `status_do` devolve None para exame já realizado, e o item some dos
         `relevantes`. A regra existe para não trazer histórico para a fila —
         mas, para quem JÁ estava nela, ela impedia justamente a atualização
         que o tiraria de lá. O item ficava congelado para sempre.

    Por isso a lista vem do MV (o que a consulta acabou de ler) e não da coluna
    local `Realizado`: essa coluna nunca chega a ser atualizada nesses casos.

    Só mexe em quem já está na fila — nenhum item novo é importado — e só move
    para a frente: quem está em Exame Realizado ou Não Realizado fica onde está.
    """
    feitos = [(l["TIPOEXAME"], str(l["PEDIDOITEMID"]))
              for l in linhas if (l.get("REALIZADO") or "").upper() == "S"]
    if not feitos:
        return 0

    movidos = 0
    # Em blocos: a janela cheia passa de mil itens, e um IN gigante trava.
    for i in range(0, len(feitos), 500):
        bloco = feitos[i:i + 500]
        cond = " OR ".join(["(TipoExame = %s AND PedidoItemID = %s)"] * len(bloco))
        params = [x for par in bloco for x in par]
        cur.execute(f"""
            UPDATE solicitacoes_exames
               SET StatusID = %s, Realizado = 'S'
             WHERE ({cond})
               AND (StatusID IS NULL OR StatusID NOT IN (%s, 36))
        """, [STATUS_REALIZADO] + params + [STATUS_REALIZADO])
        movidos += cur.rowcount
    if movidos:
        conn.commit()
        log(f"OK: {movidos} exame(s) já realizados movidos para 'Exame Realizado'.")
    return movidos


def _devolver_cancelados_no_mv(conn):
    """Exame desmarcado na agenda do MV volta para a fila daqui.

    O cancelamento acontece do lado do MV e nunca chegava até o SGA: a
    solicitação ficava "Agendada" apontando para uma vaga que não existe mais, e
    o paciente sumia da fila sem ter feito o exame. Roda junto da sincronização
    porque é a mesma pergunta — o que mudou no MV desde a última passada.

    Nunca derruba a sincronização: o que ela grava já está gravado, e falhar
    aqui não pode desfazer aquilo.
    """
    try:
        from app.utils import retorno_exame_mv
        cur = conn.cursor(dictionary=True)
        try:
            quantos, descricoes = retorno_exame_mv.aplicar(cur, conn)
        finally:
            cur.close()
        if quantos:
            log(f"OK: {quantos} exame(s) devolvido(s) — cancelados no MV:")
            for d in descricoes:
                log(f"     {d}")
    except Exception as e:
        log(f"AVISO: não deu para checar cancelamentos no MV: {e}")


# ==========================================================================
# DATA DE CORTE — de onde o sistema começa a enxergar
# ==========================================================================
# As janelas são relativas (7 dias, 180 dias), e isso é o certo no dia a dia:
# elas acompanham o calendário sozinhas. Mas na entrada em produção existe um
# marco fixo — "o sistema começa aqui" —, e sem ele a janela de 180 dias traria
# meio ano de pedidos antigos para dentro da operação nova.
#
# SGC_DATA_CORTE=AAAA-MM-DD trava esse chão, e vale para os DOIS
# sincronizadores — exames e cirurgias —, senão o corte limparia uma fila e
# deixaria a outra trazendo o histórico de volta. A janela relativa continua
# valendo e só encurta quando pediria mais para trás que o corte: passado o
# tempo, o corte deixa de ter efeito sozinho, sem ninguém precisar lembrar de
# tirá-lo.
#
# --desde na linha de comando também respeita o corte. Para refazer histórico
# anterior a ele de propósito, limpe a variável naquela execução:
#     SGC_DATA_CORTE= .venv/bin/python sincronizar_exames_mv.py --demanda --desde 2026-01-01
#
# SGC_DATA_CORTE_EXAMES vale só para este sincronizador e, se existir, manda no
# lugar de SGC_DATA_CORTE: os exames entraram em produção depois das cirurgias
# (23/10/2026), e o corte deles não pode esconder solicitação de cirurgia.
def _corte_configurado():
    nome = "SGC_DATA_CORTE_EXAMES" if (os.getenv("SGC_DATA_CORTE_EXAMES") or "").strip() else "SGC_DATA_CORTE"
    valor = (os.getenv(nome) or "").strip()
    if not valor:
        return None
    try:
        return datetime.strptime(valor, "%Y-%m-%d")
    except ValueError:
        log(f"AVISO: {nome}='{valor}' não é uma data AAAA-MM-DD; ignorada.")
        return None


def _nao_antes(desde):
    """A data pedida, nunca antes do corte de produção."""
    corte = _corte_configurado()
    if corte and desde < corte:
        return corte
    return desde


def main():
    ap = argparse.ArgumentParser(description="Sincroniza exames do MV para o SGC.")
    ap.add_argument("--catalogo", action="store_true",
                    help="Atualiza o catálogo de exames em vez de importar solicitações.")
    ap.add_argument("--demanda", action="store_true",
                    help="Atualiza a demanda por dia e convênio (tela de exames não trazidos).")
    ap.add_argument("--desde", help="Data inicial (AAAA-MM-DD).")
    ap.add_argument("--daemon", action="store_true", help="Roda em intervalo fixo.")
    ap.add_argument("--dry-run", action="store_true", help="Mostra o que faria, sem gravar.")
    args = ap.parse_args()

    def janela():
        if args.desde:
            return datetime.strptime(args.desde, "%Y-%m-%d")
        return _nao_antes(
            datetime.now() - timedelta(days=int(os.getenv("MV_SYNC_LOOKBACK_DAYS", "7"))))

    if args.demanda:
        # Padrão de 180 dias: a tela filtra por período, e recarregar meio ano
        # leva segundos. --desde amplia quando se quer refazer o histórico.
        # Padrão de 180 dias para a carga diária; a rodada de meia em meia hora
        # passa MV_DEMANDA_LOOKBACK_DAYS=7, porque reler meio ano a cada 30
        # minutos só para pegar os pedidos de hoje seria desperdício no MV.
        dias = int(os.getenv("MV_DEMANDA_LOOKBACK_DAYS", "180"))
        desde = _nao_antes(datetime.strptime(args.desde, "%Y-%m-%d") if args.desde
                           else datetime.now() - timedelta(days=dias))
        # O detalhe vem junto: as duas telas (resumo por exame e "Todas as
        # solicitações") têm de falar do mesmo período, senão uma mostra pedido
        # que a outra diz não existir.
        atualizar_demanda(desde, dry_run=args.dry_run)
        atualizar_demanda_itens(desde, dry_run=args.dry_run)
        return

    if args.catalogo:
        # Os convênios vêm junto: a tela de catálogo precisa deles para a equipe
        # escolher em quais o exame exige autorização.
        atualizar_convenios(dry_run=args.dry_run)
        atualizar_catalogo(dry_run=args.dry_run)
        return

    intervalo = int(os.getenv("MV_SYNC_INTERVAL", "300"))
    while True:
        try:
            sincronizar(janela(), dry_run=args.dry_run)
            if not args.dry_run:
                registrar_heartbeat("exames", intervalo)
        except Exception:
            if not args.daemon:
                raise
        if not args.daemon:
            break
        time.sleep(intervalo)


if __name__ == "__main__":
    main()
