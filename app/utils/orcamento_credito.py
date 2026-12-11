"""Orçamento gerado e crédito do paciente — tabelas locais do SGC.

Por que local, e não no MV:

  O orçamento em si vive no MV (VAL_PROC_ORCAMENTO). O que o MV não guarda é o
  VÍNCULO com o agendamento do SGC — o cabeçalho tem CD_PACIENTE, e um paciente
  pode ter vários orçamentos e vários agendamentos. Sem registrar esse vínculo
  aqui, o card da agenda não tem como saber qual orçamento é dele.

  O CRÉDITO é o passo seguinte: o paciente aceita o orçamento e segue para a
  tesouraria pagar. Aqui ele nasce como uma ordem de pagamento com status, e é
  a tesouraria que marca como pago. Nada é lançado no caixa do MV — isso é
  decisão de quem opera o financeiro, e lançar em MOV_CAIXA sem combinar seria
  mexer no fechamento do caixa do hospital.

Status do crédito: AGUARDANDO → PAGO, ou CANCELADO. Nunca se apaga um crédito:
cancelar deixa rastro, apagar não.
"""
from datetime import datetime

from app.utils.database import get_mysql_connection

AGUARDANDO, PAGO, CANCELADO = "Aguardando", "Pago", "Cancelado"
# Situação do ORÇAMENTO (orcamentos_gerados.Status): Ativo → Finalizado quando o
# crédito gerado por ele é pago; ou Cancelado. O MV não tem onde guardar isso:
# VAL_PROC_ORCAMENTO não tem coluna de situação e nenhuma tabela aponta para ele.
FINALIZADO = "Finalizado"

# De onde o orçamento nasceu. O SGA tem dois modos de trabalho e eles não se
# misturam: orçamento de cirurgia é assunto de quem cuida da agenda cirúrgica,
# orçamento de exame é da fila de exames. Sem esta marca, as duas equipes viam
# a lista uma da outra.
ORIGEM_CIRURGIA, ORIGEM_EXAMES = "cirurgia", "exames"
STATUS_TOM = {AGUARDANDO: "warn", PAGO: "ok", CANCELADO: "muted"}

_TABELAS_PRONTAS = False


