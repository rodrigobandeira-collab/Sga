"""IRH Sassepe: a internação e as guias ligadas a ela (OPME e medicamento), lidas no portal. SÓ LEITURA.

Levantado no portal em 11/12/2026 (6.000 guias desde 10/06):
  - a cirurgia geral vai como SOLICITACAO_INTERNACAO (a oftalmologia segue em SP/SADT);
  - o OPME é uma SOLICITACAO_DE_OPME com numeroGuiaPrincipal = nº da internação;
  - o medicamento (SUPRAHYAL e afins) também é uma SOLICITACAO_DE_OPME, separada, com o mesmo nº principal;
  - a internação lista em guiasReferenciadas as guias ligadas a ela (OPME, medicamento, prorrogação).

Regra do convênio (usuário, 11/12/2026): OPME e medicamento podem ser pedidos no mesmo dia, mesmo antes da
internação autorizada, mas cada um precisa do nº da guia de internação e o medicamento vai em guia SEPARADA
do OPME. Os alertas daqui apontam o que foge disso.

A família de cada solicitação fica em irh_guias, que a tela "OPME e Medicamentos — IRH" lê.
"""
import re
from datetime import datetime, timedelta

from app.utils.esquema import uma_vez

INTERNACAO_API = "https://internacao-cadastro-api.sassepe.maida.health"
SOLICITACAO_API = "https://solicitacao-cadastro-api.sassepe.maida.health"

INTERNACAO, SP_SADT, OPME, MEDICAMENTO, PRORROGACAO = "internacao", "sp_sadt", "opme", "medicamento", "prorrogacao"
NOME_TIPO = {INTERNACAO: "Internação", SP_SADT: "SP/SADT", OPME: "OPME", MEDICAMENTO: "Medicamento",
             PRORROGACAO: "Prorrogação"}
VIVAS_FORA = ("CANCELADA",)
AUTORIZADAS = ("AUTORIZADA", "EXECUTADA", "AUTORIZADA_PARCIALMENTE", "PARCIALMENTE_EXECUTADA")

# Medicamento: tabela TUSS 20, ou descrição com dose/forma farmacêutica (o SUPRAHYAL vem na tabela 19).
_MED = re.compile(r"SUPRAHYAL|\bSF6\b|\b\d+[.,]?\d*\s*(MG|MCG|UI)\b|\d+\s*MG/ML|SOL\.?\s*INJ|\bAMP(OLA)?\b|"
                  r"\bCOMPRIMIDO|\bFR(ASCO)?[- ]?AMP", re.I)

