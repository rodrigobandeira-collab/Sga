"""Mapa de procedimentos (relatório imprimível do mapa cirúrgico), lido do MV.

SOMENTE LEITURA. É o "Mapa de procedimentos" que a recepção imprimia em outro
sistema, montado direto do aviso de cirurgia do MV e com filtro por sala,
cirurgião, convênio, especialidade, anestesista, regime e situação.

A base é `mv_cirurgia_mapa.avisos` — horário e sala da AGENDA (AGE_CIR), que é
o que a transferência do MV muda. Aqui só se acrescenta o que o mapa não usa:

  CIRURGIA_AVISO + CIRURGIA   procedimentos com código (CD_PRO_FAT, o TUSS) e
                              lateralidade (D/E/B/N). O MV repete a mesma linha
                              do procedimento várias vezes no aviso — sai uma só.
  TIP_ANEST_AVISO_CIRURGIA    tipos de anestesia (pode haver mais de um).
  AVISO_EQUIPAMENTOS          equipamentos reservados (torre de vídeo, USG…).
  TIP_ACOM                    acomodação (hospital-dia enfermaria/apartamento).

Do SGA vêm a etapa da solicitação ligada ao aviso e a pré-internação do mapa
(anestesista, fornecedor de OPME, quarto e observações).
"""
import re
import unicodedata
from datetime import timedelta

from app.utils import mv_cirurgia_mapa as mapa

LADOS = {"D": "Direito", "E": "Esquerdo", "B": "Bilateral"}
REGIMES = {"amb": "Ambulatorial", "hd": "Hospital-dia / internação"}
AGRUPAMENTOS = {"sala": "Sala", "cirurgiao": "Cirurgião", "especialidade": "Especialidade",
                "convenio": "Convênio", "horario": "Horário"}
# Uma página por grupo, para entregar a cada médico (ou a cada especialidade) a sua.
PAGINAS = {"cirurgiao": "Médico", "especialidade": "Especialidade"}
MAX_DIAS = 31

# Recursos do bloco, na ordem das colunas do mapa impresso antigo
# (Vídeo, CTI, HT, Congelação, Microscópio) mais o que o SGA sabe (OPME).
RECURSOS = {
    "video": ("Vídeo", "fa-video"),
    "uti": ("UTI/CTI", "fa-bed-pulse"),
    "sangue": ("Hemotransfusão", "fa-droplet"),
    "congelacao": ("Congelação", "fa-snowflake"),
    "microscopio": ("Microscópio", "fa-microscope"),
    "robotica": ("Robótica", "fa-robot"),
    "opme": ("OPME", "fa-screwdriver-wrench"),
}


def _sem_acento(txt):
    txt = unicodedata.normalize("NFKD", txt or "")
    return txt.encode("ascii", "ignore").decode().strip().upper()


def _lotes(cods, n=500):
    cods = sorted({int(c) for c in cods if c})
    for i in range(0, len(cods), n):
        yield cods[i:i + n]


def _binds(parte):
    b = {f"a{j}": c for j, c in enumerate(parte)}
    return b, ", ".join(":" + k for k in b)


