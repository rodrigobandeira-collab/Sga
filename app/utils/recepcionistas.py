"""Recepcionistas: quem pode admitir, vincular, confirmar e realizar cirurgias
pela tela Centro cirúrgico do dia — e com qual usuário do MV.

Cada recepcionista é um usuário do SGA ligado a uma matrícula do MV
(DBASGU.USUARIOS). É essa matrícula que fica no MV como autora: no atendimento
(ATENDIME.NM_USUARIO), no painel do centro cirúrgico e na confirmação da
cirurgia (CD_USUARIO_CONFIRMA). Sem o vínculo o SGA não grava — tudo sairia
assinado pelo usuário de integração, e no MV não daria para saber quem admitiu.

Toda ação da tela (gravada, simulada ou recusada) fica em
`centro_cirurgico_acoes`, com o usuário do SGA e o do MV.
"""
from datetime import datetime


def garantir(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS recepcionistas (
            RecepcionistaID INT AUTO_INCREMENT PRIMARY KEY,
            UsuarioID INT NOT NULL,
            UsuarioMV VARCHAR(20) NOT NULL,
            Ativo TINYINT(1) NOT NULL DEFAULT 1,
            CriadoEm DATETIME NOT NULL,
            CriadoPor VARCHAR(120) NULL,
            AlteradoEm DATETIME NULL,
            AlteradoPor VARCHAR(120) NULL,
            UNIQUE KEY uk_recep_usuario (UsuarioID)
        )""")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS centro_cirurgico_acoes (
            AcaoID INT AUTO_INCREMENT PRIMARY KEY,
            DataHora DATETIME NOT NULL,
            UsuarioID INT NULL,
            UsuarioNome VARCHAR(120) NULL,
            UsuarioMV VARCHAR(20) NULL,
            Acao VARCHAR(20) NOT NULL,
            Aviso INT NOT NULL,
            Paciente VARCHAR(255) NULL,
            Gravado TINYINT(1) NOT NULL DEFAULT 0,
            Resultado VARCHAR(500) NULL,
            Erro VARCHAR(500) NULL,
            KEY ix_cca_aviso (Aviso),
            KEY ix_cca_data (DataHora)
        )""")


def _v(r, k, i):
    return r[k] if isinstance(r, dict) else r[i]


def listar(cur):
    garantir(cur)
    cur.execute("""SELECT r.RecepcionistaID, r.UsuarioID, u.Nome, u.Login, r.UsuarioMV, r.Ativo,
                          r.CriadoEm, r.CriadoPor, r.AlteradoEm, r.AlteradoPor
                     FROM recepcionistas r LEFT JOIN usuarios u ON u.UsuarioID = r.UsuarioID
                    ORDER BY r.Ativo DESC, u.Nome""")
    return cur.fetchall()


def salvar(cur, usuario_id, usuario_mv, ativo, autor):
    """Cria ou atualiza. Devolve mensagem de erro ou None."""
    from app.utils import mv_usuario
    garantir(cur)
    usuario_mv = (usuario_mv or "").strip().upper()
    if not str(usuario_id or "").isdigit():
        return "Escolha o usuário do SGI."
    if not usuario_mv:
        return "Informe o usuário do MV."
    if not mv_usuario.existe_no_mv(usuario_mv):
        return f"O usuário {usuario_mv} não existe no MV."
    agora = datetime.now()
    cur.execute("SELECT RecepcionistaID FROM recepcionistas WHERE UsuarioID = %s", (int(usuario_id),))
    if cur.fetchone():
        cur.execute("""UPDATE recepcionistas SET UsuarioMV = %s, Ativo = %s, AlteradoEm = %s, AlteradoPor = %s
                        WHERE UsuarioID = %s""", (usuario_mv, 1 if ativo else 0, agora, autor, int(usuario_id)))
    else:
        cur.execute("""INSERT INTO recepcionistas (UsuarioID, UsuarioMV, Ativo, CriadoEm, CriadoPor)
                       VALUES (%s, %s, %s, %s, %s)""", (int(usuario_id), usuario_mv, 1 if ativo else 0, agora, autor))
    # A matrícula vale também para o resto do SGA (aviso de cirurgia, orçamento).
    try:
        cur.execute("UPDATE usuarios SET UsuarioMV = %s WHERE UsuarioID = %s", (usuario_mv, int(usuario_id)))
    except Exception as e:
        print(f"[RECEPCIONISTAS] usuarios.UsuarioMV: {e}")
    return None


PERFIL_RECEPCIONISTA = 10


def _do_perfil(cur, usuario_id):
    """Quem tem o perfil Recepcionista e a matrícula do MV no cadastro do usuário já é recepcionista,
    sem precisar da linha em Configurações › Recepcionistas. Uma linha desativada lá continua barrando."""
    cur.execute("SELECT 1 FROM recepcionistas WHERE UsuarioID = %s", (int(usuario_id),))
    if cur.fetchone():
        return None
    cur.execute("""SELECT UsuarioID, Nome, UPPER(TRIM(UsuarioMV)) UsuarioMV FROM usuarios
                    WHERE UsuarioID = %s AND PerfilID = %s AND Ativo = 1
                      AND COALESCE(TRIM(UsuarioMV), '') <> ''""", (int(usuario_id), PERFIL_RECEPCIONISTA))
    return cur.fetchone()


def do_usuario(cur, usuario_id):
    """{UsuarioID, Nome, UsuarioMV} do recepcionista ativo, ou None."""
    if not usuario_id:
        return None
    garantir(cur)
    cur.execute("""SELECT r.UsuarioID, u.Nome, r.UsuarioMV FROM recepcionistas r
                     LEFT JOIN usuarios u ON u.UsuarioID = r.UsuarioID
                    WHERE r.UsuarioID = %s AND r.Ativo = 1""", (int(usuario_id),))
    r = cur.fetchone()
    if not r:
        r = _do_perfil(cur, usuario_id)
    if not r:
        return None
    return {"UsuarioID": _v(r, "UsuarioID", 0), "Nome": _v(r, "Nome", 1), "UsuarioMV": _v(r, "UsuarioMV", 2)}


def registrar_acao(cur, usuario, acao, aviso, paciente, gravado, resultado=None, erro=None):
    garantir(cur)
    cur.execute("""INSERT INTO centro_cirurgico_acoes
                      (DataHora, UsuarioID, UsuarioNome, UsuarioMV, Acao, Aviso, Paciente, Gravado, Resultado, Erro)
                   VALUES (NOW(), %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                ((usuario or {}).get("UsuarioID"), (usuario or {}).get("Nome"), (usuario or {}).get("UsuarioMV"),
                 acao, int(aviso), (paciente or "")[:255] or None, 1 if gravado else 0,
                 (resultado or "")[:500] or None, (erro or "")[:500] or None))


def acoes_dos_avisos(cur, avisos):
    """{aviso: [ações, mais recente primeiro]} — o rastro que a tela mostra."""
    avisos = [int(a) for a in (avisos or [])]
    if not avisos:
        return {}
    garantir(cur)
    ph = ", ".join(["%s"] * len(avisos))
    cur.execute(f"""SELECT Aviso, DataHora, UsuarioNome, UsuarioMV, Acao, Gravado, Resultado, Erro
                      FROM centro_cirurgico_acoes WHERE Aviso IN ({ph})
                     ORDER BY DataHora DESC, AcaoID DESC""", avisos)
    saida = {}
    for r in cur.fetchall():
        saida.setdefault(_v(r, "Aviso", 0), []).append(r)
    return saida
