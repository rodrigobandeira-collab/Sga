#!/usr/bin/env python
"""Devolve para a fila de entrada os agendamentos sem desfecho.

A tela de Solicitações já faz isso ao abrir. Este script existe para o caso em
que ninguém abre a tela — fim de semana, feriado, madrugada — e para dar um
lugar de onde rodar a devolução no cron, sem depender de alguém navegar.

É idempotente: cada agendamento é devolvido uma vez só (carimbo DevolvidoEm).

    .venv/bin/python scripts/devolver_agendamentos.py

No cron, uma vez por hora é mais que suficiente:
    0 * * * * cd /home/administrador/www/Cirurgia && .venv/bin/python scripts/devolver_agendamentos.py >> /var/log/sgc-devolucao.log 2>&1
"""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app                      # noqa: E402
from app.utils import retorno_agenda            # noqa: E402
from app.utils.database import get_mysql_connection  # noqa: E402


def main():
    app = create_app()
    # Contexto de requisição porque registrar_auditoria lê a sessão para saber
    # quem agiu. Aqui não há ninguém — e é exatamente o que queremos gravar.
    with app.test_request_context("/"):
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        try:
            quantos, quais = retorno_agenda.aplicar(cur, conn)
        finally:
            cur.close()
            conn.close()

    agora = datetime.now().strftime("%d/%m/%Y %H:%M")
    if not quantos:
        print(f"[{agora}] nada a devolver.")
        return 0
    print(f"[{agora}] {quantos} devolvida(s):")
    for linha in quais:
        print(f"  - {linha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
