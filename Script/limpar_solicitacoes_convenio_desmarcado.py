#!/usr/bin/env python3
"""Remove solicitações já sincronizadas de convênios desmarcados.

Desmarcar um convênio em Configurações › Convênios esconde as solicitações
dele das telas na hora, mas não apaga o que já tinha vindo do MV. Este script
faz a limpeza do que ficou para trás — use sempre que desmarcar convênios novos.

Por padrão só MOSTRA o que seria removido. Para apagar de verdade:

    .venv/bin/python Script/limpar_solicitacoes_convenio_desmarcado.py --apagar

Protege o trabalho já feito: por padrão não toca em pedido que já saiu da
primeira etapa, ou que tenha anexo, comentário ou pendência. Quem quiser
remover esses também precisa dizer --incluir-tratados, porque isso descarta
histórico de gente.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app
from app.utils.database import get_mysql_connection

ETAPA_INICIAL = 1   # "Solicitação Recebida"


def chave(linha):
    """Mesma chave de pedido usada por anexos, comentários e pendências."""
    return f"EX{linha['TipoExame'][0]}{linha['PedidoID']}"


def levantar(cur, incluir_tratados):
    cur.execute("""
        SELECT se.SolicitacaoExameID, se.TipoExame, se.PedidoID, se.DataSolicitacao,
               se.PacienteNome, se.NomeExame, se.ConvenioCod, se.ConvenioNome, se.StatusID
          FROM solicitacoes_exames se
          JOIN convenios c ON c.ConvenioCod = se.ConvenioCod
         WHERE c.TrazerSolicitacoes = 0
         ORDER BY se.ConvenioNome, se.PedidoID
    """)
    linhas = cur.fetchall()
    if incluir_tratados or not linhas:
        return linhas, []

    chaves = {chave(l) for l in linhas}
    marcadas = set()
    for tabela, coluna in (("anexossolicitacao", "AnexoSolicitacaoID"),
                           ("statuscomentario", "PedidoChave"),
                           ("pendencias_autorizacao", "PedidoChave")):
        try:
            ph = ",".join(["%s"] * len(chaves))
            cur.execute(f"SELECT DISTINCT `{coluna}` AS K FROM `{tabela}` "
                        f"WHERE `{coluna}` IN ({ph})", list(chaves))
            marcadas |= {r["K"] for r in cur.fetchall()}
        except Exception as e:
            print(f"  (aviso: não deu para checar {tabela}: {e})")

    limpas, preservadas = [], []
    for l in linhas:
        tratada = l["StatusID"] not in (None, ETAPA_INICIAL) or chave(l) in marcadas
        (preservadas if tratada else limpas).append(l)
    return limpas, preservadas


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--apagar", action="store_true",
                   help="apaga de verdade (sem isto, só mostra)")
    p.add_argument("--incluir-tratados", action="store_true",
                   help="remove também pedidos com histórico, anexo ou pendência")
    args = p.parse_args()

    app = create_app()
    with app.app_context():
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        try:
            alvo, preservadas = levantar(cur, args.incluir_tratados)

            if preservadas:
                print(f"\n{len(preservadas)} pedido(s) PRESERVADOS (já tratados):")
                for l in preservadas:
                    print(f"   {chave(l):<10} {l['ConvenioNome'][:20]:<20} "
                          f"{l['PacienteNome'][:30]:<30} etapa {l['StatusID']}")

            if not alvo:
                print("\nNada a remover.")
                return

            print(f"\n{len(alvo)} item(ns) de convênio desmarcado:")
            for l in alvo:
                print(f"   #{l['SolicitacaoExameID']:<6} {chave(l):<10} "
                      f"{l['ConvenioNome'][:20]:<20} {l['PacienteNome'][:30]:<30} "
                      f"{l['NomeExame'][:34]}")

            if not args.apagar:
                print("\nNada foi apagado. Repita com --apagar para remover.")
                return

            ids = [l["SolicitacaoExameID"] for l in alvo]
            ph = ",".join(["%s"] * len(ids))
            cur.execute(f"DELETE FROM solicitacoes_exames "
                        f"WHERE SolicitacaoExameID IN ({ph})", ids)
            removidos = cur.rowcount

            try:
                cur.execute(
                    """INSERT INTO auditoria
                       (UsuarioID, Modulo, Acao, Descricao, CamposAlterados, DataHora)
                       VALUES (%s, %s, %s, %s, %s, NOW())""",
                    (None, "ExameSolicitacao", "LIMPEZA",
                     f"{removidos} solicitações de exame removidas: convênio "
                     f"desmarcado em Configurações › Convênios",
                     json.dumps([{k: str(v) for k, v in l.items()} for l in alvo],
                                ensure_ascii=False)))
            except Exception as e:
                print(f"  (aviso: auditoria não registrada: {e})")

            conn.commit()
            print(f"\n{removidos} item(ns) removido(s).")
        finally:
            cur.close()
            conn.close()


if __name__ == "__main__":
    main()
