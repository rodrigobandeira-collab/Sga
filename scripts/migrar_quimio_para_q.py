"""Renumera as guias de quimio criadas com a sequência E para a sequência Q.

Até aqui o Novo tratamento, o Pedir e a sessão seguinte numeravam a guia como
a Nova solicitação externa (E00001...). A quimio passou a ter numeração e
tabela próprias (Q00001..., solicitacoes_quimio); isto leva as guias antigas
para lá.

Só renumeram guias em que TODAS as linhas são aplicações de quimio. Todas as
tabelas que guardam o número são atualizadas aqui, com a checagem de chave
estrangeira desligada SÓ nesta conexão durante a troca: `agendamentos` não tem
cascata e barraria a mudança. Como todas as pontas mudam juntas, na mesma
transação, a integridade se mantém. O SolicitacaoProcedID das linhas não muda.

Uso:  .venv/bin/python scripts/migrar_quimio_para_q.py [--aplicar]
Sem --aplicar, só mostra o que faria.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.utils import quimio  # noqa: E402
from app.utils.database import get_mysql_connection  # noqa: E402

# (tabela, coluna) de tudo que guarda o número da guia.
REFERENCIAS = [("autorizacao", "SolicitacaoID"), ("autorizacaostatushistorico", "SolicitacaoID"),
               ("pendencias_autorizacao", "SolicitacaoID"),
               ("pendenciaautorizacao", "PendenciaSolicitacaoID"),
               ("agendamentos", "SolicitacaoID"), ("aplicacao_ocular", "SolicitacaoID"),
               ("auditoria", "SolicitacaoID"), ("lembretes_autorizacao", "SolicitacaoID"),
               ("agenda_contatos", "SolicitacaoID"), ("orcamentos_gerados", "SolicitacaoID"),
               ("solicitacao_requisicao", "SolicitacaoID"),
               ("solicitacao_requisicao_produto", "SolicitacaoID"),
               ("solicitacao_vinculos", "SolicitacaoID")]


def main(aplicar):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    # DDL antes da transação: CREATE TABLE faz commit implícito no MySQL.
    quimio.garantir_esquema(cur)
    conn.commit()
    try:
        cur.execute("""
            SELECT s.SolicitacaoID
              FROM solicitacoes s
              LEFT JOIN aplicacao_ocular ap ON ap.SolicitacaoProcedID = s.SolicitacaoProcedID
             WHERE s.SolicitacaoID REGEXP '^E[0-9]+$'
             GROUP BY s.SolicitacaoID
            HAVING SUM(ap.AplicacaoID IS NULL) = 0
             ORDER BY s.SolicitacaoID""")
        guias = [r["SolicitacaoID"] for r in cur.fetchall()]
        if not guias:
            print("Nenhuma guia de quimio na sequência E.")
            return 0

        cur.execute("SET @usuario_id = 0")
        for velho in guias:
            novo, _ = quimio._proximo_id_quimio(cur)
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            try:
                cur.execute("UPDATE solicitacoes SET SolicitacaoID = %s, Origem = 'QUIMIO' "
                            "WHERE SolicitacaoID = %s", (novo, velho))
                for tabela, coluna in REFERENCIAS:
                    cur.execute(f"UPDATE {tabela} SET {coluna} = %s WHERE {coluna} = %s",
                                (novo, velho))
            finally:
                cur.execute("SET FOREIGN_KEY_CHECKS = 1")
            # O id do anexo começa pelo número da guia (é assim que os anexos
            # são achados); o caminho do arquivo continua o mesmo.
            cur.execute("""UPDATE anexossolicitacao
                              SET AnexoSolicitacaoID = CONCAT(%s, SUBSTRING(AnexoSolicitacaoID, %s))
                            WHERE AnexoSolicitacaoID LIKE %s""",
                        (novo, len(velho) + 1, f"{velho}-%"))
            cur.execute("SELECT SolicitacaoProcedID FROM solicitacoes WHERE SolicitacaoID = %s",
                        (novo,))
            for r in cur.fetchall():
                quimio.registrar_pedido(cur, r["SolicitacaoProcedID"], "migração E→Q")
            print(f"{velho} → {novo}")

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
    sys.exit(main("--aplicar" in sys.argv))