def _detalhes_mv(cods):
    """{cd_aviso: {...}} com procedimentos, observações, anestesia, equipamentos,
    acomodação e telefone."""
    out = {int(c): {"procs": [], "obs": [], "anestesia": [], "equip": [], "acomodacao": "", "telefone": "",
                    "esp": ""}
           for c in cods}
    for parte in _lotes(cods):
        b, ph = _binds(parte)
        for r in mapa._fetch(f"""
                SELECT ca.CD_AVISO_CIRURGIA COD, cir.CD_PRO_FAT TUSS, cir.DS_CIRURGIA DS,
                       ca.DS_LATERALIDADE LADO, ca.SN_PRINCIPAL PRINC, ca.DS_OBSERVACAO OBS
                  FROM DBAMV.CIRURGIA_AVISO ca
                  JOIN DBAMV.CIRURGIA cir ON cir.CD_CIRURGIA = ca.CD_CIRURGIA
                 WHERE ca.CD_AVISO_CIRURGIA IN ({ph})
                 ORDER BY ca.CD_AVISO_CIRURGIA, CASE WHEN ca.SN_PRINCIPAL = 'S' THEN 0 ELSE 1 END,
                          ca.CD_CIRURGIA_AVISO""", b):
            # A observação do mapa (a mesma do relatório do MV) mora no
            # procedimento do aviso, não no aviso; repete-se em cada linha.
            obs = limpar_obs(r["OBS"])
            if obs and obs not in out[int(r["COD"])]["obs"]:
                out[int(r["COD"])]["obs"].append(obs)
            procs = out[int(r["COD"])]["procs"]
            p = {"tuss": (r["TUSS"] or "").strip(), "nome": (r["DS"] or "").strip(),
                 "lado": LADOS.get(r["LADO"] or "", ""), "principal": r["PRINC"] == "S"}
            if not any(x["tuss"] == p["tuss"] and x["nome"] == p["nome"] and x["lado"] == p["lado"]
                       for x in procs):
                procs.append(p)
        for r in mapa._fetch(f"""
                SELECT t.CD_AVISO_CIRURGIA COD, x.DS_TIP_ANEST DS
                  FROM DBAMV.TIP_ANEST_AVISO_CIRURGIA t
                  JOIN DBAMV.TIP_ANEST x ON x.CD_TIP_ANEST = t.CD_TIP_ANEST
                 WHERE t.CD_AVISO_CIRURGIA IN ({ph})
                 ORDER BY x.DS_TIP_ANEST""", b):
            ds = re.sub(r"\s+", " ", (r["DS"] or "")).strip()
            if ds and ds not in out[int(r["COD"])]["anestesia"]:
                out[int(r["COD"])]["anestesia"].append(ds)
        for r in mapa._fetch(f"""
                SELECT DISTINCT e.CD_AVISO_CIRURGIA COD, x.DS_APARELHO_EQUIPAMENTO DS
                  FROM DBAMV.AVISO_EQUIPAMENTOS e
                  JOIN DBAMV.APARELHOS_EQUIPTO x ON x.CD_APARELHO_EQUIPAMENTO = e.CD_APARELHO_EQUIPAMENTO
                 WHERE e.CD_AVISO_CIRURGIA IN ({ph})
                 ORDER BY 2""", b):
            # "MONITOR CARDIACO / ECG POR USO" → "Monitor cardiaco / ecg": o
            # "por uso/por hora" é coisa da cobrança, não de quem monta a sala.
            ds = re.sub(r"\s+POR\s+(USO|HORA)\s*$", "", (r["DS"] or "").strip(), flags=re.I)
            if ds:
                out[int(r["COD"])]["equip"].append(ds.capitalize())
        # Especialidade do CIRURGIÃO (a principal), como o filtro do mapa.
        for r in mapa._fetch(f"""
                SELECT pa.CD_AVISO_CIRURGIA COD, MIN(es.DS_ESPECIALID) ESP
                  FROM DBAMV.PRESTADOR_AVISO pa
                  JOIN DBAMV.ESP_MED em ON em.CD_PRESTADOR = pa.CD_PRESTADOR AND em.SN_ESPECIAL_PRINCIPAL = 'S'
                  JOIN DBAMV.ESPECIALID es ON es.CD_ESPECIALID = em.CD_ESPECIALID
                 WHERE pa.CD_ATI_MED = '01' AND pa.CD_AVISO_CIRURGIA IN ({ph})
                 GROUP BY pa.CD_AVISO_CIRURGIA""", b):
            out[int(r["COD"])]["esp"] = (r["ESP"] or "").strip()
        for r in mapa._fetch(f"""
                SELECT a.CD_AVISO_CIRURGIA COD, t.DS_TIP_ACOM ACOM,
                       TRIM(a.NR_DDD_TELEFONE_CONTATO || ' ' || a.NR_TELEFONE_CONTATO) FONE
                  FROM DBAMV.AVISO_CIRURGIA a
                  LEFT JOIN DBAMV.TIP_ACOM t ON t.CD_TIP_ACOM = a.CD_TIPO_ACOMODACAO
                 WHERE a.CD_AVISO_CIRURGIA IN ({ph})""", b):
            d = out[int(r["COD"])]
            d["acomodacao"] = (r["ACOM"] or "").strip().capitalize()
            d["telefone"] = (r["FONE"] or "").strip()
    return out


