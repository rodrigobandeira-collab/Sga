"""IRH Sassepe: o SGA acompanha no portal as guias já pedidas e move a etapa sozinho.

Só LÊ o portal (app/utils/sassepe_portal.py) — o pedido continua sendo feito pela equipe no portal. A ligação
entre a solicitação do SGA e a guia do portal é o "Nº do pedido" (solicitacao_operadora): o número de 7
dígitos da guia SP/SADT.

Acompanha as guias do IRH (convênio 39) em Em Análise (6), Pendente (7) e Exigência (8). Situação no portal:

  AUTORIZADA / EXECUTADA            -> Autorizada (9); Autorizada Parcialmente (10) se algum procedimento negado
  AUTORIZADA_PARCIALMENTE           -> Autorizada Parcialmente (10)
  NEGADA                            -> Negada (11), com o motivo
  CANCELADA                         -> Pendente (7) — a não ser que haja OUTRA guia viva do mesmo procedimento
                                       para o paciente, sem dono no SGA: aí o SGA passa a acompanhar essa
  AGUARDANDO_DOCUMENTACAO_PRESTADOR -> Exigência (8)
  EM_ANALISE / EM_REANALISE / ...   -> fica

Com OPME (pedido de OPME vivo na solicitação): a guia só vai para Autorizada quando a SP/SADT E a guia de OPME
(SOLICITACAO_DE_OPME) estiverem autorizadas. Enquanto o OPME não sai, a guia fica onde está com a marca
"aguardando OPME" (irh_portal.Etapa = 'aguardando_opme') — e é essa marca que libera pedir o OPME no SGA, já
que no IRH o OPME só é pedido com a cirurgia autorizada pelo convênio (app/routes/opme.py, bloqueio_pedir).
A guia de OPME é a do campo "Guia" da Autorização de OPME; sem ele, a única SOLICITACAO_DE_OPME do mesmo
beneficiário aberta depois da SP/SADT. A situação dela também atualiza a Autorização de OPME do pedido.

Só move pelo que status_transicao (modo cirurgia) permite, como a tela.

Chaves no .env (desligadas por padrão):
  SASSEPE_AUTOMACAO=1   liga o ciclo em segundo plano (a cada SASSEPE_INTERVALO_MIN, padrão 30, das 6h às 22h)
  SASSEPE_MOVER=1       grava no SGA (etapas, números, comentários, OPME); sem ela só registra o que faria
"""
import json
import os
import re
import threading
import time
import traceback
from datetime import datetime, timedelta

from app.utils import irh_guias as ig
from app.utils import operadora
from app.utils.database import get_mysql_connection
from app.utils.esquema import uma_vez

CONVENIO = 39
EM_ANALISE, PENDENTE, EXIGENCIA, AUTORIZADA, AUTORIZADA_PARCIAL, NEGADA = 6, 7, 8, 9, 10, 11
ACOMPANHADAS = (EM_ANALISE, PENDENTE, EXIGENCIA)
# Geral (fluxo do NEOH, app/utils/fluxo_geral.py): NA OPERADORA é o 6 e só vai para AUTORIZADO (9) ou NEGADO (11).
MARCA_GERAL = "MAX DAY HOSPITAL"
# Etapas em que a guia só tem a família (internação, OPME, medicamento) atualizada para a tela, sem mover.
REFRESCAR = (9, 10, 12, 14, 13, 28, 29, 30)
USUARIO = "Automação IRH Sassepe"
LOGIN_USUARIO = "automacao.irh_sassepe"
_iniciado = False
_CICLO = threading.Lock()

SIT_AUTORIZADA = ("AUTORIZADA", "EXECUTADA")
SIT_NOME = {
    "AUTORIZADA": "autorizada", "EXECUTADA": "executada", "AUTORIZADA_PARCIALMENTE": "autorizada parcialmente",
    "NEGADA": "negada", "CANCELADA": "cancelada", "AGUARDANDO_DOCUMENTACAO_PRESTADOR": "aguardando documentação",
    "EM_ANALISE": "em análise", "EM_REANALISE": "em reanálise", "DOCUMENTACAO_EM_ANALISE": "documentação em análise",
}
# Situação da guia de OPME no portal -> etapa da Autorização de OPME (opme_pedido.AutEtapa)
OPME_AUT = {"EM_ANALISE": "em_analise", "EM_REANALISE": "em_analise", "DOCUMENTACAO_EM_ANALISE": "em_analise",
            "AGUARDANDO_DOCUMENTACAO_PRESTADOR": "exigencia", "AUTORIZADA": "autorizada", "EXECUTADA": "autorizada",
            "AUTORIZADA_PARCIALMENTE": "parcial", "NEGADA": "negada"}

