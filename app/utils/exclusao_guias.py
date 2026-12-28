"""Exclusão de guias e de itens de guia — e a inclusão de volta.

Só o perfil com o módulo ManutencaoGuias (Administrador) usa. Tudo o que sai
é fotografado em `solicitacoes_exclusoes` (Dados, em JSON) antes de apagar:
é dessa foto que a inclusão de volta remonta as linhas, com os mesmos IDs.
Arquivos de anexo NÃO são apagados do disco — a foto guarda só o registro,
e o arquivo continua onde estava para a inclusão reaproveitar.

Itens que vieram do MV voltariam na próxima rodada do sincronizador (o MV
continua devolvendo o item). Por isso todo item excluído também entra em
`solicitacoes_itens_excluidos`, a lista que o sincronizar_mv.py pula; a
inclusão de volta o tira de lá.
"""
import json
from datetime import date, datetime
from decimal import Decimal

TIPO_ITEM = "item"
TIPO_GUIA = "guia"

DDL = [
    """
    CREATE TABLE IF NOT EXISTS solicitacoes_exclusoes (
        ExclusaoID          INT AUTO_INCREMENT PRIMARY KEY,
        Tipo                VARCHAR(10)  NOT NULL,
        SolicitacaoID       VARCHAR(20)  NOT NULL,
        SolicitacaoProcedID VARCHAR(20)  NULL,
        PacienteNome        VARCHAR(255) NULL,
        ProcedimentoNome    VARCHAR(255) NULL,
        Motivo              VARCHAR(255) NULL,
        Dados               LONGTEXT     NOT NULL,
        ExcluidoEm          DATETIME     NOT NULL,
        ExcluidoPor         VARCHAR(100) NULL,
        IncluidoEm          DATETIME     NULL,
        IncluidoPor         VARCHAR(100) NULL,
        INDEX idx_solicitacao (SolicitacaoID),
        INDEX idx_pendente (IncluidoEm)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    # Mesma tabela que o sincronizar_mv.py cria e lê.
    """
    CREATE TABLE IF NOT EXISTS solicitacoes_itens_excluidos (
        SolicitacaoProcedID VARCHAR(20)  NOT NULL PRIMARY KEY,
        SolicitacaoID       VARCHAR(20)  NOT NULL,
        Motivo              VARCHAR(255) NULL,
        ExcluidoEm          DATETIME     NOT NULL,
        ExcluidoPor         VARCHAR(100) NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
]

# O que pendura numa guia, na ordem de APAGAR (filhos antes dos pais). A
# inclusão de volta percorre ao contrário. (tabela, coluna, como achar)
#   "sid"   WHERE coluna = SolicitacaoID
#   "hist"  WHERE coluna IN (StatusHistoricoID da guia)
#   "aut"   WHERE coluna IN (AutorizacaoID da guia)
#   "pend"  WHERE coluna IN (PendenciaID da guia)
#   "anexo" WHERE coluna LIKE 'SolicitacaoID-%'
DEPENDENTES = [
    ("statuscomentario", "StatusHistoricoID", "hist"),
    ("autorizacao", "SolicitacaoID", "sid"),
    ("checklistpendencia", "PendenciaID", "pend"),
    ("autorizacaostatushistorico", "SolicitacaoID", "sid"),
    ("pendenciaautorizacao", "PendenciaSolicitacaoID", "sid"),
    ("pendencias_autorizacao", "SolicitacaoID", "sid"),
    ("agendamentos", "SolicitacaoID", "sid"),
    ("solicitacao_vinculos", "SolicitacaoID", "sid"),
    ("solicitacao_operadora", "SolicitacaoID", "sid"),
    ("solicitacao_requisicao_produto", "SolicitacaoID", "sid"),
    ("solicitacao_requisicao", "SolicitacaoID", "sid"),
    ("lembretes_autorizacao", "SolicitacaoID", "sid"),
    ("agenda_contatos", "SolicitacaoID", "sid"),
    ("regua_disparos", "SolicitacaoID", "sid"),
    # Fluxo Particular do Geral e paciente sem cadastro: sem apagar, a próxima
    # guia com o mesmo número esbarrava na chave (E00045 no Demo).
    ("particular_geral", "SolicitacaoID", "sid"),
    ("particular_link", "SolicitacaoID", "sid"),
    ("paciente_sem_cadastro", "SolicitacaoID", "sid"),
    ("anexossolicitacao", "AnexoSolicitacaoID", "anexo"),
    ("solicitacoes", "SolicitacaoID", "sid"),
]

# Guia com estes vínculos não sai por aqui: são fluxos próprios (quimio,
# orçamento/crédito) que perderiam a referência.
BLOQUEIOS = [
    ("solicitacoes_quimio", "SolicitacaoID", "é uma guia de Quimio ocular"),
    ("aplicacao_ocular", "SolicitacaoID", "tem aplicação de Quimio ocular"),
    ("orcamentos_gerados", "SolicitacaoID", "tem orçamento gerado"),
]


_PRONTAS = False


def garantir(cur):
    """Cria as tabelas uma vez por processo. DDL faz commit implícito no
    MySQL: rodar no meio de uma exclusão gravaria a metade dela."""
    global _PRONTAS
    if _PRONTAS:
        return
    for ddl in DDL:
        cur.execute(ddl)
    _PRONTAS = True


def _d(cur, r):
    return r if isinstance(r, dict) else dict(zip(cur.column_names, r))


def _json(v):
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (bytes, bytearray)):
        return v.decode("utf-8", "replace")
    return v


