#!/usr/bin/env python3
"""
Auditoria local do painel (SQLite). Fica fora do MV de propósito: registra toda
tentativa de operação — inclusive as simuladas e as que falharam — com quem,
quando, o quê e o payload completo, sem depender de nenhuma tabela do MV.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent / "data" / "auditoria.db"
_lock = threading.Lock()

_DDL = """
CREATE TABLE IF NOT EXISTS operacao (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    dh          TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    usuario     TEXT    NOT NULL,
    acao        TEXT    NOT NULL,
    alvo        TEXT,
    detalhe     TEXT,
    afetados    INTEGER,
    simulado    INTEGER NOT NULL DEFAULT 0,
    erro        TEXT
);
CREATE INDEX IF NOT EXISTS ix_operacao_dh ON operacao(dh);
CREATE INDEX IF NOT EXISTS ix_operacao_usuario ON operacao(usuario);
"""


def _con() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.executescript(_DDL)
    return con


def registrar(*, acao: str, usuario: str, alvo: dict[str, Any] | None = None,
              detalhe: dict[str, Any] | None = None, afetados: int | None = None,
              simulado: bool = False, erro: str | None = None) -> None:
    with _lock, _con() as con:
        con.execute(
            "INSERT INTO operacao (usuario, acao, alvo, detalhe, afetados, simulado, erro)"
            " VALUES (?,?,?,?,?,?,?)",
            (usuario, acao, json.dumps(alvo or {}, ensure_ascii=False),
             json.dumps(detalhe or {}, ensure_ascii=False, default=str),
             afetados, 1 if simulado else 0, erro),
        )


def listar(limite: int = 200, usuario: str | None = None,
           acao: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM operacao WHERE 1=1"
    params: list[Any] = []
    if usuario:
        sql += " AND usuario = ?"
        params.append(usuario)
    if acao:
        sql += " AND acao = ?"
        params.append(acao)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limite)
    with _lock, _con() as con:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
