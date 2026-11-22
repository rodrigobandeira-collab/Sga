"""Desfecho do atendimento da agenda: move a solicitação de etapa.

Três situações, todas vindas da operação:

  FALTA       o paciente não compareceu ao atendimento marcado;
  SEM BAIXA   o atendimento continua "Agendado" depois do prazo configurado —
              ninguém confirmou, realizou nem cancelou;
  CONCLUÍDO   o atendimento foi realizado — a solicitação segue para
              Documentação, que é onde os papéis são reunidos.

As duas primeiras DEVOLVEM para a fila de entrada; a terceira EMPURRA o
processo adiante. O mecanismo é o mesmo, e por isso mora aqui: encontrar o
agendamento, mover a etapa, registrar na auditoria e carimbar para não repetir.

Nos dois casos a pessoa desaparecia sem ter sido tratada: a tela de
Solicitações esconde tudo que já tem agendamento e a Agenda mostra um dia de
cada vez. Passada a data, o card não estava em lugar nenhum que alguém abrisse.

A devolução GRAVA. Ela move a solicitação para a etapa configurada em
Configurações › Tempos e alertas (padrão 18, "Faltou" — a etapa que a fila de
entrada já reconhecia como "voltou para ser tratado") e registra a mudança na
auditoria como ação automática: sem usuário, com Origem = SISTEMA.

Acontece UMA VEZ por agendamento. O carimbo fica em agendamentos.DevolvidoEm,
e sem ele o processo desfaria o trabalho da equipe: o agendamento não muda
quando alguém trata a solicitação, então na leitura seguinte a condição ainda
casaria e o card seria jogado de volta para "Faltou" — para sempre.
"""
from app.utils import tempos


def horas_sem_baixa(cur=None):
    """Tolerância, em horas, para um agendamento sem baixa.

    Vem de Configurações › Tempos e alertas (tabela configuracoes_tempo). As
    48h são só o ponto de partida: o número saiu de uma conversa, não de uma
    regra escrita, e é a operação que sabe se está curto ou longo.
    """
    return tempos.retorno_horas(cur)


# Status de agendamento que significam "já resolvido": não devolvem nada para a
# fila. Qualquer outro, passado o prazo, é agendamento sem baixa. A lista é
# permissiva de propósito — um status novo escrito à mão no banco deve cair em
# "sem baixa" e aparecer para alguém, não sumir em silêncio.
RESOLVIDOS = ("Realizado", "Concluído", "Concluido", "Cirurgia Realizada",
              "Confirmado", "Em atendimento", "Cirurgia Confirmada",
              "Cancelado", "Reagendado")

FALTOU = "Não compareceu"

# Status de agendamento que significam "foi realizado". O atendimento aconteceu,
# então a solicitação avança em vez de voltar.
REALIZADOS = ("Realizado", "Concluído", "Concluido", "Cirurgia Realizada")

MOTIVOS = {
    "falta": "Não compareceu",
    "sem_baixa": "Agendamento sem baixa",
    "concluido": "Atendimento realizado",
}


def etapas_destino(cur=None):
    """StatusIDs para onde a devolução manda. É o que traz o card de volta.

    A fila de entrada esconde quem já tem agendamento; a exceção que faz o
    devolvido reaparecer é justamente estar numa destas etapas. Antes isso era
    um `h.StatusID = 18` escrito à mão no meio da consulta — que deixava de
    valer no instante em que alguém configurasse outro destino.
    """
    dest = tempos.destinos(cur)
    # Só falta e sem baixa: o "concluído" empurra para Documentação, que é uma
    # etapa do caminho normal — ela não deve reabrir a fila de entrada.
    return sorted({dest["falta"], dest["sem_baixa"]})


