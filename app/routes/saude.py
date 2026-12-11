"""Saúde do serviço, para monitoramento (Uptime Kuma, Prometheus, systemd).

    /health/live   o processo responde. Não toca em banco nenhum.
    /health/ready  o processo consegue trabalhar: o MariaDB responde a um SELECT 1.
                   Com SGC_HEALTH_MV=1 testa também o MV, com resultado guardado
                   por 60 s para o monitor não virar carga no Oracle do hospital.

Sem login e sem detalhe interno na resposta (nada de host, versão ou mensagem de
erro): só "ok" ou "indisponivel" e o nome da dependência que falhou. O motivo
vai para o log do serviço.
"""
import os
import threading
import time

from flask import Blueprint, jsonify

bp = Blueprint("saude", __name__, url_prefix="/health")

_mv_cache = {"quando": 0.0, "ok": None}
_mv_lock = threading.Lock()


def _resposta(ok, falhas=()):
    corpo = {"status": "ok" if ok else "indisponivel"}
    if falhas:
        corpo["falhou"] = list(falhas)
    r = jsonify(corpo)
    r.headers["Cache-Control"] = "no-store"
    return r, (200 if ok else 503)


def _mariadb_ok():
    from app.utils.database import get_mysql_connection
    conn = cur = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.fetchall()
        return True
    except Exception as e:
        print(f"[HEALTH] MariaDB: {type(e).__name__}", flush=True)
        return False
    finally:
        for x in (cur, conn):
            try:
                x and x.close()
            except Exception:
                pass


def _mv_ok():
    with _mv_lock:
        if time.monotonic() - _mv_cache["quando"] < 60 and _mv_cache["ok"] is not None:
            return _mv_cache["ok"]
        ok = False
        try:
            from conexao_mv import get_mv_connection
            conn = get_mv_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT 1 FROM DUAL")
                cur.fetchall()
                cur.close()
                ok = True
            finally:
                conn.close()
        except Exception as e:
            print(f"[HEALTH] MV: {type(e).__name__}", flush=True)
        _mv_cache.update(quando=time.monotonic(), ok=ok)
        return ok


@bp.route("/live")
def live():
    return _resposta(True)


@bp.route("/ready")
def ready():
    falhas = []
    if not _mariadb_ok():
        falhas.append("mariadb")
    if os.environ.get("SGC_HEALTH_MV") == "1" and not _mv_ok():
        falhas.append("mv")
    return _resposta(not falhas, falhas)
