"""Histórico de cirurgias: recorte, filtros dinâmicos e indicadores.

A base é pequena (algumas centenas/milhares de solicitações), então o
Histórico lê UMA vez as solicitações que o usuário pode ver (marcas, SUS e
modo médico decididos em SQL) e faz o resto em memória:

  * cada filtro é um predicado; as opções de cada filtro (com a contagem) são
    calculadas com TODOS os outros filtros aplicados, menos o próprio — o
    "filtro dinâmico": escolher um convênio encolhe a lista de médicos para os
    que têm guia nele, e vice-versa;
  * os indicadores contam o recorte sem o filtro de situação (clicar em
    "Realizadas" não zera o cartão de "Perdidas");
  * a página só busca o detalhe (agenda do MV, orçamentos) das 20 linhas.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from app.utils.fluxo import nome_no_modo

# Situação da guia, pela etapa atual — mesma leitura de cores do Fluxo de
# Autorização (autorizacao/_etapas_lateral.html), mais as encerradas separadas
# em realizada, perdida e outro sistema.
GRUPOS = [
    ("prep", "Preparando", (1, 2, 3, 4, 5, 25, 28, 29, 30, 33, 34, 35, 38)),
    ("op", "Na operadora", (6, 13, 19, 21, 22, 31, 39)),
    ("acao", "Precisa de ação", (7, 8)),
    ("aut", "Autorizada", (9, 10, 12, 23, 32)),
    ("agen", "Agendada", (14, 20, 26, 44)),
    ("realizada", "Realizada", (15, 27)),
    ("perdida", "Perdida", (11, 16, 17, 18, 24, 36)),
    ("outro", "Outro sistema", (37,)),
]
NOME_GRUPO = {k: n for k, n, _ in GRUPOS}
NOME_GRUPO["andamento"] = "Em andamento"
GRUPO_DO_STATUS = {sid: k for k, _, ids in GRUPOS for sid in ids}
ANDAMENTO = ("prep", "op", "acao", "aut", "agen")
FINAIS = {sid for k in ("realizada", "perdida", "outro") for sid in dict((g[0], g[2]) for g in GRUPOS)[k]}
STATUS_AUTORIZADA, STATUS_REALIZADA = 9, 15

ORDENS = {
    "recentes": "Mais recentes",
    "antigas": "Mais antigas",
    "parada": "Mais tempo na etapa",
    "paciente": "Paciente (A–Z)",
}

FACETAS = [  # chave do filtro, rótulo, campo da linha
    ("medico", "Médicos", "medico"),
    ("convenio", "Convênios", "convenio"),
    ("etapa", "Etapas", "etapa"),
    ("procedimento", "Procedimentos", "procedimentos"),
    ("empresa", "Empresas", "empresa"),
    ("marca", "Marcas", "marca"),
]


def _norm(t):
    import unicodedata
    return unicodedata.normalize("NFD", str(t or "")).encode("ascii", "ignore").decode().lower()


def _dia(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.fromisoformat(str(v)[:10]).date()
    except (TypeError, ValueError):
        return None


FACETAS_EXAMES = [
    ("tipo", "Tipos", "tipo"),
    ("medico", "Médicos", "medico"),
    ("convenio", "Convênios", "convenio"),
    ("etapa", "Etapas", "etapa"),
    ("exame", "Exames", "procedimentos"),
]
# Exames: "Solicitação Agendada" (2) é o exame marcado, não um pedido em preparo.
GRUPO_EXAME = {**GRUPO_DO_STATUS, 2: "agen"}


def completar(linhas, grupo_do_status=None):
    """Campos derivados comuns (situação, tempo na etapa, parada, busca)."""
    agora = datetime.now()
    gds = grupo_do_status or GRUPO_DO_STATUS
    for g in linhas:
        g.setdefault("status", None); g.setdefault("etapa", ""); g.setdefault("desde", None)
        g["grupo"] = gds.get(g["status"], "prep")
        g["segundos"] = (agora - g["desde"]).total_seconds() if isinstance(g["desde"], datetime) else None
        g["dias_etapa"] = int(g["segundos"] // 86400) if g["segundos"] is not None else None
        g["finalizada"] = g["status"] in FINAIS
        g["parada"] = (not g["finalizada"]) and (g["dias_etapa"] or 0) > 7
        g["busca"] = _norm(f"{g['paciente']} {g['id']} {g['pront']} {g['pront'].lstrip('0')} {' '.join(g.get('extra_busca') or [])}")
    return linhas


def carregar_exames(cur, where_acesso, params_acesso):
    """Um pedido de exame por linha (TipoExame + PedidoID), no mesmo formato de carregar()."""
    cur.execute(f"""
        SELECT se.TipoExame, se.PedidoID, se.PacienteID, se.PacienteNome, se.MedicoNome, se.ConvenioNome,
               se.NomeExame, se.Lateralidade, se.StatusID, sa.StatusNome, se.DataSolicitacao, se.DataRealizacao,
               se.Marca
          FROM solicitacoes_exames se
          LEFT JOIN statusautorizacao sa ON sa.StatusID = se.StatusID
         {where_acesso}""", params_acesso)
    por = {}
    for r in cur.fetchall():
        chave = f"{r['TipoExame']}|{r['PedidoID']}"
        g = por.get(chave)
        if not g:
            g = por[chave] = {
                "id": chave, "pedido": r["PedidoID"], "tipo": r["TipoExame"] or "", "pront": str(r["PacienteID"] or ""),
                "paciente": r["PacienteNome"] or "", "medico": r["MedicoNome"] or "", "convenio": r["ConvenioNome"] or "",
                "empresa": "", "marca": r["Marca"] or "", "data": r["DataSolicitacao"], "dia": _dia(r["DataSolicitacao"]),
                "procedimentos": [], "lados": [], "status": r["StatusID"], "etapa": r["StatusNome"] or "",
                "realizada_em": None, "extra_busca": [str(r["PedidoID"])],
            }
        if r["NomeExame"] and r["NomeExame"] not in g["procedimentos"]:
            g["procedimentos"].append(r["NomeExame"])
        if r["Lateralidade"] and r["Lateralidade"] not in g["lados"]:
            g["lados"].append(r["Lateralidade"])
        # O pedido anda junto; se os itens divergirem, vale o menor (o mais atrás), como a lista antiga.
        if r["StatusID"] is not None and (g["status"] is None or r["StatusID"] < g["status"]):
            g["status"], g["etapa"] = r["StatusID"], r["StatusNome"] or ""
        if r["DataRealizacao"] and (not g.get("_dt_real") or r["DataRealizacao"] > g["_dt_real"]):
            g["_dt_real"] = r["DataRealizacao"]
    if not por:
        return []
    # Movimentações (auditoria ExameStatus): desde quando está na etapa e quando autorizou.
    cur.execute("""
        SELECT a.DataHora, JSON_UNQUOTE(JSON_EXTRACT(a.CamposAlterados, '$.TipoExame')) AS TipoExame,
               JSON_UNQUOTE(JSON_EXTRACT(a.CamposAlterados, '$.PedidoID')) AS PedidoID,
               JSON_EXTRACT(a.CamposAlterados, '$.Para') AS Para
          FROM auditoria a WHERE a.Modulo = 'ExameStatus' AND a.Acao = 'MOVER' ORDER BY a.DataHora""")
    for r in cur.fetchall():
        g = por.get(f"{r['TipoExame']}|{r['PedidoID']}")
        if not g:
            continue
        try:
            para = int(r["Para"])
        except (TypeError, ValueError):
            continue
        if para == g["status"]:
            g["desde"] = r["DataHora"]
        if para == STATUS_AUTORIZADA and not g.get("autorizada_em"):
            g["autorizada_em"] = r["DataHora"]
        if para in (15, 27) and not g.get("realizada_em"):
            g["realizada_em"] = r["DataHora"]
    for g in por.values():
        # Data do exame no MV vale mais que a hora em que alguém moveu o card,
        # mas só para o que já foi realizado (antes disso é a data marcada).
        if g["status"] in (15, 27) and g.get("_dt_real"):
            g["realizada_em"] = g["_dt_real"]
        elif g["status"] not in (15, 27):
            g["realizada_em"] = None
        g["extra_busca"] += g["procedimentos"] + [g["medico"]]
        if not g.get("desde") and isinstance(g["data"], datetime):
            g["desde"] = g["data"]  # sem movimentação gravada: conta da chegada do pedido
    return completar(list(por.values()), GRUPO_EXAME)


def carregar(cur, where_acesso, params_acesso):
    """Uma linha por solicitação, com etapa atual e marcos de tempo."""
    cur.execute(f"""
        SELECT s.SolicitacaoID, s.PacienteID, s.PacienteNome, s.PacienteTelefone, s.MedicoNome,
               s.ConvenioNome, s.ProcedimentoNome, s.EmpresaNome, s.Lateralidade, s.CirurgiaISN,
               s.DataSolicitacao,
               CASE WHEN s.ConvenioCod IN (129,130,131,132) THEN 'SUS' ELSE s.Marca END AS MarcaCalc
          FROM solicitacoes s
         {where_acesso}""", params_acesso)
    por_id = {}
    for r in cur.fetchall():
        sid = r["SolicitacaoID"]
        g = por_id.get(sid)
        if not g:
            g = por_id[sid] = {
                "id": sid, "pront": str(r["PacienteID"] or ""), "paciente": r["PacienteNome"] or "",
                "telefone": r["PacienteTelefone"] or "", "medico": r["MedicoNome"] or "",
                "convenio": r["ConvenioNome"] or "", "empresa": r["EmpresaNome"] or "",
                "marca": r["MarcaCalc"] or "", "data": r["DataSolicitacao"], "dia": _dia(r["DataSolicitacao"]),
                "procedimentos": [], "lados": [], "aviso": None,
            }
        if r["ProcedimentoNome"] and r["ProcedimentoNome"] not in g["procedimentos"]:
            g["procedimentos"].append(r["ProcedimentoNome"])
        if r["Lateralidade"] and r["Lateralidade"] not in g["lados"]:
            g["lados"].append(r["Lateralidade"])
        if r["CirurgiaISN"] and not g["aviso"]:
            g["aviso"] = r["CirurgiaISN"]
        if g["dia"] and _dia(r["DataSolicitacao"]) and _dia(r["DataSolicitacao"]) < g["dia"]:
            g["dia"], g["data"] = _dia(r["DataSolicitacao"]), r["DataSolicitacao"]
    if not por_id:
        return []
    cur.execute("""
        SELECT h.SolicitacaoID, h.StatusID, h.DataRegistro, st.StatusNome
          FROM autorizacaostatushistorico h
          JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) m FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
            ON u.m = h.StatusHistoricoID
          LEFT JOIN statusautorizacao st ON st.StatusID = h.StatusID""")
    agora = datetime.now()
    for r in cur.fetchall():
        g = por_id.get(r["SolicitacaoID"])
        if g:
            g["status"], g["etapa"], g["desde"] = (r["StatusID"], nome_no_modo(r["StatusID"], r["StatusNome"] or ""),
                                                   r["DataRegistro"])
    cur.execute("""SELECT SolicitacaoID, StatusID, MIN(DataRegistro) d FROM autorizacaostatushistorico
                    WHERE StatusID IN (%s, %s) GROUP BY SolicitacaoID, StatusID""", (STATUS_AUTORIZADA, STATUS_REALIZADA))
    for r in cur.fetchall():
        g = por_id.get(r["SolicitacaoID"])
        if g:
            g["autorizada_em" if r["StatusID"] == STATUS_AUTORIZADA else "realizada_em"] = r["d"]
    return completar(list(por_id.values()))


# --------------------------------------------------------------------------- filtros
def predicados(f, fac=None):
    """{chave: função(linha) -> bool} só dos filtros em uso."""
    fac = fac or FACETAS
    p = {}
    if f["busca"]:
        # Palavras em qualquer ordem e posição, sem acento; "da", "de", "do"...
        # não contam (mesma regra da busca do Fluxo, autorizacao._filtro_busca).
        termos = [t for t in _norm(f["busca"]).split() if t not in ("da", "de", "do", "das", "dos", "e")] \
            or _norm(f["busca"]).split()
        p["busca"] = lambda g: all(t in g["busca"] for t in termos)
    ini, fim = _dia(f["data_ini"]), _dia(f["data_fim"])
    if (ini or fim) and not f["busca"]:  # a busca procura em todo o período, como antes
        p["data"] = lambda g: g["dia"] is not None and (not ini or g["dia"] >= ini) and (not fim or g["dia"] <= fim)
    for chave, _rot, campo in fac:
        vals = set(f[chave])
        if vals:
            if campo == "procedimentos":
                p[chave] = (lambda v: lambda g: bool(v & set(g["procedimentos"])))(vals)
            else:
                p[chave] = (lambda v, c: lambda g: g[c] in v)(vals, campo)
    if f["grupo"]:
        gs = set(f["grupo"])
        p["grupo"] = lambda g: g["grupo"] in gs or ("andamento" in gs and g["grupo"] in ANDAMENTO)
    if f["parada"]:
        p["parada"] = lambda g: g["parada"]
    return p


def aplicar(linhas, preds, exceto=()):
    fs = [fn for k, fn in preds.items() if k not in exceto]
    return [g for g in linhas if all(fn(g) for fn in fs)]


def facetas(linhas, preds, f, fac=None):
    """Opções de cada filtro com a contagem no recorte dos OUTROS filtros."""
    out = {}
    for chave, rotulo, campo in (fac or FACETAS):
        base = aplicar(linhas, preds, exceto=(chave,))
        c = Counter()
        for g in base:
            for v in (g[campo] if campo == "procedimentos" else [g[campo]]):
                if v:
                    c[v] += 1
        for v in f[chave]:  # o escolhido segue na lista mesmo zerado
            c.setdefault(v, 0)
        out[chave] = {"rotulo": rotulo, "opcoes": sorted(c.items(), key=lambda kv: _norm(kv[0]))}
    return out


def ordenar(linhas, ordem):
    if ordem == "antigas":
        return sorted(linhas, key=lambda g: (g["data"] or datetime.min, g["id"]))
    if ordem == "parada":
        return sorted(linhas, key=lambda g: (g["finalizada"], -(g["segundos"] or 0)))
    if ordem == "paciente":
        return sorted(linhas, key=lambda g: _norm(g["paciente"]))
    return sorted(linhas, key=lambda g: (g["data"] or datetime.min, g["id"]), reverse=True)


# --------------------------------------------------------------------------- indicadores
def _media(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals)) if vals else None


def _mediana(vals):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    m = len(vals) // 2
    return vals[m] if len(vals) % 2 else round((vals[m - 1] + vals[m]) / 2)


def periodo_anterior(f, periodo):
    """(ini, fim) do período de comparação, ou None."""
    ini, fim = _dia(f["data_ini"]), _dia(f["data_fim"])
    if periodo == "mes" and ini:
        fim_ant = ini - timedelta(days=1)
        dia = min(date.today().day, fim_ant.day)
        return fim_ant.replace(day=1), fim_ant.replace(day=dia)
    if periodo == "mesant" and ini:
        fim_ant = ini - timedelta(days=1)
        return fim_ant.replace(day=1), fim_ant
    if periodo == "ano" and ini and fim:
        try:
            return ini.replace(year=ini.year - 1), fim.replace(year=fim.year - 1)
        except ValueError:
            return ini.replace(year=ini.year - 1), fim.replace(year=fim.year - 1, day=28)
    if ini and fim:
        n = (fim - ini).days + 1
        return ini - timedelta(days=n), ini - timedelta(days=1)
    return None


def indicadores(linhas, preds, f, periodo):
    base = aplicar(linhas, preds, exceto=("grupo", "parada"))
    total = len(base)
    por_grupo = Counter(g["grupo"] for g in base)
    andamento = sum(por_grupo[k] for k in ANDAMENTO)
    paradas = [g for g in base if g["parada"]]
    parada_etapa = Counter(g["etapa"] for g in paradas).most_common(3)
    perdidas = [g for g in base if g["grupo"] == "perdida"]
    ate_aut = [(_dia(g.get("autorizada_em")) - g["dia"]).days for g in base
               if g.get("autorizada_em") and g["dia"]]
    ate_cir = [(_dia(g.get("realizada_em")) - g["dia"]).days for g in base
               if g.get("realizada_em") and g["dia"]]
    k = {
        "total": total,
        "procedimentos": sum(len(g["procedimentos"]) or 1 for g in base),
        "andamento": andamento,
        "paradas": len(paradas),
        "parada_etapas": parada_etapa,
        "realizadas": por_grupo["realizada"],
        "perdidas": por_grupo["perdida"],
        "perdida_etapas": Counter(g["etapa"] for g in perdidas).most_common(2),
        "outro": por_grupo["outro"],
        "ate_aut": _media(ate_aut), "ate_aut_med": _mediana(ate_aut), "n_aut": len(ate_aut),
        "ate_cir": _media(ate_cir), "ate_cir_med": _mediana(ate_cir), "n_cir": len(ate_cir),
        "grupos": [(chave, nome, por_grupo[chave]) for chave, nome, _ in GRUPOS],
        # O "?" de cada situação: as etapas que ela soma, com quantas em cada.
        "grupo_etapas": {chave: sorted(Counter(g["etapa"] or "sem etapa" for g in base if g["grupo"] == chave).items(),
                                       key=lambda kv: -kv[1])
                         for chave, _n, _i in GRUPOS},
    }
    fechadas = k["realizadas"] + k["perdidas"]
    k["taxa_realizada"] = round(100 * k["realizadas"] / fechadas) if fechadas else None
    k["taxa_perdida"] = round(100 * k["perdidas"] / fechadas) if fechadas else None
    # Comparação com o período anterior de mesmo tamanho (mesmos filtros).
    ant = periodo_anterior(f, periodo)
    k["anterior"] = None
    if ant and "data" in preds:
        a_ini, a_fim = ant
        outros = aplicar(linhas, preds, exceto=("grupo", "parada", "data"))
        n_ant = sum(1 for g in outros if g["dia"] and a_ini <= g["dia"] <= a_fim)
        k["anterior"] = {"n": n_ant, "ini": a_ini, "fim": a_fim,
                         "var": (round(100 * (total - n_ant) / n_ant) if n_ant else None)}
    return k


def chips(f, rotulos_periodo, periodo, fac=None):
    """Filtros em uso, um chip por valor, cada um com o que tirar da URL."""
    out = []
    if f["busca"]:
        out.append(("Busca", f["busca"], "busca", f["busca"]))
    for chave, rotulo, _ in (fac or FACETAS):
        for v in f[chave]:
            out.append((rotulo[:-1] if rotulo.endswith("s") else rotulo, v, chave, v))
    for v in f["grupo"]:
        out.append(("Situação", NOME_GRUPO.get(v, v), "grupo", v))
    if f["parada"]:
        out.append(("Situação", "Paradas há +7 dias", "parada", "1"))
    if periodo == "custom" and (f["data_ini"] or f["data_fim"]):
        ini = _dia(f["data_ini"]); fim = _dia(f["data_fim"])
        txt = f"{ini.strftime('%d/%m/%Y') if ini else '…'} a {fim.strftime('%d/%m/%Y') if fim else '…'}"
        out.append(("Período", txt, "datas", ""))
    return out
