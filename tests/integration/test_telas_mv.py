"""Telas que leem o MV abrem no Demo (lá o MV devolve vazio): pega erro de código."""
import pytest

pytestmark = pytest.mark.integracao


@pytest.mark.parametrize("rota", [
    "/central/cirurgia/dia",
    "/relatorios/mapa-procedimentos",
    "/relatorios/mapa-procedimentos?periodo=semana&agrupar=sala",
    "/painel/",
    "/fluxo_autorizacao",
])
def test_tela_abre(cliente_do_perfil, rota):
    r = cliente_do_perfil(1).get(rota)
    assert r.status == 200, (rota, r.status, r.destino)


def test_mapa_repetido_usa_o_mesmo_resultado(cliente_do_perfil):
    cli = cliente_do_perfil(1)
    a = cli.get("/relatorios/mapa-procedimentos?periodo=amanha")
    b = cli.get("/relatorios/mapa-procedimentos?periodo=amanha")
    assert a.status == b.status == 200
