"""MedSênior com login feito por uma pessoa (portal-credenciado/): prepara a lista e traz o resultado para o SGI.

O portal passou a pedir "Não sou um robô" no login (11/12/2026), e a leitura do serviço parou. Agora uma pessoa
faz o login na janela do Chrome, o portal-credenciado lê os pedidos nessa sessão e este script aplica no SGI as
MESMAS regras de app/utils/medsenior_auto.py.

    medsenior_sessao.py exportar            escreve portal-credenciado/data/input.json com os pedidos acompanhados
    medsenior_sessao.py importar            mostra o que mudaria (não grava nada)
    medsenior_sessao.py importar --aplicar  grava no SGI (respeita a chave MEDSENIOR_MOVER)

--arquivo troca o arquivo, quando a leitura roda em outro computador.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
DADOS = os.path.join(RAIZ, "portal-credenciado", "data")
VALIDADE_H = 12  # leitura mais velha que isso não decide etapa


class Invalido(Exception):
    pass


class PortalLido:
    """Faz o papel do Portal de medsenior_portal: devolve o que já foi lido."""

    def __init__(self, pedidos):
        self.pedidos = pedidos

    def pedido(self, numero):
        return self.pedidos[numero]


def ler_resultado(doc, agora=None):
    """{numero: dados (None = o portal não mostra o pedido)}. Pedido com erro na leitura fica fora."""
    if not isinstance(doc, dict) or doc.get("fluxo") != "consultar" or not isinstance(doc.get("pedidos"), list):
        raise Invalido("o arquivo não é um resultado do fluxo 'consultar'")
    agora = agora or datetime.now(timezone.utc)
    try:
        inicio = datetime.fromisoformat(str(doc.get("inicio")).replace("Z", "+00:00"))
        idade = agora - inicio
    except (ValueError, TypeError):
        raise Invalido("o arquivo não diz quando a leitura foi feita")
    if idade > timedelta(hours=VALIDADE_H) or idade < -timedelta(minutes=10):
        raise Invalido(f"a leitura é de {inicio:%d/%m/%Y %H:%M} UTC; rode o portal-credenciado de novo")
    out = {}
    for p in doc["pedidos"]:
        n, d = str(p.get("numero") or ""), p.get("dados")
        if p.get("resultado") == "nao_encontrado":
            out[n] = None
        elif p.get("resultado") == "ok" and isinstance(d, dict) and d.get("numero") == n and d.get("sequencias") and d.get("itens"):
            out[n] = d
    return out


def mudou_depois(cur, sid, inicio):
    """A guia mudou de etapa depois da leitura? Então a leitura não decide mais nada sobre ela."""
    cur.execute("""SELECT TIMESTAMPADD(SECOND, TIMESTAMPDIFF(SECOND, NOW(), UTC_TIMESTAMP()), DataRegistro) AS utc
                     FROM autorizacaostatushistorico WHERE SolicitacaoID = %s ORDER BY StatusHistoricoID DESC LIMIT 1""", (sid,))
    r = cur.fetchone()
    return bool(r and r["utc"] and r["utc"].replace(tzinfo=timezone.utc) >= inicio)


def separar(guias, lidos, numeros):
    """(guias com todos os pedidos lidos, guias que ficam para a próxima leitura)."""
    prontas, faltam = [], []
    for r in guias:
        nums = numeros(r["NumeroPedido"])
        if nums:
            (prontas if all(n in lidos for n in nums) else faltam).append(r)
    return prontas, faltam


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("comando", choices=("exportar", "importar"))
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--arquivo")
    a = ap.parse_args()
    from dotenv import load_dotenv
    load_dotenv(os.path.join(RAIZ, ".env"))
    from app.utils import medsenior_auto as ms
    from app.utils.database import get_mysql_connection
    from app.utils.sauderecife_auto import _nome_status, _permitido
    from app.utils import operadora

    lidos = inicio = None
    if a.comando == "importar":
        try:
            with open(a.arquivo or os.path.join(DADOS, "resultado.json"), encoding="utf-8") as f:
                doc = json.load(f)
            lidos = ler_resultado(doc)
            inicio = datetime.fromisoformat(doc["inicio"].replace("Z", "+00:00"))
        except (OSError, ValueError, Invalido) as e:
            sys.exit(f"Não importado: {e}")
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        if a.comando == "exportar":
            nums = sorted({n for r in ms._guias_sgi(cur) for n in ms.numeros(r["NumeroPedido"])})
            destino = a.arquivo or os.path.join(DADOS, "input.json")
            with open(destino, "w", encoding="utf-8") as f:
                json.dump([{"numero": n} for n in nums], f, indent=1)
            print(f"{len(nums)} pedido(s) em {destino}")
            return
        if a.aplicar:  # a mesma trava do ciclo do serviço: uma volta por vez
            cur.execute("SELECT GET_LOCK('sgi_medsenior_portal', 5) AS ok")
            if not (cur.fetchone() or {}).get("ok"):
                sys.exit("Outra leitura da MedSênior está em andamento; tente em um minuto.")
        prontas, faltam = separar(ms._guias_sgi(cur), lidos, ms.numeros)
        print(f"{len(prontas)} guia(s) com leitura; {len(faltam)} sem leitura: {', '.join(r['SolicitacaoID'] for r in faltam) or '-'}")
        mudaram = {r["SolicitacaoID"] for r in prontas if mudou_depois(cur, r["SolicitacaoID"], inicio)}
        if mudaram:
            print(f"Puladas, mudaram de etapa depois da leitura: {', '.join(sorted(mudaram))}")
        prontas = [r for r in prontas if r["SolicitacaoID"] not in mudaram]
        if not ms.chave("MEDSENIOR_MOVER"):
            print("MEDSENIOR_MOVER está desligada: --aplicar só anota a situação, não muda etapa.")
        if not a.aplicar:
            for r in prontas:
                nums = ms.numeros(r["NumeroPedido"])
                ds = [lidos[n] for n in nums]
                if None in ds:
                    print(f"  {r['SolicitacaoID']}: o portal não mostra o pedido {', '.join(nums)}")
                    continue
                para, sit, _neg, _senha = ms.avaliar(ds)
                muda = para and para != r["StatusID"] and not (r["StatusID"] == ms.FALTA_GUIA and para == ms.EM_ANALISE)
                nao = None
                if muda and not _permitido(cur, r["StatusID"], para):
                    nao = "o fluxo não permite"
                elif muda and para not in (ms.AUTORIZADA, ms.AUTORIZADA_PARCIAL):  # nessas, os números são gravados antes
                    nao = operadora.checar(cur, r["SolicitacaoID"], para)
                print(f"  {r['SolicitacaoID']}: {sit} | {_nome_status(cur, r['StatusID'])}"
                      + (f" -> {_nome_status(cur, para)}" if muda else " (fica)") + (f" (não move: {nao})" if nao else ""))
            print("Nada foi gravado. Para gravar: --aplicar")
            return
        ms.garantir(cur)
        resumo = {"acompanhadas": 0, "movidas": [], "moveria": [], "nao_movidas": [], "erros": 0}
        for r in prontas:
            try:
                ms._acompanhar(conn, cur, PortalLido(lidos), r, resumo)
            except Exception as e:
                conn.rollback()
                resumo["erros"] += 1
                print(f"  {r['SolicitacaoID']}: {e}")
        print(f"[MEDSENIOR_PORTAL] sessão assistida: {json.dumps(resumo, ensure_ascii=False)}")
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