def limpar_obs(txt):
    """Observação do procedimento (CIRURGIA_AVISO.DS_OBSERVACAO) sem o rótulo
    "Observações:" que a tela do MV grava na frente. Também tira os carimbos
    automáticos ("SoulMV: REALIZADA UMA ALTERAÇÃO…", "Motivo: A PEDIDO DO
    CIRURGIAO") — fica só o que alguém escreveu."""
    saida = []
    for linha in re.split(r"[\r\n]+", txt or ""):
        linha = linha.strip()
        if not linha or linha.upper().startswith(("SOULMV:", "MOTIVO:")):
            continue
        # Carimbo do aviso criado pelo SGA sem observação: não diz nada a quem lê.
        if re.match(r"(OBSERVA[ÇC][ÕO]ES\s*:\s*)?AVISO GERADO PELO SGC\b", linha, flags=re.I):
            continue
        m = re.match(r"(INDICA[ÇC][ÃA]O CL[ÍI]NICA|OBSERVA[ÇC][ÕO]ES)\s*:\s*(.*)$", linha, flags=re.I)
        if m:
            linha = m.group(2).strip()
            if not re.search(r"[0-9A-Za-zÀ-ú]", linha):
                continue
            if m.group(1).upper().startswith("INDICA"):
                linha = "Indicação: " + linha
        if linha not in saida:
            saida.append(linha)
    # Uma linha por linha, como o MV imprime.
    return "\n".join(saida)


def _pre_internacao(cods):
    """Pré-internação do mapa (SGA): {cd_aviso: {...}}. Falha = nada."""
    if not cods:
        return {}
    try:
        from app.utils.database import get_mysql_connection
        c = get_mysql_connection(); cur = c.cursor(dictionary=True)
        try:
            cur.execute("SHOW TABLES LIKE 'mapa_pre_internacao'")
            if not cur.fetchone():
                return {}
            lista = sorted({int(x) for x in cods})
            cur.execute(f"""SELECT CdAviso, Anestesista, FornecedorOpme, Quarto, TipoLeito, Observacoes
                              FROM mapa_pre_internacao
                             WHERE CdAviso IN ({','.join(['%s'] * len(lista))})""", lista)
            return {int(r["CdAviso"]): r for r in cur.fetchall()}
        finally:
            cur.close(); c.close()
    except Exception as e:
        print(f"[MAPA_PROC] pré-internação: {e}")
        return {}


def _observacoes_sga(sids):
    """Observação da guia no SGA: {SolicitacaoID: texto}. Falha = nada."""
    if not any(sids):
        return {}
    try:
        from app.utils.database import get_mysql_connection
        from app.routes.cirurgia import observacoes_sga
        c = get_mysql_connection(); cur = c.cursor(dictionary=True)
        try:
            return observacoes_sga(cur, sids)
        finally:
            cur.close(); c.close()
    except Exception as e:
        print(f"[MAPA_PROC] observações do SGA: {e}")
        return {}


def _so_lateralidade(linha):
    try:
        from app.routes.cirurgia import _so_lateralidade as f
        return f(linha)
    except Exception:
        return False


def _fases(linhas):
    try:
        from app.routes.central import fases_sgc
        return fases_sgc(linhas)
    except Exception as e:
        print(f"[MAPA_PROC] etapas do SGA: {e}")
        return {}


def _sobreposicoes(linhas):
    """Marca cirurgias da mesma sala, no mesmo dia, com horários que se cruzam.
    Canceladas, suspensas e sem hora não contam."""
    por_sala = {}
    for r in linhas:
        if r["SITUACAO"] in ("C", "S") or r["SEM_HORA"]:
            continue
        por_sala.setdefault((r["DIA"], r.get("SALA")), []).append(r)
    for grupo in por_sala.values():
        grupo.sort(key=lambda r: r["INICIO"])
        for i, a in enumerate(grupo):
            fim_a = a["INICIO"] + timedelta(minutes=a["MINUTOS"])
            for b in grupo[i + 1:]:
                if b["INICIO"] >= fim_a:
                    break
                a["SOBREPOE"] = b["SOBREPOE"] = True


