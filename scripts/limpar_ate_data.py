"""Tira do SGC o que ficou do período de treinamento, guardando o que é de hoje.

POR QUE
-------
O sistema foi usado para treinar antes de entrar em produção, e o banco ficou
com solicitações de cirurgia, autorizações em andamento e agendamentos desse
ensaio. Misturados com o que a operação real começa a produzir, viram ruído:
ninguém sabe qual fila é de verdade.

Fica o que é do corte em diante, e também o que foi MOVIMENTADO de lá para cá:
uma solicitação aberta em agosto e autorizada hoje de manhã é trabalho da
operação real. Olhar só a data de criação a levaria embora, com a autorização
junto.

E O QUE VOLTA SOZINHO?
----------------------
As solicitações vêm do MV pelo sincronizador, então apagar sem mais nada faria
elas reaparecerem na próxima passada. Quem segura é SGC_DATA_CORTE no .env — o
sincronizador não olha nada anterior a essa data. Limpar sem o corte configurado
é trabalho perdido, e por isso o script avisa quando ele está ausente.

O QUE ESTE SCRIPT NÃO APAGA, DE PROPÓSITO
-----------------------------------------
  auditoria           é o registro do que foi feito, inclusive do que este
                      script fizer. Apagar trilha de auditoria para "limpar"
                      é justamente o que ela existe para impedir.
  orcamentos_gerados  espelham orçamento e crédito gravados no MV. Apagar a
                      linha daqui não desfaz a cobrança de lá: sumiria a
                      referência e a cobrança continuaria de pé.
  exames              vêm inteiros do MV e se refazem sozinhos; quem controla
                      o que aparece é SGC_DATA_CORTE, não o DELETE.
Para incluir os dois primeiros, --com-auditoria e --com-orcamentos.

ARQUIVOS DE ANEXO não são tocados: moram num compartilhamento de rede
(\\\\najaapp-sv01), e apagar arquivo de lá a partir daqui é risco sem ganho —
sem a linha no banco eles já não aparecem para ninguém.

USO
---
    .venv/bin/python scripts/limpar_ate_data.py                  # só mostra
    .venv/bin/python scripts/limpar_ate_data.py --aplicar
    .venv/bin/python scripts/limpar_ate_data.py --ate 2026-09-27 --aplicar
"""
import argparse
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(RAIZ, ".env"))

from app.utils.database import get_mysql_connection  # noqa: E402

# Tabelas presas à solicitação, na ordem de remoção: filhas antes da mãe.
DEPENDENTES = [
    ("autorizacaostatushistorico", "SolicitacaoID"),
    ("autorizacao", "SolicitacaoID"),
    ("pendencias_autorizacao", "SolicitacaoID"),
    ("lembretes_autorizacao", "SolicitacaoID"),
    ("agenda_contatos", "SolicitacaoID"),
    ("agendamentos", "SolicitacaoID"),
    ("solicitacao_vinculos", "SolicitacaoID"),
    ("solicitacao_requisicao_produto", "SolicitacaoID"),
    ("solicitacao_requisicao", "SolicitacaoID"),
]
OPCIONAIS = {
    "auditoria": ("SolicitacaoID", "--com-auditoria"),
    "orcamentos_gerados": ("SolicitacaoID", "--com-orcamentos"),
}


def existe(cur, tabela):
    cur.execute("""SELECT COUNT(*) FROM information_schema.TABLES
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s""", (tabela,))
    return cur.fetchone()[0] > 0


