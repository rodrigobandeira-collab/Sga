"""Carrega a tabela PARTICULAR de um médico na tabela de preços do orçamento.

    .venv/bin/python scripts/importar_tabela_medico.py \
        "TABELA PARTICULAR - DR. RUBEM LIMA.xlsx" [--tabela "DR. RUBEM LIMA"] [--dry-run]

Formato da planilha (a do Dr. Rubem Lima): o nome do médico na linha 1, o
cabeçalho na 2 e os pacotes a partir da 3, nas colunas

    CÓDIGO MV | TUSS | PROCEDIMENTO | TIPO DE DIÁRIA | VALOR

Diferente da tabela geral, aqui o pacote tem UM valor só: não há pacote de
honorário separado. A linha entra como pacote hospitalar com esse valor.

Recarregar substitui só a tabela deste médico; a tabela geral e as de outros
médicos ficam como estão (app/utils/tabela_precos.substituir). Sem --tabela,
o nome vem da linha 1 da planilha.

Cada código é conferido no MV (DBAMV.PRO_FAT): código que não existe ou está
inativo não entra — o orçamento seria recusado ao gravar.
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from dotenv import load_dotenv

load_dotenv(BASE / ".env")

import openpyxl  # noqa: E402

from app.utils import tabela_precos  # noqa: E402

COL_CODIGO, COL_TUSS, COL_DESCRICAO, COL_DIARIA, COL_VALOR = 0, 1, 2, 3, 4
PRIMEIRA_LINHA = 3


def _valor(v):
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    texto = str(v).strip().replace("R$", "").replace(" ", "").replace(".", "").replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return 0.0


def _codigo(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    texto = str(v or "").strip()
    return texto if texto.isdigit() else None


def ler(caminho):
    ws = openpyxl.load_workbook(caminho, data_only=True).worksheets[0]
    titulo = str(ws.cell(1, 1).value or "").strip()
    linhas, ignoradas = [], []
    for n, r in enumerate(ws.iter_rows(min_row=PRIMEIRA_LINHA, values_only=True), PRIMEIRA_LINHA):
        r = list(r) + [None] * 5
        codigo = _codigo(r[COL_CODIGO])
        descricao = " ".join(str(r[COL_DESCRICAO] or "").split())
        if not codigo and not descricao:
            continue
        valor = _valor(r[COL_VALOR])
        if not codigo or not descricao or valor <= 0:
            ignoradas.append(f"linha {n}: {descricao or '(sem procedimento)'} — "
                             f"{'sem código' if not codigo else 'sem valor' if valor <= 0 else 'sem nome'}")
            continue
        linhas.append({
            "codigo": codigo,
            "tuss": _codigo(r[COL_TUSS]),
            "descricao": descricao[:255],
            "descricao_tuss": None,
            "valor_hospital": valor,
            "codigo_honorario": None,
            "valor_honorario": 0.0,
            "valor_total": valor,
            "observacao": None,
        })
    return titulo, linhas, ignoradas


def conferir_no_mv(linhas):
    """Códigos que não existem ou estão inativos no MV."""
    from conexao_mv import fetch_all
    binds = {f"c{i}": l["codigo"] for i, l in enumerate(linhas)}
    if not binds:
        return []
    achados = fetch_all(
        f"SELECT CD_PRO_FAT, SN_ATIVO FROM DBAMV.PRO_FAT WHERE CD_PRO_FAT IN "
        f"({', '.join(':' + k for k in binds)})", binds)
    ativos = {r["CD_PRO_FAT"] for r in achados if r["SN_ATIVO"] == "S"}
    return [l for l in linhas if l["codigo"] not in ativos]


def main():
    args = sys.argv[1:]
    tabela = None
    if "--tabela" in args:
        i = args.index("--tabela")
        tabela = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    arquivos = [a for a in args if not a.startswith("--")]
    if not arquivos:
        print(__doc__)
        return 1
    caminho = Path(arquivos[0])
    if not caminho.exists():
        print(f"[ERRO] planilha não encontrada: {caminho}")
        return 1

    titulo, linhas, ignoradas = ler(caminho)
    tabela = (tabela or titulo or "").strip().upper()[:60]
    if not tabela or tabela == tabela_precos.TABELA_GERAL:
        print("[ERRO] informe o nome da tabela com --tabela (a linha 1 da planilha está vazia).")
        return 1

    print(f"planilha: {caminho.name}")
    print(f"tabela: {tabela} | pacotes lidos: {len(linhas)}")
    for msg in ignoradas:
        print(f"  ignorada — {msg}")

    fora = conferir_no_mv(linhas)
    if fora:
        print(f"[ERRO] {len(fora)} código(s) inexistente(s) ou inativo(s) no MV:")
        for l in fora:
            print(f"  {l['codigo']} {l['descricao']}")
        return 1
    print("todos os códigos existem e estão ativos no MV")

    if "--dry-run" in sys.argv:
        for l in linhas:
            print(f"   {l['codigo']}  R$ {l['valor_hospital']:>9,.2f}  {l['descricao']}")
        print("(dry-run: nada gravado)")
        return 0

    gravadas, erro = tabela_precos.substituir(linhas, origem=caminho.name, tabela=tabela)
    if erro:
        print(f"[ERRO] {erro}")
        return 1
    print(f"gravadas: {gravadas}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
