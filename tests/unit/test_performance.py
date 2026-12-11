"""Unitários das ferramentas de desempenho (sem banco, sem rede)."""
import gzip
import threading
import time

from app.utils import vigia
from scripts.performance import resumo_lentidao as rl


def test_rota_troca_numeros_por_id():
    assert rl._rota("/central/cirurgia/dia/26270/admitir?x=1") == "/central/cirurgia/dia/<id>/admitir"
    assert rl._rota("/listar_anexos/M100464") == "/listar_anexos/<id>"
    assert rl._rota("/historico/N12345B") == "/historico/<id>"
    assert rl._rota("/lembretes/pendentes") == "/lembretes/pendentes"


def test_percentil():
    assert rl._p(list(range(1, 101)), .95) == 95
    assert rl._p([7.0], .95) == 7.0


def test_resumo_le_log_e_descarta_query(tmp_path, monkeypatch):
    (tmp_path / "sgc.log").write_text(
        "[LENTO] 2.00s GET /exames?busca=FULANO @10/12 10:00:00 -> 200\n"
        "[LENTO] 4.00s GET /exames @10/12 10:01:00 -> 200\n"
        "[AVISO] Pool indisponível (x); abrindo conexão direta.\n"
        "[VIGIA] 3 requisição(ões) em andamento @10/12 10:02:00; a mais antiga há 25s:\n",
        encoding="utf-8")
    with gzip.open(tmp_path / "sgc.log-20991231.gz", "wt", encoding="utf-8") as fh:
        fh.write("[LENTO] 1.50s POST /cirurgia/inserir @30/12 09:00:00 -> 200\n")
    monkeypatch.setattr(rl, "RAIZ", str(tmp_path))
    _arqs, por_rota, por_dia, vig, pool = rl.resumir(dias=7)
    assert sorted(por_rota["GET /exames"]) == [2.0, 4.0]
    assert por_rota["POST /cirurgia/inserir"] == [1.5]
    assert (vig, pool) == (1, 1)
    md = rl.markdown(7, 10)
    assert "FULANO" not in md


def test_vigia_registra_e_libera():
    vigia.entrou("GET", "/teste")
    try:
        assert any(r == "/teste" for _s, _m, r in vigia.em_andamento())
    finally:
        vigia.saiu()
    assert not any(r == "/teste" for _s, _m, r in vigia.em_andamento())


def test_vigia_pilhas_sem_variaveis():
    pronto = threading.Event()

    def parado():
        segredo_do_paciente = "NOME DO PACIENTE"   # noqa: F841 — não pode ir para a pilha
        pronto.set()
        time.sleep(0.5)

    t = threading.Thread(target=parado, name="presa")
    t.start()
    pronto.wait()
    texto = "\n".join(vigia._pilhas({t.ident: "presa"}))
    t.join()
    assert "NOME DO PACIENTE" not in texto
