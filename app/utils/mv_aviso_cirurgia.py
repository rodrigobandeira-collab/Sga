"""Aviso de cirurgia + agendamento no MV (Oracle DBAMV) — ESCRITA em produção.

DESLIGADO por padrão. Cria aviso de cirurgia real no centro cirúrgico do hospital,
então só grava com SGC_AVISO_CIRURGIA_MV=1 no .env, depois de um teste combinado.
Enquanto desligado, `criar_aviso` valida tudo e devolve o que gravaria, mas NÃO
grava — a tela de agendamento funciona ponta a ponta sem tocar na produção.

Usa as funções que a própria tela de Aviso de Cirurgia do MV usa (pacote
DBAMV.PKG_FSCC_AVISO_CIRURGIA), na mesma ordem:

    1) FNC_INSERE_AVISO_CIRURGIA   -> cria o aviso (cabeçalho) e devolve o código
    2) FNC_INSERE_CIRURGIA_AVISO   -> 1x por procedimento cirúrgico
    3) FNC_INSERE_PRESTADOR_AVISO  -> cirurgião (ATI_MED 01) e anestesista (06)
    4) PKG_FSCC_CIRURGIA_AGENDADA.PRC_INSERE_CIRURGIA_AGENDADA -> gera o agendamento

Cada função tem um PO_MENSAGEM_ERRO de saída; qualquer mensagem não vazia aborta
com rollback. Reverter um aviso já gravado: FNC_CANCELA_AVISO_CIRURGIA.

MAPEAMENTOS (verificados no MV desta instalação):
  - Cirurgião/anestesista: o campo guarda CD_PRESTADOR direto (buscar_medico).
  - Convênio: ConvenioCod (tabela local, espelho do MV) == CD_CONVENIO.
  - Procedimento do aviso: precisa de CD_CIRURGIA (catálogo DBAMV.CIRURGIA), NÃO do
    CD_PRO_FAT que a solicitação carrega. Por isso o "Vincular procedimento" da tela
    busca em `buscar_cirurgia` (catálogo CIRURGIA). Como atalho, `cirurgia_por_profat`
    tenta achar o CD_CIRURGIA pelo CD_PRO_FAT solicitado (nem todo PRO_FAT tem um).
  - Centro cirúrgico e sala: CENTRO=1 (SGC_AVISO_CEN_CIR), salas em DBAMV.SAL_CIR.
"""
import os
from datetime import datetime, date

# Naturezas/situações observadas nos avisos reais desta instalação.
TP_NATUREZA_ELETIVA = "L"
TP_SITUACAO_AGENDADA = "G"
ATI_MED_CIRURGIAO = "01"
ATI_MED_ANESTESISTA = "06"


def gravacao_habilitada() -> bool:
    return (os.getenv("SGC_AVISO_CIRURGIA_MV", "0").strip().lower()
            in ("1", "true", "sim", "on"))


def _cen_cir() -> int:
    try:
        return int(os.getenv("SGC_AVISO_CEN_CIR", "1"))
    except ValueError:
        return 1


def _convenio_particular() -> int:
    """CD_CONVENIO usado quando o item é marcado 'Particular'."""
    try:
        return int(os.getenv("SGC_AVISO_CONVENIO_PARTICULAR", "3"))
    except ValueError:
        return 3


def _usuario_mv() -> str:
    """CD_USUARIO gravado no aviso. Os usuários do SGC não são usuários do MV, então
    usa um usuário de integração configurável (cai no MV_USER se não definido)."""
    return (os.getenv("SGC_AVISO_MV_USUARIO", "").strip()
            or os.getenv("MV_USER", "").strip() or "INTEGRACAO")


# ---------------------------------------------------------------------------
# LEITURA (para a tela) — nunca levanta exceção; falha vira lista/None.
# ---------------------------------------------------------------------------
def _fetch(sql, params=None):
    try:
        from conexao_mv import fetch_all
        return fetch_all(sql, params or {})
    except Exception as e:
        print(f"[MV_AVISO] {str(e).splitlines()[0]}")
        return []


def salas():
    """Salas do centro cirúrgico (SAL_CIR) para o dropdown 'Sala de Cirurgia'."""
    linhas = _fetch("""SELECT CD_SAL_CIR, DS_SAL_CIR
                         FROM DBAMV.SAL_CIR
                        WHERE CD_CEN_CIR = :cen
                        ORDER BY CD_SAL_CIR""", {"cen": _cen_cir()})
    return [{"SalaCodigo": r["CD_SAL_CIR"], "SalaDescricao": r["DS_SAL_CIR"]}
            for r in linhas]


