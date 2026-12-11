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
        "CID": _texto(linha.get("CID"), 10),
        "CodigoTUSS": _texto(linha.get("CODIGOTUSS"), 20),
        "MedicoCRM": _texto(linha.get("MEDICOCRM"), 30),
    }


SQL_UPSERT = """
INSERT INTO solicitacoes (
    SolicitacaoID, SolicitacaoProcedID, DataSolicitacao,
    PacienteID, PacienteNome, PacienteTelefone,
    ProcedimentoID, ProcedimentoNome, Lateralidade,
    MedicoCod, MedicoNome, ConvenioCod, ConvenioNome,
    EmpresaCod, EmpresaNome, DataCirurgia, Atendimento,
    Marca, Origem, ObservacaoSolicitacao, IndicacaoClinica, CID, CodigoTUSS, MedicoCRM
) VALUES (
    %(SolicitacaoID)s, %(SolicitacaoProcedID)s, %(DataSolicitacao)s,
    %(PacienteID)s, %(PacienteNome)s, %(PacienteTelefone)s,
    %(ProcedimentoID)s, %(ProcedimentoNome)s, %(Lateralidade)s,
    %(MedicoCod)s, %(MedicoNome)s, %(ConvenioCod)s, %(ConvenioNome)s,
    %(EmpresaCod)s, %(EmpresaNome)s, %(DataCirurgia)s, %(Atendimento)s,
    %(Marca)s, %(Origem)s, %(ObservacaoSolicitacao)s, %(IndicacaoClinica)s,
    %(CID)s, %(CodigoTUSS)s, %(MedicoCRM)s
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
    IndicacaoClinica      = VALUES(IndicacaoClinica),
    -- CID: o do MV só entra onde ainda não há — o ajustado no SGA fica.
    CID                   = COALESCE(NULLIF(CID, ''), VALUES(CID)),
    CodigoTUSS            = COALESCE(VALUES(CodigoTUSS), CodigoTUSS),
    MedicoCRM             = COALESCE(VALUES(MedicoCRM), MedicoCRM)
"""
# Lateralidade, DataCirurgia e Marca ficam de fora do UPDATE de propósito: uma vez
# que a equipe ajustar no SGC (a tela permite reclassificar a marca), o sincronismo
# não pode sobrescrever.


