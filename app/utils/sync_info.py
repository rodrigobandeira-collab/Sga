"""Última/próxima sincronização com o MV, para mostrar nas filas.

Os sincronizadores (sincronizar_mv.py / sincronizar_exames_mv.py) rodam como
daemon e, a cada rodada, gravam a hora em `sync_status`. Aqui a tela lê essa
marca e calcula a próxima (última + intervalo). Se o daemon ainda não gravou
nada (ou a tabela não existe), devolve tudo vazio — a tela só não mostra.
"""
from datetime import timedelta

from app.utils.database import get_mysql_connection


def _fmt(dt):
    return dt.strftime("%d/%m/%Y %H:%M") if dt else None


def info_sincronizacao(origem):
    """origem: 'cirurgia' ou 'exames'. Devolve última e próxima (dt e formatadas)."""
    r = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute("SELECT UltimaExecucao, IntervaloSeg FROM sync_status WHERE Origem = %s",
                        (origem,))
            r = cur.fetchone()
        finally:
            cur.close()
            conn.close()
    except Exception:
        r = None

    if not r or not r.get("UltimaExecucao"):
        return {"ultima": None, "proxima": None, "ultima_fmt": None, "proxima_fmt": None}

    ultima = r["UltimaExecucao"]
    intervalo = r.get("IntervaloSeg") or 300
    proxima = ultima + timedelta(seconds=intervalo)
    return {"ultima": ultima, "proxima": proxima,
            "ultima_fmt": _fmt(ultima), "proxima_fmt": _fmt(proxima)}
