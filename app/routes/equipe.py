"""Cirurgias da equipe assistencial (enfermagem e anestesia).

O mapa cirúrgico é a ferramenta de quem AGENDA: grade de salas × horário, com
filtros e ações. Quem está na sala precisa de outra coisa: a lista do dia, em
ordem de horário, com tudo o que importa sobre cada paciente à mão:

    idade, convênio, procedimento e lateralidade, cirurgião e anestesista,
    alergias registradas no PEP do MV, observações (do aviso, da solicitação,
    da pré-internação e os comentários das etapas) e os anexos da solicitação,
    abertos ali mesmo, sem baixar.

Só consulta: nada desta tela grava no MV nem no SGA. O módulo é
EquipeAssistencial (perfis Enfermeiro e Anestesista).
"""
import mimetypes
import os
from datetime import date, datetime, timedelta

from flask import Blueprint, abort, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException

from app.utils import mv_cirurgia_mapa
from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required, perfil_required

bp = Blueprint("equipe", __name__, url_prefix="/equipe")

MODULO = "EquipeAssistencial"
_DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]

# Situações que a equipe vê: o que vai acontecer ou já aconteceu no dia.
# Cancelada e suspensa ficam de fora por padrão (a pessoa pode ligar).
SITUACOES_EQUIPE = mv_cirurgia_mapa.SITUACOES_PADRAO   # agendada, pendente, realizada

# PW_ALERGIA_PAC.TP_ALERGIA (PEP do MV)
_TIPO_ALERGIA = {"S": "Medicamento/substância", "A": "Alimento", "O": "Outra",
                 "D": "Desconhecida", "N": "Negada"}


