"""Fluxo Particular do Geral (MAX DAY HOSPITAL): orçamento → pagamento → agendamento.

Ajuste de 22/12/2026 (tarde): a guia nasce em SOLICITAÇÕES (1), que aparece
sempre no quadro; dali vai à mão para Orçamento ou direto para Liberado. Os
dados completos do paciente deixam de ser exigidos para orçar: são exigidos
só quando a liberação (43) vem do PAGAMENTO; à mão, libera com os básicos. O operador completa pelo
card, ou manda ao paciente um link (sem login, uso único, 7 dias) para ele
mesmo preencher — gerar_link / dados_pelo_link.

Pedido de 22/12/2026. A guia nasce já em ORÇAMENTO (41), só com nome, telefone
e médico (do MV ou digitado). Na etapa de orçamento a equipe completa o
cadastro do paciente (DADOS) e cria o orçamento pelo card, como o Oftalmo faz
pela Agenda. As passagens são automáticas e vêm do orçamento:

    41 Orçamento            → 42 assim que houver orçamento ativo ligado à guia
    42 Aguardando pagamento → 43 quando o orçamento é pago (Finalizado: a
                              tesouraria cita "ORCAMENTO N" no contrato do MV,
                              ver orcamento_credito.vincular_pagamentos_mv) ou
                              quando é cortesia (total zero)
    42                      → 41 se o orçamento for cancelado
    43 Liberado             → 14 pelo "Agendar cirurgia" (aviso no MV), como
                              o Geral agenda (fluxo_geral.AGENDA_DE)

À mão, pelo "Enviar para", só cancelar (16) e voltar de 42 para 41
(status_transicao_geral). A guia é identificada pela linha em
particular_geral, que guarda também os dados do cadastro.
"""
import os
import re
import threading
import time
from datetime import date, datetime

from app.utils.database import get_mysql_connection

MARCA = "MAX DAY HOSPITAL"
CONVENIO_PARTICULAR = 3
SOLICITACAO, ORCAMENTO, AGUARDANDO, LIBERADO = 1, 41, 42, 43
ETAPAS = [
    (SOLICITACAO, "Solicitações"),
    (ORCAMENTO, "Orçamento Particular"),
    (AGUARDANDO, "Aguardando Pagamento (Geral)"),
    (LIBERADO, "Liberado para Agendamento"),
]
CANCELADA = 16
AGENDADA = 14
# Cirurgia Agendada (14) também no quadro (pedido de 23/12/2026): só as guias
# deste fluxo (o quadro filtra por particular_geral). A etapa é a do Geral; aqui
# só aparece, e sai dela pelas regras de sempre (mapa cirúrgico / MV).
# Agendada com o orçamento ainda não pago por inteiro (pedido de 23/12/2026):
# o agendamento rápido a partir do orçamento leva a guia para cá; quando o
# pagamento fecha (orçamento Finalizado), o sincronizar passa para a 14. Vale
# como Cirurgia Agendada para o MV (realizada, cancelada, suspensa) e para a
# trava do "Enviar para".
AGENDADA_PAGAMENTO = 44
NOME_AGENDADA_PAGAMENTO = "Cirurgia Agendada (Aguardando Pagamento)"
ETAPAS_TELA = ETAPAS + [(AGENDADA_PAGAMENTO, NOME_AGENDADA_PAGAMENTO), (AGENDADA, "Cirurgia Agendada")]
# Encerrada: aparece no quadro do Fluxo Particular, numa fase à parte.
ENCERRADAS = [(CANCELADA, "Cancelada")]
NOME = dict(ETAPAS_TELA + ENCERRADAS)
# Passagens à mão (Enviar para). As outras são da automação.
TRANSICOES = [(ORCAMENTO, 16), (AGUARDANDO, ORCAMENTO), (AGUARDANDO, 16), (LIBERADO, 16)]
# O "Enviar para" de uma guia particular nestas etapas usa só estas passagens
# (na 1 o Geral tem as do NEOH, que não servem aqui). Liberado (43) exige os
# dados completos do paciente.
PASSAGENS = {
    SOLICITACAO: [ORCAMENTO, LIBERADO, 16],
    ORCAMENTO: [SOLICITACAO, LIBERADO, 16],
    AGUARDANDO: [ORCAMENTO, LIBERADO, 16],
    LIBERADO: [16],
}
# Orçamento/Aguardando → Liberado à mão, sem pagamento: só o administrador
# (perfil 1), para liberar um card específico para agendar (23/12/2026).
SO_ADMIN = {(ORCAMENTO, LIBERADO), (AGUARDANDO, LIBERADO)}


def eh_admin():
    try:
        from flask import session
        return int(session.get("perfil_id") or 0) == 1
    except Exception:
        return False


def passagens_da_sessao():
    """PASSAGENS sem as que só o administrador faz, para quem não é."""
    adm = eh_admin()
    return {de: [p for p in l if adm or (de, p) not in SO_ADMIN] for de, l in PASSAGENS.items()}
LINK_DIAS = 7
# Agendamento rápido (como o NEOH faz no MV: aviso sem CD_PACIENTE, só nome,
# sexo, telefone e idade): de Solicitações direto, ou de Liberado. A guia vai
# para Cirurgia Agendada (14) pelo /cirurgia/inserir.
AGENDA_RAPIDO_DE = (SOLICITACAO, LIBERADO)
# Com o orçamento feito (Orçamento com orçamento ativo, ou Aguardando pagamento)
# também agenda, pago ou não (23/12/2026): destino_agendamento escolhe a etapa.
# Aguardando pagamento com algum valor já pago (entrada, sinal) também agenda
# (pedido de 23/12/2026): pode_agendar_rapido.
# Procedimento da guia até o orçamento/agendamento definir o real: a guia do
# SGI precisa de ao menos uma linha, e o agendamento liga cada linha a uma
# cirurgia do MV (tela Agendar cirurgia).
PROC_ID, PROC_NOME = "ORCPART", "A DEFINIR (ORÇAMENTO PARTICULAR)"
# A trava de lateralidade (app/utils/lateralidade.py) barra mover guia com linha
# sem lado; a linha provisória não tem lado — o real vem com o procedimento.
LADO_A_DEFINIR = "NAO SE APLICA"

CAMPOS = [  # (campo, rótulo, obrigatório)
    ("NomeCompleto", "Nome completo", True),
    ("Nascimento", "Data de nascimento", True),
    ("RG", "RG", True),
    ("CPF", "CPF", True),
    ("NomeMae", "Nome da mãe", True),
    ("Endereco", "Endereço", True),
    ("CEP", "CEP", True),
    ("Email", "E-mail", False),
]

_PRONTO = False


