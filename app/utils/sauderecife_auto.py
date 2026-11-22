"""Autorização do Saúde Recife sem digitação: o SGA pede no portal e acompanha até a resposta.

Quando uma guia do Saúde Recife (convênio 53) chega em **Pré Autorização (5)**, o ciclo:

  1. ANALISA a guia: documentação obrigatória do convênio (Configurações › Anexos) e pedido médico, lateralidade,
     CID, CRM do médico e carteira do paciente no MV. O que faltar vira PENDÊNCIA automática (pendencias_autorizacao
     + Pendente (7)); resolvida a pendência, a guia volta pelo fluxo normal e é analisada de novo. O que é do sistema
     (procedimento sem código do Saúde Recife na tabela sr_procedimento, OPME, mais de um procedimento) fica escrito
     no card e a guia espera em Pré Autorização.
  2. SOLICITA no portal (fluxo "Solicitar Exame", app/utils/sauderecife_portal.py), grava SÓ o número da guia no
     "Nº do pedido" (solicitacao_operadora) e move para **Em Análise (6)**. Ao acompanhar, o Nº do pedido que veio em
     texto livre é trocado só pelo número, e na autorização o Nº da autorização recebe o mesmo número.
  3. ACOMPANHA as guias em Em Análise (6) e Exigência (8) que têm número: lê a situação no portal e move
       Autorizado(a)  -> Autorizada (9), ou Autorizada Parcialmente (10) se algum procedimento não foi autorizado;
                         o número vira também o "Nº da autorização"
       Negado(a)      -> Negada (11), com o motivo
       Cancelado(a)   -> Pendente (7), com o histórico do portal
       Exigência/Pendente/Devolvido -> Exigência (8)
     Só move pelo que status_transicao (modo cirurgia) permite, como a tela.

Chaves no .env (todas desligadas por padrão):
  SR_PORTAL_AUTOMACAO=1  liga o ciclo em segundo plano (a cada SR_PORTAL_INTERVALO_MIN, padrão 30)
  SR_PORTAL_SOLICITAR=1  grava a guia no portal; sem ela, a análise vai até a conferência do portal e para
  SR_PORTAL_MOVER=1      grava no SGA (etapas, pendências e números); sem ela, só registra no card o que faria
"""
import json
import os
import re
import shutil
import threading
import time
import traceback
from datetime import datetime

from app.utils.database import get_mysql_connection
from app.utils.esquema import uma_vez

CONVENIO = 53
PRE_AUTORIZACAO, EM_ANALISE, PENDENTE, EXIGENCIA, AUTORIZADA, AUTORIZADA_PARCIAL, NEGADA = 5, 6, 7, 8, 9, 10, 11
ACOMPANHADAS = (EM_ANALISE, EXIGENCIA)
TIPO_PEDIDO_MEDICO, TIPO_RELATORIO_EXAMES = 16, 17
USUARIO = "Automação Saúde Recife"
_iniciado = False