def _tabela_existe(cur, tabela):
    cur.execute("""SELECT 1 FROM information_schema.TABLES
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s""", (tabela,))
    return bool(cur.fetchall())


def _coluna(cur):
    """Primeira coluna de cada linha, com cursor de dict ou de tupla."""
    return [list(r.values())[0] if isinstance(r, dict) else r[0] for r in cur.fetchall()]


def _linhas(cur, tabela, coluna, valores, like=False):
    if not valores:
        return []
    if like:
        cur.execute(f"SELECT * FROM `{tabela}` WHERE `{coluna}` LIKE %s", (valores[0],))
    else:
        marcas = ", ".join(["%s"] * len(valores))
        cur.execute(f"SELECT * FROM `{tabela}` WHERE `{coluna}` IN ({marcas})", list(valores))
    return [{k: _json(v) for k, v in _d(cur, r).items()} for r in cur.fetchall()]


# ------------------------------------------------------------------ consulta

def guia(cur, solicitacao_id):
    """Itens da guia + o que pendura nela, para a tela mostrar antes de excluir."""
    cur.execute("""SELECT * FROM solicitacoes WHERE SolicitacaoID = %s
                    ORDER BY SolicitacaoProcedID""", (solicitacao_id,))
    itens = [_d(cur, r) for r in cur.fetchall()]
    if not itens:
        return None
    cur.execute("""SELECT h.StatusID, s.StatusNome FROM autorizacaostatushistorico h
                     LEFT JOIN statusautorizacao s ON s.StatusID = h.StatusID
                    WHERE h.SolicitacaoID = %s
                    ORDER BY h.Posicao DESC, h.StatusHistoricoID DESC LIMIT 1""", (solicitacao_id,))
    etapa = cur.fetchone()
    etapa = _d(cur, etapa) if etapa else {}
    contagem = {}
    for sql, arg, rotulo in (
            ("SELECT COUNT(*) FROM agendamentos WHERE SolicitacaoID = %s", solicitacao_id, "agendamento(s)"),
            ("SELECT COUNT(*) FROM autorizacaostatushistorico WHERE SolicitacaoID = %s", solicitacao_id,
             "registro(s) de etapa"),
            ("SELECT COUNT(*) FROM anexossolicitacao WHERE AnexoSolicitacaoID LIKE %s",
             solicitacao_id + "-%", "anexo(s)")):
        cur.execute(sql, (arg,))
        contagem[rotulo] = _coluna(cur)[0]
    return {"id": solicitacao_id, "itens": itens, "etapa": etapa.get("StatusNome") or "",
            "contagem": contagem, "bloqueio": bloqueio(cur, solicitacao_id)}


def bloqueio(cur, solicitacao_id):
    """Motivo para a guia inteira não poder ser excluída, ou None."""
    for tabela, coluna, motivo in BLOQUEIOS:
        if not _tabela_existe(cur, tabela):
            continue
        cur.execute(f"SELECT 1 FROM `{tabela}` WHERE `{coluna}` = %s LIMIT 1", (solicitacao_id,))
        if cur.fetchall():
            return f"A guia {solicitacao_id} {motivo}."
    return None


def exclusoes(cur, pendentes=True, limite=200):
    garantir(cur)
    cur.execute(f"""SELECT ExclusaoID, Tipo, SolicitacaoID, SolicitacaoProcedID, PacienteNome,
                           ProcedimentoNome, Motivo, ExcluidoEm, ExcluidoPor, IncluidoEm, IncluidoPor
                      FROM solicitacoes_exclusoes
                     WHERE IncluidoEm IS {'NULL' if pendentes else 'NOT NULL'}
                     ORDER BY ExclusaoID DESC LIMIT %s""", (limite,))
    return [_d(cur, r) for r in cur.fetchall()]


