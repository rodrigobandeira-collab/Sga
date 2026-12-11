"""Modo demonstração do SGI (SGI_DEMO=1).

Serve para mostrar o sistema a terceiros sem expor paciente de verdade. É o
MESMO código do SGI rodando como outro serviço (ver deploy/sgi-demo/), com:

  * banco próprio (MYSQL_* apontando para um MariaDB isolado, só com dados
    fictícios — scripts/demo/criar_base_demo.py monta);
  * MV DESLIGADO: nenhuma conexão Oracle sai deste processo. O que a tela
    precisa do MV (busca de paciente, médico, procedimento, CID, salas, mapa
    cirúrgico, criar/cancelar aviso) é respondido aqui com dados fictícios
    (app/utils/demo_dados.py) e com a tabela demo_aviso do banco da demo;
  * nada sai para fora: e-mail (SMTP), portais de convênio (Playwright) e
    automações em segundo plano ficam bloqueados;
  * faixa "Modo demonstração" em todas as telas.

Fora da demo (SGI_DEMO ausente ou 0) nada aqui é instalado — `instalar` volta
na primeira linha.
"""
import os
import re
import unicodedata
from datetime import datetime, timedelta


def ativo() -> bool:
    return os.getenv("SGI_DEMO", "0").strip().lower() in ("1", "true", "sim", "on", "yes")


class ForaDaDemo(RuntimeError):
    """O que a demonstração não faz (MV, e-mail, portal de convênio)."""


_INSTALADO = False


# ---------------------------------------------------------------------------
# Bloqueios: o que nunca pode sair deste processo
# ---------------------------------------------------------------------------
def _recusa(oque):
    def _f(*a, **k):
        raise ForaDaDemo(f"Modo demonstração: {oque} desligado.")
    return _f


def bloquear():
    """Corta MV, e-mail e portais. Chamado o quanto antes (app/__init__.py)."""
    global _INSTALADO
    if not ativo() or _INSTALADO:
        return
    _INSTALADO = True

    # MV: todo caminho para o Oracle passa por oracledb.
    try:
        import oracledb
        for nome in ("connect", "create_pool", "SessionPool", "ConnectionPool", "init_oracle_client"):
            if hasattr(oracledb, nome):
                setattr(oracledb, nome, _recusa("o MV"))
    except Exception:
        pass
    try:
        import conexao_mv
        conexao_mv.get_mv_connection = _recusa("o MV")
        conexao_mv.fetch_all = _fetch_all_mv
        conexao_mv.ping = _recusa("o MV")
        conexao_mv.testar = lambda modo=None: (False, "Modo demonstração: MV desligado.")
        conexao_mv.init_client = lambda: None
    except Exception:
        pass

    # E-mail.
    import smtplib
    smtplib.SMTP = _recusa("o envio de e-mail")
    smtplib.SMTP_SSL = _recusa("o envio de e-mail")

    # Portais de convênio (Saúde Recife, Sassepe, MedSênior).
    try:
        import playwright.sync_api as _pw
        _pw.sync_playwright = _recusa("o acesso a portal de convênio")
    except Exception:
        pass

    # Automações dos portais nunca ligam, qualquer que seja o .env herdado.
    for var in ("SR_PORTAL_AUTOMACAO", "SR_PORTAL_PEDIR", "SASSEPE_AUTOMACAO", "SASSEPE_MOVER", "SASSEPE_GERAL",
                "MEDSENIOR_AUTOMACAO", "MEDSENIOR_MOVER", "SGC_TREINAMENTO"):
        os.environ[var] = "0"


