"""Pedidos de OPME — do orientador ao setor de OPME, espelhado no MV.

Fluxo
-----
O ORIENTADOR abre o pedido a qualquer momento: na consulta (Agenda), com a
cirurgia autorizada, ou depois — o pedido é da SOLICITAÇÃO (guia do SGA), não
de uma etapa. O SETOR DE OPME atende pela fila, uma aba por etapa:

    Novo → Em análise → Disponível ──────────────┐
                     └→ Em compra → Recebido ────┴→ Na sala → Concluído
    (qualquer uma) → Cancelado

Cada item mostra o SALDO CONSIGNADO do MV (EST_CONSIG_FORN, por fornecedor),
para o setor saber na hora se tem ou se precisa comprar.

Espelho no MV
-------------
Quando a solicitação já tem aviso de cirurgia (solicitacoes.CirurgiaISN), os
itens vão para a aba de produtos do aviso (IT_AV_PRODUTOS) — o mesmo lugar e o
mesmo INSERT da tela do MV (app/utils/mv_opme.py). Sem aviso, o pedido fica
"aguardando aviso" e é enviado quando o aviso existir (botão no pedido, e a
tentativa automática ao abrir o pedido). Gravação travada por
SGC_OPME_ESCRITA_MV; no modo treinamento, sempre liberada.

Autorização do convênio
-----------------------
Correndo ao lado da logística, cada pedido tem a sua AUTORIZAÇÃO no convênio
(AutEtapa): A pedir → Pedida/em análise → Exigência → Autorizada | Parcial |
Negada (ou "Não precisa autorizar"). A guia de OPME é outra guia do convênio,
com número próprio (AutGuia) e documentos próprios: os anexos do pedido se
dividem em "autorizacao" (o que vai para o convênio) e "setor" (cotação, nota,
etiqueta) e não se misturam com os anexos da solicitação. Menu: Autorização de
OPME (/opme/autorizacao).

Em alguns convênios (IRH Sassepe, cód. 39 — SGC_OPME_APOS_CIRURGIA_CONVENIOS)
o OPME só pode ser pedido depois que a cirurgia estiver autorizada: até lá o
pedido aparece como "Aguardando cirurgia" e o botão de pedir fica travado.

O pedido pode ser aberto sem itens, só para MARCAR que a solicitação tem OPME;
os itens entram depois, na tela do pedido.

Módulos: Opme (abrir e acompanhar — orientadores) e OpmeSetor (atender:
mudar etapa, situação dos itens, enviar ao MV).
"""
import os
import uuid
from datetime import date, datetime

from flask import (Blueprint, abort, current_app, jsonify, redirect, render_template,
                   request, send_file, session, url_for)

from app.utils import mv_opme
from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required, perfil_required
from app.utils.esquema import uma_vez

bp = Blueprint("opme", __name__, url_prefix="/opme")

ETAPAS = [
    ("novo", "Novo", "fa-inbox"),
    ("analise", "Em análise", "fa-magnifying-glass"),
    ("disponivel", "Disponível", "fa-circle-check"),
    ("compra", "Em compra", "fa-cart-shopping"),
    ("recebido", "Recebido", "fa-box"),
    ("sala", "Na sala", "fa-hospital"),
    ("concluido", "Concluído", "fa-flag-checkered"),
    ("cancelado", "Cancelado", "fa-ban"),
]
NOME_ETAPA = {e[0]: e[1] for e in ETAPAS}
ABERTAS = ("novo", "analise", "disponivel", "compra", "recebido", "sala")

SITUACOES_ITEM = {
    "pendente": "Pendente",
    "disponivel": "Disponível",
    "compra": "Em compra",
    "recebido": "Recebido",
    "indisponivel": "Indisponível",
}

# Autorização do OPME no convênio (independente da etapa da logística).
AUT_ETAPAS = [
    ("a_pedir", "A pedir", "fa-hourglass-start"),
    ("em_analise", "Pedida / em análise", "fa-paper-plane"),
    ("exigencia", "Exigência", "fa-triangle-exclamation"),
    ("autorizada", "Autorizada", "fa-circle-check"),
    ("parcial", "Autorizada parcialmente", "fa-circle-half-stroke"),
    ("negada", "Negada", "fa-circle-xmark"),
    ("nao_precisa", "Não precisa autorizar", "fa-minus"),
]
NOME_AUT = {e[0]: e[1] for e in AUT_ETAPAS}
NOME_AUT["aguardando"] = "Aguardando cirurgia autorizada"   # a_pedir travado pela regra do convênio
# Etapas do SGA em que a cirurgia já está autorizada (ou adiante).
CIRURGIA_AUTORIZADA = {9, 10, 12, 13, 14, 15, 19, 20, 44}
CATEGORIAS_ANEXO = {"autorizacao": "Documentos para o convênio", "setor": "Do setor (cotação, nota, etiqueta)"}


def convenios_apos_cirurgia():
    """Convênios em que o OPME só é pedido com a cirurgia autorizada."""
    txt = os.getenv("SGC_OPME_APOS_CIRURGIA_CONVENIOS", "39")
    return {int(x) for x in txt.replace(";", ",").split(",") if x.strip().isdigit()}


def situacao_cirurgia(cur, sids):
    """{SolicitacaoID: {"status", "status_nome", "convenio"}} — etapa atual da guia no SGA."""
    sids = [x for x in sids if x]
    if not sids:
        return {}
    ph = ",".join(["%s"] * len(sids))
    cur.execute(f"""SELECT a.SolicitacaoID, a.StatusID, st.StatusNome
                      FROM autorizacao a LEFT JOIN statusautorizacao st ON st.StatusID = a.StatusID
                     WHERE a.SolicitacaoID IN ({ph})""", sids)
    out = {r["SolicitacaoID"]: {"status": r["StatusID"], "status_nome": r["StatusNome"] or ""} for r in cur.fetchall()}
    cur.execute(f"SELECT SolicitacaoID, MAX(ConvenioCod) c FROM solicitacoes WHERE SolicitacaoID IN ({ph}) GROUP BY SolicitacaoID", sids)
    for r in cur.fetchall():
        out.setdefault(r["SolicitacaoID"], {"status": None, "status_nome": ""})["convenio"] = r["c"]
    # IRH: a SP/SADT já autorizada no portal (a guia espera o OPME para ir a Autorizada) libera pedir o OPME.
    from app.utils import sassepe_auto
    for sid in sassepe_auto.sp_autorizada(cur, list(out)):
        out[sid]["sp_autorizada"] = True
    return out


def bloqueio_pedir(sit):
    """Texto do motivo quando o OPME ainda não pode ser pedido ao convênio; None se pode."""
    sit = sit or {}
    try:
        conv = int(sit.get("convenio"))
    except (TypeError, ValueError):
        return None
    if conv in convenios_apos_cirurgia() and sit.get("status") not in CIRURGIA_AUTORIZADA and not sit.get("sp_autorizada"):
        return (f"Neste convênio o OPME só pode ser pedido com a cirurgia autorizada "
                f"(etapa atual da cirurgia: {sit.get('status_nome') or 'desconhecida'}).")
    return None


def aut_exibida(p, sit):
    """Etapa de autorização para a tela: 'a_pedir' vira 'aguardando' quando a regra trava."""
    e = p.get("AutEtapa") or "a_pedir"
    if e == "a_pedir" and bloqueio_pedir(sit):
        return "aguardando"
    return e


EXT_ANEXO = {"pdf", "png", "jpg", "jpeg", "gif", "webp", "doc", "docx", "xls", "xlsx", "txt"}


