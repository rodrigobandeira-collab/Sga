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
    # Carteira nova (16 dígitos) achada no portal pelo CPF, para quem no MV só tem o cartão antigo de 15.
    """CREATE TABLE IF NOT EXISTS sr_carteira (
           PacienteID   VARCHAR(20)  NOT NULL PRIMARY KEY,
           Cartao       VARCHAR(25)  NOT NULL,
           Origem       VARCHAR(60)  NULL,
           AtualizadoEm DATETIME     NOT NULL
       ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
]
# Conferido no portal em 22/11/2026: a facectomia é pedida como o pacote do Saúde Recife (o TUSS não existe lá).
SEMENTE = [("30306027", "99000224", "PACOTE DE FACECTOMIA COM FACOEMULSIFICACAO COM LIO", 1)]

ETAPAS_CARD = {  # Etapa em sr_portal -> rótulo curto do card
    "pendente": "falta dado", "pronta": "pronta (simulação)", "solicitada": "solicitada", "acompanhando": "no portal",
    "erro": "erro no portal", "concluida": "respondida", "ligar": "ligar no portal", "aguardando": "aguardando 1º olho",
}


def chave(nome):
    """Chave da automação: a de Configurações › Integrações; sem ela, a do .env."""
    from app.utils.credenciais import opcao
    return opcao(nome)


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
    linhas = [dict(r) for r in cur.fetchall()]
    # Etapa atual de cada guia: o que a integração gravou ANTES de a guia mudar de etapa (p.ex. "falta dado"
    # em Pré Autorização, e a equipe pediu no portal à mão e mandou para Em Análise) não vale mais.
    atuais = {}
    if linhas:
        ph = ",".join(["%s"] * len(linhas))
        cur.execute(f"""SELECT h.SolicitacaoID, h.StatusID, h.DataRegistro
                          FROM (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico
                                 WHERE SolicitacaoID IN ({ph}) GROUP BY SolicitacaoID) u
                          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m""",
                    [r["SolicitacaoID"] for r in linhas])
        atuais = {r["SolicitacaoID"]: r for r in cur.fetchall()}
    out = {}
    for r in linhas:
        h = atuais.get(r["SolicitacaoID"])
        if h and r["AtualizadoEm"] and h["DataRegistro"] > r["AtualizadoEm"] and r["Etapa"] in ("pendente", "erro", "pronta", "ligar", "aguardando"):
            if h["StatusID"] not in ACOMPANHADAS:
                continue  # aviso de uma etapa que já passou: o card não mostra
            r = dict(r, Etapa="acompanhando", Situacao=None,
                     Mensagem="A guia mudou de etapa; o SGI confere a situação no portal em instantes.")
        r["Rotulo"] = ETAPAS_CARD.get(r["Etapa"], r["Etapa"])
        out[r["SolicitacaoID"]] = r
    return out


# --------------------------------------------------------------------------- bloqueio da movimentação manual

ETAPAS_DA_INTEGRACAO = (PRE_AUTORIZACAO, EM_ANALISE, EXIGENCIA)
MSG_BLOQUEIO = ("Esta guia do Saúde Recife está com a integração do portal: o SGI {acao} e move sozinho. "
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
        if not chave("SR_PORTAL_SOLICITAR") or etapa_portal in ("pendente", "erro", "pronta", "aguardando"):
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

def _permitido(cur, de, para, geral=False):
    if geral:  # Geral: as passagens do NEOH (app/utils/fluxo_geral.py)
        try:
            from app.utils import fluxo_geral
            return para in (fluxo_geral.transicoes(cur).get(de) or [])
        except Exception:
            return False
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


def _mover(cur, sid, de, para, comentario, automacao=False, geral=False):
    """Move como a tela (histórico + autorizacao + agendamentos), com o comentário da automação.
    automacao=True: a auditoria (gravada pelos gatilhos com @usuario_id) sai no nome da Automação Saúde Recife,
    e não como "Sistema"."""
    if not _permitido(cur, de, para, geral):
        return f"o fluxo não permite ir de {_nome_status(cur, de)} para {_nome_status(cur, para)}"
    from app.utils import operadora
    msg = operadora.checar(cur, sid, para)
    if msg:
        return msg
    if automacao:
        cur.execute("SET @usuario_id = %s", (_usuario_automacao(cur),))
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
    erro = _mover(cur, sid, PRE_AUTORIZACAO, PENDENTE, f"Pendência automática ({USUARIO}): {texto}", automacao=True)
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


def _carteira_guardada(cd):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        garantir(cur)
        cur.execute("SELECT Cartao FROM sr_carteira WHERE PacienteID = %s", (str(cd),))
        return (cur.fetchone() or {}).get("Cartao")
    finally:
        cur.close()
        conn.close()


def guardar_carteira(cd, cartao, origem):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        garantir(cur)
        cur.execute("""INSERT INTO sr_carteira (PacienteID, Cartao, Origem, AtualizadoEm) VALUES (%s, %s, %s, NOW())
                       ON DUPLICATE KEY UPDATE Cartao = VALUES(Cartao), Origem = VALUES(Origem), AtualizadoEm = NOW()""",
                    (str(cd), cartao, (origem or "")[:60]))
        conn.commit()
    finally:
        cur.close()
        conn.close()


_CPF_TENTADO = {}  # prontuário -> quando o portal foi consultado pelo CPF sem achar (não repetir a cada rodada)


def carteira_pelo_cpf(cd, portal=None, gravar_mv=True):
    """Carteira nova do paciente achada no portal pelo CPF (do MV), guardada em sr_carteira e trocada no MV
    (o cartão antigo dá lugar ao novo). None se não achar."""
    from conexao_mv import fetch_all
    from app.utils.sauderecife_portal import cartao_pelo_cpf
    if time.time() - _CPF_TENTADO.get(cd, 0) < 6 * 3600:
        return None
    r = (fetch_all("SELECT NR_CPF, NM_PACIENTE FROM DBAMV.PACIENTE WHERE CD_PACIENTE = :p", {"p": cd}) or [{}])[0]
    cartao = cartao_pelo_cpf(r.get("NR_CPF"), r.get("NM_PACIENTE"), portal=portal)
    if not cartao:
        _CPF_TENTADO[cd] = time.time()
        return None
    guardar_carteira(cd, cartao, "portal pelo CPF")
    if gravar_mv:
        erro = trocar_carteira_mv(cd, cartao, r.get("NM_PACIENTE"))
        print(f"[SR_PORTAL] carteira nova {cartao} do prontuário {cd} (pelo CPF): "
              + (f"MV não atualizado ({erro})" if erro else "MV atualizado"))
    return cartao


def trocar_carteira_mv(cd, cartao, titular=None):
    """Troca no MV o cartão antigo do Saúde Recife pelo novo achado no portal, mantendo validade e plano da
    carteira que já existe (a mais recente); sem carteira do convênio, cadastra uma. Devolve erro ou None.
    Escrita em produção: só com SGC_CADASTRO_PACIENTE_MV=1."""
    from app.utils import mv_cadastro
    numero = re.sub(r"\D", "", str(cartao or ""))
    if len(numero) != 16:
        return "carteira nova sem 16 dígitos"
    if not mv_cadastro.habilitado():
        return "gravação no MV desligada (SGC_CADASTRO_PACIENTE_MV)"
    from conexao_mv import get_mv_connection
    try:
        with get_mv_connection() as conn:
            with conn.cursor() as c:
                c.execute("""SELECT ROWID FROM DBAMV.CARTEIRA WHERE CD_PACIENTE = :p AND CD_CONVENIO = :c
                              ORDER BY DT_VALIDADE DESC NULLS LAST""", {"p": cd, "c": CONVENIO})
                linhas = c.fetchall()
                if linhas:
                    c.execute("""UPDATE DBAMV.CARTEIRA SET NR_CARTEIRA = :n, SN_CARTEIRA_ATIVO = 'S'
                                  WHERE ROWID = :r""", {"n": numero, "r": linhas[0][0]})
                else:
                    c.execute("""INSERT INTO DBAMV.CARTEIRA (CD_CONVENIO, CD_PACIENTE, CD_CON_PLA, NR_CARTEIRA,
                                        DT_VALIDADE, NM_TITULAR, SN_TITULAR)
                                 VALUES (:c, :p, 1, :n, ADD_MONTHS(TRUNC(SYSDATE), 12), :t, 'S')""",
                              {"c": CONVENIO, "p": cd, "n": numero, "t": (titular or "")[:200] or None})
            conn.commit()
    except Exception as e:
        return f"o MV recusou: {str(e).splitlines()[0][:200]}"
    return None


def _carteira(paciente_id, motivo=None, portal=None):
    """Carteira do Saúde Recife do paciente no MV, no formato do portal; None se não houver válida.
    `motivo` (lista), quando passada, recebe o porquê — o card dizia só "falta carteira válida" e não
    se sabia se era carteira ausente, vencida ou com número fora do padrão.

    Sem carteira de 16 dígitos válida no MV (muitos ainda têm só o cartão antigo, de 15, que o portal não acha),
    vale a carteira nova já achada no portal pelo CPF; com `portal` (sessão aberta da automação), procura agora."""
    try:
        cd = int(str(paciente_id).strip())
    except (TypeError, ValueError):
        if motivo is not None:
            motivo.append("prontuário do paciente inválido")
        return None
    from conexao_mv import fetch_all
    linhas = fetch_all("""SELECT NR_CARTEIRA, DT_VALIDADE FROM DBAMV.CARTEIRA WHERE CD_PACIENTE = :p AND CD_CONVENIO = :c
                           ORDER BY DT_VALIDADE DESC NULLS LAST""", {"p": cd, "c": CONVENIO})
    from app.utils.sauderecife_portal import cartao_formatado
    for r in linhas:
        c = cartao_formatado(r["NR_CARTEIRA"])
        if c and (not r["DT_VALIDADE"] or r["DT_VALIDADE"] >= datetime.now()):
            return c
    c = _carteira_guardada(cd)
    if c:
        return c
    if portal is not None:
        try:
            c = carteira_pelo_cpf(cd, portal)
        except Exception as e:
            print(f"[SR_PORTAL] carteira pelo CPF do prontuário {cd}: {e}")
        if c:
            return c
    if motivo is not None:
        if not linhas:
            motivo.append(f"o prontuário {cd} não tem carteira do Saúde Recife cadastrada no MV")
        elif not any(cartao_formatado(r["NR_CARTEIRA"]) for r in linhas):
            numeros = [re.sub(r"\D", "", str(r["NR_CARTEIRA"] or "")) for r in linhas]
            if any(len(n) == 15 for n in numeros):
                motivo.append(f"a carteira do prontuário {cd} no MV é o cartão antigo do Saúde Recife "
                              f"({', '.join(numeros)}, 15 dígitos), que o portal não aceita"
                              + (", e o cartão novo (16 dígitos) não foi achado no portal pelo CPF do paciente"
                                 if portal is not None else
                                 "; salve a carteira aqui e o SGI procura o cartão novo (16 dígitos) no portal pelo CPF"))
            else:
                motivo.append(f"a carteira do prontuário {cd} no MV não tem os 16 dígitos do Saúde Recife "
                              f"({', '.join(str(r['NR_CARTEIRA']) for r in linhas)})")
        else:
            venc = max(r["DT_VALIDADE"] for r in linhas if r["DT_VALIDADE"])
            motivo.append(f"a carteira do prontuário {cd} no MV venceu em {venc:%d/%m/%Y}")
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
    if "solicitacaoMedica" not in out:
        achado = _pedido_pelo_nome(cur, sid)
        if achado:
            out["solicitacaoMedica"] = achado["caminho"]
    return out


# Pedido médico anexado SEM tipo: a equipe sobe "FULANO SOL.pdf", "SADT OD …", "SOLICITAÇÃO GUIA …" e não escolhe
# o tipo, e a automação dizia que faltava o pedido. Só olha anexo sem tipo (o tipo escolhido por alguém vale).
_RE_PEDIDO = re.compile(r"\b(SOL|SOLIC|SOLICITACAO|SOLICITACOES|PEDIDO|PEDIDOS|SADT|REQUISICAO)\b")
_RE_NAO_PEDIDO = re.compile(r"\b(TERMO|EXAMES?|LAUDO|OCT|DOC|DOCC|DOCUMENTO|CARTEIRA|CARTEIRINHA|AUT|AUTORIZACAO|"
                            r"PLANO|ORCAMENTO|COTACAO|FOTO|NEGATIVA|GUIASP|FACADE)\b")  # GuiaSP_SADT_… = guia do portal


def _normalizar_nome(nome):
    import unicodedata
    s = unicodedata.normalize("NFKD", str(nome or "")).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"\.(PDF|JPE?G|PNG|HEIC|TIFF?)$", "", s.strip())
    return re.sub(r"[^A-Z0-9]+", " ", s).strip()


def _sem_tipo(cur, sid):
    """Anexos da guia sem tipo e com o arquivo no disco, do mais novo ao mais antigo: [{id, nome, caminho}]."""
    from app.routes.anexos import caminho_local
    cur.execute("""SELECT AnexoSolicitacaoID, AnexoNome, CaminhoAnexo FROM anexossolicitacao
                    WHERE AnexoSolicitacaoID LIKE %s AND TipoAnexoID IS NULL ORDER BY DataAnexo DESC""", (f"{sid}-%",))
    out = []
    for r in cur.fetchall():
        cam = caminho_local(r["CaminhoAnexo"])
        if os.path.exists(cam):
            out.append({"id": r["AnexoSolicitacaoID"], "nome": r["AnexoNome"] or os.path.basename(cam), "caminho": cam})
    return out


def _pedido_pelo_nome(cur, sid):
    """O anexo sem tipo cujo nome diz que é o pedido médico (SOL, SOLICITAÇÃO, PEDIDO, SADT), ou None."""
    for a in _sem_tipo(cur, sid):
        n = _normalizar_nome(a["nome"])
        if _RE_PEDIDO.search(n) and not _RE_NAO_PEDIDO.search(n):
            return a
    return None


def marcar_pedido(cur, sid, anexo_id, quem):
    """Põe o tipo PEDIDO MÉDICO num anexo da guia e comenta na etapa. Devolve o nome do arquivo, ou None."""
    cur.execute("""SELECT AnexoNome FROM anexossolicitacao WHERE AnexoSolicitacaoID = %s AND AnexoSolicitacaoID LIKE %s""",
                (anexo_id, f"{sid}-%"))
    r = cur.fetchone()
    if not r:
        return None
    cur.execute("UPDATE anexossolicitacao SET TipoAnexoID = %s WHERE AnexoSolicitacaoID = %s", (TIPO_PEDIDO_MEDICO, anexo_id))
    _comentar(cur, sid, f"Anexo \"{r['AnexoNome']}\" marcado como PEDIDO MÉDICO ({quem}).")
    return r["AnexoNome"]


def analisar(cur, sid, portal=None):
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
    vistos = set()
    for l in linhas:
        tuss = (l["CodigoTUSS"] or "").strip()
        # a mesma linha repetida (o MV traz o procedimento duas vezes, um por olho, e as duas ficam com o mesmo
        # olho no card — M106338 OD/OD e a cópia M106338B OE/OE): é um item só no portal
        chave_linha = (tuss, (l["Lateralidade"] or "").strip().upper())
        if tuss and chave_linha in vistos:
            continue
        vistos.add(chave_linha)
        m = mapa.get(tuss)
        if tuss and not m:
            # já pedido antes no portal (pela automação ou à mão): usa o mesmo código
            m = _aprender_de_para(cur, sid, tuss)
            if m:
                mapa[tuss] = m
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
        porque = []
        cartao = _carteira(linhas[0]["PacienteID"], porque, portal)
    except Exception as e:
        cartao = None
        falta.append(f"carteira no MV não lida ({str(e).splitlines()[0][:80]})")
    else:
        if not cartao:
            falta.append("carteira do Saúde Recife válida no MV" + (f" ({porque[0]})" if porque else ""))
    # documentação: os obrigatórios configurados para o convênio (Configurações › Anexos) + o pedido médico do portal.
    # Pedido médico anexado sem tipo, reconhecido pelo nome do arquivo: ganha o tipo, para a guia e a tela ficarem certas.
    cur.execute("SELECT 1 AS x FROM anexossolicitacao WHERE AnexoSolicitacaoID LIKE %s AND TipoAnexoID = %s LIMIT 1",
                (f"{sid}-%", TIPO_PEDIDO_MEDICO))
    if not cur.fetchone():
        achado = _pedido_pelo_nome(cur, sid)
        if achado and chave("SR_PORTAL_MOVER"):
            marcar_pedido(cur, sid, achado["id"], f"{USUARIO}, pelo nome do arquivo")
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
    # Mais de um procedimento: vão todos na mesma guia do portal (o portal adiciona um item por vez).
    codigos = [p["codigo"] for p in procs]
    if len(set(codigos)) < len(codigos):
        config.append("o mesmo código do Saúde Recife aparece em mais de um procedimento da guia: pedir no portal à mão")
    if falta or config:
        return None, falta, config
    return {"cartao": cartao, "crm": crm.group(1), "procedimento": procs[0], "procedimentos": procs, "anexos": anexos}, [], []


# --------------------------------------------------------------------------- ajustar pendência

def ajustes(cur, sid):
    """O que a guia precisa para a automação pedir no portal, campo a campo — o mesmo que `analisar` cobra
    na pendência automática, mas estruturado para a tela "Ajustar pendência" abrir só o que falta.

    [{"campo": "carteira"|"cid"|"crm"|"lateralidade"|"tuss"|"anexo", "rotulo", "motivo", ...}]"""
    cur.execute("""SELECT SolicitacaoProcedID, PacienteID, PacienteNome, CodigoTUSS, ProcedimentoNome,
                          Lateralidade, MedicoCRM, MedicoNome, CID
                     FROM solicitacoes WHERE SolicitacaoID = %s ORDER BY SolicitacaoProcedID""", (sid,))
    linhas = cur.fetchall()
    if not linhas:
        return []
    out = []
    sem_tuss = [l for l in linhas if not (l["CodigoTUSS"] or "").strip()]
    if sem_tuss:
        out.append({"campo": "tuss", "rotulo": "Código TUSS do procedimento",
                    "linhas": [{"id": l["SolicitacaoProcedID"], "procedimento": l["ProcedimentoNome"] or "",
                                "valor": ""} for l in sem_tuss]})
    sem_lado = [l for l in linhas if (l["Lateralidade"] or "").strip().upper() not in ("OD", "OE", "AO")]
    if sem_lado:
        out.append({"campo": "lateralidade", "rotulo": "Lateralidade",
                    "linhas": [{"id": l["SolicitacaoProcedID"], "procedimento": l["ProcedimentoNome"] or "",
                                "valor": (l["Lateralidade"] or "").strip().upper()} for l in sem_lado]})
    if not (linhas[0]["CID"] or "").strip():
        out.append({"campo": "cid", "rotulo": "CID", "valor": ""})
    if not re.search(r"(\d{3,7})", linhas[0]["MedicoCRM"] or ""):
        out.append({"campo": "crm", "rotulo": f"CRM do médico ({linhas[0]['MedicoNome'] or '?'})",
                    "valor": (linhas[0]["MedicoCRM"] or "").strip()})
    porque = []
    try:
        cartao = _carteira(linhas[0]["PacienteID"], porque)
    except Exception as e:
        cartao, porque = None, [f"não deu para ler o MV ({str(e).splitlines()[0][:80]})"]
    if not cartao:
        out.append({"campo": "carteira", "rotulo": "Carteira do Saúde Recife (cartão novo, 16 dígitos; com o antigo o SGI procura pelo CPF)",
                    "motivo": porque[0] if porque else "", "paciente": str(linhas[0]["PacienteID"] or ""),
                    "titular": linhas[0]["PacienteNome"] or "",
                    "planos": [{"cod": 1, "nome": "Enfermaria"}, {"cod": 2, "nome": "Apartamento"}]})
    from app.utils.anexos_regras import tipos_faltando
    nomes = [t["Nome"] for t in tipos_faltando(cur, sid)]
    falta_pedido = "solicitacaoMedica" not in _anexos(cur, sid)
    if falta_pedido and not any("PEDIDO" in n.upper() for n in nomes):
        nomes.append("PEDIDO MÉDICO")
    if nomes:
        # O pedido pode já estar na guia, anexado sem tipo e com nome que não diz o que é: a tela deixa apontar qual é.
        sem_tipo = [{"id": a["id"], "nome": a["nome"]} for a in _sem_tipo(cur, sid)] if falta_pedido else []
        out.append({"campo": "anexo", "rotulo": "Documentos", "faltam": nomes, "sem_tipo": sem_tipo,
                    "paciente": str(linhas[0]["PacienteID"] or "")})
    return out


def gravar_carteira(cd_paciente, numero, validade=None, plano=1, titular=None):
    """Cadastra (ou atualiza) a carteira do Saúde Recife do paciente no MV. Devolve erro ou None.
    Escrita em produção: só com SGC_CADASTRO_PACIENTE_MV=1, a mesma chave do cadastro de paciente."""
    from app.utils import mv_cadastro
    from app.utils.sauderecife_portal import cartao_formatado
    numero = re.sub(r"\D", "", str(numero or ""))
    if not cartao_formatado(numero):
        return "A carteira do Saúde Recife tem 16 dígitos."
    try:
        cd = int(str(cd_paciente).strip())
    except (TypeError, ValueError):
        return "Prontuário do paciente inválido."
    if not mv_cadastro.habilitado():
        return "Gravação no MV desligada (SGC_CADASTRO_PACIENTE_MV)."
    try:
        val = datetime.strptime(validade, "%Y-%m-%d") if validade else datetime(2099, 12, 31)
    except ValueError:
        return "Validade inválida."
    from conexao_mv import get_mv_connection
    try:
        with get_mv_connection() as conn:
            with conn.cursor() as c:
                c.execute("""UPDATE DBAMV.CARTEIRA SET NR_CARTEIRA = :n, DT_VALIDADE = :v, CD_CON_PLA = :pl,
                                    SN_CARTEIRA_ATIVO = 'S'
                              WHERE CD_PACIENTE = :p AND CD_CONVENIO = :c""",
                          {"n": numero, "v": val, "pl": int(plano or 1), "p": cd, "c": CONVENIO})
                if c.rowcount == 0:
                    c.execute("""INSERT INTO DBAMV.CARTEIRA (CD_CONVENIO, CD_PACIENTE, CD_CON_PLA, NR_CARTEIRA,
                                        DT_VALIDADE, NM_TITULAR, SN_TITULAR)
                                 VALUES (:c, :p, :pl, :n, :v, :t, 'S')""",
                              {"c": CONVENIO, "p": cd, "pl": int(plano or 1), "n": numero, "v": val,
                               "t": (titular or "")[:200] or None})
            conn.commit()
    except Exception as e:
        return f"O MV recusou a carteira: {str(e).splitlines()[0][:200]}"
    return None


def mv_cadastro_habilitado():
    from app.utils import mv_cadastro
    return mv_cadastro.habilitado()


def aplicar_ajustes(cur, sid, dados, usuario):
    """Grava o que a tela "Ajustar pendência" mandou. Devolve (feitos, erros).

    dados: {"carteira": {"numero", "validade", "plano"}, "cid": "...", "crm": "...",
            "lateralidade": {"<SolicitacaoProcedID>": "OD"}, "tuss": {"<SolicitacaoProcedID>": "30306027"},
            "pedido_anexo": "<AnexoSolicitacaoID> que é o pedido médico"}"""
    feitos, erros = [], []
    cur.execute("SELECT PacienteID, PacienteNome FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (sid,))
    pac = cur.fetchone() or {}
    cart = dados.get("carteira") or {}
    if cart.get("numero") and len(re.sub(r"\D", "", str(cart["numero"]))) != 16:
        # Cartão antigo (15 dígitos): o portal só conhece o novo, que ele mostra pelo CPF do titular.
        from app.utils.sauderecife_portal import _TRAVA
        try:
            cd = int(str(pac.get("PacienteID")).strip())
        except (TypeError, ValueError):
            cd = None
        if cd is None:
            erros.append("Prontuário do paciente inválido.")
        elif _TRAVA.locked():
            erros.append("O portal do Saúde Recife está em uso pela automação; salve de novo em um minuto.")
        else:
            _CPF_TENTADO.pop(cd, None)
            try:
                novo = carteira_pelo_cpf(cd, gravar_mv=False)
            except Exception as e:
                novo, erro_portal = None, str(e).splitlines()[0][:150]
            else:
                erro_portal = None
            if novo:
                feitos.append(f"carteira nova do Saúde Recife {novo} achada no portal pelo CPF "
                              f"(a {cart['numero']} é o cartão antigo)")
                erro = trocar_carteira_mv(cd, novo, pac.get("PacienteNome"))
                feitos.append(f"MV: carteira não trocada ({erro})" if erro else "carteira nova trocada no MV")
            else:
                erros.append(f"A carteira {cart['numero']} não é a do portal (o Saúde Recife usa a de 16 dígitos) e "
                             f"o portal não achou o paciente pelo CPF do cadastro no MV"
                             + (f" ({erro_portal})" if erro_portal else "")
                             + ". Peça ao paciente o cartão novo ou confira o CPF no MV.")
    elif cart.get("numero"):
        erro = gravar_carteira(pac.get("PacienteID"), cart.get("numero"), cart.get("validade"),
                               cart.get("plano") or 1, pac.get("PacienteNome"))
        (erros if erro else feitos).append(erro or "carteira cadastrada no MV")
    cid = re.sub(r"[^A-Za-z0-9]", "", str(dados.get("cid") or "")).upper()
    if cid:
        cur.execute("UPDATE solicitacoes SET CID = %s WHERE SolicitacaoID = %s", (cid[:10], sid))
        feitos.append(f"CID {cid}")
    crm = re.sub(r"\D", "", str(dados.get("crm") or ""))
    if crm:
        cur.execute("UPDATE solicitacoes SET MedicoCRM = %s WHERE SolicitacaoID = %s", (crm[:20], sid))
        feitos.append(f"CRM {crm}")
    for proc_id, lado in (dados.get("lateralidade") or {}).items():
        lado = str(lado or "").strip().upper()
        if lado in ("OD", "OE", "AO"):
            cur.execute("UPDATE solicitacoes SET Lateralidade = %s WHERE SolicitacaoID = %s AND SolicitacaoProcedID = %s",
                        (lado, sid, proc_id))
            feitos.append(f"lateralidade {lado}")
    pedido = str(dados.get("pedido_anexo") or "").strip()
    if pedido:
        nome = marcar_pedido(cur, sid, pedido, usuario)
        (feitos if nome else erros).append(f"pedido médico: {nome}" if nome else "anexo do pedido médico não encontrado na guia")
    for proc_id, tuss in (dados.get("tuss") or {}).items():
        tuss = re.sub(r"\D", "", str(tuss or ""))
        if tuss:
            cur.execute("UPDATE solicitacoes SET CodigoTUSS = %s WHERE SolicitacaoID = %s AND SolicitacaoProcedID = %s",
                        (tuss[:20], sid, proc_id))
            feitos.append(f"TUSS {tuss}")
    return feitos, erros


def devolver_para_pedir(cur, sid, usuario, feitos):
    """Pendência resolvida pela tela "Ajustar pendência": fecha o registro da pendência, volta a guia de
    Pendente para Pré Autorização e marca a integração para pedir na próxima rodada. Devolve erro ou None."""
    from app.routes.pendencia import atualizar_pendencia
    cur.execute("""SELECT h.StatusID FROM autorizacaostatushistorico h WHERE h.SolicitacaoID = %s
                    ORDER BY h.StatusHistoricoID DESC LIMIT 1""", (sid,))
    atual = (cur.fetchone() or {}).get("StatusID")
    if atual != PENDENTE:
        return None  # não está em Pendente: só os dados foram corrigidos
    erro = _mover(cur, sid, PENDENTE, PRE_AUTORIZACAO,
                  f"Pendência ajustada por {usuario} ({', '.join(feitos)[:150]}); volta para a automação pedir no portal")
    if erro:
        return erro
    try:
        atualizar_pendencia(_usuario_automacao(cur), sid, None, concluido=1, confirmada=1)
    except Exception as e:
        print(f"[SR_PORTAL] pendência de {sid} não fechada: {e}")
    _registrar(cur, sid, "pronta", f"Pendência ajustada por {usuario}. A automação pede no portal na próxima rodada.")
    return None


# --------------------------------------------------------------------------- de-para TUSS → Saúde Recife

def de_para(cur):
    """A tabela sr_procedimento, com quantas guias do Saúde Recife usam cada TUSS."""
    garantir(cur)
    cur.execute("""SELECT p.CodigoTUSS, p.CodigoSR, p.Descricao, p.Anestesia, p.Ativo,
                          (SELECT COUNT(DISTINCT s.SolicitacaoID) FROM solicitacoes s
                            WHERE s.ConvenioCod = %s AND s.CodigoTUSS = p.CodigoTUSS) AS Guias
                     FROM sr_procedimento p ORDER BY p.Ativo DESC, p.Descricao""", (CONVENIO,))
    return cur.fetchall()


def historico_de_para(cur):
    """O que os pedidos anteriores já mostraram: {TUSS: [{codigo, descricao, guias: [...]}]}, lido das guias
    consultadas no portal (sr_portal.Detalhe — inclusive as pedidas à mão). Numa guia, o código do portal de um
    TUSS é: o próprio TUSS, se o portal tem esse código; senão, por eliminação — tirados os TUSS que já têm
    correspondência na guia, sobra um TUSS e um código só."""
    cur.execute("SELECT CodigoTUSS, CodigoSR FROM sr_procedimento WHERE Ativo = 1")
    mapa = {r["CodigoTUSS"]: r["CodigoSR"] for r in cur.fetchall()}
    cur.execute("""SELECT p.SolicitacaoID, p.Detalhe, GROUP_CONCAT(DISTINCT s.CodigoTUSS) AS Tuss
                     FROM sr_portal p JOIN solicitacoes s ON s.SolicitacaoID = p.SolicitacaoID
                    WHERE p.Detalhe IS NOT NULL AND COALESCE(s.CodigoTUSS, '') <> ''
                    GROUP BY p.SolicitacaoID, p.Detalhe""")
    out = {}
    for r in cur.fetchall():
        try:
            procs = [x for x in (json.loads(r["Detalhe"]).get("procedimentos") or []) if x.get("codigo")]
        except (TypeError, ValueError):
            continue
        if not procs:
            continue
        tuss = [t.strip() for t in (r["Tuss"] or "").split(",") if t.strip()]
        codigos = {x["codigo"]: x.get("descricao") or "" for x in procs}
        achados = {t: t for t in tuss if t in codigos}
        resto_t = [t for t in tuss if t not in achados and mapa.get(t) not in codigos]
        usados = set(achados.values()) | {mapa[t] for t in tuss if mapa.get(t) in codigos}
        resto_c = [c for c in codigos if c not in usados]
        if len(resto_t) == 1 and len(resto_c) == 1:
            achados[resto_t[0]] = resto_c[0]
        for t, c in achados.items():
            lst = out.setdefault(t, [])
            item = next((x for x in lst if x["codigo"] == c), None)
            if not item:
                item = {"codigo": c, "descricao": codigos[c], "guias": []}
                lst.append(item)
            item["guias"].append(r["SolicitacaoID"])
    return out


def de_para_do_historico(cur, tuss):
    """O código que os pedidos anteriores usaram para o TUSS, quando todos usaram o MESMO: {codigo, descricao, guias}."""
    lst = historico_de_para(cur).get(tuss) or []
    return lst[0] if len(lst) == 1 else None


def _aprender_de_para(cur, sid, tuss):
    """TUSS sem correspondência: se os pedidos anteriores usaram sempre o mesmo código, grava no de-para (e audita).
    Não mexe em TUSS desativado no de-para — alguém desligou de propósito. Devolve a linha do mapa ou None."""
    cur.execute("SELECT 1 AS x FROM sr_procedimento WHERE CodigoTUSS = %s", (tuss,))
    if cur.fetchone() or not chave("SR_PORTAL_MOVER"):
        return None
    h = de_para_do_historico(cur, tuss)
    if not h:
        return None
    salvar_de_para(cur, tuss, h["codigo"], h["descricao"])
    guias = ", ".join(h["guias"][:5])
    cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                   VALUES (%s, %s, 'SaudeRecife', 'DE_PARA', %s, 'SGC')""",
                (sid, _usuario_automacao(cur),
                 f"TUSS {tuss} → Saúde Recife {h['codigo']} ({h['descricao']}), o mesmo usado antes no portal (guias {guias}) — {USUARIO}"))
    print(f"[SR_PORTAL] de-para aprendido: TUSS {tuss} -> {h['codigo']} (guias {guias})")
    return {"CodigoTUSS": tuss, "CodigoSR": h["codigo"], "Anestesia": 1}