def gerar(de, ate, centro=None, sala=None, prestador=None, convenio=None, especialidade=None,
          anestesista=None, regime=None, situacoes=None, agrupar="sala", busca="", ocultas=(),
          so_medico=None, pagina=None):
    """Linhas do mapa já enriquecidas, os grupos para a tela/PDF, o resumo e as
    opções dos filtros (calculadas sobre o recorte antes dos filtros que saem
    da própria lista — convênio e anestesista).

    so_medico: None para a equipe; {"cod", "nome"} (ou uma lista deles, para a
    secretária de vários médicos) prende o relatório aos cirurgiões do vínculo
    (modo médico) — sem código nem nome, sai vazio.

    sala, prestador, convenio, especialidade e anestesista aceitam um valor
    ou uma lista (várias salas, vários médicos…). Com um só, o filtro vai para
    o SQL do mapa, como antes; com vários, sai tudo e filtra-se aqui."""
    sits = tuple(situacoes or mapa.SITUACOES_PADRAO)
    salas, prests, convs, esps, anests = (_lista(x) for x in (sala, prestador, convenio,
                                                              especialidade, anestesista))
    linhas = mapa.avisos(de, ate, centro=centro, situacoes=sits,
                         sala=salas[0] if len(salas) == 1 else None,
                         prestador=prests[0] if len(prests) == 1 else None,
                         especialidade=esps[0] if len(esps) == 1 else None)
    linhas = [r for r in linhas if r.get("SALA") is None or int(r["SALA"]) not in ocultas]
    if len(salas) > 1:
        linhas = [r for r in linhas if r.get("SALA") is not None and str(int(r["SALA"])) in salas]
    if len(prests) > 1 or len(esps) > 1:
        cods = _avisos_dos_cirurgioes(linhas, prests if len(prests) > 1 else (),
                                      esps if len(esps) > 1 else ())
        linhas = [r for r in linhas if r["COD"] in cods]
    if so_medico is not None:
        # Um dict (médico) ou uma lista deles (secretária com vários médicos).
        alvos = [so_medico] if isinstance(so_medico, dict) else list(so_medico)
        cods = [str(a.get("cod")) for a in alvos if a.get("cod") and str(a.get("cod")).isdigit()]
        nomes = {_sem_acento(a.get("nome")) for a in alvos
                 if not (a.get("cod") and str(a.get("cod")).isdigit()) and a.get("nome")}
        dos_cods = _avisos_dos_cirurgioes(linhas, cods) if cods else set()
        linhas = [r for r in linhas
                  if r["COD"] in dos_cods or (nomes and _sem_acento(r.get("CIRURGIAO")) in nomes)]

    # Opções que saem das próprias linhas, antes de filtrar por elas.
    convenios = sorted({(str(r["CD_CONVENIO"]), r["CONVENIO"]) for r in linhas
                        if r.get("CD_CONVENIO") is not None and r.get("CONVENIO")}, key=lambda x: x[1])
    pre = _pre_internacao([r["COD"] for r in linhas])
    for r in linhas:
        p = pre.get(int(r["COD"])) or {}
        r["ANESTESISTA_TXT"] = (r.get("ANESTESISTA") or p.get("Anestesista") or "").strip()
    anestesistas = sorted({r["ANESTESISTA_TXT"] for r in linhas if r["ANESTESISTA_TXT"]})

    if convs:
        linhas = [r for r in linhas if str(r.get("CD_CONVENIO")) in convs]
    if anests:
        # "-" é "sem anestesista" e pode vir junto com nomes.
        linhas = [r for r in linhas if (r["ANESTESISTA_TXT"] or "-") in anests]
    if regime == "amb":
        linhas = [r for r in linhas if r.get("SN_AMBULATORIAL") == "S"]
    elif regime == "hd":
        linhas = [r for r in linhas if r.get("SN_AMBULATORIAL") != "S"]

    det = _detalhes_mv([r["COD"] for r in linhas])
    fases = _fases(linhas)
    obs_sga = _observacoes_sga([f.get("sid") for f in fases.values()])
    for r in linhas:
        d = det.get(int(r["COD"]), {})
        p = pre.get(int(r["COD"])) or {}
        f = fases.get(r["COD"]) or {}
        r["PROCS"] = d.get("procs") or [{"tuss": "", "nome": r.get("PROCEDIMENTOS") or "", "lado": "",
                                          "principal": True}]
        r["ANESTESIA"] = " + ".join(d.get("anestesia") or [])
        r["EQUIPAMENTOS"] = d.get("equip") or []
        r["TELEFONE"] = d.get("telefone") or ""
        r["ESPECIALIDADE"] = (d.get("esp") or "").capitalize()
        acom = d.get("acomodacao") or ""
        r["REGIME"] = "Ambulatorial" if r.get("SN_AMBULATORIAL") == "S" else "Hospital-dia / internação"
        r["ACOMODACAO"] = " · ".join(x for x in (acom, p.get("Quarto") and f"Quarto {p['Quarto']}",
                                                p.get("TipoLeito")) if x)
        r["FASE"] = f.get("status") or ""
        r["FASE_COR"] = f.get("cor") or ""
        r["SOLICITACAO"] = f.get("sid")
        eq = " ".join(_sem_acento(e) for e in r["EQUIPAMENTOS"])
        rec = []
        if "VIDEO" in eq:
            rec.append("video")
        if r.get("SN_UTI") == "S":
            rec.append("uti")
        if r.get("SN_UTILIZA_SANGUE") == "S":
            rec.append("sangue")
        if r.get("SN_UTILIZA_CONGELACAO") == "S":
            rec.append("congelacao")
        if "MICROSC" in eq:
            rec.append("microscopio")
        if r.get("SN_ROBOTICA") == "S":
            rec.append("robotica")
        if f.get("opme") or p.get("FornecedorOpme"):
            rec.append("opme")
        r["RECURSOS"] = rec
        r["OPME_FORNECEDOR"] = (p.get("FornecedorOpme") or "").strip()
        # MV, pré-internação e a observação da guia no SGA — sem repetir a do
        # SGA quando ela já foi para o aviso.
        obs = [x for x in (*(d.get("obs") or []), (p.get("Observacoes") or "").strip()) if x]
        # Linha que só diz o olho ("Olho esquerdo") sai quando o procedimento
        # já traz o lado: é a observação do PEP que o formulário do SGA punha no
        # aviso, e em 6 avisos da semana dizia o olho ERRADO ao lado de "FACO OD"
        # (a lateralidade fora corrigida na guia). O lado do procedimento é o
        # que vale e já sai na coluna Procedimento(s).
        if any((p_.get("lado") or "").strip() for p_ in r["PROCS"]):
            obs = ["\n".join(l for l in o.split("\n") if not _so_lateralidade(l)) for o in obs]
            obs = [o for o in obs if o.strip()]
        for x in (obs_sga.get(str(f.get("sid") or "")) or "").split("\n"):
            x = x.strip()
            if x and not any(x.upper() in o.upper() for o in obs):
                obs.append(x)
        r["OBS_TXT"] = "\n".join(obs)
        r["SOBREPOE"] = False
        r["BUSCA"] = _sem_acento(" ".join(str(x or "") for x in (
            r["PACIENTE"], r["CD_PACIENTE"], r["COD"], r.get("CIRURGIAO"), r.get("CONVENIO"),
            " ".join(p_["nome"] for p_ in r["PROCS"]))))
    _sobreposicoes(linhas)

    termo = _sem_acento(busca)
    if termo:
        linhas = [r for r in linhas if termo in r["BUSCA"]]

    return {"linhas": linhas, "dias": _agrupar(linhas, agrupar), "resumo": _resumo(linhas),
            "paginas": _paginas(linhas, pagina, agrupar) if pagina in PAGINAS else [],
            "convenios": convenios, "anestesistas": anestesistas}