def limpar_exames(cur, corte, aplicar):
    """Tira da fila de exames o que é anterior ao corte.

    Diferente das cirurgias, aqui não há trabalho que só exista no SGC: o exame
    vem do MV e volta inteiro na próxima passada do sincronizador. Por isso a
    limpeza só faz sentido junto de SGC_DATA_CORTE — é ela que impede o retorno.

    São três tabelas, e as três precisam sair juntas:
      solicitacoes_exames   a fila de trabalho (autorizar, agendar)
      exames_demanda_itens  a tela "Todas as solicitações"
      exames_demanda        o resumo por exame e convênio
    Limpar só uma deixaria uma tela dizendo que o pedido existe e a outra não.
    """
    print(f"\n--- fila de exames, anterior a {corte} ---")
    plano = []
    for tabela, coluna in (("solicitacoes_exames", "DataSolicitacao"),
                           ("exames_demanda_itens", "DataSolicitacao"),
                           ("exames_demanda", "DataPedido")):
        if not existe(cur, tabela):
            continue
        cur.execute(f"SELECT COUNT(*) FROM `{tabela}` WHERE `{coluna}` < %s", (corte,))
        sai = cur.fetchone()[0]
        cur.execute(f"SELECT COUNT(*) FROM `{tabela}` WHERE `{coluna}` >= %s", (corte,))
        fica = cur.fetchone()[0]
        plano.append((tabela, coluna, sai))
        print(f"   {tabela:<24} {sai:>7} saem, {fica:>6} ficam")

    # O que está agendado no MV merece ser visto antes de sumir da fila: a vaga
    # continua lá, e sem a linha aqui ninguém acompanha a realização.
    cur.execute("""SELECT COUNT(*) FROM solicitacoes_exames
                    WHERE DataSolicitacao < %s AND StatusID = 2""", (corte,))
    agendados = cur.fetchone()[0]
    if agendados:
        print(f"   ATENÇÃO: {agendados} já agendado(s) no MV sairiam da fila. "
              f"A vaga continua marcada lá.")

    if not aplicar:
        return
    for tabela, coluna, _ in plano:
        cur.execute(f"DELETE FROM `{tabela}` WHERE `{coluna}` < %s", (corte,))
        print(f"   {tabela:<24} {cur.rowcount:>7} removida(s)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ate", help="remove o que for anterior a esta data "
                                  "(AAAA-MM-DD). Padrão: hoje.")
    ap.add_argument("--aplicar", action="store_true", help="apaga de verdade")
    ap.add_argument("--com-auditoria", action="store_true")
    ap.add_argument("--com-orcamentos", action="store_true")
    ap.add_argument("--exames-ate", help="também limpa a fila de exames anterior a "
                                         "esta data (AAAA-MM-DD).")
    args = ap.parse_args()

    corte = args.ate or datetime.date.today().isoformat()
    print(f"Corte: fica o que for de {corte} em diante; o anterior sai.\n")

    configurado = (os.getenv("SGC_DATA_CORTE") or "").strip()
    if not configurado:
        print("AVISO: SGC_DATA_CORTE não está no .env. Sem ela, o sincronizador\n"
              "       traz tudo de volta na próxima passada e esta limpeza não dura.\n")
    elif configurado > corte:
        print(f"AVISO: SGC_DATA_CORTE={configurado} é depois de {corte}; o\n"
              f"       sincronizador vai esconder também parte do que ficaria.\n")

    conn = get_mysql_connection()
    cur = conn.cursor()

    # Fica o que é do corte em diante OU o que foi MOVIMENTADO de lá para cá.
    # Só a data de criação não serve: uma solicitação aberta em agosto e
    # autorizada hoje de manhã é trabalho da operação real, não resíduo do
    # treino — e sairia junto, levando a autorização com ela.
    cur.execute("""SELECT SolicitacaoID FROM solicitacoes s
                    WHERE s.DataSolicitacao < %s
                      AND NOT EXISTS (SELECT 1 FROM autorizacaostatushistorico h
                                       WHERE h.SolicitacaoID = s.SolicitacaoID
                                         AND h.DataRegistro >= %s)""", (corte, corte))
    ids = [r[0] for r in cur.fetchall()]
    cur.execute("""SELECT COUNT(*) FROM solicitacoes s
                    WHERE s.DataSolicitacao >= %s
                       OR EXISTS (SELECT 1 FROM autorizacaostatushistorico h
                                   WHERE h.SolicitacaoID = s.SolicitacaoID
                                     AND h.DataRegistro >= %s)""", (corte, corte))
    ficam = cur.fetchone()[0]

    print(f"solicitações: {len(ids)} saem, {ficam} ficam")
    if not ids:
        # Sem cirurgia a remover ainda pode haver exame: as duas limpezas têm
        # cortes próprios e são pedidas separadamente. Sair aqui deixaria
        # --exames-ate sem efeito, em silêncio.
        print("Nenhuma solicitação de cirurgia a remover.")
        if args.exames_ate:
            limpar_exames(cur, args.exames_ate, args.aplicar)
            if args.aplicar:
                conn.commit()
                print("\nPronto.")
            else:
                print("\nNada foi alterado. Rode com --aplicar para remover.")
        return

    cur.execute("""SELECT a.SolicitacaoID, sa.StatusNome, s.PacienteNome
                     FROM autorizacao a
                     LEFT JOIN statusautorizacao sa ON sa.StatusID = a.StatusID
                     LEFT JOIN solicitacoes s ON s.SolicitacaoID = a.SolicitacaoID
                    WHERE s.SolicitacaoID IN ({}) """.format(
                        ", ".join(["%s"] * len(ids))), ids)
    emandamento = cur.fetchall()
    if emandamento:
        print(f"\nautorizações em andamento que saem ({len(emandamento)}):")
        for sid, status, nome in emandamento:
            print(f"   {sid:<10} {str(status)[:16]:<16} {str(nome)[:34]}")

    tabelas = list(DEPENDENTES)
    for tabela, (coluna, flag) in OPCIONAIS.items():
        if (flag == "--com-auditoria" and args.com_auditoria) or \
           (flag == "--com-orcamentos" and args.com_orcamentos):
            tabelas.insert(0, (tabela, coluna))

    marcas = ", ".join(["%s"] * len(ids))
    print("\nlinhas ligadas a essas solicitações:")
    plano = []
    for tabela, coluna in tabelas:
        if not existe(cur, tabela):
            continue
        cur.execute(f"SELECT COUNT(*) FROM `{tabela}` WHERE `{coluna}` IN ({marcas})", ids)
        n = cur.fetchone()[0]
        plano.append((tabela, coluna, n))
        print(f"   {tabela:<32} {n:>6}")
    for tabela, (coluna, flag) in sorted(OPCIONAIS.items()):
        if not any(t == tabela for t, _, _ in plano) and existe(cur, tabela):
            cur.execute(f"SELECT COUNT(*) FROM `{tabela}` WHERE `{coluna}` IN ({marcas})", ids)
            print(f"   {tabela:<32} {cur.fetchone()[0]:>6}  MANTIDA (use {flag})")

    if args.exames_ate:
        limpar_exames(cur, args.exames_ate, False)

    if not args.aplicar:
        print("\nNada foi alterado. Rode com --aplicar para remover.")
        return

    try:
        for tabela, coluna, _ in plano:
            cur.execute(f"DELETE FROM `{tabela}` WHERE `{coluna}` IN ({marcas})", ids)
            print(f"   {tabela:<32} {cur.rowcount:>6} removida(s)")
        cur.execute(f"DELETE FROM solicitacoes WHERE SolicitacaoID IN ({marcas})", ids)
        print(f"   {'solicitacoes':<32} {cur.rowcount:>6} removida(s)")
        if args.exames_ate:
            limpar_exames(cur, args.exames_ate, True)
        conn.commit()
        print("\nPronto.")
    except Exception as e:
        conn.rollback()
        print(f"\nERRO, nada foi alterado: {e}")
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