def tuss_sem_codigo(cur):
    """TUSS das guias do Saúde Recife paradas em Pré Autorização ou Pendente sem código ativo no de-para:
    [{CodigoTUSS, Procedimento, Guias: "M1, M2", Qtd}]. É a fila do que cadastrar."""
    garantir(cur)
    cur.execute("""
        SELECT s.CodigoTUSS, MAX(s.ProcedimentoNome) AS Procedimento,
               GROUP_CONCAT(DISTINCT s.SolicitacaoID ORDER BY s.SolicitacaoID SEPARATOR ', ') AS Guias,
               COUNT(DISTINCT s.SolicitacaoID) AS Qtd
          FROM solicitacoes s
          JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
            ON u.SolicitacaoID = s.SolicitacaoID
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
         WHERE s.ConvenioCod = %s AND h.StatusID IN (%s, %s) AND COALESCE(s.CodigoTUSS, '') <> ''
           AND s.CodigoTUSS NOT IN (SELECT CodigoTUSS FROM sr_procedimento WHERE Ativo = 1)
         GROUP BY s.CodigoTUSS ORDER BY Qtd DESC, Procedimento""", (CONVENIO, PRE_AUTORIZACAO, PENDENTE))
    linhas = cur.fetchall()
    hist = historico_de_para(cur) if linhas else {}
    for r in linhas:
        r["Anteriores"] = hist.get(r["CodigoTUSS"]) or []  # códigos que os pedidos anteriores usaram
    return linhas


