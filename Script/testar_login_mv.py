#!/usr/bin/env python3
"""Testa o login pelo MV na linha de comando, sem passar pelo navegador.

Serve para separar "o MV recusou a senha" de "a tela do SGA tem problema" —
sem isso, um login que não entra tem duas explicações e nenhuma forma de
escolher entre elas.

    .venv/bin/python Script/testar_login_mv.py 08159948425
    .venv/bin/python Script/testar_login_mv.py RB000269

A senha é pedida sem eco (não aparece na tela nem no histórico do shell) e não
é impressa em lugar nenhum. Sai só o veredito.
"""
import getpass
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from dotenv import load_dotenv
load_dotenv(RAIZ / ".env")


def _garantir_instant_client():
    """Reinicia o próprio processo com o LD_LIBRARY_PATH certo, se preciso.

    O carregador dinâmico lê LD_LIBRARY_PATH quando o processo NASCE; definir
    a variável dentro do Python é tarde demais e o erro que sai é DPI-1047
    ("libnnz.so"), que não diz isso. O serviço web já recebe a variável pela
    unit do systemd; quem roda este script na mão, não — então trocamos o
    processo por um novo, já com o ambiente correto.
    """
    if os.environ.get("SGC_IC_REEXEC") == "1":
        return
    from conexao_mv import _resolver_instant_client

    dir_ic = _resolver_instant_client(os.getenv("ORACLE_CLIENT_LIB_DIR", "").strip())
    if not dir_ic:
        return
    dir_ic = str(dir_ic)
    atual = os.environ.get("LD_LIBRARY_PATH", "")
    if dir_ic in [os.path.normpath(p) for p in atual.split(":") if p]:
        return

    ambiente = dict(os.environ)
    ambiente["LD_LIBRARY_PATH"] = f"{dir_ic}:{atual}" if atual else dir_ic
    ambiente["SGC_IC_REEXEC"] = "1"
    os.execve(sys.executable, [sys.executable] + sys.argv, ambiente)


_garantir_instant_client()

from app.utils import mv_auth


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    identificador = sys.argv[1].strip()
    print(f"Login do MV habilitado: {'sim' if mv_auth.habilitado() else 'NÃO (SGC_LOGIN_MV=0)'}")

    print(f"\n1) Procurando '{identificador}' em DBASGU.USUARIOS...")
    u = mv_auth.buscar_usuario(identificador)
    if not u:
        print("   não encontrado — confira o CPF ou o código de usuário.")
        return 1
    print(f"   CD_USUARIO : {u['cd_usuario']}")
    print(f"   Nome       : {u['nome']}")
    print(f"   CPF        : {u['cpf']}")
    print(f"   E-mail     : {u['email'] or '(sem e-mail no MV)'}")
    print(f"   Ativo      : {'sim' if u['ativo'] else 'NÃO'}")

    senha = getpass.getpass("\n2) Senha do MV (não aparece): ")
    if not senha:
        print("   vazia — nada a testar.")
        return 1

    print("\n3) Perguntando à rotina do MV...")
    veredito = mv_auth.validar(u["cd_usuario"], senha)
    if veredito is True:
        print("   SENHA CONFERE. O login pelo SGA vai funcionar com essas credenciais.")
        return 0
    if veredito is False:
        print("   Senha não confere (o MV recusou).")
        return 1
    print("   INDETERMINADO: não deu para perguntar ao MV. As mensagens acima"
          "\n   dizem o motivo (conexão, Instant Client ou rotina ausente).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
