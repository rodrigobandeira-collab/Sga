"""Quais anexos são obrigatórios para uma solicitação.

Um tipo de anexo pode ser obrigatório de duas formas:
  - global: tipos_anexo.Obrigatorio = 1 (vale para todos os convênios);
  - por convênio: uma linha em tipos_anexo_convenio para o convênio da
    solicitação.

O gate Documentação → Pré-autorização usa `tipos_faltando`; o modal de anexos
usa `tipos_obrigatorios` para já mostrar os campos a preencher.

Recebe um cursor já aberto (dictionary=True) para rodar dentro da transação de
quem chamou.
"""


def _convenio_da_solicitacao(cur, solicitacao_id):
    cur.execute("""SELECT ConvenioCod FROM solicitacoes
                    WHERE SolicitacaoID = %s AND ConvenioCod IS NOT NULL LIMIT 1""",
                (solicitacao_id,))
    r = cur.fetchone()
    return r["ConvenioCod"] if r else None


def tipos_obrigatorios(cur, solicitacao_id):
    """Tipos obrigatórios para esta solicitação: [{TipoAnexoID, Nome}, ...]."""
    convenio = _convenio_da_solicitacao(cur, solicitacao_id)
    cur.execute("""
        SELECT DISTINCT t.TipoAnexoID, t.Nome
          FROM tipos_anexo t
         WHERE t.Ativo = 1
           AND (t.Obrigatorio = 1
                OR EXISTS (SELECT 1 FROM tipos_anexo_convenio tc
                            WHERE tc.TipoAnexoID = t.TipoAnexoID
                              AND tc.ConvenioCod = %s))
         ORDER BY t.Ordem, t.Nome
    """, (convenio,))
    return cur.fetchall()


def tipos_faltando(cur, solicitacao_id):
    """Dos obrigatórios, os que ainda não têm anexo nesta solicitação."""
    obrig = tipos_obrigatorios(cur, solicitacao_id)
    if not obrig:
        return []
    ids = [t["TipoAnexoID"] for t in obrig]
    placeholders = ",".join(["%s"] * len(ids))
    cur.execute(f"""
        SELECT DISTINCT TipoAnexoID FROM anexossolicitacao
         WHERE TipoAnexoID IN ({placeholders})
           AND AnexoSolicitacaoID LIKE %s
    """, (*ids, f"{solicitacao_id}-%"))
    presentes = {r["TipoAnexoID"] for r in cur.fetchall()}
    return [t for t in obrig if t["TipoAnexoID"] not in presentes]