def salvar_de_para(cur, tuss, codigo_sr, descricao=None, anestesia=True, ativo=True):
    """Grava (ou atualiza) um TUSS no de-para. Devolve erro ou None."""
    tuss = re.sub(r"\D", "", str(tuss or ""))
    codigo_sr = re.sub(r"\D", "", str(codigo_sr or ""))
    if not tuss:
        return "Informe o código TUSS."
    if not codigo_sr:
        return "Informe o código do Saúde Recife."
    garantir(cur)
    cur.execute("""INSERT INTO sr_procedimento (CodigoTUSS, CodigoSR, Descricao, Anestesia, Ativo) VALUES (%s, %s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE CodigoSR = VALUES(CodigoSR), Descricao = VALUES(Descricao),
                                           Anestesia = VALUES(Anestesia), Ativo = VALUES(Ativo)""",
                (tuss[:20], codigo_sr[:20], (descricao or "").strip()[:200] or None, 1 if anestesia else 0, 1 if ativo else 0))
    return None


def buscar_no_portal(textos):
    """Procura cada texto (TUSS, código ou descrição) na tabela de procedimentos do portal. Só lê.
    Usa a carteira de um paciente do Saúde Recife com guia recente (o campo só abre depois do beneficiário) e
    espera a rodada da automação terminar: o portal guarda o passo do fluxo na sessão do login."""
    from app.utils.sauderecife_portal import buscar_procedimentos
    textos = [t for t in (str(x).strip() for x in textos or []) if t][:15]
    if not textos:
        return {}
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("""SELECT DISTINCT PacienteID FROM solicitacoes WHERE ConvenioCod = %s AND PacienteID IS NOT NULL
                        ORDER BY DataSolicitacao DESC LIMIT 15""", (CONVENIO,))
        pacientes = [r["PacienteID"] for r in cur.fetchall()]
    finally:
        cur.close()
        conn.close()
    cartao = None
    for pac in pacientes:
        try:
            cartao = _carteira(pac)
        except Exception:
            cartao = None
        if cartao:
            break
    if not cartao:
        raise RuntimeError("Nenhum paciente do Saúde Recife com carteira válida no MV para abrir a busca no portal.")
    if not _CICLO.acquire(timeout=300):
        raise RuntimeError("A automação está usando o portal; tente de novo em alguns minutos.")
    try:
        return buscar_procedimentos(textos, cartao)
    finally:
        _CICLO.release()


