#!/usr/bin/env python3
"""Repõe o espelho local do catálogo de OPME a partir do MV.

Para o timer do systemd, do mesmo jeito que o catálogo de exames. Rodar à noite
deixa a primeira busca do dia já rápida, em vez de deixar a reposição cair no
colo de quem abrir o primeiro orçamento.

    LD_LIBRARY_PATH=... .venv/bin/python scripts/sincronizar_catalogo_opme.py

Sem argumento, repõe o convênio PARTICULAR (o do orçamento). Com números na
linha de comando, repõe os convênios informados.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app                       # noqa: E402
from app.utils import catalogo_opme              # noqa: E402
from app.routes.orcamento import CONVENIO_PARTICULAR   # noqa: E402


def main(argv):
    convenios = [int(a) for a in argv[1:] if a.isdigit()] or [CONVENIO_PARTICULAR]
    app = create_app()
    saida = 0
    with app.app_context():
        for conv in convenios:
            inicio = time.perf_counter()
            n, erro = catalogo_opme.sincronizar(conv)
            gasto = time.perf_counter() - inicio
            if erro:
                print(f"convênio {conv}: FALHOU em {gasto:.1f}s · {erro}")
                saida = 1
            else:
                print(f"convênio {conv}: {n} itens de OPME com preço, em {gasto:.1f}s")
    return saida


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
