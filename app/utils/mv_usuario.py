"""Usuário do MV correspondente ao usuário logado no SGC.

O MV registra QUEM fez cada coisa pelo CD_USUARIO (DBASGU.USUARIOS) — os avisos
de cirurgia reais trazem matrículas de gente: HE000128, RCP0010, FM000131. Até
aqui o SGC gravava tudo com um usuário de integração, então no MV todo aviso
criado pelo SGC parecia ter sido feito pela mesma pessoa.

Agora cada usuário do SGC pode ter a sua matrícula do MV (`usuarios.UsuarioMV`),
e é ela que vai no registro. Quem não tiver vínculo cai no usuário de
integração — o aviso continua sendo criado, só não fica assinado.

ONDE O MV GUARDA O USUÁRIO (conferido tabela a tabela):

    AVISO_CIRURGIA.CD_USUARIO          sim, e é NOT NULL
    CONTRATO_ADIANTAMENTO              só CD_USUARIO_CANCELAMENTO (no cancelamento)
    CON_REC.CD_USUARIO                 existe, mas a tela do MV deixa nulo nos
                                       1.334 contratos do período — passamos a
                                       preencher, que é informação a mais
    VAL_PROC_ORCAMENTO                 NÃO TEM coluna de usuário. O MV não
                                       guarda quem fez o orçamento; esse rastro
                                       só existe do lado do SGC
                                       (orcamentos_gerados.CriadoPor).
"""
import os

from flask import session

from app.utils.database import get_mysql_connection

_COLUNA_PRONTA = False


def garantir_coluna():
    """Cria usuarios.UsuarioMV na primeira vez."""
    global _COLUNA_PRONTA
    if _COLUNA_PRONTA:
        return
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SHOW COLUMNS FROM usuarios LIKE 'UsuarioMV'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE usuarios ADD COLUMN UsuarioMV VARCHAR(20) NULL")
            conn.commit()
        _COLUNA_PRONTA = True
    except Exception as e:
        conn.rollback()
        print(f"[MV_USUARIO] coluna UsuarioMV: {e}")
    finally:
        cur.close()
        conn.close()


def usuario_integracao() -> str:
    """Quem assina quando o usuário logado não tem vínculo."""
    return os.getenv("SGC_MV_USUARIO", "").strip() or "SGA"


def do_usuario_logado() -> str:
    """Matrícula do MV de quem está usando o SGC, ou o usuário de integração.

    Nunca levanta exceção nem devolve vazio: o MV exige CD_USUARIO no aviso, e
    ficar sem gravar por causa de um vínculo faltando seria pior do que gravar
    com o usuário de integração.
    """
    garantir_coluna()
    usuario_id = session.get("usuario_id") or session.get("UsuarioID")
    if not usuario_id:
        return usuario_integracao()
    conn = cur = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT UsuarioMV FROM usuarios WHERE UsuarioID = %s", (usuario_id,))
        row = cur.fetchone()
        codigo = ((row or {}).get("UsuarioMV") or "").strip()
        return codigo or usuario_integracao()
    except Exception as e:
        print(f"[MV_USUARIO] {e}")
        return usuario_integracao()
    finally:
        for obj in (cur, conn):
            try:
                if obj:
                    obj.close()
            except Exception:
                pass


def existe_no_mv(codigo) -> bool:
    """Confere se a matrícula existe em DBASGU.USUARIOS.

    Serve para a tela de Configurações não deixar salvar um código inventado —
    o MV aceitaria (a coluna do aviso não tem FK) e o registro ficaria assinado
    por alguém que não existe.
    """
    codigo = (codigo or "").strip().upper()
    if not codigo:
        return False
    try:
        from conexao_mv import fetch_all
        return bool(fetch_all(
            "SELECT CD_USUARIO FROM DBASGU.USUARIOS WHERE UPPER(CD_USUARIO) = :c",
            {"c": codigo}))
    except Exception as e:
        print(f"[MV_USUARIO] consulta ao MV: {e}")
        return False


def buscar_no_mv(termo, limite=15):
    """Usuários do MV por matrícula ou nome — o autocomplete da tela."""
    termo = (termo or "").strip()
    if len(termo) < 2:
        return []
    try:
        from conexao_mv import fetch_all
        return [{"codigo": (r["CD_USUARIO"] or "").strip(),
                 "nome": (r["NM_USUARIO"] or "").strip()}
                for r in fetch_all("""
            SELECT * FROM (
                SELECT CD_USUARIO, NM_USUARIO FROM DBASGU.USUARIOS
                 WHERE UPPER(CD_USUARIO) LIKE UPPER(:t) OR UPPER(NM_USUARIO) LIKE UPPER(:t)
                 ORDER BY NM_USUARIO
            ) WHERE ROWNUM <= :lim
        """, {"t": f"%{termo}%", "lim": int(limite)})]
    except Exception as e:
        print(f"[MV_USUARIO] busca: {e}")
        return []