# --------------------------------------------------------------------------- ciclo

ABERTAS_NO_PORTAL = ("solicitad", "autoriz", "em análise", "em analise", "auditoria", "exig", "pendente", "recebid")
# Guia do portal já USADA: a cirurgia foi feita (ou a guia fechada). Não serve
# para uma solicitação nova — costuma ser a do outro olho ou uma anterior.
# Antes contava como "aberta" e a automação vinculou à ANTONIA DE LIMA DA CRUZ
# (E00072, FACO OD de 24/11) a guia 3870261, já "Realizado(a)".
CONSUMIDAS_NO_PORTAL = ("realizad", "fechad", "confirmad")
ETAPAS_VIVAS = (EM_ANALISE, EXIGENCIA, AUTORIZADA, AUTORIZADA_PARCIAL, 12, 13, 14, 19, 20)  # já pedida / em andamento no SGA
# 2º olho: o portal recusa o mesmo procedimento para o beneficiário enquanto a guia do 1º olho está em análise
# ("Existe uma guia solicitada para esse segurado com o procedimento ..."; a equipe pede o 2º quando o 1º sai
# autorizado: E00064B, I00071B). Nestas etapas do 1º olho o 2º já pode ser pedido.
PRIMEIRO_OLHO_LIBERA = (AUTORIZADA, AUTORIZADA_PARCIAL, 12, 13, 14, 19, 20)
OLHOS = ("OD", "OE")
RECUSA_SEGUNDO_OLHO = "existe uma guia solicitada para esse segurado"