# Itens da guia que a equipe tirou do SGC (ex.: o olho que virou card próprio).
# O MV continua devolvendo o item a cada rodada; sem esta lista, o upsert o
# traria de volta em 5 minutos.
SQL_EXCLUIDOS = """
CREATE TABLE IF NOT EXISTS solicitacoes_itens_excluidos (
    SolicitacaoProcedID VARCHAR(20)  NOT NULL PRIMARY KEY,
    SolicitacaoID       VARCHAR(20)  NOT NULL,
    Motivo              VARCHAR(255) NULL,
    ExcluidoEm          DATETIME     NOT NULL,
    ExcluidoPor         VARCHAR(100) NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


def itens_excluidos(cur):
    cur.execute(SQL_EXCLUIDOS)
    cur.execute("SELECT SolicitacaoProcedID FROM solicitacoes_itens_excluidos")
    return {r[0] for r in cur.fetchall()}


def remover_item(cur, solicitacao_id, proced_id):
    """Tira um item da guia, se ainda estiver lá. (True se removeu.)

    A FK de agendamentos aponta para solicitacoes.SolicitacaoID, que se repete
    em cada item da guia — e o InnoDB recusa apagar QUALQUER item de uma guia
    agendada. Desligar a checagem só é seguro com outro item da mesma guia
    ficando; o último item nunca sai por aqui (a guia inteira sumiria).
    """
    cur.execute("""SELECT COUNT(*) FROM solicitacoes
                    WHERE SolicitacaoID = %s AND SolicitacaoProcedID <> %s""",
                (solicitacao_id, proced_id))
    if not cur.fetchone()[0]:
        return False
    cur.execute("SET FOREIGN_KEY_CHECKS = 0")
    try:
        cur.execute("DELETE FROM solicitacoes WHERE SolicitacaoID = %s AND SolicitacaoProcedID = %s",
                    (solicitacao_id, proced_id))
        return cur.rowcount > 0
    finally:
        cur.execute("SET FOREIGN_KEY_CHECKS = 1")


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


# ==========================================================================
# CAPSULOTOMIA VAI PARA EXAMES
# ==========================================================================
# No PEP a capsulotomia (YAG) está no grupo "Proced.Cirúrgico", e por isso
# chegava como cirurgia. A operação a trata como exame — recurso YAG, fila de
# exames — e a equipe vinha movendo cada uma à mão para "Tratando por outro
# sistema" (37). Agora ela entra direto em solicitacoes_exames, com a mesma
# regra de autorização do catálogo de exames (exame + convênio).
#
# PedidoID/PedidoItemID levam 'PC-' (não 'PM-'): 'PM-' é o item de prescrição
# que a fila de exames sabe transformar em PED_RX, e capsulotomia não é isso.
PROCEDIMENTOS_PARA_EXAME = {"2139": ("IMAGEM", "896")}   # CD_CIRURGIA -> exame
EXAME_CAPSULOTOMIA = ("IMAGEM", "896")
PREFIXO_EXAME = "PC-"
STATUS_TRATANDO_OUTRO_SISTEMA = 37
STATUS_EXAME_PARA_AGENDAR = 35


def destino_exame(linha):
    """(TipoExame, CodigoExame) se o item deve ir para Exames; senão None."""
    cod = str(linha.get("PROCEDIMENTOID") or "")
    if cod in PROCEDIMENTOS_PARA_EXAME:
        return PROCEDIMENTOS_PARA_EXAME[cod]
    if "CAPSULOTOM" in (linha.get("PROCEDIMENTONOME") or "").upper():
        return EXAME_CAPSULOTOMIA
    return None


def regra_exames(cur):
    """A mesma regra do sincronizar_exames_mv: exame+convênio marcados exigem
    autorização (status 1); convênio ativo sem exigência vai para agendar (35)."""
    cur.execute("""
        SELECT e.TipoExame, e.CodigoExame, c.ConvenioCod
          FROM exames_catalogo e
          JOIN exames_catalogo_convenio c ON c.ExameCatalogoID = e.ExameCatalogoID
          JOIN convenios cv ON cv.ConvenioCod = c.ConvenioCod AND cv.TrazerSolicitacoes = 1
         WHERE e.RequerAutorizacao = 1""")
    marcados = {(t, str(cod), int(conv)) for t, cod, conv in cur.fetchall()}
    cur.execute("SELECT ConvenioCod FROM convenios WHERE TrazerSolicitacoes = 1")
    ativos = {int(r[0]) for r in cur.fetchall() if r[0] is not None}
    cur.execute("SELECT TipoExame, CodigoExame, NomeExame, NoFluxo FROM exames_catalogo")
    nomes, fora = {}, set()
    for t, cod, nome, no_fluxo in cur.fetchall():
        nomes[(t, str(cod))] = nome
        if no_fluxo == 0:
            fora.add((t, str(cod)))
    return {"marcados": marcados, "ativos": ativos, "fora": fora, "nomes": nomes}


def status_exame(regra, destino, convenio):
    if convenio is None or destino in regra["fora"]:
        return None
    conv = int(convenio)
    if (destino[0], destino[1], conv) in regra["marcados"]:
        return STATUS_INICIAL
    if conv in regra["ativos"]:
        return STATUS_EXAME_PARA_AGENDAR
    return None


SQL_UPSERT_EXAME = """
INSERT INTO solicitacoes_exames (
    TipoExame, PedidoID, PedidoItemID, DataSolicitacao,
    PacienteID, PacienteNome, PacienteTelefone,
    CodigoExame, NomeExame, Lateralidade,
    MedicoCod, MedicoNome, ConvenioCod, ConvenioNome,
    Atendimento, StatusID, Observacao, Marca, Origem, OrigemPedido
) VALUES (
    %(TipoExame)s, %(PedidoID)s, %(PedidoItemID)s, %(DataSolicitacao)s,
    %(PacienteID)s, %(PacienteNome)s, %(PacienteTelefone)s,
    %(CodigoExame)s, %(NomeExame)s, NULL,
    %(MedicoCod)s, %(MedicoNome)s, %(ConvenioCod)s, %(ConvenioNome)s,
    %(Atendimento)s, %(StatusID)s, %(Observacao)s, %(Marca)s, 'MV', 'prescricao'
)
ON DUPLICATE KEY UPDATE
    PacienteNome     = VALUES(PacienteNome),
    PacienteTelefone = VALUES(PacienteTelefone),
    MedicoCod        = VALUES(MedicoCod),
    MedicoNome       = VALUES(MedicoNome),
    ConvenioCod      = VALUES(ConvenioCod),
    ConvenioNome     = VALUES(ConvenioNome),
    Atendimento      = VALUES(Atendimento)