def garantir(cur=None):
    """Tabela, etapas e passagens. Uma vez por processo."""
    global _PRONTO
    if _PRONTO:
        return
    proprio = cur is None
    if proprio:
        conn = get_mysql_connection()
        cur = conn.cursor()
    try:
        cur.execute("""CREATE TABLE IF NOT EXISTS particular_geral (
            SolicitacaoID VARCHAR(20) NOT NULL PRIMARY KEY,
            NomeCompleto  VARCHAR(255) NULL,
            Nascimento    DATE NULL,
            RG            VARCHAR(30) NULL,
            CPF           VARCHAR(11) NULL,
            NomeMae       VARCHAR(255) NULL,
            Endereco      VARCHAR(400) NULL,
            CEP           VARCHAR(8) NULL,
            Email         VARCHAR(200) NULL,
            MedicoDigitado TINYINT(1) NOT NULL DEFAULT 0,
            CriadoPor     VARCHAR(150) NULL,
            CriadoEm      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            DadosEm       DATETIME NULL,
            DadosPor      VARCHAR(150) NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
        # Link para o paciente preencher os dados: guarda só o hash do token.
        cur.execute("""CREATE TABLE IF NOT EXISTS particular_link (
            TokenHash     CHAR(64) NOT NULL PRIMARY KEY,
            SolicitacaoID VARCHAR(20) NOT NULL,
            CriadoEm      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CriadoPor     VARCHAR(150) NULL,
            ExpiraEm      DATETIME NOT NULL,
            UsadoEm       DATETIME NULL,
            KEY ix_sid (SolicitacaoID)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
        try:   # sexo: exigido para cadastrar o paciente no MV (Completar dados)
            cur.execute("ALTER TABLE particular_geral ADD COLUMN Sexo CHAR(1) NULL")
        except Exception:
            pass   # já existe
        # Contato do médico (consultório/secretária) no cadastro da guia, ao lado
        # do telefone do paciente (solicitacoes.PacienteTelefone). 23/12/2026.
        for col in ("ContatoMedicoTelefone VARCHAR(30) NULL", "ContatoMedicoNome VARCHAR(150) NULL"):
            try:
                cur.execute(f"ALTER TABLE particular_geral ADD COLUMN {col}")
            except Exception:
                pass   # já existe
        for sid, nome in ETAPAS + [(AGENDADA_PAGAMENTO, NOME_AGENDADA_PAGAMENTO)]:
            if sid == SOLICITACAO:
                continue
            cur.execute("""INSERT IGNORE INTO statusautorizacao (StatusID, StatusNome, Ativo, StatusCategoria)
                           VALUES (%s, %s, 1, 'cirurgia')""", (sid, nome))
        from app.utils import fluxo_geral
        fluxo_geral.garantir(cur)
        for de, para in TRANSICOES:
            cur.execute("INSERT IGNORE INTO status_transicao_geral (StatusOrigemID, StatusDestinoID) "
                        "VALUES (%s, %s)", (de, para))
        # Guias lançadas antes da linha provisória ganhar o lado.
        cur.execute("""UPDATE solicitacoes s JOIN particular_geral p ON p.SolicitacaoID = s.SolicitacaoID
                          SET s.Lateralidade = %s
                        WHERE s.ProcedimentoID = %s AND (s.Lateralidade IS NULL OR TRIM(s.Lateralidade) = '')""",
                    (LADO_A_DEFINIR, PROC_ID))
        if proprio:
            conn.commit()
        _PRONTO = True
    except Exception as e:
        print(f"[PARTICULAR] garantir: {e}")
    finally:
        if proprio:
            cur.close()
            conn.close()


def _v(r, k, i=0):
    if r is None:
        return None
    return r.get(k) if isinstance(r, dict) else r[i]


def eh_particular(cur, sid):
    if not sid:
        return False
    garantir()
    cur.execute("SELECT 1 FROM particular_geral WHERE SolicitacaoID=%s", (sid,))
    return cur.fetchone() is not None


def so_digitos(t):
    return re.sub(r"\D", "", str(t or ""))


def cpf_valido(cpf):
    c = so_digitos(cpf)
    if len(c) != 11 or c == c[0] * 11:
        return False
    for n in (9, 10):
        soma = sum(int(c[i]) * (n + 1 - i) for i in range(n))
        dig = (soma * 10) % 11 % 10
        if dig != int(c[n]):
            return False
    return True


def etapa_atual(cur, sid):
    cur.execute("""SELECT StatusID FROM autorizacaostatushistorico WHERE SolicitacaoID=%s
                    ORDER BY Posicao DESC, StatusHistoricoID DESC LIMIT 1""", (sid,))
    return _v(cur.fetchone(), "StatusID")


def mover(cur, sid, para, comentario):
    """Move como a tela: histórico + autorizacao + agendamentos. Sem commit."""
    cur.execute("SELECT COALESCE(MAX(Posicao), 0) + 1 AS p FROM autorizacaostatushistorico "
                "WHERE SolicitacaoID=%s", (sid,))
    pos = _v(cur.fetchone(), "p") or 1
    comentario = (comentario or "")[:255]
    cur.execute("""INSERT INTO autorizacaostatushistorico (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                   VALUES (%s, %s, %s, NOW(), %s)""", (sid, para, comentario, pos))
    hist = cur.lastrowid
    cur.execute("SELECT AutorizacaoID FROM autorizacao WHERE SolicitacaoID=%s", (sid,))
    if cur.fetchone():
        cur.execute("""UPDATE autorizacao SET StatusHistoricoID=%s, StatusID=%s, DataRegistro=NOW(), Comentario=%s
                        WHERE SolicitacaoID=%s""", (hist, para, comentario, sid))
    else:
        cur.execute("""INSERT INTO autorizacao (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                       VALUES (%s, %s, %s, NOW(), %s)""", (sid, hist, para, comentario))
    cur.execute("UPDATE agendamentos SET StatusAgendamento=%s WHERE SolicitacaoID=%s",
                (NOME.get(para, ""), sid))
    _limpar_contadores()


def _limpar_contadores():
    try:
        from app.routes.autorizacao import limpar_contadores
        limpar_contadores()
    except Exception:
        pass


# --------------------------------------------------------------- criação

def criar(dados, usuario_id=None, usuario_nome=None):
    """Lança a solicitação particular. dados: paciente_id (MV, opcional),
    nome, telefone, medico_cod (MV, opcional), medico_nome.
    Devolve (SolicitacaoID, erro)."""
    garantir()
    nome = " ".join(str(dados.get("nome") or "").split()).upper()
    fone = str(dados.get("telefone") or "").strip()
    med_cod = dados.get("medico_cod")
    med_cod = int(med_cod) if str(med_cod or "").isdigit() else None
    med_nome = " ".join(str(dados.get("medico_nome") or "").split()).upper()
    # "123 · NOME (CRM)" do autocomplete: fica só o nome.
    med_nome = re.sub(r"^\d+\s*·\s*", "", med_nome)
    med_nome = re.sub(r"\s*\([^)]*\)\s*$", "", med_nome)
    pac = so_digitos(dados.get("paciente_id"))
    pac = pac.zfill(6) if pac else None
    med_fone = str(dados.get("contato_medico_telefone") or "").strip()[:30]
    med_contato = " ".join(str(dados.get("contato_medico_nome") or "").split())[:150]
    faltando = [r for r, v in (("nome do paciente", nome), ("telefone do paciente", len(so_digitos(fone)) >= 10),
                               ("médico", med_cod or med_nome),
                               ("telefone de contato do médico", len(so_digitos(med_fone)) >= 10)) if not v]
    if faltando:
        return None, "Preencha: " + ", ".join(faltando) + "."

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        conn.start_transaction()
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))
        cur.execute("SELECT ConvenioNome FROM convenios WHERE ConvenioCod=%s", (CONVENIO_PARTICULAR,))
        conv_nome = _v(cur.fetchone(), "ConvenioNome") or "PARTICULAR"
        cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED)) FROM solicitacoes
                        WHERE SolicitacaoID REGEXP '^E[0-9]+$' FOR UPDATE""")
        ultimo = cur.fetchone()[0] or 0
        # Guia excluída (Configurações › Exclusão de guias) não devolve o número:
        # pode ser incluída de volta, e os anexos dela usam o número no nome.
        try:
            cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoID, 2) AS UNSIGNED)) FROM solicitacoes_exclusoes
                            WHERE SolicitacaoID REGEXP '^E[0-9]+$'""")
            ultimo = max(ultimo, cur.fetchone()[0] or 0)
        except Exception:
            pass   # tabela ainda não criada
        sid = "E" + str(ultimo + 1).zfill(5)
        cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoProcedID, 2) AS UNSIGNED)) FROM solicitacoes
                        WHERE SolicitacaoProcedID REGEXP '^P[0-9]+$' FOR UPDATE""")
        proc = "P" + str((cur.fetchone()[0] or 0) + 1).zfill(5)
        cur.execute("""INSERT INTO solicitacoes (SolicitacaoID, SolicitacaoProcedID, DataSolicitacao, PacienteID,
                           PacienteNome, PacienteTelefone, ProcedimentoID, ProcedimentoNome, MedicoCod, MedicoNome,
                           ConvenioCod, ConvenioNome, EmpresaCod, EmpresaNome, Marca, CirurgiaISN, Lateralidade)
                       VALUES (%s, %s, NOW(), %s, %s, %s, %s, %s, %s, %s, %s, %s, 0, 'EXTERNO', %s, NULL, %s)""",
                    (sid, proc, pac, nome, fone, PROC_ID, PROC_NOME, med_cod, med_nome or None,
                     CONVENIO_PARTICULAR, conv_nome, MARCA, LADO_A_DEFINIR))
        coment = "Solicitação particular lançada no Fluxo Particular"
        cur.execute("""INSERT INTO autorizacaostatushistorico
                           (SolicitacaoID, StatusID, Comentario, PendenciaID, DataRegistro, Posicao, DuracaoAnteriorSegundos)
                       VALUES (%s, %s, %s, NULL, NOW(), 1, NULL)""", (sid, SOLICITACAO, coment))
        cur.execute("""INSERT INTO autorizacao (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                       VALUES (%s, %s, %s, NOW(), %s)""", (sid, cur.lastrowid, SOLICITACAO, coment))
        cur.execute("""INSERT INTO particular_geral (SolicitacaoID, NomeCompleto, MedicoDigitado, CriadoPor,
                                                     ContatoMedicoTelefone, ContatoMedicoNome)
                       VALUES (%s, %s, %s, %s, %s, %s)""", (sid, nome, 0 if med_cod else 1, (usuario_nome or "")[:150],
                                                         med_fone, med_contato or None))
        cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                       VALUES (%s, %s, 'Solicitacao', 'INSERT', %s, 'SGC')""",
                    (sid, usuario_id, f"Solicitação particular (Geral) {sid} criada por "
                                      f"{usuario_nome or 'Sistema'}" + ("" if pac else " · paciente sem cadastro no MV")))
        conn.commit()
        return sid, None
    except Exception as e:
        conn.rollback()
        print(f"[PARTICULAR] criar: {e}")
        return None, f"Erro ao lançar a solicitação: {e}"
    finally:
        cur.close()
        conn.close()


