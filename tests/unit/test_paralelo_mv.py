"""Consultas ao MV em paralelo enxergam a sessão (modo treinamento escolhe o MV por ela)."""
import threading

from flask import Flask, session

from app.utils import mv_centro_cirurgico as cc


def test_paralelo_leva_a_sessao_e_devolve_por_nome(monkeypatch):
    vistos = []

    def falso(sql, params=None):
        vistos.append((threading.get_ident(), session.get("modo")))
        return [{"sql": sql, "p": params}]

    monkeypatch.setattr(cc, "_fetch", falso)
    app = Flask("t")
    app.secret_key = "x"
    with app.test_request_context("/"):
        session["modo"] = "treinamento"
        r = cc._paralelo({"a": ("SELECT 1", {"x": 1}), "b": ("SELECT 2", {}), "c": ("SELECT 3", {})})
    assert r["a"] == [{"sql": "SELECT 1", "p": {"x": 1}}]
    assert r["c"][0]["sql"] == "SELECT 3"
    assert all(m == "treinamento" for _t, m in vistos)
    assert len(vistos) == 3


def test_paralelo_fora_de_requisicao(monkeypatch):
    monkeypatch.setattr(cc, "_fetch", lambda sql, params=None: [sql])
    assert cc._paralelo({"a": ("Q1", {}), "b": ("Q2", {})}) == {"a": ["Q1"], "b": ["Q2"]}
    assert cc._paralelo({}) == {}
