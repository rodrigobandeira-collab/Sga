"""Fluxo do Geral (MAX DAY HOSPITAL): as fases do NEOH dentro do SGI.

O Geral trabalha no NEOH até a virada. Para a equipe reconhecer a tela, o
Fluxo Geral mostra as fases com os nomes e na ordem do workflow do NEOH
(Configurações › Workflow de lá, lido em 09/12/2026). Cada fase é uma etapa
que já existe no SGI — a mesma que as automações usam (aviso no MV em
Cirurgia Agendada, Realizada pelo MV, OPME...) —, então só o NOME e a ORDEM
são do NEOH; o comportamento é o do SGI.

Diferenças necessárias, todas para manter o que o NEOH faz:
  - AGENDADO (14) só se alcança criando o aviso no MV (botão Agendar
    cirurgia), como no NEOH, onde a fase vem do evento do aviso. Por isso o
    Geral agenda direto de AUTORIZADO (9), sem passar por Liberada (12).
  - REALIZADO (15) vem do MV (gatilho _302_FINALIZADO no NEOH), e CANCELADO
    (16) vem do cancelamento do aviso ou da ação de cancelar.

As passagens entre fases (status_transicao_geral) seguem o "Trocar fase" do
NEOH: de qualquer fase aberta para EM COTAÇÃO, COTAÇÃO FINALIZADA, VALIDAÇÃO
OPME, PARA REVALIDAÇÃO, NA OPERADORA, AUTORIZADO, NEGADO (e CANCELADO, que lá
é a ação "Cancelar pedido"); SOLICITADO não é destino; REALIZADO e CANCELADO
não saem. AGENDADO, manual no NEOH, aqui exige o aviso no MV. Gravadas por
scripts/criar_fluxo_geral.py, que também aceita restringir ao que foi usado
(--logs). Ficam numa tabela própria e não em
status_transicao: lá a reparação por modo (fluxo.reparar_saidas) copiaria as
passagens do Geral para o fluxo do Oftalmo.
"""
MARCA = "MAX DAY HOSPITAL"
# Guias de oftalmologia migradas do NEOH ficam fora do SGI (stand by) com esta
# marca, que nenhum usuário tem; a original fica em neoh_migracao.MarcaOriginal.
# Ver scripts/neoh_stand_by.py (--desfazer volta todas).
STAND_BY = "NEOH STAND BY"


def eh_oftalmo_neoh(especialidade):
    """Pedido do NEOH da especialidade oftalmologia (vai para stand by)."""
    return "OFTALM" in str(especialidade or "").upper()

# (StatusID, nome no NEOH, ordem no NEOH) — workflow do NEOH, só fases ativas
# do Geral (as "MAX DAY OFTALMO" são do Oftalmo, que já tem o seu fluxo).
ETAPAS = [
    (1, "SOLICITADO", 1),
    (14, "AGENDADO", 5),
    (40, "CIRURGIA SUSPENSA", 5),   # só pelo "Suspender cirurgia" do mapa; reagenda ou sai p/ 1/16
    (28, "EM COTAÇÃO", 6),
    (29, "COTAÇÃO FINALIZADA", 7),
    (30, "VALIDAÇÃO OPME", 8),
    (13, "PARA REVALIDAÇÃO", 9),
    (6, "NA OPERADORA", 10),
    (9, "AUTORIZADO", 11),
    (11, "NEGADO", 12),
    (15, "REALIZADO", 20),
    (16, "CANCELADO", 40),
]
NOME = {sid: nome for sid, nome, _o in ETAPAS}
ENCERRADAS = (15, 16)
AGENDA_DE = (9, 40, 43)   # de onde o Geral agenda (cria o aviso no MV); 40 = reagendar a suspensa;
                          # 43 = Liberado para Agendamento do Fluxo Particular (app/utils/fluxo_particular.py)
# Etapas do Fluxo Particular: têm tela própria e não entram nas "Outras" daqui.
ETAPAS_PARTICULAR = (41, 42, 43, 44)


def eh_geral(cur, solicitacao_id):
    cur.execute("SELECT Marca FROM solicitacoes WHERE SolicitacaoID=%s LIMIT 1", (solicitacao_id,))
    r = cur.fetchone()
    marca = (r.get("Marca") if isinstance(r, dict) else (r[0] if r else None)) if r else None
    return (marca or "").strip().upper() == MARCA


def garantir(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS status_transicao_geral (
                     StatusOrigemID INT NOT NULL,
                     StatusDestinoID INT NOT NULL,
                     Usos INT NOT NULL DEFAULT 0,
                     PRIMARY KEY (StatusOrigemID, StatusDestinoID))""")


def transicoes(cur):
    """{origem: [destinos]} do Geral."""
    try:
        cur.execute("SELECT StatusOrigemID, StatusDestinoID FROM status_transicao_geral "
                    "ORDER BY StatusOrigemID, Usos DESC")
    except Exception:
        return {}
    saida = {}
    for r in cur.fetchall():
        o, d = (r["StatusOrigemID"], r["StatusDestinoID"]) if isinstance(r, dict) else (r[0], r[1])
        saida.setdefault(o, []).append(d)
    return saida


def etapas_tela(cur, marcas):
    """status_list e fases do Fluxo Geral. Etapa do SGI fora do workflow do NEOH
    que tenha guia do Geral aparece no fim ("Outras"), para nenhuma sumir."""
    vivas = [{"StatusID": s, "StatusNome": n} for s, n, _o in ETAPAS if s not in ENCERRADAS]
    fim = [{"StatusID": s, "StatusNome": n} for s, n, _o in ETAPAS if s in ENCERRADAS]
    fases = [{"slug": "geral", "nome": "Fluxo Geral", "etapas": vivas}]
    outras = []
    if MARCA in (marcas or []):
        conhecidas = {s for s, _n, _o in ETAPAS} | set(ETAPAS_PARTICULAR) | {45, 46, 47, 48, 49}  # 45-49: Fluxo SUS
        cur.execute("""SELECT a.StatusID, st.StatusNome FROM autorizacao a
                         JOIN solicitacoes s ON s.SolicitacaoID = a.SolicitacaoID
                         JOIN statusautorizacao st ON st.StatusID = a.StatusID
                        WHERE s.Marca = %s GROUP BY a.StatusID, st.StatusNome""", (MARCA,))
        for r in cur.fetchall():
            sid = r["StatusID"] if isinstance(r, dict) else r[0]
            if sid not in conhecidas:
                outras.append({"StatusID": sid, "StatusNome": (r["StatusNome"] if isinstance(r, dict) else r[1])})
    if outras:
        fases.append({"slug": "outras", "nome": "Outras etapas do SGI", "etapas": outras})
    fases.append({"slug": "encerradas", "nome": "Encerradas", "etapas": fim})
    return [e for f in fases for e in f["etapas"]], fases
