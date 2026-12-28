"""MedSênior com login por uma pessoa: validação do arquivo lido e guias que entram na importação."""
import importlib.util
import os
from datetime import datetime, timedelta, timezone

import pytest

from app.utils import medsenior_auto as ms
from app.utils import medsenior_portal as mp

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location("medsenior_sessao", os.path.join(RAIZ, "scripts", "medsenior_sessao.py"))
sessao = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sessao)
AGORA = datetime(2026, 12, 21, 18, 0, tzinfo=timezone.utc)


def _dados(n, **k):
    return {"numero": n, "situacao": "Autorizado", "sequencias": [{"situacao": "Autorizado", "senha": "ABC1"}],
            "itens": [{"situacao": "Aprovado"}], **k}


def _doc(pedidos, inicio="2026-12-21T17:00:00.000Z", fluxo="consultar"):
    return {"fluxo": fluxo, "inicio": inicio, "completo": True, "pedidos": pedidos}


def test_so_entra_leitura_boa():
    lidos = sessao.ler_resultado(_doc([
        {"numero": "11111111", "resultado": "ok", "dados": _dados("11111111")},
        {"numero": "22222222", "resultado": "erro"},
        {"numero": "33333333", "resultado": "nao_encontrado"},
        {"numero": "44444444", "resultado": "ok", "dados": _dados("11111111")},  # dados de outro pedido
    ]), AGORA)
    assert set(lidos) == {"11111111", "33333333"} and lidos["33333333"] is None
    para, _sit, _neg, senha = ms.avaliar([lidos["11111111"]])
    assert (para, senha) == (ms.AUTORIZADA, "ABC1")
    guias = [{"SolicitacaoID": "A", "NumeroPedido": "11111111"}, {"SolicitacaoID": "B", "NumeroPedido": "11111111 22222222"},
             {"SolicitacaoID": "C", "NumeroPedido": None}]
    prontas, faltam = sessao.separar(guias, lidos, ms.numeros)
    assert [r["SolicitacaoID"] for r in prontas] == ["A"] and [r["SolicitacaoID"] for r in faltam] == ["B"]


@pytest.mark.parametrize("doc", [
    _doc([], fluxo="atualizarStatus"), _doc([], inicio=None), _doc([], inicio="2026-12-21T17:00:00"), [],
    _doc([], inicio=(AGORA - timedelta(hours=13)).isoformat()), _doc([], inicio=(AGORA + timedelta(hours=1)).isoformat()),
])
def test_arquivo_velho_ou_errado_e_recusado(doc):
    with pytest.raises(sessao.Invalido):
        sessao.ler_resultado(doc, AGORA)


@pytest.mark.parametrize("utc,esperado", [(datetime(2026, 12, 21, 16, 59), False), (datetime(2026, 12, 21, 17, 1), True), (None, False)])
def test_guia_que_mudou_depois_da_leitura(utc, esperado):
    class Cur:
        def execute(self, *_a):
            pass

        def fetchone(self):
            return {"utc": utc}
    assert sessao.mudou_depois(Cur(), "A", datetime(2026, 12, 21, 17, 0, tzinfo=timezone.utc)) is esperado


def test_leitor_do_navegador_e_o_mesmo_do_servico():
    with open(os.path.join(RAIZ, "portal-credenciado", "config", "scripts", "ler-pedido.js"), encoding="utf-8") as f:
        assert mp._JS_LER.strip() in f.read()