def buscar_cid(termo, limite=15):
    """CIDs do MV (DBAMV.CID) por código ou descrição — para o campo CID‑01."""
    import re
    termo = (termo or "").strip()
    if not termo:
        return []
    params = {"lim": limite, "cod": f"%{termo.upper()}%"}
    palavras = [p for p in re.split(r"\s+", termo) if p]
    partes = []
    for i, w in enumerate(palavras):
        params[f"w{i}"] = f"%{w}%"
        partes.append(f"UPPER(DS_CID) LIKE UPPER(:w{i})")
    nome = "(" + " AND ".join(partes) + ")" if partes else "1=1"
    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT CD_CID, DS_CID FROM DBAMV.CID
             WHERE UPPER(CD_CID) LIKE :cod OR {nome}
             ORDER BY CD_CID
        ) WHERE ROWNUM <= :lim
    """, params)
    return [{"CidCodigo": (r["CD_CID"] or "").strip(), "CidNome": r["DS_CID"]}
            for r in linhas]


def buscar_cirurgia(termo, limite=12):
    """Procedimentos do catálogo cirúrgico do MV (DBAMV.CIRURGIA), por código ou nome.

    É o que o aviso precisa (CD_CIRURGIA). Diferente de mv_lookups.buscar_procedimento,
    que devolve CD_PRO_FAT (faturamento) e serve para a solicitação, não para o aviso.
    """
    import re
    termo = (termo or "").strip()
    if not termo:
        return []
    params = {"lim": limite, "cod": f"%{termo}%"}
    palavras = [p for p in re.split(r"\s+", termo) if p]
    partes = []
    for i, w in enumerate(palavras):
        params[f"w{i}"] = f"%{w}%"
        partes.append(f"UPPER(DS_CIRURGIA) LIKE UPPER(:w{i})")
    nome = "(" + " AND ".join(partes) + ")" if partes else "1=1"
    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT CD_CIRURGIA, DS_CIRURGIA, CD_PRO_FAT
              FROM DBAMV.CIRURGIA
             WHERE SN_ATIVO = 'S'
               AND (TO_CHAR(CD_CIRURGIA) LIKE :cod OR TRIM(CD_PRO_FAT) LIKE :cod OR {nome})
             ORDER BY DS_CIRURGIA
        ) WHERE ROWNUM <= :lim
    """, params)
    return [{"ProcedimentoID": r["CD_CIRURGIA"],
             "ProcedimentoNome": r["DS_CIRURGIA"],
             "CodigoFaturamento": (r["CD_PRO_FAT"] or "").strip()}
            for r in linhas]


def cirurgia_por_profat(cd_pro_fat):
    """Tenta achar o CD_CIRURGIA a partir do CD_PRO_FAT solicitado (atalho de vínculo).

    Devolve o CD_CIRURGIA quando há exatamente um ativo; None se não houver ou for
    ambíguo (nesses casos a tela exige o vínculo manual).
    """
    cod = (str(cd_pro_fat or "").strip())
    if not cod:
        return None
    linhas = _fetch("""SELECT CD_CIRURGIA FROM DBAMV.CIRURGIA
                        WHERE SN_ATIVO='S' AND TRIM(CD_PRO_FAT)=:c""", {"c": cod})
    return linhas[0]["CD_CIRURGIA"] if len(linhas) == 1 else None


def paciente_existe(cd_paciente):
    """True se o código já é um paciente ativo no MV."""
    try:
        cd = int(cd_paciente)
    except (TypeError, ValueError):
        return False
    return bool(_fetch("SELECT 1 FROM DBAMV.PACIENTE WHERE CD_PACIENTE=:c", {"c": cd}))


# ---------------------------------------------------------------------------
# VALIDAÇÃO
# ---------------------------------------------------------------------------
def _dt(data_str, hora_str):
    """Combina 'AAAA-MM-DD' (input date) + 'HH:MM' num datetime; hora vazia = 00:00."""
    data_str = (data_str or "").strip()
    hora_str = (hora_str or "").strip() or "00:00"
    if not data_str:
        return None
    try:
        d = datetime.strptime(data_str, "%Y-%m-%d").date()
        h = datetime.strptime(hora_str, "%H:%M").time()
        return datetime.combine(d, h)
    except ValueError:
        return None


def _cod(valor):
    """Extrai o código de um campo 'COD - NOME' (ou devolve o próprio, se numérico)."""
    s = str(valor or "").strip()
    if not s:
        return None
    return s.split(" - ", 1)[0].strip() or None