# --------------------------------------------------------------------------
# Esquema
# --------------------------------------------------------------------------
def garantir_tabelas(cur):
    if not uma_vez("opme_tabelas"):
        return
    cur.execute("""
        CREATE TABLE IF NOT EXISTS opme_pedido (
            PedidoID      INT AUTO_INCREMENT PRIMARY KEY,
            SolicitacaoID VARCHAR(30) NOT NULL,
            CdPaciente    VARCHAR(20) NULL,
            PacienteNome  VARCHAR(150) NULL,
            MedicoNome    VARCHAR(150) NULL,
            ConvenioNome  VARCHAR(150) NULL,
            Procedimento  VARCHAR(600) NULL,
            DataCirurgia  DATE NULL,
            CdAviso       INT NULL,
            Etapa         VARCHAR(20) NOT NULL DEFAULT 'novo',
            EtapaDesde    DATETIME NOT NULL,
            Urgente       TINYINT(1) NOT NULL DEFAULT 0,
            Observacao    TEXT NULL,
            CriadoPorID   INT NULL,
            CriadoPorNome VARCHAR(120) NULL,
            CriadoEm      DATETIME NOT NULL,
            AtualizadoEm  DATETIME NOT NULL,
            MvStatus      VARCHAR(20) NOT NULL DEFAULT 'sem_aviso',
            MvMensagem    VARCHAR(500) NULL,
            MvGravadoEm   DATETIME NULL,
            INDEX idx_sol (SolicitacaoID), INDEX idx_etapa (Etapa), INDEX idx_aviso (CdAviso)
        ) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS opme_item (
            ItemID        INT AUTO_INCREMENT PRIMARY KEY,
            PedidoID      INT NOT NULL,
            CdProduto     INT NULL,
            Descricao     VARCHAR(255) NOT NULL,
            Quantidade    DECIMAL(10,2) NOT NULL DEFAULT 1,
            Fornecedor    VARCHAR(150) NULL,
            Observacao    VARCHAR(500) NULL,
            Situacao      VARCHAR(20) NOT NULL DEFAULT 'pendente',
            CdItAvProdutos INT NULL,
            AtualizadoEm  DATETIME NOT NULL,
            INDEX idx_pedido (PedidoID)
        ) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    cur.execute("SHOW COLUMNS FROM opme_item LIKE 'CdSolCom'")
    if not cur.fetchall():
        cur.execute("ALTER TABLE opme_item ADD COLUMN CdSolCom INT NULL, ADD INDEX idx_solcom (CdSolCom)")
    cur.execute("SHOW COLUMNS FROM opme_pedido LIKE 'CompraEstado'")
    if not cur.fetchall():
        cur.execute("ALTER TABLE opme_pedido ADD COLUMN CompraEstado VARCHAR(1000) NULL")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS opme_evento (
            EventoID    INT AUTO_INCREMENT PRIMARY KEY,
            PedidoID    INT NOT NULL,
            Tipo        VARCHAR(20) NOT NULL,
            EtapaDe     VARCHAR(20) NULL,
            EtapaPara   VARCHAR(20) NULL,
            Texto       TEXT NULL,
            UsuarioID   INT NULL,
            UsuarioNome VARCHAR(120) NULL,
            Quando      DATETIME NOT NULL,
            INDEX idx_pedido (PedidoID)
        ) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS opme_anexo (
            AnexoID     INT AUTO_INCREMENT PRIMARY KEY,
            PedidoID    INT NOT NULL,
            Nome        VARCHAR(255) NOT NULL,
            Arquivo     VARCHAR(400) NOT NULL,
            Tamanho     INT NULL,
            UsuarioNome VARCHAR(120) NULL,
            Quando      DATETIME NOT NULL,
            INDEX idx_pedido (PedidoID)
        ) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    cur.execute("SHOW COLUMNS FROM opme_pedido LIKE 'AutEtapa'")
    if not cur.fetchall():
        cur.execute("""ALTER TABLE opme_pedido
                         ADD COLUMN AutEtapa  VARCHAR(20)  NOT NULL DEFAULT 'a_pedir',
                         ADD COLUMN AutDesde  DATETIME     NULL,
                         ADD COLUMN AutGuia   VARCHAR(40)  NULL,
                         ADD COLUMN AutNumero VARCHAR(40)  NULL,
                         ADD COLUMN AutMotivo VARCHAR(500) NULL,
                         ADD INDEX idx_aut (AutEtapa)""")
    cur.execute("SHOW COLUMNS FROM opme_anexo LIKE 'Categoria'")
    if not cur.fetchall():
        cur.execute("ALTER TABLE opme_anexo ADD COLUMN Categoria VARCHAR(20) NOT NULL DEFAULT 'setor'")


def _db():
    c = get_mysql_connection()
    cur = c.cursor(dictionary=True)
    garantir_tabelas(cur)
    return c, cur


def _usuario():
    u = session.get("user")
    nome = (u.get("Nome") if isinstance(u, dict) else u) or session.get("UsuarioNome") or ""
    return session.get("usuario_id"), str(nome)[:120]


def _modulos():
    from app.utils.modo import modulos_do_usuario
    try:
        return set(modulos_do_usuario())
    except Exception:
        return set()


def _e_setor():
    return "OpmeSetor" in _modulos()


def _evento(cur, pedido_id, tipo, texto=None, de=None, para=None):
    uid, nome = _usuario()
    cur.execute("""INSERT INTO opme_evento (PedidoID, Tipo, EtapaDe, EtapaPara, Texto, UsuarioID, UsuarioNome, Quando)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())""",
                (pedido_id, tipo, de, para, texto, uid, nome))


def _dados_solicitacao(cur, sid):
    cur.execute("""
        SELECT SolicitacaoID, MAX(PacienteID) PacienteID, MAX(PacienteNome) PacienteNome,
               MAX(MedicoNome) MedicoNome, MAX(ConvenioNome) ConvenioNome,
               GROUP_CONCAT(DISTINCT ProcedimentoNome ORDER BY ProcedimentoNome SEPARATOR ' + ') Procedimento,
               MAX(DataCirurgia) DataCirurgia, MAX(CirurgiaISN) CirurgiaISN
          FROM solicitacoes WHERE SolicitacaoID = %s GROUP BY SolicitacaoID""", (sid,))
    return cur.fetchone()


def _aviso_int(v):
    try:
        v = int(str(v).strip())
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def _atualizar_da_solicitacao(cur, p):
    """O aviso e a data da cirurgia podem chegar depois do pedido: relê da
    solicitação a cada abertura."""
    s = _dados_solicitacao(cur, p["SolicitacaoID"])
    if not s:
        return p
    aviso = _aviso_int(s.get("CirurgiaISN"))
    data = s.get("DataCirurgia")
    data = data.date() if isinstance(data, datetime) else data
    mud = {}
    if aviso and aviso != p.get("CdAviso"):
        mud["CdAviso"] = aviso
        if p["MvStatus"] == "sem_aviso":
            mud["MvStatus"] = "pendente"
    if data and data != p.get("DataCirurgia"):
        mud["DataCirurgia"] = data
    if mud:
        cur.execute(f"UPDATE opme_pedido SET {', '.join(k + '=%s' for k in mud)} WHERE PedidoID=%s",
                    (*mud.values(), p["PedidoID"]))
        p.update(mud)
    return p


def _enviar_mv(cur, p, automatico=False):
    """Grava no aviso do MV os itens ainda não gravados. Não levanta: devolve
    a mensagem e registra no pedido."""
    if p["Etapa"] == "cancelado":
        return None
    if not p.get("CdAviso"):
        return "A solicitação ainda não tem aviso de cirurgia no MV."
    cur.execute("SELECT COUNT(*) n FROM opme_item WHERE PedidoID=%s", (p["PedidoID"],))
    if not cur.fetchone()["n"]:
        return None if automatico else "O pedido ainda não tem itens."
    cur.execute("SELECT * FROM opme_item WHERE PedidoID=%s AND CdItAvProdutos IS NULL", (p["PedidoID"],))
    faltam = cur.fetchall()
    if not faltam:
        if p["MvStatus"] != "gravado":
            cur.execute("UPDATE opme_pedido SET MvStatus='gravado', MvMensagem=NULL WHERE PedidoID=%s", (p["PedidoID"],))
        return None
    if not mv_opme.escrita_habilitada():
        return None if automatico else "Gravação de OPME no MV desligada (SGC_OPME_ESCRITA_MV)."
    gravados, erro = mv_opme.gravar_no_aviso(p["CdAviso"], p["PedidoID"], [
        {"id": i["ItemID"], "cd_produto": i["CdProduto"], "descricao": i["Descricao"],
         "quantidade": i["Quantidade"], "fornecedor": i["Fornecedor"], "observacao": i["Observacao"]}
        for i in faltam])
    if erro:
        cur.execute("UPDATE opme_pedido SET MvStatus='erro', MvMensagem=%s WHERE PedidoID=%s",
                    (erro[:500], p["PedidoID"]))
        _evento(cur, p["PedidoID"], "mv", f"Falha ao enviar ao aviso {p['CdAviso']} do MV: {erro}")
        return erro
    for item_id, cod in gravados.items():
        cur.execute("UPDATE opme_item SET CdItAvProdutos=%s WHERE ItemID=%s", (cod, item_id))
    cur.execute("UPDATE opme_pedido SET MvStatus='gravado', MvMensagem=NULL, MvGravadoEm=NOW() WHERE PedidoID=%s",
                (p["PedidoID"],))
    _evento(cur, p["PedidoID"], "mv", f"{len(gravados)} item(ns) gravado(s) no aviso {p['CdAviso']} do MV.")
    p["MvStatus"] = "gravado"
    return None


def _dias_para(d):
    if not d:
        return None
    d = d.date() if isinstance(d, datetime) else d
    return (d - date.today()).days


# --------------------------------------------------------------------------
# Fila
# --------------------------------------------------------------------------
@bp.route("/")
@login_required
@perfil_required("Opme", "OpmeSetor")
def fila():
    if not request.args and _e_setor():
        return redirect(url_for("opme.quadro"))
    etapa = request.args.get("etapa") or "abertos"
    q = (request.args.get("q") or "").strip()
    c, cur = _db()
    try:
        cur.execute("SELECT Etapa, COUNT(*) n FROM opme_pedido GROUP BY Etapa")
        contagem = {r["Etapa"]: r["n"] for r in cur.fetchall()}
        contagem["abertos"] = sum(v for k, v in contagem.items() if k in ABERTAS)
        onde, par = [], []
        if etapa == "abertos":
            onde.append(f"p.Etapa IN ({','.join(['%s'] * len(ABERTAS))})"); par += ABERTAS
        elif etapa in NOME_ETAPA:
            onde.append("p.Etapa = %s"); par.append(etapa)
        if q:
            onde.append("(p.PacienteNome LIKE %s OR p.SolicitacaoID LIKE %s OR p.MedicoNome LIKE %s "
                        "OR p.CdPaciente = %s OR CAST(p.PedidoID AS CHAR) = %s OR CAST(p.CdAviso AS CHAR) = %s)")
            par += [f"%{q}%", f"%{q}%", f"%{q}%", q, q.lstrip("#"), q]
        cur.execute(f"""
            SELECT p.*, (SELECT GROUP_CONCAT(CONCAT(TRIM(TRAILING '.00' FROM i.Quantidade), '× ', i.Descricao)
                                ORDER BY i.ItemID SEPARATOR ' · ')
                           FROM opme_item i WHERE i.PedidoID = p.PedidoID) Itens,
                   (SELECT COUNT(*) FROM opme_item i WHERE i.PedidoID = p.PedidoID) QtItens
              FROM opme_pedido p
             {('WHERE ' + ' AND '.join(onde)) if onde else ''}
             ORDER BY p.Etapa IN ('concluido', 'cancelado'), p.Urgente DESC,
                      p.DataCirurgia IS NULL, p.DataCirurgia, p.CriadoEm
             LIMIT 300""", par)
        pedidos = cur.fetchall()
        em_compra = [p for p in pedidos if p["Etapa"] == "compra"][:60]
        if em_compra:
            sincronizar_compras(cur, em_compra)
            c.commit()
    finally:
        cur.close(); c.close()
    for p in pedidos:
        p["dias"] = _dias_para(p["DataCirurgia"])
        p["atrasado"] = p["dias"] is not None and p["dias"] <= 3 and p["Etapa"] in ("novo", "analise", "compra")
    return render_template("opme/fila.html", pedidos=pedidos, etapas=ETAPAS, nome_etapa=NOME_ETAPA,
                           etapa=etapa, contagem=contagem, q=q, setor=_e_setor())


@bp.route("/quadro")
@login_required
@perfil_required("Opme", "OpmeSetor")
def quadro():
    """Quadro do setor de OPME: uma coluna por etapa em aberto, mover o
    pedido arrastando o cartão ou pelo menu dele."""
    q = (request.args.get("q") or "").strip()
    c, cur = _db()
    try:
        onde, par = [f"p.Etapa IN ({','.join(['%s'] * len(ABERTAS))})"], list(ABERTAS)
        if q:
            onde.append("(p.PacienteNome LIKE %s OR p.SolicitacaoID LIKE %s OR p.MedicoNome LIKE %s "
                        "OR p.CdPaciente = %s OR CAST(p.PedidoID AS CHAR) = %s OR CAST(p.CdAviso AS CHAR) = %s)")
            par += [f"%{q}%", f"%{q}%", f"%{q}%", q, q.lstrip("#"), q]
        cur.execute(f"""
            SELECT p.*, (SELECT GROUP_CONCAT(CONCAT(TRIM(TRAILING '.00' FROM i.Quantidade), '× ', i.Descricao)
                                ORDER BY i.ItemID SEPARATOR ' · ')
                           FROM opme_item i WHERE i.PedidoID = p.PedidoID) Itens,
                   (SELECT GROUP_CONCAT(DISTINCT i.CdSolCom) FROM opme_item i WHERE i.PedidoID = p.PedidoID) Sols
              FROM opme_pedido p WHERE {' AND '.join(onde)}
             ORDER BY p.Urgente DESC, p.DataCirurgia IS NULL, p.DataCirurgia, p.CriadoEm""", par)
        pedidos = cur.fetchall()
        em_compra = [p for p in pedidos if p["Etapa"] == "compra"][:60]
        if em_compra:
            sincronizar_compras(cur, em_compra)
            c.commit()
        cur.execute("""SELECT Etapa, COUNT(*) n FROM opme_pedido
                        WHERE Etapa IN ('concluido', 'cancelado') AND AtualizadoEm >= CURDATE() - INTERVAL 7 DAY
                        GROUP BY Etapa""")
        fechados = {r["Etapa"]: r["n"] for r in cur.fetchall()}
    finally:
        cur.close(); c.close()
    colunas = {k: [] for k in ABERTAS}
    for p in pedidos:
        p["dias"] = _dias_para(p["DataCirurgia"])
        p["atrasado"] = p["dias"] is not None and p["dias"] <= 3 and p["Etapa"] in ("novo", "analise", "compra")
        colunas.setdefault(p["Etapa"], []).append(p)
    return render_template("opme/quadro.html", colunas=colunas, etapas=ETAPAS, nome_etapa=NOME_ETAPA,
                           abertas=ABERTAS, q=q, setor=_e_setor(), fechados=fechados,
                           total=len(pedidos), atrasados=sum(1 for p in pedidos if p["atrasado"]))


def _validar_itens(itens):
    """Normaliza a lista vinda da tela; devolve (itens, erro)."""
    itens = [i for i in (itens or []) if str(i.get("descricao") or "").strip()]
    for i in itens:
        try:
            i["quantidade"] = max(float(str(i.get("quantidade") or 1).replace(",", ".")), 0.01)
        except ValueError:
            return None, f"Quantidade inválida em {i['descricao']}."
    return itens, None


def _inserir_itens(cur, pid, itens):
    for i in itens:
        cur.execute("""INSERT INTO opme_item (PedidoID, CdProduto, Descricao, Quantidade, Fornecedor,
                           Observacao, AtualizadoEm) VALUES (%s,%s,%s,%s,%s,%s,NOW())""",
                    (pid, int(i["cd_produto"]) if str(i.get("cd_produto") or "").isdigit() else None,
                     str(i["descricao"]).strip()[:255], i["quantidade"],
                     (i.get("fornecedor") or "").strip()[:150] or None,
                     (i.get("observacao") or "").strip()[:500] or None))


# --------------------------------------------------------------------------
# Novo pedido
# --------------------------------------------------------------------------
@bp.route("/novo", methods=["GET", "POST"])
@login_required
@perfil_required("Opme", "OpmeSetor")
def novo():
    c, cur = _db()
    try:
        sid = (request.values.get("solicitacao") or "").strip()
        agendamento = request.args.get("agendamento")
        if not sid and agendamento:
            cur.execute("SELECT SolicitacaoID FROM agendamentos WHERE AgendamentoID=%s", (agendamento,))
            r = cur.fetchone()
            sid = (r or {}).get("SolicitacaoID") or ""
        sol = _dados_solicitacao(cur, sid) if sid else None

        if request.method == "POST":
            if not sol:
                return jsonify(ok=False, erro="Escolha a solicitação do paciente."), 400
            d = request.get_json(silent=True) or {}
            itens = [i for i in (d.get("itens") or []) if str(i.get("descricao") or "").strip()]
            # Sem itens = só marcar que a solicitação tem OPME; os itens entram depois.
            if not itens and not d.get("so_marcar"):
                return jsonify(ok=False, erro="Inclua pelo menos um item (ou use “Só marcar que tem OPME”)."), 400
            itens, erro = _validar_itens(itens)
            if erro:
                return jsonify(ok=False, erro=erro), 400
            uid, nome = _usuario()
            aviso = _aviso_int(sol.get("CirurgiaISN"))
            data = sol.get("DataCirurgia")
            cur.execute("""
                INSERT INTO opme_pedido (SolicitacaoID, CdPaciente, PacienteNome, MedicoNome, ConvenioNome,
                    Procedimento, DataCirurgia, CdAviso, Etapa, EtapaDesde, Urgente, Observacao,
                    CriadoPorID, CriadoPorNome, CriadoEm, AtualizadoEm, MvStatus, AutEtapa, AutDesde)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'novo',NOW(),%s,%s,%s,%s,NOW(),NOW(),%s,'a_pedir',NOW())""",
                        (sol["SolicitacaoID"], sol.get("PacienteID"), sol.get("PacienteNome"), sol.get("MedicoNome"),
                         sol.get("ConvenioNome"), (sol.get("Procedimento") or "")[:600],
                         data.date() if isinstance(data, datetime) else data, aviso,
                         1 if d.get("urgente") else 0, (d.get("observacao") or "").strip() or None,
                         uid, nome, "pendente" if aviso else "sem_aviso"))
            pid = cur.lastrowid
            _inserir_itens(cur, pid, itens)
            _evento(cur, pid, "criado", ((d.get("observacao") or "").strip()
                                         or ("Marcado que a solicitação tem OPME; itens a definir." if not itens else None)),
                    para="novo")
            c.commit()
            msg = None
            if aviso and itens:
                cur.execute("SELECT * FROM opme_pedido WHERE PedidoID=%s", (pid,))
                msg = _enviar_mv(cur, cur.fetchone(), automatico=True)
                c.commit()
            return jsonify(ok=True, id=pid, url=url_for("opme.pedido", pedido_id=pid), aviso_mv=msg)

        existentes = []
        if sol:
            cur.execute("""SELECT PedidoID, Etapa, CriadoEm FROM opme_pedido
                            WHERE SolicitacaoID=%s ORDER BY PedidoID DESC""", (sol["SolicitacaoID"],))
            existentes = cur.fetchall()
    finally:
        cur.close(); c.close()
    return render_template("opme/novo.html", sol=sol, existentes=existentes, nome_etapa=NOME_ETAPA,
                           voltar=request.args.get("voltar") or "")


@bp.route("/buscar/solicitacoes")
@login_required
@perfil_required("Opme", "OpmeSetor")
def buscar_solicitacoes():
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify(itens=[])
    c, cur = _db()
    try:
        cur.execute("""
            SELECT s.SolicitacaoID, MAX(s.PacienteNome) Paciente, MAX(s.PacienteID) Pront,
                   MAX(s.MedicoNome) Medico, MAX(s.DataCirurgia) DataCirurgia, MAX(s.CirurgiaISN) Aviso,
                   GROUP_CONCAT(DISTINCT s.ProcedimentoNome SEPARATOR ' + ') Proc,
                   MAX(st.StatusNome) Etapa
              FROM solicitacoes s
              LEFT JOIN autorizacao a ON a.SolicitacaoID = s.SolicitacaoID
              LEFT JOIN statusautorizacao st ON st.StatusID = a.StatusID
             WHERE s.PacienteNome LIKE %s OR s.SolicitacaoID = %s OR s.PacienteID = %s
             GROUP BY s.SolicitacaoID
             ORDER BY MAX(s.DataSolicitacao) DESC LIMIT 25""", (f"%{q}%", q, q))
        itens = cur.fetchall()
    finally:
        cur.close(); c.close()
    for i in itens:
        i["DataCirurgia"] = i["DataCirurgia"].strftime("%d/%m/%Y") if i.get("DataCirurgia") else ""
    return jsonify(itens=itens)


@bp.route("/buscar/produtos")
@login_required
@perfil_required("Opme", "OpmeSetor")
def buscar_produtos():
    try:
        itens = mv_opme.buscar_produtos(request.args.get("q"))
    except Exception as e:
        print(f"[OPME] busca de produto: {e}")
        return jsonify(itens=[], erro="Não foi possível consultar o MV agora.")
    return jsonify(itens=[{"cod": r["COD"], "nome": r["NOME"], "saldo": r["SALDO"],
                           "consignado": r.get("CONSIGNADO") == "S"} for r in itens])


# --------------------------------------------------------------------------
# Pedido
# --------------------------------------------------------------------------
def _carregar(cur, pedido_id):
    cur.execute("SELECT * FROM opme_pedido WHERE PedidoID=%s", (pedido_id,))
    p = cur.fetchone()
    if not p:
        abort(404)
    return p


@bp.route("/<int:pedido_id>")
@login_required
@perfil_required("Opme", "OpmeSetor")
def pedido(pedido_id):
    c, cur = _db()
    try:
        p = _atualizar_da_solicitacao(cur, _carregar(cur, pedido_id))
        if p["MvStatus"] == "pendente" and p["Etapa"] != "cancelado":
            _enviar_mv(cur, p, automatico=True)
        compras = sincronizar_compras(cur, [p])
        c.commit()
        p = _carregar(cur, pedido_id)
        cur.execute("SELECT * FROM opme_item WHERE PedidoID=%s ORDER BY ItemID", (pedido_id,))
        itens = cur.fetchall()
        cur.execute("SELECT * FROM opme_evento WHERE PedidoID=%s ORDER BY Quando DESC, EventoID DESC", (pedido_id,))
        eventos = cur.fetchall()
        cur.execute("SELECT * FROM opme_anexo WHERE PedidoID=%s ORDER BY Quando DESC", (pedido_id,))
        anexos = cur.fetchall()
        cur.execute("""SELECT st.StatusNome FROM autorizacao a LEFT JOIN statusautorizacao st ON st.StatusID=a.StatusID
                        WHERE a.SolicitacaoID=%s LIMIT 1""", (p["SolicitacaoID"],))
        etapa_sol = (cur.fetchone() or {}).get("StatusNome") or ""
        sit = situacao_cirurgia(cur, [p["SolicitacaoID"]]).get(p["SolicitacaoID"])
    finally:
        cur.close(); c.close()

    saldos, no_aviso, aviso_mv, erro_mv = {}, [], None, None
    try:
        saldos = mv_opme.saldos([i["CdProduto"] for i in itens])
        if p.get("CdAviso"):
            aviso_mv = mv_opme.aviso(p["CdAviso"])
            no_aviso = mv_opme.produtos_do_aviso(p["CdAviso"])
    except Exception as e:
        print(f"[OPME] MV no pedido {pedido_id}: {e}")
        erro_mv = "Não foi possível consultar o MV agora (saldo e aviso)."
    meus = {i["CdItAvProdutos"] for i in itens if i["CdItAvProdutos"]}
    for i in itens:
        i["saldo"] = saldos.get(i["CdProduto"]) if i["CdProduto"] else None
    outros_no_aviso = [r for r in no_aviso if r["COD"] not in meus]
    if not compras:
        sols = {i["CdSolCom"] for i in itens if i.get("CdSolCom")}
        if sols:
            try:
                compras = mv_opme.acompanhar_compras(sols)
            except Exception as e:
                print(f"[OPME] compras do pedido {pedido_id}: {e}")
    return render_template(
        "opme/pedido.html", p=p, itens=itens, eventos=eventos, anexos=anexos, etapas=ETAPAS,
        nome_etapa=NOME_ETAPA, situacoes=SITUACOES_ITEM, setor=_e_setor(), etapa_sol=etapa_sol,
        dias=_dias_para(p["DataCirurgia"]), aviso_mv=aviso_mv, outros_no_aviso=outros_no_aviso,
        erro_mv=erro_mv, escrita_mv=mv_opme.escrita_habilitada(),
        compras=sorted(compras.values(), key=lambda s: s["cod"]) if compras else [],
        aut_etapas=AUT_ETAPAS, nome_aut=NOME_AUT, aut=aut_exibida(p, sit), bloqueio=bloqueio_pedir(sit),
        categorias=CATEGORIAS_ANEXO,
        pode_cancelar=_e_setor() or p["CriadoPorID"] == session.get("usuario_id"))


@bp.route("/<int:pedido_id>/etapa", methods=["POST"])
@login_required
@perfil_required("Opme", "OpmeSetor")
def mudar_etapa(pedido_id):
    d = request.get_json(silent=True) or {}
    para = d.get("etapa")
    texto = (d.get("texto") or "").strip()
    if para not in NOME_ETAPA:
        return jsonify(ok=False, erro="Etapa inválida."), 400
    c, cur = _db()
    try:
        p = _carregar(cur, pedido_id)
        dono = p["CriadoPorID"] == session.get("usuario_id")
        if not _e_setor() and not (para == "cancelado" and dono):
            return jsonify(ok=False, erro="Só o setor de OPME muda a etapa do pedido."), 403
        if para == "cancelado" and not texto:
            return jsonify(ok=False, erro="Diga o motivo do cancelamento."), 400
        if para == p["Etapa"]:
            return jsonify(ok=True)
        cur.execute("UPDATE opme_pedido SET Etapa=%s, EtapaDesde=NOW(), AtualizadoEm=NOW() WHERE PedidoID=%s",
                    (para, pedido_id))
        # A etapa do pedido puxa a situação dos itens ainda sem situação própria.
        mapa = {"disponivel": "disponivel", "compra": "compra", "recebido": "recebido"}
        if para in mapa:
            cur.execute("UPDATE opme_item SET Situacao=%s, AtualizadoEm=NOW() WHERE PedidoID=%s AND Situacao='pendente'",
                        (mapa[para], pedido_id))
        _evento(cur, pedido_id, "etapa", texto or None, de=p["Etapa"], para=para)
        c.commit()
    finally:
        cur.close(); c.close()
    return jsonify(ok=True)


@bp.route("/<int:pedido_id>/item/<int:item_id>", methods=["POST"])
@login_required
@perfil_required("OpmeSetor")
def item_situacao(pedido_id, item_id):
    d = request.get_json(silent=True) or {}
    sit = d.get("situacao")
    if sit not in SITUACOES_ITEM:
        return jsonify(ok=False, erro="Situação inválida."), 400
    c, cur = _db()
    try:
        cur.execute("SELECT Descricao, Situacao FROM opme_item WHERE ItemID=%s AND PedidoID=%s", (item_id, pedido_id))
        it = cur.fetchone()
        if not it:
            abort(404)
        cur.execute("UPDATE opme_item SET Situacao=%s, AtualizadoEm=NOW() WHERE ItemID=%s", (sit, item_id))
        cur.execute("UPDATE opme_pedido SET AtualizadoEm=NOW() WHERE PedidoID=%s", (pedido_id,))
        _evento(cur, pedido_id, "item", f"{it['Descricao']}: {SITUACOES_ITEM.get(it['Situacao'], it['Situacao'])} → {SITUACOES_ITEM[sit]}")
        c.commit()
    finally:
        cur.close(); c.close()
    return jsonify(ok=True)


@bp.route("/<int:pedido_id>/comentario", methods=["POST"])
@login_required
@perfil_required("Opme", "OpmeSetor")
def comentar(pedido_id):
    texto = ((request.get_json(silent=True) or {}).get("texto") or "").strip()
    if not texto:
        return jsonify(ok=False, erro="Escreva o comentário."), 400
    c, cur = _db()
    try:
        _carregar(cur, pedido_id)
        _evento(cur, pedido_id, "comentario", texto[:4000])
        cur.execute("UPDATE opme_pedido SET AtualizadoEm=NOW() WHERE PedidoID=%s", (pedido_id,))
        c.commit()
    finally:
        cur.close(); c.close()
    return jsonify(ok=True)


@bp.route("/<int:pedido_id>/enviar_mv", methods=["POST"])
@login_required
@perfil_required("Opme", "OpmeSetor")
def enviar_mv(pedido_id):
    c, cur = _db()
    try:
        p = _atualizar_da_solicitacao(cur, _carregar(cur, pedido_id))
        erro = _enviar_mv(cur, p)
        c.commit()
    finally:
        cur.close(); c.close()
    if erro:
        return jsonify(ok=False, erro=erro), 400
    return jsonify(ok=True)


# --------------------------------------------------------------------------
# Compra no MV: solicitação de compra → ordem de compra → entrada
# --------------------------------------------------------------------------
def _aplicar_compras(cur, p, compras):
    """Confere no MV o andamento das compras do pedido e reflete no SGA:
    registra no histórico cada mudança de solicitação/ordem de compra, marca
    os itens como recebidos quando a OC tem entrada total e move o pedido de
    "Em compra" para "Recebido" quando tudo chegou."""
    import json
    cur.execute("SELECT ItemID, CdSolCom, Situacao FROM opme_item WHERE PedidoID=%s AND CdSolCom IS NOT NULL",
                (p["PedidoID"],))
    itens = cur.fetchall()
    if not itens:
        return
    estado = {}
    for sol in {i["CdSolCom"] for i in itens}:
        d = compras.get(int(sol))
        if not d:
            continue
        estado[f"S{sol}"] = d["situacao"]
        for oc in d["ocs"]:
            estado[f"O{oc['cod']}"] = oc["situacao"] + ("E" if oc["entradas"] else "")
    try:
        antes = json.loads(p.get("CompraEstado") or "{}")
    except ValueError:
        antes = {}
    if estado != antes:
        for k, v in estado.items():
            if antes.get(k) == v:
                continue
            if k.startswith("S"):
                _evento(cur, p["PedidoID"], "mv", f"Solicitação de compra {k[1:]} no MV: "
                        f"{mv_opme.SITUACAO_SOL.get(v, v)}.")
            else:
                sit = v.rstrip("E")
                oc = next((o for d in compras.values() for o in d["ocs"] if o["cod"] == int(k[1:])), {})
                txt = f"Ordem de compra {k[1:]} ({oc.get('fornecedor') or 'fornecedor?'}): {mv_opme.SITUACAO_OC.get(sit, sit)}"
                if oc.get("entradas"):
                    txt += " · NF " + ", ".join(str(e["nf"]) for e in oc["entradas"] if e["nf"])
                _evento(cur, p["PedidoID"], "mv", txt + ".")
        cur.execute("UPDATE opme_pedido SET CompraEstado=%s WHERE PedidoID=%s",
                    (json.dumps(estado)[:1000], p["PedidoID"]))
    recebidas = {sol for sol, d in compras.items() if d.get("recebida")}
    mudou = False
    for i in itens:
        if int(i["CdSolCom"]) in recebidas and i["Situacao"] != "recebido":
            cur.execute("UPDATE opme_item SET Situacao='recebido', AtualizadoEm=NOW() WHERE ItemID=%s", (i["ItemID"],))
            mudou = True
    if mudou and p["Etapa"] == "compra":
        cur.execute("""SELECT COUNT(*) n FROM opme_item WHERE PedidoID=%s
                         AND Situacao NOT IN ('recebido', 'disponivel')""", (p["PedidoID"],))
        if cur.fetchone()["n"] == 0:
            cur.execute("UPDATE opme_pedido SET Etapa='recebido', EtapaDesde=NOW(), AtualizadoEm=NOW() WHERE PedidoID=%s",
                        (p["PedidoID"],))
            cur.execute("""INSERT INTO opme_evento (PedidoID, Tipo, EtapaDe, EtapaPara, Texto, UsuarioNome, Quando)
                           VALUES (%s, 'etapa', 'compra', 'recebido', 'Entrada da nota no MV: todos os itens recebidos.',
                                   'MV (automático)', NOW())""", (p["PedidoID"],))
            p["Etapa"] = "recebido"


def sincronizar_compras(cur, pedidos):
    """Uma consulta ao MV para todos os pedidos (fila e tela do pedido)."""
    alvo = [p for p in pedidos if p["Etapa"] not in ("cancelado", "concluido")]
    if not alvo:
        return {}
    cur.execute(f"""SELECT DISTINCT CdSolCom FROM opme_item
                     WHERE CdSolCom IS NOT NULL AND PedidoID IN ({','.join(['%s'] * len(alvo))})""",
                [p["PedidoID"] for p in alvo])
    sols = [r["CdSolCom"] for r in cur.fetchall()]
    if not sols:
        return {}
    try:
        compras = mv_opme.acompanhar_compras(sols)
    except Exception as e:
        print(f"[OPME] acompanhamento de compras: {e}")
        return {}
    for p in alvo:
        _aplicar_compras(cur, p, compras)
    return compras


@bp.route("/<int:pedido_id>/compra", methods=["POST"])
@login_required
@perfil_required("OpmeSetor")
def gerar_compra(pedido_id):
    """Cria no MV a solicitação de compra de OPME com os itens escolhidos."""
    ids = [int(x) for x in ((request.get_json(silent=True) or {}).get("itens") or []) if str(x).isdigit()]
    if not ids:
        return jsonify(ok=False, erro="Marque os itens que vão para compra."), 400
    c, cur = _db()
    try:
        p = _atualizar_da_solicitacao(cur, _carregar(cur, pedido_id))
        if p["Etapa"] in ("cancelado", "concluido"):
            return jsonify(ok=False, erro="Pedido encerrado."), 400
        cur.execute(f"""SELECT * FROM opme_item WHERE PedidoID=%s AND CdSolCom IS NULL
                         AND ItemID IN ({','.join(['%s'] * len(ids))})""", (pedido_id, *ids))
        itens = cur.fetchall()
        if not itens:
            return jsonify(ok=False, erro="Esses itens já têm solicitação de compra."), 400
        _uid, nome = _usuario()
        data = p.get("DataCirurgia")
        cd_sol, erro = mv_opme.criar_solicitacao_compra(
            pedido_id, [{"id": i["ItemID"], "cd_produto": i["CdProduto"], "quantidade": i["Quantidade"],
                         "descricao": i["Descricao"], "fornecedor": i["Fornecedor"]} for i in itens],
            solicitante=nome.split(" ")[0] if nome else "SGA", urgente=bool(p["Urgente"]),
            data_cirurgia=data.date() if isinstance(data, datetime) else data, cd_aviso=p.get("CdAviso"),
            paciente=p.get("PacienteNome") or "", observacao=(p.get("Observacao") or "")[:300])
        if erro:
            _evento(cur, pedido_id, "mv", f"Falha ao criar a solicitação de compra no MV: {erro}")
            c.commit()
            return jsonify(ok=False, erro=erro), 400
        for i in itens:
            cur.execute("UPDATE opme_item SET CdSolCom=%s, Situacao='compra', AtualizadoEm=NOW() WHERE ItemID=%s",
                        (cd_sol, i["ItemID"]))
        _evento(cur, pedido_id, "mv", f"Solicitação de compra {cd_sol} criada no MV com {len(itens)} item(ns): "
                + ", ".join(i["Descricao"] for i in itens) + ".")
        if p["Etapa"] in ("novo", "analise", "disponivel"):
            cur.execute("UPDATE opme_pedido SET Etapa='compra', EtapaDesde=NOW(), AtualizadoEm=NOW() WHERE PedidoID=%s",
                        (pedido_id,))
            _evento(cur, pedido_id, "etapa", "Solicitação de compra enviada ao MV.", de=p["Etapa"], para="compra")
        c.commit()
    finally:
        cur.close(); c.close()
    return jsonify(ok=True, sol=cd_sol)


# --------------------------------------------------------------------------
# Anexos (cotação, nota, foto da etiqueta...)
# --------------------------------------------------------------------------
def _pasta_anexos(pedido_id):
    raiz = os.path.join(current_app.instance_path, "opme_anexos", str(int(pedido_id)))
    os.makedirs(raiz, exist_ok=True)
    return raiz


@bp.route("/<int:pedido_id>/anexo", methods=["POST"])
@login_required
@perfil_required("Opme", "OpmeSetor")
def anexar(pedido_id):
    arqs = request.files.getlist("arquivos")
    categoria = request.form.get("categoria") if request.form.get("categoria") in CATEGORIAS_ANEXO else "setor"
    if not arqs:
        return jsonify(ok=False, erro="Escolha o arquivo."), 400
    c, cur = _db()
    try:
        _carregar(cur, pedido_id)
        _uid, nome_usuario = _usuario()
        pasta = _pasta_anexos(pedido_id)
        n = 0
        for f in arqs:
            nome = os.path.basename(f.filename or "").strip()
            ext = nome.rsplit(".", 1)[-1].lower() if "." in nome else ""
            if not nome or ext not in EXT_ANEXO:
                return jsonify(ok=False, erro=f"Tipo de arquivo não aceito: {nome or '?'}"), 400
            destino = os.path.join(pasta, f"{uuid.uuid4().hex}.{ext}")
            f.save(destino)
            cur.execute("""INSERT INTO opme_anexo (PedidoID, Nome, Arquivo, Tamanho, UsuarioNome, Quando, Categoria)
                           VALUES (%s,%s,%s,%s,%s,NOW(),%s)""",
                        (pedido_id, nome[:255], destino, os.path.getsize(destino), nome_usuario, categoria))
            n += 1
        _evento(cur, pedido_id, "anexo", f"{n} anexo(s) em “{CATEGORIAS_ANEXO[categoria]}”: " + ", ".join(os.path.basename(f.filename) for f in arqs))
        c.commit()
    finally:
        cur.close(); c.close()
    return jsonify(ok=True)


@bp.route("/anexo/<int:anexo_id>")
@login_required
@perfil_required("Opme", "OpmeSetor")
def ver_anexo(anexo_id):
    import mimetypes
    c, cur = _db()
    try:
        cur.execute("SELECT * FROM opme_anexo WHERE AnexoID=%s", (anexo_id,))
        a = cur.fetchone()
    finally:
        cur.close(); c.close()
    if not a or not os.path.exists(a["Arquivo"]):
        abort(404)
    ext = a["Arquivo"].rsplit(".", 1)[-1].lower()
    mime = mimetypes.guess_type(a["Nome"])[0] or "application/octet-stream"
    return send_file(a["Arquivo"], mimetype=mime, download_name=a["Nome"],
                     as_attachment=ext not in {"pdf", "png", "jpg", "jpeg", "gif", "webp", "txt"})


# --------------------------------------------------------------------------
# Autorização do OPME no convênio
# --------------------------------------------------------------------------
ABAS_AUT = ["aguardando", "a_pedir", "em_analise", "exigencia", "autorizada", "parcial", "negada", "nao_precisa"]


@bp.route("/autorizacao")
@login_required
@perfil_required("Opme", "OpmeSetor")
def autorizacao():
    """Fluxo de autorização dos OPME: uma aba por etapa da autorização no
    convênio (a logística do setor segue no quadro)."""
    aba = request.args.get("aut") or ""
    q = (request.args.get("q") or "").strip()
    convenio = (request.args.get("convenio") or "").strip()
    c, cur = _db()
    try:
        onde, par = ["p.Etapa <> 'cancelado'"], []
        if q:
            onde.append("(p.PacienteNome LIKE %s OR p.SolicitacaoID LIKE %s OR p.MedicoNome LIKE %s "
                        "OR p.CdPaciente = %s OR CAST(p.PedidoID AS CHAR) = %s OR p.AutGuia LIKE %s OR p.AutNumero LIKE %s)")
            par += [f"%{q}%", f"%{q}%", f"%{q}%", q, q.lstrip("#"), f"%{q}%", f"%{q}%"]
        if convenio:
            onde.append("p.ConvenioNome = %s"); par.append(convenio)
        cur.execute(f"""
            SELECT p.*,
                   (SELECT GROUP_CONCAT(CONCAT(TRIM(TRAILING '.00' FROM i.Quantidade), '× ', i.Descricao)
                           ORDER BY i.ItemID SEPARATOR ' · ') FROM opme_item i WHERE i.PedidoID = p.PedidoID) Itens,
                   (SELECT COUNT(*) FROM opme_anexo a WHERE a.PedidoID = p.PedidoID AND a.Categoria = 'autorizacao') DocsConvenio
              FROM opme_pedido p WHERE {' AND '.join(onde)}
             ORDER BY p.DataCirurgia IS NULL, p.DataCirurgia, p.AutDesde, p.CriadoEm LIMIT 1000""", par)
        todos = cur.fetchall()
        sit = situacao_cirurgia(cur, list({p["SolicitacaoID"] for p in todos}))
        cur.execute("SELECT DISTINCT ConvenioNome FROM opme_pedido WHERE ConvenioNome IS NOT NULL ORDER BY ConvenioNome")
        convenios = [r["ConvenioNome"] for r in cur.fetchall()]
    finally:
        cur.close(); c.close()
    contagem = {k: 0 for k in ABAS_AUT}
    for p in todos:
        s_ = sit.get(p["SolicitacaoID"]) or {}
        p["aut"] = aut_exibida(p, s_)
        p["cirurgia"] = s_.get("status_nome") or ""
        p["cirurgia_ok"] = s_.get("status") in CIRURGIA_AUTORIZADA
        p["bloqueio"] = bloqueio_pedir(s_)
        p["dias"] = _dias_para(p["DataCirurgia"])
        desde = p.get("AutDesde") or p.get("CriadoEm")
        p["parado"] = (datetime.now() - desde).days if desde else None
        contagem[p["aut"]] = contagem.get(p["aut"], 0) + 1
    # Como no Fluxo de Autorização: abre uma etapa por vez; sem escolha, a
    # primeira do caminho que tem pedido.
    if aba not in ABAS_AUT:
        aba = next((k for k in ABAS_AUT if contagem.get(k)), "a_pedir")
    pedidos = [p for p in todos if p["aut"] == aba]
    view = "table" if request.args.get("view") == "table" else "cards"
    return render_template("opme/autorizacao.html", pedidos=pedidos, contagem=contagem, aba=aba, q=q,
                           abas=ABAS_AUT, nome_aut=NOME_AUT, nome_etapa=NOME_ETAPA, convenios=convenios,
                           convenio=convenio, total=len(todos), view=view, aut_etapas=AUT_ETAPAS,
                           em_aberto=sum(contagem.get(k, 0) for k in ("aguardando", "a_pedir", "em_analise", "exigencia")))


@bp.route("/<int:pedido_id>/autorizacao", methods=["POST"])
@login_required
@perfil_required("Opme", "OpmeSetor")
def mudar_autorizacao(pedido_id):
    d = request.get_json(silent=True) or {}
    para = d.get("etapa")
    guia = (d.get("guia") or "").strip()[:40]
    numero = (d.get("numero") or "").strip()[:40]
    motivo = (d.get("motivo") or "").strip()[:500]
    if para not in NOME_AUT or para == "aguardando":
        return jsonify(ok=False, erro="Etapa de autorização inválida."), 400
    c, cur = _db()
    try:
        p = _carregar(cur, pedido_id)
        if p["Etapa"] == "cancelado":
            return jsonify(ok=False, erro="Pedido cancelado."), 400
        de = p.get("AutEtapa") or "a_pedir"
        if para in ("em_analise", "exigencia", "autorizada", "parcial", "negada") and de in ("a_pedir", "nao_precisa"):
            trava = bloqueio_pedir(situacao_cirurgia(cur, [p["SolicitacaoID"]]).get(p["SolicitacaoID"]))
            if trava:
                return jsonify(ok=False, erro=trava), 409
        if para == "em_analise" and not (guia or p.get("AutGuia")):
            return jsonify(ok=False, erro="Informe o nº da guia de OPME no convênio."), 400
        if para in ("negada", "exigencia", "parcial") and not motivo:
            return jsonify(ok=False, erro="Diga o motivo informado pelo convênio."), 400
        if para in ("autorizada", "parcial") and not (numero or guia or p.get("AutNumero") or p.get("AutGuia")):
            return jsonify(ok=False, erro="Informe o nº da autorização (ou da guia)."), 400
        if para == de and not (guia or numero or motivo):
            return jsonify(ok=True)
        mud = {"AutEtapa": para, "AutMotivo": motivo or (p.get("AutMotivo") if para == de else None)}
        if para != de:
            mud["AutDesde"] = datetime.now()
        if guia:
            mud["AutGuia"] = guia
        if numero:
            mud["AutNumero"] = numero
        elif para in ("autorizada", "parcial") and not p.get("AutNumero"):
            mud["AutNumero"] = guia or p.get("AutGuia")
        cur.execute(f"UPDATE opme_pedido SET {', '.join(k + '=%s' for k in mud)}, AtualizadoEm=NOW() WHERE PedidoID=%s",
                    (*mud.values(), pedido_id))
        partes = [f"Autorização no convênio: {NOME_AUT.get(de, de)} → {NOME_AUT[para]}"]
        if guia:
            partes.append(f"guia {guia}")
        if numero:
            partes.append(f"autorização {numero}")
        if motivo:
            partes.append(f"motivo: {motivo}")
        _evento(cur, pedido_id, "autorizacao", " · ".join(partes) + ".")
        c.commit()
    finally:
        cur.close(); c.close()
    return jsonify(ok=True)


@bp.route("/<int:pedido_id>/itens", methods=["POST"])
@login_required
@perfil_required("Opme", "OpmeSetor")
def adicionar_itens(pedido_id):
    """Itens que entram depois (pedido aberto só para marcar que tem OPME)."""
    itens, erro = _validar_itens((request.get_json(silent=True) or {}).get("itens"))
    if erro:
        return jsonify(ok=False, erro=erro), 400
    if not itens:
        return jsonify(ok=False, erro="Inclua pelo menos um item."), 400
    c, cur = _db()
    try:
        p = _carregar(cur, pedido_id)
        if p["Etapa"] in ("cancelado", "concluido"):
            return jsonify(ok=False, erro="Pedido encerrado."), 400
        _inserir_itens(cur, pedido_id, itens)
        _evento(cur, pedido_id, "item", f"{len(itens)} item(ns) incluído(s): "
                + ", ".join(f"{i['quantidade']:g}× {i['descricao']}" for i in itens))
        cur.execute("UPDATE opme_pedido SET AtualizadoEm=NOW() WHERE PedidoID=%s", (pedido_id,))
        if p.get("CdAviso") and p["MvStatus"] == "gravado":
            cur.execute("UPDATE opme_pedido SET MvStatus='pendente' WHERE PedidoID=%s", (pedido_id,))
            p["MvStatus"] = "pendente"
        c.commit()
        if p.get("CdAviso"):
            _enviar_mv(cur, _carregar(cur, pedido_id), automatico=True)
            c.commit()
    finally:
        cur.close(); c.close()
    return jsonify(ok=True)


# --------------------------------------------------------------------------
# Para outras telas (card da solicitação, mapa, equipe)
# --------------------------------------------------------------------------
def abrir_da_solicitacao(cur, sid, itens=None, observacao=None, urgente=False, origem="pedido completo"):
    """Abre o pedido de OPME de uma solicitação vinda de outra tela (pedido
    completo: "Possui OPME? Sim"). Sem itens, fica só marcado que tem OPME.
    Não abre outro se a solicitação já tem pedido vivo: devolve o existente.
    Não faz commit."""
    garantir_tabelas(cur)
    cur.execute("SELECT PedidoID FROM opme_pedido WHERE SolicitacaoID=%s AND Etapa <> 'cancelado' ORDER BY PedidoID DESC LIMIT 1",
                (sid,))
    ja = cur.fetchone()
    if ja:
        return ja["PedidoID"], False
    sol = _dados_solicitacao(cur, sid)
    if not sol:
        return None, False
    itens, erro = _validar_itens(itens)
    if erro:
        raise ValueError(erro)
    uid, nome = _usuario()
    aviso = _aviso_int(sol.get("CirurgiaISN"))
    data = sol.get("DataCirurgia")
    cur.execute("""
        INSERT INTO opme_pedido (SolicitacaoID, CdPaciente, PacienteNome, MedicoNome, ConvenioNome,
            Procedimento, DataCirurgia, CdAviso, Etapa, EtapaDesde, Urgente, Observacao,
            CriadoPorID, CriadoPorNome, CriadoEm, AtualizadoEm, MvStatus, AutEtapa, AutDesde)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'novo',NOW(),%s,%s,%s,%s,NOW(),NOW(),%s,'a_pedir',NOW())""",
                (sid, sol.get("PacienteID"), sol.get("PacienteNome"), sol.get("MedicoNome"), sol.get("ConvenioNome"),
                 (sol.get("Procedimento") or "")[:600], data.date() if isinstance(data, datetime) else data, aviso,
                 1 if urgente else 0, (observacao or "").strip() or None, uid, nome, "pendente" if aviso else "sem_aviso"))
    pid = cur.lastrowid
    _inserir_itens(cur, pid, itens)
    _evento(cur, pid, "criado", f"Aberto pelo {origem}" + (f" com {len(itens)} item(ns)." if itens else "; itens a definir."),
            para="novo")
    return pid, True

def resumo_por_solicitacao(cur, sids):
    """{SolicitacaoID: {"id", "etapa", "etapa_nome"}} do pedido mais recente."""
    sids = [s for s in sids if s]
    if not sids:
        return {}
    garantir_tabelas(cur)
    cur.execute(f"""SELECT PedidoID, SolicitacaoID, Etapa, AutEtapa FROM opme_pedido
                     WHERE SolicitacaoID IN ({','.join(['%s'] * len(sids))}) AND Etapa <> 'cancelado'
                     ORDER BY PedidoID""", list(sids))
    linhas = cur.fetchall()
    sit = situacao_cirurgia(cur, list({r["SolicitacaoID"] for r in linhas}))
    out = {}
    for r in linhas:
        aut = aut_exibida(r, sit.get(r["SolicitacaoID"]))
        out[r["SolicitacaoID"]] = {"id": r["PedidoID"], "etapa": r["Etapa"], "aut": aut, "aut_nome": NOME_AUT.get(aut, aut),
                                   # O card mostra "OPME: <etapa>": leva junto a autorização no convênio.
                                   "etapa_nome": f"{NOME_ETAPA.get(r['Etapa'], r['Etapa'])} · convênio: {NOME_AUT.get(aut, aut).lower()}"}
    return out
