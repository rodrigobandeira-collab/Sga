#!/usr/bin/env python
"""Avisa quando o MV voltar a responder — produção e treinamento.

Existe porque a queda não é do SGA: o TCP para 10.98.26.x simplesmente não
volta. Ficar tentando na tela a cada minuto não diz nada; este script testa os
dois ambientes e para no instante em que o que você espera responder responde.

    .venv/bin/python scripts/vigiar_mv.py              # os dois, a cada 30s
    .venv/bin/python scripts/vigiar_mv.py teste        # só o de treinamento
    .venv/bin/python scripts/vigiar_mv.py --intervalo 10
"""
import os
import socket
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app                 # noqa: E402  (carrega o .env)
import conexao_mv                          # noqa: E402


def porta_aberta(host, porta, espera=5):
    """TCP puro: separa 'rede fechada' de 'Oracle recusou'."""
    try:
        with socket.create_connection((host, int(porta)), timeout=espera):
            return True
    except OSError:
        return False


def main():
    intervalo = 30
    argumentos, pular = [], False
    for i, arg in enumerate(sys.argv[1:]):
        if pular:
            pular = False
            continue
        if arg == "--intervalo":
            # O valor vem no argumento seguinte: sem pular, "8" virava um nome
            # de ambiente e a vigília não começava.
            try:
                intervalo = max(5, int(sys.argv[i + 2]))
            except (IndexError, ValueError):
                pass
            pular = True
        elif not arg.startswith("-"):
            argumentos.append(arg)

    modos = [m for m in (conexao_mv.PRODUCAO, conexao_mv.TESTE)
             if not argumentos or m in argumentos]
    if not modos:
        print("Use: vigiar_mv.py [producao|teste] [--intervalo N]")
        return 2

    create_app()
    print(f"Vigiando {', '.join(modos)} a cada {intervalo}s. Ctrl+C para parar.\n")

    faltam = set(modos)
    while faltam:
        agora = datetime.now().strftime("%H:%M:%S")
        for modo in sorted(faltam):
            anterior = conexao_mv._RESOLVEDOR
            conexao_mv.definir_resolvedor(lambda m=modo: m)
            host, porta, service = conexao_mv.alvo()
            conexao_mv.definir_resolvedor(anterior)

            if not porta_aberta(host, porta):
                print(f"[{agora}] {modo:9} {host}:{porta} — porta fechada (rede)")
                continue

            ok, detalhe = conexao_mv.testar(modo)
            if ok:
                print(f"[{agora}] {modo:9} RESPONDEU — banco {detalhe} ({service})")
                faltam.discard(modo)
            else:
                print(f"[{agora}] {modo:9} porta abriu, Oracle recusou: {detalhe[:70]}")
        if faltam:
            time.sleep(intervalo)

    print("\nTudo que estava sendo vigiado respondeu.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\ninterrompido")
        sys.exit(130)
