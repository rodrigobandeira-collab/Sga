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
    # Geral (MAX DAY HOSPITAL) não tem orientador responsável (Fluxo Geral, como no NEOH).
    cur.execute("SELECT Marca FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (solicitacao_id,))
    r = cur.fetchone()
    if r and (_dict(cur, r).get("Marca") or "").strip().upper() == "MAX DAY HOSPITAL":
        return False
    vincular(cur, solicitacao_id, orientador_id)
    return True


def _dict(cur, r):
    return r if isinstance(r, dict) else dict(zip(cur.column_names, r))


# ---------------------------------------------------------------- automático
# Guia sem orientador responsável ganha um pelo HISTÓRICO, na ordem:
#   1. o orientador do agendamento (agendamentos.OrientadorID);
#   2. o orientador que mais mexeu na guia: ações registradas na auditoria e
#      comentários nas etapas, de usuários ligados a um orientador
#      (Configurações › Usuários › Representa no sistema › Orientador). Empate:
#      quem mexeu primeiro.
# Em 30/11/2026 eram 191 guias sem orientador; 178 se resolvem assim.

def sugerir(cur, solicitacao_ids):
    """{SolicitacaoID: OrientadorID} pelo histórico, só para guias sem vínculo ativo."""
    ids = [s for s in (solicitacao_ids or []) if s]
    if not ids:
        return {}
    ph = ", ".join(["%s"] * len(ids))
    cur.execute(f"""SELECT SolicitacaoID FROM solicitacao_vinculos
                     WHERE Tipo = 'orientador' AND Ativo = 1 AND SolicitacaoID IN ({ph})""", ids)
    ja = {_dict(cur, r)["SolicitacaoID"] for r in cur.fetchall()}
    ids = [s for s in ids if s not in ja]
    if not ids:
        return {}
    ph = ", ".join(["%s"] * len(ids))
    cur.execute(f"""SELECT a.SolicitacaoID, a.OrientadorID
                      FROM agendamentos a JOIN orientadores o ON o.OrientadorID = a.OrientadorID AND o.Ativo = 1
                     WHERE a.OrientadorID IS NOT NULL AND a.SolicitacaoID IN ({ph})
                     ORDER BY a.AgendamentoID""", ids)
    saida = {}
    for r in cur.fetchall():
        r = _dict(cur, r)
        saida.setdefault(r["SolicitacaoID"], r["OrientadorID"])
    resto = [s for s in ids if s not in saida]
    if not resto:
        return saida
    ph = ", ".join(["%s"] * len(resto))
    cur.execute(f"""
        SELECT x.SolicitacaoID, x.OrientadorID, COUNT(*) AS n, MIN(x.Quando) AS primeiro FROM (
            SELECT a.SolicitacaoID, u.OrientadorID, a.DataHora AS Quando
              FROM auditoria a JOIN usuarios u ON u.UsuarioID = a.UsuarioID
             WHERE u.OrientadorID IS NOT NULL AND a.SolicitacaoID IN ({ph})
            UNION ALL
            SELECT h.SolicitacaoID, u.OrientadorID, sc.DataRegistro
              FROM statuscomentario sc
              JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = sc.StatusHistoricoID
              JOIN usuarios u ON u.UsuarioID = sc.UsuarioID
             WHERE u.OrientadorID IS NOT NULL AND h.SolicitacaoID IN ({ph})
        ) x JOIN orientadores o ON o.OrientadorID = x.OrientadorID AND o.Ativo = 1
        GROUP BY x.SolicitacaoID, x.OrientadorID""", resto + resto)
    melhor = {}
    for r in cur.fetchall():
        r = _dict(cur, r)
        chave = (-r["n"], r["primeiro"])
        if r["SolicitacaoID"] not in melhor or chave < melhor[r["SolicitacaoID"]][0]:
            melhor[r["SolicitacaoID"]] = (chave, r["OrientadorID"])
    saida.update({sid: v[1] for sid, v in melhor.items()})
    return saida


def atribuir_pelo_historico(cur, solicitacao_ids=None):
    """Vincula o orientador sugerido às guias sem vínculo. Sem ids: todas as guias.
    Não faz commit. Devolve {SolicitacaoID: OrientadorID} do que foi vinculado."""
    if solicitacao_ids is None:
        cur.execute("""SELECT DISTINCT s.SolicitacaoID FROM solicitacoes s
                        WHERE NOT EXISTS (SELECT 1 FROM solicitacao_vinculos v
                                           WHERE v.SolicitacaoID = s.SolicitacaoID
                                             AND v.Tipo = 'orientador' AND v.Ativo = 1)""")
        solicitacao_ids = [_dict(cur, r)["SolicitacaoID"] for r in cur.fetchall()]
    sugeridos = sugerir(cur, solicitacao_ids)
    feitos = {}
    for sid, oid in sugeridos.items():
        try:
            if vincular_se_vazio(cur, sid, oid):
                feitos[sid] = oid
        except Exception as e:
            print(f"[ORIENTADOR] {sid}: {e}")
    return feitos


def ao_agir(usuario_id, solicitacao_id):
    """Chamada a cada ação registrada na auditoria: se quem agiu representa um
    orientador e a guia ainda não tem orientador, ele passa a ser o responsável.
    Melhor esforço: nunca derruba a ação de quem chamou.

    Roda numa thread, DEPOIS da ação: a auditoria é gravada no meio da
    transação de quem chamou (o agendamento, por exemplo, já inseriu o vínculo
    do orientador e ainda não deu commit). Feito ali, numa conexão separada,
    o INSERT esperava o lock da própria requisição — 50 s de
    innodb_lock_wait_timeout e a tela de agendar parada (dez/2026)."""
    if not usuario_id or not solicitacao_id:
        return
    import threading
    t = threading.Timer(3.0, _ao_agir_agora, args=(usuario_id, solicitacao_id))
    t.daemon = True
    t.start()


def _ao_agir_agora(usuario_id, solicitacao_id):
    try:
        from app.utils.database import get_mysql_connection
        conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
        try:
            # Se ainda houver lock (transação longa de outra tela), desiste rápido.
            cur.execute("SET SESSION innodb_lock_wait_timeout = 3")
            cur.execute("""SELECT u.OrientadorID FROM usuarios u
                             JOIN orientadores o ON o.OrientadorID = u.OrientadorID AND o.Ativo = 1
                            WHERE u.UsuarioID = %s""", (usuario_id,))
            r = cur.fetchone()
            if not r or not r.get("OrientadorID"):
                return
            cur.execute("SELECT 1 AS x FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (solicitacao_id,))
            if not cur.fetchone():
                return  # pedido de exame e afins: o vínculo é de solicitação de cirurgia
            if vincular_se_vazio(cur, str(solicitacao_id), r["OrientadorID"]):
                conn.commit()
        finally:
            try:
                conn.rollback()
                cur.execute("SET SESSION innodb_lock_wait_timeout = DEFAULT")  # a conexão volta ao pool
            except Exception:
                pass
            cur.close(); conn.close()
    except Exception as e:
        print(f"[ORIENTADOR] automático não aplicado ({solicitacao_id}): {e}")
