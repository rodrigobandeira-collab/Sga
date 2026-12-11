import threading
import time

import pytest

from app.utils import cache_curto


def test_guarda_dentro_do_prazo_e_devolve_copia():
    chamadas = []
    f = lambda: chamadas.append(1) or {"itens": [1, 2]}
    a = cache_curto.memo(("t", "copia"), 5, f)
    a["itens"].append(99)                       # quem chama mexe na cópia
    b = cache_curto.memo(("t", "copia"), 5, f)
    assert b == {"itens": [1, 2]}
    assert len(chamadas) == 1


def test_vence():
    n = []
    cache_curto.memo(("t", "vence"), 0.05, lambda: n.append(1))
    time.sleep(0.1)
    cache_curto.memo(("t", "vence"), 0.05, lambda: n.append(1))
    assert len(n) == 2


def test_erro_nao_fica_guardado():
    def falha():
        raise RuntimeError("MV fora")
    with pytest.raises(RuntimeError):
        cache_curto.memo(("t", "erro"), 5, falha)
    assert cache_curto.memo(("t", "erro"), 5, lambda: "ok") == "ok"


def test_pedidos_simultaneos_iguais_executam_uma_vez():
    n = []
    def lento():
        n.append(1)
        time.sleep(0.3)
        return 42
    res = []
    ts = [threading.Thread(target=lambda: res.append(cache_curto.memo(("t", "rajada"), 5, lento)))
          for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert res == [42] * 8
    assert len(n) == 1