# ------------------------------------------------------------------ exclusão

def _registrar(cur, tipo, solicitacao_id, proced_id, itens, dados, motivo, usuario):
    cur.execute("""INSERT INTO solicitacoes_exclusoes
                      (Tipo, SolicitacaoID, SolicitacaoProcedID, PacienteNome, ProcedimentoNome,
                       Motivo, Dados, ExcluidoEm, ExcluidoPor)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, NOW(), %s)""",
                (tipo, solicitacao_id, proced_id,
                 (itens[0].get("PacienteNome") or "")[:255] if itens else None,
                 " + ".join(sorted({i.get("ProcedimentoNome") or "" for i in itens}))[:255] or None,
                 (motivo or "")[:255] or None, json.dumps(dados, ensure_ascii=False),
                 (usuario or "")[:100] or None))
    for i in itens:
        cur.execute("""INSERT INTO solicitacoes_itens_excluidos
                          (SolicitacaoProcedID, SolicitacaoID, Motivo, ExcluidoEm, ExcluidoPor)
                       VALUES (%s, %s, %s, NOW(), %s)
                       ON DUPLICATE KEY UPDATE SolicitacaoID = VALUES(SolicitacaoID),
                           Motivo = VALUES(Motivo), ExcluidoEm = NOW(), ExcluidoPor = VALUES(ExcluidoPor)""",
                    (i["SolicitacaoProcedID"], solicitacao_id, (motivo or "")[:255] or None,
                     (usuario or "")[:100] or None))


def excluir_item(cur, solicitacao_id, proced_id, motivo, usuario):
    """Tira um item da guia. (ok, mensagem). Não commita."""
    garantir(cur)
    cur.execute("SELECT * FROM solicitacoes WHERE SolicitacaoID = %s", (solicitacao_id,))
    itens = [_d(cur, r) for r in cur.fetchall()]
    item = next((i for i in itens if i["SolicitacaoProcedID"] == proced_id), None)
    if not item:
        return False, f"O item {proced_id} não está na guia {solicitacao_id}."
    if len(itens) < 2:
        return False, ("É o único item da guia — para tirá-lo, exclua a guia inteira.")
    foto = {"solicitacoes": [{k: _json(v) for k, v in item.items()}]}
    _registrar(cur, TIPO_ITEM, solicitacao_id, proced_id, [item], foto, motivo, usuario)
    # A FK de agendamentos aponta para SolicitacaoID, que se repete em cada item:
    # o InnoDB recusa apagar qualquer item de guia agendada. Outro item da mesma
    # guia fica, então a referência continua válida.
    cur.execute("SET FOREIGN_KEY_CHECKS = 0")
    try:
        cur.execute("DELETE FROM solicitacoes WHERE SolicitacaoID = %s AND SolicitacaoProcedID = %s",
                    (solicitacao_id, proced_id))
    finally:
        cur.execute("SET FOREIGN_KEY_CHECKS = 1")
    return True, (f"Item {proced_id} ({item.get('ProcedimentoNome') or ''}) "
                  f"excluído da guia {solicitacao_id}.")


