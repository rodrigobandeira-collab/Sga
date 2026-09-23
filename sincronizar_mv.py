"""
Sincronizador de solicitações de cirurgia do MV para o SGC.

Origem: SoulMV > Registro Médico > "Solicitação de Procedimentos", grupo
"Proced.Cirúrgico" — que grava em PRE_MED / ITPRE_MED. A query fica em
`queries/mv/03_solicitacao_cirurgia_pep.sql`, versionada e conferível à parte.

Uso:
    python sincronizar_mv.py                # roda uma vez e sai
    python sincronizar_mv.py --daemon       # roda a cada MV_SYNC_INTERVAL segundos
    python sincronizar_mv.py --desde 2026-01-01
    python sincronizar_mv.py --dry-run      # mostra o que faria, sem gravar

Pré-requisito: rodar `Script/migrar_origem_mv.sql` uma vez antes do primeiro sincronismo.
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

ARQUIVO_SQL = BASE_DIR / "queries" / "mv" / "03_solicitacao_cirurgia_pep.sql"

# Prefixo da origem MV nos IDs. O SGC já usa E (externa), S (SUS) e P (procedimento
# manual); M mantém a convenção e evita colisão com os IDs numéricos herdados do NAJA.
PREFIXO_MV = "M"

# Status inicial do fluxo de autorização, igual ao que o sincronizador do NAJA gravava.
STATUS_INICIAL = 1

# O MV não tem o conceito de marca. Como a marca é o que governa o acesso às
# solicitações no SGC, o que vem do MV recebe a marca da unidade.
MARCA_PADRAO = os.getenv("MV_MARCA_PADRAO", "MAX DAY OFTALMO")


def log(msg):
    """Escreve só na saída padrão.

    Quem cuida do arquivo é o serviço (systemd/nohup redireciona a saída). Escrever
    nos dois lugares duplicava cada linha quando a saída apontava para o mesmo arquivo.
    """
    carimbo = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{carimbo}] {msg}", flush=True)


def registrar_heartbeat(origem, intervalo):
    """Marca em `sync_status` quando este sincronizador rodou por último, para a
    tela mostrar 'última/próxima sincronização'. Falha aqui não pode derrubar o
    sincronizador — é só informação de tela."""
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
    """Normaliza texto vindo do Oracle: None vira None, resto vira str limpa."""
    if valor is None:
        return None
    s = str(valor).strip()
    if not s:
        return None
    return s[:limite] if limite else s


def montar_registro(linha):
    """Converte uma linha do MV no formato da tabela `solicitacoes` do SGC."""
    solicitacao_id = f"{PREFIXO_MV}{linha['SOLICITACAOID']}"
    proced_id = f"{PREFIXO_MV}{linha['SOLICITACAOPROCEDID']}"
    data_solicitacao = linha["DATASOLICITACAO"]

    paciente_id = linha["PACIENTEID"]
    # O SGC guarda o prontuário zero-preenchido em 6 posições, herdado do NAJA.
    paciente_id = str(paciente_id).zfill(6) if paciente_id is not None else None

    return {
        "SolicitacaoID": solicitacao_id,
        "SolicitacaoProcedID": proced_id,
        "DataSolicitacao": data_solicitacao,
        "PacienteID": paciente_id,
        "PacienteNome": _texto(linha["PACIENTENOME"], 255) or "",
        "PacienteTelefone": _texto(linha["PACIENTETELEFONE"], 50),
        "ProcedimentoID": str(linha["PROCEDIMENTOID"]),
        "ProcedimentoNome": _texto(linha["PROCEDIMENTONOME"], 255) or "",
        # Lateralidade fica em standby: o MV não informa na solicitação.
        "Lateralidade": None,
        "MedicoCod": linha["MEDICOCOD"],
        "MedicoNome": _texto(linha["MEDICONOME"], 255),
        "ConvenioCod": linha["CONVENIOCOD"],
        "ConvenioNome": _texto(linha["CONVENIONOME"], 255),
        "EmpresaCod": linha["EMPRESACOD"],
        "EmpresaNome": _texto(linha["EMPRESANOME"], 255),
        # Na solicitação, a data da cirurgia ainda é a própria data da solicitação.
        "DataCirurgia": data_solicitacao,
        "Marca": MARCA_PADRAO,
        "Atendimento": linha["ATENDIMENTO"],
        "Origem": "MV",
        "ObservacaoSolicitacao": _texto(linha["OBSERVACAO"], 2000),
        "IndicacaoClinica": _texto(linha["INDICACAOCLINICA"], 2000),
    }


SQL_UPSERT = """
INSERT INTO solicitacoes (
    SolicitacaoID, SolicitacaoProcedID, DataSolicitacao,
    PacienteID, PacienteNome, PacienteTelefone,
    ProcedimentoID, ProcedimentoNome, Lateralidade,
    MedicoCod, MedicoNome, ConvenioCod, ConvenioNome,
    EmpresaCod, EmpresaNome, DataCirurgia, Atendimento,
    Marca, Origem, ObservacaoSolicitacao, IndicacaoClinica
) VALUES (
    %(SolicitacaoID)s, %(SolicitacaoProcedID)s, %(DataSolicitacao)s,
    %(PacienteID)s, %(PacienteNome)s, %(PacienteTelefone)s,
    %(ProcedimentoID)s, %(ProcedimentoNome)s, %(Lateralidade)s,
    %(MedicoCod)s, %(MedicoNome)s, %(ConvenioCod)s, %(ConvenioNome)s,
    %(EmpresaCod)s, %(EmpresaNome)s, %(DataCirurgia)s, %(Atendimento)s,
    %(Marca)s, %(Origem)s, %(ObservacaoSolicitacao)s, %(IndicacaoClinica)s
)
ON DUPLICATE KEY UPDATE
    PacienteNome          = VALUES(PacienteNome),
    PacienteTelefone      = VALUES(PacienteTelefone),
    ProcedimentoNome      = VALUES(ProcedimentoNome),
    MedicoCod             = VALUES(MedicoCod),
    MedicoNome            = VALUES(MedicoNome),
    ConvenioCod           = VALUES(ConvenioCod),
    ConvenioNome          = VALUES(ConvenioNome),
    EmpresaCod            = VALUES(EmpresaCod),
    EmpresaNome           = VALUES(EmpresaNome),
    Atendimento           = VALUES(Atendimento),
    ObservacaoSolicitacao = VALUES(ObservacaoSolicitacao),
    IndicacaoClinica      = VALUES(IndicacaoClinica)