def garantir_tabelas():
    """Cria as tabelas na primeira vez. Barato: só roda uma vez por processo."""
    global _TABELAS_PRONTAS
    if _TABELAS_PRONTAS:
        return
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS orcamentos_gerados (
                OrcamentoID   INT AUTO_INCREMENT PRIMARY KEY,
                NumeroMV      INT NOT NULL,
                AgendamentoID INT NULL,
                SolicitacaoID VARCHAR(50) NULL,
                PacienteID    INT NULL,
                PacienteNome  VARCHAR(150) NULL,
                ValorTotal    DECIMAL(12,2) NOT NULL DEFAULT 0,
                CriadoEm      DATETIME NOT NULL,
                CriadoPor     VARCHAR(100) NULL,
                UNIQUE KEY uq_numero_mv (NumeroMV),
                INDEX idx_agendamento (AgendamentoID),
                INDEX idx_paciente (PacienteID)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS creditos_pacientes (
                CreditoID      INT AUTO_INCREMENT PRIMARY KEY,
                NumeroMV       INT NOT NULL,
                AgendamentoID  INT NULL,
                PacienteID     INT NULL,
                PacienteNome   VARCHAR(150) NULL,
                Valor          DECIMAL(12,2) NOT NULL,
                Status         VARCHAR(20) NOT NULL DEFAULT 'Aguardando',
                CriadoEm       DATETIME NOT NULL,
                CriadoPor      VARCHAR(100) NULL,
                PagoEm         DATETIME NULL,
                PagoPor        VARCHAR(100) NULL,
                FormaPagamento VARCHAR(40) NULL,
                Observacao     VARCHAR(255) NULL,
                ContratoMV     INT NULL,
                ConRecMV       INT NULL,
                SincronizadoEm DATETIME NULL,
                INDEX idx_status (Status),
                INDEX idx_contrato_mv (ContratoMV),
                INDEX idx_numero_mv (NumeroMV),
                INDEX idx_agendamento (AgendamentoID)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        # Colunas acrescentadas depois, para quem já tinha as tabelas criadas.
        novas = (
            ("creditos_pacientes", "ContratoMV", "INT NULL"),
            ("creditos_pacientes", "ConRecMV", "INT NULL"),
            ("creditos_pacientes", "SincronizadoEm", "DATETIME NULL"),
            # O cancelamento do ORÇAMENTO mora aqui porque VAL_PROC_ORCAMENTO
            # não tem campo de situação — são 15 colunas e nenhuma delas guarda
            # cancelamento.
            ("orcamentos_gerados", "Status", "VARCHAR(20) NOT NULL DEFAULT 'Ativo'"),
            ("orcamentos_gerados", "CanceladoEm", "DATETIME NULL"),
            ("orcamentos_gerados", "CanceladoPor", "VARCHAR(100) NULL"),
            ("orcamentos_gerados", "MotivoCancelamento", "VARCHAR(255) NULL"),
            ("orcamentos_gerados", "Origem", "VARCHAR(20) NOT NULL DEFAULT 'cirurgia'"),
            # Quem criou, pelo ID: só o autor edita/cancela o orçamento e
            # cancela o crédito. O nome (CriadoPor) continua para exibição.
            ("orcamentos_gerados", "CriadoPorID", "INT NULL"),
            ("orcamentos_gerados", "FinalizadoEm", "DATETIME NULL"),
            ("orcamentos_gerados", "FinalizadoPor", "VARCHAR(100) NULL"),
            ("creditos_pacientes", "CriadoPorID", "INT NULL"),
        )
        for tabela, coluna, tipo in novas:
            try:
                cur.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}")
            except Exception:
                pass  # já existe
        # Registros de antes do CriadoPorID: o autor sai do nome gravado.
        for tabela in ("orcamentos_gerados", "creditos_pacientes"):
            try:
                cur.execute(f"""UPDATE {tabela} x
                                  JOIN usuarios u
                                    ON u.Nome = x.CriadoPor COLLATE utf8mb4_unicode_ci
                                   SET x.CriadoPorID = u.UsuarioID
                                 WHERE x.CriadoPorID IS NULL
                                   AND x.CriadoPor NOT IN ('', 'Usuário')""")
            except Exception as e:
                print(f"[ORCAMENTO_CREDITO] autor de {tabela}: {e}")
        conn.commit()
        _TABELAS_PRONTAS = True
    except Exception as e:
        conn.rollback()
        print(f"[ORCAMENTO_CREDITO] tabelas: {e}")
    finally:
        cur.close()
        conn.close()


# ------------------------------------------------------------- orçamento

def registrar_orcamento(numero_mv, valor, agendamento_id=None, solicitacao_id=None,
                        paciente_id=None, paciente_nome=None, usuario=None,
                        origem=ORIGEM_CIRURGIA, usuario_id=None):
    """Guarda o orçamento recém-gravado no MV e o agendamento de onde ele saiu.

    REPLACE, e não INSERT: reemitir o mesmo número (impressão, correção) não
    pode quebrar o fluxo com erro de chave duplicada."""
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        # Orçamento feito a partir da Agenda chega só com o agendamento; a
        # solicitação dele está no agendamento. Grava as duas, para o
        # orçamento ficar ligado à solicitação (consulta de orçamentos).
        if not solicitacao_id and agendamento_id:
            cur.execute("SELECT SolicitacaoID FROM agendamentos WHERE AgendamentoID = %s",
                        (agendamento_id,))
            r = cur.fetchone()
            solicitacao_id = (r[0] if r else None) or None
        # Edição não troca QUEM CRIOU nem quando: só completa o autor quando o
        # registro antigo ficou sem nome ("Usuário", de antes da correção).
        cur.execute("""
            INSERT INTO orcamentos_gerados
                (NumeroMV, AgendamentoID, SolicitacaoID, PacienteID, PacienteNome,
                 ValorTotal, CriadoEm, CriadoPor, Origem, CriadoPorID)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                AgendamentoID = VALUES(AgendamentoID),
                SolicitacaoID = IFNULL(VALUES(SolicitacaoID), SolicitacaoID),
                PacienteID = VALUES(PacienteID), PacienteNome = VALUES(PacienteNome),
                ValorTotal = VALUES(ValorTotal), Origem = VALUES(Origem),
                CriadoPor = IF(CriadoPor IS NULL OR CriadoPor IN ('', 'Usuário'),
                               VALUES(CriadoPor), CriadoPor),
                CriadoPorID = IFNULL(CriadoPorID, VALUES(CriadoPorID))
        """, (int(numero_mv), agendamento_id or None, solicitacao_id or None,
              paciente_id or None, (paciente_nome or "")[:150], float(valor or 0),
              datetime.now(), (usuario or "")[:100],
              origem if origem in (ORIGEM_CIRURGIA, ORIGEM_EXAMES) else ORIGEM_CIRURGIA,
              usuario_id or None))
        conn.commit()
        return True
    except Exception as e:
        conn.rollback()
        print(f"[ORCAMENTO_CREDITO] registrar_orcamento {numero_mv}: {e}")
        return False
    finally:
        cur.close()
        conn.close()


def orcamentos_do_agendamento(agendamento_id):
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT o.*, c.CreditoID, c.Status AS CreditoStatus, c.Valor AS CreditoValor
              FROM orcamentos_gerados o
              LEFT JOIN creditos_pacientes c
                     ON c.NumeroMV = o.NumeroMV AND c.Status <> %s
             WHERE o.AgendamentoID = %s
             ORDER BY o.CriadoEm DESC
        """, (CANCELADO, agendamento_id))
        return cur.fetchall()
    finally:
        cur.close()
        conn.close()


def orcamentos_por_solicitacao(ids):
    """{SolicitacaoID: [orçamentos, mais novo primeiro]} — os cards da Quimio.

    Com o crédito vivo de cada um (CreditoID nulo = ainda não gerado).
    """
    if not ids:
        return {}
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        marcas = ",".join(["%s"] * len(ids))
        cur.execute(f"""
            SELECT o.SolicitacaoID, o.NumeroMV, o.ValorTotal, o.Status, o.CriadoEm,
                   c.CreditoID, c.Status AS CreditoStatus
              FROM orcamentos_gerados o
              LEFT JOIN creditos_pacientes c
                     ON c.NumeroMV = o.NumeroMV AND c.Status <> %s
             WHERE o.SolicitacaoID IN ({marcas})
             ORDER BY o.CriadoEm DESC
        """, [CANCELADO] + list(ids))
        por_guia = {}
        for r in cur.fetchall():
            r["cancelado"] = (r.get("Status") or "") == CANCELADO
            r["tom"] = STATUS_TOM.get(r.get("CreditoStatus"), "muted")
            por_guia.setdefault(r["SolicitacaoID"], []).append(r)
        return por_guia
    finally:
        cur.close()
        conn.close()


def vincular_solicitacao(numero_mv, solicitacao_id, paciente_id=None, paciente_nome=None,
                         valor=0, origem=ORIGEM_CIRURGIA, usuario=None):
    """Liga um orçamento já emitido a uma solicitação (ou troca a ligação).

    Orçamento feito pela tela do MV, ou no SGA sem partir de uma solicitação,
    não tem registro aqui: ele é criado só com o vínculo, sem autor (quem
    vincula não vira dono — editar/cancelar continua com quem criou)."""
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM orcamentos_gerados WHERE NumeroMV = %s", (int(numero_mv),))
        if cur.fetchone():
            cur.execute("UPDATE orcamentos_gerados SET SolicitacaoID = %s WHERE NumeroMV = %s",
                        (solicitacao_id, int(numero_mv)))
        else:
            cur.execute("""INSERT INTO orcamentos_gerados
                               (NumeroMV, SolicitacaoID, PacienteID, PacienteNome, ValorTotal,
                                CriadoEm, CriadoPor, Origem)
                           VALUES (%s, %s, %s, %s, %s, NOW(), '', %s)""",
                        (int(numero_mv), solicitacao_id, paciente_id or None,
                         (paciente_nome or "")[:150], float(valor or 0),
                         origem if origem in (ORIGEM_CIRURGIA, ORIGEM_EXAMES) else ORIGEM_CIRURGIA))
        conn.commit()
        return True, None
    except Exception as e:
        conn.rollback()
        print(f"[ORCAMENTO_CREDITO] vincular {numero_mv} -> {solicitacao_id}: {e}")
        return False, "Não foi possível gravar o vínculo."
    finally:
        cur.close()
        conn.close()


def orcamento_por_numero(numero_mv):
    """O registro local do orçamento (é dele que sai o agendamento de origem)."""
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM orcamentos_gerados WHERE NumeroMV = %s",
                    (int(numero_mv),))
        return cur.fetchone()
    finally:
        cur.close()
        conn.close()


def resumo_por_agendamento(ids):
    """{AgendamentoID: {...}} para decorar os cards da agenda numa consulta só.

    Uma consulta por card deixaria a agenda com 30 idas ao banco por página.

    `quantos` conta os orçamentos VÁLIDOS; os cancelados vão em `cancelados`,
    separados. Antes era uma contagem só, e um atendimento com dois orçamentos
    cancelados e nenhum válido anunciava "(2)" no botão.

    `credito_total` é o crédito vivo DO PACIENTE, não só o deste orçamento: é o
    que a tesouraria tem a receber dele, e é a pergunta que a agenda faz.
    """
    if not ids:
        return {}
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        marcas = ",".join(["%s"] * len(ids))
        cur.execute(f"""
            SELECT o.AgendamentoID, o.NumeroMV, o.ValorTotal, o.Status, o.PacienteID,
                   o.CriadoEm,
                   c.CreditoID, c.Status AS CreditoStatus, c.Valor AS CreditoValor
              FROM orcamentos_gerados o
              LEFT JOIN creditos_pacientes c
                     ON c.NumeroMV = o.NumeroMV AND c.Status <> %s
             WHERE o.AgendamentoID IN ({marcas})
             ORDER BY o.CriadoEm
        """, [CANCELADO] + list(ids))
        linhas = cur.fetchall()

        por_ag = {}
        pacientes = set()
        vistos = set()          # (agendamento, orçamento): o LEFT JOIN pode repetir
        for r in linhas:
            ag = r["AgendamentoID"]
            atual = por_ag.setdefault(ag, {"quantos": 0, "cancelados": 0,
                                           "credito_total": 0.0, "numero": None})
            chave = (ag, r["NumeroMV"])
            if chave not in vistos:
                vistos.add(chave)
                if (r.get("Status") or "") == CANCELADO:
                    atual["cancelados"] += 1
                else:
                    atual["quantos"] += 1
            if r.get("PacienteID"):
                pacientes.add(r["PacienteID"])
                atual["paciente_id"] = r["PacienteID"]
            # O último orçamento VÁLIDO é o que o card mostra; um cancelado não
            # pode virar "o orçamento do atendimento".
            if (r.get("Status") or "") != CANCELADO:
                atual.update({
                    "numero": r["NumeroMV"], "valor": float(r["ValorTotal"] or 0),
                    "credito_id": r["CreditoID"],
                    "credito_status": r["CreditoStatus"],
                    "credito_valor": (float(r["CreditoValor"])
                                      if r["CreditoValor"] is not None else None),
                })

        # Crédito vivo por paciente, numa consulta para todos os da página.
        if pacientes:
            ph = ",".join(["%s"] * len(pacientes))
            cur.execute(f"""
                SELECT PacienteID, SUM(Valor) AS Total, COUNT(*) AS Quantos,
                       SUM(Status = %s) AS Pagos
                  FROM creditos_pacientes
                 WHERE PacienteID IN ({ph}) AND Status <> %s
                 GROUP BY PacienteID
            """, [PAGO] + list(pacientes) + [CANCELADO])
            por_paciente = {r["PacienteID"]: r for r in cur.fetchall()}
            for atual in por_ag.values():
                linha = por_paciente.get(atual.get("paciente_id"))
                if linha:
                    atual["credito_total"] = float(linha["Total"] or 0)
                    atual["creditos_quantos"] = int(linha["Quantos"] or 0)
                    atual["creditos_pagos"] = int(linha["Pagos"] or 0)

        # Atendimento cujos orçamentos foram todos cancelados volta a ser um
        # atendimento sem orçamento: o card não deve oferecer "Ver"/"Gerar
        # crédito" de algo que não vale mais.
        return {ag: v for ag, v in por_ag.items() if v.get("numero")}
    finally:
        cur.close()
        conn.close()


# ------------------------------------------------------------- crédito

def credito_do_orcamento(numero_mv):
    """Crédito vivo (não cancelado) do orçamento, ou None."""
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""SELECT * FROM creditos_pacientes
                        WHERE NumeroMV = %s AND Status <> %s
                        ORDER BY CreditoID DESC LIMIT 1""", (int(numero_mv), CANCELADO))
        return cur.fetchone()
    finally:
        cur.close()
        conn.close()