def _data(valor, padrao):
    try:
        return datetime.strptime(valor, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return padrao


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _ocultas():
    from app.routes.central import _ocultas as ocultas
    return ocultas()


# --------------------------------------------------------------------------
# MV: alergias do PEP
# --------------------------------------------------------------------------
def alergias(cd_pacientes):
    """{cd_paciente: {"negada": bool, "itens": [{"tipo", "nome", "obs", "severidade"}]}}

    Do PEP do MV (PW_PROBLEMA + PW_ALERGIA_PAC), só problemas ativos. "Negada"
    é o registro de que o paciente disse não ter alergia — diferente de não
    ter registro nenhum, que a tela mostra como "não informado".
    """
    cods = sorted({int(c) for c in cd_pacientes if c})
    if not cods:
        return {}
    from conexao_mv import fetch_all
    out = {}
    for i in range(0, len(cods), 500):
        lote = cods[i:i + 500]
        binds = {f"p{j}": c for j, c in enumerate(lote)}
        try:
            linhas = fetch_all(f"""
                SELECT p.CD_PACIENTE, a.TP_ALERGIA, a.TP_SEVERIDADE,
                       s.DS_SUBSTANCIA, al.DS_ALIMENTO, a.DS_ALIMENTO_AVULSO,
                       a.DS_OUTROS, a.DS_OBSERVACAO
                  FROM DBAMV.PW_PROBLEMA p
                  JOIN DBAMV.PW_ALERGIA_PAC a ON a.CD_PROBLEMA = p.CD_PROBLEMA
                  LEFT JOIN DBAMV.SUBSTANCIA s ON s.CD_SUBSTANCIA = a.CD_SUBSTANCIA
                  LEFT JOIN DBAMV.PW_ALIMENTO al ON al.CD_ALIMENTO = a.CD_ALIMENTO
                 WHERE NVL(p.SN_ATIVO, 'S') = 'S'
                   AND p.CD_PACIENTE IN ({", ".join(":" + k for k in binds)})
                 ORDER BY p.DH_CRIACAO DESC""", binds)
        except Exception as e:
            print(f"[EQUIPE] alergias não lidas: {e}")
            return out
        for r in linhas:
            d = out.setdefault(int(r["CD_PACIENTE"]), {"negada": False, "itens": []})
            tipo = r.get("TP_ALERGIA")
            if tipo == "N":
                d["negada"] = True
                continue
            nome = (r.get("DS_SUBSTANCIA") or r.get("DS_ALIMENTO") or r.get("DS_ALIMENTO_AVULSO")
                    or r.get("DS_OUTROS") or "").strip()
            obs = (r.get("DS_OBSERVACAO") or "").strip()
            if not nome and not obs:
                continue
            item = {"tipo": _TIPO_ALERGIA.get(tipo, tipo or ""), "nome": nome or obs,
                    "obs": obs if nome and obs and obs.upper() != nome.upper() else "",
                    "severidade": r.get("TP_SEVERIDADE") or ""}
            if item not in d["itens"]:
                d["itens"].append(item)
    # Quem tem alergia registrada não é "negada", mesmo que um registro antigo diga isso.
    for d in out.values():
        if d["itens"]:
            d["negada"] = False
    return out


# --------------------------------------------------------------------------
# MV: anexos do paciente
# --------------------------------------------------------------------------
MV_ANEXOS_LIMITE = 80


def anexos_mv(cd_paciente, cd_aviso=None, atendimento=None):
    """Arquivos anexados no MV, em duas origens:

    - "pep": anexo de prontuário (ARQUIVO_ATENDIMENTO → ARQUIVO_DOCUMENTO), o
      que a recepção e os exames anexam ao paciente (ficha, OCT, retinografia,
      exames...). Vale o paciente inteiro, mais recentes primeiro; documento
      clínico cancelado no PEP fica de fora.
    - "guia": anexos da guia do convênio (ANEXOS_GUIA) da guia ligada a ESTE
      aviso ou atendimento.
    """
    from conexao_mv import fetch_all
    out = []
    if cd_paciente:
        try:
            for r in fetch_all(f"""
                SELECT aa.CD_ARQUIVO_ATENDIMENTO COD, aa.DH_CRIACAO QUANDO, aa.CD_ATENDIMENTO ATEND,
                       ad.DS_ORIGEM ORIGEM, ad.DS_NOME_ARQUIVO ARQUIVO, ad.TP_EXTENSAO EXT,
                       ad.DS_AUTOR AUTOR, aa.DS_DESCRICAO DESCRICAO
                  FROM DBAMV.ARQUIVO_ATENDIMENTO aa
                  JOIN DBAMV.ARQUIVO_DOCUMENTO ad ON ad.CD_ARQUIVO_DOCUMENTO = aa.CD_ARQUIVO_DOCUMENTO
                  LEFT JOIN DBAMV.PW_DOCUMENTO_CLINICO dc ON dc.CD_DOCUMENTO_CLINICO = aa.CD_DOCUMENTO_CLINICO
                 WHERE aa.CD_PACIENTE = :pac
                   AND NVL(dc.TP_STATUS, 'X') <> 'CANCELADO'
                 ORDER BY aa.DH_CRIACAO DESC
                 FETCH FIRST {MV_ANEXOS_LIMITE} ROWS ONLY""", {"pac": int(cd_paciente)}):
                arquivo = (r["ARQUIVO"] or "").replace("/", "\\").rsplit("\\", 1)[-1]
                ext = (r["EXT"] or (arquivo.rsplit(".", 1)[-1] if "." in arquivo else "")).lower()
                origem = (r["ORIGEM"] or "").strip()
                # Ficha de anestesia do AxReg chega com origem curta.
                curto = {"TRANS": "Ficha anestésica – transoperatório",
                         "PRE": "Ficha anestésica – pré-operatório",
                         "POS": "Ficha anestésica – pós-operatório"}
                origem = curto.get(origem.upper(), origem)
                descricao = (r["DESCRICAO"] or "").strip()
                descricao = curto.get(descricao.upper(), descricao)
                out.append({"id": f"pep-{r['COD']}", "fonte": "Prontuário (MV)",
                            "nome": descricao or origem or arquivo,
                            "arquivo": arquivo, "ext": ext, "existe": True,
                            "tipo": origem, "autor": (r["AUTOR"] or "").strip(),
                            "data": r["QUANDO"].strftime("%d/%m/%Y") if r["QUANDO"] else ""})
        except Exception as e:
            print(f"[EQUIPE] anexos do prontuário (MV): {e}")
    if cd_aviso or atendimento:
        try:
            for r in fetch_all("""
                SELECT ag.CD_ANEXOS_GUIA COD, ag.NM_DOCUMENTO NOME, ag.TP_DOCUMENTO EXT,
                       ag.DT_EFETIVACAO QUANDO, g.NR_GUIA
                  FROM DBAMV.GUIA g
                  JOIN DBAMV.ANEXOS_GUIA ag ON ag.CD_GUIA = g.CD_GUIA
                 WHERE (g.CD_AVISO_CIRURGIA = :av OR (:at IS NOT NULL AND g.CD_ATENDIMENTO = :at))
                   AND (:pac IS NULL OR g.CD_PACIENTE = :pac)
                 ORDER BY ag.DT_EFETIVACAO DESC""",
                    {"av": cd_aviso, "at": atendimento, "pac": cd_paciente}):
                nome = (r["NOME"] or "").strip()
                ext = (r["EXT"] or "").strip().lstrip(".").lower()
                if not ext and "." in nome:
                    ext = nome.rsplit(".", 1)[-1].lower()
                out.append({"id": f"guia-{r['COD']}", "fonte": "Guia do convênio (MV)",
                            "nome": nome or "Anexo da guia", "arquivo": nome, "ext": ext, "existe": True,
                            "tipo": f"Guia {r['NR_GUIA']}" if r.get("NR_GUIA") else "Guia",
                            "autor": "", "data": r["QUANDO"].strftime("%d/%m/%Y") if r["QUANDO"] else ""})
        except Exception as e:
            print(f"[EQUIPE] anexos da guia (MV): {e}")
    return out


# --------------------------------------------------------------------------
# SGA: solicitação ligada ao aviso
# --------------------------------------------------------------------------
def _solicitacoes_dos_avisos(linhas):
    """{cd_aviso: [SolicitacaoID, ...]} pela mesma ligação do mapa: o aviso
    (solicitacoes.CirurgiaISN) ou o atendimento do MV."""
    por_aviso = {str(r["COD"]): r["COD"] for r in linhas}
    por_atend = {str(r["ATENDIMENTO"]): r["COD"] for r in linhas if r.get("ATENDIMENTO")}
    if not linhas:
        return {}
    out = {}
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        marc_av = ",".join(["%s"] * len(por_aviso))
        marc_at = ",".join(["%s"] * len(por_atend)) or "NULL"
        cur.execute(f"""
            SELECT SolicitacaoID, MAX(CirurgiaISN) ISN, MAX(Atendimento) ATEND
              FROM solicitacoes
             WHERE CirurgiaISN IN ({marc_av}) OR Atendimento IN ({marc_at})
             GROUP BY SolicitacaoID""", (*por_aviso.keys(), *por_atend.keys()))
        for r in cur.fetchall():
            cod = por_aviso.get(str(r["ISN"] or "")) or por_atend.get(str(r["ATEND"] or ""))
            if cod is not None:
                out.setdefault(cod, []).append(r["SolicitacaoID"])
    finally:
        cur.close(); c.close()
    return out


def _resumo_sga(sids_por_aviso):
    """Contagens e observações curtas para os cartões da lista."""
    todos = sorted({s for v in sids_por_aviso.values() for s in v})
    if not todos:
        return {}
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    por_sid = {s: {"anexos": 0, "comentarios": 0, "obs": "", "lateralidade": ""} for s in todos}
    try:
        marc = ",".join(["%s"] * len(todos))
        cur.execute(f"""SELECT SolicitacaoID, MAX(ObservacaoSolicitacao) Obs,
                               GROUP_CONCAT(DISTINCT NULLIF(TRIM(Lateralidade), '') SEPARATOR ', ') Lat
                          FROM solicitacoes WHERE SolicitacaoID IN ({marc})
                         GROUP BY SolicitacaoID""", todos)
        for r in cur.fetchall():
            por_sid[r["SolicitacaoID"]]["obs"] = (r["Obs"] or "").strip()
            por_sid[r["SolicitacaoID"]]["lateralidade"] = r["Lat"] or ""
        cur.execute(f"""SELECT SUBSTRING_INDEX(AnexoSolicitacaoID, '-', 1) Sid, COUNT(*) n
                          FROM anexossolicitacao
                         WHERE SUBSTRING_INDEX(AnexoSolicitacaoID, '-', 1) IN ({marc})
                         GROUP BY Sid""", todos)
        for r in cur.fetchall():
            if r["Sid"] in por_sid:
                por_sid[r["Sid"]]["anexos"] = int(r["n"])
        cur.execute(f"""SELECT h.SolicitacaoID Sid, COUNT(*) n
                          FROM autorizacaostatushistorico h
                          JOIN statuscomentario c ON c.StatusHistoricoID = h.StatusHistoricoID
                         WHERE h.SolicitacaoID IN ({marc})
                           AND c.ComentarioTexto IS NOT NULL AND TRIM(c.ComentarioTexto) <> ''
                         GROUP BY h.SolicitacaoID""", todos)
        for r in cur.fetchall():
            if r["Sid"] in por_sid:
                por_sid[r["Sid"]]["comentarios"] = int(r["n"])
    finally:
        cur.close(); c.close()
    try:
        from app.routes.opme import resumo_por_solicitacao
        c = get_mysql_connection(); cur = c.cursor(dictionary=True)
        try:
            opme = resumo_por_solicitacao(cur, todos)
        finally:
            cur.close(); c.close()
    except Exception as e:
        print(f"[EQUIPE] OPME: {e}")
        opme = {}
    out = {}
    for cod, sids in sids_por_aviso.items():
        out[cod] = {
            "opme": next((opme[s] for s in sids if s in opme), None),
            "sids": sids,
            "anexos": sum(por_sid[s]["anexos"] for s in sids),
            "comentarios": sum(por_sid[s]["comentarios"] for s in sids),
            "obs": " · ".join(o for o in dict.fromkeys(por_sid[s]["obs"] for s in sids) if o),
            "lateralidade": ", ".join(l for l in dict.fromkeys(por_sid[s]["lateralidade"] for s in sids) if l),
        }
    return out


def _pre_internacao(cods):
    if not cods:
        return {}
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        from app.routes.central import _ensure_pre_internacao
        _ensure_pre_internacao(cur)
        cur.execute(f"SELECT * FROM mapa_pre_internacao WHERE CdAviso IN ({','.join(['%s'] * len(cods))})",
                    list(cods))
        rows = {int(r["CdAviso"]): r for r in cur.fetchall()}
        c.commit()
        return rows
    except Exception as e:
        print(f"[EQUIPE] pré-internação não lida: {e}")
        return {}
    finally:
        cur.close(); c.close()


# --------------------------------------------------------------------------
# Telas
# --------------------------------------------------------------------------
@bp.route("/cirurgias")
@login_required
@perfil_required(MODULO)
def cirurgias():
    hoje = date.today()
    dia = _data(request.args.get("data"), hoje)
    centro = request.args.get("centro") or None
    sala = request.args.get("sala") or None
    ver_canceladas = request.args.get("canceladas") == "1"
    situacoes = tuple(mv_cirurgia_mapa.SITUACOES) if ver_canceladas else SITUACOES_EQUIPE

    ocultas = _ocultas()
    salas = [s for s in mv_cirurgia_mapa.salas(centro) if int(s["COD"]) not in ocultas]
    if sala and not any(str(s["COD"]) == sala for s in salas):
        sala = None

    erro = None
    try:
        linhas = mv_cirurgia_mapa.avisos(dia, dia, centro=centro, sala=sala, situacoes=situacoes)
    except Exception as e:
        print(f"[EQUIPE] avisos do MV: {e}")
        linhas, erro = [], "Não foi possível ler as cirurgias do MV agora. Tente de novo em instantes."
    linhas = [r for r in linhas if r.get("SALA") is None or int(r["SALA"]) not in ocultas]
    linhas.sort(key=lambda r: (r["SEM_HORA"], r["INICIO"], r.get("SALA_NOME") or ""))

    try:
        sga = _resumo_sga(_solicitacoes_dos_avisos(linhas))
    except Exception as e:
        print(f"[EQUIPE] SGA: {e}")
        sga = {}
    alerg = alergias(r.get("CD_PACIENTE") for r in linhas)
    pre = _pre_internacao([int(r["COD"]) for r in linhas])

    agora = datetime.now()
    for r in linhas:
        r["SGA"] = sga.get(r["COD"]) or {}
        r["ALERGIA"] = alerg.get(int(r["CD_PACIENTE"])) if r.get("CD_PACIENTE") else None
        r["PRE"] = pre.get(int(r["COD"])) or {}
        r["ALERTAS_TXT"] = [mv_cirurgia_mapa.ALERTAS[a] for a in r["ALERTAS"]]
        fim = r["INICIO"] + timedelta(minutes=r["MINUTOS"])
        r["AGORA"] = (dia == hoje and not r["SEM_HORA"] and r["SITUACAO"] not in ("C", "S", "R")
                      and r["INICIO"] <= agora <= fim)

    contagem = {}
    for r in linhas:
        contagem[r["SITUACAO_NOME"]] = contagem.get(r["SITUACAO_NOME"], 0) + 1

    return render_template(
        "equipe/cirurgias.html", cirurgias=linhas, dia=dia, hoje=hoje, erro=erro,
        dia_extenso=f"{_DIAS[dia.weekday()]}, {dia.strftime('%d/%m/%Y')}",
        anterior=(dia - timedelta(days=1)).isoformat(), seguinte=(dia + timedelta(days=1)).isoformat(),
        centros=mv_cirurgia_mapa.centros(), salas=salas, contagem=contagem,
        filtros={"centro": centro or "", "sala": sala or "", "canceladas": ver_canceladas},
        com_alergia=sum(1 for r in linhas if r["ALERGIA"] and r["ALERGIA"]["itens"]),
    )


@bp.route("/cirurgias/aviso/<int:cd_aviso>/detalhe")
@login_required
@perfil_required(MODULO)
def detalhe(cd_aviso):
    """Tudo do paciente para a gaveta: alergias, solicitação, observações,
    comentários das etapas, pendências em aberto, pré-internação, anexos e as
    outras cirurgias dele."""
    from app.routes.anexos import caminho_local
    from pathlib import PureWindowsPath

    cd_paciente = _int(request.args.get("pac"))
    atendimento = _int(request.args.get("atend"))
    dados = {"alergia": None, "solicitacoes": [], "pre": {}, "outras": []}

    if cd_paciente:
        dados["alergia"] = alergias([cd_paciente]).get(cd_paciente) or {"negada": False, "itens": []}
        try:
            dados["outras"] = [
                {"aviso": r["COD"], "data": r["DATA"], "situacao": r["SITUACAO_NOME"],
                 "sala": r.get("SALA_NOME") or "", "proc": r.get("PROCEDIMENTOS") or ""}
                for r in mv_cirurgia_mapa.outras_do_paciente(cd_paciente, excluir=cd_aviso)]
        except Exception as e:
            print(f"[EQUIPE] outras cirurgias: {e}")

    pre = _pre_internacao([cd_aviso]).get(cd_aviso) or {}
    if pre.get("AtualizadoEm"):
        pre["AtualizadoEm"] = pre["AtualizadoEm"].strftime("%d/%m/%Y %H:%M")
    dados["pre"] = {k: v for k, v in pre.items() if v not in (None, "")}

    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT s.SolicitacaoID, MAX(s.PacienteID) PacienteID,
                   MIN(s.DataSolicitacao) DataSolicitacao,
                   GROUP_CONCAT(DISTINCT s.ProcedimentoNome ORDER BY s.ProcedimentoNome SEPARATOR ' + ') Procedimentos,
                   GROUP_CONCAT(DISTINCT NULLIF(TRIM(s.Lateralidade), '') SEPARATOR ', ') Lateralidade,
                   MAX(s.MedicoNome) MedicoNome, MAX(s.ConvenioNome) ConvenioNome,
                   MAX(s.PacienteTelefone) Telefone,
                   MAX(s.ObservacaoSolicitacao) Observacao, MAX(s.IndicacaoClinica) Indicacao,
                   MAX(s.CID) CID
              FROM solicitacoes s
             WHERE s.CirurgiaISN = %(av)s OR (%(at)s IS NOT NULL AND s.Atendimento = %(at)s)
             GROUP BY s.SolicitacaoID
             ORDER BY MIN(s.DataSolicitacao) DESC
             LIMIT 5""", {"av": cd_aviso, "at": atendimento})
        sols = cur.fetchall()
        for s in sols:
            sid = s["SolicitacaoID"]
            cur.execute("""SELECT st.StatusNome FROM autorizacao a
                             LEFT JOIN statusautorizacao st ON st.StatusID = a.StatusID
                            WHERE a.SolicitacaoID = %s LIMIT 1""", (sid,))
            st = cur.fetchone() or {}
            cur.execute("""
                SELECT c.ComentarioTexto, c.DataRegistro, u.Nome Autor, sa.StatusNome Etapa
                  FROM autorizacaostatushistorico h
                  JOIN statuscomentario c ON c.StatusHistoricoID = h.StatusHistoricoID
                  LEFT JOIN statusautorizacao sa ON sa.StatusID = h.StatusID
                  LEFT JOIN usuarios u ON u.UsuarioID = c.UsuarioID
                 WHERE h.SolicitacaoID = %s
                   AND c.ComentarioTexto IS NOT NULL AND TRIM(c.ComentarioTexto) <> ''
                 ORDER BY c.DataRegistro DESC LIMIT 40""", (sid,))
            comentarios = [{"texto": r["ComentarioTexto"], "autor": r["Autor"] or "Sistema",
                            "etapa": r["Etapa"] or "",
                            "quando": r["DataRegistro"].strftime("%d/%m/%Y %H:%M") if r["DataRegistro"] else ""}
                           for r in cur.fetchall()]
            cur.execute("""SELECT p.Descricao, p.DataHora, u.Nome Autor
                             FROM pendencias_autorizacao p LEFT JOIN usuarios u ON u.UsuarioID = p.UsuarioID
                            WHERE p.SolicitacaoID = %s AND (p.Concluido IS NULL OR p.Concluido = 0)
                            ORDER BY p.DataHora DESC""", (sid,))
            pendencias = [{"texto": r["Descricao"] or "", "autor": r["Autor"] or "",
                           "quando": r["DataHora"].strftime("%d/%m/%Y") if r["DataHora"] else ""}
                          for r in cur.fetchall()]
            cur.execute("""SELECT a.AnexoSolicitacaoID, a.AnexoNome, a.CaminhoAnexo, a.DataAnexo,
                                  ta.Nome TipoNome
                             FROM anexossolicitacao a
                             LEFT JOIN tipos_anexo ta ON ta.TipoAnexoID = a.TipoAnexoID
                            WHERE a.AnexoSolicitacaoID LIKE %s
                            ORDER BY a.DataAnexo DESC""", (f"{sid}-%",))
            anexos = []
            for a in cur.fetchall():
                arquivo = PureWindowsPath(a["CaminhoAnexo"] or "").name
                ext = arquivo.rsplit(".", 1)[-1].lower() if "." in arquivo else ""
                try:
                    existe = os.path.exists(caminho_local(a["CaminhoAnexo"]))
                except OSError:
                    existe = False
                anexos.append({"id": a["AnexoSolicitacaoID"], "nome": (a["AnexoNome"] or arquivo).strip(),
                               "tipo": a["TipoNome"] or "", "ext": ext, "existe": existe,
                               "data": a["DataAnexo"].strftime("%d/%m/%Y") if hasattr(a["DataAnexo"], "strftime") else ""})
            dados["solicitacoes"].append({
                "id": sid, "etapa": st.get("StatusNome") or "",
                "procedimentos": s["Procedimentos"] or "", "lateralidade": s["Lateralidade"] or "",
                "medico": s["MedicoNome"] or "", "convenio": s["ConvenioNome"] or "",
                "telefone": s["Telefone"] or "",
                "observacao": (s["Observacao"] or "").strip(), "indicacao": (s["Indicacao"] or "").strip(),
                "cid": (s["CID"] or "").strip(),
                "data": s["DataSolicitacao"].strftime("%d/%m/%Y") if s["DataSolicitacao"] else "",
                "comentarios": comentarios, "pendencias": pendencias, "anexos": anexos,
            })
    except Exception as e:
        print(f"[EQUIPE] detalhe do aviso {cd_aviso}: {e}")
        return jsonify(erro="Não foi possível ler os dados do SGA."), 500
    finally:
        cur.close(); c.close()
    dados["anexos_mv"] = anexos_mv(cd_paciente, cd_aviso, atendimento)
    dados["anexos_mv_limite"] = MV_ANEXOS_LIMITE
    return jsonify(dados)


@bp.route("/anexo-mv/<fonte>/<int:cod>")
@login_required
@perfil_required(MODULO)
def anexo_mv(fonte, cod):
    """Abre no navegador um anexo guardado no MV (BLOB): do prontuário
    (ARQUIVO_ATENDIMENTO) ou da guia do convênio (ANEXOS_GUIA)."""
    from conexao_mv import get_mv_connection
    if fonte == "pep":
        sql = """SELECT ad.LO_ARQUIVO_DOCUMENTO CONTEUDO, ad.DS_NOME_ARQUIVO NOME, ad.TP_EXTENSAO EXT
                   FROM DBAMV.ARQUIVO_ATENDIMENTO aa
                   JOIN DBAMV.ARQUIVO_DOCUMENTO ad ON ad.CD_ARQUIVO_DOCUMENTO = aa.CD_ARQUIVO_DOCUMENTO
                  WHERE aa.CD_ARQUIVO_ATENDIMENTO = :cod"""
    elif fonte == "guia":
        sql = """SELECT LO_ANEXO_GUIA CONTEUDO, NM_DOCUMENTO NOME, TP_DOCUMENTO EXT
                   FROM DBAMV.ANEXOS_GUIA WHERE CD_ANEXOS_GUIA = :cod"""
    else:
        abort(404)
    try:
        with get_mv_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"cod": cod})
                linha = cur.fetchone()
                if not linha or linha[0] is None:
                    abort(404, description="Anexo não encontrado no MV.")
                lob, nome, ext = linha
                dados = lob.read() if hasattr(lob, "read") else bytes(lob)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[EQUIPE] anexo do MV {fonte}/{cod}: {e}")
        abort(502, description="Não foi possível ler o anexo no MV agora.")
    import io
    nome = (nome or "").replace("/", "\\").rsplit("\\", 1)[-1] or f"anexo-{cod}"
    ext = (ext or "").strip().lstrip(".").lower() or (nome.rsplit(".", 1)[-1].lower() if "." in nome else "")
    if ext and not nome.lower().endswith("." + ext):
        nome += "." + ext
    mime = mimetypes.guess_type(nome)[0] or "application/octet-stream"
    return send_file(io.BytesIO(dados), mimetype=mime, as_attachment=ext not in _INLINE,
                     download_name=nome)


_INLINE = {"pdf", "png", "jpg", "jpeg", "gif", "webp", "bmp", "txt"}


@bp.route("/anexo/<anexo_id>")
@login_required
@perfil_required(MODULO)
def anexo(anexo_id):
    """Abre o anexo no navegador (sem baixar). Só anexo de solicitação que tem
    cirurgia no MV — é o que a equipe assistencial enxerga."""
    from app.routes.anexos import _connect_unc_if_needed, caminho_local, resolve_storage_path
    c = get_mysql_connection(); cur = c.cursor(dictionary=True)
    try:
        cur.execute("""SELECT a.CaminhoAnexo, a.AnexoNome
                         FROM anexossolicitacao a
                        WHERE a.AnexoSolicitacaoID = %s
                          AND EXISTS (SELECT 1 FROM solicitacoes s
                                       WHERE s.SolicitacaoID = SUBSTRING_INDEX(a.AnexoSolicitacaoID, '-', 1)
                                         AND (s.CirurgiaISN IS NOT NULL OR s.Atendimento IS NOT NULL))""",
                    (anexo_id,))
        reg = cur.fetchone()
    finally:
        cur.close(); c.close()
    if not reg:
        abort(404)
    try:
        destino = resolve_storage_path(reg["CaminhoAnexo"])
        _connect_unc_if_needed()
        caminho = caminho_local(destino)
        if not os.path.exists(caminho):
            abort(404, description="Arquivo não encontrado no servidor.")
        ext = destino.suffix.lower().lstrip(".")
        mime = mimetypes.guess_type(caminho)[0] or "application/octet-stream"
        nome = (reg["AnexoNome"] or "").strip() or destino.stem
        if destino.suffix and not nome.lower().endswith(destino.suffix.lower()):
            nome += destino.suffix
        return send_file(caminho, mimetype=mime, as_attachment=ext not in _INLINE, download_name=nome)
    except HTTPException:
        raise
    except PermissionError:
        abort(403, description="Sem permissão para acessar o arquivo.")
    except Exception as e:
        print(f"[EQUIPE] anexo {anexo_id}: {e}")
        abort(500)
