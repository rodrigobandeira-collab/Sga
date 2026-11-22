"""Junta numa guia só as sessões dos dois olhos que nasceram em guias separadas.

Antes de pedir_proximas agrupar por guia, a sessão seguinte de um paciente com
OD e OE na mesma guia nascia como DUAS guias, uma por olho, e a tela as mostrava
como a 2ª e a 3ª sessão (JOSILDA: E00004 e E00005). Aqui as linhas da segunda
guia passam para a primeira e a segunda deixa de existir.

Só junta guia que ainda não andou (única etapa no histórico) e sem nada
pendurado; o que já tiver história é decidido à mão.

Uso:  .venv/bin/python scripts/juntar_guias_quimio.py E00004 E00005 [--aplicar]
      (a segunda entra na primeira)
Sem --aplicar, só mostra o que faria.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.utils.database import get_mysql_connection  # noqa: E402

PENDURADOS = ["solicitacao_requisicao_produto", "lembretes_autorizacao",
              "pendencias_autorizacao", "agenda_contatos", "solicitacao_requisicao",
              "agendamentos", "orcamentos_gerados", "solicitacao_vinculos"]


def main(fica, sai, aplicar):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        for guia in (fica, sai):
            cur.execute("""SELECT COUNT(*) AS n FROM autorizacaostatushistorico
                            WHERE SolicitacaoID = %s""", (guia,))
            if cur.fetchone()["n"] > 1:
                print(f"{guia}: a guia já andou no fluxo; junte à mão.")
                return 1
        for tabela in PENDURADOS:
            cur.execute(f"SELECT COUNT(*) AS n FROM {tabela} WHERE SolicitacaoID = %s", (sai,))
            if cur.fetchone()["n"]:
                print(f"{sai}: tem registro em {tabela}; junte à mão.")
                return 1

        cur.execute("""SELECT SolicitacaoProcedID, Lateralidade FROM solicitacoes
                        WHERE SolicitacaoID = %s""", (sai,))
        linhas = cur.fetchall()
        if not linhas:
            print(f"{sai}: guia não encontrada.")
            return 1

        cur.execute("""SELECT AnexoSolicitacaoID, CaminhoAnexo FROM anexossolicitacao
                        WHERE AnexoSolicitacaoID LIKE %s""", (f"{sai}-%",))
        anexos = cur.fetchall()

        cur.execute("SET @usuario_id = 0")
        # Antes de mover as linhas: autorizacao segue solicitacoes por chave
        # estrangeira em cascata, e a guia que fica já tem a dela.
        cur.execute("DELETE FROM anexossolicitacao WHERE AnexoSolicitacaoID LIKE %s",
                    (f"{sai}-%",))
        cur.execute("DELETE FROM autorizacao WHERE SolicitacaoID = %s", (sai,))
        cur.execute("DELETE FROM autorizacaostatushistorico WHERE SolicitacaoID = %s", (sai,))
        for l in linhas:
            cur.execute("""UPDATE solicitacoes SET SolicitacaoID = %s
                            WHERE SolicitacaoProcedID = %s""", (fica, l["SolicitacaoProcedID"]))
            cur.execute("""UPDATE aplicacao_ocular SET SolicitacaoID = %s
                            WHERE SolicitacaoProcedID = %s""", (fica, l["SolicitacaoProcedID"]))
            print(f"{l['SolicitacaoProcedID']} ({l['Lateralidade']}): {sai} → {fica}")
        # A guia que fica já tem os mesmos anexos: os da que sai são cópias.
        print(f"{sai}: {len(anexos)} anexo(s) copiado(s) e etapa removidos.")

        if aplicar:
            conn.commit()
            raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            for a in anexos:
                try:
                    os.remove(os.path.join(raiz, a["CaminhoAnexo"].replace("\\", "/")))
                except OSError as e:
                    print(f"arquivo não removido ({a['CaminhoAnexo']}): {e}")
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
    if len(args) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(args[0], args[1], "--aplicar" in sys.argv))
