"""Exames e grupos de procedimento fora do fluxo.

Exame (ou grupo de procedimento do MV inteiro) desligado não entra na fila de
exames: nem para autorização, nem para "agendar direto". O sincronizador
(sincronizar_exames_mv.py) pula esses pedidos.

  exames_catalogo.NoFluxo     por exame; 0 = fora. Vale para o exame unificado
                              inteiro (todos os códigos dele no MV).
  exames_grupos_fluxo         por grupo de procedimento (GrupoNome). Grupo
                              desligado tira todos os exames dele, inclusive
                              os que o MV trouxer depois — por isso é tabela
                              própria, e não um UPDATE nos exames do grupo.

Desligar não apaga a regra de autorização por convênio: religou, ela volta como
estava.
"""
from datetime import datetime

from app.utils import exames_unificados

_PRONTO = False


def garantir(cur):
    global _PRONTO
    if _PRONTO:
        return
    cur.execute("SHOW COLUMNS FROM exames_catalogo LIKE 'NoFluxo'")
    if not cur.fetchall():
        cur.execute("ALTER TABLE exames_catalogo ADD COLUMN NoFluxo TINYINT(1) NOT NULL DEFAULT 1")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS exames_grupos_fluxo (
            GrupoNome   VARCHAR(120) NOT NULL PRIMARY KEY,
            NoFluxo     TINYINT(1) NOT NULL DEFAULT 1,
            AlteradoEm  DATETIME NOT NULL,
            AlteradoPor VARCHAR(150) NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    _PRONTO = True


def _v(r, k, i):
    return r[k] if isinstance(r, dict) else r[i]


def grupos_fora(cur):
    """Nomes dos grupos de procedimento desligados."""
    garantir(cur)
    cur.execute("SELECT GrupoNome FROM exames_grupos_fluxo WHERE NoFluxo = 0")
    return {_v(r, "GrupoNome", 0) for r in cur.fetchall()}


def definir_exame(cur, exame_catalogo_id, no_fluxo):
    """Liga/desliga o exame — e os outros códigos do mesmo exame unificado.
    Devolve os ExameCatalogoID alterados."""
    garantir(cur)
    alvos = exames_unificados.irmaos(cur, [exame_catalogo_id])
    if not alvos:
        return []
    ph = ",".join(["%s"] * len(alvos))
    cur.execute(f"UPDATE exames_catalogo SET NoFluxo = %s WHERE ExameCatalogoID IN ({ph})",
                [1 if no_fluxo else 0, *alvos])
    return alvos


def definir_grupo(cur, grupo, no_fluxo, autor=None):
    garantir(cur)
    cur.execute("""INSERT INTO exames_grupos_fluxo (GrupoNome, NoFluxo, AlteradoEm, AlteradoPor)
                   VALUES (%s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE NoFluxo = VALUES(NoFluxo), AlteradoEm = VALUES(AlteradoEm),
                                           AlteradoPor = VALUES(AlteradoPor)""",
                (grupo, 1 if no_fluxo else 0, datetime.now(), str(autor)[:150] if autor else None))


def definir_exames(cur, ids, no_fluxo):
    """Liga/desliga vários exames de uma vez (e os códigos irmãos de cada
    exame unificado). Devolve quantos cadastros mudaram de lista."""
    garantir(cur)
    alvos = exames_unificados.irmaos(cur, ids)
    if not alvos:
        return 0
    ph = ",".join(["%s"] * len(alvos))
    cur.execute(f"UPDATE exames_catalogo SET NoFluxo = %s WHERE ExameCatalogoID IN ({ph})",
                [1 if no_fluxo else 0, *alvos])
    return len(alvos)