def creditos_por_orcamento(numeros):
    """{NumeroMV: crédito vivo} para vários orçamentos, numa consulta só.

    A tela de consulta lista 200 orçamentos; um SELECT por linha eram 200 idas
    ao banco e 3 s de espera.
    """
    codigos = [int(n) for n in numeros if n]
    if not codigos:
        return {}
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        marcas = ",".join(["%s"] * len(codigos))
        cur.execute(f"""SELECT * FROM creditos_pacientes
                         WHERE Status <> %s AND NumeroMV IN ({marcas})
                         ORDER BY CreditoID""", [CANCELADO] + codigos)
        return {r["NumeroMV"]: r for r in cur.fetchall()}
    finally:
        cur.close()
        conn.close()


def gerar_credito(numero_mv, valor, agendamento_id=None, paciente_id=None,
                  paciente_nome=None, usuario=None, observacao=None, usuario_id=None):
    """Gera o crédito com trava por orçamento: dois pedidos ao mesmo tempo
    (dois cliques, duas abas) passavam juntos pela checagem de "já existe" e
    criavam dois contratos no MV. Com a trava, o segundo espera o primeiro e
    então encontra o crédito já gerado."""
    conn = get_mysql_connection()
    cur = conn.cursor()
    nome = f"sgc_credito_{int(numero_mv)}"
    try:
        cur.execute("SELECT GET_LOCK(%s, 120)", (nome,))
        if (cur.fetchone() or [0])[0] != 1:
            return None, (f"Já há um crédito sendo gerado para o orçamento {numero_mv}. "
                          "Aguarde e atualize a tela.")
        return _gerar_credito(numero_mv, valor, agendamento_id, paciente_id,
                              paciente_nome, usuario, observacao, usuario_id)
    finally:
        try:
            cur.execute("SELECT RELEASE_LOCK(%s)", (nome,))
            cur.fetchone()
        except Exception:
            pass
        cur.close()
        conn.close()