"""
# Lateralidade, DataCirurgia e Marca ficam de fora do UPDATE de propósito: uma vez
# que a equipe ajustar no SGC (a tela permite reclassificar a marca), o sincronismo
# não pode sobrescrever.


def garantir_status_inicial(cur, solicitacao_id):
    """Abre o histórico de autorização na primeira vez que a solicitação aparece."""
    cur.execute(
        "SELECT 1 FROM autorizacaostatushistorico WHERE SolicitacaoID = %s LIMIT 1",
        (solicitacao_id,),
    )
    if cur.fetchone():
        return False
    cur.execute(
        """
        INSERT INTO autorizacaostatushistorico
            (SolicitacaoID, StatusID, Comentario, PendenciaID, DataRegistro, Posicao)
        VALUES (%s, %s, %s, NULL, NOW(), 1)
        """,
        (solicitacao_id, STATUS_INICIAL, "Solicitação importada do MV"),
    )
    return True


def sincronizar(desde, dry_run=False):
    inicio = time.time()
    sql = ARQUIVO_SQL.read_text(encoding="utf-8").rstrip().rstrip(";")

    log(f"Lendo solicitações do MV desde {desde:%d/%m/%Y}...")
    linhas = fetch_all(sql, {"dt_inicio": desde})
    log(f"{len(linhas)} itens de cirurgia retornados pelo MV.")

    if dry_run:
        for linha in linhas:
            r = montar_registro(linha)
            log(f"  [dry-run] {r['SolicitacaoID']}/{r['SolicitacaoProcedID']} "
                f"{r['PacienteNome']} — {r['ProcedimentoNome']}")
        return len(linhas), 0

    conn = get_mysql_connection()
    cur = conn.cursor()
    gravados = historicos = 0
    erro = None

    try:
        for linha in linhas:
            registro = montar_registro(linha)
            cur.execute(SQL_UPSERT, registro)
            if cur.rowcount:
                gravados += 1
            if garantir_status_inicial(cur, registro["SolicitacaoID"]):
                historicos += 1

        cur.execute(
            """
            INSERT INTO sincronizacao_log
                (TotalVerificados, TotalAtualizados, Erro, DuracaoSegundos)
            VALUES (%s, %s, NULL, %s)
            """,
            (len(linhas), gravados, round(time.time() - inicio, 2)),
        )
        conn.commit()
        log(f"OK: {gravados} solicitações gravadas, {historicos} históricos abertos.")

    except Exception as e:
        conn.rollback()
        erro = str(e)
        log(f"ERRO: {erro}")
        try:
            cur.execute(
                """
                INSERT INTO sincronizacao_log
                    (TotalVerificados, TotalAtualizados, Erro, DuracaoSegundos)
                VALUES (%s, %s, %s, %s)
                """,
                (len(linhas), 0, erro[:1000], round(time.time() - inicio, 2)),
            )
            conn.commit()
        except Exception:
            pass
        raise
    finally:
        cur.close()
        conn.close()

    return len(linhas), gravados


def main():
    ap = argparse.ArgumentParser(description="Sincroniza solicitações de cirurgia do MV para o SGC.")
    ap.add_argument("--desde", help="Data inicial (AAAA-MM-DD). Padrão: MV_SYNC_LOOKBACK_DAYS atrás.")
    ap.add_argument("--daemon", action="store_true", help="Fica rodando em intervalo fixo.")
    ap.add_argument("--dry-run", action="store_true", help="Mostra o que faria, sem gravar.")
    args = ap.parse_args()

    if args.desde:
        desde = datetime.strptime(args.desde, "%Y-%m-%d")
    else:
        dias = int(os.getenv("MV_SYNC_LOOKBACK_DAYS", "7"))
        desde = datetime.now() - timedelta(days=dias)

    intervalo = int(os.getenv("MV_SYNC_INTERVAL", "300"))

    while True:
        try:
            sincronizar(desde, dry_run=args.dry_run)
            if not args.dry_run:
                registrar_heartbeat("cirurgia", intervalo)
        except Exception:
            if not args.daemon:
                raise
        if not args.daemon:
            break
        time.sleep(intervalo)
        # Nas rodadas seguintes olha só a janela recente.
        desde = datetime.now() - timedelta(days=int(os.getenv("MV_SYNC_LOOKBACK_DAYS", "7")))


if __name__ == "__main__":
    main()