def _lista(v):
    """Valor do filtro → lista de textos ("" e None viram lista vazia)."""
    if v is None or v == "":
        return []
    return [str(x) for x in (v if isinstance(v, (list, tuple, set)) else [v]) if str(x)]


def _avisos_dos_cirurgioes(linhas, prestadores=(), especialidades=()):
    """Avisos (dentre as linhas) cujo cirurgião é um dos `prestadores` e/ou tem
    como especialidade principal uma das `especialidades` (códigos do MV)."""
    prests = [int(x) for x in prestadores if str(x).isdigit()]
    esps = [int(x) for x in especialidades if str(x).isdigit()]
    if not prests and not esps:
        return {r["COD"] for r in linhas}
    cods = set()
    for parte in _lotes([r["COD"] for r in linhas]):
        b, ph = _binds(parte)
        onde = [f"pa.CD_AVISO_CIRURGIA IN ({ph})", "pa.CD_ATI_MED = '01'"]
        if prests:
            b.update({f"p{i}": v for i, v in enumerate(prests)})
            onde.append(f"pa.CD_PRESTADOR IN ({', '.join(f':p{i}' for i in range(len(prests)))})")
        if esps:
            b.update({f"e{i}": v for i, v in enumerate(esps)})
            onde.append(f"""EXISTS (SELECT 1 FROM DBAMV.ESP_MED em
                                     WHERE em.CD_PRESTADOR = pa.CD_PRESTADOR
                                       AND em.SN_ESPECIAL_PRINCIPAL = 'S'
                                       AND em.CD_ESPECIALID IN ({', '.join(f':e{i}' for i in range(len(esps)))}))""")
        for r in mapa._fetch(f"""SELECT DISTINCT pa.CD_AVISO_CIRURGIA COD FROM DBAMV.PRESTADOR_AVISO pa
                                  WHERE {' AND '.join(onde)}""", b):
            cods.add(r["COD"])
    return cods