def salvar_contatos(sid, telefone_paciente, medico_telefone, medico_nome, usuario_id=None, usuario_nome=None):
    """Os dois contatos da guia: telefone do paciente e contato do médico.
    Devolve (ok, mensagem)."""
    fp_, fm = str(telefone_paciente or "").strip()[:30], str(medico_telefone or "").strip()[:30]
    nm = " ".join(str(medico_nome or "").split())[:150]
    falta = [r for r, v in (("telefone do paciente", fp_), ("telefone de contato do médico", fm)) if len(so_digitos(v)) < 10]
    if falta:
        return False, "Informe com DDD: " + ", ".join(falta) + "."
    garantir()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        d = ler(cur, sid)
        if not d:
            return False, f"A guia {sid} não é do Fluxo Particular."
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))
        cur.execute("UPDATE solicitacoes SET PacienteTelefone=%s WHERE SolicitacaoID=%s", (fp_, sid))
        cur.execute("UPDATE particular_geral SET ContatoMedicoTelefone=%s, ContatoMedicoNome=%s WHERE SolicitacaoID=%s",
                    (fm, nm or None, sid))
        antes = f"paciente {d.get('PacienteTelefone') or '—'}, médico {d.get('ContatoMedicoTelefone') or '—'}"
        cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                       VALUES (%s, %s, 'Solicitacao', 'UPDATE', %s, 'SGC')""",
                    (sid, usuario_id, f"Fluxo Particular: contatos alterados por {usuario_nome or 'Sistema'} "
                                      f"(antes: {antes}; agora: paciente {fp_}, médico {fm}{' · ' + nm if nm else ''})"[:1000]))
        conn.commit()
        return True, "Contatos salvos."
    except Exception as e:
        conn.rollback()
        print(f"[PARTICULAR] contatos {sid}: {e}")
        return False, "Não foi possível salvar os contatos agora."
    finally:
        cur.close()
        conn.close()


# --------------------------------------------------------------- dados do paciente

def ler(cur, sid):
    cur.execute("""SELECT p.*, s.PacienteID, s.PacienteNome, s.PacienteTelefone, s.MedicoCod, s.MedicoNome
                     FROM particular_geral p
                     JOIN solicitacoes s ON s.SolicitacaoID = p.SolicitacaoID
                    WHERE p.SolicitacaoID=%s LIMIT 1""", (sid,))
    r = cur.fetchone()
    if r is None:
        return None
    if not isinstance(r, dict):
        r = dict(zip([d[0] for d in cur.description], r))
    return r


def faltando(d):
    """Rótulos dos dados obrigatórios que faltam."""
    if not d:
        return [r for _c, r, ob in CAMPOS if ob]
    return [r for c, r, ob in CAMPOS if ob and not d.get(c)]


def prefill_mv(paciente_id):
    """Dados do cadastro do MV, para começar o formulário preenchido."""
    try:
        if not so_digitos(paciente_id):
            return {}
        from app.utils import mv_lookups
        det = mv_lookups.paciente_detalhe(int(so_digitos(paciente_id))) or {}
    except Exception as e:
        print(f"[PARTICULAR] cadastro do MV: {e}")
        return {}
    nasc = None
    if det.get("Nascimento"):
        try:
            nasc = datetime.strptime(det["Nascimento"], "%d/%m/%Y").date()
        except ValueError:
            nasc = None
    end = ", ".join(x for x in (det.get("Endereco"), det.get("Bairro")) if x)
    return {"NomeCompleto": det.get("Nome") or "", "Nascimento": nasc, "CPF": so_digitos(det.get("CPF")),
            "NomeMae": det.get("Mae") or "", "Endereco": end, "CEP": so_digitos(det.get("CEP")),
            "Email": det.get("Email") or "",
            "Sexo": {"Masculino": "M", "Feminino": "F"}.get(det.get("Sexo") or "", "")}


def valores_iniciais(atual):
    """O formulário começa com o que o sistema já tem: o cadastro da guia, o
    nome da solicitação e, para paciente do MV, o cadastro de lá no que faltar."""
    atual = atual or {}
    valores = {c: atual.get(c) for c, _r, _o in CAMPOS}
    valores["Sexo"] = atual.get("Sexo") or ""
    if not valores.get("NomeCompleto"):
        valores["NomeCompleto"] = atual.get("PacienteNome")
    if atual.get("PacienteID") and faltando(atual):
        for c, v in prefill_mv(atual["PacienteID"]).items():
            if v and not valores.get(c):
                valores[c] = v
    if valores.get("Nascimento") and hasattr(valores["Nascimento"], "isoformat"):
        valores["Nascimento"] = valores["Nascimento"].isoformat()
    return {c: ("" if v is None else v) for c, v in valores.items()}


def validar(form, parcial=False):
    """form → (dados normalizados, erros). parcial (equipe, Completar dados): só o nome é
    exigido; o que faltar continua barrando orçamento/liberação (faltando)."""
    g = lambda k: " ".join(str(form.get(k) or "").split())
    d = {"NomeCompleto": g("NomeCompleto").upper(), "RG": g("RG").upper(), "CPF": so_digitos(form.get("CPF")),
         "NomeMae": g("NomeMae").upper(), "Endereco": g("Endereco"), "CEP": so_digitos(form.get("CEP")),
         "Email": g("Email").lower(), "Sexo": (g("Sexo").upper()[:1] if g("Sexo").upper()[:1] in ("M", "F") else None)}
    erros = []
    try:
        d["Nascimento"] = datetime.strptime(g("Nascimento"), "%Y-%m-%d").date() if g("Nascimento") else None
    except ValueError:
        d["Nascimento"] = None
        erros.append("Data de nascimento inválida.")
    for c, r, ob in CAMPOS:
        if ob and (not parcial or c == "NomeCompleto") and not d.get(c) and not (c == "Nascimento" and erros):
            erros.append(f"Informe {r.lower()}.")
    if d["Nascimento"] and not (date(1900, 1, 1) <= d["Nascimento"] <= date.today()):
        erros.append("Data de nascimento fora do intervalo.")
    if d["CPF"] and not cpf_valido(d["CPF"]):
        erros.append("CPF inválido.")
    if d["CEP"] and len(d["CEP"]) != 8:
        erros.append("CEP deve ter 8 dígitos.")
    if d["Email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", d["Email"]):
        erros.append("E-mail inválido.")
    return d, erros


def salvar_dados(sid, d, usuario_id=None, usuario_nome=None, pelo_paciente=False, ligar_cpf=True):
    """Grava os dados completos. O nome completo vai também para a guia; com
    CPF de um paciente só no MV e a guia sem prontuário, liga o prontuário.
    Devolve mensagem extra (ou None)."""
    garantir()   # coluna Sexo
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    extra = None
    try:
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))
        cur.execute("""UPDATE particular_geral SET NomeCompleto=%s, Nascimento=%s, RG=%s, CPF=%s, NomeMae=%s,
                              Endereco=%s, CEP=%s, Email=%s, Sexo=COALESCE(%s, Sexo), DadosEm=NOW(), DadosPor=%s
                        WHERE SolicitacaoID=%s""",
                    (d["NomeCompleto"], d["Nascimento"], d["RG"], d["CPF"], d["NomeMae"], d["Endereco"][:400],
                     d["CEP"], d["Email"] or None, d.get("Sexo"), (usuario_nome or "")[:150], sid))
        cur.execute("UPDATE solicitacoes SET PacienteNome=%s WHERE SolicitacaoID=%s", (d["NomeCompleto"], sid))
        try:   # o nome provisório do paciente sem cadastro (vai no aviso) acompanha a correção
            from app.utils import paciente_sem_cadastro as _psc
            _psc.atualizar_nome(cur, sid, d["NomeCompleto"])
        except Exception as e:
            print(f"[PARTICULAR] nome do sem cadastro de {sid}: {e}")
        cur.execute("SELECT MAX(PacienteID) AS p FROM solicitacoes WHERE SolicitacaoID=%s", (sid,))
        # Completar dados (equipe) decide antes pelo plano_prontuario: ligar_cpf=False.
        if not (cur.fetchone() or {}).get("p") and d["CPF"] and ligar_cpf:
            try:
                from app.utils import mv_lookups
                achados = mv_lookups.paciente_por_cpf(d["CPF"])
            except Exception as e:
                print(f"[PARTICULAR] CPF no MV: {e}")
                achados = []
            if len(achados) == 1:
                pac = str(achados[0]["PacienteID"]).zfill(6)
                cur.execute("UPDATE solicitacoes SET PacienteID=%s WHERE SolicitacaoID=%s", (pac, sid))
                from app.utils import paciente_sem_cadastro as _psc
                _psc.ligar_prontuario(cur, sid, pac, d["NomeCompleto"])
                extra = f"Paciente achado no MV pelo CPF: prontuário {pac} ligado à guia."
        cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                       VALUES (%s, %s, 'Solicitacao', 'UPDATE', %s, 'SGC')""",
                    (sid, usuario_id, ("Dados do paciente preenchidos pelo próprio paciente (link)"
                                       if pelo_paciente else
                                       f"Dados do paciente atualizados por {usuario_nome or 'Usuário'}")
                                      + " no Fluxo Particular" + (f" · {extra}" if extra else "")))
        conn.commit()
        return extra
    finally:
        cur.close()
        conn.close()