def _gerar_credito(numero_mv, valor, agendamento_id=None, paciente_id=None,
                   paciente_nome=None, usuario=None, observacao=None, usuario_id=None):
    """Cria o crédito: contrato de adiantamento no MV + registro aqui.

    Devolve (credito_id, aviso). O aviso não é erro fatal: quando o lançamento
    no MV falha ou está desligado, o crédito continua existindo no SGC — o que
    não pode acontecer é o contrário, um contrato no financeiro do hospital sem
    registro nenhum deste lado.

    Um orçamento só pode ter um crédito vivo: gerar de novo enquanto o primeiro
    está aberto duplicaria a cobrança na tesouraria."""
    garantir_tabelas()
    if not valor or float(valor) <= 0:
        return None, "O orçamento não tem valor para gerar crédito."
    existente = credito_do_orcamento(numero_mv)
    if existente:
        if existente["Status"] == PAGO:
            return None, f"O orçamento {numero_mv} já tem crédito PAGO (#{existente['CreditoID']})."
        return None, (f"O orçamento {numero_mv} já tem crédito aguardando pagamento "
                      f"(#{existente['CreditoID']}).")

    # O contrato nasce primeiro no MV: é lá que a tesouraria recebe. Se o MV
    # recusar, o crédito ainda é gravado aqui, com o aviso, para ninguém perder
    # o pedido do paciente.
    from app.utils import mv_credito
    dados_mv, aviso = mv_credito.criar(
        paciente_id, paciente_nome, valor,
        descricao=f"ORCAMENTO {numero_mv}")
    # Guarda os DOIS números: o contrato é o que o SGC consulta para saber se
    # foi pago; o conta a receber é por onde a tesouraria acha o crédito na
    # tela de recebimento dela.
    contrato = (dados_mv or {}).get("contrato")
    con_rec = (dados_mv or {}).get("con_rec")

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT INTO creditos_pacientes
                (NumeroMV, AgendamentoID, PacienteID, PacienteNome, Valor,
                 Status, CriadoEm, CriadoPor, Observacao, ContratoMV, ConRecMV, CriadoPorID)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (int(numero_mv), agendamento_id or None, paciente_id or None,
              (paciente_nome or "")[:150], float(valor), AGUARDANDO,
              datetime.now(), (usuario or "")[:100], (observacao or "")[:255] or None,
              contrato, con_rec, usuario_id or None))
        conn.commit()
        return cur.lastrowid, aviso
    except Exception as e:
        conn.rollback()
        return None, f"Falha ao gerar o crédito: {str(e).splitlines()[0]}"
    finally:
        cur.close()
        conn.close()


def baixar_credito(credito_id, usuario=None, forma=None, observacao=None):
    """Tesouraria confirma o pagamento. Só sai de AGUARDANDO."""
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            UPDATE creditos_pacientes
               SET Status = %s, PagoEm = %s, PagoPor = %s,
                   FormaPagamento = %s, Observacao = COALESCE(%s, Observacao)
             WHERE CreditoID = %s AND Status = %s
        """, (PAGO, datetime.now(), (usuario or "")[:100], (forma or "")[:40] or None,
              (observacao or "")[:255] or None, int(credito_id), AGUARDANDO))
        if cur.rowcount == 0:
            conn.rollback()
            return False, "Este crédito não está aguardando pagamento."
        finalizar_pagos(cur)
        conn.commit()
        return True, None
    except Exception as e:
        conn.rollback()
        return False, f"Falha ao baixar o crédito: {str(e).splitlines()[0]}"
    finally:
        cur.close()
        conn.close()


def cancelar_credito(credito_id, usuario=None, motivo=None):
    """Cancela o crédito no MV e aqui. (ok, erro).

    O MV vem primeiro e manda: se o contrato não puder ser cancelado lá — já
    recebido, por exemplo — nada muda aqui. O contrário deixaria uma cobrança
    viva no contas a receber do hospital com o SGC dizendo que está cancelada.
    """
    garantir_tabelas()
    credito = credito_por_id(credito_id)
    if not credito:
        return False, "Crédito não encontrado."
    if credito["Status"] != AGUARDANDO:
        return False, "Só é possível cancelar crédito que está aguardando pagamento."

    # Contrato que a própria tesouraria fez no MV (pagamento pelo nº do
    # orçamento): o SGI só desliga aqui, nunca cancela o contrato dela.
    if credito.get("ContratoMV") and credito.get("CriadoPor") != PELA_TESOURARIA:
        from app.utils import mv_credito
        ok, erro = mv_credito.cancelar(credito["ContratoMV"], usuario=usuario,
                                       motivo=motivo)
        # Com a gravação no MV desligada o cancelamento local ainda vale: lá não
        # existe contrato nenhum para ficar pendurado.
        if not ok and mv_credito.gravacao_habilitada():
            return False, erro

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            UPDATE creditos_pacientes
               SET Status = %s, Observacao = %s
             WHERE CreditoID = %s AND Status = %s
        """, (CANCELADO, (motivo or f"Cancelado por {usuario or 'usuário'}")[:255],
              int(credito_id), AGUARDANDO))
        conn.commit()
        if cur.rowcount == 0:
            return False, "Só é possível cancelar crédito que está aguardando pagamento."
        return True, None
    except Exception as e:
        conn.rollback()
        return False, f"Falha ao cancelar: {str(e).splitlines()[0]}"
    finally:
        cur.close()
        conn.close()


