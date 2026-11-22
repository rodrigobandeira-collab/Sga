"""Separa uma guia de quimio com várias aplicações em uma guia por aplicação.

Antes do ajuste em quimio.pedir, "Pedir N" criava UMA guia com N linhas, e a
tela mostrava um card só ("2×") para sessões distintas. Aqui cada linha além da
primeira ganha SolicitacaoID próprio e entra em Solicitação Recebida.

Só separa guia que ainda não andou (única etapa no histórico) e sem nada
pendurado (lembrete, pendência, agendamento...): o que já tiver história é
decidido à mão.

Uso:  .venv/bin/python scripts/separar_guia_quimio.py E00002 [--aplicar]
Sem --aplicar, só mostra o que faria.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.utils import quimio  # noqa: E402
from app.utils.database import get_mysql_connection  # noqa: E402

PENDURADOS = ["solicitacao_requisicao_produto", "lembretes_autorizacao",
              "pendencias_autorizacao", "agenda_contatos", "solicitacao_requisicao",
              "agendamentos", "orcamentos_gerados", "solicitacao_vinculos"]


def main(guia, aplicar):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""SELECT SolicitacaoProcedID FROM solicitacoes
                        WHERE SolicitacaoID = %s ORDER BY SolicitacaoProcedID""", (guia,))
        linhas = [r["SolicitacaoProcedID"] for r in cur.fetchall()]
        if len(linhas) < 2:
            print(f"{guia}: {len(linhas)} linha(s) — nada a separar.")
            return 1

        cur.execute("""SELECT COUNT(*) AS n FROM autorizacaostatushistorico
                        WHERE SolicitacaoID = %s""", (guia,))
        if cur.fetchone()["n"] > 1:
            print(f"{guia}: a guia já andou no fluxo; separe à mão.")
            return 1
        for tabela in PENDURADOS:
            cur.execute(f"SELECT COUNT(*) AS n FROM {tabela} WHERE SolicitacaoID = %s", (guia,))
            if cur.fetchone()["n"]:
                print(f"{guia}: tem registro em {tabela}; separe à mão.")
                return 1

        cur.execute("SET @usuario_id = 0")
        novas = []
        for proc_id in linhas[1:]:
            nova, _ = quimio._proximo_id_quimio(cur)
            cur.execute("""UPDATE solicitacoes SET SolicitacaoID = %s
                            WHERE SolicitacaoID = %s AND SolicitacaoProcedID = %s""",
                        (nova, guia, proc_id))
            cur.execute("""UPDATE aplicacao_ocular SET SolicitacaoID = %s
                            WHERE SolicitacaoProcedID = %s""", (nova, proc_id))
            if aplicar:     # copia arquivo em disco: o rollback não desfaria
                quimio.copiar_anexos(cur, guia, nova)
            novas.append(nova)
            print(f"{proc_id}: {guia} → {nova}")
        quimio.garantir_etapa_inicial(cur, novas)

        if aplicar:
            conn.commit()
            print("Aplicado.")
        else:
            conn.rollback()
            print("Simulação — nada gravado. Rode com --aplicar para gravar.")
        return 0
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(args[0], "--aplicar" in sys.argv))