def salvar_nome(sid, nome, usuario_id=None, usuario_nome=None):
    """Corrige só o nome do paciente (Completar dados, sem exigir os demais campos).
    Vale para a guia, o cadastro do Fluxo Particular e o nome provisório do
    paciente sem cadastro; aviso no MV ainda sem paciente leva o nome novo.
    Não mexe no cadastro do paciente no MV. Devolve (ok, mensagem)."""
    nome = " ".join(str(nome or "").split()).upper()[:255]
    if len(nome) < 3:
        return False, "Informe o nome completo."
    garantir()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT MAX(PacienteNome) AS n, MAX(PacienteID) AS p FROM solicitacoes WHERE SolicitacaoID=%s", (sid,))
        r = cur.fetchone() or {}
        antes = r.get("n") or ""
        if antes.strip().upper() == nome:
            return True, "O nome já estava assim."
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))
        cur.execute("UPDATE particular_geral SET NomeCompleto=%s WHERE SolicitacaoID=%s", (nome, sid))
        cur.execute("UPDATE solicitacoes SET PacienteNome=%s WHERE SolicitacaoID=%s", (nome, sid))
        from app.utils import paciente_sem_cadastro as _psc
        _psc.atualizar_nome(cur, sid, nome)
        psc = _psc.ler(cur, sid)
        extra = ""
        if psc and psc.get("CdAviso") and not psc.get("CdPacienteMV") and not str(r.get("p") or "").strip():
            try:
                from conexao_mv import get_mv_connection
                mc = get_mv_connection()
                mcur = mc.cursor()
                try:
                    mcur.execute("""UPDATE DBAMV.AVISO_CIRURGIA SET NM_PACIENTE = :n
                                     WHERE CD_AVISO_CIRURGIA = :a AND CD_PACIENTE IS NULL""",
                                 n=nome[:60], a=int(psc["CdAviso"]))
                    if mcur.rowcount:
                        extra = f" Aviso {psc['CdAviso']} do MV atualizado."
                    mc.commit()
                finally:
                    mcur.close()
                    mc.close()
            except Exception as e:
                print(f"[PARTICULAR] nome no aviso de {sid}: {e}")
                extra = f" Atenção: o aviso {psc['CdAviso']} do MV não foi atualizado ({str(e).splitlines()[0]})."
        elif str(r.get("p") or "").strip():
            extra = " O cadastro do paciente no MV não foi alterado."
        cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                       VALUES (%s, %s, 'Solicitacao', 'UPDATE', %s, 'SGC')""",
                    (sid, usuario_id, f"Nome do paciente corrigido por {usuario_nome or 'Usuário'} no Fluxo Particular "
                                      f"(antes: {antes or '—'}; agora: {nome}).{extra}"[:1000]))
        conn.commit()
        return True, "Nome do paciente atualizado." + extra
    finally:
        cur.close()
        conn.close()


# ------------------------------------------- prontuário do MV pelo CPF (Completar dados)

def pacientes_mv_por_cpf(cpf, limite=5):
    """Pacientes do MV com o CPF, com o cadastro para completar o formulário."""
    from app.utils import mv_lookups
    saida = []
    for p in mv_lookups.paciente_por_cpf(cpf)[:limite]:
        det = mv_lookups.paciente_detalhe(p["PacienteID"]) or {}
        nasc = ""
        if det.get("Nascimento"):
            try:
                nasc = datetime.strptime(det["Nascimento"], "%d/%m/%Y").date().isoformat()
            except ValueError:
                nasc = ""
        end = ", ".join(x for x in (det.get("Logradouro"), det.get("Numero"), det.get("Bairro")) if x)
        saida.append({"PacienteID": str(p["PacienteID"]).zfill(6), "Nome": det.get("Nome") or p["PacienteNome"],
                      "Nascimento": nasc, "NascimentoBR": det.get("Nascimento") or p.get("PacienteNascimento") or "",
                      "Mae": det.get("Mae") or "", "CEP": so_digitos(det.get("CEP")), "Endereco": end,
                      "Email": det.get("Email") or "",
                      "Sexo": {"Masculino": "M", "Feminino": "F"}.get(det.get("Sexo") or "", ""),
                      "Ativo": det.get("Ativo", True)})
    return saida


def _endereco_partes(d, form):
    """Rua, número, bairro e IBGE para o cadastro do MV. O formulário tem um campo
    só ("RUA, NÚMERO, BAIRRO, CIDADE - UF", montado pelo CEP); o JS do CEP guarda
    rua/bairro/IBGE do ViaCEP em campos escondidos. Sem eles, pergunta ao ViaCEP."""
    partes = [x.strip() for x in (d.get("Endereco") or "").split(",")]
    rua = (form.get("cep_logradouro") or "").strip() or (partes[0] if partes else "")
    bairro = (form.get("cep_bairro") or "").strip() or (partes[2] if len(partes) > 2 else "")
    ibge = so_digitos(form.get("cep_ibge"))
    numero = so_digitos(partes[1]) if len(partes) > 1 else ""
    if not numero:
        m = re.search(r"\b(\d{1,6})\b", d.get("Endereco") or "")
        numero = m.group(1) if m else ""
    if (not ibge or not rua) and len(d.get("CEP") or "") == 8:
        try:
            import json
            import urllib.request
            with urllib.request.urlopen(f"https://viacep.com.br/ws/{d['CEP']}/json/", timeout=5) as resp:
                j = json.loads(resp.read().decode("utf-8"))
            if not j.get("erro"):
                ibge = ibge or so_digitos(j.get("ibge"))
                rua = rua or (j.get("logradouro") or "").strip()
                bairro = bairro or (j.get("bairro") or "").strip()
        except Exception as e:
            print(f"[PARTICULAR] ViaCEP: {type(e).__name__}")
    return rua, numero, bairro, ibge


def _dados_cadastro_mv(d, form, telefone):
    rua, numero, bairro, ibge = _endereco_partes(d, form)
    fone = so_digitos(telefone)
    if fone.startswith("55") and len(fone) > 11:
        fone = fone[2:]
    fone = fone.lstrip("0")
    return {"nome": d.get("NomeCompleto"), "nascimento": d["Nascimento"].strftime("%d/%m/%Y") if d.get("Nascimento") else "",
            "sexo": d.get("Sexo") or "", "cpf": d.get("CPF"), "ddd": fone[:2], "celular": fone[2:],
            "email": d.get("Email") or "", "mae": d.get("NomeMae"), "cep": d.get("CEP"), "endereco": rua,
            "numero": numero, "bairro": bairro, "ibge": ibge}


def plano_prontuario(sid, d, form):
    """Antes de salvar (guia sem prontuário): o que fazer com o paciente no MV.
    Devolve (plano, erro): plano = {"ligar": cd} | {"cadastrar": dados_mv} | None."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT MAX(PacienteID) AS p, MAX(PacienteTelefone) AS t FROM solicitacoes WHERE SolicitacaoID=%s", (sid,))
        r = cur.fetchone() or {}
    finally:
        cur.close()
        conn.close()
    if r.get("p") or not d.get("CPF"):
        return None, None
    try:
        from app.utils import mv_lookups
        achados = mv_lookups.paciente_por_cpf(d["CPF"])
    except Exception as e:
        return None, f"Não foi possível consultar o CPF no MV ({str(e).splitlines()[0]}). Tente de novo."
    ids = {str(a["PacienteID"]).zfill(6) for a in achados}
    escolha = so_digitos(form.get("paciente_mv"))
    if escolha:
        escolha = escolha.zfill(6)
        if escolha not in ids:
            return None, "O prontuário escolhido não tem este CPF no MV."
        return {"ligar": escolha}, None
    if form.get("paciente_mv") != "novo":
        if len(ids) == 1:
            return {"ligar": next(iter(ids))}, None
        if len(ids) > 1:
            return None, "Há mais de um paciente com este CPF no MV: escolha o prontuário."
    from app.utils import mv_cadastro
    dados_mv = _dados_cadastro_mv(d, form, r.get("t"))
    _l, erro = mv_cadastro._valida(dados_mv)
    if erro:
        return None, "Para cadastrar o paciente no MV: " + erro
    return {"cadastrar": dados_mv}, None