def _valida(dados):
    """Devolve (limpos, erro). limpos = tudo já resolvido em códigos/datas."""
    inicio = _dt(dados.get("dataCirurgia"), dados.get("horaInicio"))
    if not inicio:
        return None, "Informe a data e a hora de início da cirurgia."

    sala = _cod(dados.get("salaCodigo"))
    try:
        sala = int(sala) if sala is not None else None
    except ValueError:
        sala = None
    if not sala:
        return None, "Selecione a sala de cirurgia."

    cd_cirurgiao = _cod(dados.get("cirurgiao"))
    if not cd_cirurgiao:
        return None, "Informe o cirurgião."
    try:
        cd_cirurgiao = int(cd_cirurgiao)
    except ValueError:
        return None, "Cirurgião inválido (esperado código do prestador do MV)."

    cd_anestesista = _cod(dados.get("anestesista"))
    try:
        cd_anestesista = int(cd_anestesista) if cd_anestesista else None
    except ValueError:
        cd_anestesista = None

    cd_convenio = _cod(dados.get("convenioCodigo") or dados.get("convenio"))
    try:
        cd_convenio = int(cd_convenio) if cd_convenio else None
    except ValueError:
        cd_convenio = None

    # Procedimentos: só os não desmarcados; cada um precisa de um CD_CIRURGIA
    # (vindo do "Vincular procedimento"; se vazio, tenta o atalho pelo PRO_FAT).
    procedimentos = []
    for p in (dados.get("procedimentos") or []):
        if p.get("naoEnviar"):
            continue
        cd_cir = _cod(p.get("vinculado"))
        if not cd_cir:
            cd_cir = cirurgia_por_profat(_cod(p.get("solicitado")))
        if not cd_cir:
            return None, ("Vincule cada procedimento a um procedimento cirúrgico do MV "
                          "(o solicitado não tem correspondência automática).")
        try:
            procedimentos.append({
                "cd_cirurgia": int(cd_cir),
                "lateralidade": (p.get("lateralidade") or
                                 dados.get("lateralidade") or "").strip()[:1] or None,
                # Particular no item: usa o convênio PARTICULAR (3, configurável)
                # em vez do convênio do aviso.
                "particular": bool(p.get("particular")),
            })
        except ValueError:
            return None, "Procedimento cirúrgico inválido (esperado código do MV)."
    if not procedimentos:
        return None, "Inclua ao menos um procedimento para o aviso."

    # Caráter -> TP_NATUREZA (L=eletiva, U=urgência, E=emergência). Default eletiva.
    carater = (dados.get("carater") or "").strip().upper()[:1]
    if carater not in ("L", "U", "E"):
        carater = TP_NATUREZA_ELETIVA

    def _sn(v):
        return "S" if str(v).strip().lower() in ("s", "sim", "1", "true", "on") else "N"

    # Duração prevista: aceita 'HH:MM' ou minutos; guarda como time-of-day (o MV
    # grava VL_TEMPO_PREVISTO como um DATE cuja parte de hora é a duração).
    duracao = None
    dur_raw = (dados.get("duracao") or "").strip()
    if dur_raw:
        try:
            if ":" in dur_raw:
                hh, mm = dur_raw.split(":")[:2]
                minutos = int(hh) * 60 + int(mm)
            else:
                minutos = int(dur_raw)
            if minutos > 0:
                duracao = datetime(1900, 1, 1, minutos // 60, minutos % 60)
        except ValueError:
            duracao = None

    return {
        "cd_paciente": (int(_cod(dados.get("pacienteCodigo"))) if _cod(dados.get("pacienteCodigo")) else None),
        "nm_paciente": (dados.get("pacienteNome") or "").strip().upper() or None,
        "telefone": (dados.get("telefonePaciente") or dados.get("celular") or "").strip() or None,
        "email": (dados.get("email") or "").strip()[:300] or None,
        "inicio": inicio,
        "fim": _dt(dados.get("dataCirurgia"), dados.get("horaFim")),
        "sala": sala,
        "cd_convenio": cd_convenio,
        "cd_cirurgiao": cd_cirurgiao,
        "cd_anestesista": cd_anestesista,
        "obs": (dados.get("observacao") or "").strip()[:4000] or None,
        "cid": (_cod(dados.get("cid")) or None),
        "carater": carater,
        "duracao": duracao,
        "sn_uti": _sn(dados.get("reservaUti")),
        "sn_congelacao": _sn(dados.get("congelacao")),
        "sn_sangue": _sn(dados.get("reservaSangue")),
        "procedimentos": procedimentos,
    }, None


# ---------------------------------------------------------------------------
# ESCRITA
# ---------------------------------------------------------------------------
def criar_aviso(dados):
    """Cria o aviso de cirurgia + agendamento no MV. Devolve (resultado, erro).

    resultado = {"cd_aviso": <id ou None>, "gravado": bool, "aviso": str,
                 "resolvido": {...}}  # 'resolvido' = o que gravaria (útil no modo off)
    """
    limpos, erro = _valida(dados)
    if erro:
        return None, erro

    # Paciente: precisa existir no MV para o aviso.
    paciente_ok = bool(limpos["cd_paciente"]) and paciente_existe(limpos["cd_paciente"])

    # Modo validação (gravação desligada): NÃO grava nada, nem cadastra paciente.
    if not gravacao_habilitada():
        aviso = ("Aviso validado, mas a gravação no MV está desligada "
                 "(SGC_AVISO_CIRURGIA_MV=0). Nada foi gravado.")
        if not paciente_ok:
            aviso += (" Obs.: o paciente ainda não existe no MV; ao ligar a gravação "
                      "ele será cadastrado automaticamente (se os dados bastarem).")
        return {"cd_aviso": None, "gravado": False, "resolvido": limpos, "aviso": aviso}, None

    # Gravação ligada: se o paciente não existe, tenta cadastrar (decisão do produto)
    # com os dados disponíveis; se faltarem campos, o mv_cadastro devolve a validação.
    if not paciente_ok:
        from app.utils import mv_cadastro
        pac, erro_pac = mv_cadastro.registrar({
            "nome": limpos["nm_paciente"] or "",
            "nascimento": dados.get("nascimento"),
            "sexo": dados.get("sexo"),
            "cpf": dados.get("cpf"),
            "mae": dados.get("mae"),
            "ddd": (limpos["telefone"] or "")[:2],
            "celular": (limpos["telefone"] or "")[2:],
            "cep": dados.get("cep"), "endereco": dados.get("endereco"),
            "numero": dados.get("numero"), "bairro": dados.get("bairro"),
            "ibge": dados.get("ibge"),
        })
        if erro_pac:
            return None, f"Paciente não encontrado no MV e não foi possível cadastrar: {erro_pac}"
        if pac and pac.get("cd_paciente"):
            limpos["cd_paciente"] = pac["cd_paciente"]

    try:
        import oracledb
        from conexao_mv import get_mv_connection
    except Exception as e:
        return None, f"MV indisponível: {e}"

    try:
        con = get_mv_connection()
    except Exception as e:
        return None, f"Sem conexão com o MV: {e}"

    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])

        # 1) Cabeçalho do aviso ------------------------------------------------
        v_aviso = cur.var(oracledb.NUMBER)   # POCD_AVISO_CIRURGIA (IN/OUT)
        v_erro = cur.var(str)                # PO_MENSAGEM_ERRO (IN/OUT)
        cur.callfunc("DBAMV.PKG_FSCC_AVISO_CIRURGIA.FNC_INSERE_AVISO_CIRURGIA",
                     oracledb.NUMBER, keyword_parameters={
                         "POCD_AVISO_CIRURGIA": v_aviso,
                         "PDT_AVISO_CIRURGIA": datetime.now(),
                         "PTP_NATUREZA": limpos["carater"],
                         "PTP_SITUACAO": TP_SITUACAO_AGENDADA,
                         "PCD_CEN_CIR": _cen_cir(),
                         "PCD_USUARIO": _usuario_mv(),
                         "PCD_MULTI_EMPRESA": 1,
                         "PCD_PACIENTE": limpos["cd_paciente"],
                         "PCD_SAL_CIR": limpos["sala"],
                         "PCD_CID": limpos["cid"],
                         "PNM_PACIENTE": limpos["nm_paciente"],
                         "PNR_TELEFONE_CONTATO": limpos["telefone"],
                         "PDS_EMAIL_CONTATO": limpos["email"],
                         "PDS_OBS_AVISO": limpos["obs"],
                         "PVL_TEMPO_PREVISTO": limpos["duracao"],
                         "PSN_UTI": limpos["sn_uti"],
                         "PSN_UTILIZA_CONGELACAO": limpos["sn_congelacao"],
                         "PSN_UTILIZA_SANGUE": limpos["sn_sangue"],
                         "PDT_INICIO_CIRURGIA": limpos["inicio"],
                         "PDT_FIM_CIRURGIA": limpos["fim"],
                         "PDT_AGENDAMENTO": limpos["inicio"],
                         "PO_MENSAGEM_ERRO": v_erro,
                     })
        msg = (v_erro.getvalue() or "").strip()
        if msg:
            con.rollback()
            return None, f"MV recusou o aviso: {msg}"
        cd_aviso = int(v_aviso.getvalue())

        # 2) Procedimentos do aviso -------------------------------------------
        for i, proc in enumerate(limpos["procedimentos"]):
            v_ca = cur.var(oracledb.NUMBER)  # POCD_CIRURGIA_AVISO (IN/OUT)
            v_e2 = cur.var(str)
            cd_conv_item = _convenio_particular() if proc["particular"] else limpos["cd_convenio"]
            cur.callfunc("DBAMV.PKG_FSCC_AVISO_CIRURGIA.FNC_INSERE_CIRURGIA_AVISO",
                         oracledb.NUMBER, keyword_parameters={
                             "PCD_AVISO_CIRURGIA": cd_aviso,
                             "PCD_CIRURGIA": proc["cd_cirurgia"],
                             "POCD_CIRURGIA_AVISO": v_ca,
                             "PSN_PRINCIPAL": "S" if i == 0 else "N",
                             "PTP_NATUREZA": limpos["carater"],
                             "PCD_CONVENIO": cd_conv_item,
                             "PDS_LATERALIDADE": proc["lateralidade"],
                             "PO_MENSAGEM_ERRO": v_e2,
                         })
            msg = (v_e2.getvalue() or "").strip()
            if msg:
                con.rollback()
                return None, f"MV recusou o procedimento {proc['cd_cirurgia']}: {msg}"
            proc["cd_cirurgia_aviso"] = int(v_ca.getvalue())

        # 3) Equipe: cirurgião (principal) e anestesista ----------------------
        principal = limpos["procedimentos"][0]
        equipe = [(limpos["cd_cirurgiao"], ATI_MED_CIRURGIAO, "S")]
        if limpos["cd_anestesista"]:
            equipe.append((limpos["cd_anestesista"], ATI_MED_ANESTESISTA, "N"))
        for cd_prest, ati, sn_princ in equipe:
            v_e3 = cur.var(str)
            cur.callfunc("DBAMV.PKG_FSCC_AVISO_CIRURGIA.FNC_INSERE_PRESTADOR_AVISO",
                         oracledb.NUMBER, keyword_parameters={
                             "PCD_AVISO_CIRURGIA": cd_aviso,
                             "PCD_PRESTADOR": cd_prest,
                             "PCD_CIRURGIA": principal["cd_cirurgia"],
                             "PCD_ATI_MED": ati,
                             "PSN_PRINCIPAL": sn_princ,
                             "PCD_CIRURGIA_AVISO": principal["cd_cirurgia_aviso"],
                             "PO_MENSAGEM_ERRO": v_e3,
                         })
            msg = (v_e3.getvalue() or "").strip()
            if msg:
                con.rollback()
                return None, f"MV recusou o prestador {cd_prest}: {msg}"

        # 4) Agendamento ------------------------------------------------------
        cur.callproc("DBAMV.PKG_FSCC_CIRURGIA_AGENDADA.PRC_INSERE_CIRURGIA_AGENDADA",
                     [cd_aviso])

        con.commit()
        return {"cd_aviso": cd_aviso, "gravado": True, "resolvido": limpos,
                "aviso": f"Aviso de cirurgia nº {cd_aviso} criado e agendado no MV."}, None
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return None, f"Falha ao criar o aviso no MV: {str(e).splitlines()[0]}"
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass


def cancelar_aviso(cd_aviso, cd_motivo, observacao=None):
    """Cancela um aviso já gravado (reversão). Devolve (ok, erro)."""
    if not gravacao_habilitada():
        return False, "Gravação no MV desligada (SGC_AVISO_CIRURGIA_MV=0)."
    try:
        import oracledb
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return False, f"Sem conexão com o MV: {e}"
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        v_e = cur.var(str)
        cur.callfunc("DBAMV.PKG_FSCC_AVISO_CIRURGIA.FNC_CANCELA_AVISO_CIRURGIA",
                     oracledb.NUMBER, keyword_parameters={
                         "PCD_AVISO_CIRURGIA": int(cd_aviso),
                         "PCD_MOTIVO_CANCELAMENTO": int(cd_motivo),
                         "PDELETA_MOVIMENTACOES_RPA": "S",
                         "POBSERVAO_CANCELAMENTO": (observacao or "")[:255] or None,
                         "PO_MENSAGEM_ERRO": v_e,
                     })
        msg = (v_e.getvalue() or "").strip()
        if msg:
            con.rollback()
            return False, msg
        con.commit()
        return True, None
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return False, str(e).splitlines()[0]
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass
