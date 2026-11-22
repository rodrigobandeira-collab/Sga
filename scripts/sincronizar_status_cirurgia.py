"""Traz do MV a realização/cancelamento das cirurgias e atualiza o SGC.

O aviso é criado pelo SGC, mas quem realiza ou cancela é o centro cirúrgico, no
MV. Este script fecha o ciclo: lê AVISO_CIRURGIA.TP_SITUACAO das solicitações
que estão com cirurgia agendada e move o status no SGC.

    export LD_LIBRARY_PATH=".../instantclient_23_26"
    .venv/bin/python scripts/sincronizar_status_cirurgia.py

Um cron de 15 em 15 minutos mantém a tela de Autorização e a Agenda honestas
sem ninguém precisar reteclar.
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from dotenv import load_dotenv

load_dotenv(BASE / ".env")

from app.utils import mv_status_cirurgia  # noqa: E402


def main():
    resumo, erro = mv_status_cirurgia.sincronizar()
    if erro:
        print(f"[ERRO] {erro}")
        return 1
    print(f"cirurgias verificadas: {resumo['verificados']} | "
          f"realizadas: {resumo['realizadas']} | canceladas: {resumo['canceladas']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