def executar_prontuario(sid, plano, usuario_id=None, usuario_nome=None):
    """Liga o prontuário à guia ou cadastra o paciente no MV e liga. Devolve a mensagem."""
    if not plano:
        return None
    if plano.get("cadastrar"):
        from app.utils import mv_cadastro
        pac, erro = mv_cadastro.registrar(plano["cadastrar"])
        if erro:
            return f"Atenção: o paciente não foi cadastrado no MV ({erro}). A guia segue sem prontuário."
        if not pac.get("gravado") or not pac.get("cd_paciente"):
            return pac.get("aviso") or "Cadastro no MV não gravado."
        cd, msg = str(pac["cd_paciente"]).zfill(6), f"Paciente cadastrado no MV: prontuário {str(pac['cd_paciente']).zfill(6)} ligado à guia."
    else:
        cd, msg = plano["ligar"], f"Prontuário {plano['ligar']} do MV ligado à guia."
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))
        cur.execute("UPDATE solicitacoes SET PacienteID=%s WHERE SolicitacaoID=%s AND (PacienteID IS NULL OR PacienteID='')", (cd, sid))
        from app.utils import paciente_sem_cadastro as _psc
        _psc.ligar_prontuario(cur, sid, cd)
        cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                       VALUES (%s, %s, 'Solicitacao', 'UPDATE', %s, 'SGC')""",
                    (sid, usuario_id, f"{msg} ({usuario_nome or 'Usuário'}, Completar dados do Fluxo Particular)"))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return msg


def anexar_comprovante(sid, arquivo, numero_orcamento, usuario_id=None, usuario_nome=None):
    """Guarda o comprovante da liberação do desconto nos anexos da guia.
    Devolve o AnexoSolicitacaoID."""
    from app.routes import anexos as an
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT MAX(PacienteID) FROM solicitacoes WHERE SolicitacaoID=%s", (sid,))
        pac = (cur.fetchone() or [None])[0] or "SEM_CADASTRO"
        pasta = an.build_unc_dest(pac, sid)
        an.makedirs_safe(pasta)
        nome = an._nome_padrao("COMPROVANTE DESCONTO ORCAMENTO " + str(numero_orcamento), sid,
                               an._paciente_da_guia(cur, sid))
        ext = os.path.splitext(arquivo.filename)[1]
        destino = an.ensure_unique_path(pasta / an._arquivo_padrao(nome, ext))
        arquivo.save(an.caminho_local(destino))
        anexo_id = f"{sid}-{int(time.time())}-desc"
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))
        cur.execute("""INSERT INTO anexossolicitacao (AnexoSolicitacaoID, AnexoNome, TipoAnexoID, CaminhoAnexo, DataAnexo)
                       VALUES (%s, %s, NULL, %s, NOW())""", (anexo_id, nome, str(destino)))
        cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                       VALUES (%s, %s, 'Anexo', 'INSERIR', %s, 'SGC')""",
                    (sid, usuario_id, f"Comprovante da liberação do desconto do orçamento {numero_orcamento} "
                                      f"anexado por {usuario_nome or 'Usuário'}"))
        conn.commit()
        return anexo_id
    finally:
        cur.close()
        conn.close()


# --------------------------------------------------------------- orçamento → etapa

def _orcamentos(cur, sid):
    cur.execute("""SELECT NumeroMV, Status, ValorTotal FROM orcamentos_gerados
                    WHERE SolicitacaoID=%s AND Status <> 'Cancelado' ORDER BY NumeroMV DESC""", (sid,))
    return cur.fetchall()


ENTRADA_PCT = 30


def entrada_paga(total, pago):
    """A entrada mínima (30% do orçamento) já foi paga?"""
    total, pago = float(total or 0), float(pago or 0)
    return pago > 0.009 and pago >= total * ENTRADA_PCT / 100 - 0.01


def pct_pago(total, pago):
    """Percentual do orçamento já pago (0–100, inteiro arredondado para baixo
    para não mostrar 100% com centavos faltando)."""
    total, pago = float(total or 0), float(pago or 0)
    if total <= 0.004:
        return 100
    return max(0, min(100, int(pago * 100 / total + 1e-9)))


def _pago_txt(o):
    if o.get("_entrada"):
        total = float(o["ValorTotal"] or 0)
        falta = total - o["_entrada"]
        br = lambda v: f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return (f"Orçamento {o['NumeroMV']}: pago em parte R$ {br(o['_entrada'])} de R$ {br(total)} "
                f"({pct_pago(total, o['_entrada'])}%), falta R$ {br(falta)}")
    return f"Orçamento {o['NumeroMV']} pago"