def _outro_olho(lado, outro):
    lado, outro = (lado or "").strip().upper(), (outro or "").strip().upper()
    return lado in OLHOS and outro in OLHOS and lado != outro


def _ja_pedida(cur, p, sid, pedido):
    """Trava contra pedido em dobro. (tipo, autorizacao, texto) se não deve pedir; None se pode.

    1. a automação já pediu (ou ficou no meio do envio) esta guia;
    2. outra guia do SGA do mesmo paciente e do mesmo procedimento já está no portal ou andando no fluxo;
       se ela é do OUTRO olho (OD × OE), não é duplicidade: é o 2º olho, que espera a do 1º sair autorizada
       (tipo "aguardar": fica em Pré Autorização e é pedida sozinha numa rodada seguinte);
    3. o portal já tem guia viva do beneficiário com o mesmo procedimento (pedida à mão ou por outro caminho).
       A guia do portal que é do outro olho não conta.
    No caso 3, se o número não é de outra guia do SGA, a guia é vinculada a ele (tipo "vincular")."""
    from app.utils.sauderecife_portal import consultar_guia, guias_do_beneficiario
    cur.execute("SELECT Etapa, Autorizacao FROM sr_portal WHERE SolicitacaoID = %s", (sid,))
    st = cur.fetchone() or {}
    if st.get("Etapa") in ("solicitada", "enviando"):
        return "travar", st.get("Autorizacao"), (f"Já foi enviada pela automação (guia {st['Autorizacao']})." if st.get("Autorizacao")
                                                 else "Ficou no meio de um envio ao portal: confira no portal e informe o número à mão.")
    cur.execute("SELECT PacienteID, CodigoTUSS, Lateralidade, DataSolicitacao FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (sid,))
    me = cur.fetchone() or {}
    outro_olho = set()  # nº do portal das guias do SGI do outro olho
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
        for outra in cur.fetchall():
            n = _numero_portal(outra.get("NumeroPedido"))
            if _outro_olho(me.get("Lateralidade"), outra.get("Lateralidade")):
                if n:
                    outro_olho.add(n)
                if outra["StatusID"] in PRIMEIRO_OLHO_LIBERA:
                    continue  # 1º olho já autorizado: o 2º pode ser pedido
                return "aguardar", None, (f"2º olho: o portal só aceita depois que a guia do 1º olho ({outra['SolicitacaoID']}, "
                                          f"{outra['Lateralidade']}{f', portal {n}' if n else ''}) for autorizada. Fica em Pré Autorização "
                                          f"e o SGI pede sozinho quando ela sair.")
            return "travar", n, (f"Possível duplicidade: a guia {outra['SolicitacaoID']} do mesmo paciente e do mesmo procedimento "
                                 f"({outra.get('Lateralidade') or '?'}) já está no fluxo{f' (portal {n})' if n else ''}. Não pedida; confira à mão.")
    codigos = {str(x["codigo"]) for x in pedido.get("procedimentos") or [pedido["procedimento"]]}
    for g in guias_do_beneficiario(pedido["cartao"], dias=365, portal=p):
        sit = (g.get("situacao") or "").lower()
        if (g.get("tipo") or "").lower() != "exame" or sit.startswith(CONSUMIDAS_NO_PORTAL) \
                or not sit.startswith(ABERTAS_NO_PORTAL) or sit.startswith("não") or sit.startswith("nao"):
            continue
        if g["autorizacao"] in outro_olho:
            continue  # é a guia do outro olho (já conferida no passo 2)
        det = consultar_guia(g["autorizacao"], portal=p)
        if not det or not any(str(x.get("codigo")) in codigos for x in det.get("procedimentos", [])):
            continue
        cur.execute("""SELECT o.SolicitacaoID, MAX(s.Lateralidade) AS Lateralidade FROM solicitacao_operadora o
                         JOIN solicitacoes s ON s.SolicitacaoID = o.SolicitacaoID
                        WHERE o.SolicitacaoID <> %s AND o.NumeroPedido LIKE %s GROUP BY o.SolicitacaoID LIMIT 1""",
                    (sid, f"%{g['autorizacao']}%"))
        dona = cur.fetchone()
        if dona and _outro_olho(me.get("Lateralidade"), dona.get("Lateralidade")):
            continue  # guia do outro olho, pedida para a outra guia do SGI
        if dona:
            return "travar", g["autorizacao"], (f"O portal já tem a guia {g['autorizacao']} ({det.get('situacao')}) deste procedimento, "
                                                f"ligada à guia {dona['SolicitacaoID']} do SGI. Não pedida; confira à mão.")
        # Só vincula sozinho a guia pedida no portal DEPOIS desta solicitação
        # (alguém pediu à mão para ela). Guia aberta mais antiga pode ser do
        # outro olho ou de outro pedido: o portal não diz o lado.
        criada = g.get("data")
        desde = me.get("DataSolicitacao")
        criada_d = criada.date() if hasattr(criada, "date") else criada
        desde_d = desde.date() if hasattr(desde, "date") else desde
        if not criada_d or not desde_d or criada_d < desde_d:
            quando = criada_d.strftime("%d/%m/%Y") if hasattr(criada_d, "strftime") else "data desconhecida"
            return "travar", g["autorizacao"], (f"O portal já tem a guia {g['autorizacao']} ({det.get('situacao')}, de {quando}) deste "
                                                f"procedimento, anterior a esta solicitação — pode ser do outro olho. "
                                                f"Não pedida nem vinculada; confira à mão.")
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
            erro = _mover(cur, sid, PRE_AUTORIZACAO, EM_ANALISE, f"Guia {ja} no portal do Saúde Recife — em análise ({USUARIO})", automacao=True)
            if erro:
                _registrar(cur, sid, "acompanhando", f"Guia {ja}: não movida para Em Análise ({erro}).", autorizacao=ja)
        conn.commit()
        return
    pedido, falta, config = analisar(cur, sid, p)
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
        if tipo == "aguardar":  # 2º olho: tenta de novo nas próximas rodadas, sem pendência
            _registrar(cur, sid, "aguardando", texto)
            conn.commit()
            resumo["aguardando"] = resumo.get("aguardando", 0) + 1
            return
        if tipo == "vincular" and chave("SR_PORTAL_MOVER"):  # já está no portal e nenhuma outra guia do SGA usa o número
            operadora.salvar(cur, sid, aut, None, USUARIO)
            erro = _mover(cur, sid, PRE_AUTORIZACAO, EM_ANALISE, f"{texto} ({USUARIO})", automacao=True)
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
        procs = pedido.get("procedimentos") or [pr]
        r = solicitar_exame(pedido["cartao"], pedido["crm"], anestesia=any(x["anestesia"] for x in procs),
                            anexos=pedido["anexos"], gravar=gravar, portal=p, antes_de_gravar=enviando,
                            procedimentos=[{"codigo": x["codigo"], "bilateral": x["bilateral"], "quantidade": 1} for x in procs])
    except PortalErro as e:
        cur.execute("SELECT Etapa FROM sr_portal WHERE SolicitacaoID = %s", (sid,))
        enviou = ((cur.fetchone() or {}).get("Etapa") == "enviando")
        if not enviou and RECUSA_SEGUNDO_OLHO in str(e).lower():
            _registrar(cur, sid, "aguardando", f"O portal ainda não aceita: {e} (outra guia do mesmo procedimento em análise). "
                                               f"Fica em Pré Autorização e o SGI tenta de novo nas próximas rodadas.")
            conn.commit()
            resumo["aguardando"] = resumo.get("aguardando", 0) + 1
            return
        _registrar(cur, sid, "enviando" if enviou else "erro",
                   (f"O clique de gravar foi dado e o portal não confirmou: {e} Confira no portal; o SGI não pede de novo." if enviou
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
        erro = _mover(cur, sid, PRE_AUTORIZACAO, EM_ANALISE, f"Solicitada no portal do Saúde Recife: guia {aut} ({USUARIO})", automacao=True)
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


def _guia_substituta(cur, p, sid, cancelada, g):
    """A guia cancelada no portal tem outra VIVA do mesmo procedimento para o paciente?

    É o caso do "Cancelada no Prestador: PEDIDO DUPLICADO": a equipe cancela no
    portal o pedido repetido e mantém o outro. O SGA olhava só o número que
    tinha no Nº do pedido, via "cancelada" e mandava a guia para Pendente —
    como se a solicitação tivesse caído, quando a autorização seguia em outra
    guia do portal (foi a M99911: 3916633 cancelada por duplicidade, 3906165
    autorizada).

    Devolve (numero, detalhe, candidatas): `numero` só quando há UMA candidata
    sem dono no SGA — com duas ou mais não dá para saber qual é deste olho, e o
    portal não informa o lado. `candidatas` lista as encontradas (para o aviso).
    """
    from app.utils.sauderecife_portal import consultar_guia, guias_do_beneficiario
    codigos = {str(x.get("codigo")) for x in g.get("procedimentos", []) if x.get("codigo")}
    if not codigos:
        return None, None, []
    cur.execute("SELECT PacienteID FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (sid,))
    cartao = _carteira((cur.fetchone() or {}).get("PacienteID"))
    if not cartao:
        return None, None, []
    vivas = []
    for x in guias_do_beneficiario(cartao, dias=365, portal=p):
        sit = (x.get("situacao") or "").lower()
        if x.get("autorizacao") == cancelada or (x.get("tipo") or "").lower() != "exame":
            continue
        if sit.startswith(("cancelad", "negad", "não", "nao")) or not sit.startswith(ABERTAS_NO_PORTAL + CONSUMIDAS_NO_PORTAL):
            continue
        det = consultar_guia(x["autorizacao"], portal=p)
        if not det or not codigos & {str(y.get("codigo")) for y in det.get("procedimentos", [])}:
            continue
        cur.execute("SELECT SolicitacaoID FROM solicitacao_operadora WHERE SolicitacaoID <> %s AND NumeroPedido LIKE %s LIMIT 1",
                    (sid, f"%{x['autorizacao']}%"))
        dona = cur.fetchone()
        vivas.append({"autorizacao": x["autorizacao"], "situacao": det.get("situacao"), "data": x.get("data"),
                      "dona": dona["SolicitacaoID"] if dona else None, "det": det})
    livres = [v for v in vivas if not v["dona"]]
    if len(livres) == 1:
        return livres[0]["autorizacao"], livres[0]["det"], vivas
    return None, None, vivas


def _acompanhar(conn, cur, p, sid, status, resumo):
    from app.utils import operadora
    from app.utils.sauderecife_portal import PortalErro, consultar_guia
    cur.execute("SELECT NumeroPedido, NumeroAutorizacao FROM solicitacao_operadora WHERE SolicitacaoID = %s", (sid,))
    op = cur.fetchone() or {}
    aut = _numero_portal(op.get("NumeroPedido"))
    if not aut:
        return
    # Cada olho tem a sua guia no portal. O mesmo nº digitado nos dois cards (M105765 OE com a guia 3930942,
    # que é do OD da M105765B) deixava o olho que nunca foi pedido como Autorizada.
    outro = operadora.outro_olho_com_mesmo_numero(cur, sid)
    if outro:
        _registrar(cur, sid, "erro", f"A guia {aut} do portal é da {outro[0]} ({outro[1]}): cada olho tem a sua guia "
                                     f"no portal. Corrija o Nº do pedido desta guia (ou devolva para Pré Autorização "
                                     f"sem número para o SGI pedir este olho).", autorizacao=aut)
        conn.commit()
        resumo["nao_movidas"] += 1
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
    cur.execute("SELECT Marca FROM solicitacoes WHERE SolicitacaoID = %s LIMIT 1", (sid,))
    geral = ((cur.fetchone() or {}).get("Marca") or "").strip().upper() == MARCA_GERAL
    para, texto = _destino(g)
    motivo = _motivo_portal(g)[:200]
    if texto == "cancelada":
        # Cancelada no portal NÃO quer dizer que a solicitação caiu: costuma ser
        # o pedido repetido que a equipe cancelou, com outra guia viva do mesmo
        # procedimento. Com uma só candidata sem dono, o SGA passa a acompanhar
        # essa; com mais de uma, avisa quais são em vez de só "cancelada".
        try:
            nova, det, vivas = _guia_substituta(cur, p, sid, aut, g)
        except PortalErro as e:
            nova, det, vivas = None, None, []
            print(f"[SR_PORTAL] {sid}: substituta da guia {aut} não consultada: {e}")
        if nova and chave("SR_PORTAL_MOVER"):
            operadora.salvar(cur, sid, nova, None, USUARIO)
            _comentar(cur, sid, f"Portal Saúde Recife — a guia {aut} foi cancelada"
                                + (f" ({motivo})" if motivo else "") + f", mas a guia {nova} do mesmo procedimento está "
                                f"{(det.get('situacao') or 'viva').lower()} no portal. O SGI passou a acompanhar a {nova}.")
            _registrar(cur, sid, "acompanhando", f"Guia {aut} cancelada no portal; segue pela guia {nova} ({det.get('situacao')}).",
                       autorizacao=nova, guia=det)
            conn.commit()
            aut, g = nova, det
            op["NumeroPedido"], op["NumeroAutorizacao"] = nova, None
            para, texto = _destino(g)
            motivo = _motivo_portal(g)[:200]
        elif vivas:
            lista = "; ".join(f"{v['autorizacao']} ({v['situacao']}" + (f", ligada à {v['dona']}" if v["dona"] else "") + ")"
                              for v in vivas)
            sem_dono = [v for v in vivas if not v["dona"]]
            aviso = (f"Guia {aut} cancelada no portal" + (f" ({motivo})" if motivo else "") + ". "
                     + (f"O portal tem outras guias vivas deste procedimento: {lista}. Informe no Nº do pedido qual vale para esta guia."
                        if sem_dono else
                        f"O procedimento segue em outra guia do portal já ligada a outra solicitação do SGI: {lista}. "
                        f"Esta solicitação parece duplicada; confira e encerre a repetida."))
            motivo = aviso[:200]
            texto = "cancelada (há outra guia viva)"
    if geral and para == AUTORIZADA_PARCIAL:
        para = AUTORIZADA  # o Geral não tem Autorizada Parcial: vai para Autorizada e os cortes ficam no comentário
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
    erro = _mover(cur, sid, status, para, comentario, automacao=True, geral=geral)
    if not erro and (para in (NEGADA, AUTORIZADA_PARCIAL, PENDENTE, EXIGENCIA) or texto == "autorizada parcialmente"):  # o motivo aparece no card, nos comentários
        _comentar(cur, sid, f"Portal Saúde Recife — guia {aut} {texto}"
                            + (f" em {g['data_situacao']:%d/%m/%Y}" if g.get("data_situacao") else "")
                            + f". Motivo: {(motivo if texto.startswith('cancelada (') else _motivo_portal(g)) or 'o portal não informou'}.")
    _registrar(cur, sid, "concluida" if not erro else "acompanhando",
               f"Portal: {g['situacao']}." + (f" Motivo: {motivo}." if motivo and para in (NEGADA, AUTORIZADA_PARCIAL, PENDENTE, EXIGENCIA) else "")
               + (f" Não movida: {erro}." if erro else f" Movida para {_nome_status(cur, para)}."), autorizacao=aut, guia=g)
    conn.commit()
    resumo["movidas" if not erro else "nao_movidas"] += 1


# --------------------------------------------------------------------------- ligar pela carteira

MARCA_GERAL = "MAX DAY HOSPITAL"
STAND_BY = "NEOH STAND BY"
LIGAR_ETAPAS = (EM_ANALISE, EXIGENCIA)
LIGAR_POR_RODADA = 30
LIGAR_INTERVALO = 6 * 3600  # a mesma guia sem número é procurada de novo no portal a cada 6 horas
_LIGAR_TENTADA = {}  # SolicitacaoID -> quando foi procurada


def _sem_numero(cur):
    """Guias do Saúde Recife em Em Análise/Exigência sem o nº da guia do portal (pedidas à mão sem informar o número
    ou migradas do NEOH). Fora o stand by do oftalmo do NEOH."""
    ph = ",".join(["%s"] * len(LIGAR_ETAPAS))
    cur.execute(f"""
        SELECT s.SolicitacaoID, h.StatusID, MIN(s.DataSolicitacao) AS Data, MAX(s.PacienteID) AS PacienteID,
               MAX(s.Marca) AS Marca, GROUP_CONCAT(DISTINCT s.CodigoTUSS) AS TUSS, MAX(o.NumeroPedido) AS NumeroPedido
          FROM solicitacoes s
          JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
            ON u.SolicitacaoID = s.SolicitacaoID
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
          LEFT JOIN solicitacao_operadora o ON o.SolicitacaoID = s.SolicitacaoID
         WHERE s.ConvenioCod = %s AND h.StatusID IN ({ph}) AND COALESCE(s.Marca, '') <> %s
         GROUP BY s.SolicitacaoID, h.StatusID
         ORDER BY MIN(s.DataSolicitacao) DESC""", [CONVENIO, *LIGAR_ETAPAS, STAND_BY])
    return [r for r in cur.fetchall() if not _numero_portal(r["NumeroPedido"])]


def _carteira_neoh(cur, sid):
    """Carteirinha anotada na migração do NEOH ("… Carteirinha: X"), no formato do portal; None se não houver."""
    from app.utils.sauderecife_portal import cartao_formatado
    cur.execute("""SELECT sc.ComentarioTexto AS t FROM statuscomentario sc
                     JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = sc.StatusHistoricoID
                    WHERE h.SolicitacaoID = %s AND sc.ComentarioTexto LIKE %s LIMIT 1""", (sid, "%Carteirinha:%"))
    r = cur.fetchone()
    m = re.search(r"Carteirinha:\s*([^·]+)", r["t"]) if r else None
    return cartao_formatado(m.group(1)) if m else None


def _candidatas_portal(cur, p, r, alvo, donas, cache):
    """Guias do portal do mesmo beneficiário (pela carteira) que podem ser desta solicitação: não canceladas nem já
    usadas (realizada, fechada, confirmada, paga), com a situação a partir de 15 dias antes da solicitação, sem dono
    no SGI e com algum procedimento igual ao TUSS (ou ao código do de-para). None se o paciente não tem carteira
    (a do MV ou a já achada no portal; sem elas, a carteirinha anotada na migração do NEOH)."""
    from datetime import timedelta
    from app.utils.sauderecife_portal import consultar_guia, guias_do_beneficiario
    cartao = (_carteira(r["PacienteID"]) if str(r.get("PacienteID") or "").strip().isdigit() else None) \
        or _carteira_neoh(cur, r["SolicitacaoID"])
    if not cartao:
        return None
    if ("benef", cartao) not in cache:
        cache[("benef", cartao)] = guias_do_beneficiario(cartao, dias=400, portal=p)
    desde = (r["Data"] - timedelta(days=15)).date() if r.get("Data") else None
    out = []
    for g in cache[("benef", cartao)]:
        sit, tipo = (g.get("situacao") or "").lower(), (g.get("tipo") or "").lower()
        if tipo.startswith("consulta") or sit.startswith(("cancelad", "pag") + CONSUMIDAS_NO_PORTAL):
            continue
        dg = g["data"].date() if hasattr(g.get("data"), "date") else g.get("data")
        if desde and (not dg or dg < desde):
            continue
        if g["autorizacao"] in donas:
            continue
        if ("guia", g["autorizacao"]) not in cache:
            cache[("guia", g["autorizacao"])] = consultar_guia(g["autorizacao"], portal=p)
        det = cache[("guia", g["autorizacao"])]
        if det and alvo & {str(x.get("codigo")) for x in det.get("procedimentos", [])}:
            out.append(dict(g, det=det))
    return out


def _ligar(conn, cur, p, resumo):
    """Liga a guia sem número à guia do portal, como no IRH: uma candidata só (e que não seja a única de outra
    guia do SGI) grava o Nº do pedido e a guia passa a ser acompanhada na mesma rodada. Várias candidatas, ou a
    mesma para duas guias (os dois olhos), ficam para a equipe com as opções no card."""
    from app.utils import operadora
    from app.utils.sauderecife_portal import PortalErro
    agora = time.time()
    fila = [r for r in _sem_numero(cur) if agora - _LIGAR_TENTADA.get(r["SolicitacaoID"], 0) > LIGAR_INTERVALO][:LIGAR_POR_RODADA]
    if not fila:
        return
    cur.execute("SELECT NumeroPedido, NumeroAutorizacao FROM solicitacao_operadora")
    donas = set()
    for x in cur.fetchall():
        donas |= set(re.findall(r"\b\d{7}\b", f"{x['NumeroPedido'] or ''} {x['NumeroAutorizacao'] or ''}"))
    cur.execute("SELECT CodigoTUSS, CodigoSR FROM sr_procedimento")
    de_para_sr = {str(x["CodigoTUSS"]): str(x["CodigoSR"]) for x in cur.fetchall()}
    cache, achadas = {}, []
    for r in fila:
        _LIGAR_TENTADA[r["SolicitacaoID"]] = agora
        tuss = {t.strip() for t in (r.get("TUSS") or "").split(",") if t.strip()}
        if not tuss:
            continue
        alvo = tuss | {de_para_sr[t] for t in tuss if de_para_sr.get(t)}
        try:
            cands = _candidatas_portal(cur, p, r, alvo, donas, cache)
        except PortalErro as e:
            print(f"[SR_PORTAL] ligar {r['SolicitacaoID']}: {e}")
            continue
        except Exception as e:  # MV fora do ar, guia estranha: segue com as outras
            print(f"[SR_PORTAL] ligar {r['SolicitacaoID']}: {str(e).splitlines()[0][:200]}")
            continue
        if cands is not None:
            achadas.append((r, cands))
    unicas = {}
    for r, cands in achadas:
        if len(cands) == 1:
            unicas.setdefault(cands[0]["autorizacao"], []).append(r["SolicitacaoID"])
    mover = chave("SR_PORTAL_MOVER")
    if mover:
        cur.execute("SET @usuario_id = %s", (_usuario_automacao(cur),))
    for r, cands in achadas:
        sid = r["SolicitacaoID"]
        if not cands:
            continue
        if len(cands) == 1 and len(unicas[cands[0]["autorizacao"]]) > 1:
            outras = ", ".join(x for x in unicas[cands[0]["autorizacao"]] if x != sid)
            _registrar(cur, sid, "ligar", f"A guia {cands[0]['autorizacao']} do portal ({cands[0]['situacao']}) serve para esta "
                                          f"guia e para {outras}. Informe o Nº do pedido no card da certa.")
            resumo["ligar_manual"] += 1
        elif len(cands) == 1:
            x = cands[0]
            txt = (f"Guia {x['autorizacao']} do portal ({x.get('tipo')}, {x['situacao']}) ligada a esta guia pela carteira "
                   f"(mesmo beneficiário e procedimento).")
            if mover:
                operadora.salvar(cur, sid, x["autorizacao"], None, USUARIO)
                _comentar(cur, sid, f"Portal Saúde Recife — {txt} O SGI passou a acompanhá-la.")
                _registrar(cur, sid, "acompanhando", txt, autorizacao=x["autorizacao"])
            else:
                _registrar(cur, sid, "ligar", txt + " (SR_PORTAL_MOVER desligado: não gravado.)", autorizacao=x["autorizacao"])
            resumo["ligadas"].append(f"{sid}: {x['autorizacao']}")
        else:
            lista = ", ".join(f"{x['autorizacao']} ({x.get('tipo')}, {x['situacao']})" for x in cands)
            _registrar(cur, sid, "ligar", f"Mais de uma guia do portal pode ser desta: {lista}. Informe o Nº do pedido no card.")
            resumo["ligar_manual"] += 1
        conn.commit()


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


def pode_pedir_agora(status_id, convenio_cod, etapa_portal):
    """O botão "Pedir pela automação" do card: guia do Saúde Recife em Pré Autorização que a integração ainda
    não pediu nem está pedindo."""
    return (ligada() and str(convenio_cod or "") == str(CONVENIO) and str(status_id) == str(PRE_AUTORIZACAO)
            and etapa_portal not in ("solicitada", "enviando", "acompanhando"))


def pedir_agora(sid, usuario=None):
    """Pede ESTA guia no portal agora, sem esperar a rodada de 30 minutos (botão "Pedir pela automação").

    Faz o mesmo que a rodada faz com a guia (`_solicitar`): confere a documentação, trava duplicidade, converte
    os anexos para PDF e grava no portal (com SR_PORTAL_SOLICITAR=1). Espera a rodada em andamento terminar
    (no máximo 5 min). Devolve a linha de sr_portal da guia ao final."""
    if not _CICLO.acquire(timeout=300):
        return {"Etapa": "erro", "Mensagem": "A automação está ocupada; tente de novo em alguns minutos."}
    from app.utils.sauderecife_portal import PortalErro, sessao
    resumo = {"pre_autorizacao": 1, "pendentes": 0, "prontas": 0, "solicitadas": 0, "erros": 0,
              "acompanhadas": 0, "consultadas": 0, "movidas": 0, "moveria": 0, "nao_movidas": 0}
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        garantir(cur)
        if usuario:
            _registrar(cur, sid, "pronta", f"Pedido pela automação solicitado por {usuario}.")
        conn.commit()
        try:
            with sessao() as p:
                _solicitar(conn, cur, p, sid, resumo)
        except PortalErro as e:
            conn.rollback()
            _registrar(cur, sid, "erro", f"Portal indisponível: {e}")
            conn.commit()
        except Exception as e:
            conn.rollback()
            _registrar(cur, sid, "erro", f"Falha na automação: {str(e).splitlines()[0][:300]}")
            conn.commit()
            traceback.print_exc()
        cur.execute("SELECT * FROM sr_portal WHERE SolicitacaoID = %s", (sid,))
        return cur.fetchone() or {}
    finally:
        cur.close()
        conn.close()
        _CICLO.release()
        print(f"[SR_PORTAL] pedir agora {sid}: {json.dumps(resumo, default=str, ensure_ascii=False)}")


def novas_em_pre_autorizacao(cur):
    """Guias do Saúde Recife que ENTRARAM em Pré Autorização depois da última vez que a integração olhou
    para elas (ou que ela nunca viu). Pega qualquer caminho de entrada (mover etapa, Fluxo, pendência
    resolvida, correção à mão) sem depender de cada tela avisar."""
    cur.execute("""
        SELECT h.SolicitacaoID
          FROM (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
          JOIN (SELECT DISTINCT SolicitacaoID FROM solicitacoes WHERE ConvenioCod = %s) s ON s.SolicitacaoID = h.SolicitacaoID
          LEFT JOIN sr_portal p ON p.SolicitacaoID = h.SolicitacaoID
         WHERE h.StatusID = %s
           AND (p.SolicitacaoID IS NULL OR p.AtualizadoEm < h.DataRegistro)
           AND COALESCE(p.Etapa, '') NOT IN ('solicitada', 'enviando')
         ORDER BY h.DataRegistro""", (CONVENIO, PRE_AUTORIZACAO))
    return [r["SolicitacaoID"] for r in cur.fetchall()]


def novas_em_acompanhamento(cur):
    """Guias do Saúde Recife que chegaram em Em Análise/Exigência depois da última vez que a integração olhou para
    elas (p.ex. pedidas à mão no portal) e têm o Nº do pedido: o vigia consulta o portal na hora, sem esperar a
    rodada, para o card trocar o aviso da etapa anterior pela situação do portal."""
    ph = ",".join(["%s"] * len(ACOMPANHADAS))
    cur.execute(f"""
        SELECT h.SolicitacaoID, h.StatusID, o.NumeroPedido
          FROM (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
          JOIN (SELECT DISTINCT SolicitacaoID FROM solicitacoes WHERE ConvenioCod = %s) s ON s.SolicitacaoID = h.SolicitacaoID
          JOIN solicitacao_operadora o ON o.SolicitacaoID = h.SolicitacaoID
          LEFT JOIN sr_portal p ON p.SolicitacaoID = h.SolicitacaoID
         WHERE h.StatusID IN ({ph}) AND (p.SolicitacaoID IS NULL OR p.AtualizadoEm < h.DataRegistro)
         ORDER BY h.DataRegistro""", (CONVENIO, *ACOMPANHADAS))
    return [r for r in cur.fetchall() if _numero_portal(r["NumeroPedido"])]


_TENTADAS = {}  # SolicitacaoID -> quando o vigia consultou (não insiste a cada minuto se o portal falhar)


def vigiar_acompanhamento():
    """Uma passada do vigia: consulta no portal as guias que acabaram de entrar em Em Análise/Exigência."""
    from app.utils.sauderecife_portal import PortalErro, sessao
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        garantir(cur)
        conn.commit()
        agora = time.time()
        novas = [g for g in novas_em_acompanhamento(cur) if agora - _TENTADAS.get(g["SolicitacaoID"], 0) > 900][:20]
        if not novas or not _CICLO.acquire(blocking=False):
            return []
        try:
            resumo = {"consultadas": 0, "movidas": 0, "moveria": 0, "nao_movidas": 0}
            with sessao() as p:
                for g in novas:
                    _TENTADAS[g["SolicitacaoID"]] = agora
                    try:
                        _acompanhar(conn, cur, p, g["SolicitacaoID"], g["StatusID"], resumo)
                    except Exception as e:
                        conn.rollback()
                        print(f"[SR_PORTAL] vigia {g['SolicitacaoID']}: {e}")
            print(f"[SR_PORTAL] entrada em acompanhamento: {[g['SolicitacaoID'] for g in novas]} {resumo}")
        except PortalErro as e:
            print(f"[SR_PORTAL] vigia de acompanhamento: {e}")
        finally:
            _CICLO.release()
        return [g["SolicitacaoID"] for g in novas]
    finally:
        cur.close()
        conn.close()


def vigiar_entradas():
    """Uma passada do vigia: pede no portal, na hora, cada guia que acabou de chegar em Pré Autorização."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        garantir(cur)
        conn.commit()
        novas = novas_em_pre_autorizacao(cur)
    finally:
        cur.close()
        conn.close()
    for sid in novas:
        try:
            est = pedir_agora(sid) or {}
            print(f"[SR_PORTAL] entrada em Pré Autorização {sid}: {est.get('Etapa')} · {(est.get('Mensagem') or '')[:160]}")
        except Exception:
            traceback.print_exc()
    return novas


def _rodar(limite):
    from app.utils.sauderecife_portal import PortalErro, sessao
    resumo = {"pre_autorizacao": 0, "pendentes": 0, "prontas": 0, "solicitadas": 0, "erros": 0, "acompanhadas": 0, "consultadas": 0,
              "movidas": 0, "moveria": 0, "nao_movidas": 0, "ligadas": [], "ligar_manual": 0, "inicio": datetime.now()}
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        garantir(cur)
        conn.commit()
        pre = _guias(cur, (PRE_AUTORIZACAO,))[:limite]
        acomp = _guias(cur, ACOMPANHADAS)
        resumo["pre_autorizacao"] = len(pre)
        if not pre and not acomp:
            return resumo
        with sessao() as p:
            try:
                _ligar(conn, cur, p, resumo)
            except Exception:
                conn.rollback()
                traceback.print_exc()
            # só as que têm o nº da guia do portal (as sem número não têm o que consultar e tomavam o limite)
            cur.execute("SELECT SolicitacaoID, NumeroPedido FROM solicitacao_operadora")
            com_numero = {x["SolicitacaoID"] for x in cur.fetchall() if _numero_portal(x["NumeroPedido"])}
            acomp = [g for g in acomp if g["SolicitacaoID"] in com_numero][:limite * 2]
            resumo["acompanhadas"] = len(acomp)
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
    """Sobe o ciclo em segundo plano (uma vez por processo). Cada volta confere a chave SR_PORTAL_AUTOMACAO
    (Configurações › Integrações ou .env): ligar e desligar pela tela vale sem reiniciar o serviço."""
    global _iniciado
    if _iniciado:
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
            if 6 <= hora < 22 and chave("SR_PORTAL_AUTOMACAO"):  # fora do expediente o portal não anda
                try:
                    rodar_uma_vez()
                except Exception:
                    traceback.print_exc()
            time.sleep(intervalo)

    threading.Thread(target=laco, name="sr-portal", daemon=True).start()

    # Vigia de entrada: a guia que chega em Pré Autorização é conferida e pedida no portal em até 1 minuto,
    # sem esperar a rodada de 30. Só com o pedido automático ligado (SR_PORTAL_SOLICITAR=1).
    def vigia():
        time.sleep(120)
        while True:
            if 6 <= datetime.now().hour < 22 and chave("SR_PORTAL_SOLICITAR") and ligada():
                try:
                    vigiar_entradas()
                except Exception:
                    traceback.print_exc()
            # Guia que mudou para Em Análise/Exigência (pedida à mão no portal): consulta na hora.
            if 6 <= datetime.now().hour < 22 and chave("SR_PORTAL_AUTOMACAO"):
                try:
                    vigiar_acompanhamento()
                except Exception:
                    traceback.print_exc()
            time.sleep(60)

    threading.Thread(target=vigia, name="sr-portal-entrada", daemon=True).start()
