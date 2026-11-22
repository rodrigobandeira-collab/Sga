"""Servidor de e-mail (SMTP) do SGA, configurado pela tela.

Configurações › Sistema › E-mail (SMTP). Uma linha só na tabela config_smtp.
A senha é gravada CIFRADA (Fernet), com chave derivada da SECRET_KEY do
sistema (instance/secret_key) — quem lê o banco não lê a senha — e nunca volta
para a tela: o campo em branco ao salvar mantém a atual.

SGC_SMTP_* no .env continua valendo quando a tela nunca foi preenchida.
"""
import base64
import hashlib
import os

from app.utils.esquema import uma_vez

DDL = """
CREATE TABLE IF NOT EXISTS config_smtp (
    ID            TINYINT      NOT NULL PRIMARY KEY,
    Host          VARCHAR(200) NULL,
    Porta         INT          NOT NULL DEFAULT 587,
    Usuario       VARCHAR(200) NULL,
    SenhaCript    TEXT         NULL,
    Remetente     VARCHAR(200) NULL,
    TLS           TINYINT(1)   NOT NULL DEFAULT 1,
    AtualizadoEm  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    AtualizadoPor VARCHAR(150) NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


def garantir(cur):
    if uma_vez("config_smtp"):
        cur.execute(DDL)


def _fernet():
    from cryptography.fernet import Fernet
    from app.config import Config
    chave = Config.SECRET_KEY
    chave = chave if isinstance(chave, bytes) else str(chave).encode()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"sgc-smtp:" + chave).digest()))


def _cifrar(texto):
    return _fernet().encrypt(texto.encode()).decode() if texto else None


def _decifrar(texto):
    if not texto:
        return ""
    try:
        return _fernet().decrypt(texto.encode()).decode()
    except Exception:
        return ""          # chave trocada: a senha precisa ser digitada de novo


def ler(cur):
    """A linha da tela, SEM a senha (tem_senha diz se há uma gravada)."""
    garantir(cur)
    cur.execute("SELECT * FROM config_smtp WHERE ID = 1")
    r = cur.fetchone()
    if not r:
        return None
    r = r if isinstance(r, dict) else dict(zip(cur.column_names, r))
    return {"host": r["Host"] or "", "porta": r["Porta"] or 587, "usuario": r["Usuario"] or "",
            "remetente": r["Remetente"] or "", "tls": bool(r["TLS"]),
            "tem_senha": bool(r["SenhaCript"]), "_senha": r["SenhaCript"],
            "atualizado_em": r["AtualizadoEm"], "atualizado_por": r["AtualizadoPor"]}


def salvar(cur, host, porta, usuario, senha, remetente, tls, usuario_sistema=None):
    """senha=None mantém a atual; senha="" apaga."""
    garantir(cur)
    atual = ler(cur) or {}
    cript = atual.get("_senha") if senha is None else _cifrar(senha)
    cur.execute("""REPLACE INTO config_smtp (ID, Host, Porta, Usuario, SenhaCript, Remetente, TLS, AtualizadoPor)
                   VALUES (1, %s, %s, %s, %s, %s, %s, %s)""",
                ((host or "").strip() or None, int(porta or 587), (usuario or "").strip() or None,
                 cript, (remetente or "").strip() or None, 1 if tls else 0,
                 (usuario_sistema or "")[:150] or None))


def config():
    """Dicionário pronto para envio, ou None. Tela primeiro; senão o .env."""
    try:
        from app.utils.database import get_mysql_connection
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        try:
            r = ler(cur)
            conn.commit()
        finally:
            cur.close()
            conn.close()
    except Exception as e:
        print(f"[SMTP] configuração da tela não lida: {e}")
        r = None
    if r and r["host"] and (r["remetente"] or r["usuario"]):
        return {"host": r["host"], "port": int(r["porta"]), "user": r["usuario"],
                "password": _decifrar(r["_senha"]), "from": r["remetente"] or r["usuario"],
                "tls": r["tls"]}
    host = os.getenv("SGC_SMTP_HOST", "").strip()
    remetente = os.getenv("SGC_SMTP_FROM", "").strip() or os.getenv("SGC_SMTP_USER", "").strip()
    if not host or not remetente:
        return None
    return {"host": host, "port": int(os.getenv("SGC_SMTP_PORT", "587") or 587),
            "user": os.getenv("SGC_SMTP_USER", "").strip(),
            "password": os.getenv("SGC_SMTP_PASSWORD", ""),
            "from": remetente,
            "tls": os.getenv("SGC_SMTP_TLS", "1").strip() not in ("0", "false", "False", "")}
