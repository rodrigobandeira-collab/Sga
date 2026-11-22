"""Cópia de segurança do banco do SGC, em SQL comprimido.

POR QUE EM PYTHON, E NÃO mysqldump
----------------------------------
O mysqldump precisa da senha na linha de comando ou num arquivo — e senha de
produção escrita em disco, mesmo que temporária, é um rastro que fica. Aqui a
conexão é a mesma que a aplicação usa: as credenciais são lidas pelo processo e
não passam por lugar nenhum onde alguém as veja depois.

O arquivo sai com CREATE TABLE e INSERTs, na ordem em que as tabelas aparecem,
e pode ser restaurado com:

    zcat backups/<arquivo>.sql.gz | mysql -u <usuario> -p gestaocirurgias

USO
---
    .venv/bin/python scripts/backup_banco.py
    .venv/bin/python scripts/backup_banco.py --saida /outro/caminho
"""
import argparse
import datetime
import gzip
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(RAIZ, ".env"))

from app.utils.database import get_mysql_connection  # noqa: E402


def literal(v):
    """Um valor como SQL. bytes viram x'..' para não depender de codificação."""
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (bytes, bytearray)):
        return "x'" + v.hex() + "'"
    if isinstance(v, (datetime.datetime, datetime.date, datetime.time)):
        return "'" + str(v) + "'"
    texto = str(v)
    for de, para in (("\\", "\\\\"), ("'", "\\'"), ("\n", "\\n"),
                     ("\r", "\\r"), ("\x00", "\\0"), ("\x1a", "\\Z")):
        texto = texto.replace(de, para)
    return "'" + texto + "'"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", help="caminho do arquivo .sql.gz")
    args = ap.parse_args()

    destino = args.saida or os.path.join(
        RAIZ, "backups",
        "gestaocirurgias_%s.sql.gz" % datetime.datetime.now().strftime("%Y%m%d_%H%M"))
    os.makedirs(os.path.dirname(destino), exist_ok=True)

    conn = get_mysql_connection()
    cur = conn.cursor()
    cur.execute("SELECT DATABASE()")
    base = cur.fetchone()[0]
    cur.execute("SHOW FULL TABLES WHERE Table_type = 'BASE TABLE'")
    tabelas = [r[0] for r in cur.fetchall()]

    linhas_total = 0
    with gzip.open(destino, "wt", encoding="utf-8") as f:
        f.write("-- SGC · %s · %s\n" % (base, datetime.datetime.now()))
        # Sem checagem de chave durante a carga: a ordem das tabelas aqui não
        # respeita dependências, e restaurar quebraria na primeira referência.
        f.write("SET FOREIGN_KEY_CHECKS=0;\nSET NAMES utf8mb4;\n\n")
        for t in tabelas:
            cur.execute("SHOW CREATE TABLE `%s`" % t)
            f.write("DROP TABLE IF EXISTS `%s`;\n%s;\n" % (t, cur.fetchone()[1]))
            cur.execute("SELECT * FROM `%s`" % t)
            colunas = [d[0] for d in cur.description]
            n = 0
            while True:
                lote = cur.fetchmany(500)
                if not lote:
                    break
                valores = ",".join("(" + ",".join(literal(v) for v in linha) + ")"
                                   for linha in lote)
                f.write("INSERT INTO `%s` (%s) VALUES %s;\n"
                        % (t, ",".join("`%s`" % c for c in colunas), valores))
                n += len(lote)
            f.write("\n")
            linhas_total += n
            print(f"  {t:<34} {n:>8} linha(s)")
        f.write("SET FOREIGN_KEY_CHECKS=1;\n")

    cur.close()
    conn.close()
    tamanho = os.path.getsize(destino) / 1024 / 1024
    print(f"\n{len(tabelas)} tabelas, {linhas_total} linhas -> {destino} ({tamanho:.1f} MB)")


if __name__ == "__main__":
    main()
