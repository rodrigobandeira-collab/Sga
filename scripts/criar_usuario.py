"""
Cria ou redefine a senha de um usuário local do SGC.

Com o login por domínio removido, é por aqui que se dá acesso a alguém.

Uso:
    python scripts/criar_usuario.py --login rodrigo --nome "Rodrigo Bandeira" \\
        --email rodrigo@maxdayhospital.com --perfil 1

    # redefinir senha de quem já existe
    python scripts/criar_usuario.py --login rodrigo --senha NovaSenha123

A senha pode vir em --senha; se omitida, é pedida no terminal sem eco.
"""
import argparse
import getpass
import os
import sys
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def conectar():
    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", ""),
        database=os.getenv("MYSQL_DB") or os.getenv("MYSQL_DATABASE", "gestaocirurgias"),
        connection_timeout=15,
    )


def main():
    ap = argparse.ArgumentParser(description="Cria ou redefine usuário local do SGC.")
    ap.add_argument("--login", required=True, help="Usuário de login")
    ap.add_argument("--senha", help="Senha (se omitida, é pedida no terminal)")
    ap.add_argument("--nome", help="Nome completo (obrigatório ao criar)")
    ap.add_argument("--email", help="E-mail")
    ap.add_argument("--telefone", default="", help="Telefone")
    ap.add_argument("--perfil", type=int, help="PerfilID (1 = administrador)")
    args = ap.parse_args()

    senha = args.senha or getpass.getpass("Senha: ")
    if len(senha) < 6:
        sys.exit("Senha muito curta — use ao menos 6 caracteres.")

    conn = conectar()
    cur = conn.cursor(dictionary=True)

    cur.execute("SELECT UsuarioID, Nome FROM usuarios WHERE Login = %s", (args.login,))
    existente = cur.fetchone()

    hash_senha = generate_password_hash(senha)

    if existente:
        campos = ["SenhaHash = %s"]
        valores = [hash_senha]
        for coluna, valor in (("Nome", args.nome), ("Email", args.email),
                              ("Telefone", args.telefone), ("PerfilID", args.perfil)):
            if valor:
                campos.append(f"{coluna} = %s")
                valores.append(valor)
        valores.append(existente["UsuarioID"])
        cur.execute(f"UPDATE usuarios SET {', '.join(campos)} WHERE UsuarioID = %s", valores)
        conn.commit()
        print(f"Senha redefinida para {args.login} (UsuarioID {existente['UsuarioID']}).")
    else:
        if not args.nome:
            sys.exit("Usuário novo precisa de --nome.")
        cur.execute(
            """
            INSERT INTO usuarios (Nome, Login, SenhaHash, Email, Telefone,
                                  SSO_Identificador, PerfilID, Ativo)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 1)
            """,
            (args.nome, args.login, hash_senha, args.email or "", args.telefone,
             args.login, args.perfil),
        )
        conn.commit()
        print(f"Usuário {args.login} criado (UsuarioID {cur.lastrowid}).")

    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