def completar_pelo_caixa(cur, sid, origem="caixa"):
    """Guia paga no caixa com o prontuário escolhido lá: liga o prontuário à
    guia (se ela ainda não tem) e preenche com o cadastro do MV os dados que
    faltam (não troca o que já foi digitado). Também usada quando a recepção
    liga o paciente ao aviso no MV (origem="recepção", paciente_sem_cadastro).
    Devolve True se mudou algo."""
    d = ler(cur, sid)
    if not d:
        return False
    pac = so_digitos(d.get("PacienteID"))
    mudou = []
    if not pac:
        cur.execute("""SELECT c.PacienteID FROM creditos_pacientes c
                         JOIN orcamentos_gerados o ON o.NumeroMV = c.NumeroMV
                        WHERE o.SolicitacaoID = %s AND o.Status <> 'Cancelado'
                          AND c.Status <> 'Cancelado' AND c.PacienteID IS NOT NULL
                        ORDER BY (c.Status = 'Pago') DESC, c.CreditoID DESC LIMIT 1""", (sid,))
        r = cur.fetchone()
        r = (r["PacienteID"] if isinstance(r, dict) else r[0]) if r else None
        if not r:
            return False
        pac = str(int(r)).zfill(6)
        cur.execute("UPDATE solicitacoes SET PacienteID=%s WHERE SolicitacaoID=%s AND (PacienteID IS NULL OR PacienteID='')",
                    (pac, sid))
        mudou.append(f"prontuário {pac} (escolhido no caixa) ligado à guia")
    if faltando(d) or len((d.get("NomeCompleto") or "").split()) < 2:
        mv = prefill_mv(pac)
        try:
            from app.utils import mv_lookups
            rg = (mv_lookups.paciente_detalhe(int(pac)) or {}).get("RG")
            if rg:
                mv["RG"] = rg
        except Exception:
            pass
        novos = {c: v for c, v in mv.items() if v and not d.get(c)
                 and c in ("NomeCompleto", "Nascimento", "RG", "CPF", "NomeMae", "Endereco", "CEP", "Email", "Sexo")}
        # nome só com o primeiro nome (guia aberta às pressas): vale o nome completo do MV
        atual_nome, nome_mv = (d.get("NomeCompleto") or "").strip().upper(), (mv.get("NomeCompleto") or "").strip().upper()
        if atual_nome and nome_mv and nome_mv != atual_nome and nome_mv.startswith(atual_nome + " "):
            novos["NomeCompleto"] = nome_mv
        if novos:
            cur.execute("UPDATE particular_geral SET " + ", ".join(f"{c}=%s" for c in novos)
                        + ", DadosEm=NOW(), DadosPor=%s WHERE SolicitacaoID=%s",
                        list(novos.values()) + [f"Cadastro do MV ({origem})", sid])
            if novos.get("NomeCompleto"):
                cur.execute("UPDATE solicitacoes SET PacienteNome=%s WHERE SolicitacaoID=%s", (novos["NomeCompleto"], sid))
            rot = dict((c, r_) for c, r_, _o in CAMPOS)
            mudou.append("dados completados com o cadastro do MV: " + ", ".join(rot.get(c, c) for c in novos))
    if not mudou:
        return False
    falta = faltando(ler(cur, sid))
    cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                   VALUES (%s, 0, 'Solicitacao', 'UPDATE', %s, 'SGC')""",
                (sid, ("Fluxo Particular: " + "; ".join(mudou)
                       + (f". Ainda falta: {', '.join(falta)}" if falta else ". Cadastro completo"))[:1000]))
    return True


_tela_trava = threading.Lock()
_tela_ultima = 0.0
TELA_MIN_SEG = int(os.getenv("SGC_PARTICULAR_TELA_SEG", "60"))


def sincronizar_da_tela():
    """O sincronizar que a tela do Fluxo Particular chama ao abrir.

    Lê o MV (contratos de adiantamento, ~2-3 s), então não roda a cada
    abertura: no máximo uma vez a cada TELA_MIN_SEG e uma por vez. Quem abre a
    tela enquanto outra pessoa já está sincronizando não espera nem segura
    conexão do MV — em 23/12/2026 as aberturas em sequência esgotaram o pool
    do MV (DPY-4005) e travaram mapa, quimio e as automações por 3 min. O
    verificador de 5 min e o do caixa continuam iguais."""
    global _tela_ultima
    if time.time() - _tela_ultima < TELA_MIN_SEG:
        return False
    if not _tela_trava.acquire(blocking=False):
        return False
    try:
        sincronizar()
        return True
    finally:
        _tela_ultima = time.time()
        _tela_trava.release()


def sincronizar(sid=None, ligar_pagamentos=True):
    """Leva cada guia particular à etapa que o orçamento dela pede.
    Devolve [(sid, de, para)]."""
    garantir()
    from app.utils import orcamento_credito as oc
    if ligar_pagamentos:
        try:
            oc.vincular_pagamentos_mv()
            oc.sincronizar_status()
        except Exception as e:
            print(f"[PARTICULAR] pagamentos do MV: {e}")
    oc.garantir_tabelas()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    movidas = []
    try:
        try:
            oc.finalizar_pagos(cur)
            conn.commit()
        except Exception as e:
            print(f"[PARTICULAR] finalizar pagos: {e}")
        sql = """SELECT p.SolicitacaoID, a.StatusID FROM particular_geral p
                   JOIN autorizacao a ON a.SolicitacaoID = p.SolicitacaoID
                  WHERE a.StatusID IN (%s, %s, %s, %s)""" % (SOLICITACAO, ORCAMENTO, AGUARDANDO, AGENDADA_PAGAMENTO)
        args = ()
        if sid:
            sql += " AND p.SolicitacaoID = %s"
            args = (sid,)
        cur.execute(sql, args)
        for g in cur.fetchall():
            s = g["SolicitacaoID"]
            de = etapa_atual(cur, s)
            if de == AGENDADA_PAGAMENTO:
                # Agendada aguardando pagamento: pagou por inteiro → Cirurgia Agendada.
                quitado, txt = situacao_pagamento(cur, s)
                if quitado and _orcamentos(cur, s):
                    cur.execute("SET @usuario_id = 0")
                    mover(cur, s, AGENDADA, f"{txt[:1].upper()}{txt[1:]}: Cirurgia Agendada")
                    conn.commit()
                    movidas.append((s, de, AGENDADA))
                    print(f"[PARTICULAR] {s}: {de} → {AGENDADA} ({txt})")
                continue
            orcs = _orcamentos(cur, s)
            pagos = [o for o in orcs if o["Status"] == oc.FINALIZADO]
            ativos = [o for o in orcs if o["Status"] == "Ativo"]
            # Pago em parte (qualquer valor, 23/12/2026; antes só com a entrada
            # de 30%) também libera para agendar: o card de Liberado mostra o
            # percentual pago e o que falta, e a etapa tem filtro por pagamento.
            ja = oc.pagos_por_orcamento(cur, [o["NumeroMV"] for o in ativos])
            for o in ativos:
                if o not in pagos and ja.get(o["NumeroMV"], 0) > 0.009:
                    o["_entrada"] = ja.get(o["NumeroMV"], 0)
                    pagos.append(o)
            cortesia = [o for o in ativos if float(o["ValorTotal"] or 0) <= 0.004]
            if de not in (SOLICITACAO, ORCAMENTO, AGUARDANDO):
                continue
            # Os dados completos são exigidos para liberar. Prontuário escolhido
            # no caixa para pagar (guia sem prontuário): liga à guia e completa
            # com o cadastro do MV o que faltar; sem isso, espera em Aguardando.
            if pagos:
                try:
                    if completar_pelo_caixa(cur, s):
                        conn.commit()
                except Exception as e:
                    conn.rollback()
                    print(f"[PARTICULAR] {s}: prontuário do caixa: {e}")
            completo = not faltando(ler(cur, s))
            para, coment = None, None
            if de in (SOLICITACAO, ORCAMENTO) and (pagos or cortesia) and completo:
                o = (pagos or cortesia)[0]
                para, coment = LIBERADO, (_pago_txt(o) if pagos
                                          else f"Orçamento {o['NumeroMV']} em cortesia (sem valor a pagar)")
            elif de in (SOLICITACAO, ORCAMENTO) and (ativos or pagos):
                o = (ativos or pagos)[0]
                para, coment = AGUARDANDO, (f"Orçamento {o['NumeroMV']} criado: aguardando o pagamento" if not pagos
                                            else f"Orçamento {o['NumeroMV']} pago: faltam os dados do paciente para liberar")
            elif de == AGUARDANDO and (pagos or cortesia) and completo:
                o = (pagos or cortesia)[0]
                para, coment = LIBERADO, (f"{_pago_txt(o)}: liberado para agendamento" if pagos
                                          else f"Orçamento {o['NumeroMV']} em cortesia: liberado para agendamento")
            elif de == AGUARDANDO and not orcs:
                para, coment = ORCAMENTO, "O orçamento foi cancelado: a guia volta para Orçamento"
            if para:
                cur.execute("SET @usuario_id = 0")
                mover(cur, s, para, coment)
                conn.commit()
                movidas.append((s, de, para))
                print(f"[PARTICULAR] {s}: {de} → {para} ({coment})")
    except Exception as e:
        conn.rollback()
        print(f"[PARTICULAR] sincronizar: {e}")
    finally:
        cur.close()
        conn.close()
    return movidas


def enriquecer(cards):
    """Dados do Fluxo Particular em cada card (cadastro completo, orçamentos)."""
    sids = [c["SolicitacaoID"] for c in cards if isinstance(c, dict) and c.get("SolicitacaoID")]
    if not sids:
        return
    garantir()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        marcas = ",".join(["%s"] * len(sids))
        cur.execute(f"""SELECT p.*, (SELECT MAX(s.PacienteTelefone) FROM solicitacoes s WHERE s.SolicitacaoID = p.SolicitacaoID) AS PacienteTelefone
                          FROM particular_geral p WHERE p.SolicitacaoID IN ({marcas})""", sids)
        dados = {r["SolicitacaoID"]: r for r in cur.fetchall()}
        try:
            cur.execute(f"""SELECT SolicitacaoID, NumeroMV, Status, ValorTotal, DescontoStatus, ValorBruto,
                                   ValorComDesconto FROM orcamentos_gerados
                             WHERE SolicitacaoID IN ({marcas}) AND Status <> 'Cancelado'
                             ORDER BY NumeroMV DESC""", sids)
            orcs = {}
            for r in cur.fetchall():
                orcs.setdefault(r["SolicitacaoID"], []).append(r)
            from app.utils import orcamento_credito as oc
            ja = oc.pagos_por_orcamento(cur, [o["NumeroMV"] for l in orcs.values() for o in l])
            for l in orcs.values():
                for o in l:
                    o["Pago"] = ja.get(o["NumeroMV"], 0)
                    o["Falta"] = max(0.0, float(o["ValorTotal"] or 0) - o["Pago"])
                    o["Entrada"] = o["Status"] != "Finalizado" and entrada_paga(o["ValorTotal"], o["Pago"])
                    o["PctPago"] = pct_pago(o["ValorTotal"], o["Pago"])
        except Exception:
            orcs = {}
        cur.execute(f"""SELECT SolicitacaoID, MAX(ExpiraEm) AS ExpiraEm FROM particular_link
                         WHERE SolicitacaoID IN ({marcas}) AND UsadoEm IS NULL AND ExpiraEm > NOW()
                         GROUP BY SolicitacaoID""", sids)
        links = {r["SolicitacaoID"]: r["ExpiraEm"] for r in cur.fetchall()}
    finally:
        cur.close()
        conn.close()
    for c in cards:
        d = dados.get(c.get("SolicitacaoID"))
        if d is None:
            continue
        lista = orcs.get(c["SolicitacaoID"], [])
        falta = faltando(d)
        c["Particular"] = {"faltando": falta, "orcamentos": lista,
                           "medico_digitado": bool(d.get("MedicoDigitado")),
                           "fone_paciente": d.get("PacienteTelefone"),
                           "fone_medico": d.get("ContatoMedicoTelefone"),
                           "contato_medico": d.get("ContatoMedicoNome"),
                           "desconto_pendente": any(o.get("DescontoStatus") == "Pendente" and o["Status"] == "Ativo" for o in lista),
                           "pago_algum": any((o.get("Pago") or 0) > 0.009 or o["Status"] == "Finalizado" for o in lista),
                           "pago_parcial": next(({"numero": o["NumeroMV"], "pago": o["Pago"], "falta": o["Falta"],
                                                  "total": float(o["ValorTotal"] or 0), "pct": o["PctPago"]}
                                                 for o in lista if o["Status"] == "Ativo" and (o.get("Pago") or 0) > 0.009), None),
                           "pago_sem_dados": bool(falta) and any(
                               o["Status"] == "Finalizado" or (o.get("Pago") or 0) > 0.009 or float(o["ValorTotal"] or 0) <= 0.004 for o in lista),
                           "link": links.get(c["SolicitacaoID"])}


# --------------------------------------------------------------- passagens à mão

def checar_passagem(cur, sid, de, para):
    """Para o mover_status: (aplica, mensagem de erro ou None). aplica=False →
    a guia não é particular nesta etapa e valem as regras de sempre."""
    if de not in PASSAGENS or not eh_particular(cur, sid):
        return False, None
    if para not in PASSAGENS[de]:
        return True, f"Não é permitido mover de '{NOME.get(de, de)}' para '{NOME.get(para, para)}' no Fluxo Particular"
    if (de, para) in SO_ADMIN and not eh_admin():
        return True, "Só o administrador libera para agendamento sem o pagamento do orçamento."
    # Liberar à mão vale com os dados básicos (pedido de 22/12/2026): os dados
    # completos só são exigidos quando a liberação vem do PAGAMENTO (sincronizar).
    return True, None


def liberar_pelo_admin(sid, motivo, usuario_id=None, usuario_nome=None):
    """Administrador libera um card de Orçamento/Aguardando para agendamento
    sem o pagamento (23/12/2026). Devolve (ok, mensagem)."""
    motivo = " ".join(str(motivo or "").split())
    if len(motivo) < 5:
        return False, "Escreva o motivo da liberação."
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        if not eh_particular(cur, sid):
            return False, f"A guia {sid} não é do Fluxo Particular."
        de = etapa_atual(cur, sid)
        if de not in (ORCAMENTO, AGUARDANDO):
            return False, "Só se libera assim uma guia em Orçamento ou Aguardando pagamento."
        coment = f"Liberado para agendamento pelo administrador {usuario_nome or ''} sem pagamento: {motivo}"
        cur.execute("SET @usuario_id = %s", (usuario_id or 0,))
        mover(cur, sid, LIBERADO, coment)
        cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                       VALUES (%s, %s, 'Autorizacao', 'UPDATE', %s, 'SGC')""",
                    (sid, usuario_id, f"Fluxo Particular: {NOME.get(de, de)} → Liberado para agendamento "
                                      f"pelo administrador {usuario_nome or ''} (sem pagamento). Motivo: {motivo}"[:1000]))
        conn.commit()
        _limpar_contadores()
        return True, f"Guia {sid} liberada para agendamento."
    except Exception as e:
        conn.rollback()
        print(f"[PARTICULAR] liberar pelo admin {sid}: {e}")
        return False, "Não foi possível liberar agora."
    finally:
        cur.close()
        conn.close()


