"""Importa a matriz de autorização prévia de exames por convênio para o catálogo.

Lê a aba "Matriz" da planilha (por padrão
"Autorizacao_Previa_Exames_por_Convenio FEITO.xlsx", em dados/planilhas):
uma linha por exame, com os códigos do MV ("367, 909, 908") e uma coluna por
convênio. SIM / SIM * = exige autorização prévia; NÃO, ?, — e vazio = não entra
na regra.

Os códigos são procurados só nos grupos de oftalmologia do MV. A regra vale
para o exame unificado inteiro: os códigos da linha e todos os
outros cadastros ligados ao mesmo exame em exames_unificados recebem a mesma
lista. Só os convênios que são colunas da planilha são tocados — o que estiver
marcado para outro convênio (AMIL, LUMINAR...) fica como está.

    python scripts/importar_matriz_autorizacao_exames.py            # simula
    python scripts/importar_matriz_autorizacao_exames.py --aplicar  # grava
"""
import os
import re
import sys
from pathlib import Path

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.utils.database import get_mysql_connection  # noqa: E402
from app.utils import exames_unificados  # noqa: E402

PLANILHA = str(Path(__file__).resolve().parent.parent / "dados" / "planilhas"
               / "Autorizacao_Previa_Exames_por_Convenio FEITO.xlsx")
AUTOR = "Planilha autorização prévia"

# Coluna da planilha -> ConvenioCod. Bradesco e Exmed têm dois cadastros no MV
# (operadora/S.A., individual/empresarial): a regra vale para os dois.
CONVENIOS = {
    "CASSI": [55],
    "EXMED": [26, 45],
    "REAL HOSPITAL PORTUGUES": [62],
    "SAUDE RECIFE": [53],
    "STELLANTIS SAÚDE": [44],
    "UNIMED RECIFE": [10],
    "CAMED": [11],
    "CEAM": [29],
    "FUSEX": [50],
    "IRH SASSEPE": [39],
    "MARINHA DO BRASIL": [17],
    "MEDSENIOR": [61],
    "BRADESCO SAÚDE": [41, 43],
    "GEAP": [12],
    "(INATIVO) FACHESF": [15],
    "COMPESAPREV": [40],
    "MEDISERVICE": [42],
    "CAMPE": [14],
    "CAPESESP": [54],
    "CEMER GAMA": [38],
    "FISCO SAÚDE": [16],
    "GRUPO MOURA": [21],
    "PARTICULAR": [3],
    "PLAN ASSISTE": [30],
    "SAUDE PETROBRAS": [48],
    "SAÚDE CAIXA": [52],
    "SUL AMERICA": [7],
    "SUS AMBULATORIO": [2],
    "TRT 6": [22],
}


def exige(valor):
    return str(valor or "").strip().upper().startswith("SIM")


def ler(caminho):
    ws = openpyxl.load_workbook(caminho, data_only=True)["Matriz"]
    linhas = list(ws.iter_rows(values_only=True))
    cab = [str(c or "").strip() for c in linhas[0]]
    faltando = [c for c in cab[3:] if c and c not in CONVENIOS]
    if faltando:
        raise SystemExit(f"Convênio da planilha sem mapeamento: {faltando}")
    exames = []
    for r in linhas[1:]:
        if not r[0] or not r[1]:
            continue  # legenda e notas no fim da aba
        codigos = [c for c in re.split(r"[^0-9]+", str(r[1])) if c]
        convs = sorted({cod for nome, v in zip(cab[3:], r[3:]) if nome and exige(v)
                        for cod in CONVENIOS[nome]})
        exames.append({"nome": str(r[0]).strip(), "codigos": codigos, "convenios": convs})
    return exames


def main():
    aplicar = "--aplicar" in sys.argv
    caminho = next((a for a in sys.argv[1:] if not a.startswith("--")), PLANILHA)
    exames = ler(caminho)
    da_planilha = sorted({c for cods in CONVENIOS.values() for c in cods})

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT ConvenioCod, ConvenioNome FROM convenios")
        nomes = {r["ConvenioCod"]: r["ConvenioNome"] for r in cur.fetchall()}
        ausentes = [c for c in da_planilha if c not in nomes]
        if ausentes:
            raise SystemExit(f"ConvenioCod inexistente na tabela convenios: {ausentes}")

        ph_conv = ",".join(["%s"] * len(da_planilha))
        total_mudou = 0
        for ex in exames:
            ph = ",".join(["%s"] * len(ex["codigos"]))
            # Só oftalmologia: o mesmo número existe no laboratório (908 também é
            # citomegalovírus IgG), e a regra não pode cair lá.
            cur.execute(f"""SELECT ExameCatalogoID, CodigoExame FROM exames_catalogo
                             WHERE GrupoNome LIKE 'OFTALMOLOGIA%%' AND CodigoExame IN ({ph})""",
                        ex["codigos"])
            achados = cur.fetchall()
            nao_achou = set(ex["codigos"]) - {r["CodigoExame"] for r in achados}
            alvos = exames_unificados.irmaos(cur, [r["ExameCatalogoID"] for r in achados])
            if not alvos:
                print(f"!! {ex['nome']}: nenhum código {ex['codigos']} no catálogo — pulado")
                continue
            cur.execute(f"SELECT ExameCatalogoID, CodigoExame FROM exames_catalogo WHERE ExameCatalogoID IN "
                        f"({','.join(['%s'] * len(alvos))})", alvos)
            cods = sorted(r["CodigoExame"] for r in cur.fetchall())

            for eid in alvos:
                cur.execute(f"""SELECT ConvenioCod FROM exames_catalogo_convenio
                                 WHERE ExameCatalogoID = %s AND ConvenioCod IN ({ph_conv})""",
                            [eid, *da_planilha])
                antes = {r["ConvenioCod"] for r in cur.fetchall()}
                depois = set(ex["convenios"])
                entra, sai = depois - antes, antes - depois
                if not (entra or sai):
                    continue
                total_mudou += 1
                if aplicar:
                    if sai:
                        cur.execute(f"""DELETE FROM exames_catalogo_convenio WHERE ExameCatalogoID = %s
                                         AND ConvenioCod IN ({','.join(['%s'] * len(sai))})""", [eid, *sai])
                    cur.executemany("""INSERT IGNORE INTO exames_catalogo_convenio
                                           (ExameCatalogoID, ConvenioCod, NomeUsuario) VALUES (%s, %s, %s)""",
                                    [(eid, c, AUTOR) for c in entra])
                    cur.execute("""UPDATE exames_catalogo e SET e.RequerAutorizacao =
                                     EXISTS (SELECT 1 FROM exames_catalogo_convenio c
                                              WHERE c.ExameCatalogoID = e.ExameCatalogoID)
                                    WHERE e.ExameCatalogoID = %s""", (eid,))
            aviso = f"  (código não encontrado: {sorted(nao_achou)})" if nao_achou else ""
            print(f"{ex['nome']}: códigos {', '.join(cods)} -> {len(ex['convenios'])} convênios{aviso}")

        if aplicar:
            conn.commit()
            print(f"\nGravado: {total_mudou} cadastro(s) alterado(s).")
        else:
            conn.rollback()
            print(f"\nSimulação: {total_mudou} cadastro(s) mudariam. Rode com --aplicar para gravar.")
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
