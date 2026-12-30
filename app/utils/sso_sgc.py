"""Entrada única entre os sistemas do hospital (menu de módulos, app/utils/sgi_modulos.py): o que é deste sistema.

quem()       quem está logado aqui (UsuarioID, nome, código do MV, CPF, e-mail)
achar(ident) a conta daqui da pessoa: pelo código do MV (SSO_Identificador) e, sem ele, pelo Login = CPF
logar(id)    entra como no login com a senha do MV (mesma sessão que auth.login monta para quem entra pelo MV)
completar    CPF pelo usuário do MV e vice-versa (DBASGU.USUARIOS, só leitura)
"""
from flask import session, url_for
from flask_login import current_user, login_user

from app.extensions import UsuarioLogin
from app.utils import mv_auth
from app.utils.database import get_mysql_connection

_COLS = "UsuarioID, PerfilID, Nome, Email, Telefone, Ativo, SSO_Identificador, Login"


def _um(sql, args):
    db = get_mysql_connection()
    try:
        cur = db.cursor(dictionary=True)
        cur.execute(sql, args)
        rows = cur.fetchall()
        cur.close()
        return rows
    finally:
        db.close()


def quem():
    if not current_user.is_authenticated or session.get("tipo_usuario") == "medico":
        return None
    rows = _um(f"SELECT {_COLS} FROM usuarios WHERE UsuarioID = %s", (session.get("usuario_id"),))
    if not rows:
        return None
    u = rows[0]
    login = "".join(c for c in (u.get("Login") or "") if c.isdigit())
    return {"chave": u["UsuarioID"], "nome": u.get("Nome") or "", "mv": u.get("SSO_Identificador") or "",
            "cpf": login if len(login) == 11 else "", "email": u.get("Email") or ""}


def achar(ident):
    if ident.get("mv"):
        rows = _um("SELECT UsuarioID FROM usuarios WHERE SSO_Identificador = %s AND Ativo = 1", (ident["mv"],))
        if len(rows) == 1:
            return rows[0]["UsuarioID"]
    if ident.get("cpf"):
        rows = _um("SELECT UsuarioID FROM usuarios WHERE Login = %s AND Ativo = 1", (ident["cpf"],))
        if len(rows) == 1:
            return rows[0]["UsuarioID"]
    return None


def completar(ident):
    chave = ident.get("mv") or ident.get("cpf")
    mv = mv_auth.buscar_usuario(chave) if chave else None
    if not mv or not mv.get("ativo", True):
        return {}
    return {"mv": mv.get("cd_usuario") or "", "cpf": mv.get("cpf") or ""}


def logar(usuario_id):
    from app.routes.auth import _fazer_login_usuario
    db = get_mysql_connection()
    try:
        cur = db.cursor(dictionary=True)
        cur.execute(f"SELECT {_COLS} FROM usuarios WHERE UsuarioID = %s", (usuario_id,))
        user = cur.fetchone()
        if not user or not user.get("Ativo"):
            return None
        session.clear()
        session.permanent = True
        session["manter_conectado"] = False
        session["login_via_mv"] = True
        ok, _ = _fazer_login_usuario(cur, user, None)
        cur.close()
        if not ok:
            session.clear()
            return None
    finally:
        db.close()
    try:
        from app.routes.auditoria import auditar_acao
        auditar_acao(modulo="Login", acao="ENTRAR", origem="SGC", descricao="Entrada única (menu Módulos)")
    except Exception as e:  # noqa: BLE001
        print(f"[SSO] auditoria: {e}")
    if not user.get("Nome") or not user.get("Email") or not user.get("Telefone"):
        return url_for("auth.preencher_dados")
    login_user(UsuarioLogin(user["UsuarioID"], user["Nome"], user["Email"]))
    return url_for("core.index")


def sair():
    """Encerra o login central (o sair de outro sistema que entrou por ele), como o auth.logout."""
    from flask_login import logout_user
    session.clear()
    logout_user()
