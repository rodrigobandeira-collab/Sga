"""
Sincronizador de exames do MV para o SGC (Modo Exames).

Faz duas coisas, independentes:

  --catalogo    atualiza `exames_catalogo` com os exames que já foram solicitados no
                MV, para a equipe marcar quais exigem autorização, e espelha
                `convenios` a partir de DBAMV.CONVENIO. Não mexe em
                RequerAutorizacao nem em exames_catalogo_convenio — essas são
                da equipe.

  (padrão)      importa as solicitações de exame, mas só quando o exame está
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

# Mesma marca das cirurgias: o MV não tem esse conceito, e é a marca que governa o
# acesso às telas do SGC.
MARCA_PADRAO = os.getenv("MV_MARCA_PADRAO", "MAX DAY OFTALMO")

STATUS_INICIAL = 1
# Exame que NÃO exige autorização entra na fila de agendamento (rotina separada),
# no status "Para Agendar" (35) — não passa pelo fluxo de autorização.
STATUS_PARA_AGENDAR = 35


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


def atualizar_catalogo(dry_run=False):
    sql = SQL_CATALOGO.read_text(encoding="utf-8").rstrip().rstrip(";")
    log("Lendo o catálogo de exames solicitados no MV...")
    linhas = fetch_all(sql)
    log(f"{len(linhas)} exames distintos encontrados.")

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
    Atendimento, Realizado, DataRealizacao, SenhaAutorizacao
) VALUES (
    %(TipoExame)s, %(PedidoID)s, %(PedidoItemID)s, %(DataSolicitacao)s,
    %(PacienteID)s, %(PacienteNome)s, %(PacienteTelefone)s,
    %(CodigoExame)s, %(NomeExame)s, %(Lateralidade)s,
    %(MedicoCod)s, %(MedicoNome)s, %(ConvenioCod)s, %(ConvenioNome)s,
    %(Atendimento)s, %(Realizado)s, %(DataRealizacao)s, %(SenhaAutorizacao)s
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
    SenhaAutorizacao = VALUES(SenhaAutorizacao)
"""


def atualizar_demanda_itens(desde, dry_run=False):
    """Espelha em `exames_demanda_itens` TODO pedido de exame do PEP na janela.

    É a mesma consulta da importação (05), mas sem o filtro de marcação: aqui
    entra o que o SGC importa e também o que ele deixa de fora. É o que a tela
    "Todas as solicitações" mostra, paciente a paciente.

    Reprocessar a mesma janela não duplica (chave TipoExame + PedidoItemID) e
    atualiza o que mudou no MV — senha, realização, troca de convênio.
    """
    sql = SQL_SOLICITACOES.read_text(encoding="utf-8").rstrip().rstrip(";")
    log(f"Lendo o detalhe das solicitações de exame desde {desde:%d/%m/%Y}...")
    linhas = fetch_all(sql, {"dt_inicio": desde})
    log(f"{len(linhas)} itens de pedido na janela.")

    if dry_run:
        for l in linhas[:15]:
            r = montar_registro(l)
            log(f"  [dry-run] {r['TipoExame']:<11} {r['PedidoID']}/{r['PedidoItemID']} "
                f"{r['PacienteNome'][:26]:<26} {r['NomeExame'][:34]}")
        return len(linhas)

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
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
    StatusID, Marca, Origem
) VALUES (
    %(TipoExame)s, %(PedidoID)s, %(PedidoItemID)s, %(DataSolicitacao)s,
    %(PacienteID)s, %(PacienteNome)s, %(PacienteTelefone)s,
    %(CodigoExame)s, %(NomeExame)s, %(Lateralidade)s,
    %(MedicoCod)s, %(MedicoNome)s, %(ConvenioCod)s, %(ConvenioNome)s,
    %(Atendimento)s, %(Realizado)s, %(DataRealizacao)s, %(SenhaAutorizacao)s,
    %(StatusID)s, %(Marca)s, %(Origem)s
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
    SenhaAutorizacao = VALUES(SenhaAutorizacao)
"""
# StatusID, Marca e Observacao ficam fora do UPDATE: são o trabalho da equipe no SGC.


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
    linhas = fetch_all(sql, {"dt_inicio": desde})

    # Roteia cada pedido: exige autorização no convênio -> status inicial (fila de
    # autorização); senão, convênio ativo e ainda não realizado -> "Liberada"
    # (fila de agendamento). Pedido sem convênio, ou de convênio inativo, fica de
    # fora.
    def status_do(l):
        conv = l.get("CONVENIOCOD")
        if conv is None:
            return None
        conv = int(conv)
        tipo, cod = l["TIPOEXAME"], str(l["CODIGOEXAME"])
        if (tipo, cod, conv) in marcados:
            return STATUS_INICIAL
        if conv in convenios_ativos and (l.get("REALIZADO") or "").upper() != "S":
            return STATUS_PARA_AGENDAR
        return None

    relevantes = [(l, s) for l in linhas for s in [status_do(l)] if s is not None]
    n_auth = sum(1 for _, s in relevantes if s == STATUS_INICIAL)
    n_dir = sum(1 for _, s in relevantes if s == STATUS_PARA_AGENDAR)
    log(f"{len(linhas)} itens na janela: {n_auth} para autorização, "
        f"{n_dir} para agendar direto (Liberada).")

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
        for l, s in relevantes:
            cur.execute(SQL_UPSERT_SOLICITACAO, montar_registro(l, s))
            if cur.rowcount:
                gravados += 1
        conn.commit()
        log(f"OK: {gravados} solicitação(ões) de exame gravadas.")
        return len(relevantes), gravados
    except Exception as e:
        conn.rollback()
        log(f"ERRO: {e}")
        raise
    finally:
        cur.close()
        conn.close()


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
        return datetime.now() - timedelta(days=int(os.getenv("MV_SYNC_LOOKBACK_DAYS", "7")))

    if args.demanda:
        # Padrão de 180 dias: a tela filtra por período, e recarregar meio ano
        # leva segundos. --desde amplia quando se quer refazer o histórico.
        # Padrão de 180 dias para a carga diária; a rodada de meia em meia hora
        # passa MV_DEMANDA_LOOKBACK_DAYS=7, porque reler meio ano a cada 30
        # minutos só para pegar os pedidos de hoje seria desperdício no MV.
        dias = int(os.getenv("MV_DEMANDA_LOOKBACK_DAYS", "180"))
        desde = (datetime.strptime(args.desde, "%Y-%m-%d") if args.desde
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
