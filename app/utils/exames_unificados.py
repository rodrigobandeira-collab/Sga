"""Exames unificados: o mesmo exame cadastrado no MV com nomes diferentes.

O MV tem, para o mesmo exame, vários cadastros (monocular e binocular, a versão
"- BINOCULAR" com código de faturamento interno, "TC DE COERENCIA OPTICA" e
"TOMOGRAFIA DE COERENCIA OPTICA"...). O catálogo mostra cada exame uma vez, com
os cadastros dele embaixo.

A unificação vale por grupo (exames_unificados.GrupoNome): o grupo que tem ao
menos um exame unificado passa a ser "tratado", e todo cadastro dele que ainda
não foi direcionado a um exame aparece como pendência de ajuste — é assim que um
exame novo vindo do MV não passa despercebido. Grupos sem unificação (o
laboratório, por exemplo) continuam como antes.

O vínculo fica em tabela própria, e não numa coluna de exames_catalogo: o
sincronizador regrava o catálogo todo dia e não precisa saber disto.
"""
from datetime import datetime

_PRONTO = False


def garantir(cur):
    global _PRONTO
    if _PRONTO:
        return
    cur.execute("""
        CREATE TABLE IF NOT EXISTS exames_unificados (
            ExameUnificadoID INT AUTO_INCREMENT PRIMARY KEY,
            GrupoNome        VARCHAR(120) NOT NULL,
            Nome             VARCHAR(255) NOT NULL,
            CriadoEm         DATETIME NOT NULL,
            CriadoPor        VARCHAR(150) NULL,
            UNIQUE KEY uk_unificado (GrupoNome, Nome)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS exames_unificados_cadastro (
            ExameCatalogoID  INT NOT NULL PRIMARY KEY,
            ExameUnificadoID INT NOT NULL,
            VinculadoEm      DATETIME NOT NULL,
            VinculadoPor     VARCHAR(150) NULL,
            KEY ix_unificado (ExameUnificadoID)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    _PRONTO = True


def _v(r, k, i):
    return r[k] if isinstance(r, dict) else r[i]


def grupos_tratados(cur):
    """Grupos que já têm exames unificados."""
    garantir(cur)
    cur.execute("SELECT DISTINCT GrupoNome FROM exames_unificados")
    return {_v(r, "GrupoNome", 0) for r in cur.fetchall()}


def exames_por_grupo(cur, grupos):
    """{grupo: [{"id", "nome"}, ...]} — as opções para direcionar uma pendência."""
    garantir(cur)
    if not grupos:
        return {}
    ph = ",".join(["%s"] * len(grupos))
    cur.execute(f"""SELECT ExameUnificadoID, GrupoNome, Nome FROM exames_unificados
                     WHERE GrupoNome IN ({ph}) ORDER BY Nome""", list(grupos))
    saida = {}
    for r in cur.fetchall():
        saida.setdefault(_v(r, "GrupoNome", 1), []).append(
            {"id": _v(r, "ExameUnificadoID", 0), "nome": _v(r, "Nome", 2)})
    return saida


def vinculos(cur, ids):
    """{ExameCatalogoID: {"id", "nome"}} dos cadastros já direcionados."""
    garantir(cur)
    ids = [int(i) for i in ids if i]
    if not ids:
        return {}
    ph = ",".join(["%s"] * len(ids))
    cur.execute(f"""SELECT c.ExameCatalogoID, u.ExameUnificadoID, u.Nome
                      FROM exames_unificados_cadastro c
                      JOIN exames_unificados u ON u.ExameUnificadoID = c.ExameUnificadoID
                     WHERE c.ExameCatalogoID IN ({ph})""", ids)
    return {_v(r, "ExameCatalogoID", 0): {"id": _v(r, "ExameUnificadoID", 1), "nome": _v(r, "Nome", 2)}
            for r in cur.fetchall()}


def direcionar(cur, exame_catalogo_id, autor, exame_unificado_id=None, novo_nome=None):
    """Liga o cadastro do MV a um exame unificado existente ou a um novo (do mesmo
    grupo). Devolve (exame_unificado_id, erro)."""
    garantir(cur)
    cur.execute("SELECT GrupoNome FROM exames_catalogo WHERE ExameCatalogoID = %s", (int(exame_catalogo_id),))
    r = cur.fetchone()
    if not r:
        return None, "Exame não encontrado no catálogo."
    grupo = _v(r, "GrupoNome", 0)
    if not grupo:
        return None, "Exame sem grupo no MV não pode ser unificado."
    agora = datetime.now()
    if novo_nome:
        nome = " ".join(str(novo_nome).upper().split())[:255]
        cur.execute("SELECT ExameUnificadoID FROM exames_unificados WHERE GrupoNome = %s AND Nome = %s",
                    (grupo, nome))
        achado = cur.fetchone()
        if achado:
            exame_unificado_id = _v(achado, "ExameUnificadoID", 0)
        else:
            cur.execute("""INSERT INTO exames_unificados (GrupoNome, Nome, CriadoEm, CriadoPor)
                           VALUES (%s, %s, %s, %s)""", (grupo, nome, agora, autor))
            exame_unificado_id = cur.lastrowid
    else:
        cur.execute("SELECT GrupoNome FROM exames_unificados WHERE ExameUnificadoID = %s",
                    (int(exame_unificado_id or 0),))
        u = cur.fetchone()
        if not u:
            return None, "Escolha o exame para onde direcionar."
        if _v(u, "GrupoNome", 0) != grupo:
            return None, "O exame escolhido é de outro grupo."
    cur.execute("""INSERT INTO exames_unificados_cadastro
                       (ExameCatalogoID, ExameUnificadoID, VinculadoEm, VinculadoPor)
                   VALUES (%s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE ExameUnificadoID = VALUES(ExameUnificadoID),
                                           VinculadoEm = VALUES(VinculadoEm),
                                           VinculadoPor = VALUES(VinculadoPor)""",
                (int(exame_catalogo_id), int(exame_unificado_id), agora, autor))
    herdar_regra(cur, exame_catalogo_id, autor)
    # Exame unificado que ficou sem cadastro (todos foram movidos) some da lista.
    cur.execute("""DELETE u FROM exames_unificados u
                    WHERE NOT EXISTS (SELECT 1 FROM exames_unificados_cadastro c
                                       WHERE c.ExameUnificadoID = u.ExameUnificadoID)""")
    return int(exame_unificado_id), None


def irmaos(cur, exame_catalogo_ids):
    """Os cadastros do MV que são o mesmo exame unificado dos informados
    (eles inclusos). Cadastro sem unificação devolve só ele mesmo.

    A regra de autorização vale para o exame, não para o código: marcar o
    convênio no 367 (mapeamento monocular) tem de valer também no 908 e no 909,
    senão o pedido que chega com o outro código passa sem autorização."""
    garantir(cur)
    ids = sorted({int(i) for i in exame_catalogo_ids if i})
    if not ids:
        return []
    ph = ",".join(["%s"] * len(ids))
    cur.execute(f"""SELECT o.ExameCatalogoID
                      FROM exames_unificados_cadastro c
                      JOIN exames_unificados_cadastro o ON o.ExameUnificadoID = c.ExameUnificadoID
                     WHERE c.ExameCatalogoID IN ({ph})""", ids)
    return sorted(set(ids) | {_v(r, "ExameCatalogoID", 0) for r in cur.fetchall()})


def herdar_regra(cur, exame_catalogo_id, autor=None):
    """Cadastro recém-direcionado passa a ter os convênios do exame unificado
    (os dos irmãos). Sem irmão com regra, não mexe no que o cadastro já tem."""
    exame_catalogo_id = int(exame_catalogo_id)
    outros = [i for i in irmaos(cur, [exame_catalogo_id]) if i != exame_catalogo_id]
    if not outros:
        return
    ph = ",".join(["%s"] * len(outros))
    cur.execute(f"SELECT DISTINCT ConvenioCod FROM exames_catalogo_convenio WHERE ExameCatalogoID IN ({ph})",
                outros)
    convs = sorted({_v(r, "ConvenioCod", 0) for r in cur.fetchall()})
    if not convs:
        return
    cur.execute("DELETE FROM exames_catalogo_convenio WHERE ExameCatalogoID = %s", (exame_catalogo_id,))
    cur.executemany("""INSERT INTO exames_catalogo_convenio (ExameCatalogoID, ConvenioCod, NomeUsuario)
                       VALUES (%s, %s, %s)""",
                    [(exame_catalogo_id, c, str(autor)[:100] if autor else None) for c in convs])
    cur.execute("UPDATE exames_catalogo SET RequerAutorizacao = 1 WHERE ExameCatalogoID = %s",
                (exame_catalogo_id,))