# ---------------------------------------------------------------------------
# Busca sem acento, como o MV faz
# ---------------------------------------------------------------------------
def _norm(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode()
    return t.upper().strip()


def _so_digitos(t):
    return re.sub(r"\D", "", str(t or ""))


def _casa(nome, termo):
    alvo = " " + _norm(nome)
    return all((" " + p) in alvo or p in alvo for p in _norm(termo).split())


# ---------------------------------------------------------------------------
# MV de mentira: cadastros
# ---------------------------------------------------------------------------
def _pacientes():
    """Fictícios fixos + os cadastrados na própria demo (demo_paciente)."""
    from app.utils import demo_dados
    lista = list(demo_dados.PACIENTES)
    try:
        from app.utils.database import get_mysql_connection
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        try:
            cur.execute("SELECT * FROM demo_paciente ORDER BY PacienteID")
            for r in cur.fetchall():
                nasc = r.get("Nascimento")
                lista.append({
                    "PacienteID": str(r["PacienteID"]), "PacienteNome": r["Nome"],
                    "PacienteCPF": r.get("CPF") or "", "Nascimento": nasc,
                    "PacienteNascimento": nasc.strftime("%d/%m/%Y") if nasc else "",
                    "PacienteTelefone": r.get("Telefone") or "", "Sexo": r.get("Sexo") or "",
                    "Mae": r.get("Mae") or "", "Logradouro": r.get("Endereco") or "",
                    "Numero": "", "Bairro": r.get("Bairro") or "", "CEP": r.get("CEP") or "",
                    "Email": r.get("Email") or "",
                })
        finally:
            cur.close(); conn.close()
    except Exception:
        pass
    return lista


def _curto(p):
    return {k: p[k] for k in ("PacienteID", "PacienteNome", "PacienteCPF",
                              "PacienteNascimento", "PacienteTelefone")}


def buscar_paciente(termo, limite=10):
    termo = (termo or "").strip()
    if not termo:
        return []
    dig = _so_digitos(termo)
    so_num = bool(dig) and not any(c.isalpha() for c in termo)
    out = []
    for p in _pacientes():
        if so_num:
            if p["PacienteID"].lstrip("0") == dig.lstrip("0") or (len(dig) >= 4 and p["PacienteCPF"].startswith(dig)):
                out.append(p)
        elif _casa(p["PacienteNome"], termo):
            out.append(p)
    out.sort(key=lambda p: p["PacienteNome"])
    return [_curto(p) for p in out[:limite]]


def paciente_por_cpf(cpf):
    cpf = _so_digitos(cpf)
    return [_curto(p) for p in _pacientes() if p["PacienteCPF"] == cpf] if len(cpf) == 11 else []


def paciente_detalhe(cd_paciente):
    alvo = _so_digitos(cd_paciente).lstrip("0")
    for p in _pacientes():
        if p["PacienteID"].lstrip("0") == alvo:
            return {
                "PacienteID": int(p["PacienteID"]), "Nome": p["PacienteNome"], "CPF": p["PacienteCPF"],
                "Nascimento": p["PacienteNascimento"], "Sexo": p["Sexo"], "Mae": p["Mae"],
                "Cadastro": "01/01/2026", "Ativo": True, "Telefone": p["PacienteTelefone"],
                "TelefoneFixo": "", "Email": p["Email"],
                "Endereco": f'{p["Logradouro"]} {p["Numero"]}'.strip(),
                "Logradouro": p["Logradouro"], "Numero": p["Numero"],
                "Bairro": p["Bairro"], "CEP": p["CEP"],
            }
    return None


def buscar_medico(termo, limite=10):
    from app.utils import demo_dados
    termo = (termo or "").strip()
    if not termo:
        return []
    dig = _so_digitos(termo)
    out = [m for m in demo_dados.MEDICOS
           if (dig and dig == termo and dig in str(m["MedicoCod"])) or _casa(m["MedicoNome"], termo)]
    return [{"MedicoCod": m["MedicoCod"], "MedicoNome": m["MedicoNome"],
             "MedicoConselho": m["MedicoConselho"]} for m in out[:limite]]


def _procs(termo, area=None):
    from app.utils import demo_dados
    termo = (termo or "").strip()
    if not termo:
        return []
    return [p for p in demo_dados.PROCEDIMENTOS
            if (area is None or p["area"] == area) and (termo in p["id"] or _casa(p["nome"], termo))]


def buscar_procedimento(termo, limite=12, area=None):
    return [{"ProcedimentoID": p["id"], "ProcedimentoNome": p["nome"]}
            for p in _procs(termo, "geral" if area == "geral" else "oftalmo")[:limite]]


def buscar_procedimento_orcamento(termo, cd_convenio=None, limite=20, tipo=None, so_exames=False,
                                  so_com_valor=True):
    return [{"ProcedimentoID": p["id"], "ProcedimentoNome": p["nome"], "Valor": p["valor"]}
            for p in _procs(termo)[:limite]]


def buscar_cid(termo, limite=15):
    from app.utils import demo_dados
    termo = (termo or "").strip()
    if not termo:
        return []
    return [{"CidCodigo": c, "CidNome": n} for c, n in demo_dados.CIDS
            if _norm(termo) in _norm(c) or _casa(n, termo)][:limite]


def buscar_cirurgia(termo, limite=12):
    return [{"ProcedimentoID": p["cir"], "ProcedimentoNome": p["nome"], "CodigoFaturamento": p["id"]}
            for p in _procs(termo)[:limite]]


def cirurgia_por_profat(cd_pro_fat):
    from app.utils import demo_dados
    for p in demo_dados.PROCEDIMENTOS:
        if p["id"] == str(cd_pro_fat or "").strip():
            return p["cir"]
    return None


def salas_aviso():
    from app.utils import demo_dados
    return [{"SalaCodigo": s["COD"], "SalaDescricao": s["NOME"]} for s in demo_dados.SALAS]


# ---------------------------------------------------------------------------
# MV de mentira: aviso de cirurgia (tabela demo_aviso)
# ---------------------------------------------------------------------------
def _db():
    from app.utils.database import get_mysql_connection
    return get_mysql_connection()


def criar_aviso(dados):
    """Grava o "aviso" na demo_aviso e devolve um número, como o MV faria."""
    from app.utils import demo_dados
    d = dict(dados or {})
    sid = str(d.get("solicitacaoId") or d.get("SolicitacaoID") or "").strip()
    try:
        data = str(d.get("dataCirurgia") or "").strip()[:10]
        hora = str(d.get("horaInicio") or "").strip()[:5] or "07:00"
        inicio = datetime.strptime(f"{data} {hora}", "%Y-%m-%d %H:%M")
    except ValueError:
        return None, "Informe a data e a hora de início da cirurgia."
    sala_txt = str(d.get("salaCodigo") or "").split(" - ", 1)[0]
    if not _so_digitos(sala_txt):
        return None, "Selecione a sala de cirurgia."
    sala = int(_so_digitos(sala_txt))
    dur = str(d.get("duracao") or "").strip()
    try:
        minutos = (int(dur.split(":")[0]) * 60 + int(dur.split(":")[1])) if ":" in dur else int(dur or 60)
    except ValueError:
        minutos = 60
    conn = _db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""SELECT s.*, (SELECT MIN(ProcedimentoNome) FROM solicitacoes x
                                     WHERE x.SolicitacaoID = s.SolicitacaoID) Proc
                         FROM solicitacoes s WHERE s.SolicitacaoID = %s LIMIT 1""", (sid,))
        s = cur.fetchone() or {}
        med = next((m for m in demo_dados.MEDICOS if m["MedicoCod"] == s.get("MedicoCod")), None)
        cur.execute("""INSERT INTO demo_aviso (SolicitacaoID, CdPaciente, Paciente, Sala, Inicio,
                              Minutos, Situacao, CirurgiaoCod, Cirurgiao, CRM, Anestesista,
                              Procedimentos, CdConvenio, Convenio, Obs)
                       VALUES (%s,%s,%s,%s,%s,%s,'G',%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (sid or None, s.get("PacienteID"), s.get("PacienteNome") or d.get("paciente_nome"),
                     sala, inicio, minutos, s.get("MedicoCod"), s.get("MedicoNome"),
                     (med or {}).get("MedicoConselho") or s.get("MedicoCRM"),
                     demo_dados.ANESTESISTAS[sala % len(demo_dados.ANESTESISTAS)],
                     s.get("Proc"), s.get("ConvenioCod"), s.get("ConvenioNome"),
                     (d.get("observacao") or "")[:500] or None))
        cd = cur.lastrowid
        conn.commit()
    finally:
        cur.close(); conn.close()
    return {"cd_aviso": cd, "gravado": True, "resolvido": d,
            "aviso": f"Demonstração: aviso nº {cd} simulado (nada foi ao MV)."}, None


def cancelar_aviso(cd_aviso, cd_motivo=None, observacao=None):
    conn = _db()
    cur = conn.cursor()
    try:
        cur.execute("UPDATE demo_aviso SET Situacao = 'C' WHERE CdAviso = %s", (int(cd_aviso),))
        conn.commit()
        return (True, None) if cur.rowcount else (False, "Aviso não encontrado na demonstração.")
    finally:
        cur.close(); conn.close()


def _ok(*a, **k):
    return True, None


# ---------------------------------------------------------------------------
# MV de mentira: mapa cirúrgico. Troca o _fetch do módulo e responde cada SQL
# pelo que ele pede, para o resto do módulo (grade, alertas, horários livres)
# continuar igual.
# ---------------------------------------------------------------------------
def _avisos_demo(de=None, ate=None):
    conn = _db()
    cur = conn.cursor(dictionary=True)
    try:
        sql, args = "SELECT * FROM demo_aviso WHERE 1=1", []
        if de is not None:
            sql += " AND Inicio >= %s"; args.append(de)
        if ate is not None:
            sql += " AND Inicio < %s"; args.append(ate + timedelta(days=1))
        cur.execute(sql + " ORDER BY Inicio, Sala", args)
        return cur.fetchall()
    finally:
        cur.close(); conn.close()


def _como_data(v):
    if isinstance(v, datetime):
        return v.date()
    return v


def _linha_mapa(a, salas):
    from app.utils import demo_dados
    pac = next((p for p in demo_dados.PACIENTES if p["PacienteID"] == str(a.get("CdPaciente") or "")), None)
    sala = salas.get(a["Sala"], {})
    return {
        "COD": a["CdAviso"], "AVISO_INICIO": a["Inicio"], "AGENDA_INICIO": a["Inicio"],
        "AGENDA_FIM": a["Inicio"] + timedelta(minutes=int(a["Minutos"] or 60)),
        "MINUTOS": a["Minutos"], "SALA": a["Sala"], "SALA_NOME": sala.get("NOME", f"SALA {a['Sala']}"),
        "CENTRO": 1, "CENTRO_NOME": "CENTRO CIRURGICO DEMO", "SITUACAO": a["Situacao"],
        "NATUREZA": "L", "PRIORIDADE": "B", "PACIENTE": a["Paciente"],
        "CD_PACIENTE": int(a["CdPaciente"]) if str(a.get("CdPaciente") or "").isdigit() else None,
        "ATENDIMENTO": a.get("Atendimento"), "OBS": a.get("Obs"), "SN_UTI": "N",
        "SN_UTILIZA_SANGUE": "N", "SN_UTILIZA_CONGELACAO": "N", "SN_ROBOTICA": "N",
        "SN_AMBULATORIAL": "S", "SN_SUSPENSAO": "N", "CD_TIPO_INTERNACAO": None,
        "CIRURGIAO": a.get("Cirurgiao"), "CRM": a.get("CRM"),
        "NASCIMENTO": datetime.combine(pac["Nascimento"], datetime.min.time()) if pac else None,
        "ANESTESISTA": a.get("Anestesista"), "PROCEDIMENTOS": a.get("Procedimentos"),
        "CONVENIO": a.get("Convenio"), "TP_CONVENIO": "P" if a.get("CdConvenio") == 3 else "C",
        "CD_CONVENIO": a.get("CdConvenio"), "OBS_PROC": a.get("Obs"),
    }


def _valores(p, prefixo):
    return [v for k, v in sorted(p.items()) if re.fullmatch(prefixo + r"\d+", k)]


def _fetch_mapa(sql, params=None):
    from app.utils import demo_dados
    p = params or {}
    s = " ".join(sql.split())
    salas = {x["COD"]: x for x in demo_dados.SALAS}
    try:
        if "FROM DBAMV.CEN_CIR ORDER" in s:
            return [{"COD": 1, "NOME": "CENTRO CIRURGICO DEMO"}]
        if "FROM DBAMV.SAL_CIR s" in s and "AVISO_CIRURGIA" not in s:
            return [dict(x) for x in demo_dados.SALAS]
        if "HR_SAL_CIR" in s:
            base = datetime(2026, 1, 1)
            return [{"CD_SAL_CIR": sala, "TP_DIA_SEMANA": dia, "HR_INICIAL": base.replace(hour=7),
                     "HR_FINAL": base.replace(hour=19), "DT_VIGENCIA_INI": None}
                    for sala in salas for dia in range(2, 8)]
        if "INTERDICAO_SAL_CIR" in s or "DS_ESPECIALID" in s:
            return []
        if "AVISO_INICIO" in s:
            sits = set(_valores(p, "s"))
            if "TP_SITUACAO = 'P'" in s:
                sits.add("P")
            sala_f = set(int(x) for x in _valores(p, "sala"))
            pres_f = set(int(x) for x in _valores(p, "pres"))
            out = []
            for a in _avisos_demo(_como_data(p.get("de")), _como_data(p.get("ate"))):
                if sits and a["Situacao"] not in sits:
                    continue
                if sala_f and a["Sala"] not in sala_f:
                    continue
                if pres_f and a.get("CirurgiaoCod") not in pres_f:
                    continue
                out.append(_linha_mapa(a, salas))
            return out
        if "COUNT(*) QT" in s and "PRESTADOR_AVISO" in s:
            cont = {}
            for a in _avisos_demo(_como_data(p.get("de")), _como_data(p.get("ate"))):
                if a.get("CirurgiaoCod"):
                    c = cont.setdefault(a["CirurgiaoCod"], {"COD": a["CirurgiaoCod"], "NOME": a["Cirurgiao"], "QT": 0})
                    c["QT"] += 1
            return sorted(cont.values(), key=lambda x: x["NOME"] or "")
        if "a.CD_ATENDIMENTO ATENDIMENTO, a.TP_SITUACAO SITUACAO" in s:
            cods = {int(v) for k, v in p.items() if re.fullmatch(r"a\d+", k)}
            return [{"COD": a["CdAviso"], "INICIO": a["Inicio"], "ATENDIMENTO": a.get("Atendimento"),
                     "SITUACAO": a["Situacao"], "SN_SUSPENSAO": "N",
                     "SALA_NOME": salas.get(a["Sala"], {}).get("NOME", "")}
                    for a in _avisos_demo() if a["CdAviso"] in cods]
        if "CD_PACIENTE = :pac" in s:
            alvo, exc = str(p.get("pac")), int(p.get("exc") or 0)
            return [{"COD": a["CdAviso"], "INICIO": a["Inicio"], "SITUACAO": a["Situacao"],
                     "SALA_NOME": salas.get(a["Sala"], {}).get("NOME", ""),
                     "PROCEDIMENTOS": a.get("Procedimentos")}
                    for a in reversed(_avisos_demo())
                    if str(a.get("CdPaciente")) == alvo and a["CdAviso"] != exc][: int(p.get("lim") or 8)]
        if "a.NM_PACIENTE PACIENTE, a.CD_PACIENTE" in s:
            out = []
            for a in _avisos_demo():
                if "cod" in p and not (str(a.get("CdPaciente")) == str(p["cod"]) or a["CdAviso"] == p["cod"]):
                    continue
                if "nome" in p and p["nome"].strip("%") not in _norm(a.get("Paciente")):
                    continue
                out.append({"COD": a["CdAviso"], "INICIO": a["Inicio"], "PACIENTE": a["Paciente"],
                            "CD_PACIENTE": a.get("CdPaciente"), "SITUACAO": a["Situacao"],
                            "SALA_NOME": salas.get(a["Sala"], {}).get("NOME", ""),
                            "CIRURGIAO": a.get("Cirurgiao")})
            return out[:20]
    except Exception as e:
        print(f"[DEMO] mapa: {e}")
    return []


def _fetch_all_mv(sql, params=None):
    """conexao_mv.fetch_all na demo: responde o que a demo simula, recusa o resto."""
    s = " ".join(sql.split())
    # Conferência de aviso vivo antes de agendar (routes/cirurgia._aviso_vivo).
    m = re.search(r"CD_AVISO_CIRURGIA IN \(([\d, ]+)\) AND a\.TP_SITUACAO <> 'C'", s)
    if m and "g.DT_INICIO_AGE_CIR" in s:
        cods = {int(x) for x in m.group(1).split(",") if x.strip()}
        return [{"CD_AVISO_CIRURGIA": a["CdAviso"], "TP_SITUACAO": a["Situacao"],
                 "DT_INICIO_AGE_CIR": a["Inicio"]}
                for a in _avisos_demo() if a["CdAviso"] in cods and a["Situacao"] != "C"]
    # Situação dos avisos da guia para a trava de Cirurgia Agendada (utils/fluxo.trava_manual).
    m = re.search(r"SELECT CD_AVISO_CIRURGIA, TP_SITUACAO FROM DBAMV\.AVISO_CIRURGIA "
                  r"WHERE CD_AVISO_CIRURGIA IN \(([\d, ]+)\)$", s)
    if m:
        cods = {int(x) for x in m.group(1).split(",") if x.strip()}
        return [{"CD_AVISO_CIRURGIA": a["CdAviso"], "TP_SITUACAO": a["Situacao"]}
                for a in _avisos_demo() if a["CdAviso"] in cods]
    # Leitura do MV que a demo não simula: volta vazia, e a tela aparece sem
    # aquele bloco (em vez de dar erro). Gravação continua recusada, pois
    # get_mv_connection levanta.
    return []


def _fetch_vazio(sql, params=None):
    return []


# ---------------------------------------------------------------------------
# Instalação
# ---------------------------------------------------------------------------
def instalar(app):
    """Troca as leituras do MV pelos fictícios e publica `modo_demo` às telas.

    Tem de rodar ANTES dos blueprints serem importados: quem faz
    `from app.utils.mv_lookups import buscar_paciente` guarda a função que
    existia naquela hora."""
    if not ativo():
        return
    bloquear()

    # Cookie próprio: no mesmo IP, o navegador mandaria à demo o cookie de
    # sessão do SGI de produção (cookie não separa porta).
    app.config["SESSION_COOKIE_NAME"] = "sgi_demo_sessao"
    # Idem o "manter conectado": publicada em agendamento.maxdayhospital.com/demo,
    # o remember_token da demo sobrescreveria o da produção no mesmo domínio.
    app.config["REMEMBER_COOKIE_NAME"] = "sgi_demo_lembrar"

    from app.utils import mv_lookups, mv_aviso_cirurgia, mv_cirurgia_mapa, mv_modo, mv_auth
    mv_lookups.buscar_paciente = buscar_paciente
    mv_lookups.paciente_por_cpf = paciente_por_cpf
    mv_lookups.paciente_detalhe = paciente_detalhe
    mv_lookups.buscar_medico = buscar_medico
    mv_lookups.buscar_procedimento = buscar_procedimento
    mv_lookups.buscar_procedimento_orcamento = buscar_procedimento_orcamento
    mv_lookups.cidade_por_ibge = lambda ibge: None

    mv_aviso_cirurgia.salas = salas_aviso
    mv_aviso_cirurgia.buscar_cid = buscar_cid
    mv_aviso_cirurgia.buscar_cirurgia = buscar_cirurgia
    mv_aviso_cirurgia.cirurgia_por_profat = cirurgia_por_profat
    mv_aviso_cirurgia.paciente_existe = lambda cd: True
    mv_aviso_cirurgia.gravacao_habilitada = lambda: True
    mv_aviso_cirurgia.criar_aviso = criar_aviso
    mv_aviso_cirurgia.cancelar_aviso = cancelar_aviso
    mv_aviso_cirurgia.alterar_convenio = _ok

    mv_cirurgia_mapa._fetch = _fetch_mapa

    # Planos e subplanos fictícios (no MV real quase nenhum plano tem subplano):
    # APARTAMENTO tem dois subplanos, ENFERMARIA nenhum — dá para ver os dois casos.
    from app.utils import mv_agendar_paciente
    mv_agendar_paciente.planos = lambda cd: [{"cd_con_pla": 1, "nome": "APARTAMENTO"},
                                             {"cd_con_pla": 2, "nome": "ENFERMARIA"}]
    mv_agendar_paciente.subplanos = lambda cd, pla: ([{"cd_sub_plano": "1", "nome": "BÁSICO"},
                                                      {"cd_sub_plano": "2", "nome": "ESPECIAL"}]
                                                     if int(pla) == 1 else [])

    # Treinamento e gravação no MV: não existem na demo.
    mv_modo.permitido = lambda: False
    mv_modo.ativo = lambda: False
    mv_modo.escrita_liberada = lambda variavel, padrao="0": False

    # Login só com usuário local da demo.
    mv_auth.autenticar = lambda usuario, senha: (None, "nao_encontrado")

    # Os outros módulos que leem o MV pelo próprio _fetch devolvem vazio em
    # silêncio, em vez de logar "MV indisponível" a cada tela.
    import importlib
    for nome in ("mv_centro_cirurgico", "mv_mapa_procedimentos", "mv_mapa_relatorios",
                 "mv_central", "mv_cobertura", "mv_status_cirurgia", "mv_opme", "mv_documentos"):
        try:
            mod = importlib.import_module(f"app.utils.{nome}")
            if hasattr(mod, "_fetch"):
                mod._fetch = _fetch_vazio
        except Exception as e:
            print(f"[DEMO] {nome}: {e}")

    @app.context_processor
    def _injetar_demo():
        from app.utils import demo_dados
        return {"modo_demo": True, "demo_senha": demo_dados.SENHA_DEMO,
                "demo_usuarios": [{"login": u[0], "perfil": u[3]} for u in demo_dados.USUARIOS]}

    print("OK: MODO DEMONSTRAÇÃO — MV, e-mail e portais desligados; dados fictícios")
