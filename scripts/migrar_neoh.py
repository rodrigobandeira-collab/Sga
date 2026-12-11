"""Migra para o SGI os pedidos do Geral EM ANDAMENTO no NEOH.

O NEOH continua em uso até a virada; por isso a migração é INCREMENTAL e nunca
duplica: cada pedido vira a guia N<ID_AGENDAMENTO> (ex.: N2025007501709, o
mesmo número que a equipe vê no NEOH) e fica anotado em `neoh_migracao`. Rodar
de novo:
  - cria só os pedidos que ainda não vieram;
  - nas guias que vieram e que NINGUÉM mexeu no SGI depois da migração, traz a
    fase nova do NEOH (inclusive REALIZADO/CANCELADO, que tiram a guia do fluxo);
    guia que alguém já moveu no SGI não é tocada (o SGI passou a mandar nela).

Lê só arquivos baixados do NEOH (só GET, ver scripts de coleta no README do
corte) e consulta o MV só para leitura (situação do aviso, prontuário por CPF).

O que vem de cada pedido:
  - guia Marca MAX DAY HOSPITAL, empresa 1, Origem 'NEOH', um registro por
    procedimento (TUSS = ProcedimentoID, como no catálogo do MV);
  - paciente: prontuário do NEOH (CdPaciente) ou achado pelo CPF no MV; sem
    nenhum dos dois, paciente sem cadastro (app/utils/paciente_sem_cadastro.py),
    que o verificador liga quando a recepção vincular o aviso;
  - aviso do NEOH em CirurgiaISN (aviso realizado/cancelado no MV não migra):
    a guia em AGENDADO passa a ser acompanhada pelo MV como as do SGI;
  - histórico: SOLICITADO na data do pedido + cada "TROCA DE FASE" do log do
    NEOH, terminando na fase atual (nomes do Fluxo Geral, app/utils/fluxo_geral.py);
  - comentários do NEOH como comentários da guia (autor no texto);
  - anexos (--anexos): baixados do NEOH para a pasta da guia.

Uso:
  migrar_neoh.py --dados DIR [--aplicar] [--anexos] [--limite N] [--so ID,ID]
     DIR/pedidos.json  lista do NEOH (PreAgendamento/GetHospital)
     DIR/det/<id>.json detalhe de cada pedido (baixar.py)
Sem --aplicar só mostra o que faria.
"""
import argparse
import glob
import json
import os
import re
import sys
import unicodedata
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from app.utils.database import get_mysql_connection  # noqa: E402
from app.utils import fluxo_geral as fg  # noqa: E402
from app.utils import paciente_sem_cadastro as psc  # noqa: E402

MARCA = fg.MARCA
EMPRESA = (1, "MAX DAY HOSPITAL")
ORIGEM = "NEOH"
MARCADOR = "[Migração NEOH]"          # início do comentário de todo lançamento da migração
EM_ANDAMENTO = ("Aberto", "Suspenso")
FASE_STATUS = {nome: sid for sid, nome, _o in fg.ETAPAS}
FASE_STATUS["EM CONFERÊNCIA"] = 1
LADOS = {"DIREITO": "DIREITO", "DIREITA": "DIREITO", "ESQUERDO": "ESQUERDO", "ESQUERDA": "ESQUERDO",
         "BILATERAL": "BILATERAL"}
SEXO = {"1": "M", "3": "F"}

