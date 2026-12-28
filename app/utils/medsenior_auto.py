"""MedSênior: o SGI acompanha no portal os pedidos já feitos e move a etapa sozinho.

Só LÊ o portal (app/utils/medsenior_portal.py). O pedido no portal continua sendo feito pela equipe.
A ligação entre a solicitação do SGI e o pedido do portal é o "Nº do pedido" (solicitacao_operadora):
o número de 8 dígitos do pedido no portal da MedSênior (TopSaúde).

Acompanha as guias da MedSênior (convênio 61) em Em Análise (6), Pendente (7) e Exigência (8). A resposta
sai dos procedimentos do pedido (situação de cada item) e da situação do pedido:

  "Autorização OK, pendente executante"         -> Autorizado - Falta Guia MedSênior (39): aprovado, guia não liberada
  pedido "Autorizado" (guia liberada, com senha) -> Autorizada (9); Autorizada Parcialmente (10) se algo negado
  todos os itens Negados                        -> Negada (11), com o motivo da Carta Negativa
  pedido Cancelado                              -> Pendente (7)
  pedido em exigência                           -> Exigência (8)
  algum item ainda em análise                   -> fica

Só move pelo que status_transicao (modo cirurgia) permite, como a tela.

Chaves (Configurações › Integrações; sem elas, o .env), desligadas por padrão:
  MEDSENIOR_AUTOMACAO=1   liga o ciclo em segundo plano (a cada MEDSENIOR_INTERVALO_MIN, padrão 30, das 6h às 22h)
  MEDSENIOR_MOVER=1       grava no SGI (etapas, números, comentários); sem ela só registra o que faria
"""
import json
import os
import re
import threading
import time
import traceback
from datetime import datetime

from app.utils.database import get_mysql_connection
from app.utils.esquema import uma_vez

CONVENIO = 61
PENDENTE, EM_ANALISE, EXIGENCIA, AUTORIZADA, AUTORIZADA_PARCIAL, NEGADA = 7, 6, 8, 9, 10, 11
FALTA_GUIA = 39  # "Autorizado - Falta Guia MedSênior" (scripts/criar_status_falta_guia_medsenior.py)
ACOMPANHADAS = (EM_ANALISE, PENDENTE, EXIGENCIA, FALTA_GUIA)
USUARIO = "Automação MedSênior"
LOGIN_USUARIO = "automacao.medsenior"
_iniciado = False
_CICLO = threading.Lock()