def _chave(r, agrupar):
    if agrupar == "cirurgiao":
        return r.get("CIRURGIAO") or "Sem cirurgião no aviso"
    if agrupar == "especialidade":
        return r.get("ESPECIALIDADE") or "Sem especialidade"
    if agrupar == "convenio":
        return r.get("CONVENIO") or "Sem convênio no aviso"
    if agrupar == "horario":
        return ""
    centro = (r.get("CENTRO_NOME") or "").strip()
    return f"{centro} / {r.get('SALA_NOME') or 'Sem sala'}" if centro else (r.get("SALA_NOME") or "Sem sala")


def _paginas(linhas, pagina, agrupar):
    """[{titulo, dias, resumo}] — uma por médico (ou especialidade), em ordem
    alfabética, cada uma com seus dias e grupos como o mapa normal. Dentro da
    página do médico, agrupar por médico de novo não diz nada: vira sala."""
    interno = "sala" if agrupar == pagina else agrupar
    por = {}
    for r in linhas:
        por.setdefault(_chave(r, pagina), []).append(r)
    return [{"titulo": t, "dias": _agrupar(ls, interno), "resumo": _resumo(ls)}
            for t, ls in sorted(por.items(), key=lambda x: _sem_acento(x[0]))]


def _agrupar(linhas, agrupar):
    """[{dia, grupos: [{titulo, linhas, qt, minutos, ini, fim}]}]: um bloco por
    dia, e dentro dele um grupo por sala (ou cirurgião/convênio), cada um em
    ordem de horário — o mapa antigo saía fora de ordem dentro da sala."""
    dias = {}
    for r in sorted(linhas, key=lambda r: (r["DIA"], _chave(r, agrupar), r["SEM_HORA"], r["INICIO"])):
        dias.setdefault(r["DIA"], {}).setdefault(_chave(r, agrupar), []).append(r)
    out = []
    for dia in sorted(dias):
        grupos = []
        for titulo, ls in dias[dia].items():
            vivas = [x for x in ls if x["SITUACAO"] not in ("C", "S")]
            com_hora = [x for x in vivas if not x["SEM_HORA"]]
            grupos.append({
                "titulo": titulo, "linhas": ls, "qt": len(vivas),
                "minutos": sum(x["MINUTOS"] for x in vivas),
                "duracao": mapa.duracao(sum(x["MINUTOS"] for x in vivas)) if vivas else "—",
                "ini": min(x["HORA"] for x in com_hora) if com_hora else "",
                "fim": max(x["FIM"] for x in com_hora) if com_hora else "",
                "sobrepoe": sum(1 for x in ls if x["SOBREPOE"]),
            })
        out.append({"dia": dia, "grupos": grupos,
                    "qt": sum(g["qt"] for g in grupos)})
    return out


def _resumo(linhas):
    vivas = [r for r in linhas if r["SITUACAO"] not in ("C", "S")]
    amb = sum(1 for r in vivas if r.get("SN_AMBULATORIAL") == "S")
    minutos = sum(r["MINUTOS"] for r in vivas)
    return {
        "total": len(vivas),
        "fora": len(linhas) - len(vivas),
        "salas": len({r.get("SALA") for r in vivas}),
        "cirurgioes": len({r.get("CIRURGIAO") for r in vivas if r.get("CIRURGIAO")}),
        "horas": mapa.duracao(minutos) if minutos else "0 min",
        "amb": amb, "hd": len(vivas) - amb,
        "sem_anestesista": sum(1 for r in vivas if not r["ANESTESISTA_TXT"] and r.get("SN_AMBULATORIAL") != "S"),
        "sobrepoe": sum(1 for r in vivas if r["SOBREPOE"]),
        "sem_etapa": sum(1 for r in vivas if not r["FASE"]),
    }


def procedimentos_txt(r, sep="\n"):
    """Procedimentos em texto corrido para Excel/PDF: 'TUSS - NOME (Lado)'."""
    return sep.join(
        (f"{p['tuss']} - " if p["tuss"] else "") + p["nome"] + (f" ({p['lado']})" if p["lado"] else "")
        for p in r["PROCS"])


def recursos_txt(r):
    return ", ".join(RECURSOS[k][0] for k in r["RECURSOS"])
