"""Traz do MV as baixas de crédito que a tesouraria deu e atualiza o SGC.

A tela de Créditos já sincroniza sozinha ao abrir; este script existe para o
caso de ninguém abrir a tela — um cron de 10 em 10 minutos mantém o status
certo para quem consulta o card da agenda.

    export LD_LIBRARY_PATH=".../instantclient_23_26"
    .venv/bin/python scripts/sincronizar_creditos.py
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from dotenv import load_dotenv

load_dotenv(BASE / ".env")

from app.utils import orcamento_credito  # noqa: E402


def main():
    pagos, erro = orcamento_credito.sincronizar_status()
    if erro:
        print(f"[ERRO] {erro}")
        return 1
    print(f"créditos atualizados para PAGO: {pagos}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