def sincronizar_status(limite=500):
    """Traz do MV a baixa que a tesouraria deu, e reflete aqui.

    É o outro lado do pedido: o crédito é gerado pelo SGC, recebido no MV, e o
    SGC precisa saber. Só olha os que estão AGUARDANDO e têm contrato no MV —
    quem já está pago ou cancelado não muda mais.

    Devolve (quantos_viraram_pago, erro).
    """
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""SELECT CreditoID, ContratoMV FROM creditos_pacientes
                        WHERE Status = %s AND ContratoMV IS NOT NULL
                        LIMIT %s""", (AGUARDANDO, int(limite)))
        abertos = cur.fetchall()
    finally:
        cur.close()
    if not abertos:
        conn.close()
        return 0, None

    try:
        from app.utils import mv_credito
        estados = mv_credito.situacoes([r["ContratoMV"] for r in abertos])
    except Exception as e:
        conn.close()
        return 0, f"Não foi possível consultar o MV: {str(e).splitlines()[0]}"

    pagos = 0
    cur = conn.cursor()
    try:
        agora = datetime.now()
        for r in abertos:
            est = estados.get(r["ContratoMV"])
            if not est:
                continue
            if est["pago"]:
                cur.execute("""UPDATE creditos_pacientes
                                  SET Status = %s, PagoEm = COALESCE(PagoEm, %s),
                                      PagoPor = COALESCE(PagoPor, 'Tesouraria (MV)'),
                                      SincronizadoEm = %s, ConRecMV = %s
                                WHERE CreditoID = %s AND Status = %s""",
                            (PAGO, agora, agora, est.get("con_rec"),
                             r["CreditoID"], AGUARDANDO))
                pagos += cur.rowcount
            elif est["cancelado"]:
                cur.execute("""UPDATE creditos_pacientes
                                  SET Status = %s, SincronizadoEm = %s,
                                      Observacao = 'Contrato cancelado no MV'
                                WHERE CreditoID = %s AND Status = %s""",
                            (CANCELADO, agora, r["CreditoID"], AGUARDANDO))
            else:
                cur.execute("""UPDATE creditos_pacientes SET SincronizadoEm = %s,
                                      ConRecMV = COALESCE(ConRecMV, %s)
                                WHERE CreditoID = %s""",
                            (agora, est.get("con_rec"), r["CreditoID"]))
        if pagos:
            finalizar_pagos(cur)
        conn.commit()
        return pagos, None
    except Exception as e:
        conn.rollback()
        return 0, f"Falha ao sincronizar: {str(e).splitlines()[0]}"
    finally:
        cur.close()
        conn.close()


def listar_creditos(status=None, q=None, de=None, ate=None, limite=300, origem=None):
    garantir_tabelas()
    onde, p = ["1=1"], []
    if origem:
        # Junta pelo orçamento que originou o crédito: a origem mora lá. Crédito
        # de orçamento antigo (sem registro) continua visível nos dois modos.
        onde.append("(o.Origem = %s OR o.Origem IS NULL)")
        p.append(origem)
    if status:
        onde.append("c.Status = %s")
        p.append(status)
    if q:
        # O código do paciente entra na busca junto: é por ele que a tesouraria
        # identifica o crédito no MV, então é o número que vem à mão.
        numero = q if str(q).isdigit() else -1
        onde.append("(c.PacienteNome LIKE %s OR c.NumeroMV = %s OR c.CreditoID = %s "
                    "OR c.PacienteID = %s OR c.ContratoMV = %s OR c.ConRecMV = %s)")
        p += [f"%{q}%", numero, numero, numero, numero, numero]
    if de:
        onde.append("DATE(c.CriadoEm) >= %s")
        p.append(de)
    if ate:
        onde.append("DATE(c.CriadoEm) <= %s")
        p.append(ate)
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(f"""
            SELECT c.*, o.ValorTotal AS OrcamentoValor
              FROM creditos_pacientes c
              LEFT JOIN orcamentos_gerados o ON o.NumeroMV = c.NumeroMV
             WHERE {' AND '.join(onde)}
             ORDER BY (c.Status = %s) DESC, c.CriadoEm DESC
             LIMIT %s
        """, p + [AGUARDANDO, int(limite)])
        linhas = cur.fetchall()
        cur.execute("""SELECT Status, COUNT(*) n, SUM(Valor) v
                         FROM creditos_pacientes GROUP BY Status""")
        totais = {r["Status"]: {"n": r["n"], "v": float(r["v"] or 0)}
                  for r in cur.fetchall()}
        return linhas, totais
    finally:
        cur.close()
        conn.close()


def resumo_periodo(de=None, ate=None, q=None):
    """Números do topo da tela de Créditos, no mesmo recorte da lista.

    O que está em aberto e o que foi cancelado contam pela data em que o
    crédito foi GERADO; o recebido conta pela data em que foi PAGO — "quanto
    entrou na semana" é a pergunta da tesouraria, não "quanto do que foi gerado
    na semana já entrou".
    """
    garantir_tabelas()

    def recorte(coluna):
        onde, p = [], []
        if de:
            onde.append(f"DATE(c.{coluna}) >= %s")
            p.append(de)
        if ate:
            onde.append(f"DATE(c.{coluna}) <= %s")
            p.append(ate)
        if q:
            numero = q if str(q).isdigit() else -1
            onde.append("(c.PacienteNome LIKE %s OR c.NumeroMV = %s OR c.CreditoID = %s "
                        "OR c.PacienteID = %s OR c.ContratoMV = %s OR c.ConRecMV = %s)")
            p += [f"%{q}%", numero, numero, numero, numero, numero]
        return (" AND " + " AND ".join(onde)) if onde else "", p

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        filtro, p = recorte("CriadoEm")
        cur.execute(f"""SELECT Status, COUNT(*) n, COALESCE(SUM(Valor), 0) v
                          FROM creditos_pacientes c WHERE 1=1{filtro}
                         GROUP BY Status""", p)
        por_status = {r["Status"]: {"n": r["n"], "v": float(r["v"])} for r in cur.fetchall()}

        cur.execute(f"""SELECT COUNT(*) n, MIN(CriadoEm) mais_antigo
                          FROM creditos_pacientes c
                         WHERE Status = %s AND CriadoEm < NOW() - INTERVAL 7 DAY{filtro}""",
                    [AGUARDANDO] + p)
        atrasados = cur.fetchone()

        cur.execute(f"""SELECT COUNT(*) n FROM creditos_pacientes c
                         WHERE Status = %s AND ContratoMV IS NULL{filtro}""",
                    [AGUARDANDO] + p)
        sem_mv = cur.fetchone()["n"]

        filtro_pago, p_pago = recorte("PagoEm")
        cur.execute(f"""SELECT COUNT(*) n, COALESCE(SUM(Valor), 0) v
                          FROM creditos_pacientes c
                         WHERE Status = %s{filtro_pago}""", [PAGO] + p_pago)
        recebido = cur.fetchone()
        return {
            "por_status": por_status,
            "atrasados": atrasados["n"], "mais_antigo": atrasados["mais_antigo"],
            "sem_mv": sem_mv,
            "recebido_n": recebido["n"], "recebido_v": float(recebido["v"]),
        }
    finally:
        cur.close()
        conn.close()


def credito_por_id(credito_id):
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM creditos_pacientes WHERE CreditoID = %s",
                    (int(credito_id),))
        return cur.fetchone()
    finally:
        cur.close()
        conn.close()


# ------------------------------------------------------------- orçamento cancelado
#
# VAL_PROC_ORCAMENTO não tem campo de situação: são 15 colunas e nenhuma delas
# guarda cancelamento. Então o cancelamento do ORÇAMENTO mora aqui — o registro
# continua no MV (apagá-lo seria perder o histórico e furar a numeração), e o
# SGC passa a mostrá-lo como cancelado e a não oferecer crédito sobre ele.

def cancelar_orcamento(numero_mv, usuario=None, motivo=None):
    """Marca o orçamento como cancelado no SGC. (ok, erro).

    Se houver crédito vivo, ele é cancelado junto — inclusive no MV. Orçamento
    cancelado com cobrança viva no contas a receber seria o pior dos mundos.
    """
    garantir_tabelas()
    credito = credito_do_orcamento(numero_mv)
    if credito:
        if credito["Status"] == PAGO:
            return False, (f"O orçamento {numero_mv} tem crédito PAGO "
                           f"(#{credito['CreditoID']}). Cancele o recebimento no "
                           "MV antes de cancelar o orçamento.")
        ok, erro = cancelar_credito(credito["CreditoID"], usuario=usuario,
                                    motivo=motivo or "Orçamento cancelado")
        if not ok:
            return False, erro

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        # REPLACE porque o orçamento pode ter sido feito pela tela do MV e nunca
        # ter passado por aqui: cancelar precisa funcionar do mesmo jeito.
        cur.execute("""UPDATE orcamentos_gerados
                          SET Status = %s, CanceladoEm = %s, CanceladoPor = %s,
                              MotivoCancelamento = %s
                        WHERE NumeroMV = %s""",
                    (CANCELADO, datetime.now(), (usuario or "")[:100],
                     (motivo or "")[:255] or None, int(numero_mv)))
        if cur.rowcount == 0:
            cur.execute("""INSERT INTO orcamentos_gerados
                               (NumeroMV, ValorTotal, CriadoEm, CriadoPor, Status,
                                CanceladoEm, CanceladoPor, MotivoCancelamento)
                           VALUES (%s, 0, %s, %s, %s, %s, %s, %s)""",
                        (int(numero_mv), datetime.now(), (usuario or "")[:100],
                         CANCELADO, datetime.now(), (usuario or "")[:100],
                         (motivo or "")[:255] or None))
        conn.commit()
        return True, None
    except Exception as e:
        conn.rollback()
        return False, f"Falha ao cancelar o orçamento: {str(e).splitlines()[0]}"
    finally:
        cur.close()
        conn.close()


def eh_autor(registro, usuario_id, usuario_nome=None):
    """O registro (orçamento ou crédito) foi criado por este usuário?

    Pelo CriadoPorID; registro antigo, sem ID, cai no nome. Sem registro
    (orçamento feito pela tela do MV) ninguém é autor."""
    if not registro:
        return False
    if registro.get("CriadoPorID"):
        return bool(usuario_id) and int(registro["CriadoPorID"]) == int(usuario_id)
    nome = (registro.get("CriadoPor") or "").strip()
    return bool(nome) and nome != "Usuário" and nome == (usuario_nome or "").strip()


def registros_dos_orcamentos(numeros):
    """{NumeroMV: registro em orcamentos_gerados} — autor, origem, status."""
    codigos = [int(n) for n in numeros if n]
    if not codigos:
        return {}
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        marcas = ",".join(["%s"] * len(codigos))
        # SolicitacaoVinc: a solicitação do orçamento. Até 06/10/2026 o
        # orçamento feito a partir da Agenda gravava só o agendamento, e a
        # solicitação fica no agendamento — então ela também é lida por lá.
        cur.execute(f"""SELECT o.*,
                               COALESCE(NULLIF(o.SolicitacaoID, '') COLLATE utf8mb4_unicode_ci, a.SolicitacaoID COLLATE utf8mb4_unicode_ci) AS SolicitacaoVinc
                          FROM orcamentos_gerados o
                          LEFT JOIN agendamentos a ON a.AgendamentoID = o.AgendamentoID
                         WHERE o.NumeroMV IN ({marcas})""", codigos)
        return {r["NumeroMV"]: r for r in cur.fetchall()}
    finally:
        cur.close()
        conn.close()


def autores_dos_orcamentos(numeros):
    """{NumeroMV: quem criou} — para a consulta mostrar."""
    codigos = [int(n) for n in numeros if n]
    if not codigos:
        return {}
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        marcas = ",".join(["%s"] * len(codigos))
        cur.execute(f"""SELECT NumeroMV, CriadoPor FROM orcamentos_gerados
                         WHERE NumeroMV IN ({marcas})""", codigos)
        return {r["NumeroMV"]: r["CriadoPor"] for r in cur.fetchall()
                if r["CriadoPor"] and r["CriadoPor"] != "Usuário"}
    finally:
        cur.close()
        conn.close()


def origens_dos_orcamentos(numeros):
    """{NumeroMV: origem} — para a consulta filtrar pelo modo de trabalho."""
    codigos = [int(n) for n in numeros if n]
    if not codigos:
        return {}
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        marcas = ",".join(["%s"] * len(codigos))
        cur.execute(f"""SELECT NumeroMV, Origem FROM orcamentos_gerados
                         WHERE NumeroMV IN ({marcas})""", codigos)
        return {r["NumeroMV"]: r["Origem"] for r in cur.fetchall()}
    finally:
        cur.close()
        conn.close()


def finalizar_pagos(cur):
    """Orçamento ativo cujo crédito foi PAGO vira Finalizado (com a data e quem
    recebeu). Vale para a baixa na tesouraria do SGA e para a que vem do MV
    (sincronizar_status). Não faz commit. Devolve quantos finalizou."""
    cur.execute("""
        UPDATE orcamentos_gerados o
          JOIN creditos_pacientes c ON c.NumeroMV = o.NumeroMV AND c.Status = %s
           SET o.Status = %s, o.FinalizadoEm = COALESCE(c.PagoEm, NOW()),
               o.FinalizadoPor = LEFT(COALESCE(c.PagoPor, 'Tesouraria'), 100)
         WHERE o.Status = 'Ativo'""", (PAGO, FINALIZADO))
    return cur.rowcount


def orcamentos_finalizados(numeros):
    """{NumeroMV: registro} dos finalizados (crédito pago), para a lista marcar."""
    codigos = [int(n) for n in numeros if n]
    if not codigos:
        return {}
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        marcas = ",".join(["%s"] * len(codigos))
        cur.execute(f"""SELECT * FROM orcamentos_gerados
                         WHERE Status = %s AND NumeroMV IN ({marcas})""",
                    [FINALIZADO] + codigos)
        return {r["NumeroMV"]: r for r in cur.fetchall()}
    finally:
        cur.close()
        conn.close()


def orcamentos_cancelados(numeros):
    """{NumeroMV: registro} dos que estão cancelados, para a lista marcar."""
    codigos = [int(n) for n in numeros if n]
    if not codigos:
        return {}
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        marcas = ",".join(["%s"] * len(codigos))
        cur.execute(f"""SELECT * FROM orcamentos_gerados
                         WHERE Status = %s AND NumeroMV IN ({marcas})""",
                    [CANCELADO] + codigos)
        return {r["NumeroMV"]: r for r in cur.fetchall()}
    finally:
        cur.close()
        conn.close()


def orcamentos_das_solicitacoes(solicitacao_ids):
    """{SolicitacaoID: [orçamentos]} — o caminho inverso da consulta de
    orçamentos: a solicitação mostra os orçamentos que saíram dela. Vale o
    vínculo direto e, para os antigos, o do agendamento."""
    ids = [str(i) for i in solicitacao_ids if i]
    if not ids:
        return {}
    garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        marcas = ",".join(["%s"] * len(ids))
        cur.execute(f"""
            SELECT * FROM (
              SELECT COALESCE(NULLIF(o.SolicitacaoID, '') COLLATE utf8mb4_unicode_ci, a.SolicitacaoID COLLATE utf8mb4_unicode_ci) AS Sol,
                     o.NumeroMV, o.ValorTotal, o.Status, o.CriadoEm, o.CriadoPor
                FROM orcamentos_gerados o
                LEFT JOIN agendamentos a ON a.AgendamentoID = o.AgendamentoID) x
             WHERE x.Sol IN ({marcas})
             ORDER BY x.CriadoEm DESC""", ids)
        out = {}
        for r in cur.fetchall():
            out.setdefault(r["Sol"], []).append(r)
        return out
    finally:
        cur.close()
        conn.close()


# ------------------------------------------- pagamento direto pelo nº do orçamento
#
# Desde 04/12/2026 o SGI não gera mais o crédito (o contrato de adiantamento no
# MV). A tesouraria recebe direto, no MV, e escreve o NÚMERO DO ORÇAMENTO na
# descrição do contrato de adiantamento — "ORCAMENTO 687", "ORÇ 687", "ORC. Nº 687".
# O SGI lê esses contratos, liga cada um ao orçamento citado e, quando a parcela
# é quitada, o orçamento passa a pago (Finalizado) na tela de Orçamentos.
#
# Conferência antes de ligar: o paciente do contrato tem de ser o do orçamento
# (um número digitado errado não pode dar baixa no orçamento de outra pessoa).
# O que não fecha vira aviso na tela de Créditos, e nada é gravado.

import re as _re

PELA_TESOURARIA = "Tesouraria (MV)"
_RE_ORCAMENTO = _re.compile(
    r"OR[CÇ](?:AMENTO)?\s*\.?\s*(?:N\s*[º°O.]?\s*)?[:#\-]?\s*(\d{2,8})", _re.IGNORECASE)


def numeros_citados(texto):
    """Números de orçamento citados num texto livre ("ORCAMENTO 687 E 690")."""
    achados = []
    for m in _RE_ORCAMENTO.finditer(texto or ""):
        achados.append(int(m.group(1)))
        # "ORCAMENTO 687 E 690" / "687/690": os números logo em seguida também valem.
        resto = (texto or "")[m.end():m.end() + 30]
        for extra in _re.findall(r"^\s*(?:[,/e&]|E)\s*(\d{2,8})", resto):
            achados.append(int(extra))
    return list(dict.fromkeys(achados))


def vincular_pagamentos_mv(dias=180):
    """Liga ao orçamento os contratos de adiantamento que citam o número dele.

    Devolve (ligados, avisos). Contrato já ligado (ou gerado pelo SGI antes)
    não é lido de novo; o pago/aberto de quem já está ligado é o
    sincronizar_status que acompanha.
    """
    garantir_tabelas()
    from app.utils import mv_credito
    try:
        contratos = mv_credito._fetch("""
            SELECT ca.CD_CONTRATO_ADIANT COD, ca.DS_CONTRATO_ADIANT DS, ca.CD_PACIENTE PAC,
                   ca.NM_CONTRATANTE NOME, ca.VL_CONTRATO_ADIANT VL, ca.DT_CONTRATO_ADIANT DT,
                   ca.ST_CONTRATO_ADIANT ST, ca.DT_CANCELAMENTO CANC,
                   cr.CD_CON_REC CON_REC, it.TP_QUITACAO QUIT,
                   (SELECT MAX(rc.DT_RECEBIMENTO) FROM DBAMV.RECCON_REC rc
                     WHERE rc.CD_ITCON_REC = it.CD_ITCON_REC AND rc.DT_ESTORNO IS NULL) RECEBIDO_EM
              FROM DBAMV.CONTRATO_ADIANTAMENTO ca
              LEFT JOIN DBAMV.CON_REC cr ON cr.CD_CONTRATO_ADIANT = ca.CD_CONTRATO_ADIANT
              LEFT JOIN DBAMV.ITCON_REC it ON it.CD_CON_REC = cr.CD_CON_REC
             WHERE ca.DT_CONTRATO_ADIANT >= TRUNC(SYSDATE) - :dias
               AND REGEXP_LIKE(ca.DS_CONTRATO_ADIANT, 'OR(C|Ç)', 'i')
        """, {"dias": int(dias)})
    except Exception as e:
        return 0, [f"Não foi possível ler os pagamentos no MV: {str(e).splitlines()[0]}"]
    if not contratos:
        return 0, []

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cods = [c["COD"] for c in contratos]
        marcas = ",".join(["%s"] * len(cods))
        cur.execute(f"SELECT ContratoMV FROM creditos_pacientes WHERE ContratoMV IN ({marcas})", cods)
        ja = {r["ContratoMV"] for r in cur.fetchall()}
        novos = [c for c in contratos if c["COD"] not in ja]
        citados = {}
        for c in novos:
            for n in numeros_citados(c["DS"]):
                citados.setdefault(n, []).append(c)
        if not citados:
            return 0, []

        # O orçamento no MV (vale também o feito na tela do MV) e a situação aqui.
        nums = list(citados)
        binds = ", ".join(f":n{i}" for i in range(len(nums)))
        orcs = {r["NUM"]: r for r in mv_credito._fetch(
            f"SELECT CD_VAL_PROC_ORCAMENTO NUM, CD_PACIENTE PAC, NM_PACIENTE NOME "
            f"FROM DBAMV.VAL_PROC_ORCAMENTO WHERE CD_VAL_PROC_ORCAMENTO IN ({binds})",
            {f"n{i}": v for i, v in enumerate(nums)})}
        m2 = ",".join(["%s"] * len(nums))
        cur.execute(f"SELECT NumeroMV, Status FROM orcamentos_gerados WHERE NumeroMV IN ({m2})", nums)
        situacao = {r["NumeroMV"]: r["Status"] for r in cur.fetchall()}

        ligados, avisos = 0, []
        agora = datetime.now()
        for num, lista in citados.items():
            o = orcs.get(num)
            for c in lista:
                cancelado = bool(c["CANC"]) or (c["QUIT"] or c["ST"]) in mv_credito.BAIXADOS_SEM_PAGAR
                if cancelado:
                    continue
                if not o:
                    avisos.append(f"Contrato {c['COD']} ({c['NOME'] or 'sem nome'}) cita o orçamento "
                                  f"{num}, que não existe no MV.")
                    continue
                if o["PAC"] and c["PAC"] and int(o["PAC"]) != int(c["PAC"]):
                    avisos.append(f"Contrato {c['COD']} cita o orçamento {num}, mas é de outro paciente "
                                  f"({c['NOME']} × {o['NOME']}). Não foi ligado.")
                    continue
                if situacao.get(num) == CANCELADO:
                    avisos.append(f"Contrato {c['COD']} cita o orçamento {num}, que está cancelado. Não foi ligado.")
                    continue
                pago = (c["QUIT"] or c["ST"]) in mv_credito.RECEBIDOS
                cur.execute("""
                    INSERT INTO creditos_pacientes
                        (NumeroMV, PacienteID, PacienteNome, Valor, Status, CriadoEm, CriadoPor,
                         PagoEm, PagoPor, Observacao, ContratoMV, ConRecMV, SincronizadoEm)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (num, c["PAC"] or o["PAC"], (c["NOME"] or o["NOME"] or "")[:150],
                      float(c["VL"] or 0), PAGO if pago else AGUARDANDO, c["DT"] or agora,
                      PELA_TESOURARIA, (c["RECEBIDO_EM"] or agora) if pago else None,
                      PELA_TESOURARIA if pago else None, (c["DS"] or "")[:255],
                      c["COD"], c["CON_REC"], agora))
                ligados += 1
        if ligados:
            finalizar_pagos(cur)
        conn.commit()
        return ligados, avisos
    except Exception as e:
        conn.rollback()
        return 0, [f"Falha ao ligar os pagamentos do MV: {str(e).splitlines()[0]}"]
    finally:
        cur.close()
        conn.close()