DDL = """CREATE TABLE IF NOT EXISTS medsenior_portal (
           SolicitacaoID  VARCHAR(20)   NOT NULL PRIMARY KEY,
           Pedido         VARCHAR(60)   NULL,
           Etapa          VARCHAR(20)   NOT NULL,
           Situacao       VARCHAR(80)   NULL,
           Mensagem       VARCHAR(1000) NULL,
           AtualizadoEm   DATETIME      NOT NULL
       ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""


def chave(nome):
    """Chave da automação: a de Configurações › Integrações; sem ela, a do .env."""
    from app.utils.credenciais import opcao
    return opcao(nome)


def garantir(cur):
    if uma_vez("medsenior_portal"):
        cur.execute(DDL)


def _registrar(cur, sid, etapa, mensagem, pedido=None, situacao=None):
    cur.execute("""INSERT INTO medsenior_portal (SolicitacaoID, Pedido, Etapa, Situacao, Mensagem, AtualizadoEm)
                   VALUES (%s, %s, %s, %s, %s, NOW())
                   ON DUPLICATE KEY UPDATE Pedido = COALESCE(VALUES(Pedido), Pedido), Etapa = VALUES(Etapa),
                       Situacao = COALESCE(VALUES(Situacao), Situacao), Mensagem = VALUES(Mensagem), AtualizadoEm = NOW()""",
                (sid, pedido, etapa, (situacao or "")[:80] or None, (mensagem or "")[:1000] or None))


def estados(cur, ids):
    """{SolicitacaoID: linha de medsenior_portal}."""
    ids = [i for i in (ids or []) if i]
    if not ids:
        return {}
    garantir(cur)
    cur.execute(f"SELECT * FROM medsenior_portal WHERE SolicitacaoID IN ({','.join(['%s'] * len(ids))})", ids)
    return {r["SolicitacaoID"]: r for r in cur.fetchall()}


# --------------------------------------------------------------------------- SGI

def _usuario_automacao(cur):
    cur.execute("SELECT UsuarioID FROM usuarios WHERE Login = %s", (LOGIN_USUARIO,))
    r = cur.fetchone()
    if r:
        return r["UsuarioID"]
    cur.execute("INSERT INTO usuarios (Nome, Login, Ativo) VALUES (%s, %s, 0)", (USUARIO, LOGIN_USUARIO))
    return cur.lastrowid


def _comentar(cur, sid, texto):
    cur.execute("SELECT MAX(StatusHistoricoID) AS h FROM autorizacaostatushistorico WHERE SolicitacaoID = %s", (sid,))
    h = (cur.fetchone() or {}).get("h")
    if h:
        cur.execute("""INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro)
                       VALUES (%s, %s, %s, NOW())""", (h, _usuario_automacao(cur), texto[:1000]))


def numeros(texto):
    """Nº(s) de pedido do portal (8 dígitos) no campo Nº do pedido."""
    vistos = []
    for n in re.findall(r"(?<!\d)(\d{8})(?!\d)", str(texto or "")):
        if n not in vistos:
            vistos.append(n)
    return vistos


def _guias_sgi(cur):
    """Guias da MedSênior nas etapas acompanhadas, com o Nº do pedido."""
    ph = ",".join(["%s"] * len(ACOMPANHADAS))
    cur.execute(f"""
        SELECT s.SolicitacaoID, h.StatusID, o.NumeroPedido, o.NumeroAutorizacao
          FROM solicitacoes s
          JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
            ON u.SolicitacaoID = s.SolicitacaoID
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
          LEFT JOIN solicitacao_operadora o ON o.SolicitacaoID = s.SolicitacaoID
         WHERE s.ConvenioCod = %s AND h.StatusID IN ({ph})
         GROUP BY s.SolicitacaoID, h.StatusID, o.NumeroPedido, o.NumeroAutorizacao""", [CONVENIO, *ACOMPANHADAS])
    return cur.fetchall()




# --------------------------------------------------------------------------- portal -> destino

def _tipo_item(sit):
    s = (sit or "").lower()
    if s.startswith("aprovad") or s.startswith("autorizad") or s.startswith("liberad"):
        return "aprovado"
    if s.startswith("negad") or s.startswith("glosad") or s.startswith("indeferid"):
        return "negado"
    if s.startswith("cancelad"):
        return "cancelado"
    return "analise"


def _exigencia(d):
    textos = [d.get("situacao") or ""] + [s.get("situacao") or "" for s in d.get("sequencias") or []]
    return any("exig" in t.lower() for t in textos)


def _tipo_seq(sit):
    s = (sit or "").lower()
    if s.startswith("autoriz"):
        return "aprovado"
    if s.startswith("negad") or s.startswith("indeferid"):
        return "negado"
    if s.startswith("cancelad"):
        return "cancelado"
    return "analise"


def avaliar(pedidos):
    """pedidos = [dados do portal]. Devolve (destino ou None, situação resumida, itens negados, senha).

    Decide pela situação de cada sequência (Autorizado/Negado/Cancelado); enquanto alguma estiver em análise,
    fica. O item "Aprovado" sozinho não basta: a auditoria pré-aprova itens com a sequência ainda em análise."""
    itens = [i for d in pedidos for i in d.get("itens") or []]
    seqs = [_tipo_seq(s.get("situacao")) for d in pedidos for s in d.get("sequencias") or []]
    situacao = " / ".join(sorted({d.get("situacao") or "?" for d in pedidos}))
    senha = next((s["senha"] for d in pedidos for s in d.get("sequencias") or [] if (s.get("senha") or "").strip()), None)
    negados = [i for i in itens if _tipo_item(i.get("situacao")) == "negado"]
    if any(_exigencia(d) for d in pedidos):
        return EXIGENCIA, situacao, negados, senha
    if not seqs or "analise" in seqs:
        return None, situacao, negados, senha
    vivas = [t for t in seqs if t != "cancelado"]
    if not vivas:
        return PENDENTE, situacao, negados, senha
    if "aprovado" in vivas:
        aprovados = [i for i in itens if _tipo_item(i.get("situacao")) == "aprovado"]
        if not aprovados:
            return NEGADA, situacao, negados, senha
        # "Autorização OK, pendente executante": aprovado, mas a guia ainda não foi liberada pela MedSênior.
        if any((d.get("situacao") or "").lower().startswith("autorização ok") or
               "pendente executante" in (d.get("situacao") or "").lower() for d in pedidos):
            return FALTA_GUIA, situacao, negados, senha
        return (AUTORIZADA_PARCIAL if negados or "negado" in vivas else AUTORIZADA), situacao, negados, senha
    return NEGADA, situacao, negados, senha


# Glosas que a Carta Negativa cita sem descrição na tela do pedido.
GLOSA_NOME = {"36": "Cobertura parcial temporária (CPT) - doença ou lesão preexistente"}


def _motivo(pedidos, negados):
    """O motivo da negativa como a MedSênior registrou: as ocorrências "Carta Negativa" (glosa citada e o
    texto da carta, ex. CPT e CID). Sem elas, as glosas que barraram (IND_LIBERACAO 1)."""
    partes = []

    def add(t):
        t = re.sub(r"\s+", " ", (t or "")).strip(" .;")
        if t and t not in partes:
            partes.append(t)

    for i in negados:
        add(f"negado: {i.get('codigo')} {i.get('descricao') or ''}")
    glosas = {g.get("codigo"): g for d in pedidos for g in d.get("glosas") or []}
    cartas = [o for d in pedidos for o in d.get("ocorrencias") or [] if "carta negativa" in (o.get("tipo") or "").lower()]
    for o in cartas:
        for cod in re.findall(r"Glosa:\s*(\d+)", o.get("obs_operadora") or ""):
            g = glosas.get(cod) or {}
            nome = g.get("descricao") or GLOSA_NOME.get(cod)
            add(f"glosa {cod}" + (f" - {nome}" if nome else "")
                + (f" ({g['obs'][:150]})" if g.get("obs") else ""))
        add(o.get("obs"))
    if not cartas:
        for g in glosas.values():
            if g.get("liberacao") == "1":
                add(g.get("descricao") + (f" ({g['obs'][:150]})" if g.get("obs") else ""))
    return " · ".join(partes)[:400]


# --------------------------------------------------------------------------- ciclo

def _acompanhar(conn, cur, p, r, resumo):
    from app.utils import operadora
    from app.utils.sauderecife_auto import _mover, _nome_status
    sid, status = r["SolicitacaoID"], r["StatusID"]
    mover = chave("MEDSENIOR_MOVER")
    nums = numeros(r["NumeroPedido"])
    if not nums:
        return
    resumo["acompanhadas"] += 1
    rotulo = ", ".join(nums)
    if mover:
        cur.execute("SET @usuario_id = %s", (_usuario_automacao(cur),))  # auditoria no nome da automação
    pedidos, faltam = [], []
    for n in nums:
        d = p.pedido(n)
        (pedidos.append(d) if d else faltam.append(n))
    if faltam:
        _registrar(cur, sid, "erro", f"O portal não mostra o pedido {', '.join(faltam)} (Nº do pedido) para o Max Day.",
                   pedido=rotulo)
        conn.commit()
        return
    para, sit, negados, senha = avaliar(pedidos)
    if status == PENDENTE and para == PENDENTE:
        para = None
    if status == FALTA_GUIA and para == EM_ANALISE:
        para = None
    if not para or para == status:
        _registrar(cur, sid, "acompanhando", f"Portal: pedido {rotulo} {sit.lower()}.", pedido=rotulo, situacao=sit)
        conn.commit()
        return
    motivo = _motivo(pedidos, negados) if para in (NEGADA, AUTORIZADA_PARCIAL, EXIGENCIA, PENDENTE) else ""
    if not mover:
        _registrar(cur, sid, "acompanhando",
                   f"Portal: pedido {rotulo} {sit.lower()}. Iria para {_nome_status(cur, para)} (MEDSENIOR_MOVER desligado).",
                   pedido=rotulo, situacao=sit)
        conn.commit()
        resumo["moveria"].append(f"{sid}: {_nome_status(cur, status)} -> {_nome_status(cur, para)} (pedido {rotulo} {sit})")
        return
    # A etapa pode ter mudado enquanto o portal era lido (pela equipe ou por outra volta): confere de novo.
    cur.execute("""SELECT StatusID FROM autorizacaostatushistorico WHERE SolicitacaoID = %s
                   ORDER BY StatusHistoricoID DESC LIMIT 1""", (sid,))
    if (cur.fetchone() or {}).get("StatusID") != status:
        conn.commit()
        return
    if para in (AUTORIZADA, AUTORIZADA_PARCIAL):
        operadora.salvar(cur, sid, r["NumeroPedido"], senha or nums[0], USUARIO)
    comentario = (f"Pedido {rotulo} {sit.lower()} no portal da MedSênior" + (f" · {motivo}" if motivo else "") + f" ({USUARIO})")
    erro = _mover(cur, sid, status, para, comentario)
    if not erro:
        _comentar(cur, sid, _texto_mudanca(rotulo, sit, status, para, senha or nums[0], motivo, _nome_status, cur))
    _registrar(cur, sid, "concluida" if not erro else "acompanhando",
               f"Portal: pedido {rotulo} {sit.lower()}." + (f" Não movida: {erro}." if erro else f" Movida para {_nome_status(cur, para)}."),
               pedido=rotulo, situacao=sit)
    conn.commit()
    if erro:
        resumo["nao_movidas"].append(f"{sid}: {erro}")
    else:
        resumo["movidas"].append(f"{sid}: {_nome_status(cur, status)} -> {_nome_status(cur, para)} (pedido {rotulo})")


def _texto_mudanca(rotulo, sit, de, para, senha, motivo, nome_status, cur):
    """Na autorização, no formato que a equipe usa: "Pedido nº X aprovado, Senha autorização: Y"."""
    if para == FALTA_GUIA:
        return (f"Pedido nº {rotulo} aprovado no portal da MedSênior, mas a guia ainda não foi liberada "
                f"(situação \"{sit}\"). Quando o portal mostrar Autorizado, a guia vai para Autorizada com a senha.")
    if para in (AUTORIZADA, AUTORIZADA_PARCIAL):
        txt = (f"Pedido nº {rotulo} aprovado{' parcialmente' if para == AUTORIZADA_PARCIAL else ''}, "
               f"Senha autorização: {senha}")
        if motivo:
            txt += f"\r\nMotivo: {motivo}"
        return txt
    txt = (f"Movida automaticamente de {nome_status(cur, de)} para {nome_status(cur, para)} pela {USUARIO}: "
           f"pedido {rotulo} {sit.lower()} no portal da MedSênior.")
    if motivo:
        txt += f" Motivo: {motivo}."
    return txt


def _rodar(portal=None, assistida=None):
    """Uma volta. portal: já logado (login assistido de Integrações); sem ele, abre a sessão.
    assistida: recebe o andamento ("12 de 26") para a tela."""
    from contextlib import nullcontext
    from app.utils.medsenior_portal import PortalErro, sessao
    resumo = {"acompanhadas": 0, "movidas": [], "moveria": [], "nao_movidas": [], "erros": 0, "inicio": datetime.now()}
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        # Uma volta por vez entre processos (serviço e terminal): duas juntas registravam a mudança em dobro.
        cur.execute("SELECT GET_LOCK('sgi_medsenior_portal', 0) AS ok")
        if not (cur.fetchone() or {}).get("ok"):
            resumo["ignorado"] = "outra volta da MedSênior em andamento"
            return resumo
        garantir(cur)
        conn.commit()
        guias = [r for r in _guias_sgi(cur) if numeros(r["NumeroPedido"])]
        if not guias:
            return resumo
        if assistida is not None:
            resumo["origem"] = f"login assistido por {assistida.usuario}"
        with (nullcontext(portal) if portal is not None else sessao()) as p:
            for n, r in enumerate(guias, 1):
                if assistida is not None:
                    assistida.progresso = f"{n} de {len(guias)}"
                try:
                    _acompanhar(conn, cur, p, r, resumo)
                except PortalErro as e:
                    conn.rollback()
                    resumo["erros"] += 1
                    _registrar(cur, r["SolicitacaoID"], "erro", f"Portal: {e}")
                    conn.commit()
                except Exception as e:
                    conn.rollback()
                    resumo["erros"] += 1
                    print(f"[MEDSENIOR_PORTAL] {r['SolicitacaoID']}: {e}")
                    traceback.print_exc()
    except PortalErro as e:
        resumo["erro_portal"] = str(e)
    finally:
        cur.close()
        conn.close()
    resumo["fim"] = datetime.now()
    print(f"[MEDSENIOR_PORTAL] ciclo: {json.dumps(resumo, default=str, ensure_ascii=False)}")
    return resumo


def rodar_uma_vez():
    if not _CICLO.acquire(blocking=False):
        return {"ignorado": True}
    try:
        return _rodar()
    finally:
        _CICLO.release()


def rodar_com_portal(portal, assistida=None):
    """Volta pedida pelo botão Atualizar MedSênior, com o portal já logado. Espera a volta automática
    terminar (até 2 min) em vez de desistir: quem marcou o captcha quer ver o resultado."""
    if not _CICLO.acquire(timeout=120):
        return {"ignorado": "outra volta da MedSênior em andamento"}
    try:
        return _rodar(portal, assistida)
    finally:
        _CICLO.release()


def iniciar():
    """Sobe o ciclo em segundo plano (uma vez por processo). Cada volta confere a chave MEDSENIOR_AUTOMACAO
    (Configurações › Integrações ou .env): ligar e desligar pela tela vale sem reiniciar o serviço."""
    global _iniciado
    if _iniciado:
        return
    _iniciado = True
    try:
        intervalo = max(10, int(os.getenv("MEDSENIOR_INTERVALO_MIN", "30"))) * 60
    except ValueError:
        intervalo = 1800

    def laco():
        time.sleep(210)  # depois do Saúde Recife (90 s) e do Sassepe (150 s): um navegador por vez
        while True:
            if 6 <= datetime.now().hour < 22 and chave("MEDSENIOR_AUTOMACAO"):
                try:
                    rodar_uma_vez()
                except Exception:
                    traceback.print_exc()
            time.sleep(intervalo)

    threading.Thread(target=laco, name="medsenior-portal", daemon=True).start()
