"""Guias de oftalmologia migradas do NEOH em stand by (fora do SGI, reversível).

O NEOH guardava também pedidos de oftalmologia, que o SGI já trata no fluxo
próprio. As guias migradas cuja especialidade no NEOH é OFTALMOLOGIA saem de
todas as telas trocando a Marca para "NEOH STAND BY" (marca que nenhum usuário
tem). A marca original fica em neoh_migracao.MarcaOriginal para voltar.

    python scripts/neoh_stand_by.py --dados <pasta da migração>            # só mostra
    python scripts/neoh_stand_by.py --dados <pasta da migração> --gravar   # aplica
    python scripts/neoh_stand_by.py --desfazer --gravar                    # volta todas
"""
import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from app.utils.database import get_mysql_connection  # noqa: E402
from app.utils import fluxo_geral as fg  # noqa: E402


def garantir(cur):
    cur.execute("SHOW COLUMNS FROM neoh_migracao LIKE 'StandBy'")
    if not cur.fetchone():
        cur.execute("""ALTER TABLE neoh_migracao
                         ADD COLUMN Especialidade VARCHAR(80) NULL,
                         ADD COLUMN StandBy TINYINT NOT NULL DEFAULT 0,
                         ADD COLUMN MarcaOriginal VARCHAR(60) NULL""")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dados", help="pasta da migração (com det/<IdAgendamento>.json)")
    ap.add_argument("--gravar", action="store_true")
    ap.add_argument("--desfazer", action="store_true")
    a = ap.parse_args()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    garantir(cur)
    conn.commit()

    if a.desfazer:
        cur.execute("SELECT IdAgendamento, SolicitacaoID, MarcaOriginal FROM neoh_migracao WHERE StandBy = 1")
        rows = cur.fetchall()
        print(f"guias em stand by a voltar: {len(rows)}")
        if a.gravar:
            for r in rows:
                cur.execute("UPDATE solicitacoes SET Marca=%s WHERE SolicitacaoID=%s AND Marca=%s",
                            (r["MarcaOriginal"] or fg.MARCA, r["SolicitacaoID"], fg.STAND_BY))
                cur.execute("UPDATE neoh_migracao SET StandBy=0 WHERE IdAgendamento=%s", (r["IdAgendamento"],))
            cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                           VALUES (NULL, NULL, 'Solicitacao', 'NEOH_STAND_BY_DESFAZER', %s, 'SGC')""",
                        (f"{len(rows)} guia(s) de oftalmologia migradas do NEOH voltaram ao SGI",))
            conn.commit()
        return

    if not a.dados:
        ap.error("--dados é obrigatório")
    esp = {}
    for f in glob.glob(os.path.join(a.dados, "det", "*.json")):
        try:
            d = json.load(open(f))
        except ValueError:
            continue
        esp[int(d.get("IdAgendamento") or os.path.basename(f)[:-5])] = str(d.get("DsEspecialidade") or "").strip()
    cur.execute("SELECT IdAgendamento, SolicitacaoID, StandBy FROM neoh_migracao")
    mig = cur.fetchall()
    alvo = [r for r in mig if fg.eh_oftalmo_neoh(esp.get(int(r["IdAgendamento"]))) and not r["StandBy"]]
    print(f"migradas: {len(mig)} · com especialidade lida: {sum(1 for r in mig if int(r['IdAgendamento']) in esp)}"
          f" · oftalmologia a pôr em stand by: {len(alvo)}")
    if not a.gravar:
        print(", ".join(r["SolicitacaoID"] for r in alvo[:30]), "..." if len(alvo) > 30 else "")
        return
    for r in mig:
        e = esp.get(int(r["IdAgendamento"]))
        if e:
            cur.execute("UPDATE neoh_migracao SET Especialidade=%s WHERE IdAgendamento=%s", (e[:80], r["IdAgendamento"]))
    for r in alvo:
        cur.execute("SELECT MAX(Marca) m FROM solicitacoes WHERE SolicitacaoID=%s", (r["SolicitacaoID"],))
        original = (cur.fetchone() or {}).get("m") or fg.MARCA
        cur.execute("UPDATE neoh_migracao SET StandBy=1, MarcaOriginal=%s WHERE IdAgendamento=%s",
                    (original, r["IdAgendamento"]))
        cur.execute("UPDATE solicitacoes SET Marca=%s WHERE SolicitacaoID=%s", (fg.STAND_BY, r["SolicitacaoID"]))
    cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                   VALUES (NULL, NULL, 'Solicitacao', 'NEOH_STAND_BY', %s, 'SGC')""",
                (f"{len(alvo)} guia(s) migradas do NEOH com especialidade OFTALMOLOGIA em stand by "
                 f"(Marca '{fg.STAND_BY}'; original em neoh_migracao.MarcaOriginal)",))
    conn.commit()
    print("gravado")


if __name__ == "__main__":
    main()
