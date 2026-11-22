"""Tira o servidor inexistente dos caminhos de anexo já gravados.

O banco guardava o caminho começando por \\\\najaapp-sv01\\Naja\\anexos_sgc — uma
máquina que não existe. Nunca quebrou a leitura, porque o sistema descarta tudo
até "anexos_sgc" e lê o arquivo na pasta real; mas quem abrisse o banco iria
procurar um servidor que não está lá.

Este script reescreve os caminhos para a forma sem servidor:

    \\\\najaapp-sv01\\Naja\\anexos_sgc\\018810\\M90025\\laudo.pdf
                       anexos_sgc\\018810\\M90025\\laudo.pdf

Paciente, solicitação e arquivo continuam iguais, então nada muda para quem usa:
o arquivo lido é exatamente o mesmo. Antes de gravar, cada anexo é procurado no
disco — o que não for encontrado é mostrado e NÃO é alterado, porque aí o
caminho errado é a única pista que sobra para achá-lo.

USO
---
    .venv/bin/python scripts/corrigir_caminho_anexos.py
    .venv/bin/python scripts/corrigir_caminho_anexos.py --aplicar
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(RAIZ, ".env"))

from app.routes.anexos import caminho_local  # noqa: E402
from app.utils.database import get_mysql_connection  # noqa: E402

MARCA = "anexos_sgc"


def sem_servidor(caminho):
    """O mesmo caminho a partir de 'anexos_sgc'. None se não houver a marca."""
    partes = [x for x in str(caminho).replace("/", "\\").split("\\") if x]
    minusc = [x.lower() for x in partes]
    if MARCA not in minusc:
        return None
    return "\\".join(partes[minusc.index(MARCA):])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("""SELECT AnexoSolicitacaoID, AnexoNome, CaminhoAnexo
                     FROM anexossolicitacao ORDER BY DataAnexo""")
    linhas = cur.fetchall()

    mudar, pular = [], []
    for r in linhas:
        novo = sem_servidor(r["CaminhoAnexo"])
        if not novo or novo == r["CaminhoAnexo"]:
            continue
        disco = caminho_local(r["CaminhoAnexo"])
        (mudar if os.path.exists(disco) else pular).append((r, novo, disco))

    print(f"{len(linhas)} anexo(s) no banco.\n")
    for r, novo, _ in mudar:
        print(f"  {r['AnexoSolicitacaoID']}")
        print(f"     de:   {r['CaminhoAnexo']}")
        print(f"     para: {novo}")
    for r, novo, disco in pular:
        print(f"  {r['AnexoSolicitacaoID']}: arquivo não encontrado em {disco} "
              f"— mantido como está")

    print(f"\n{len(mudar)} a corrigir, {len(pular)} mantido(s) por falta do arquivo.")
    if not args.aplicar:
        print("Nada foi alterado. Rode com --aplicar.")
        return

    gravados = 0
    try:
        for r, novo, _ in mudar:
            cur.execute("""UPDATE anexossolicitacao SET CaminhoAnexo = %s
                            WHERE AnexoSolicitacaoID = %s""",
                        (novo, r["AnexoSolicitacaoID"]))
            gravados += cur.rowcount
        conn.commit()
        print(f"{gravados} caminho(s) corrigido(s).")
    except Exception as e:
        conn.rollback()
        print(f"ERRO, nada foi alterado: {e}")
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