DDL = """
CREATE TABLE IF NOT EXISTS neoh_migracao (
    IdAgendamento  BIGINT       NOT NULL PRIMARY KEY,
    SolicitacaoID  VARCHAR(20)  NOT NULL,
    FaseNEOH       VARCHAR(60)  NULL,
    SituacaoNEOH   VARCHAR(20)  NULL,
    MigradoEm      DATETIME     NOT NULL,
    AtualizadoEm   DATETIME     NULL,
    Anexos         INT          NULL,
    UNIQUE KEY uk_neoh_sol (SolicitacaoID)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return " ".join(s.upper().split())


def dig(s):
    return re.sub(r"\D", "", str(s or ""))


def dt(s):
    if not s:
        return None
    s = str(s).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:26], fmt)
        except ValueError:
            pass
    return None


def limpo(s):
    return " ".join(str(s or "").split())


def fase_de_log(txt):
    m = re.match(r"TROCA DE FASE PARA:\s*(.+)$", str(txt or "").strip())
    return m.group(1).strip().upper() if m else None


# --------------------------------------------------------------------------- MV (só leitura)
def mv():
    from conexao_mv import fetch_all
    return fetch_all


def mv_convenios():
    rows = mv()("SELECT CD_CONVENIO, NM_CONVENIO FROM DBAMV.CONVENIO", {})
    return {norm(r["NM_CONVENIO"]): (int(r["CD_CONVENIO"]), r["NM_CONVENIO"].strip()) for r in rows}


def mv_por_lotes(sql, chaves, campo):
    out, chaves = [], list(chaves)
    for i in range(0, len(chaves), 900):
        lote = chaves[i:i + 900]
        binds = ",".join(f":k{j}" for j in range(len(lote)))
        out += mv()(sql.format(binds=binds), {f"k{j}": v for j, v in enumerate(lote)})
    return out


def mv_prestadores():
    """(por CRM, por nome) dos prestadores do MV; ativo antes de inativo."""
    rows = mv()("""SELECT CD_PRESTADOR, TRIM(NM_PRESTADOR) NM_PRESTADOR, DS_CODIGO_CONSELHO, TP_SITUACAO
                     FROM DBAMV.PRESTADOR""", {})
    rows.sort(key=lambda r: r["TP_SITUACAO"] != "A")
    por_crm, por_nome = {}, {}
    for r in rows:
        v = (int(r["CD_PRESTADOR"]), r["NM_PRESTADOR"])
        c = dig(r["DS_CODIGO_CONSELHO"]).lstrip("0")
        if c:
            por_crm.setdefault(c, []).append((v, norm(r["NM_PRESTADOR"])))
        por_nome.setdefault(norm(r["NM_PRESTADOR"]), v)
    return por_crm, por_nome


def mv_pacientes_cpf(cpfs):
    """{cpf: CD_PACIENTE} — só quando o CPF tem UM paciente ativo no MV."""
    rows = mv_por_lotes("""SELECT CD_PACIENTE, NR_CPF FROM DBAMV.PACIENTE
                            WHERE NR_CPF IN ({binds}) AND NVL(SN_ATIVO,'S') = 'S'""", cpfs, "NR_CPF")
    por = {}
    for r in rows:
        por.setdefault(dig(r["NR_CPF"]), set()).add(int(r["CD_PACIENTE"]))
    return {c: next(iter(v)) for c, v in por.items() if len(v) == 1}


def mv_pacientes_existem(cds):
    rows = mv_por_lotes("SELECT CD_PACIENTE FROM DBAMV.PACIENTE WHERE CD_PACIENTE IN ({binds})",
                        [int(c) for c in cds], "CD_PACIENTE")
    return {int(r["CD_PACIENTE"]) for r in rows}


def mv_avisos(avisos):
    """{aviso: (CD_PACIENTE, início agendado)} — a agenda (AGE_CIR) manda no horário."""
    rows = mv_por_lotes("""SELECT a.CD_AVISO_CIRURGIA COD, a.CD_PACIENTE PAC,
                                  NVL(MIN(g.DT_INICIO_AGE_CIR), MIN(a.DT_AGENDAMENTO)) INICIO
                             FROM DBAMV.AVISO_CIRURGIA a
                             LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                            WHERE a.CD_AVISO_CIRURGIA IN ({binds})
                            GROUP BY a.CD_AVISO_CIRURGIA, a.CD_PACIENTE""", avisos, "")
    return {int(r["COD"]): (int(r["PAC"]) if r["PAC"] else None, r["INICIO"]) for r in rows}


def mv_procedimentos(codigos):
    rows = mv_por_lotes("SELECT CD_PRO_FAT, DS_PRO_FAT FROM DBAMV.PRO_FAT WHERE CD_PRO_FAT IN ({binds})",
                        codigos, "CD_PRO_FAT")
    return {str(r["CD_PRO_FAT"]).strip(): r["DS_PRO_FAT"] for r in rows}


def mv_situacao_avisos(avisos):
    from app.utils import mv_status_cirurgia as M
    out = {}
    avisos = list(avisos)
    for i in range(0, len(avisos), 900):
        out.update(M.situacoes(avisos[i:i + 900]))
    return {int(k): v["situacao"] for k, v in out.items()}


# --------------------------------------------------------------------------- montagem
def carregar(dados):
    pedidos = {int(p["ID_AGENDAMENTO"]): p for p in json.load(open(os.path.join(dados, "pedidos.json")))}
    det = {}
    for f in glob.glob(os.path.join(dados, "det", "*.json")):
        try:
            d = json.load(open(f))
            det[int(os.path.basename(f)[:-5])] = d
        except Exception as e:
            print(f"detalhe ilegível {f}: {e}")
    return pedidos, det


def eh_geral(p):
    return "OFTALMO" not in str(p.get("DS_FASE") or "").upper()


def montar(p, d, ctx):
    """Dicionário da guia a criar, ou (None, motivo)."""
    ida = int(p["ID_AGENDAMENTO"])
    fase = str(p.get("DS_FASE") or "").strip().upper()
    status = FASE_STATUS.get(fase)
    if status is None:
        return None, f"fase sem etapa no Fluxo Geral: {fase}"
    conv = ctx["conv"].get(norm(p.get("NOME_CONVENIO")))
    if not conv:
        return None, f"convênio sem par no MV: {p.get('NOME_CONVENIO')}"
    # médico
    crm = dig(d.get("CrmMedico"))
    nome_med = (d.get("NmMedico") or p.get("NM_MEDICO") or "").strip()
    med = ctx["med_mv"].get(f"{nome_med}|{crm}") or ctx["med_nome"].get(norm(nome_med))
    if not med and crm:
        cands = ctx["prest_crm"].get(crm.lstrip("0")) or []
        primeiro = norm(nome_med).split()[:1]
        med = next((v for v, n in cands if n.split()[:1] == primeiro), None)
    if not med:
        med = ctx["prest_nome"].get(norm(nome_med))
    if not med:
        return None, f"médico sem par no MV: {nome_med} CRM {crm}"
    med_cod, med_nome = int(med[0]), med[1]
    med_crm = f"CRM {crm}/{(d.get('UfCrmMedico') or 'PE').strip()}" if crm else None
    # procedimentos
    procs = []
    for linha in d.get("procedimentos") or []:
        c = linha["cols"]
        tuss = dig(linha.get("tuss") or (c[1] if len(c) > 1 else ""))
        nome = (c[2] if len(c) > 2 else "").strip()
        if not tuss or tuss == "0" or not nome:
            continue
        principal = len(c) > 3 and c[3].strip().upper().startswith("S")
        lado = LADOS.get(norm(c[8]) if len(c) > 8 else "", "NAO SE APLICA")
        procs.append({"tuss": tuss[:10], "nome": (ctx["pro_fat"].get(tuss) or nome)[:255],
                      "principal": principal, "lado": lado, "no_mv": tuss in ctx["pro_fat"]})
    if not procs:
        return None, "pedido sem procedimento com código TUSS"
    procs.sort(key=lambda x: not x["principal"])
    # paciente
    cd = int(p.get("CdPaciente") or 0)
    if cd and cd not in ctx["pac_mv"]:
        cd = 0
    aviso_num = int(dig(p.get("AVISO_CIRURGIA")) or 0)
    if not cd and aviso_num:
        cd = (ctx["aviso_mv"].get(aviso_num) or (None,))[0] or 0       # o aviso do NEOH já ligado ao prontuário no MV
    cpf = dig(d.get("CpfPaciente"))
    if not cd and len(cpf) == 11:
        cd = ctx["cpf_mv"].get(cpf) or 0
    nome_pac = " ".join(str(d.get("NmPaciente") or p.get("NM_PACIENTE") or "").upper().split())
    fone = dig(d.get("TelefonePaciente"))
    sem_cad = None
    if not cd:
        nasc = dt(d.get("DataNascimento"))
        sexo = SEXO.get(str((d.get("SexoPaciente") or {}).get("valor") or ""), "I")
        if not nome_pac:
            return None, "paciente sem nome"
        sem_cad = {"nome": nome_pac[:255], "nascimento": nasc.date() if nasc else None, "sexo": sexo,
                   "telefone": fone[:30] or None, "email": None}
    # aviso
    aviso = int(dig(p.get("AVISO_CIRURGIA")) or 0) or None
    if aviso and ctx["aviso_sit"].get(aviso) in ("R", "C"):
        if fase == "AGENDADO":
            return None, f"aviso {aviso} já {'realizado' if ctx['aviso_sit'][aviso] == 'R' else 'cancelado'} no MV"
        aviso = None
    if aviso and aviso not in ctx["aviso_sit"]:
        aviso = None          # número que o MV não conhece
    # textos
    obs = "\n".join(x for x in (
        (d.get("ObservacoesMedico") or "").strip(),
        re.sub(r"^Observa[çc][õo]es:\s*", "", (d.get("ObservacoesExtras") or "").strip(), flags=re.I),
        (d.get("ObservacaoPaciente") or "").strip()) if x)[:2000] or None
    indic = "\n".join(x for x in ((d.get("IndicacaoClinica") or "").strip(),
                                  (d.get("JustificativaTecnica") or "").strip()) if x)[:2000] or None
    cid = ((d.get("IdCid1") or {}).get("valor") or "").strip().upper()[:10] or None
    return {
        "id": ida, "sid": f"N{ida}", "fase": fase, "status": status, "situacao": p.get("DESC_STATUS_AGENDAMENTO"),
        "data": dt(p.get("DT_INCLUSAO")) or datetime.now(), "conv": conv, "med": (med_cod, med_nome, med_crm),
        "procs": procs, "cd": cd or None, "nome": nome_pac[:255] or "SEM NOME", "fone": fone[:50] or None,
        "sem_cad": sem_cad, "aviso": aviso,
        "data_cirurgia": ((ctx["aviso_mv"].get(aviso) or (None, None))[1] if aviso else None)
                         or dt(p.get("DT_CIRURGIA_AGENDADA")),
        "obs": obs, "indic": indic, "cid": cid, "det": d, "p": p,
    }, None


def historico(g):
    """[(StatusID, data, comentario)] — SOLICITADO, trocas de fase do log, fase atual."""
    d, p = g["det"], g["p"]
    solicitante = limpo(d.get("NmSolicitante"))
    linhas = [(1, g["data"], f"{MARCADOR} Pedido nº {g['id']} criado no NEOH"
               + (f" por {solicitante}" if solicitante else "") + ".")]
    logs = d.get("logs") if isinstance(d.get("logs"), list) else []
    for l in sorted(logs, key=lambda x: str(x.get("DT_LOG") or "")):
        f = fase_de_log(l.get("COMPLEMENTO"))
        st = FASE_STATUS.get(f or "")
        quando = dt(l.get("DT_LOG"))
        if st is None or not quando or st == linhas[-1][0]:
            continue
        linhas.append((st, quando, f"{MARCADOR} NEOH: troca de fase para {f}"
                       + (f" por {limpo(l.get('NM_USUARIO'))}" if l.get("NM_USUARIO") else "") + "."))
    if linhas[-1][0] != g["status"]:
        linhas.append((g["status"], max(datetime.now(), linhas[-1][1]),
                       f"{MARCADOR} Fase atual no NEOH: {g['fase']}."))
    # o histórico tem de andar para frente no tempo
    for i in range(1, len(linhas)):
        if linhas[i][1] < linhas[i - 1][1]:
            linhas[i] = (linhas[i][0], linhas[i - 1][1], linhas[i][2])
    return linhas


def comentarios(g):
    out = []
    cs = g["det"].get("comentarios") if isinstance(g["det"].get("comentarios"), list) else []
    for c in sorted(cs, key=lambda x: str(x.get("DT_COMENTARIO") or "")):
        texto = re.sub(r"<[^>]+>", " ", str(c.get("DS_COMENTARIO") or "")).strip()
        quando = dt(c.get("DT_COMENTARIO"))
        if not texto or not quando:
            continue
        autor = limpo(c.get("NM_USUARIO"))
        out.append((quando, autor, f"[NEOH · {autor or 'sem autor'}] {texto}"))
    p, d = g["p"], g["det"]
    extra = [f"{rot}: {v}" for rot, v in (
        ("Nº guia", p.get("NR_GUIA_AUTORIZACAO") or d.get("NumeroGuia")),
        ("Senha", p.get("SENHA_AUTORIZACAO") or d.get("SenhaGuia")),
        ("Protocolo operadora", p.get("PROTOCOLO_OPERADORA")),
        ("Carteirinha", d.get("Carteirinha")),
        ("Plano", (d.get("CustomIdPlano") or {}).get("texto")),
        ("Acomodação", (d.get("TipoAcomodacao") or {}).get("texto")),
        ("Regime", (d.get("RegimeInternacao") or {}).get("texto")),
        ("Caráter", (d.get("CaraterAtendimento") or {}).get("texto")),
        ("Data prevista", d.get("DataPrevista")),
        ("OPME", ", ".join(f"{o['cols'][2]} ({o['cols'][3]})" for o in d.get("opme") or []
                           if len(o["cols"]) > 3 and o["cols"][2])),
        ("Situação no NEOH", g["situacao"]),
    ) if v and str(v).strip() not in ("", "0", "None")]
    sem_mv = [x["tuss"] for x in g["procs"] if not x["no_mv"]]
    if sem_mv:
        extra.append("TUSS sem cadastro no MV: " + ", ".join(sem_mv))
    if extra:
        out.append((None, None, f"{MARCADOR} Dados do pedido no NEOH — " + " · ".join(extra)))
    return out


# --------------------------------------------------------------------------- gravação
def proximo_proc(cur):
    cur.execute("""SELECT MAX(CAST(SUBSTRING(SolicitacaoProcedID, 2) AS UNSIGNED)) n FROM solicitacoes
                    WHERE SolicitacaoProcedID REGEXP '^P[0-9]+$' FOR UPDATE""")
    return (cur.fetchone()["n"] or 0)


def gravar(cur, g, usuarios):
    sid = g["sid"]
    seq = proximo_proc(cur)
    pac_id = f"{g['cd']:06d}" if g["cd"] else None
    med_cod, med_nome, med_crm = g["med"]
    for i, pr in enumerate(g["procs"], start=1):
        cur.execute("""INSERT INTO solicitacoes
              (SolicitacaoID, SolicitacaoProcedID, DataSolicitacao, PacienteID, PacienteNome, PacienteTelefone,
               ProcedimentoID, ProcedimentoNome, Lateralidade, MedicoCod, MedicoNome, MedicoCRM,
               ConvenioCod, ConvenioNome, EmpresaCod, EmpresaNome, DataCirurgia, Marca, Origem, CirurgiaISN,
               ObservacaoSolicitacao, IndicacaoClinica, CID, CodigoTUSS)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (sid, f"P{seq + i:05d}", g["data"], pac_id, g["nome"], g["fone"], pr["tuss"], pr["nome"],
                     pr["lado"], med_cod, med_nome, med_crm, g["conv"][0], g["conv"][1], EMPRESA[0], EMPRESA[1],
                     g["data_cirurgia"], MARCA, ORIGEM, g["aviso"], g["obs"], g["indic"], g["cid"], pr["tuss"]))
    hist = historico(g)
    ids = []
    anterior = None
    for pos, (st, quando, com) in enumerate(hist, start=1):
        dur = int((quando - anterior).total_seconds()) if anterior else None
        cur.execute("""INSERT INTO autorizacaostatushistorico
                          (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao, DuracaoAnteriorSegundos)
                       VALUES (%s,%s,%s,%s,%s,%s)""", (sid, st, com[:1000], quando, pos, dur))
        ids.append((cur.lastrowid, quando))
        anterior = quando
    ult_id, ult_q = ids[-1]
    cur.execute("""INSERT INTO autorizacao (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                   VALUES (%s,%s,%s,%s,%s)""", (sid, ult_id, hist[-1][0], ult_q, hist[-1][2][:1000]))
    for quando, autor, texto in comentarios(g):
        h = ids[0][0]
        for hid, hq in ids:
            if quando and hq <= quando:
                h = hid
        if quando is None:
            h = ult_id
        uid = usuarios.get(norm(autor)) if autor else None
        for k in range(0, len(texto), 1000):
            cur.execute("""INSERT INTO statuscomentario (StatusHistoricoID, UsuarioID, ComentarioTexto, DataRegistro)
                           VALUES (%s,%s,%s,%s)""", (h, uid, texto[k:k + 1000], quando or datetime.now()))
    if g["sem_cad"]:
        psc.registrar(cur, sid, g["sem_cad"], "Migração NEOH")
        if g["aviso"]:
            psc.marcar_aviso(cur, sid, g["aviso"])
    cur.execute("""INSERT INTO neoh_migracao (IdAgendamento, SolicitacaoID, FaseNEOH, SituacaoNEOH, MigradoEm)
                   VALUES (%s,%s,%s,%s,NOW())""", (g["id"], sid, g["fase"], g["situacao"]))
    cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                   VALUES (%s, NULL, 'Solicitacao', 'MIGRAR_NEOH', %s, 'SGC')""",
                (sid, f"Guia {sid} migrada do NEOH (pedido {g['id']}, fase {g['fase']}"
                      + (f", aviso {g['aviso']}" if g["aviso"] else "")
                      + (", paciente sem cadastro no MV" if g["sem_cad"] else "") + ")."))


def atualizar(cur, mig, p, aviso_sit):
    """Traz a fase nova do NEOH se ninguém mexeu na guia no SGI depois da migração. Devolve texto ou None."""
    sid = mig["SolicitacaoID"]
    fase = str(p.get("DS_FASE") or "").strip().upper()
    situacao = p.get("DESC_STATUS_AGENDAMENTO")
    if situacao == "Cancelado" or fase == "CANCELADO":
        novo, fase = 16, "CANCELADO"
    elif situacao == "Realizado" or fase == "REALIZADO":
        novo, fase = 15, "REALIZADO"
    else:
        novo = FASE_STATUS.get(fase)
    if novo is None or (fase == mig["FaseNEOH"] and situacao == mig["SituacaoNEOH"]):
        return None
    cur.execute("""SELECT StatusID, Comentario FROM autorizacaostatushistorico WHERE SolicitacaoID=%s
                    ORDER BY StatusHistoricoID DESC LIMIT 1""", (sid,))
    ult = cur.fetchone()
    if not ult or not str(ult["Comentario"] or "").startswith(MARCADOR):
        return None            # o SGI já mexeu: o SGI manda
    cur.execute("UPDATE neoh_migracao SET FaseNEOH=%s, SituacaoNEOH=%s, AtualizadoEm=NOW() WHERE IdAgendamento=%s",
                (fase, situacao, mig["IdAgendamento"]))
    if ult["StatusID"] == novo:
        return None
    from app.utils.mv_status_cirurgia import _mover
    _mover(cur, sid, novo, f"{MARCADOR} Fase atual no NEOH: {fase}.")
    return f"{sid}: {fg.NOME.get(ult['StatusID'], ult['StatusID'])} → {fase}"


# --------------------------------------------------------------------------- anexos
def migrar_anexos(cur, conn, limite, base_neoh):
    import urllib.request
    import urllib.parse
    from app.routes.anexos import build_unc_dest, caminho_local, ensure_unique_path, makedirs_safe
    from werkzeug.utils import secure_filename
    cur.execute("SELECT TipoAnexoID, Nome FROM tipos_anexo WHERE Ativo = 1")
    tipos = {norm(r["Nome"]): r["TipoAnexoID"] for r in cur.fetchall()}
    cur.execute("""SELECT m.IdAgendamento, m.SolicitacaoID, MAX(s.PacienteID) PacienteID
                     FROM neoh_migracao m JOIN solicitacoes s ON s.SolicitacaoID = m.SolicitacaoID
                    WHERE m.Anexos IS NULL GROUP BY m.IdAgendamento, m.SolicitacaoID LIMIT %s""", (limite,))
    pend = cur.fetchall()
    ck = base_neoh["cookie"]
    total = 0
    for r in pend:
        f = os.path.join(base_neoh["det"], f"{r['IdAgendamento']}.json")
        if not os.path.exists(f):
            continue
        anexos = json.load(open(f)).get("anexos")
        if not isinstance(anexos, list):
            continue
        pasta = build_unc_dest(r["PacienteID"] or "SEM_CADASTRO", r["SolicitacaoID"])
        makedirs_safe(pasta)
        n = 0
        for a in anexos:
            if str(a.get("FLAG_ATIVO")) not in ("True", "true", "1") or not a.get("FILE_NAME"):
                continue
            url = (f"{base_neoh['web']}/Anexo/DownloadAnexo?idAgendamento={r['IdAgendamento']}"
                   f"&filename={urllib.parse.quote(a['FILE_NAME'])}")
            req = urllib.request.Request(url, headers={"Cookie": ck, "User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=180) as resp:
                if "Account/Login" in resp.geturl():
                    raise RuntimeError("sessão do NEOH expirou")
                dados = resp.read()
            nome = (a.get("GetFileName") or a["FILE_NAME"]).strip()
            caminho = ensure_unique_path(pasta / (secure_filename(nome) or secure_filename(a["FILE_NAME"]) or "anexo"))
            with open(caminho_local(caminho), "wb") as fh:
                fh.write(dados)
            tipo = tipos.get(norm(a.get("NomeTipoDocumento")))
            cur.execute("""INSERT IGNORE INTO anexossolicitacao (AnexoSolicitacaoID, AnexoNome, TipoAnexoID, CaminhoAnexo, DataAnexo)
                           VALUES (%s,%s,%s,%s,%s)""",
                        (f"{r['SolicitacaoID']}-{str(a['ID_ANEXO']).replace('-', '')[:30]}", nome[:255], tipo,
                         str(caminho), dt(a.get("DT_CADASTRO")) or datetime.now()))
            n += 1
        cur.execute("UPDATE neoh_migracao SET Anexos=%s WHERE IdAgendamento=%s", (n, r["IdAgendamento"]))
        conn.commit()
        total += n
    return len(pend), total


# --------------------------------------------------------------------------- principal
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dados", required=True)
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--anexos", action="store_true")
    ap.add_argument("--limite", type=int, default=0)
    ap.add_argument("--so", default="")
    ap.add_argument("--cookie", default="", help="arquivo storage_state do NEOH (para --anexos)")
    a = ap.parse_args()

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    cur.execute(DDL)
    psc.garantir(cur)
    conn.commit()
    cur.execute("SET @usuario_id = 0")

    if a.anexos:
        est = json.load(open(a.cookie))
        ck = "; ".join(f"{c['name']}={c['value']}" for c in est["cookies"] if "intelectah" in c["domain"]
                       and c["name"] not in ("ASP.NET_SessionId", "ARRAffinity", "ARRAffinitySameSite"))
        guias, arquivos = migrar_anexos(cur, conn, a.limite or 100000,
                                        {"cookie": ck, "web": "https://maxday.intelectah.com.br",
                                         "det": os.path.join(a.dados, "det")})
        print(f"anexos: {arquivos} arquivo(s) em {guias} guia(s)")
        return

    pedidos, det = carregar(a.dados)
    so = {int(x) for x in a.so.split(",") if x.strip()}
    cur.execute("SELECT * FROM neoh_migracao")
    migrados = {int(r["IdAgendamento"]): r for r in cur.fetchall()}

    # 1) guias já migradas: fase nova do NEOH
    mudou = []
    if migrados:
        for ida, mig in migrados.items():
            p = pedidos.get(ida)
            if p and (not so or ida in so):
                r = atualizar(cur, mig, p, None) if a.aplicar else None
                if r:
                    mudou.append(r)
        if a.aplicar:
            conn.commit()

    # 2) pedidos novos em andamento
    cand = [p for i, p in pedidos.items() if p.get("DESC_STATUS_AGENDAMENTO") in EM_ANDAMENTO and eh_geral(p)
            and i not in migrados and (not so or i in so)]
    sem_det = [int(p["ID_AGENDAMENTO"]) for p in cand if int(p["ID_AGENDAMENTO"]) not in det]
    cand = [p for p in cand if int(p["ID_AGENDAMENTO"]) in det]
    # oftalmologia do NEOH fica em stand by: não entra no SGI (scripts/neoh_stand_by.py)
    oft = [p for p in cand if fg.eh_oftalmo_neoh(det[int(p["ID_AGENDAMENTO"])].get("DsEspecialidade"))]
    cand = [p for p in cand if p not in oft]
    if oft:
        print(f"oftalmologia em stand by (não migradas): {len(oft)}")
    if a.limite:
        cand = cand[:a.limite]
    print(f"em andamento a migrar: {len(cand)} (sem detalhe baixado: {len(sem_det)}); já migradas: {len(migrados)}")

    med_mv_f = os.path.join(a.dados, "med_mv.json")
    med_mv = {k: v for k, v in json.load(open(med_mv_f)).items()} if os.path.exists(med_mv_f) else {}
    cur.execute("SELECT MedicoCod, MedicoNome FROM medicos")
    med_nome = {norm(r["MedicoNome"]): (r["MedicoCod"], r["MedicoNome"]) for r in cur.fetchall()}
    for k, v in med_mv.items():
        med_nome.setdefault(norm(k.split("|")[0]), (v[0], v[1]))
    cur.execute("SELECT UsuarioID, Nome FROM usuarios")
    usuarios = {norm(r["Nome"]): r["UsuarioID"] for r in cur.fetchall()}

    tuss = {dig(l.get("tuss") or "") for p in cand for l in det[int(p["ID_AGENDAMENTO"])].get("procedimentos") or []}
    tuss.discard("")
    cpfs = {dig(det[int(p["ID_AGENDAMENTO"])].get("CpfPaciente")) for p in cand}
    cpfs = {c for c in cpfs if len(c) == 11}
    avisos = {int(dig(p.get("AVISO_CIRURGIA"))) for p in cand if dig(p.get("AVISO_CIRURGIA"))}
    cds = {int(p.get("CdPaciente") or 0) for p in cand} - {0}
    # prontuário que o MV ligou ao aviso também precisa existir (mesma conferência)
    prest_crm, prest_nome = mv_prestadores()
    ctx = {"conv": mv_convenios(), "prest_crm": prest_crm, "prest_nome": prest_nome, "med_mv": med_mv, "med_nome": med_nome,
           "pro_fat": mv_procedimentos(tuss) if tuss else {},
           "cpf_mv": mv_pacientes_cpf(cpfs) if cpfs else {},
           "pac_mv": mv_pacientes_existem(cds) if cds else set(),
           "aviso_sit": mv_situacao_avisos(avisos) if avisos else {},
           "aviso_mv": mv_avisos(avisos) if avisos else {}}

    from collections import Counter
    fases, recusas, pac, ok = Counter(), Counter(), Counter(), 0
    exemplos = {}
    for p in cand:
        g, motivo = montar(p, det[int(p["ID_AGENDAMENTO"])], ctx)
        if not g:
            chave = re.sub(r":.*", "", motivo)
            recusas[chave] += 1
            exemplos.setdefault(chave, []).append(f"{p['ID_AGENDAMENTO']} {motivo}")
            continue
        fases[g["fase"]] += 1
        pac["prontuário" if g["cd"] else "sem cadastro"] += 1
        if a.aplicar:
            try:
                gravar(cur, g, usuarios)
                conn.commit()
                ok += 1
            except Exception as e:
                conn.rollback()
                recusas["erro ao gravar"] += 1
                exemplos.setdefault("erro ao gravar", []).append(f"{g['id']} {str(e).splitlines()[0][:200]}")
    print("por fase:", dict(fases))
    print("paciente:", dict(pac))
    print("tuss fora do MV:", len(tuss - set(ctx["pro_fat"])), "de", len(tuss))
    print("não migram:", dict(recusas))
    for k, v in exemplos.items():
        print(f"  {k}: " + " | ".join(v[:5]))
    if a.aplicar:
        print(f"gravadas: {ok}")
        if mudou:
            print(f"fase atualizada em {len(mudou)}: " + "; ".join(mudou[:20]))
    else:
        print("(simulação — use --aplicar para gravar)")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
