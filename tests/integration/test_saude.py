import pytest

pytestmark = pytest.mark.integracao


def test_live_sem_login(anonimo):
    r = anonimo.get("/health/live")
    assert r.status == 200
    assert r.json() == {"status": "ok"}


def test_ready_sem_login_e_sem_detalhe_interno(anonimo):
    r = anonimo.get("/health/ready")
    assert r.status == 200
    corpo = r.json()
    assert corpo == {"status": "ok"}
    # nada de host, versão, usuário ou mensagem de erro na resposta
    for proibido in ("host", "versao", "version", "erro", "error", "mysql", "3317"):
        assert proibido not in r.texto.lower()
    assert r.headers.get("Cache-Control") == "no-store"
