"""IRH Sassepe: OPME e medicamentos de cada cirurgia, como o portal mostra (só leitura do que a automação gravou).

Uma linha por guia do SGI: a guia principal no portal (internação no Geral, SP/SADT no Oftalmo), as guias de OPME
e as de medicamento ligadas a ela, a situação de cada uma e os alertas da regra do convênio (OPME e medicamento
com o nº da guia de internação; medicamento em guia separada do OPME). A leitura do portal é da automação do IRH
(app/utils/sassepe_auto.py, a cada 30 min); esta tela só lê irh_guias e irh_portal.
"""
from flask import Blueprint, render_template, request

from app.utils.decorators import login_required, perfil_required
from app.utils.database import get_mysql_connection

bp = Blueprint("irh", __name__, url_prefix="/irh")

ABAS = [("aguardando", "Aguardando OPME/medicamento"), ("alerta", "Com alerta"), ("ligar", "Sem Nº do pedido"),
        ("com_opme", "Com OPME ou medicamento"), ("todas", "Todas")]
AUTORIZADAS = ("AUTORIZADA", "EXECUTADA", "AUTORIZADA_PARCIALMENTE", "PARCIALMENTE_EXECUTADA")


def _sit(s):
    from app.utils.sassepe_auto import sit_nome
    return sit_nome(s) if s else "—"


def _variante(s):
    if not s:
        return "muted"
    if s in AUTORIZADAS:
        return "ok"
    if s in ("NEGADA", "CANCELADA"):
        return "alert"
    if s == "AGUARDANDO_DOCUMENTACAO_PRESTADOR":
        return "warn"
    return "info"


@bp.route("/opme-medicamentos")
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "Opme", "OpmeSetor")
def opme_medicamentos():
    aba = request.args.get("aba") or ""
    q = (request.args.get("q") or "").strip()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        from app.utils import irh_guias, sassepe_auto
        irh_guias.garantir(cur)
        sassepe_auto.garantir(cur)
        conn.commit()
        cur.execute("""
            SELECT x.SolicitacaoID, MAX(s.PacienteNome) PacienteNome, MAX(s.MedicoNome) MedicoNome, MAX(s.Marca) Marca,
                   MAX(s.PacienteID) PacienteID, MAX(st.StatusNome) Etapa, MAX(o.NumeroPedido) NumeroPedido,
                   MAX(ip.Etapa) Acomp, MAX(ip.Mensagem) Mensagem, MAX(ip.AtualizadoEm) LidoEm
              FROM (SELECT SolicitacaoID FROM irh_guias UNION SELECT SolicitacaoID FROM irh_portal) x
              JOIN solicitacoes s ON s.SolicitacaoID = x.SolicitacaoID
              JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
                ON u.SolicitacaoID = x.SolicitacaoID
              JOIN autorizacaostatushistorico h ON h.StatusHistoricoID = u.m
              LEFT JOIN statusautorizacao st ON st.StatusID = h.StatusID
              LEFT JOIN solicitacao_operadora o ON o.SolicitacaoID = x.SolicitacaoID
              LEFT JOIN irh_portal ip ON ip.SolicitacaoID = x.SolicitacaoID
             WHERE h.StatusID NOT IN (15, 16, 37)
             GROUP BY x.SolicitacaoID""")
        linhas = cur.fetchall()
        cur.execute("SELECT * FROM irh_guias ORDER BY DataPedido")
        por_sid = {}
        for g in cur.fetchall():
            por_sid.setdefault(g["SolicitacaoID"], []).append(g)
    finally:
        cur.close(); conn.close()

    for r in linhas:
        fam = por_sid.get(r["SolicitacaoID"], [])
        r["principal"] = next((g for g in fam if g["Tipo"] in ("internacao", "sp_sadt")), None)
        r["opme"] = [g for g in fam if g["Tipo"] == "opme"]
        r["med"] = [g for g in fam if g["Tipo"] == "medicamento"]
        r["alertas"] = [g["Alerta"] for g in fam if g.get("Alerta")]
        r["lido"] = max([g["AtualizadoEm"] for g in fam] + ([r["LidoEm"]] if r["LidoEm"] else []), default=None)
        r["geral"] = (r.get("Marca") or "").strip().upper() == "MAX DAY HOSPITAL"
        r["abas"] = {"todas"}
        if r["Acomp"] == "aguardando_opme":
            r["abas"].add("aguardando")
        if r["alertas"]:
            r["abas"].add("alerta")
        if r["Acomp"] == "ligar":
            r["abas"].add("ligar")
        if r["opme"] or r["med"]:
            r["abas"].add("com_opme")
    if q:
        ql = q.lower()
        linhas = [r for r in linhas if ql in (r["PacienteNome"] or "").lower() or ql in r["SolicitacaoID"].lower()
                  or any(ql in (g["Guia"] or "") for g in por_sid.get(r["SolicitacaoID"], []))
                  or ql in (r["NumeroPedido"] or "")]
    contagem = {k: sum(1 for r in linhas if k in r["abas"]) for k, _n in ABAS}
    if aba not in contagem:
        aba = next((k for k, _n in ABAS if contagem.get(k)), "todas")
    mostrar = sorted((r for r in linhas if aba in r["abas"]),
                     key=lambda r: (not r["alertas"], r["PacienteNome"] or ""))
    return render_template("irh/opme_medicamentos.html", linhas=mostrar, abas=ABAS, aba=aba, contagem=contagem,
                           q=q, sit=_sit, variante=_variante)
