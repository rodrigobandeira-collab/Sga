"""Exame cancelado no MV volta para a fila do SGA.

O PROBLEMA
----------
O agendamento vai do SGA para o MV, mas o cancelamento acontece do outro lado:
alguém desmarca pela agenda do MV, por telefone, por remarcação. O SGA não
ficava sabendo — a solicitação seguia em "Solicitação Agendada" para sempre,
com uma vaga que não existe mais. O paciente sumia da fila sem ter exame.

Então a vaga é verificada de volta: se ela não é mais deste paciente, o exame
volta a ser um exame para agendar.

COMO SE SABE
------------
Quando o SGA agenda, ele guarda o CD_IT_AGENDA_CENTRAL na linha (coluna VagaMV).
A checagem é exata: aquela vaga ainda é deste paciente? Se não, foi cancelada ou
entregue a outra pessoa.

Para as linhas antigas, agendadas antes desta coluna existir, a pergunta é mais
larga — o paciente tem ALGUMA vaga daquele exame? — e por isso mais conservadora:
na dúvida, não devolve. Devolver um exame que na verdade está agendado seria
pior do que deixar um cancelado parado: a pessoa apareceria para um horário que
o SGA mandou remarcar.

PARA ONDE VOLTA
---------------
Para a fila de agendar, não para o começo. A autorização, se foi preciso, já foi
dada — fazer o convênio autorizar de novo seria refazer trabalho e atrasar o
paciente. Exame que exige autorização volta para "Autorizada"; o que não exige,
para "Para Agendar". As duas são etapas de onde se agenda.

QUEM APARECE COMO AUTOR
-----------------------
O sistema, não a última pessoa que mexeu. Quem lê o histórico precisa distinguir
o que alguém fez do que aconteceu sozinho — é a mesma regra de
app/utils/retorno_agenda.py, que faz isto para cirurgias.
"""
from app.routes.auditoria import registrar_auditoria

STATUS_AGENDADA = 2
STATUS_AUTORIZADA = 9
STATUS_PARA_AGENDAR = 35

ORIGEM = "SISTEMA"
MODULO = "ExameStatus"
ACAO = "DEVOLUCAO_AUTOMATICA"


# Sentinela para "a vaga não está mais na agenda", que é diferente de "a vaga
# está lá e vazia". None já significa vazia, então não serve para as duas coisas.
AUSENTE = object()


def _mesmo_paciente(do_mv, do_sga):
    """O paciente da vaga é o da solicitação?

    Compara como NÚMERO. O SGA guarda o código do paciente com zeros à esquerda
    ('005566') e o MV devolve sem ('5566'): comparado como texto, todo exame
    corretamente agendado parecia ter mudado de paciente — e seria devolvido
    para a fila, desmarcando na prática quem estava marcado.
    """
    try:
        return int(float(do_mv)) == int(float(do_sga))
    except (TypeError, ValueError):
        # Sem número de um dos lados não há como afirmar que mudou de dono, e na
        # dúvida não se devolve.
        return True


def garantir_colunas(cur):
    """Onde mora a vaga do MV. Idempotente."""
    cur.execute("SHOW COLUMNS FROM solicitacoes_exames LIKE 'VagaMV'")
    if not cur.fetchone():
        cur.execute("ALTER TABLE solicitacoes_exames "
                    "ADD COLUMN VagaMV INT NULL, "
                    "ADD COLUMN VagaMVEm DATETIME NULL")


def registrar_vaga(cur, solicitacao_exame_id, slot_id):
    """Guarda a vaga que acabou de ser reservada para esta solicitação."""
    garantir_colunas(cur)
    cur.execute("""UPDATE solicitacoes_exames
                      SET VagaMV = %s, VagaMVEm = NOW()
                    WHERE SolicitacaoExameID = %s""",
                (int(slot_id), int(solicitacao_exame_id)))


def _vagas_no_mv(slots):
    """{slot: cd_paciente} para as vagas perguntadas. Vaga vazia vem como None."""
    if not slots:
        return {}
    from conexao_mv import fetch_all
    achadas = {}
    slots = list(slots)
    for n in range(0, len(slots), 500):
        bloco = slots[n:n + 500]
        binds = {f"s{i}": int(v) for i, v in enumerate(bloco)}
        lista = ", ".join(f":{k}" for k in binds)
        linhas = fetch_all(f"""
            SELECT CD_IT_AGENDA_CENTRAL, CD_PACIENTE
              FROM DBAMV.IT_AGENDA_CENTRAL
             WHERE CD_IT_AGENDA_CENTRAL IN ({lista})
        """, binds)
        for r in linhas:
            achadas[int(r["CD_IT_AGENDA_CENTRAL"])] = r["CD_PACIENTE"]
    return achadas