DDL = """CREATE TABLE IF NOT EXISTS irh_portal (
           SolicitacaoID  VARCHAR(20)   NOT NULL PRIMARY KEY,
           Guia           VARCHAR(20)   NULL,
           GuiaOpme       VARCHAR(20)   NULL,
           Etapa          VARCHAR(20)   NOT NULL,
           Situacao       VARCHAR(60)   NULL,
           SituacaoOpme   VARCHAR(60)   NULL,
           Mensagem       VARCHAR(1000) NULL,
           AtualizadoEm   DATETIME      NOT NULL
       ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""


def chave(nome):
    """Chave da automação: a de Configurações › Integrações; sem ela, a do .env."""
    from app.utils.credenciais import opcao
    return opcao(nome)


def garantir(cur):
    if uma_vez("irh_portal"):
        cur.execute(DDL)


def sit_nome(s):
    return SIT_NOME.get(s or "", (s or "").replace("_", " ").lower())


def _registrar(cur, sid, etapa, mensagem, guia=None, situacao=None, guia_opme=None, situacao_opme=None):
    cur.execute("""INSERT INTO irh_portal (SolicitacaoID, Guia, GuiaOpme, Etapa, Situacao, SituacaoOpme, Mensagem, AtualizadoEm)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
                   ON DUPLICATE KEY UPDATE Guia = COALESCE(VALUES(Guia), Guia), GuiaOpme = COALESCE(VALUES(GuiaOpme), GuiaOpme),
                       Etapa = VALUES(Etapa), Situacao = COALESCE(VALUES(Situacao), Situacao),
                       SituacaoOpme = COALESCE(VALUES(SituacaoOpme), SituacaoOpme), Mensagem = VALUES(Mensagem),
                       AtualizadoEm = NOW()""",
                (sid, guia, guia_opme, etapa, situacao, situacao_opme, (mensagem or "")[:1000] or None))


def estados(cur, ids):
    """{SolicitacaoID: linha de irh_portal}."""
    ids = [i for i in (ids or []) if i]
    if not ids:
        return {}
    garantir(cur)
    cur.execute(f"SELECT * FROM irh_portal WHERE SolicitacaoID IN ({','.join(['%s'] * len(ids))})", ids)
    return {r["SolicitacaoID"]: r for r in cur.fetchall()}


def sp_autorizada(cur, sids):
    """Solicitações cuja SP/SADT já está autorizada no portal, esperando o OPME (libera pedir o OPME)."""
    try:
        return {sid for sid, r in estados(cur, sids).items() if r["Etapa"] == "aguardando_opme"}
    except Exception:
        return set()


# --------------------------------------------------------------------------- SGA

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


def _numero(texto):
    m = re.search(r"\b(\d{7})\b", str(texto or ""))
    return m.group(1) if m else None


def _guias_sga(cur):
    """Guias do IRH nas etapas acompanhadas e nas de só atualizar OPME/medicamento, com o número do portal."""
    etapas = ACOMPANHADAS + REFRESCAR
    ph = ",".join(["%s"] * len(etapas))
    cur.execute(f"""
        SELECT s.SolicitacaoID, h.StatusID, MIN(s.DataSolicitacao) AS Data, o.NumeroPedido, o.NumeroAutorizacao,
               MAX(s.Marca) AS Marca, MAX(s.PacienteID) AS PacienteID,
               GROUP_CONCAT(DISTINCT s.CodigoTUSS) AS TUSS
          FROM solicitacoes s
          JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
            ON u.SolicitacaoID = s.SolicitacaoID
          JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
          LEFT JOIN solicitacao_operadora o ON o.SolicitacaoID = s.SolicitacaoID
         WHERE s.ConvenioCod = %s AND h.StatusID IN ({ph}) AND s.DataSolicitacao >= NOW() - INTERVAL 180 DAY
         GROUP BY s.SolicitacaoID, h.StatusID, o.NumeroPedido, o.NumeroAutorizacao""", [CONVENIO, *etapas])
    linhas = cur.fetchall()
    for r in linhas:
        r["geral"] = (r.get("Marca") or "").strip().upper() == MARCA_GERAL
    # Geral só com a chave SASSEPE_GERAL; Oftalmo como antes (só as etapas acompanhadas).
    geral = chave("SASSEPE_GERAL")
    return [r for r in linhas if (geral and r["geral"]) or (not r["geral"] and r["StatusID"] in ACOMPANHADAS)]


def _opme_vivo(cur, sid):
    """Pedido de OPME vivo da solicitação (o mais recente), ou None."""
    try:
        cur.execute("""SELECT PedidoID, AutEtapa, AutGuia, AutNumero FROM opme_pedido
                        WHERE SolicitacaoID = %s AND Etapa <> 'cancelado' AND COALESCE(AutEtapa, '') <> 'nao_precisa'
                        ORDER BY PedidoID DESC LIMIT 1""", (sid,))
        return cur.fetchone()
    except Exception:
        return None


# --------------------------------------------------------------------------- portal -> destino

def _negados(det):
    return [p for p in (det or {}).get("procedimentosSolicitados") or [] if (p.get("status") or "").startswith("NEGAD")]


def _codigos(det):
    return {str(p.get("codigoProcedimento")) for p in (det or {}).get("procedimentosSolicitados") or [] if p.get("codigoProcedimento")}


def _motivo(p, g, det):
    """O porquê da resposta: carta negativa/críticas dos procedimentos e observações da regulação."""
    partes = []
    for x in (det or {}).get("procedimentosSolicitados") or []:
        for t in (x.get("textoCartaNegativa"), x.get("criticas")):
            if isinstance(t, list):
                t = "; ".join(str(c.get("descricao") or c.get("mensagem") or c) if isinstance(c, dict) else str(c) for c in t)
            if t and str(t) not in partes:
                partes.append(str(t))
        if (x.get("status") or "").startswith("NEGAD"):
            item = f"negado: {x.get('codigoProcedimento')} {x.get('descricaoProcedimento') or ''}".strip()
            if item not in partes:
                partes.append(item)
    for o in p.observacoes(g["numeroGuia"]) or []:
        t = (o.get("observacao") or o.get("descricao") or o.get("texto")) if isinstance(o, dict) else str(o)
        if t and t not in partes:
            partes.append(str(t))
    return " · ".join(partes)[:400]


def _destino(sit, det):
    if sit in SIT_AUTORIZADA:
        return (AUTORIZADA_PARCIAL if _negados(det) else AUTORIZADA)
    return {"AUTORIZADA_PARCIALMENTE": AUTORIZADA_PARCIAL, "NEGADA": NEGADA, "CANCELADA": PENDENTE,
            "AGUARDANDO_DOCUMENTACAO_PRESTADOR": EXIGENCIA}.get(sit)


def _substituta(cur, p, sid, g, det, por_benef):
    """Guia cancelada: outra SP/SADT viva do mesmo procedimento para o beneficiário, sem dono no SGA.
    Devolve (guia, det, candidatas) — guia só quando há UMA candidata livre."""
    cods = _codigos(det)
    if not cods:
        return None, None, []
    vivas = []
    for x in por_benef.get(g.get("codBeneficiario"), []):
        if x["numeroGuia"] == g["numeroGuia"] or x["tipoGuia"] != "SP_SADT" or x["situacaoAtual"] in ("CANCELADA", "NEGADA"):
            continue
        dx = p.guia_spsadt(x["idGuia"])
        if not dx or not cods & _codigos(dx):
            continue
        cur.execute("SELECT SolicitacaoID FROM solicitacao_operadora WHERE SolicitacaoID <> %s AND NumeroPedido LIKE %s LIMIT 1",
                    (sid, f"%{x['numeroGuia']}%"))
        dona = cur.fetchone()
        vivas.append({"g": x, "det": dx, "dona": dona["SolicitacaoID"] if dona else None})
    livres = [v for v in vivas if not v["dona"]]
    if len(livres) == 1:
        return livres[0]["g"], livres[0]["det"], vivas
    return None, None, vivas


def _guia_opme(cur, sid, g, opme, por_num, por_benef):
    """A SOLICITACAO_DE_OPME desta cirurgia no portal, ou None (ainda não pedida)."""
    num = _numero(opme.get("AutGuia")) or _numero(opme.get("AutNumero"))
    if num and num in por_num:
        return por_num[num]
    desde = (g.get("data") or "")[:10]
    cands = [x for x in por_benef.get(g.get("codBeneficiario"), [])
             if x["tipoGuia"] == "SOLICITACAO_DE_OPME" and x["situacaoAtual"] != "CANCELADA" and (x.get("data") or "")[:10] >= desde]
    livres = []
    for x in cands:
        cur.execute("SELECT 1 FROM opme_pedido WHERE SolicitacaoID <> %s AND AutGuia LIKE %s LIMIT 1", (sid, f"%{x['numeroGuia']}%"))
        if not cur.fetchone():
            livres.append(x)
    return livres[0] if len(livres) == 1 else None


def _sincronizar_opme(cur, opme, go):
    """Leva a situação da guia de OPME para a Autorização de OPME do pedido."""
    etapa = OPME_AUT.get(go["situacaoAtual"])
    if not etapa:
        return
    numero = go.get("senha") or go["numeroGuia"] if etapa in ("autorizada", "parcial") else None
    if opme.get("AutEtapa") == etapa and (opme.get("AutGuia") or "") == go["numeroGuia"]:
        return
    cur.execute("""UPDATE opme_pedido SET AutEtapa = %s,
                          AutDesde = IF(COALESCE(AutEtapa, '') = %s, AutDesde, NOW()),
                          AutGuia = %s, AutNumero = COALESCE(%s, AutNumero), AtualizadoEm = NOW()
                    WHERE PedidoID = %s""", (etapa, etapa, go["numeroGuia"], numero, opme["PedidoID"]))


# --------------------------------------------------------------------------- ciclo

def _acompanhar(conn, cur, p, r, por_num, por_benef, resumo):
    from app.utils.sauderecife_auto import _mover, _nome_status
    sid, status = r["SolicitacaoID"], r["StatusID"]
    mover = chave("SASSEPE_MOVER")
    num = _numero(r["NumeroPedido"])
    if not num:
        return
    if status not in ACOMPANHADAS or (r.get("geral") and status != EM_ANALISE):
        # Só a família (internação, OPME, medicamento) para a tela; a etapa não é mexida aqui.
        g = por_num.get(num)
        if g:
            det = ig.internacao(p, g["idGuia"]) if g["tipoGuia"] == "SOLICITACAO_INTERNACAO" else None
            ig.gravar(cur, sid, ig.familia(p, g, por_num, por_benef, det))
            conn.commit()
            resumo["familias"] += 1
        return
    resumo["acompanhadas"] += 1
    if mover:
        # Os gatilhos de autorizacaostatushistorico/autorizacao gravam a auditoria com @usuario_id: sem isto a
        # mudança de etapa aparecia no Histórico de auditoria como "Sistema", e não como a automação.
        cur.execute("SET @usuario_id = %s", (_usuario_automacao(cur),))
    g = por_num.get(num)
    if not g:
        _registrar(cur, sid, "erro", f"O portal não tem a guia {num} (Nº do pedido).", guia=num)
        conn.commit()
        return
    sit = g["situacaoAtual"]
    det = (p.guia_spsadt(g["idGuia"]) if g["tipoGuia"] == "SP_SADT" else
           ig.internacao(p, g["idGuia"]) if g["tipoGuia"] == "SOLICITACAO_INTERNACAO" else None)
    para = _destino(sit, det)
    nota = ""
    if sit == "CANCELADA":
        nova, dn, vivas = _substituta(cur, p, sid, g, det, por_benef)
        if nova:
            nota = f"A guia {num} foi cancelada no portal; o mesmo procedimento segue na guia {nova['numeroGuia']} ({sit_nome(nova['situacaoAtual'])})."
            if mover:
                operadora.salvar(cur, sid, nova["numeroGuia"], None, USUARIO)
                _comentar(cur, sid, f"Portal IRH Sassepe — {nota} O SGI passou a acompanhar a {nova['numeroGuia']}.")
            num, g, det, sit = nova["numeroGuia"], nova, dn, nova["situacaoAtual"]
            para = _destino(sit, det)
        elif vivas:
            lista = "; ".join(f"{v['g']['numeroGuia']} ({sit_nome(v['g']['situacaoAtual'])}"
                              + (f", ligada à {v['dona']}" if v["dona"] else "") + ")" for v in vivas)
            nota = f"Guia {num} cancelada no portal, mas há outras guias vivas do procedimento: {lista}. Confira qual vale."
            para = None  # não manda para Pendente: a autorização pode estar seguindo em outra guia
    if status == PENDENTE and para == PENDENTE:
        para = None
    geral = bool(r.get("geral"))
    if geral:
        # Geral (NEOH): de NA OPERADORA só para AUTORIZADO ou NEGADO; exigência e cancelada ficam e aparecem na tela.
        para = {AUTORIZADA: AUTORIZADA, AUTORIZADA_PARCIAL: AUTORIZADA, NEGADA: NEGADA}.get(para)
    # Internação/SP-SADT com as guias de OPME e de medicamento ligadas: grava para a tela e segura a autorização.
    fam = ig.familia(p, g, por_num, por_benef, det if g["tipoGuia"] == "SOLICITACAO_INTERNACAO" else None)
    ig.gravar(cur, sid, fam)
    # OPME: só autoriza quando a SP/SADT e o OPME estiverem autorizados.
    go, opme = None, (_opme_vivo(cur, sid) if para in (AUTORIZADA, AUTORIZADA_PARCIAL) or sit in SIT_AUTORIZADA else None)
    if opme:
        go = _guia_opme(cur, sid, g, opme, por_num, por_benef)
        if go and mover:
            _sincronizar_opme(cur, opme, go)
        if para in (AUTORIZADA, AUTORIZADA_PARCIAL):
            if not go or go["situacaoAtual"] not in SIT_AUTORIZADA + ("AUTORIZADA_PARCIALMENTE",):
                txt = (f"SP/SADT {num} {sit_nome(sit)} no portal; " +
                       (f"OPME na guia {go['numeroGuia']} {sit_nome(go['situacaoAtual'])}." if go else "OPME ainda não pedido no portal.")
                       + " A guia vai para Autorizada quando o OPME sair.")
                cur.execute("SELECT Etapa, SituacaoOpme, GuiaOpme FROM irh_portal WHERE SolicitacaoID = %s", (sid,))
                antes = cur.fetchone() or {}
                novo_estado = (antes.get("Etapa"), antes.get("SituacaoOpme"), antes.get("GuiaOpme")) != \
                              ("aguardando_opme", go["situacaoAtual"] if go else None, go["numeroGuia"] if go else None)
                if mover and novo_estado:
                    _comentar(cur, sid, f"Portal IRH Sassepe — {txt}")
                _registrar(cur, sid, "aguardando_opme", txt, guia=num, situacao=sit,
                           guia_opme=go["numeroGuia"] if go else None, situacao_opme=go["situacaoAtual"] if go else None)
                conn.commit()
                resumo["aguardando_opme"] += 1
                return
            if go["situacaoAtual"] == "AUTORIZADA_PARCIALMENTE":
                para = AUTORIZADA_PARCIAL
    elif para in (AUTORIZADA, AUTORIZADA_PARCIAL):
        # Sem pedido de OPME no SGI: valem as guias de OPME e de medicamento ligadas à internação no portal.
        pend = ig.pendentes_da_familia(fam)
        if pend:
            lista = "; ".join(f"{ig.NOME_TIPO[x['tipo']]} {x['guia']} {sit_nome(x['situacao'])}" for x in pend)
            txt = f"{'Internação' if g['tipoGuia'] == 'SOLICITACAO_INTERNACAO' else 'SP/SADT'} {num} {sit_nome(sit)} no portal; " \
                  f"aguardando {lista}. A guia vai para Autorizada quando sair."
            cur.execute("SELECT Etapa, Mensagem FROM irh_portal WHERE SolicitacaoID = %s", (sid,))
            antes = cur.fetchone() or {}
            if mover and (antes.get("Etapa"), antes.get("Mensagem")) != ("aguardando_opme", txt):
                _comentar(cur, sid, f"Portal IRH Sassepe — {txt}")
            _registrar(cur, sid, "aguardando_opme", txt, guia=num, situacao=sit,
                       guia_opme=pend[0]["guia"], situacao_opme=pend[0]["situacao"])
            conn.commit()
            resumo["aguardando_opme"] += 1
            return
        if not geral and any(x["tipo"] in (ig.OPME, ig.MEDICAMENTO) and x["situacao"] == "AUTORIZADA_PARCIALMENTE"
                             for x in fam):
            para = AUTORIZADA_PARCIAL
        go = next((x for x in fam if x["tipo"] == ig.OPME), None)
        go = {"numeroGuia": go["guia"], "situacaoAtual": go["situacao"]} if go else None
    gop = {"guia_opme": go["numeroGuia"] if go else None, "situacao_opme": go["situacaoAtual"] if go else None}
    if not para or para == status:
        _registrar(cur, sid, "acompanhando", nota or f"Portal: guia {num} {sit_nome(sit)}.", guia=num, situacao=sit, **gop)
        conn.commit()
        return
    motivo = _motivo(p, g, det) if para in (NEGADA, AUTORIZADA_PARCIAL, EXIGENCIA, PENDENTE) else ""
    comentario = (f"Guia {num} {sit_nome(sit)} no portal do IRH Sassepe" + (f" (OPME {go['numeroGuia']} {sit_nome(go['situacaoAtual'])})" if go else "")
                  + (f" · {motivo}" if motivo else "") + f" ({USUARIO})")
    if not mover:
        _registrar(cur, sid, "acompanhando", f"Portal: guia {num} {sit_nome(sit)}. Iria para {_nome_status(cur, para)} (SASSEPE_MOVER desligado).",
                   guia=num, situacao=sit, **gop)
        conn.commit()
        resumo["moveria"].append(f"{sid}: {_nome_status(cur, status)} -> {_nome_status(cur, para)} (guia {num} {sit_nome(sit)})")
        return
    if para in (AUTORIZADA, AUTORIZADA_PARCIAL):
        operadora.salvar(cur, sid, num, g.get("senha") or num, USUARIO)
    erro = _mover(cur, sid, status, para, comentario, geral=geral)
    if not erro:
        # Sempre comenta na etapa nova (o "Comentar (n)" do card): quem abre a guia vê que a mudança foi automática.
        _comentar(cur, sid, _texto_mudanca(num, sit, g, status, para, _nome_status, cur, go=go, nota=nota, motivo=motivo, det=det))
    _registrar(cur, sid, "concluida" if not erro else "acompanhando",
               f"Portal: guia {num} {sit_nome(sit)}." + (f" Não movida: {erro}." if erro else f" Movida para {_nome_status(cur, para)}."),
               guia=num, situacao=sit, **gop)
    conn.commit()
    if erro:
        resumo["nao_movidas"].append(f"{sid}: {erro}")
    else:
        resumo["movidas"].append(f"{sid}: {_nome_status(cur, status)} -> {_nome_status(cur, para)} (guia {num})")


def _cpfs_mv(pacientes):
    """{CD_PACIENTE: dígitos do CPF} no MV."""
    cods = sorted({int(x) for x in pacientes if str(x or "").isdigit()})
    if not cods:
        return {}
    from conexao_mv import fetch_all
    out = {}
    for i in range(0, len(cods), 900):
        for x in fetch_all(f"SELECT CD_PACIENTE, NR_CPF FROM DBAMV.PACIENTE WHERE CD_PACIENTE IN "
                           f"({','.join(map(str, cods[i:i + 900]))})"):
            if x.get("NR_CPF"):
                out[x["CD_PACIENTE"]] = re.sub(r"\D", "", str(x["NR_CPF"]))
    return out


def _carteirinha_neoh(cur, sid):
    """Carteirinha anotada na migração do NEOH ("Dados do pedido no NEOH — … Carteirinha: X"), só dígitos."""
    cur.execute("""SELECT sc.ComentarioTexto t FROM statuscomentario sc
                     JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = sc.StatusHistoricoID
                    WHERE h.SolicitacaoID = %s AND sc.ComentarioTexto LIKE %s LIMIT 1""", (sid, "%Carteirinha:%"))
    r = cur.fetchone()
    m = re.search(r"Carteirinha:\s*([^·]+)", r["t"]) if r else None
    return re.sub(r"\D", "", m.group(1)) if m else ""


def _ligar_geral(conn, cur, p, sem_num, lista, resumo):
    """Liga a guia do Geral sem Nº do pedido à SOLICITACAO_INTERNACAO do portal: mesmo CPF (MV) ou carteirinha
    (NEOH), aberta a partir de 15 dias antes, ainda sem dono no SGI e com um procedimento do mesmo TUSS.
    Uma candidata só: grava o Nº do pedido (com SASSEPE_MOVER) e comenta. Várias ou nenhuma: fica para a equipe,
    com as candidatas na tela de OPME e Medicamentos. Devolve as guias ligadas, prontas para o acompanhamento."""
    mover = chave("SASSEPE_MOVER")
    cpf = _cpfs_mv(r["PacienteID"] for r in sem_num)
    cur.execute("SELECT NumeroPedido FROM solicitacao_operadora WHERE NumeroPedido IS NOT NULL AND NumeroPedido <> ''")
    donas = {_numero(x["NumeroPedido"]) for x in cur.fetchall()} - {None}
    cache = {}

    def codigos(x):
        if x["idGuia"] not in cache:
            procs = p._get(f"{ig.INTERNACAO_API}/v2/internacao/{x['idGuia']}/procedimentos") or []
            cache[x["idGuia"]] = {str((i.get("procedimento") or {}).get("codigoProcedimento")) for i in procs}
        return cache[x["idGuia"]]

    ligadas, achadas = [], []
    if mover:
        cur.execute("SET @usuario_id = %s", (_usuario_automacao(cur),))
    for r in sem_num:
        sid = r["SolicitacaoID"]
        cart = _carteirinha_neoh(cur, sid)
        c = cpf.get(int(r["PacienteID"])) if str(r.get("PacienteID") or "").isdigit() else None
        sol = {"SolicitacaoID": sid, "Data": r.get("Data"),
               "TUSS": {t.strip() for t in (r.get("TUSS") or "").split(",") if t.strip()},
               "CPF": {x for x in (c, cart) if x}, "Carteira": {cart} if cart else set()}
        if sol["CPF"] and sol["TUSS"]:
            achadas.append((r, ig.candidatas(cur, sol, lista, codigos, donas)))
    # A mesma internação como única candidata de duas guias do SGI: nenhuma é ligada sozinha.
    unicas = {}
    for r, cands in achadas:
        if len(cands) == 1:
            unicas.setdefault(cands[0]["numeroGuia"], []).append(r["SolicitacaoID"])
    for r, cands in achadas:
        sid = r["SolicitacaoID"]
        if len(cands) == 1 and len(unicas[cands[0]["numeroGuia"]]) > 1:
            outras = ", ".join(x for x in unicas[cands[0]["numeroGuia"]] if x != sid)
            _registrar(cur, sid, "ligar", f"A internação {cands[0]['numeroGuia']} do portal serve para esta guia e "
                                          f"para {outras}. Informe o Nº do pedido no card da certa.")
            resumo["ligar_manual"] += 1
            conn.commit()
            continue
        if len(cands) == 1:
            x = cands[0]
            txt = (f"Internação {x['numeroGuia']} do portal ligada a esta guia (mesmo paciente e procedimento, "
                   f"{sit_nome(x['situacaoAtual'])}).")
            if mover:
                operadora.salvar(cur, sid, x["numeroGuia"], r.get("NumeroAutorizacao"), USUARIO)
                _comentar(cur, sid, f"Portal IRH Sassepe — {txt} O SGI passou a acompanhá-la.")
                _registrar(cur, sid, "acompanhando", txt, guia=x["numeroGuia"], situacao=x["situacaoAtual"])
                r["NumeroPedido"] = x["numeroGuia"]
                ligadas.append(r)
            else:
                _registrar(cur, sid, "ligar", txt + " (SASSEPE_MOVER desligado: não gravado.)",
                           guia=x["numeroGuia"], situacao=x["situacaoAtual"])
            resumo["ligadas"].append(f"{sid}: {x['numeroGuia']}")
        elif len(cands) > 1:
            lista_c = ", ".join(f"{x['numeroGuia']} ({sit_nome(x['situacaoAtual'])}, {str(x.get('data'))[:10]})"
                                for x in cands)
            _registrar(cur, sid, "ligar", f"Mais de uma internação no portal pode ser desta guia: {lista_c}. "
                                          f"Informe o Nº do pedido no card.")
            resumo["ligar_manual"] += 1
        conn.commit()
    return ligadas


def _validade(det):
    """Vencimento da senha (dataVencimento da SP/SADT) em dd/mm/aaaa, ou None."""
    v = str((det or {}).get("dataVencimento") or "")[:10]
    try:
        return datetime.strptime(v, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return None


def _texto_mudanca(num, sit, g, de, para, nome_status, cur, go=None, nota="", motivo="", det=None):
    """Comentário da mudança automática. Na autorização, no mesmo formato que a equipe usa:
    "Pedido nº X aprovado, Senha autorização: Y" / "Válido até : dd/mm/aaaa"."""
    if para in (AUTORIZADA, AUTORIZADA_PARCIAL):
        txt = (f"Pedido nº {num} aprovado{' parcialmente' if para == AUTORIZADA_PARCIAL else ''}, "
               f"Senha autorização: {g.get('senha') or num}")
        if _validade(det):
            txt += f"\r\nVálido até : {_validade(det)}"
        if go:
            txt += f"\r\nOPME: guia {go['numeroGuia']} {sit_nome(go['situacaoAtual'])}"
        if motivo:
            txt += f"\r\nMotivo: {motivo}"
        return txt  # o autor do comentário (Automação IRH Sassepe) já diz que foi automático
    txt = (f"Movida automaticamente de {nome_status(cur, de)} para {nome_status(cur, para)} pela {USUARIO}: "
           f"guia {num} {sit_nome(sit)} no portal do IRH Sassepe.")
    if nota:
        txt += f" {nota}"
    if motivo:
        txt += f" Motivo: {motivo}."
    return txt


def _rodar():
    from app.utils.sassepe_portal import PortalErro, sessao
    resumo = {"acompanhadas": 0, "aguardando_opme": 0, "familias": 0, "ligadas": [], "ligar_manual": 0,
              "movidas": [], "moveria": [], "nao_movidas": [], "erros": 0, "inicio": datetime.now()}
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        garantir(cur)
        conn.commit()
        todas = _guias_sga(cur)
        guias = [r for r in todas if _numero(r["NumeroPedido"])]
        # Geral sem Nº do pedido (o NEOH não guardava): tenta ligar à internação do portal.
        sem_num = [r for r in todas if r["geral"] and not _numero(r["NumeroPedido"])]
        if not guias and not sem_num:
            return resumo
        alvo = {_numero(r["NumeroPedido"]) for r in guias}
        mais_antiga = min((r["Data"] for r in guias + sem_num if r["Data"]), default=datetime.now())
        corte = (mais_antiga - timedelta(days=60)).strftime("%Y-%m-%d")
        with sessao() as p:
            lista = p.historico(parar=None if sem_num else (lambda t: alvo <= {x["numeroGuia"] for x in t} and
                                                            len(t) >= 300), antes_de=corte)
            por_num = {x["numeroGuia"]: x for x in lista}
            por_benef = {}
            for x in lista:
                por_benef.setdefault(x.get("codBeneficiario"), []).append(x)
            if sem_num:
                try:
                    guias += _ligar_geral(conn, cur, p, sem_num, lista, resumo)
                except Exception as e:
                    conn.rollback()
                    print(f"[IRH_PORTAL] ligar Geral: {type(e).__name__}: {str(e)[:200]}")
            for r in guias:
                try:
                    _acompanhar(conn, cur, p, r, por_num, por_benef, resumo)
                except PortalErro as e:
                    conn.rollback()
                    resumo["erros"] += 1
                    _registrar(cur, r["SolicitacaoID"], "erro", f"Portal: {e}")
                    conn.commit()
                except Exception as e:
                    conn.rollback()
                    resumo["erros"] += 1
                    print(f"[IRH_PORTAL] {r['SolicitacaoID']}: {e}")
                    traceback.print_exc()
    except PortalErro as e:
        resumo["erro_portal"] = str(e)
    finally:
        cur.close()
        conn.close()
    resumo["fim"] = datetime.now()
    print(f"[IRH_PORTAL] ciclo: {json.dumps(resumo, default=str, ensure_ascii=False)}")
    return resumo


def rodar_uma_vez():
    if not _CICLO.acquire(blocking=False):
        return {"ignorado": True}
    try:
        return _rodar()
    finally:
        _CICLO.release()


def iniciar():
    """Sobe o ciclo em segundo plano (uma vez por processo). Cada volta confere a chave SASSEPE_AUTOMACAO
    (Configurações › Integrações ou .env): ligar e desligar pela tela vale sem reiniciar o serviço."""
    global _iniciado
    if _iniciado:
        return
    _iniciado = True
    try:
        intervalo = max(10, int(os.getenv("SASSEPE_INTERVALO_MIN", "30"))) * 60
    except ValueError:
        intervalo = 1800

    def laco():
        time.sleep(150)  # depois do Saúde Recife (90 s): os dois navegadores não sobem juntos
        while True:
            if 6 <= datetime.now().hour < 22 and chave("SASSEPE_AUTOMACAO"):
                try:
                    rodar_uma_vez()
                except Exception:
                    traceback.print_exc()
            time.sleep(intervalo)

    threading.Thread(target=laco, name="irh-portal", daemon=True).start()
