"""Quem pode ver o quê: login exigido e travas por perfil."""
import pytest

pytestmark = pytest.mark.integracao

ADMIN, MEDICO, SECRETARIA = 1, 7, 12


@pytest.mark.parametrize("rota", ["/fluxo_geral", "/historico", "/exames", "/lembretes/ativos",
                                  "/lembretes/pendentes", "/treinamento/"])
def test_sem_login_vai_para_o_login(anonimo, rota):
    r = anonimo.get(rota)
    assert r.status in (302, 401)
    if r.status == 302:
        assert "/login" in r.destino


def test_secretaria_entra_no_fluxo_geral(cliente_do_perfil):
    r = cliente_do_perfil(SECRETARIA).get("/")
    assert r.status == 302
    assert "/fluxo_geral" in r.destino


def test_secretaria_nao_ve_auditoria(cliente_do_perfil, banco):
    cur = banco.cursor()
    cur.execute("SELECT SolicitacaoID FROM solicitacoes LIMIT 1")
    sid = cur.fetchone()[0]
    cur.close()
    assert cliente_do_perfil(SECRETARIA).get(f"/auditoria/{sid}/modal").status == 403
    assert cliente_do_perfil(ADMIN).get(f"/auditoria/{sid}/modal").status == 200


@pytest.mark.parametrize("perfil", [SECRETARIA, MEDICO])
def test_portal_de_treinamento_so_do_admin(cliente_do_perfil, perfil):
    assert cliente_do_perfil(perfil).get("/treinamento/").status == 403
    assert cliente_do_perfil(ADMIN).get("/treinamento/").status == 200


def test_medico_nao_grava(cliente_do_perfil):
    """Modo médico é só consulta: um POST de gravação é recusado antes da rota."""
    r = cliente_do_perfil(MEDICO).post("/lembretes/registrar", {
        "SolicitacaoID": "TESTE-MEDICO", "DataHora": "2030-01-01T08:00", "Mensagem": "teste"})
    assert r.status == 403
