"""Limpa a fila de EXAMES anterior a uma data. Não toca em nada de cirurgia.

Os exames entraram em produção em 23/10/2026; o que veio antes foi teste e
treino. scripts/limpar_ate_data.py também limpa exames, mas leva junto as
solicitações de cirurgia anteriores ao corte — este aqui é só exames.

Sai (data < corte):
  solicitacoes_exames   a fila de trabalho (autorizar, agendar)
  exames_demanda_itens  a tela "Todas as solicitações"
  exames_demanda        o resumo por exame e convênio
  statuscomentario      comentários de pedido de exame (PedidoChave "EX...")
                        cujo pedido não tem mais nenhuma linha na fila

Fica: o catálogo e as regras de autorização (configuração, não pedido) e a
auditoria (registro do que foi feito).

O que segura a limpeza é SGC_DATA_CORTE_EXAMES no .env: sem ela o sincronizador
traz os pedidos de volta na próxima passada. Antes de apagar, grava um dump das
linhas em backups/.

    .venv/bin/python scripts/limpar_exames_ate_data.py --ate 2026-10-23            # só mostra
    .venv/bin/python scripts/limpar_exames_ate_data.py --ate 2026-10-23 --aplicar

--sem-recepcao também tira da fila, de qualquer data, o que veio do MV lançado
direto pela recepção (OrigemPedido 'direto'). O sincronizador passou a trazer só
o que o médico pediu (prescrição no PEP); este é o acerto do que entrou antes.
O agendamento avulso (Origem 'Avulso') nunca sai.
"""
import argparse
import datetime
import os
import subprocess
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(RAIZ, ".env"))

from app.utils.database import get_mysql_connection  # noqa: E402

TABELAS = (("solicitacoes_exames", "DataSolicitacao"),
           ("exames_demanda_itens", "DataSolicitacao"),
           ("exames_demanda", "DataPedido"))

# Comentário de exame cujo pedido sumiu da fila. A chave é "EX" + inicial do
# tipo + PedidoID (app/routes/exames.py, _chave_pedido).
COMENTARIOS_ORFAOS = """
    FROM statuscomentario c
   WHERE c.PedidoChave LIKE 'EX%%'
     AND NOT EXISTS (SELECT 1 FROM solicitacoes_exames e
                      WHERE CONCAT('EX', UPPER(LEFT(e.TipoExame, 1)), e.PedidoID) = c.PedidoChave)
"""


RECEPCAO = "Origem = 'MV' AND OrigemPedido = 'direto'"


def backup(corte, sem_recepcao=False):
    destino = os.path.join(RAIZ, "backups",
                           f"exames_ate_{corte}_{datetime.datetime.now():%Y%m%d_%H%M%S}.sql")
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    env = dict(os.environ, MYSQL_PWD=os.getenv("MYSQL_PASSWORD", ""))
    base = ["mysqldump", "-h", os.getenv("MYSQL_HOST", "127.0.0.1"), "-P", os.getenv("MYSQL_PORT", "3306"),
            "-u", os.getenv("MYSQL_USER", "root"), "--no-create-info", "--skip-triggers",
            "--single-transaction", os.getenv("MYSQL_DB", "gestaocirurgias")]
    with open(destino, "w") as f:
        for tabela, coluna in TABELAS:
            subprocess.run(base + [tabela, f"--where={coluna} < '{corte}'"], stdout=f, env=env, check=True)
        if sem_recepcao:
            subprocess.run(base + ["solicitacoes_exames", f"--where=DataSolicitacao >= '{corte}' AND {RECEPCAO}"],
                           stdout=f, env=env, check=True)
        subprocess.run(base + ["statuscomentario", "--where=PedidoChave LIKE 'EX%'"], stdout=f, env=env, check=True)
    return destino


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ate", required=True, help="remove o que for anterior a esta data (AAAA-MM-DD)")
    ap.add_argument("--aplicar", action="store_true", help="apaga de verdade")
    ap.add_argument("--sem-recepcao", action="store_true",
                    help="tira também o lançado direto pela recepção (qualquer data)")
    args = ap.parse_args()
    corte = datetime.date.fromisoformat(args.ate).isoformat()

    configurado = (os.getenv("SGC_DATA_CORTE_EXAMES") or os.getenv("SGC_DATA_CORTE") or "").strip()
    if configurado != corte:
        print(f"AVISO: o corte do sincronizador de exames é '{configurado or 'nenhum'}', não {corte}.\n"
              f"       Sem SGC_DATA_CORTE_EXAMES={corte} no .env, os pedidos voltam na próxima passada.\n")

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        print(f"Fila de exames: sai o que for anterior a {corte}.")
        for tabela, coluna in TABELAS:
            cur.execute(f"SELECT SUM(`{coluna}` < %s), SUM(`{coluna}` >= %s) FROM `{tabela}`", (corte, corte))
            sai, fica = cur.fetchone()
            print(f"   {tabela:<24} {int(sai or 0):>7} saem, {int(fica or 0):>6} ficam")
        if args.sem_recepcao:
            cur.execute(f"SELECT COUNT(*) FROM solicitacoes_exames WHERE DataSolicitacao >= %s AND {RECEPCAO}",
                        (corte,))
            print(f"   {'lançados pela recepção':<24} {cur.fetchone()[0]:>7} saem (a partir de {corte})")
        cur.execute("SELECT COUNT(*) FROM solicitacoes_exames WHERE DataSolicitacao < %s AND StatusID = 2",
                    (corte,))
        agendados = cur.fetchone()[0]
        if agendados:
            print(f"   ATENÇÃO: {agendados} já agendado(s) no MV sairiam da fila. A vaga continua marcada lá.")

        if not args.aplicar:
            print("\nNada foi alterado. Rode com --aplicar para remover.")
            return

        print(f"\nBackup: {backup(corte, args.sem_recepcao)}")
        for tabela, coluna in TABELAS:
            cur.execute(f"DELETE FROM `{tabela}` WHERE `{coluna}` < %s", (corte,))
            print(f"   {tabela:<24} {cur.rowcount:>7} removida(s)")
        if args.sem_recepcao:
            cur.execute(f"DELETE FROM solicitacoes_exames WHERE {RECEPCAO}")
            print(f"   {'lançados pela recepção':<24} {cur.rowcount:>7} removida(s)")
        cur.execute("DELETE c " + COMENTARIOS_ORFAOS)
        print(f"   {'statuscomentario':<24} {cur.rowcount:>7} removida(s)")
        conn.commit()
        print("\nPronto.")
    except Exception as e:
        conn.rollback()
        print(f"\nERRO, nada foi alterado: {e}")
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