# --------------------------------------------------------------- agendamento rápido

def pago_ate_agora(cur, sid):
    """Soma do que já foi pago nos orçamentos não cancelados da guia."""
    from app.utils import orcamento_credito as oc
    nums = [o["NumeroMV"] if isinstance(o, dict) else o[0] for o in _orcamentos(cur, sid)]
    return sum(oc.pagos_por_orcamento(cur, nums).values()) if nums else 0.0


def pode_agendar_rapido(cur, sid, etapa):
    """Agendamento rápido: de Solicitações ou Liberado, e a partir do orçamento
    feito (Aguardando pagamento, ou Orçamento que já tem orçamento ativo),
    pago ou não: destino_agendamento diz se vai para Cirurgia Agendada ou para
    Cirurgia Agendada (Aguardando Pagamento)."""
    if etapa in AGENDA_RAPIDO_DE or etapa == AGUARDANDO:
        return True
    return etapa == ORCAMENTO and bool(_orcamentos(cur, sid))


def situacao_pagamento(cur, sid):
    """(quitado, texto) dos orçamentos não cancelados da guia. Quitado: sem
    orçamento, algum Finalizado, em cortesia (sem valor) ou pago por inteiro."""
    from app.utils import orcamento_credito as oc
    orcs = [o if isinstance(o, dict) else {"NumeroMV": o[0], "Status": o[1], "ValorTotal": o[2]}
            for o in _orcamentos(cur, sid)]
    if not orcs:
        return True, ""
    ja = oc.pagos_por_orcamento(cur, [o["NumeroMV"] for o in orcs])
    br = lambda v: f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    for o in orcs:
        total, pago = float(o["ValorTotal"] or 0), float(ja.get(o["NumeroMV"], 0) or 0)
        if o["Status"] == oc.FINALIZADO or total <= 0.004 or pago >= total - 0.01:
            return True, f"orçamento {o['NumeroMV']} pago"
    o = next((o for o in orcs if o["Status"] == "Ativo"), orcs[0])
    total, pago = float(o["ValorTotal"] or 0), float(ja.get(o["NumeroMV"], 0) or 0)
    if pago > 0.009:
        return False, (f"orçamento {o['NumeroMV']} pago em parte: R$ {br(pago)} de R$ {br(total)}, "
                       f"falta R$ {br(total - pago)}")
    return False, f"orçamento {o['NumeroMV']} aguardando o pagamento de R$ {br(total)}"


def destino_agendamento(cur, sid):
    """(StatusID, nome, texto do pagamento) da guia particular ao criar o aviso."""
    quitado, txt = situacao_pagamento(cur, sid)
    if quitado:
        return AGENDADA, "Cirurgia Agendada", txt
    return AGENDADA_PAGAMENTO, NOME_AGENDADA_PAGAMENTO, txt


