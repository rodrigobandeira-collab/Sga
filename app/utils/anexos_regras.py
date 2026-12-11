"""Quais anexos são obrigatórios para uma solicitação.

Oftalmo (e demais marcas) — um tipo de anexo pode ser obrigatório de duas formas:
  - global: tipos_anexo.Obrigatorio = 1 (vale para todos os convênios);
  - por convênio: uma linha em tipos_anexo_convenio para o convênio da
    solicitação.
Geral (marca MAX DAY HOSPITAL): só vale tipos_anexo.ObrigatorioGeral = 1
(Configurações › Tipos de anexo, coluna "Obrig. Geral"; o NEOH não marca nenhum
documento como obrigatório, então a lista é definida no SGI — ver
scripts/neoh/documentos.py). Em convênio particular a carteirinha não é exigida.
A regra por convênio do Oftalmo não se aplica.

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


def garantir_coluna_geral(cur):
    cur.execute("SHOW COLUMNS FROM tipos_anexo LIKE 'ObrigatorioGeral'")
    if not cur.fetchone():
        cur.execute("ALTER TABLE tipos_anexo ADD COLUMN ObrigatorioGeral TINYINT NOT NULL DEFAULT 0 AFTER Obrigatorio")


def eh_geral(cur, solicitacao_id):
    from app.utils.fluxo_geral import MARCA
    cur.execute("SELECT 1 FROM solicitacoes WHERE SolicitacaoID = %s AND Marca = %s LIMIT 1", (solicitacao_id, MARCA))
    return cur.fetchone() is not None


# Convênios particulares no MV (CONVENIO.TP_CONVENIO = 'P'): PARTICULAR, CORTESIA, CATARATA PARA TODOS,
# OPTY, CEMER, DONARE, REMARCACAO/DESISTENCIA. Neles a carteirinha não é exigida.
CONVENIOS_PARTICULARES = {3, 8, 33, 47, 49, 63, 66}


def _particular(convenio):
    try:
        return int(convenio) in CONVENIOS_PARTICULARES
    except (TypeError, ValueError):
        return False


def obrigatorios_por_area(cur, area, convenio):
    """[{TipoAnexoID, Nome}] obrigatórios para a área ('geral' ou outra) e o convênio."""
    if area == "geral":
        cur.execute("""SELECT TipoAnexoID, Nome FROM tipos_anexo
                        WHERE Ativo = 1 AND ObrigatorioGeral = 1 ORDER BY Ordem, Nome""")
        tipos = cur.fetchall()
        if _particular(convenio):
            tipos = [t for t in tipos if "CARTEIR" not in str(t["Nome"]).upper()]
        return tipos
    cur.execute("""
        SELECT DISTINCT t.TipoAnexoID, t.Nome, t.Ordem
          FROM tipos_anexo t
         WHERE t.Ativo = 1
           AND (t.Obrigatorio = 1
                OR EXISTS (SELECT 1 FROM tipos_anexo_convenio tc
                            WHERE tc.TipoAnexoID = t.TipoAnexoID
                              AND tc.ConvenioCod = %s))
         ORDER BY t.Ordem, t.Nome
    """, (convenio,))
    return [{"TipoAnexoID": r["TipoAnexoID"], "Nome": r["Nome"]} for r in cur.fetchall()]


def tipos_obrigatorios(cur, solicitacao_id):
    """Tipos obrigatórios para esta solicitação: [{TipoAnexoID, Nome}, ...]."""
    convenio = _convenio_da_solicitacao(cur, solicitacao_id)
    return obrigatorios_por_area(cur, "geral" if eh_geral(cur, solicitacao_id) else "oftalmo", convenio)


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


# Convênios em que todo anexo precisa dizer o que é: um tipo, ou "Outro" com o nome do documento.
# No Saúde Recife a automação escolhe pelo tipo o arquivo que vai para o portal; os tipos listados aqui
# aparecem no modal de anexos junto dos obrigatórios do convênio (PEDIDO MÉDICO = 16).
CONVENIOS_EXIGEM_TIPO = {53: ("Saúde Recife", (16,))}


def _regra_tipo(cur, solicitacao_id):
    try:
        return CONVENIOS_EXIGEM_TIPO.get(int(_convenio_da_solicitacao(cur, solicitacao_id)))
    except (TypeError, ValueError):
        return None


def exige_tipo(cur, solicitacao_id):
    """Nome do convênio que exige o tipo em cada anexo desta solicitação, ou None."""
    regra = _regra_tipo(cur, solicitacao_id)
    return regra[0] if regra else None


def tipos_do_modal(cur, solicitacao_id):
    """Obrigatórios do convênio + os que a automação do convênio usa, com o que falta:
    [{TipoAnexoID, Nome, falta}]. Só para mostrar no modal; o gate continua em tipos_faltando."""
    obrig = list(tipos_obrigatorios(cur, solicitacao_id))
    regra = _regra_tipo(cur, solicitacao_id)
    extras = [t for t in (regra[1] if regra else ()) if t not in {o["TipoAnexoID"] for o in obrig}]
    if extras:
        ph = ",".join(["%s"] * len(extras))
        cur.execute(f"SELECT TipoAnexoID, Nome FROM tipos_anexo WHERE TipoAnexoID IN ({ph}) AND Ativo = 1", extras)
        obrig += cur.fetchall()
    if not obrig:
        return []
    ph = ",".join(["%s"] * len(obrig))
    cur.execute(f"""SELECT DISTINCT TipoAnexoID FROM anexossolicitacao
                     WHERE TipoAnexoID IN ({ph}) AND AnexoSolicitacaoID LIKE %s""",
                (*[o["TipoAnexoID"] for o in obrig], f"{solicitacao_id}-%"))
    presentes = {r["TipoAnexoID"] for r in cur.fetchall()}
    return [{"TipoAnexoID": o["TipoAnexoID"], "Nome": o["Nome"], "falta": o["TipoAnexoID"] not in presentes} for o in obrig]
