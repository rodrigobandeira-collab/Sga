"""Documentos do NEOH → obrigatórios do Geral no SGI (só GET no NEOH).

Lê a lista de documentos do hospital no NEOH (HospitalAnexo) e grava em
tipos_anexo.ObrigatorioGeral o "obrigatório" de cada um (FLAG_OBRIGATORIO).
O casamento é pelo nome do documento; documento do NEOH que não existe no SGI
é criado. Tipos que só o SGI tem ficam como não obrigatórios no Geral.

Uso: NEOH_DADOS=dir python scripts/neoh/documentos.py [--gravar]
     (a sessão vem de $NEOH_DADOS/estado.json — scripts/neoh/sessao.py)
"""
import json
import os
import sys
import unicodedata
import urllib.parse
import urllib.request

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, RAIZ)
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(RAIZ, ".env"))
from app.utils.database import get_mysql_connection  # noqa: E402
from app.utils.anexos_regras import garantir_coluna_geral  # noqa: E402

API = "https://neohapiprd-eastus2.azurewebsites.net/api/"
HOSPITAL = "2434658000137"


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return " ".join(s.upper().split())


def lista_neoh():
    est = json.load(open(os.path.join(os.environ.get("NEOH_DADOS", "."), "estado.json")))
    tok = next(c["value"] for c in est["cookies"] if c["name"] == "token")
    url = API + "HospitalAnexo/GetAllByIdHospitalAndCaraterAndProcedimentos?" + urllib.parse.urlencode(
        {"idHospital": HOSPITAL, "caraterAtendimento": ""})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Authorization": "Bearer " + tok,
                                               "client_id": HOSPITAL})   # sempre GET
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def main():
    gravar = "--gravar" in sys.argv
    docs = [d for d in lista_neoh() if d.get("BIT_ATIVO")]
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    garantir_coluna_geral(cur)
    cur.execute("SELECT TipoAnexoID, Nome, ObrigatorioGeral FROM tipos_anexo")
    sgi = {norm(r["Nome"]): r for r in cur.fetchall()}
    mudou = []
    vistos = set()
    # O NEOH hoje não marca nenhum documento como obrigatório: aí a lista do SGI (definida em
    # Configurações › Tipos de anexo) fica como está; só se o NEOH marcar algum é que ele manda.
    neoh_manda = any(d.get("FLAG_OBRIGATORIO") or d.get("BitObrigatorioMedico") for d in docs)
    if not neoh_manda:
        print("NEOH sem obrigatórios: mantidos os obrigatórios do Geral definidos no SGI")
    for d in docs:
        nome = " ".join(str(d["DS_NOME_ANEXO"]).split()).upper()
        ob = 1 if (d.get("FLAG_OBRIGATORIO") or d.get("BitObrigatorioMedico")) else 0
        print(f"NEOH: {nome:<28} obrigatório={'SIM' if ob else 'não'}")
        r = sgi.get(norm(nome))
        if r is None:
            mudou.append(f"criar {nome} (obrigatório no Geral: {'sim' if ob else 'não'})")
            if gravar:
                cur.execute("SELECT COALESCE(MAX(Ordem),0)+1 n FROM tipos_anexo")
                cur.execute("""INSERT INTO tipos_anexo (Nome, Obrigatorio, ObrigatorioGeral, ObrigatorioMedico,
                                 GeraPendencia, Ativo, Ordem) VALUES (%s,0,%s,0,0,1,%s)""",
                            (nome, ob, cur.fetchone()["n"]))
            continue
        vistos.add(r["TipoAnexoID"])
        if neoh_manda and int(r["ObrigatorioGeral"] or 0) != ob:
            mudou.append(f"{r['Nome']}: obrigatório no Geral {'sim' if ob else 'não'}")
            if gravar:
                cur.execute("UPDATE tipos_anexo SET ObrigatorioGeral=%s WHERE TipoAnexoID=%s", (ob, r["TipoAnexoID"]))
    for r in sgi.values():
        if neoh_manda and r["TipoAnexoID"] not in vistos and int(r["ObrigatorioGeral"] or 0):
            mudou.append(f"{r['Nome']}: não está no NEOH, deixa de ser obrigatório no Geral")
            if gravar:
                cur.execute("UPDATE tipos_anexo SET ObrigatorioGeral=0 WHERE TipoAnexoID=%s", (r["TipoAnexoID"],))
    print("mudanças:", mudou or "nenhuma")
    if gravar:
        obrig = [" ".join(str(d["DS_NOME_ANEXO"]).split()) for d in docs
                 if d.get("FLAG_OBRIGATORIO") or d.get("BitObrigatorioMedico")]
        cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                       VALUES (NULL, NULL, 'Configuracoes', 'TIPOS_ANEXO_GERAL_NEOH', %s, 'SGC')""",
                    (("Obrigatórios do Geral sincronizados com o NEOH: "
                      + (", ".join(obrig) if obrig else "nenhum documento obrigatório no NEOH")
                      + (" · " + "; ".join(mudou) if mudou else ""))[:1000],))
        conn.commit()
        print("gravado")


if __name__ == "__main__":
    main()
