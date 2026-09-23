#!/usr/bin/env python3
"""
Usuários do painel (arquivo local, independente do MV).

Cada usuário carrega o código de usuário do MV (CD_USUARIO, ex.: 'MV000300'):
é ele que vai gravado nas operações da agenda, para o histórico do MV continuar
apontando para uma pessoa real.

Perfis:
    leitura   — só consulta
    operador  — agendar, cancelar, bloquear, transferir, substituir médico
    admin     — tudo, incluindo criar escala, gerar e excluir agenda

Uso:  python usuarios.py add <login> <cd_usuario_mv> "<Nome>" <perfil>
      python usuarios.py senha <login>
      python usuarios.py list
"""
from __future__ import annotations

import getpass
import json
import sys
from pathlib import Path
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash

ARQUIVO = Path(__file__).resolve().parent / "data" / "usuarios.json"
PERFIS = ("leitura", "operador", "admin")
PODE_ESCREVER = ("operador", "admin")
PODE_ADMINISTRAR = ("admin",)


def _carrega() -> dict[str, Any]:
    if not ARQUIVO.is_file():
        return {}
    return json.loads(ARQUIVO.read_text(encoding="utf-8"))


def _salva(dados: dict[str, Any]) -> None:
    ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    ARQUIVO.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    ARQUIVO.chmod(0o600)


def autentica(login: str, senha: str) -> dict[str, Any] | None:
    u = _carrega().get((login or "").strip().lower())
    if not u or not check_password_hash(u["senha"], senha or ""):
        return None
    return {"login": login.strip().lower(), "nome": u["nome"],
            "cd_usuario_mv": u["cd_usuario_mv"], "perfil": u["perfil"]}


def _cli() -> int:
    args = sys.argv[1:]
    if not args or args[0] == "list":
        for login, u in sorted(_carrega().items()):
            print(f"{login:<20} {u['cd_usuario_mv']:<12} {u['perfil']:<10} {u['nome']}")
        return 0
    if args[0] == "add" and len(args) == 5:
        login, cd_mv, nome, perfil = args[1].lower(), args[2], args[3], args[4]
        if perfil not in PERFIS:
            print(f"perfil deve ser um de {PERFIS}")
            return 2
        senha = getpass.getpass("Senha: ")
        if senha != getpass.getpass("Repita: "):
            print("senhas diferentes")
            return 2
        d = _carrega()
        d[login] = {"nome": nome, "cd_usuario_mv": cd_mv, "perfil": perfil,
                    "senha": generate_password_hash(senha)}
        _salva(d)
        print(f"usuário {login} gravado ({perfil}, MV {cd_mv})")
        return 0
    if args[0] == "senha" and len(args) == 2:
        d = _carrega()
        login = args[1].lower()
        if login not in d:
            print("usuário não existe")
            return 2
        senha = getpass.getpass("Nova senha: ")
        d[login]["senha"] = generate_password_hash(senha)
        _salva(d)
        print("senha alterada")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