def pendentes(cur):
    """Solicitações agendadas cuja vaga no MV não é mais do paciente."""
    garantir_colunas(cur)
    cur.execute("""
        SELECT SolicitacaoExameID, TipoExame, PedidoID, PedidoItemID, PacienteID,
               PacienteNome, NomeExame, CodigoExame, ConvenioCod, VagaMV
          FROM solicitacoes_exames
         WHERE StatusID = %s AND VagaMV IS NOT NULL
    """, (STATUS_AGENDADA,))
    linhas = cur.fetchall()
    if not linhas:
        return []

    no_mv = _vagas_no_mv({r["VagaMV"] for r in linhas})
    soltas = []
    for r in linhas:
        dono = no_mv.get(int(r["VagaMV"]), AUSENTE)
        if dono is AUSENTE:
            # A vaga sumiu da agenda (turno refeito, agenda apagada). Some coisa
            # aconteceu com ela, e o exame não está marcado.
            r["motivo"] = "vaga removida no MV"
        elif dono is None:
            r["motivo"] = "cancelado no MV"
        elif not _mesmo_paciente(dono, r["PacienteID"]):
            r["motivo"] = "vaga passou para outro paciente no MV"
        else:
            continue
        soltas.append(r)
    return soltas


def _destino(cur, linha):
    """Volta para a fila de agendar, respeitando se o exame exige autorização."""
    try:
        cur.execute("""
            SELECT 1 FROM exames_catalogo e
              JOIN exames_catalogo_convenio ec ON ec.ExameCatalogoID = e.ExameCatalogoID
             WHERE e.TipoExame = %s AND e.CodigoExame = %s AND ec.ConvenioCod = %s
               AND e.RequerAutorizacao = 1
             LIMIT 1
        """, (linha["TipoExame"], str(linha["CodigoExame"]), int(linha["ConvenioCod"] or 0)))
        exige = cur.fetchone() is not None
    except Exception:
        exige = False
    return STATUS_AUTORIZADA if exige else STATUS_PARA_AGENDAR


def aplicar(cur, conn=None):
    """Devolve o que foi cancelado no MV. Devolve (quantidade, [descrições]).

    Idempotente: a linha devolvida perde o VagaMV, então não é reexaminada até
    ser agendada de novo.
    """
    linhas = pendentes(cur)
    feitos = []
    for r in linhas:
        destino = _destino(cur, r)
        try:
            cur.execute("""UPDATE solicitacoes_exames
                              SET StatusID = %s, VagaMV = NULL, VagaMVEm = NULL
                            WHERE SolicitacaoExameID = %s AND StatusID = %s""",
                        (destino, r["SolicitacaoExameID"], STATUS_AGENDADA))
            if not cur.rowcount:
                continue
            if conn:
                conn.commit()
        except Exception as e:
            if conn:
                conn.rollback()
            print(f"[RETORNO_EXAME_MV] falhou ao devolver "
                  f"{r['SolicitacaoExameID']}: {e}")
            continue

        descricao = (f"{r['PacienteNome']} · {r['NomeExame']}: {r['motivo']}, "
                     f"devolvido para a etapa {destino}")
        feitos.append(descricao)
        try:
            registrar_auditoria(
                usuario_id=None,
                modulo=MODULO,
                acao=ACAO,
                descricao=(f"Pedido {r['PedidoID']} ({r['TipoExame']}) devolvido "
                           f"para a etapa {destino}: {r['motivo']}"),
                campos={"TipoExame": r["TipoExame"], "PedidoID": r["PedidoID"],
                        "De": STATUS_AGENDADA, "Para": destino,
                        "Motivo": r["motivo"], "Vaga": r["VagaMV"],
                        "Origem": ORIGEM},
            )
        except Exception as e:
            print(f"[RETORNO_EXAME_MV] devolveu mas não auditou: {e}")
    return len(feitos), feitos
