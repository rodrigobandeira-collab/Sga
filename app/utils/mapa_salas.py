"""Quais salas do MV aparecem no Mapa cirúrgico.

O MV tem salas que não interessam ao mapa (endoscopia, salas desativadas que
seguem cadastradas). A escolha é do hospital, em Configurações › Salas do mapa,
e fica aqui: uma linha por sala ESCONDIDA. Sala sem linha aparece — assim uma
sala nova criada no MV entra no mapa sozinha, sem ninguém lembrar de ligá-la.
"""
from app.utils.esquema import uma_vez

DDL = """
CREATE TABLE IF NOT EXISTS mapa_salas_ocultas (
    SalaCod      INT          NOT NULL PRIMARY KEY,
    SalaNome     VARCHAR(120) NULL,
    OcultadaEm   DATETIME     NOT NULL,
    OcultadaPor  VARCHAR(100) NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


def garantir(cur):
    if uma_vez("mapa_salas_ocultas"):
        cur.execute(DDL)


def ocultas(cur):
    """Conjunto de CD_SAL_CIR escondidos do mapa."""
    garantir(cur)
    cur.execute("SELECT SalaCod FROM mapa_salas_ocultas")
    return {int(r["SalaCod"] if isinstance(r, dict) else r[0]) for r in cur.fetchall()}


def definir(cur, sala_cod, visivel, sala_nome=None, usuario=None):
    """Mostra ou esconde a sala. Não faz commit."""
    garantir(cur)
    if visivel:
        cur.execute("DELETE FROM mapa_salas_ocultas WHERE SalaCod = %s", (int(sala_cod),))
    else:
        cur.execute("""INSERT INTO mapa_salas_ocultas (SalaCod, SalaNome, OcultadaEm, OcultadaPor)
                       VALUES (%s, %s, NOW(), %s)
                       ON DUPLICATE KEY UPDATE SalaNome = VALUES(SalaNome)""",
                    (int(sala_cod), (sala_nome or "")[:120] or None, (usuario or "")[:100] or None))