DDL = [
    """CREATE TABLE IF NOT EXISTS sr_procedimento (
           CodigoTUSS   VARCHAR(20)  NOT NULL PRIMARY KEY,
           CodigoSR     VARCHAR(20)  NOT NULL,
           Descricao    VARCHAR(200) NULL,
           Anestesia    TINYINT(1)   NOT NULL DEFAULT 1,
           Ativo        TINYINT(1)   NOT NULL DEFAULT 1
       ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS sr_portal (
           SolicitacaoID  VARCHAR(20)  NOT NULL PRIMARY KEY,
           Autorizacao    VARCHAR(20)  NULL,
           Etapa          VARCHAR(20)  NOT NULL,
           Situacao       VARCHAR(60)  NULL,
           DataSituacao   DATE         NULL,
           Mensagem       VARCHAR(1000) NULL,
           Detalhe        TEXT         NULL,
           AtualizadoEm   DATETIME     NOT NULL
       ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
]
# Conferido no portal em 22/11/2026: a facectomia é pedida como o pacote do Saúde Recife (o TUSS não existe lá).
SEMENTE = [("30306027", "99000224", "PACOTE DE FACECTOMIA COM FACOEMULSIFICACAO COM LIO", 1)]

ETAPAS_CARD = {  # Etapa em sr_portal -> rótulo curto do card
    "pendente": "falta dado", "pronta": "pronta (simulação)", "solicitada": "solicitada", "acompanhando": "no portal",
    "erro": "erro no portal", "concluida": "respondida",
}


def chave(nome):
    return os.getenv(nome, "0").strip() == "1"


def garantir(cur):
    if not uma_vez("sr_portal"):
        return
    for d in DDL:
        cur.execute(d)
    cur.execute("SELECT COUNT(*) AS n FROM sr_procedimento")
    if not (cur.fetchone() or {}).get("n"):
        cur.executemany("INSERT INTO sr_procedimento (CodigoTUSS, CodigoSR, Descricao, Anestesia) VALUES (%s, %s, %s, %s)", SEMENTE)


def _registrar(cur, sid, etapa, mensagem=None, autorizacao=None, guia=None):
    detalhe = json.dumps(guia, default=str, ensure_ascii=False)[:60000] if guia else None
    cur.execute("""INSERT INTO sr_portal (SolicitacaoID, Autorizacao, Etapa, Situacao, DataSituacao, Mensagem, Detalhe, AtualizadoEm)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
                   ON DUPLICATE KEY UPDATE Autorizacao = COALESCE(VALUES(Autorizacao), Autorizacao), Etapa = VALUES(Etapa),
                       Situacao = COALESCE(VALUES(Situacao), Situacao), DataSituacao = COALESCE(VALUES(DataSituacao), DataSituacao),
                       Mensagem = VALUES(Mensagem), Detalhe = COALESCE(VALUES(Detalhe), Detalhe), AtualizadoEm = NOW()""",
                (sid, autorizacao, etapa, (guia or {}).get("situacao"), (guia or {}).get("data_situacao"),
                 (mensagem or "")[:1000] or None, detalhe))


def estados(cur, ids):
    """{SolicitacaoID: linha de sr_portal} para os cards."""
    ids = [i for i in (ids or []) if i]
    if not ids:
        return {}
    garantir(cur)
    cur.execute(f"SELECT SolicitacaoID, Autorizacao, Etapa, Situacao, DataSituacao, Mensagem, AtualizadoEm FROM sr_portal "
                f"WHERE SolicitacaoID IN ({','.join(['%s'] * len(ids))})", ids)
    out = {}
    for r in cur.fetchall():
        r = dict(r)
        r["Rotulo"] = ETAPAS_CARD.get(r["Etapa"], r["Etapa"])
        out[r["SolicitacaoID"]] = r
    return out


# --------------------------------------------------------------------------- bloqueio da movimentação manual

ETAPAS_DA_INTEGRACAO = (PRE_AUTORIZACAO, EM_ANALISE, EXIGENCIA)
MSG_BLOQUEIO = ("Esta guia do Saúde Recife está com a integração do portal: o SGA {acao} e move sozinho. "
                "A movimentação manual fica bloqueada nesta etapa.")


def ligada():
    return chave("SR_PORTAL_AUTOMACAO") and chave("SR_PORTAL_MOVER")


def bloqueio(status_id, convenio_cod, etapa_portal):
    """Mensagem de bloqueio (ou None) para mover à mão uma guia que a integração conduz.

    Pré Autorização (só com SR_PORTAL_SOLICITAR=1): a integração analisa e pede; só fica livre o que ela disse que
    não consegue fazer sozinha (Etapa 'pendente' ou 'erro' em sr_portal). Em Análise e Exigência: bloqueada enquanto a integração acompanha a
    guia no portal (tem número e está 'acompanhando', 'solicitada' ou 'enviando')."""
    if not ligada() or str(convenio_cod or "") != str(CONVENIO):
        return None
    try:
        st = int(status_id)
    except (TypeError, ValueError):
        return None
    if st not in ETAPAS_DA_INTEGRACAO:
        return None
    if st == PRE_AUTORIZACAO:
        # sem o pedido automático ligado, quem pede no portal é a equipe: a etapa fica livre
        if not chave("SR_PORTAL_SOLICITAR") or etapa_portal in ("pendente", "erro", "pronta"):
            return None
        return MSG_BLOQUEIO.format(acao="confere a documentação, pede no portal")
    if etapa_portal in ("acompanhando", "solicitada", "enviando"):
        return MSG_BLOQUEIO.format(acao="acompanha a resposta no portal")
    return None


def bloqueio_da_guia(cur, solicitacao_id):
    """bloqueio() lendo a etapa atual, o convênio e a situação da integração da guia."""
    if not ligada():
        return None
    cur.execute("""SELECT s.ConvenioCod, h.StatusID, p.Etapa
                     FROM solicitacoes s
                     JOIN autorizacaostatushistorico h ON h.SolicitacaoID = s.SolicitacaoID
                     LEFT JOIN sr_portal p ON p.SolicitacaoID = s.SolicitacaoID
                    WHERE s.SolicitacaoID = %s
                    ORDER BY h.Posicao DESC, h.DataRegistro DESC LIMIT 1""", (solicitacao_id,))
    r = cur.fetchone()
    if not r:
        return None
    return bloqueio(r["StatusID"], r["ConvenioCod"], r["Etapa"])


# --------------------------------------------------------------------------- movimentação

def _permitido(cur, de, para):
    try:
        from app.utils import fluxo
        cur.execute("SELECT 1 FROM status_transicao WHERE StatusOrigemID=%s AND StatusDestinoID=%s AND Modo=%s LIMIT 1",
                    (de, para, fluxo.CIRURGIA))
        return cur.fetchone() is not None
    except Exception:
        return False


def _nome_status(cur, st):
    cur.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID=%s", (st,))
    r = cur.fetchone()
    return r["StatusNome"] if r else str(st)


def _mover(cur, sid, de, para, comentario):
    """Move como a tela (histórico + autorizacao + agendamentos), com o comentário da automação."""
    if not _permitido(cur, de, para):
        return f"o fluxo não permite ir de {_nome_status(cur, de)} para {_nome_status(cur, para)}"
    from app.utils import operadora
    msg = operadora.checar(cur, sid, para)
    if msg:
        return msg
    cur.execute("SELECT COALESCE(MAX(Posicao), 0) + 1 AS p FROM autorizacaostatushistorico WHERE SolicitacaoID=%s", (sid,))
    pos = (cur.fetchone() or {}).get("p", 1)
    comentario = comentario[:255]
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
    cur.execute("UPDATE agendamentos SET StatusAgendamento=%s WHERE SolicitacaoID=%s", (_nome_status(cur, para), sid))
    return None


def _usuario_automacao(cur):
    """Usuário dono das pendências automáticas (pendencias_autorizacao.UsuarioID tem FK para usuarios).
    SR_PORTAL_USUARIO_ID escolhe um existente; sem ele, um usuário próprio, inativo e sem senha (não entra no SGA)."""
    try:
        fixo = int(os.getenv("SR_PORTAL_USUARIO_ID", "0"))
    except ValueError:
        fixo = 0
    if fixo:
        return fixo
    cur.execute("SELECT UsuarioID FROM usuarios WHERE Login = %s", ("automacao.saude_recife",))
    r = cur.fetchone()
    if r:
        return r["UsuarioID"]
    cur.execute("INSERT INTO usuarios (Nome, Login, Ativo) VALUES (%s, %s, 0)", (USUARIO, "automacao.saude_recife"))
    novo = cur.lastrowid
    cur.execute("COMMIT")  # a pendência é gravada por outra conexão (pendencia.atualizar_pendencia) e precisa ver o usuário
    return novo


def _comentar(cur, sid, texto):
    """Comentário na etapa atual da guia (statuscomentario), o que o card mostra em "Comentar (n)"."""
    cur.execute("SELECT MAX(StatusHistoricoID) AS h FROM autorizacaostatushistorico WHERE SolicitacaoID = %s", (sid,))
    h = (cur.fetchone() or {}).get("h")
    if h:
        cur.execute("INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro) VALUES (%s, %s, %s, NOW())",
                    (h, _usuario_automacao(cur), texto[:1000]))


def _motivo_portal(g):
    """O porquê da resposta do portal: motivo dos procedimentos, não autorizados e a última descrição do histórico."""
    partes = []
    for m in g.get("motivos", []):
        if m and m not in partes and not m.lower().startswith("solicitado pel"):
            partes.append(m)
    if g.get("nao_autorizados"):  # "Codigo Descrição Nivel Motivo V. Total 99000224 PACOTE ... 2 MOTIVO R$ 1.301,00 ..."
        itens = re.findall(r"(\d{8}) (.+?) \d+ (.+?) R\$ ?[\d.,]+", g["nao_autorizados"])
        nao = [f"{c} {d.strip()}" + ("" if m.strip() in partes else f" ({m.strip()})") for c, d, m in itens]
        if nao:
            partes.append("não autorizado: " + "; ".join(nao))
    hist = [x for x in g.get("historico", []) if x.get("descricao")]
    if hist:
        ult = max(hist, key=lambda x: x.get("data") or datetime.min)
        d = ult["descricao"]
        if d and d not in partes and not d.lower().startswith("solicitado pel"):
            partes.append(f"{d}" + (f" ({ult['usuario']})" if ult.get("usuario") else ""))
    return " · ".join(partes)


def _pendencia(cur, sid, texto):
    """Pendência automática: o registro em pendencias_autorizacao (o que a equipe resolve na tela) e a guia em Pendente."""
    if not _permitido(cur, PRE_AUTORIZACAO, PENDENTE):
        return "o fluxo não permite Pré Autorização → Pendente"
    from app.routes.pendencia import atualizar_pendencia
    usuario = _usuario_automacao(cur)
    if atualizar_pendencia(usuario, sid, texto[:255], concluido=0, confirmada=0) is None:
        return "a pendência não foi gravada"
    erro = _mover(cur, sid, PRE_AUTORIZACAO, PENDENTE, f"Pendência automática ({USUARIO}): {texto}")
    if not erro:
        _comentar(cur, sid, f"Pendência automática: {texto}")
    return erro


# --------------------------------------------------------------------------- análise

def _guias(cur, status):
    ph = ",".join(["%s"] * len(status))
    cur.execute(f"""
        SELECT s.SolicitacaoID, h.StatusID
          FROM solicitacoes s
          JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
            ON u.SolicitacaoID = s.SolicitacaoID
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
         WHERE s.ConvenioCod = %s AND h.StatusID IN ({ph})
         GROUP BY s.SolicitacaoID, h.StatusID""", [CONVENIO, *status])
    return cur.fetchall()


def _numero_portal(texto):
    """O "Nº do pedido" é texto livre ("AUTORIZAÇÃO DA GUIA DE EXAME: 3913586 ..."): a primeira guia de 7 dígitos."""
    m = re.search(r"\b(\d{7})\b", str(texto or ""))
    return m.group(1) if m else None


def _carteira(paciente_id):
    try:
        cd = int(str(paciente_id).strip())
    except (TypeError, ValueError):
        return None
    from conexao_mv import fetch_all
    linhas = fetch_all("""SELECT NR_CARTEIRA, DT_VALIDADE FROM DBAMV.CARTEIRA WHERE CD_PACIENTE = :p AND CD_CONVENIO = :c
                           ORDER BY DT_VALIDADE DESC NULLS LAST""", {"p": cd, "c": CONVENIO})
    from app.utils.sauderecife_portal import cartao_formatado
    for r in linhas:
        c = cartao_formatado(r["NR_CARTEIRA"])
        if c and (not r["DT_VALIDADE"] or r["DT_VALIDADE"] >= datetime.now()):
            return c
    return None


def _anexos(cur, sid):
    from app.routes.anexos import caminho_local
    cur.execute("""SELECT TipoAnexoID, CaminhoAnexo, DataAnexo FROM anexossolicitacao
                    WHERE SUBSTRING_INDEX(AnexoSolicitacaoID, '-', 1) = %s ORDER BY DataAnexo DESC""", (sid,))
    out = {}
    for r in cur.fetchall():
        campo = {TIPO_PEDIDO_MEDICO: "solicitacaoMedica", TIPO_RELATORIO_EXAMES: "examesComplementares"}.get(r["TipoAnexoID"])
        if not campo or campo in out:
            continue
        cam = caminho_local(r["CaminhoAnexo"])
        if os.path.exists(cam):
            out[campo] = cam
    return out


def analisar(cur, sid):
    """(pedido para o portal, [o que falta na guia], [o que falta no SGA/fluxo]). O pedido só vem quando não falta nada.

    O que falta NA GUIA (documento obrigatório, pedido médico, lateralidade, CID, CRM, carteira) vira pendência
    automática; o que é do sistema (código do procedimento, OPME, mais de um procedimento) fica só no card."""
    garantir(cur)
    config = []
    cur.execute("""SELECT SolicitacaoID, PacienteID, CodigoTUSS, ProcedimentoNome, Lateralidade, MedicoCRM, CID
                     FROM solicitacoes WHERE SolicitacaoID = %s""", (sid,))
    linhas = cur.fetchall()
    falta = []
    if not linhas:
        return None, [], ["guia não encontrada"]
    procs = []
    cur.execute("SELECT CodigoTUSS, CodigoSR, Anestesia FROM sr_procedimento WHERE Ativo = 1")
    mapa = {r["CodigoTUSS"]: r for r in cur.fetchall()}
    for l in linhas:
        tuss = (l["CodigoTUSS"] or "").strip()
        m = mapa.get(tuss)
        if not tuss:
            falta.append(f"código TUSS do procedimento ({l['ProcedimentoNome'] or '?'})")
        elif not m:
            config.append(f"TUSS {tuss} sem o código correspondente do Saúde Recife (tabela sr_procedimento)")
        lat = (l["Lateralidade"] or "").strip().upper()
        if lat not in ("OD", "OE", "AO"):
            falta.append(f"lateralidade do procedimento {tuss or '?'}")
        if m:
            procs.append({"codigo": m["CodigoSR"], "bilateral": lat == "AO", "anestesia": bool(m["Anestesia"])})
    if not (linhas[0]["CID"] or "").strip():
        falta.append("CID")
    crm = re.search(r"(\d{3,7})", linhas[0]["MedicoCRM"] or "")
    if not crm:
        falta.append("CRM do médico")
    try:
        cartao = _carteira(linhas[0]["PacienteID"])
    except Exception as e:
        cartao = None
        falta.append(f"carteira no MV não lida ({str(e).splitlines()[0][:80]})")
    else:
        if not cartao:
            falta.append("carteira do Saúde Recife válida no MV")
    # documentação: os obrigatórios configurados para o convênio (Configurações › Anexos) + o pedido médico do portal
    from app.utils.anexos_regras import tipos_faltando
    for t in tipos_faltando(cur, sid):
        falta.append(f"anexo {t['Nome']}")
    anexos = _anexos(cur, sid)
    if "solicitacaoMedica" not in anexos and not any("PEDIDO" in x.upper() for x in falta):
        falta.append("anexo PEDIDO MÉDICO (o portal exige a solicitação médica)")
    try:
        cur.execute("SELECT 1 AS x FROM opme_pedido WHERE SolicitacaoID = %s LIMIT 1", (sid,))
        if cur.fetchone():
            config.append("a guia tem OPME: pedir no portal à mão")
    except Exception:
        pass
    if len(procs) > 1:
        config.append("mais de um procedimento na guia: pedir no portal à mão")  # o fluxo automático pede um por guia
    if falta or config:
        return None, falta, config
    return {"cartao": cartao, "crm": crm.group(1), "procedimento": procs[0], "anexos": anexos}, [], []


# --------------------------------------------------------------------------- ciclo

ABERTAS_NO_PORTAL = ("solicitad", "autoriz", "em análise", "em analise", "auditoria", "exig", "pendente", "fechad", "confirmad", "recebid", "realizad")
ETAPAS_VIVAS = (EM_ANALISE, EXIGENCIA, AUTORIZADA, AUTORIZADA_PARCIAL, 12, 13, 14, 19, 20)  # já pedida / em andamento no SGA


def _ja_pedida(cur, p, sid, pedido):
    """Trava contra pedido em dobro. (tipo, autorizacao, texto) se não deve pedir; None se pode.

    1. a automação já pediu (ou ficou no meio do envio) esta guia;
    2. outra guia do SGA do mesmo paciente e do mesmo procedimento já está no portal ou andando no fluxo;
    3. o portal já tem guia viva do beneficiário com o mesmo procedimento (pedida à mão ou por outro caminho).
    No caso 3, se o número não é de outra guia do SGA, a guia é vinculada a ele (tipo "vincular")."""
    from app.utils.sauderecife_portal import consultar_guia, guias_do_beneficiario
    cur.execute("SELECT Etapa, Autorizacao FROM sr_portal WHERE SolicitacaoID = %s", (sid,))
    st = cur.fetchone() or {}
    if st.get("Etapa") in ("solicitada", "enviando"):
        return "travar", st.get("Autorizacao"), (f"Já foi enviada pela automação (guia {st['Autorizacao']})." if st.get("Autorizacao")
                                                 else "Ficou no meio de um envio ao portal: confira no portal e informe o número à mão.")
    cur.execute("SELECT PacienteID, CodigoTUSS, Lateralidade FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (sid,))
    me = cur.fetchone() or {}
    try:
        pac = int(str(me.get("PacienteID") or "").strip())
    except ValueError:
        pac = None
    if pac is not None:
        ph = ",".join(["%s"] * len(ETAPAS_VIVAS))
        cur.execute(f"""
            SELECT s.SolicitacaoID, h.StatusID, o.NumeroPedido, s.Lateralidade
              FROM solicitacoes s
              JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
                ON u.SolicitacaoID = s.SolicitacaoID
              JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
              LEFT JOIN solicitacao_operadora o ON o.SolicitacaoID = s.SolicitacaoID
             WHERE s.SolicitacaoID <> %s AND s.ConvenioCod = %s AND CAST(s.PacienteID AS UNSIGNED) = %s AND s.CodigoTUSS = %s
               AND (h.StatusID IN ({ph}) OR (h.StatusID = %s AND COALESCE(o.NumeroPedido, '') <> ''))""",
                    [sid, CONVENIO, pac, me.get("CodigoTUSS"), *ETAPAS_VIVAS, PRE_AUTORIZACAO])
        outra = cur.fetchone()
        if outra:
            n = _numero_portal(outra.get("NumeroPedido"))
            return "travar", n, (f"Possível duplicidade: a guia {outra['SolicitacaoID']} do mesmo paciente e do mesmo procedimento "
                                 f"({outra.get('Lateralidade') or '?'}) já está no fluxo{f' (portal {n})' if n else ''}. Não pedida; confira à mão.")
    codigo = str(pedido["procedimento"]["codigo"])
    for g in guias_do_beneficiario(pedido["cartao"], dias=365, portal=p):
        sit = (g.get("situacao") or "").lower()
        if (g.get("tipo") or "").lower() != "exame" or not sit.startswith(ABERTAS_NO_PORTAL) or sit.startswith("não") or sit.startswith("nao"):
            continue
        det = consultar_guia(g["autorizacao"], portal=p)
        if not det or not any(str(x.get("codigo")) == codigo for x in det.get("procedimentos", [])):
            continue
        cur.execute("SELECT SolicitacaoID FROM solicitacao_operadora WHERE SolicitacaoID <> %s AND NumeroPedido LIKE %s LIMIT 1",
                    (sid, f"%{g['autorizacao']}%"))
        dona = cur.fetchone()
        if dona:
            return "travar", g["autorizacao"], (f"O portal já tem a guia {g['autorizacao']} ({det.get('situacao')}) deste procedimento, "
                                                f"ligada à guia {dona['SolicitacaoID']} do SGA. Não pedida; confira à mão.")
        return "vincular", g["autorizacao"], (f"Já estava pedida no portal do Saúde Recife: guia {g['autorizacao']} ({det.get('situacao')}), "
                                              f"vinculada a esta guia")
    return None


def _solicitar(conn, cur, p, sid, resumo):
    from app.utils import operadora
    from app.utils.sauderecife_portal import PortalErro, solicitar_exame
    cur.execute("SELECT NumeroPedido FROM solicitacao_operadora WHERE SolicitacaoID = %s", (sid,))
    ja = _numero_portal((cur.fetchone() or {}).get("NumeroPedido"))
    if ja:  # pedida à mão: só passa a acompanhar
        _registrar(cur, sid, "acompanhando", f"Guia {ja} já informada no Nº do pedido.", autorizacao=ja)
        if chave("SR_PORTAL_MOVER"):
            erro = _mover(cur, sid, PRE_AUTORIZACAO, EM_ANALISE, f"Guia {ja} no portal do Saúde Recife — em análise ({USUARIO})")
            if erro:
                _registrar(cur, sid, "acompanhando", f"Guia {ja}: não movida para Em Análise ({erro}).", autorizacao=ja)
        conn.commit()
        return
    pedido, falta, config = analisar(cur, sid)
    if falta:  # falta na guia: pendência automática, como a tela de pendência faz (pendencias_autorizacao + Pendente)
        texto = "Para pedir a autorização no portal do Saúde Recife falta: " + "; ".join(falta) + "."
        if chave("SR_PORTAL_MOVER"):
            erro = _pendencia(cur, sid, texto)
            _registrar(cur, sid, "pendente", texto + (f" Não lançada em Pendente: {erro}." if erro else " Lançada em Pendente."))
        else:
            _registrar(cur, sid, "pendente", texto + " Iria para Pendente (SR_PORTAL_MOVER desligado).")
        conn.commit()
        resumo["pendentes"] += 1
        return
    if config:
        _registrar(cur, sid, "pendente", "Não dá para pedir sozinho: " + "; ".join(config) + ".")
        conn.commit()
        resumo["pendentes"] += 1
        return
    pr = pedido["procedimento"]
    dup = _ja_pedida(cur, p, sid, pedido)
    if dup:
        tipo, aut, texto = dup
        if tipo == "vincular" and chave("SR_PORTAL_MOVER"):  # já está no portal e nenhuma outra guia do SGA usa o número
            operadora.salvar(cur, sid, aut, None, USUARIO)
            erro = _mover(cur, sid, PRE_AUTORIZACAO, EM_ANALISE, f"{texto} ({USUARIO})")
            _registrar(cur, sid, "acompanhando", texto + (f" Não movida: {erro}." if erro else " Passou a acompanhar."), autorizacao=aut)
        else:
            _registrar(cur, sid, "pendente", texto + ("" if tipo != "vincular" else " Seria vinculada (SR_PORTAL_MOVER desligado)."), autorizacao=aut)
        conn.commit()
        resumo["duplicadas"] = resumo.get("duplicadas", 0) + 1
        return
    gravar = chave("SR_PORTAL_SOLICITAR")

    def enviando():
        _registrar(cur, sid, "enviando", "Enviando ao portal. Se ficar assim, confira no portal antes de qualquer novo pedido.")
        conn.commit()
    try:
        r = solicitar_exame(pedido["cartao"], pedido["crm"], pr["codigo"], bilateral=pr["bilateral"], anestesia=pr["anestesia"],
                            anexos=pedido["anexos"], gravar=gravar, portal=p, antes_de_gravar=enviando)
    except PortalErro as e:
        cur.execute("SELECT Etapa FROM sr_portal WHERE SolicitacaoID = %s", (sid,))
        enviou = ((cur.fetchone() or {}).get("Etapa") == "enviando")
        _registrar(cur, sid, "enviando" if enviou else "erro",
                   (f"O clique de gravar foi dado e o portal não confirmou: {e} Confira no portal; o SGA não pede de novo." if enviou
                    else f"O portal recusou: {e}"))
        conn.commit()
        resumo["erros"] += 1
        return
    if not r["gravado"]:
        _registrar(cur, sid, "pronta", "Conferida no portal até a conferência, sem gravar (SR_PORTAL_SOLICITAR desligado). " + r["resumo"])
        conn.commit()
        resumo["prontas"] += 1
        return
    aut = r["autorizacao"]
    operadora.salvar(cur, sid, aut, None, USUARIO)
    _registrar(cur, sid, "solicitada", f"Pedida no portal do Saúde Recife: guia {aut}.", autorizacao=aut)
    if chave("SR_PORTAL_MOVER"):
        erro = _mover(cur, sid, PRE_AUTORIZACAO, EM_ANALISE, f"Solicitada no portal do Saúde Recife: guia {aut} ({USUARIO})")
        if erro:
            _registrar(cur, sid, "solicitada", f"Pedida no portal: guia {aut}. Não movida para Em Análise: {erro}.", autorizacao=aut)
    conn.commit()
    resumo["solicitadas"] += 1


def _destino(g):
    sit = (g.get("situacao") or "").lower()
    if sit.startswith(("autoriz", "realizad", "fechad", "confirmad", "recebid")):
        negados = g.get("nao_autorizados") or [x for x in g.get("procedimentos", []) if (x.get("situacao") or "").lower().startswith(("negad", "não autoriz", "nao autoriz"))]
        return (AUTORIZADA_PARCIAL if negados else AUTORIZADA), "autorizada" + (" parcialmente" if negados else "")
    if sit.startswith("negad") or "não autoriz" in sit or "nao autoriz" in sit:
        return NEGADA, "negada"
    if sit.startswith("cancelad"):
        return PENDENTE, "cancelada"
    if "exig" in sit or "pend" in sit or "devolv" in sit:
        return EXIGENCIA, "em exigência"
    return None, None


def _acompanhar(conn, cur, p, sid, status, resumo):
    from app.utils import operadora
    from app.utils.sauderecife_portal import PortalErro, consultar_guia
    cur.execute("SELECT NumeroPedido, NumeroAutorizacao FROM solicitacao_operadora WHERE SolicitacaoID = %s", (sid,))
    op = cur.fetchone() or {}
    aut = _numero_portal(op.get("NumeroPedido"))
    if not aut:
        return
    try:
        g = consultar_guia(aut, portal=p)
    except PortalErro as e:
        _registrar(cur, sid, "erro", f"Consulta no portal: {e}", autorizacao=aut)
        conn.commit()
        return
    resumo["consultadas"] += 1
    if not g:
        _registrar(cur, sid, "erro", f"O portal não achou a guia {aut}.", autorizacao=aut)
        conn.commit()
        return
    # o Nº do pedido fica só com o número da guia (vinha em texto livre: "AUTORIZAÇÃO DA GUIA DE EXAME: 3913586 ...")
    if chave("SR_PORTAL_MOVER") and (op.get("NumeroPedido") or "").strip() != aut:
        operadora.salvar(cur, sid, aut, op.get("NumeroAutorizacao"), USUARIO)
        op["NumeroPedido"] = aut
    para, texto = _destino(g)
    motivo = _motivo_portal(g)[:200]
    if not para or para == status:
        _registrar(cur, sid, "acompanhando", f"Portal: {g['situacao']} em {g['data_situacao']:%d/%m/%Y}." if g.get("data_situacao") else f"Portal: {g['situacao']}.",
                   autorizacao=aut, guia=g)
        conn.commit()
        return
    comentario = f"Guia {aut} {texto} no portal do Saúde Recife" + (f" em {g['data_situacao']:%d/%m/%Y}" if g.get("data_situacao") else "") + \
                 (f" · {motivo}" if motivo else "") + f" ({USUARIO})"
    if not chave("SR_PORTAL_MOVER"):
        _registrar(cur, sid, "acompanhando", f"Portal: {g['situacao']}. Iria para {_nome_status(cur, para)} (SR_PORTAL_MOVER desligado).", autorizacao=aut, guia=g)
        conn.commit()
        resumo["moveria"] += 1
        return
    if para in (AUTORIZADA, AUTORIZADA_PARCIAL) and (op.get("NumeroAutorizacao") or "").strip() != aut:
        operadora.salvar(cur, sid, aut, aut, USUARIO)  # no Saúde Recife o nº da autorização é o próprio nº da guia
    erro = _mover(cur, sid, status, para, comentario)
    if not erro and para in (NEGADA, AUTORIZADA_PARCIAL, PENDENTE, EXIGENCIA):  # o motivo aparece no card, nos comentários
        _comentar(cur, sid, f"Portal Saúde Recife — guia {aut} {texto}"
                            + (f" em {g['data_situacao']:%d/%m/%Y}" if g.get("data_situacao") else "")
                            + f". Motivo: {_motivo_portal(g) or 'o portal não informou'}.")
    _registrar(cur, sid, "concluida" if not erro else "acompanhando",
               f"Portal: {g['situacao']}." + (f" Motivo: {motivo}." if motivo and para in (NEGADA, AUTORIZADA_PARCIAL, PENDENTE, EXIGENCIA) else "")
               + (f" Não movida: {erro}." if erro else f" Movida para {_nome_status(cur, para)}."), autorizacao=aut, guia=g)
    conn.commit()
    resumo["movidas" if not erro else "nao_movidas"] += 1


_CICLO = threading.Lock()


def rodar_uma_vez(limite=80):
    """Um ciclo: pede as guias em Pré Autorização e acompanha as que estão no portal. Devolve o resumo.
    Um ciclo por vez no processo (o automático e o "rodar agora" não se cruzam)."""
    if not _CICLO.acquire(blocking=False):
        print("[SR_PORTAL] ciclo já em andamento; este foi ignorado")
        return {"ignorado": True}
    try:
        return _rodar(limite)
    finally:
        _CICLO.release()


def _rodar(limite):
    from app.utils.sauderecife_portal import PortalErro, sessao
    resumo = {"pre_autorizacao": 0, "pendentes": 0, "prontas": 0, "solicitadas": 0, "erros": 0, "acompanhadas": 0, "consultadas": 0,
              "movidas": 0, "moveria": 0, "nao_movidas": 0, "inicio": datetime.now()}
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        garantir(cur)
        conn.commit()
        pre = _guias(cur, (PRE_AUTORIZACAO,))[:limite]
        acomp = _guias(cur, ACOMPANHADAS)[:limite * 2]
        resumo["pre_autorizacao"], resumo["acompanhadas"] = len(pre), len(acomp)
        if not pre and not acomp:
            return resumo
        with sessao() as p:
            for g in pre:
                try:
                    _solicitar(conn, cur, p, g["SolicitacaoID"], resumo)
                except Exception as e:
                    conn.rollback()
                    _registrar(cur, g["SolicitacaoID"], "erro", f"Falha na automação: {str(e).splitlines()[0][:300]}")
                    conn.commit()
                    resumo["erros"] += 1
                    traceback.print_exc()
            for g in acomp:
                try:
                    _acompanhar(conn, cur, p, g["SolicitacaoID"], g["StatusID"], resumo)
                except Exception as e:
                    conn.rollback()
                    resumo["erros"] += 1
                    print(f"[SR_PORTAL] {g['SolicitacaoID']}: {e}")
    except PortalErro as e:
        resumo["erro_portal"] = str(e)
    finally:
        cur.close()
        conn.close()
    resumo["fim"] = datetime.now()
    print(f"[SR_PORTAL] ciclo: {json.dumps(resumo, default=str, ensure_ascii=False)}")
    return resumo


def iniciar():
    """Liga o ciclo em segundo plano (uma vez por processo), só com SR_PORTAL_AUTOMACAO=1."""
    global _iniciado
    if _iniciado or not chave("SR_PORTAL_AUTOMACAO"):
        return
    _iniciado = True
    try:
        intervalo = max(5, int(os.getenv("SR_PORTAL_INTERVALO_MIN", "30"))) * 60
    except ValueError:
        intervalo = 1800

    def laco():
        time.sleep(90)
        while True:
            hora = datetime.now().hour
            if 6 <= hora < 22:  # fora do expediente o portal e a auditoria da Prefeitura não andam
                try:
                    rodar_uma_vez()
                except Exception:
                    traceback.print_exc()
            time.sleep(intervalo)

    threading.Thread(target=laco, name="sr-portal", daemon=True).start()