DDL = """CREATE TABLE IF NOT EXISTS irh_guias (
           SolicitacaoID  VARCHAR(20)   NOT NULL,
           Guia           VARCHAR(20)   NOT NULL,
           Tipo           VARCHAR(20)   NOT NULL,
           Situacao       VARCHAR(60)   NULL,
           DataPedido     DATETIME      NULL,
           GuiaPrincipal  VARCHAR(20)   NULL,
           Itens          VARCHAR(1000) NULL,
           Alerta         VARCHAR(300)  NULL,
           AtualizadoEm   DATETIME      NOT NULL,
           PRIMARY KEY (SolicitacaoID, Guia),
           KEY ix_guia (Guia)
       ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""


def garantir(cur):
    if uma_vez("irh_guias"):
        cur.execute(DDL)


def _dig(v):
    return re.sub(r"\D", "", str(v or ""))


def _data(s):
    try:
        return datetime.fromisoformat(str(s)[:19])
    except (TypeError, ValueError):
        return None


def eh_medicamento(item):
    """Item de uma SOLICITACAO_DE_OPME que é medicamento."""
    return str(item.get("codigoTabela") or "") == "20" or bool(_MED.search(str(item.get("descricaoProcedimento") or "")))


def classificar_opme(det):
    """('opme' | 'medicamento', misto: bool) de uma SOLICITACAO_DE_OPME pelo que ela pede."""
    itens = (det or {}).get("opmeSolicitadas") or []
    meds = [i for i in itens if eh_medicamento(i)]
    if itens and len(meds) == len(itens):
        return MEDICAMENTO, False
    return OPME, bool(meds)


def _itens_txt(itens):
    partes = []
    for i in itens or []:
        q = i.get("quantidadeSolicitada")
        partes.append(f"{q}× {i.get('descricaoProcedimento') or i.get('codigoProcedimento')}" if q else
                      str(i.get("descricaoProcedimento") or i.get("codigoProcedimento")))
    return " · ".join(partes)[:1000] or None


# --------------------------------------------------------------------------- leitura no portal

def internacao(p, id_guia):
    """Detalhe da internação no formato que sassepe_auto usa para SP/SADT: procedimentosSolicitados
    (código, descrição, status, críticas, carta negativa), dataVencimento e guiasReferenciadas."""
    d = p._get(f"{INTERNACAO_API}/v2/internacao/{id_guia}") or {}
    procs = p._get(f"{INTERNACAO_API}/v2/internacao/{id_guia}/procedimentos") or []
    d["procedimentosSolicitados"] = [
        {"codigoProcedimento": (i.get("procedimento") or {}).get("codigoProcedimento"),
         "descricaoProcedimento": (i.get("procedimento") or {}).get("descricaoProcedimento"),
         "tipoTabela": (i.get("procedimento") or {}).get("tipoTabela"),
         "status": i.get("status"), "criticas": i.get("criticas"),
         "textoCartaNegativa": i.get("textoCartaNegativa")}
        for i in (procs if isinstance(procs, list) else [])]
    return d


def opme(p, id_guia):
    return p._get(f"{SOLICITACAO_API}/anexo-opme/{id_guia}") or {}


def familia(p, principal, por_num, por_benef, det_principal=None):
    """Guias ligadas à guia principal (internação ou SP/SADT): [{guia, tipo, situacao, data, principal, itens,
    alerta}], a principal primeiro. Liga pelo guiasReferenciadas da internação e pelo numeroGuiaPrincipal de cada
    SOLICITACAO_DE_OPME do beneficiário aberta a partir de 5 dias antes da principal — esta última pega também o
    OPME pedido sem o nº da internação, que vira alerta."""
    num = principal["numeroGuia"]
    tipo_p = INTERNACAO if principal["tipoGuia"] == "SOLICITACAO_INTERNACAO" else SP_SADT
    out = [{"guia": num, "tipo": tipo_p, "situacao": principal.get("situacaoAtual"),
            "data": _data(principal.get("data")), "principal": None,
            "itens": _itens_txt((det_principal or {}).get("procedimentosSolicitados")), "alerta": None}]
    refs = {r.get("numeroGuia"): r for r in (det_principal or {}).get("guiasReferenciadas") or []
            if r.get("numeroGuia") and r.get("numeroGuia") != num}
    ini = _data(principal.get("data"))
    desde = (ini - timedelta(days=5)) if ini else None
    cands = {}
    for x in por_benef.get(principal.get("codBeneficiario"), []):
        if x["tipoGuia"] != "SOLICITACAO_DE_OPME" or x["numeroGuia"] == num:
            continue
        dx = _data(x.get("data"))
        if desde and dx and dx < desde:
            continue
        cands[x["numeroGuia"]] = x
    for n, r in refs.items():
        if n not in cands and n in por_num:
            cands[n] = por_num[n]
        elif n not in cands and r.get("tipoGuia") == "PRORROGACAO_DE_INTERNACAO":
            out.append({"guia": n, "tipo": PRORROGACAO, "situacao": None, "data": None, "principal": num,
                        "itens": None, "alerta": None})
    for n, x in sorted(cands.items(), key=lambda t: t[1].get("data") or ""):
        if x["tipoGuia"] == "PRORROGACAO_DE_INTERNACAO":
            out.append({"guia": n, "tipo": PRORROGACAO, "situacao": x.get("situacaoAtual"), "data": _data(x.get("data")),
                        "principal": num, "itens": None, "alerta": None})
            continue
        d = opme(p, x["idGuia"])
        prin = str(d.get("numeroGuiaPrincipal") or "").strip()
        if prin and prin != num:
            continue  # OPME de outra internação do mesmo paciente
        tipo, misto = classificar_opme(d)
        alertas = []
        if not prin:
            alertas.append(f"{NOME_TIPO[tipo]} pedido sem o nº da guia de internação {num}")
        if misto:
            alertas.append("medicamento pedido na mesma guia do OPME: precisam ser guias separadas")
        out.append({"guia": n, "tipo": tipo, "situacao": x.get("situacaoAtual"), "data": _data(x.get("data")),
                    "principal": prin or None, "itens": _itens_txt(d.get("opmeSolicitadas")),
                    "alerta": "; ".join(alertas) or None})
    return out


def pendentes_da_familia(fam):
    """Guias de OPME/medicamento vivas que ainda não estão autorizadas (seguram a guia antes de Autorizada)."""
    return [g for g in fam if g["tipo"] in (OPME, MEDICAMENTO)
            and g["situacao"] not in VIVAS_FORA + AUTORIZADAS + ("NEGADA",)]


def gravar(cur, sid, fam):
    """Troca a família gravada da solicitação pela lida agora."""
    garantir(cur)
    cur.execute("DELETE FROM irh_guias WHERE SolicitacaoID = %s", (sid,))
    for g in fam:
        cur.execute("""INSERT INTO irh_guias (SolicitacaoID, Guia, Tipo, Situacao, DataPedido, GuiaPrincipal, Itens,
                                              Alerta, AtualizadoEm)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())""",
                    (sid, g["guia"], g["tipo"], g["situacao"], g["data"], g["principal"], g["itens"],
                     (g["alerta"] or "")[:300] or None))


# --------------------------------------------------------------------------- ligar guia sem nº do pedido

def candidatas(cur, sol, lista, codigos_internacao, ja_ligadas):
    """Internações do portal que podem ser a da solicitação sem nº do pedido.

    sol = {"SolicitacaoID", "Data", "TUSS": set, "CPF": set de dígitos, "Carteira": set de dígitos}.
    Candidata: SOLICITACAO_INTERNACAO não cancelada do mesmo CPF/carteirinha, aberta a partir de 15 dias antes
    da solicitação, que ainda não é de outra guia do SGI, com algum procedimento igual ao TUSS da solicitação.
    codigos_internacao(guia_portal) -> set de códigos (lido sob demanda)."""
    desde = (sol["Data"] - timedelta(days=15)) if sol.get("Data") else None
    out = []
    for x in lista:
        if x["tipoGuia"] != "SOLICITACAO_INTERNACAO" or x.get("situacaoAtual") in VIVAS_FORA:
            continue
        if x["numeroGuia"] in ja_ligadas:
            continue
        if not ((_dig(x.get("cpfBeneficiario")) in sol["CPF"]) or (_dig(x.get("codBeneficiario")) in sol["Carteira"])):
            continue
        dx = _data(x.get("data"))
        if desde and dx and dx < desde:
            continue
        if sol["TUSS"] & codigos_internacao(x):
            out.append(x)
    return out
