"""Preenche CID, código TUSS e CRM do médico das solicitações que já estavam no SGA.

O sincronismo passou a trazer os dois (queries/mv/03_solicitacao_cirurgia_pep.sql),
mas só para o que ainda está na janela dele. Este script cobre o resto, lendo do MV:
  - CID: ATENDIME.CD_CID do atendimento da solicitação (coluna Atendimento);
  - TUSS: app/utils/cid_tuss.tuss_do_mv pelo procedimento e convênio;
  - CRM: app/utils/cid_tuss.crm_do_mv pelo código do médico (MV) ou pelo nome.
Não sobrescreve CID já informado. Só grava no MySQL do SGA; no MV só lê.

    .venv/bin/python scripts/preencher_cid_tuss.py            # mostra
    .venv/bin/python scripts/preencher_cid_tuss.py --executar # grava
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from app.utils import cid_tuss  # noqa: E402
from app.utils.database import get_mysql_connection  # noqa: E402
from conexao_mv import fetch_all  # noqa: E402


def cids_dos_atendimentos(atendimentos):
    saida = {}
    atds = sorted({int(a) for a in atendimentos if str(a or "").isdigit()})
    for i in range(0, len(atds), 500):
        bloco = atds[i:i + 500]
        binds = {f"a{j}": v for j, v in enumerate(bloco)}
        ph = ", ".join(f":a{j}" for j in range(len(bloco)))
        for r in fetch_all(f"""SELECT CD_ATENDIMENTO, CD_CID FROM DBAMV.ATENDIME
                                WHERE CD_ATENDIMENTO IN ({ph}) AND CD_CID IS NOT NULL""", binds):
            saida[int(r["CD_ATENDIMENTO"])] = str(r["CD_CID"]).strip()
    return saida


def main(executar):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("""SELECT SolicitacaoID, SolicitacaoProcedID, ProcedimentoID, ConvenioCod,
                          Atendimento, CID, CodigoTUSS
                     FROM solicitacoes
                    WHERE (CID IS NULL OR CID = '' OR CodigoTUSS IS NULL OR CodigoTUSS = '')""")
    linhas = cur.fetchall()
    print(f"{len(linhas)} linha(s) sem CID ou sem TUSS")

    cids = cids_dos_atendimentos([l["Atendimento"] for l in linhas if not l["CID"]])
    por_conv = {}
    for l in linhas:
        if not l["CodigoTUSS"]:
            por_conv.setdefault(l["ConvenioCod"], set()).add(l["ProcedimentoID"])
    tuss = {conv: cid_tuss.tuss_do_mv(procs, conv) for conv, procs in por_conv.items()}

    n_cid = n_tuss = 0
    for l in linhas:
        novo_cid = None if l["CID"] else cids.get(int(l["Atendimento"])) if str(l["Atendimento"] or "").isdigit() else None
        novo_tuss = None if l["CodigoTUSS"] else (tuss.get(l["ConvenioCod"]) or {}).get(str(l["ProcedimentoID"]))
        if not novo_cid and not novo_tuss:
            continue
        cur.execute("""UPDATE solicitacoes
                          SET CID = COALESCE(NULLIF(CID, ''), %s),
                              CodigoTUSS = COALESCE(NULLIF(CodigoTUSS, ''), %s)
                        WHERE SolicitacaoID = %s AND SolicitacaoProcedID = %s""",
                    (novo_cid, novo_tuss, l["SolicitacaoID"], l["SolicitacaoProcedID"]))
        n_cid += bool(novo_cid)
        n_tuss += bool(novo_tuss)
    print(f"CID preenchido em {n_cid} linha(s); TUSS em {n_tuss}.")

    # CRM do médico: todas as linhas sem CRM.
    cur.execute("""SELECT DISTINCT SolicitacaoID, MedicoCod, MedicoNome, Origem FROM solicitacoes
                    WHERE (MedicoCRM IS NULL OR MedicoCRM = '') AND MedicoNome IS NOT NULL""")
    sem_crm = cur.fetchall()
    por_cod, por_nome = cid_tuss.crm_do_mv(
        [l["MedicoCod"] for l in sem_crm if l["Origem"] == "MV"],
        [l["MedicoNome"] for l in sem_crm])
    n_crm = 0
    for l in sem_crm:
        crm = (por_cod.get(int(l["MedicoCod"])) if l["Origem"] == "MV" and str(l["MedicoCod"] or "").isdigit() else None) \
            or por_nome.get((l["MedicoNome"] or "").strip().upper())
        if crm:
            cur.execute("""UPDATE solicitacoes SET MedicoCRM = %s
                            WHERE SolicitacaoID = %s AND (MedicoCRM IS NULL OR MedicoCRM = '')""",
                        (crm, l["SolicitacaoID"]))
            n_crm += 1
    print(f"CRM preenchido em {n_crm} de {len(sem_crm)} solicitação(ões) sem CRM.")
    if executar:
        conn.commit()
        print("Gravado.")
    else:
        conn.rollback()
        print("Simulação — nada gravado. Rode com --executar.")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main("--executar" in sys.argv)