def carregar(cur, ids):
    """{SolicitacaoID: {motivo, motivo_label, data, dias}} das já devolvidas.

    Alimenta a marca vermelha do card. Só lê o carimbo: quem decide quem volta
    para a fila é a ETAPA gravada, não esta consulta.

    Uma consulta para a lista inteira — uma pergunta por card é a mesma
    armadilha que já custou caro nas outras telas.
    """
    ids = [i for i in (ids or []) if i]
    if not ids:
        return {}
    try:
        garantir_colunas(cur)
    except Exception as e:
        print(f"[RETORNO] colunas: {e}")
        return {}
    ph = ", ".join(["%s"] * len(ids))
    cur.execute(f"""
        SELECT ra.SolicitacaoID, ra.DataAgendamento, ra.DevolvidoEm,
               ra.DevolvidoMotivo,
               TIMESTAMPDIFF(HOUR, ra.DataAgendamento, NOW()) AS horas
          FROM agendamentos ra
         WHERE ra.SolicitacaoID IN ({ph})
           AND ra.DevolvidoEm IS NOT NULL
         ORDER BY ra.DevolvidoEm
    """, list(ids))

    fora = {}
    for r in cur.fetchall():
        motivo = r.get("DevolvidoMotivo") or "sem_baixa"
        horas = r.get("horas") or 0
        # ORDER BY DevolvidoEm: sobrando mais de uma, fica a última — é ela que
        # descreve a situação atual da pessoa.
        fora[r["SolicitacaoID"]] = {
            "motivo": motivo,
            "motivo_label": MOTIVOS.get(motivo, "Devolvido pela agenda"),
            "data": r.get("DataAgendamento"),
            "devolvido_em": r.get("DevolvidoEm"),
            "dias": int(horas // 24),
            "horas": int(horas),
        }
    return fora


def rotulo(info):
    """Texto do chip vermelho do card."""
    if not info:
        return ""
    quando = info.get("data")
    quando = quando.strftime("%d/%m") if hasattr(quando, "strftime") else ""
    if info["motivo"] == "falta":
        return f"Não compareceu em {quando}" if quando else "Não compareceu"
    dias = info.get("dias") or 0
    if dias >= 1:
        return f"Agendado em {quando} · {dias} dia(s) sem baixa"
    return f"Agendado em {quando} · sem baixa"


# ======================================================================
# Gravação
# ======================================================================
# Origem das linhas de auditoria criadas aqui. Separada de "SGC" de propósito:
# quem lê o histórico precisa distinguir o que uma pessoa fez do que o sistema
# fez sozinho, e UsuarioID nulo por si só é ambíguo demais.
ORIGEM = "SISTEMA"
MODULO = "Agenda"
# Ações diferentes porque são fatos diferentes: uma devolve para a fila, a
# outra empurra o processo adiante. Com um nome só, filtrar a auditoria por
# "o que o sistema desfez" traria junto tudo o que ele encaminhou.
ACAO = "DEVOLUCAO_AUTOMATICA"
ACAO_ENCAMINHOU = "ENCAMINHAMENTO_AUTOMATICO"


def garantir_colunas(cur):
    """Carimbo da devolução na própria linha do agendamento. Idempotente.

    Fica no agendamento, e não numa tabela à parte, porque é atributo DELE: o
    agendamento é que não teve desfecho. E porque assim a checagem de "já
    devolvi este?" acontece na mesma consulta que encontra os pendentes.
    """
    cur.execute("SHOW COLUMNS FROM agendamentos LIKE 'DevolvidoEm'")
    if not cur.fetchone():
        cur.execute("ALTER TABLE agendamentos "
                    "ADD COLUMN DevolvidoEm DATETIME NULL, "
                    "ADD COLUMN DevolvidoMotivo VARCHAR(20) NULL")


def pendentes(cur):
    """Agendamentos que precisam ser devolvidos e ainda não foram."""
    garantir_colunas(cur)
    ph_resolvidos = ", ".join(["%s"] * len(RESOLVIDOS))
    ph_realizados = ", ".join(["%s"] * len(REALIZADOS))
    cur.execute(f"""
        SELECT ra.AgendamentoID, ra.SolicitacaoID, ra.DataAgendamento,
               ra.StatusAgendamento,
               TIMESTAMPDIFF(HOUR, ra.DataAgendamento, NOW()) AS horas
          FROM agendamentos ra
         WHERE ra.DevolvidoEm IS NULL
           AND ra.NovoAgendamentoID IS NULL
           AND (
                ra.StatusAgendamento = %s
                OR ra.StatusAgendamento IN ({ph_realizados})
                OR (COALESCE(ra.StatusAgendamento, '') NOT IN ({ph_resolvidos})
                    AND ra.DataAgendamento < NOW() - INTERVAL %s HOUR)
           )
         ORDER BY ra.DataAgendamento
    """, [FALTOU] + list(REALIZADOS) + list(RESOLVIDOS) + [horas_sem_baixa(cur)])
    linhas = []
    for r in cur.fetchall():
        st = (r.get("StatusAgendamento") or "")
        if st == FALTOU:
            r["motivo"] = "falta"
        elif st in REALIZADOS:
            r["motivo"] = "concluido"
        else:
            r["motivo"] = "sem_baixa"
        linhas.append(r)
    return linhas


def _mover(cur, solicitacao_id, status_id, comentario):
    """Grava a etapa no histórico e no estado atual da solicitação.

    Escreve nas duas tabelas porque é o que as telas leem: o histórico alimenta
    a linha do tempo e a tabela `autorizacao` é o estado que a lista consulta.
    Gravar só numa deixa a solicitação com uma etapa no histórico e outra na
    tela — que foi o sintoma de bugs antigos neste fluxo.
    """
    cur.execute("""SELECT COALESCE(MAX(Posicao), 0) + 1 AS p
                     FROM autorizacaostatushistorico WHERE SolicitacaoID = %s""",
                (solicitacao_id,))
    linha = cur.fetchone()
    posicao = (linha["p"] if isinstance(linha, dict) else linha[0]) or 1

    cur.execute("""
        INSERT INTO autorizacaostatushistorico
               (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
        VALUES (%s, %s, %s, NOW(), %s)
    """, (solicitacao_id, status_id, comentario, posicao))
    historico_id = cur.lastrowid

    cur.execute("SELECT 1 FROM autorizacao WHERE SolicitacaoID = %s LIMIT 1",
                (solicitacao_id,))
    existe = cur.fetchone()
    if existe:
        cur.execute("""UPDATE autorizacao
                          SET StatusHistoricoID=%s, StatusID=%s,
                              DataRegistro=NOW(), Comentario=%s
                        WHERE SolicitacaoID=%s""",
                    (historico_id, status_id, comentario, solicitacao_id))
    else:
        cur.execute("""INSERT INTO autorizacao
                          (SolicitacaoID, StatusHistoricoID, StatusID,
                           DataRegistro, Comentario)
                       VALUES (%s, %s, %s, NOW(), %s)""",
                    (solicitacao_id, historico_id, status_id, comentario))
    return historico_id


def aplicar(cur, conn=None):
    """Devolve o que estiver pendente. Devolve (quantidade, [descrições]).

    Idempotente: roda a cada abertura da fila de entrada e não faz nada quando
    não há pendente — o custo é uma consulta numa tabela pequena.

    Erro num agendamento não derruba os outros nem a tela: a fila de entrada
    tem de abrir mesmo que uma devolução falhe.
    """
    from app.routes.auditoria import registrar_auditoria

    try:
        lista = pendentes(cur)
    except Exception as e:
        print(f"[RETORNO] não foi possível procurar pendentes: {e}")
        return 0, []
    if not lista:
        return 0, []

    destino = tempos.destinos(cur)
    feitos = []
    for ag in lista:
        motivo = ag["motivo"]
        status_id = destino.get(motivo) or tempos.DESTINO_PADRAO
        quando = ag.get("DataAgendamento")
        quando = quando.strftime("%d/%m/%Y %H:%M") if hasattr(quando, "strftime") else "?"
        if motivo == "falta":
            texto = f"Devolvido automaticamente: paciente não compareceu ao atendimento de {quando}."
        elif motivo == "concluido":
            texto = f"Encaminhado automaticamente: atendimento de {quando} realizado."
        else:
            texto = (f"Devolvido automaticamente: atendimento de {quando} seguiu sem baixa "
                     f"por mais de {horas_sem_baixa(cur)}h.")
        try:
            _mover(cur, ag["SolicitacaoID"], status_id, texto)
            cur.execute("""UPDATE agendamentos
                              SET DevolvidoEm = NOW(), DevolvidoMotivo = %s
                            WHERE AgendamentoID = %s""", (motivo, ag["AgendamentoID"]))
            if conn is not None:
                conn.commit()
        except Exception as e:
            if conn is not None:
                conn.rollback()
            print(f"[RETORNO] falha ao devolver {ag['SolicitacaoID']}: {e}")
            continue

        # UsuarioID nulo + Origem SISTEMA: foi o sistema, não uma pessoa.
        # Fora da transação acima porque registrar_auditoria abre a própria
        # conexão — e uma falha de auditoria não pode desfazer a devolução.
        try:
            registrar_auditoria(
                None, MODULO,
                ACAO_ENCAMINHOU if motivo == "concluido" else ACAO, texto,
                solicitacao_id=ag["SolicitacaoID"],
                campos={"StatusID": ["", status_id], "Motivo": ["", MOTIVOS[motivo]]},
                origem=ORIGEM,
            )
        except Exception as e:
            print(f"[RETORNO] auditoria de {ag['SolicitacaoID']}: {e}")
        feitos.append(f"{ag['SolicitacaoID']}: {MOTIVOS[motivo]}")

    return len(feitos), feitos
