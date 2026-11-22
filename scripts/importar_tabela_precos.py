"""Carrega a tabela de preços do orçamento a partir da planilha da diretoria.

    .venv/bin/python scripts/importar_tabela_precos.py \
        "Tabela de Preços Atualização SETEMBRO 2026.xlsx" [--dry-run]

A planilha tem uma linha de título, o cabeçalho na linha 2 e os dados a partir
da 3. Cada linha é um PACOTE com os dois lados do preço: o pacote hospitalar
(coluna "PACOTE MV") e o pacote de honorário médico ("Código MV do pacote de
honorário médico"). Onde o honorário ainda não existe no MV, a planilha traz
"criar" — a linha entra assim mesmo, com o valor e sem código, e a busca avisa.
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from dotenv import load_dotenv

load_dotenv(BASE / ".env")

import openpyxl  # noqa: E402

from app.utils import tabela_precos  # noqa: E402

# Índices das colunas na planilha (cabeçalho na linha 2).
COL_PACOTE_MV, COL_TUSS, COL_DESCRICAO, COL_DESC_TUSS = 1, 2, 3, 4
COL_PRECO_HOSP, COL_COD_HONORARIO, COL_HONORARIO, COL_TOTAL = 5, 7, 8, 10
PRIMEIRA_LINHA = 3


def _valor(v):
    """Número da planilha, aceitando texto com vírgula ou espaço."""
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    texto = str(v).strip().replace("R$", "").replace(" ", "").replace(".", "")
    texto = texto.replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return 0.0


def _codigo(v):
    """Código do MV, ou None quando a planilha ainda diz 'criar'."""
    texto = str(v or "").strip()
    return texto if texto.isdigit() else None


def ler(caminho):
    ws = openpyxl.load_workbook(caminho, data_only=True).worksheets[0]
    linhas, sem_honorario = [], 0
    for r in ws.iter_rows(min_row=PRIMEIRA_LINHA, values_only=True):
        codigo = _codigo(r[COL_PACOTE_MV])
        descricao = str(r[COL_DESCRICAO] or "").strip()
        if not codigo or not descricao:
            continue            # linha em branco ou separador
        cod_hon = _codigo(r[COL_COD_HONORARIO])
        if not cod_hon:
            sem_honorario += 1
        linhas.append({
            "codigo": codigo,
            "tuss": str(r[COL_TUSS] or "").strip() or None,
            "descricao": descricao[:255],
            "descricao_tuss": (str(r[COL_DESC_TUSS] or "").strip() or None),
            "valor_hospital": _valor(r[COL_PRECO_HOSP]),
            "codigo_honorario": cod_hon,
            "valor_honorario": _valor(r[COL_HONORARIO]),
            "valor_total": _valor(r[COL_TOTAL]),
            "observacao": None if cod_hon else "Honorário ainda sem código no MV",
        })
    return linhas, sem_honorario


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    caminho = Path(args[0]) if args else (
        BASE / "dados" / "planilhas" / "Tabela de Preços Atualização SETEMBRO 2026.xlsx")
    if not caminho.exists():
        print(f"[ERRO] planilha não encontrada: {caminho}")
        return 1

    linhas, sem_honorario = ler(caminho)
    total = sum(l["valor_total"] for l in linhas)
    print(f"planilha: {caminho.name}")
    print(f"pacotes lidos: {len(linhas)} | sem código de honorário: {sem_honorario}")
    print(f"soma dos pacotes: R$ {total:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))

    if "--dry-run" in sys.argv:
        for l in linhas[:5]:
            print("  ", l["codigo"], l["descricao"][:44], l["valor_hospital"],
                  l["codigo_honorario"], l["valor_honorario"])
        print("(dry-run: nada gravado)")
        return 0

    gravadas, erro = tabela_precos.substituir(linhas, origem=caminho.name)
    if erro:
        print(f"[ERRO] {erro}")
        return 1
    print(f"gravadas: {gravadas}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
