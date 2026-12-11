#!/usr/bin/env python3
"""Resumo das requisições lentas do SGI a partir do log do serviço.

Lê as linhas [LENTO] (requisições >= SGC_LOG_LENTO_SEG, padrão 1 s) de sgc.log e
dos rotacionados (.gz), agrupa por rota — com os números trocados por <id>, para
a guia ou o aviso não virar uma rota própria — e escreve uma tabela em Markdown:
quantas vezes, tempo somado, média, p95 e máximo. Conta também os [VIGIA]
(requisição presa) e os "Pool indisponível" (pool do MariaDB esgotado).

Só lê o log. A query string é descartada: pode trazer nome de paciente.

Uso:
    python scripts/performance/resumo_lentidao.py               # últimos 7 dias
    python scripts/performance/resumo_lentidao.py --dias 30 --saida docs/performance/baseline.md

Limite: só vê o que passou de 1 s. Não é p95 de TODAS as requisições — para
isso é preciso a métrica por rota (fase de instrumentação) ou o log do nginx.
"""
import argparse
import glob
import gzip
import math
import os
import re
import subprocess
from collections import defaultdict
from datetime import date, datetime, timedelta

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LENTO = re.compile(r"^\[LENTO\] ([0-9.]+)s ([A-Z]+) (\S+)(?: @(\d\d)/(\d\d) [0-9:]+)? -> (\d{3})")


def _rota(caminho):
    caminho = caminho.split("?", 1)[0]
    caminho = re.sub(r"/[A-Za-z]{0,3}\d{3,}[A-Za-z]?(?=/|$)", "/<id>", caminho)
    return re.sub(r"/\d+(?=/|$)", "/<id>", caminho)


def _arquivos(dias):
    limite = date.today() - timedelta(days=dias)
    saida = []
    for f in sorted(glob.glob(os.path.join(RAIZ, "sgc.log-*"))):
        m = re.search(r"sgc\.log-(\d{8})", f)
        if m and datetime.strptime(m.group(1), "%Y%m%d").date() >= limite:
            saida.append(f)
    if os.path.exists(os.path.join(RAIZ, "sgc.log")):
        saida.append(os.path.join(RAIZ, "sgc.log"))
    return saida


def _linhas(caminho):
    abrir = gzip.open if caminho.endswith(".gz") else open
    with abrir(caminho, "rt", encoding="utf-8", errors="replace") as fh:
        yield from fh


def _p(valores, q):
    v = sorted(valores)
    return v[min(len(v) - 1, math.ceil(q * len(v)) - 1)]


def resumir(dias):
    por_rota = defaultdict(list)
    por_dia = defaultdict(int)
    vigia = pool = 0
    arquivos = _arquivos(dias)
    for arq in arquivos:
        for linha in _linhas(arq):
            if linha.startswith("[LENTO]"):
                m = LENTO.match(linha)
                if not m:
                    continue
                seg, metodo, caminho, dia, mes, _st = m.groups()
                por_rota[f"{metodo} {_rota(caminho)}"].append(float(seg))
                if dia:
                    por_dia[f"{mes}/{dia}"] += 1
            elif linha.startswith("[VIGIA]") and "em andamento" in linha:
                vigia += 1
            elif "Pool indisponível" in linha:
                pool += 1
    return arquivos, por_rota, por_dia, vigia, pool


def _commit():
    try:
        return subprocess.run(["git", "-C", RAIZ, "log", "-1", "--format=%h"],
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        return "?"


def markdown(dias, top):
    arquivos, por_rota, por_dia, vigia, pool = resumir(dias)
    total = sum(len(v) for v in por_rota.values())
    out = [f"# Baseline de lentidão do SGI — {date.today():%d/%m/%Y}", "",
           f"- Commit: `{_commit()}`",
           f"- Fonte: log do serviço, últimos {dias} dias ({len(arquivos)} arquivos)",
           "- Só entram requisições de 1 s ou mais (linhas `[LENTO]`); não é o p95 de todo o tráfego.",
           f"- Requisições lentas: **{total}**",
           f"- Requisições presas, com pilha no log (`[VIGIA]`): **{vigia}**",
           f"- Pool do MariaDB esgotado: **{pool}** vez(es)", "",
           f"## Rotas por tempo somado (top {top})", "",
           "| Rota | Vezes | Tempo somado | Média | p95 | Máximo |",
           "|---|---:|---:|---:|---:|---:|"]
    ordem = sorted(por_rota.items(), key=lambda kv: -sum(kv[1]))[:top]
    for rota, v in ordem:
        out.append(f"| `{rota}` | {len(v)} | {sum(v):.0f} s | {sum(v)/len(v):.1f} s | "
                   f"{_p(v, .95):.1f} s | {max(v):.1f} s |")
    if por_dia:
        out += ["", "## Requisições lentas por dia", "", "| Dia (mm/dd) | Lentas |", "|---|---:|"]
        out += [f"| {d} | {n} |" for d, n in sorted(por_dia.items())]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dias", type=int, default=7)
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--saida", help="grava o Markdown neste arquivo em vez de imprimir")
    a = ap.parse_args()
    texto = markdown(a.dias, a.top)
    if a.saida:
        os.makedirs(os.path.dirname(os.path.abspath(a.saida)), exist_ok=True)
        with open(a.saida, "w", encoding="utf-8") as fh:
            fh.write(texto)
        print(f"gravado em {a.saida}")
    else:
        print(texto)


if __name__ == "__main__":
    main()
