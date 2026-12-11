"""Baixa "Realizado" num atendimento já devolvido por falta de baixa (caso M98562, 11/12/2026)."""
import pytest

pytestmark = pytest.mark.integracao

ADMIN = 1


@pytest.fixture
def guia_com_atendimento_devolvido(banco):
    """Guia em Solicitação Agendada (2) com um atendimento antigo já devolvido e um novo em aberto. Fictícia, no Demo."""
    cur = banco.cursor(dictionary=True)
    cur.execute("""SELECT s.SolicitacaoID FROM solicitacoes s JOIN autorizacao a USING(SolicitacaoID)
                    WHERE a.StatusID NOT IN (14, 15, 16, 37) LIMIT 1""")
    sid = cur.fetchone()["SolicitacaoID"]
    cur.execute("SELECT MAX(StatusHistoricoID) m FROM autorizacaostatushistorico WHERE SolicitacaoID=%s", (sid,))
    hist_antes = cur.fetchone()["m"]
    cur.execute("SELECT StatusID, StatusHistoricoID FROM autorizacao WHERE SolicitacaoID=%s", (sid,))
    aut_antes = cur.fetchone()
    cur.execute("SELECT OrientadorID FROM orientadores ORDER BY OrientadorID LIMIT 1")
    orient = cur.fetchone()["OrientadorID"]
    cur.execute("""INSERT INTO autorizacaostatushistorico (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                   VALUES (%s, 2, 'teste pytest', NOW(), 999)""", (sid,))
    cur.execute("""INSERT INTO agendamentos (SolicitacaoID, OrientadorID, DataAgendamento, StatusAgendamento,
                                             DevolvidoEm, DevolvidoMotivo)
                   VALUES (%s, %s, NOW() - INTERVAL 10 DAY, 'Agendado', NOW() - INTERVAL 8 DAY, 'sem_baixa')""",
                (sid, orient))
    antigo = cur.lastrowid
    cur.execute("""INSERT INTO agendamentos (SolicitacaoID, OrientadorID, DataAgendamento, StatusAgendamento)
                   VALUES (%s, %s, NOW() + INTERVAL 1 DAY, 'Agendado')""", (sid, orient))
    novo = cur.lastrowid
    banco.commit()
    yield sid, antigo, novo
    cur.execute("DELETE FROM agendamentos WHERE AgendamentoID IN (%s, %s)", (antigo, novo))
    cur.execute("DELETE FROM autorizacaostatushistorico WHERE SolicitacaoID=%s AND StatusHistoricoID > %s",
                (sid, hist_antes))
    cur.execute("UPDATE autorizacao SET StatusID=%s, StatusHistoricoID=%s WHERE SolicitacaoID=%s",
                (aut_antes["StatusID"], aut_antes["StatusHistoricoID"], sid))
    banco.commit()
    cur.close()


def test_realizado_em_atendimento_devolvido_leva_a_documentacao(cliente_do_perfil, banco, guia_com_atendimento_devolvido):
    sid, antigo, novo = guia_com_atendimento_devolvido
    r = cliente_do_perfil(ADMIN).post(f"/agenda/{antigo}/acao", {"acao": "finalizar"})
    assert r.status in (302, 303)
    banco.commit()
    cur = banco.cursor(dictionary=True)
    cur.execute("""SELECT StatusID FROM autorizacaostatushistorico WHERE SolicitacaoID=%s
                    ORDER BY StatusHistoricoID DESC LIMIT 1""", (sid,))
    assert cur.fetchone()["StatusID"] == 4
    cur.execute("SELECT StatusAgendamento FROM agendamentos WHERE AgendamentoID=%s", (novo,))
    assert cur.fetchone()["StatusAgendamento"] == "Cancelado"
    cur.close()