def excluir_guia(cur, solicitacao_id, motivo, usuario):
    """Apaga a guia e tudo o que pendura nela. (ok, mensagem). Não commita."""
    garantir(cur)
    impede = bloqueio(cur, solicitacao_id)
    if impede:
        return False, impede + " Não dá para excluir por aqui."
    cur.execute("SELECT * FROM solicitacoes WHERE SolicitacaoID = %s", (solicitacao_id,))
    itens = [_d(cur, r) for r in cur.fetchall()]
    if not itens:
        return False, f"Guia {solicitacao_id} não encontrada."

    cur.execute("SELECT StatusHistoricoID FROM autorizacaostatushistorico WHERE SolicitacaoID = %s",
                (solicitacao_id,))
    hist = _coluna(cur)
    pend = []
    if _tabela_existe(cur, "pendenciaautorizacao"):
        cur.execute("SELECT PendenciaID FROM pendenciaautorizacao WHERE PendenciaSolicitacaoID = %s",
                    (solicitacao_id,))
        pend = _coluna(cur)
    cur.execute("SELECT AutorizacaoID FROM autorizacao WHERE SolicitacaoID = %s", (solicitacao_id,))
    aut = _coluna(cur)
    if aut and _tabela_existe(cur, "tratamentoautorizacoes"):
        marcas = ", ".join(["%s"] * len(aut))
        cur.execute(f"SELECT 1 FROM tratamentoautorizacoes WHERE AutorizacaoID IN ({marcas}) LIMIT 1", aut)
        if cur.fetchall():
            return False, f"A guia {solicitacao_id} tem tratamento vinculado à autorização."

    chaves = {"sid": [solicitacao_id], "hist": hist, "aut": aut, "pend": pend,
              "anexo": [solicitacao_id + "-%"]}
    foto = {}
    for tabela, coluna, como in DEPENDENTES:
        if not _tabela_existe(cur, tabela):
            continue
        foto[tabela] = _linhas(cur, tabela, coluna, chaves[como], like=(como == "anexo"))
    _registrar(cur, TIPO_GUIA, solicitacao_id, None, itens, foto, motivo, usuario)
    for tabela, coluna, como in DEPENDENTES:
        if not foto.get(tabela):
            continue
        valores = chaves[como]
        if como == "anexo":
            cur.execute(f"DELETE FROM `{tabela}` WHERE `{coluna}` LIKE %s", (valores[0],))
        else:
            marcas = ", ".join(["%s"] * len(valores))
            cur.execute(f"DELETE FROM `{tabela}` WHERE `{coluna}` IN ({marcas})", list(valores))
    return True, (f"Guia {solicitacao_id} excluída ({len(itens)} item(ns)). "
                  "Pode ser incluída de volta pela lista de excluídos.")


# ------------------------------------------------------------------ inclusão

def _inserir(cur, tabela, linha):
    cur.execute("""SELECT COLUMN_NAME FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s""", (tabela,))
    existentes = set(_coluna(cur))
    cols = [c for c in linha if c in existentes]
    if not cols:
        return
    nomes = ", ".join(f"`{c}`" for c in cols)
    marcas = ", ".join(["%s"] * len(cols))
    cur.execute(f"INSERT INTO `{tabela}` ({nomes}) VALUES ({marcas})", [linha[c] for c in cols])


def incluir(cur, exclusao_id, usuario):
    """Põe de volta o que a exclusão tirou, com os mesmos IDs. (ok, mensagem). Não commita."""
    garantir(cur)
    cur.execute("SELECT * FROM solicitacoes_exclusoes WHERE ExclusaoID = %s", (int(exclusao_id),))
    reg = cur.fetchone()
    if not reg:
        return False, "Exclusão não encontrada."
    reg = _d(cur, reg)
    if reg["IncluidoEm"]:
        return False, "Este registro já foi incluído de volta."
    foto = json.loads(reg["Dados"])
    sid = reg["SolicitacaoID"]
    itens = foto.get("solicitacoes") or []

    for i in itens:
        cur.execute("SELECT SolicitacaoID FROM solicitacoes WHERE SolicitacaoProcedID = %s",
                    (i["SolicitacaoProcedID"],))
        if cur.fetchall():
            return False, f"O item {i['SolicitacaoProcedID']} já existe de novo no sistema."
    if reg["Tipo"] == TIPO_GUIA:
        cur.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (sid,))
        if cur.fetchall():
            return False, f"Já existe uma guia {sid} no sistema; não dá para incluir por cima."
        for tabela, _, _ in reversed(DEPENDENTES):
            for linha in foto.get(tabela) or []:
                _inserir(cur, tabela, linha)
    else:
        for linha in itens:
            _inserir(cur, "solicitacoes", linha)
        # Guia que nem existe mais no fluxo: abre na etapa inicial.
        cur.execute("SELECT 1 FROM autorizacaostatushistorico WHERE SolicitacaoID = %s LIMIT 1", (sid,))
        if not cur.fetchall():
            cur.execute("""INSERT INTO autorizacaostatushistorico
                              (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                           VALUES (%s, 1, 'Item incluído de volta', NOW(), 1)""", (sid,))

    for i in itens:
        cur.execute("DELETE FROM solicitacoes_itens_excluidos WHERE SolicitacaoProcedID = %s",
                    (i["SolicitacaoProcedID"],))
    cur.execute("""UPDATE solicitacoes_exclusoes SET IncluidoEm = NOW(), IncluidoPor = %s
                    WHERE ExclusaoID = %s""", ((usuario or "")[:100] or None, reg["ExclusaoID"]))
    if reg["Tipo"] == TIPO_GUIA:
        return True, f"Guia {sid} incluída de volta com o histórico, anexos e agendamentos."
    return True, f"Item {reg['SolicitacaoProcedID']} incluído de volta na guia {sid}."
