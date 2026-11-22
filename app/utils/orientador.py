"""Orientador responsável pela solicitação.

O orientador da Central de Orientação Cirúrgica só aparecia no AGENDAMENTO
(agendamentos.OrientadorID) — antes de marcar a consulta, e depois dela, a
solicitação não dizia de quem era. O vínculo mora em `solicitacao_vinculos`
(Tipo = 'orientador'), tabela que já existia no banco sem ninguém usar.

A chave única da tabela é (SolicitacaoID, Tipo, Ativo): só cabe UM vínculo
inativo por solicitação. Por isso a troca apaga o inativo anterior antes de
desativar o atual — a trilha completa fica na auditoria.
"""


def listar(cur):
    """Orientadores ativos, por nome."""
    cur.execute("""SELECT OrientadorID, OrientadorNome FROM orientadores
                    WHERE Ativo = 1 ORDER BY OrientadorNome""")
    return [_dict(cur, r) for r in cur.fetchall()]


def da_solicitacao(cur, solicitacao_ids):
    """{SolicitacaoID: {"OrientadorID", "OrientadorNome"}} dos vínculos ativos."""
    ids = [s for s in (solicitacao_ids or []) if s]
    if not ids:
        return {}
    marcas = ", ".join(["%s"] * len(ids))
    cur.execute(f"""SELECT v.SolicitacaoID, v.OrientadorID, o.OrientadorNome
                      FROM solicitacao_vinculos v
                      JOIN orientadores o ON o.OrientadorID = v.OrientadorID
                     WHERE v.Tipo = 'orientador' AND v.Ativo = 1
                       AND v.SolicitacaoID IN ({marcas})""", ids)
    saida = {}
    for r in cur.fetchall():
        r = _dict(cur, r)
        saida[r["SolicitacaoID"]] = {"OrientadorID": r["OrientadorID"],
                                     "OrientadorNome": r["OrientadorNome"]}
    return saida


def vincular(cur, solicitacao_id, orientador_id):
    """Define (ou tira, com None) o orientador. Devolve (antes, depois) — nomes.

    Não faz commit: quem chama decide junto com o resto da gravação.
    """
    atual = da_solicitacao(cur, [solicitacao_id]).get(solicitacao_id)
    antes = atual["OrientadorNome"] if atual else None
    novo = int(orientador_id) if str(orientador_id or "").isdigit() else None
    if (atual or {}).get("OrientadorID") == novo:
        return antes, antes

    depois = None
    if novo is not None:
        cur.execute("SELECT OrientadorNome FROM orientadores WHERE OrientadorID = %s AND Ativo = 1",
                    (novo,))
        r = cur.fetchone()
        if not r:
            raise ValueError("Orientador não encontrado ou inativo.")
        depois = _dict(cur, r)["OrientadorNome"]

    if atual:
        cur.execute("""DELETE FROM solicitacao_vinculos
                        WHERE SolicitacaoID = %s AND Tipo = 'orientador' AND Ativo = 0""",
                    (solicitacao_id,))
        cur.execute("""UPDATE solicitacao_vinculos SET Ativo = 0, DataHoraFim = NOW()
                        WHERE SolicitacaoID = %s AND Tipo = 'orientador' AND Ativo = 1""",
                    (solicitacao_id,))
    if novo is not None:
        cur.execute("""INSERT INTO solicitacao_vinculos (SolicitacaoID, Tipo, OrientadorID, Ativo)
                       VALUES (%s, 'orientador', %s, 1)""", (solicitacao_id, novo))
    return antes, depois


def vincular_se_vazio(cur, solicitacao_id, orientador_id):
    """Vincula só quando a solicitação ainda não tem orientador (ex.: ao agendar)."""
    if not solicitacao_id or not orientador_id:
        return False
    if da_solicitacao(cur, [solicitacao_id]):
        return False
    vincular(cur, solicitacao_id, orientador_id)
    return True


def _dict(cur, r):
    return r if isinstance(r, dict) else dict(zip(cur.column_names, r))