"""
# StatusID, Marca e Observacao fora do UPDATE: daqui em diante é trabalho da equipe.


def registro_exame(linha, destino, status, regra):
    r = montar_registro(linha)
    return {
        "TipoExame": destino[0],
        "PedidoID": f"{PREFIXO_EXAME}{linha['SOLICITACAOID']}",
        "PedidoItemID": f"{PREFIXO_EXAME}{linha['SOLICITACAOPROCEDID']}",
        "DataSolicitacao": r["DataSolicitacao"],
        "PacienteID": r["PacienteID"],
        "PacienteNome": r["PacienteNome"],
        "PacienteTelefone": r["PacienteTelefone"],
        "CodigoExame": destino[1],
        "NomeExame": (regra["nomes"].get(destino) or r["ProcedimentoNome"])[:255],
        "MedicoCod": r["MedicoCod"],
        "MedicoNome": r["MedicoNome"],
        "ConvenioCod": r["ConvenioCod"],
        "ConvenioNome": r["ConvenioNome"],
        "Atendimento": r["Atendimento"],
        "StatusID": status,
        "Observacao": " · ".join(x for x in (r["ObservacaoSolicitacao"], r["IndicacaoClinica"]) if x) or None,
        "Marca": r["Marca"],
    }


def situacao_cirurgia(cur, solicitacao_id):
    """(status atual, nº de registros no histórico) da guia de cirurgia, ou None."""
    cur.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (solicitacao_id,))
    if not cur.fetchone():
        return None
    cur.execute("""SELECT (SELECT StatusID FROM autorizacaostatushistorico
                            WHERE SolicitacaoID = %s ORDER BY StatusHistoricoID DESC LIMIT 1),
                          (SELECT COUNT(*) FROM autorizacaostatushistorico WHERE SolicitacaoID = %s)""",
                (solicitacao_id, solicitacao_id))
    return cur.fetchone()


def encerrar_cirurgia_movida(cur, solicitacao_id):
    cur.execute("SELECT COALESCE(MAX(Posicao), 0) + 1 FROM autorizacaostatushistorico WHERE SolicitacaoID = %s",
                (solicitacao_id,))
    pos = cur.fetchone()[0]
    cur.execute("""INSERT INTO autorizacaostatushistorico
                       (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                   VALUES (%s, %s, %s, NOW(), %s)""",
                (solicitacao_id, STATUS_TRATANDO_OUTRO_SISTEMA,
                 "Capsulotomia segue pelo fluxo de Exames (movida automaticamente)", pos))


def enviar_para_exames(cur, linha, destino, regra):
    """Grava o item em solicitacoes_exames. Devolve 'exame', 'movida' ou 'cirurgia'.

    'cirurgia' = a guia já existia como cirurgia e a equipe já mexeu nela: fica
    como está (não duplica o que já foi tratado à mão)."""
    sid = f"{PREFIXO_MV}{linha['SOLICITACAOID']}"
    situacao = situacao_cirurgia(cur, sid)
    # Já está no SGA como cirurgia: só a que ninguém tocou (só a importação no
    # histórico, ainda em Solicitação Recebida) é levada para Exames.
    if situacao is not None and not (situacao[0] == STATUS_INICIAL and situacao[1] <= 1):
        return "cirurgia"
    status = status_exame(regra, destino, linha.get("CONVENIOCOD"))
    if status is None:
        return None
    cur.execute(SQL_UPSERT_EXAME, registro_exame(linha, destino, status, regra))
    if situacao is not None:
        encerrar_cirurgia_movida(cur, sid)
        return "movida"
    return "exame"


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
        excluidos = itens_excluidos(cur)
        regra = regra_exames(cur)
        para_exames = {}
        for linha in linhas:
            destino = destino_exame(linha)
            if destino:
                r = enviar_para_exames(cur, linha, destino, regra)
                para_exames[r] = para_exames.get(r, 0) + 1
                if r != "cirurgia":
                    continue
            registro = montar_registro(linha)
            if registro["SolicitacaoProcedID"] in excluidos:
                remover_item(cur, registro["SolicitacaoID"], registro["SolicitacaoProcedID"])
                continue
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
        if para_exames.get("exame") or para_exames.get("movida") or para_exames.get(None):
            log(f"Capsulotomia -> Exames: {para_exames.get('exame', 0)} no fluxo de exames, "
                f"{para_exames.get('movida', 0)} tirada(s) da fila de cirurgia, "
                f"{para_exames.get(None, 0)} sem regra para o convênio.")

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


def acompanhar_cirurgias():
    """Realizadas e canceladas no MV → etapa no SGA (app/utils/mv_status_cirurgia).

    Rodava só quando alguém abria a Agenda; quem não abria, não via a cirurgia
    sair de "Cirurgia Agendada". Agora roda a cada volta do
    sincronismo. Falha aqui não derruba o sincronismo das solicitações.
    """
    try:
        from app.utils import mv_status_cirurgia
        resumo, erro = mv_status_cirurgia.sincronizar()
        if erro:
            log(f"[cirurgias] ERRO: {erro}")
        elif resumo.get("realizadas") or resumo.get("canceladas"):
            log(f"[cirurgias] {resumo['realizadas']} realizada(s), "
                f"{resumo['canceladas']} cancelada(s).")
    except Exception as e:
        log(f"[cirurgias] não acompanhadas: {e}")


# Data de corte da entrada em produção: o sistema não enxerga nada anterior a
# ela. Mesma variável do sincronizador de exames — um corte só para os dois,
# senão limpar uma fila deixaria a outra trazendo o histórico de volta.
# Ver o comentário completo em sincronizar_exames_mv.py.
def _nao_antes(desde):
    valor = (os.getenv("SGC_DATA_CORTE") or "").strip()
    if not valor:
        return desde
    try:
        corte = datetime.strptime(valor, "%Y-%m-%d")
    except ValueError:
        print(f"AVISO: SGC_DATA_CORTE='{valor}' não é uma data AAAA-MM-DD; ignorada.")
        return desde
    return corte if desde < corte else desde


def main():
    ap = argparse.ArgumentParser(description="Sincroniza solicitações de cirurgia do MV para o SGC.")
    ap.add_argument("--desde", help="Data inicial (AAAA-MM-DD). Padrão: MV_SYNC_LOOKBACK_DAYS atrás.")
    ap.add_argument("--daemon", action="store_true", help="Fica rodando em intervalo fixo.")
    ap.add_argument("--dry-run", action="store_true", help="Mostra o que faria, sem gravar.")
    args = ap.parse_args()

    if args.desde:
        desde = _nao_antes(datetime.strptime(args.desde, "%Y-%m-%d"))
    else:
        dias = int(os.getenv("MV_SYNC_LOOKBACK_DAYS", "7"))
        desde = _nao_antes(datetime.now() - timedelta(days=dias))

    intervalo = int(os.getenv("MV_SYNC_INTERVAL", "300"))

    while True:
        try:
            sincronizar(desde, dry_run=args.dry_run)
            if not args.dry_run:
                registrar_heartbeat("cirurgia", intervalo)
                acompanhar_cirurgias()
        except Exception:
            if not args.daemon:
                raise
        if not args.daemon:
            break
        time.sleep(intervalo)
        # Nas rodadas seguintes olha só a janela recente.
        desde = _nao_antes(
            datetime.now() - timedelta(days=int(os.getenv("MV_SYNC_LOOKBACK_DAYS", "7"))))


if __name__ == "__main__":
    main()