def registrar_pagamento(numero_mv, valor, usuario=None, usuario_id=None, forma=None,
                        observacao=None, paciente_id=None, paciente_nome=None):
    """Baixa manual pela tela de Créditos: o orçamento foi pago e só se tem o número.

    Grava o pagamento já como PAGO e finaliza o orçamento. (credito_id, erro)."""
    garantir_tabelas()
    if not valor or float(valor) <= 0:
        return None, "Informe o valor pago."
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT Status FROM orcamentos_gerados WHERE NumeroMV = %s", (int(numero_mv),))
        r = cur.fetchone()
        if r and r["Status"] == CANCELADO:
            return None, f"O orçamento {numero_mv} está cancelado."
        cur.execute("SELECT CreditoID FROM creditos_pacientes WHERE NumeroMV = %s AND Status = %s",
                    (int(numero_mv), PAGO))
        ja = cur.fetchone()
        if ja:
            return None, f"O orçamento {numero_mv} já está pago (#{ja['CreditoID']})."
        agora = datetime.now()
        cur.execute("""
            INSERT INTO creditos_pacientes
                (NumeroMV, PacienteID, PacienteNome, Valor, Status, CriadoEm, CriadoPor,
                 PagoEm, PagoPor, FormaPagamento, Observacao, CriadoPorID)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (int(numero_mv), paciente_id or None, (paciente_nome or "")[:150], float(valor),
              PAGO, agora, (usuario or "")[:100], agora, (usuario or "")[:100],
              (forma or "")[:40] or None, (observacao or "")[:255] or None, usuario_id or None))
        novo = cur.lastrowid
        finalizar_pagos(cur)
        conn.commit()
        return novo, None
    except Exception as e:
        conn.rollback()
        return None, f"Falha ao registrar o pagamento: {str(e).splitlines()[0]}"
    finally:
        cur.close()
        conn.close()
