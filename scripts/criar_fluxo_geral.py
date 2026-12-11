"""Grava as passagens do Fluxo Geral (status_transicao_geral) a partir do NEOH.

Entrada: --logs, um JSON {ID_AGENDAMENTO: [logsistema do pedido]} lido do NEOH
(logsistema/GetAll, MODULO=4) — só leitura. Cada "TROCA DE FASE PARA: X" em
ordem de data é uma passagem; a primeira parte de SOLICITADO (o pedido nasce
lá). Fases com OFTALMO no nome são do Oftalmo e ficam de fora.

Ficam de fora também, porque no SGI têm caminho próprio:
  - destino AGENDADO (14): só pelo botão Agendar cirurgia (cria o aviso no MV);
  - destino REALIZADO (15): vem do MV (no NEOH, gatilho _302_FINALIZADO).
Passagens usadas menos de --minimo vezes são ruído e não entram.

Sem --aplicar só mostra.
"""
import argparse, collections, json, os, sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
from dotenv import load_dotenv
load_dotenv(os.path.join(RAIZ, ".env"))
from app.utils.database import get_mysql_connection
from app.utils import fluxo_geral

POR_NOME = {nome: sid for sid, nome, _o in fluxo_geral.ETAPAS}
FORA_DESTINO = {14, 15}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", help="sem logs: passagens livres entre as fases, como o workflow do NEOH")
    ap.add_argument("--minimo", type=int, default=3)
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args()
    if not a.logs:
        # "Trocar fase" do NEOH (TrocaFase/GetModalTrocaFase, conferido em
        # 09/12/2026): de qualquer fase, a mesma lista — AGENDADO, EM COTAÇÃO,
        # COTAÇÃO FINALIZADA, VALIDAÇÃO OPME, PARA REVALIDAÇÃO, NA OPERADORA,
        # AUTORIZADO, NEGADO. SOLICITADO, REALIZADO e CANCELADO não estão na
        # lista (vêm de evento/gatilho), e pedido cancelado ou realizado não
        # troca de fase. No SGI, AGENDADO segue pelo aviso no MV (FORA_DESTINO) e
        # CANCELADO fica como destino: é o "Cancelar pedido" do NEOH.
        ids = [sid for sid, _n, _o in fluxo_geral.ETAPAS]
        destinos = [d for d in ids if d not in FORA_DESTINO and d != 1]
        usar = {(o, d): 0 for o in ids for d in destinos if o != d and o not in (15, 16)}
        nome = fluxo_geral.NOME
        for o in ids:
            ds = [nome[d] for (oo, d) in usar if oo == o]
            print(f"{nome[o]:<20} -> {', '.join(ds) or '(fim)'}")
        return gravar(a, usar)
    logs = json.load(open(a.logs))
    cont = collections.Counter()
    desconhecidas = collections.Counter()
    for _id, linhas in logs.items():
        if not linhas:
            continue
        trocas = sorted((l for l in linhas if (l.get("COMPLEMENTO") or "").startswith("TROCA DE FASE PARA:")),
                        key=lambda l: l.get("DT_LOG") or "")
        atual = POR_NOME["SOLICITADO"]
        for l in trocas:
            nome = l["COMPLEMENTO"].split(":", 1)[1].strip().upper()
            if "OFTALMO" in nome:
                atual = None
                continue
            sid = POR_NOME.get(nome)
            if sid is None:
                desconhecidas[nome] += 1
                atual = None
                continue
            if atual is not None and atual != sid:
                cont[(atual, sid)] += 1
            atual = sid
    nome = fluxo_geral.NOME
    usar = {k: n for k, n in cont.items() if n >= a.minimo and k[1] not in FORA_DESTINO}
    print(f"pedidos com log: {sum(1 for v in logs.values() if v)}")
    for (o, d), n in sorted(cont.items(), key=lambda x: (x[0][0], -x[1])):
        marca = "  " if (o, d) in usar else "x "
        print(f"{marca}{nome[o]:<20} -> {nome[d]:<20} {n}")
    if desconhecidas:
        print("fases desconhecidas:", dict(desconhecidas))
    print(f"\npassagens que entram: {len(usar)} (x = fora: raras ou com caminho próprio no SGI)")
    return gravar(a, usar)


def gravar(a, usar):
    if not a.aplicar:
        print("(simulação — rode com --aplicar)")
        return
    conn = get_mysql_connection()
    cur = conn.cursor()
    fluxo_geral.garantir(cur)
    cur.execute("DELETE FROM status_transicao_geral")
    cur.executemany("INSERT INTO status_transicao_geral (StatusOrigemID, StatusDestinoID, Usos) VALUES (%s,%s,%s)",
                    [(o, d, n) for (o, d), n in usar.items()])
    cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                   VALUES (NULL, NULL, 'Configurações', 'FLUXO_GERAL', %s, 'SGC')""",
                (f"Fluxo Geral: {len(usar)} passagens gravadas ({'uso no NEOH' if a.logs else 'livres como o workflow do NEOH'}).",))
    conn.commit()
    cur.close()
    conn.close()
    print("APLICADO")


if __name__ == "__main__":
    main()