def preparar_agendamento(sid, usuario_nome=None):
    """Guia sem prontuário do MV: registra o paciente sem cadastro (nome,
    nascimento se houver, telefone, e-mail) para o aviso ir sem CD_PACIENTE,
    como o NEOH faz. O sexo é escolhido na tela de agendar (o aviso exige).
    Devolve True se a guia vai como sem cadastro."""
    from app.utils import paciente_sem_cadastro as psc
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        d = ler(cur, sid)
        if not d or d.get("PacienteID"):
            return False
        atual = psc.ler(cur, sid)
        nome = (d.get("NomeCompleto") or d.get("PacienteNome") or "").strip().upper()[:255]
        fone = so_digitos(d.get("PacienteTelefone"))[:30] or None
        if atual:
            # Mantém o que a equipe completou depois (nome, nascimento, telefone, e-mail).
            cur.execute("""UPDATE paciente_sem_cadastro
                              SET Nome=%s, Nascimento=COALESCE(%s, Nascimento), Telefone=COALESCE(%s, Telefone),
                                  Email=COALESCE(%s, Email)
                            WHERE SolicitacaoID=%s AND CdPacienteMV IS NULL""",
                        (nome, d.get("Nascimento"), fone, d.get("Email") or None, sid))
        else:
            cur.execute("""INSERT INTO paciente_sem_cadastro
                             (SolicitacaoID, Nome, Nascimento, Sexo, Telefone, Email, CriadoPor)
                           VALUES (%s, %s, %s, '', %s, %s, %s)""",
                        (sid, nome, d.get("Nascimento"), fone, d.get("Email") or None,
                         (usuario_nome or "")[:150] or None))
        conn.commit()
        return True
    finally:
        cur.close()
        conn.close()


# --------------------------------------------------------------- link para o paciente

def _hash(token):
    import hashlib
    return hashlib.sha256(str(token or "").encode()).hexdigest()


def gerar_link(sid, usuario_id=None, usuario_nome=None):
    """Novo link de preenchimento (os anteriores da guia deixam de valer).
    Devolve (token, expira_em). Só o hash fica no banco."""
    import secrets
    from datetime import timedelta
    garantir()
    token = secrets.token_urlsafe(32)
    expira = datetime.now().replace(microsecond=0) + timedelta(days=LINK_DIAS)
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("UPDATE particular_link SET ExpiraEm=NOW() WHERE SolicitacaoID=%s AND UsadoEm IS NULL "
                    "AND ExpiraEm > NOW()", (sid,))
        cur.execute("INSERT INTO particular_link (TokenHash, SolicitacaoID, CriadoPor, ExpiraEm) "
                    "VALUES (%s, %s, %s, %s)", (_hash(token), sid, (usuario_nome or "")[:150], expira))
        cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                       VALUES (%s, %s, 'Solicitacao', 'LINK', %s, 'SGC')""",
                    (sid, usuario_id, f"Link para o paciente preencher os dados gerado por "
                                      f"{usuario_nome or 'Usuário'} (vale até {expira:%d/%m/%Y %H:%M})"))
        conn.commit()
        return token, expira
    finally:
        cur.close()
        conn.close()


def guia_do_link(token):
    """SolicitacaoID de um link válido (não usado, no prazo) ou None."""
    if not token or len(token) > 100:
        return None
    garantir()
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT SolicitacaoID FROM particular_link WHERE TokenHash=%s AND UsadoEm IS NULL "
                    "AND ExpiraEm > NOW()", (_hash(token),))
        r = cur.fetchone()
        return r[0] if r else None
    finally:
        cur.close()
        conn.close()


def dados_pelo_link(token, d):
    """Grava o que o paciente preencheu e invalida o link. Devolve sid ou None."""
    sid = guia_do_link(token)
    if not sid:
        return None
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("UPDATE particular_link SET UsadoEm=NOW() WHERE TokenHash=%s AND UsadoEm IS NULL",
                    (_hash(token),))
        conn.commit()
        if cur.rowcount != 1:
            return None
    finally:
        cur.close()
        conn.close()
    salvar_dados(sid, d, pelo_paciente=True, usuario_nome="Paciente (link)")
    try:
        sincronizar(sid, ligar_pagamentos=False)
    except Exception as e:
        print(f"[PARTICULAR] sincronizar após o link: {e}")
    return sid


# --------------------------------------------------------------- verificador

_iniciado = False
INTERVALO_SEG = int(os.getenv("SGC_PARTICULAR_INTERVALO", "300"))


def iniciar():
    """Passa as guias de etapa pelo pagamento, a cada 5 min. SGC_PARTICULAR=0 desliga."""
    global _iniciado
    if _iniciado or os.getenv("SGC_PARTICULAR", "1").strip() == "0":
        return
    _iniciado = True

    def laco():
        time.sleep(120)
        while True:
            try:
                sincronizar()
            except Exception as e:
                print(f"[PARTICULAR] verificador: {e}")
            time.sleep(INTERVALO_SEG)

    threading.Thread(target=laco, name="particular-geral", daemon=True).start()
    threading.Thread(target=_laco_caixa, name="particular-caixa", daemon=True).start()


CAIXA_SEG = int(os.getenv("SGC_PARTICULAR_CAIXA_SEG", "30"))


def _pendentes_caixa():
    """(pares do caixa ainda sem crédito, créditos do caixa aguardando). Consulta só o banco local."""
    from app.utils import orcamento_credito as oc
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        try:
            cur.execute("""SELECT COUNT(*) FROM agenda_caixa_orcamento k
                            WHERE k.cd_contrato_adiant IS NOT NULL
                              AND NOT EXISTS (SELECT 1 FROM creditos_pacientes c
                                               WHERE c.ContratoMV = k.cd_contrato_adiant)""")
            novos = cur.fetchone()[0]
        except Exception:
            return 0, 0  # banco sem o caixa do Max (Demo)
        cur.execute("SELECT COUNT(*) FROM creditos_pacientes WHERE Status = %s AND CriadoPor = %s",
                    (oc.AGUARDANDO, oc.PELO_CAIXA))
        return novos, cur.fetchone()[0]
    finally:
        cur.close()
        conn.close()


def _laco_caixa():
    """O pagamento feito no caixa do Max chega aqui em segundos: a cada 30 s olha
    (só no banco local) se o caixa ligou contrato novo a um orçamento; havendo,
    liga, finaliza o orçamento e passa a guia de etapa. O crédito do caixa que
    ficou aguardando é conferido no MV a cada 2 min."""
    from app.utils import orcamento_credito as oc
    time.sleep(90)
    volta = 0
    while True:
        try:
            novos, aguardando = _pendentes_caixa()
            volta += 1
            mudou = 0
            if novos:
                mudou += oc.vincular_pagamentos_caixa()[0]
            if aguardando and volta % max(1, 120 // max(CAIXA_SEG, 1)) == 0:
                mudou += oc.sincronizar_status()[0]
            if mudou:
                sincronizar(ligar_pagamentos=False)
        except Exception as e:
            print(f"[PARTICULAR] caixa: {e}")
        try:   # orçamento pago: a folha vai para os anexos da guia
            from app.utils import orcamento_anexo
            orcamento_anexo.processar()
        except Exception as e:
            print(f"[PARTICULAR] anexo do orçamento pago: {e}")
        time.sleep(CAIXA_SEG)


# --------------------------------------------------------------- filtro de pagamento (Liberado)

FILTROS_PAGAMENTO = [("parcial", "Pago em parte"), ("integral", "Pago por inteiro"),
                     ("sem", "Sem pagamento (cortesia ou liberado à mão)")]


def filtro_pagamento_sql(valor, alias="s"):
    """Trecho SQL (AND ...) para ?pagamento=parcial|integral|sem no Fluxo Particular."""
    col = f"{alias}.SolicitacaoID"
    pago = ("(SELECT COALESCE(SUM(c.Valor), 0) FROM creditos_pacientes c "
            "WHERE c.NumeroMV = og.NumeroMV AND c.Status = 'Pago')")
    parcial = (f"EXISTS (SELECT 1 FROM orcamentos_gerados og WHERE og.SolicitacaoID = {col} COLLATE utf8mb4_general_ci "
               f"AND og.Status = 'Ativo' AND {pago} > 0.009)")
    integral = (f"EXISTS (SELECT 1 FROM orcamentos_gerados og WHERE og.SolicitacaoID = {col} COLLATE utf8mb4_general_ci "
                f"AND og.Status = 'Finalizado')")
    return {"parcial": f" AND {parcial}", "integral": f" AND {integral} AND NOT {parcial}",
            "sem": f" AND NOT {parcial} AND NOT {integral}"}.get((valor or "").strip(), "")
