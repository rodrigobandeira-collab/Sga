"""Lembretes: resposta rápida e um usuário não mexe no lembrete do outro."""
import time
import uuid

import pytest

pytestmark = pytest.mark.integracao

ADMIN, OUTRO = 1, 2
MARCA = "TESTE-PYTEST"


@pytest.fixture
def lembrete_do_admin(cliente_do_perfil, banco):
    """Cria um lembrete vencido do admin no Demo e apaga no fim."""
    cli = cliente_do_perfil(ADMIN)
    # Mensagem única: o SGI devolve a resposta guardada para um POST idêntico
    # repetido (proteção contra clique duplo), sem gravar de novo.
    r = cli.post("/lembretes/registrar", {"SolicitacaoID": MARCA, "DataHora": "2020-01-01T08:00",
                                          "Mensagem": f"pytest {uuid.uuid4().hex}"})
    assert r.status == 200, r.texto
    lid = r.json()["LembreteID"]
    yield cli, lid
    cur = banco.cursor()
    cur.execute("DELETE FROM lembretes_autorizacao WHERE SolicitacaoID=%s", (MARCA,))
    banco.commit()
    cur.close()


@pytest.mark.parametrize("rota", ["/lembretes/pendentes", "/lembretes/ativos"])
def test_lista_responde_rapido(cliente_do_perfil, rota):
    cli = cliente_do_perfil(ADMIN)
    tempos = []
    for _ in range(5):
        t = time.perf_counter()
        r = cli.get(rota)
        tempos.append(time.perf_counter() - t)
        assert r.status == 200
        assert r.json()["success"] is True
    # consulta de milissegundos: com folga para a máquina compartilhada
    assert sorted(tempos)[len(tempos) // 2] < 0.5, tempos


def test_pendente_aparece_com_destino(lembrete_do_admin):
    cli, lid = lembrete_do_admin
    itens = cli.get("/lembretes/pendentes").json()["lembretes"]
    meu = [l for l in itens if l["LembreteID"] == lid]
    assert meu, "lembrete vencido não apareceu nos pendentes"
    assert set(meu[0]) >= {"SolicitacaoID", "Quando", "url", "StatusID", "Tela", "PacienteNome"}


def test_outro_usuario_nao_desliga_meu_lembrete(lembrete_do_admin, cliente_do_perfil):
    _cli, lid = lembrete_do_admin
    outro = cliente_do_perfil(OUTRO)
    r = outro.post("/lembretes/finalizar", {"LembreteID": lid})
    assert r.status == 403
    assert all(l["LembreteID"] != lid for l in outro.get("/lembretes/ativos").json()["lembretes"])


def test_dono_desliga(lembrete_do_admin):
    cli, lid = lembrete_do_admin
    assert cli.post("/lembretes/finalizar", {"LembreteID": lid}).status == 200
    assert all(l["LembreteID"] != lid for l in cli.get("/lembretes/ativos").json()["lembretes"])
