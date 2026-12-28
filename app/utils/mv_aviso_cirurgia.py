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
    4) INSERT em DBAMV.AGE_CIR     -> a agenda da sala, que OCUPA o horário. Os
       pacotes não a criam; o gatilho do MV recusa se a sala não estiver livre
    5) PKG_FSCC_CIRURGIA_AGENDADA.PRC_INSERE_CIRURGIA_AGENDADA -> só copia as
       cirurgias previstas (configuração do FSCC); NÃO cria agenda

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
from datetime import datetime, date, timedelta

# Naturezas/situações observadas nos avisos reais desta instalação.
# TP_NATUREZA = potencial de contaminação (L=Limpa); 100% dos avisos usam 'L'.
TP_NATUREZA_LIMPA = "L"
TP_SITUACAO_AGENDADA = "G"
ATI_MED_CIRURGIAO = "01"
ATI_MED_ANESTESISTA = "06"


def gravacao_habilitada() -> bool:
    """Gravação liberada? Em modo treinamento sempre — a base é de teste,
    e é justamente gravar que se quer exercitar (ver app/utils/mv_modo.py)."""
    from app.utils import mv_modo
    return mv_modo.escrita_liberada("SGC_AVISO_CIRURGIA_MV")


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
    """CD_USUARIO gravado no aviso — a matrícula de QUEM está usando o SGC.

    Os avisos reais do MV trazem matrícula de gente (HE000128, RCP0010…). Até
    aqui tudo saía com um usuário de integração, e no MV todo aviso feito pelo
    SGC parecia ser da mesma pessoa. Agora vale o vínculo do usuário logado
    (usuarios.UsuarioMV); sem vínculo, cai no usuário de integração — o aviso
    continua sendo criado, só não fica assinado."""
    try:
        from app.utils import mv_usuario
        return mv_usuario.do_usuario_logado()
    except Exception:
        return os.getenv("SGC_MV_USUARIO", "").strip() or "SGA"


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


def vinculo_sugerido(procedimento_id, origem=None):
    """'CD_CIRURGIA - DS_CIRURGIA' para já vir marcado no agendamento, ou "".

    A guia do MV já traz o código da CIRURGIA (1596, 648); a Nova solicitação
    externa/interna traz o de faturamento (PRO_FAT/TUSS). Tenta os dois, na
    ordem que a origem sugere; ambíguo ou inexistente fica em branco, para a
    pessoa escolher.
    """
    cod = str(procedimento_id or "").strip()
    if not cod:
        return ""

    def por_cirurgia():
        if not cod.isdigit():
            return None
        r = _fetch("""SELECT CD_CIRURGIA, DS_CIRURGIA FROM DBAMV.CIRURGIA
                       WHERE SN_ATIVO='S' AND CD_CIRURGIA = :c""", {"c": int(cod)})
        return r[0] if r else None

    def por_profat():
        r = _fetch("""SELECT CD_CIRURGIA, DS_CIRURGIA FROM DBAMV.CIRURGIA
                       WHERE SN_ATIVO='S' AND TRIM(CD_PRO_FAT) = :c""", {"c": cod})
        return r[0] if len(r) == 1 else None

    ordem = (por_cirurgia, por_profat) if (origem or "").upper() in ("MV", "QUIMIO") \
        else (por_profat, por_cirurgia)
    for f in ordem:
        try:
            r = f()
        except Exception as e:
            print(f"[AVISO] vínculo sugerido de {cod}: {e}")
            r = None
        if r:
            return f'{r["CD_CIRURGIA"]} - {r["DS_CIRURGIA"]}'
    return ""


def paciente_existe(cd_paciente):
    """True se o código já é um paciente ativo no MV."""
    try:
        cd = int(cd_paciente)
    except (TypeError, ValueError):
        return False
    return bool(_fetch("SELECT 1 FROM DBAMV.PACIENTE WHERE CD_PACIENTE=:c", {"c": cd}))


def _paciente_mv(cd_paciente):
    """Sexo, e-mail e telefone do cadastro do paciente no MV ({} se não achar).

    Servem de reserva: o FNC_INSERE_AVISO_CIRURGIA exige sexo, e-mail, DDD e
    telefone de contato, e a tela nem sempre os traz preenchidos."""
    try:
        cd = int(cd_paciente)
    except (TypeError, ValueError):
        return {}
    linhas = _fetch("""
        SELECT TP_SEXO, EMAIL, NR_DDD_CELULAR, NR_CELULAR, NR_DDD_FONE, NR_FONE
          FROM DBAMV.PACIENTE WHERE CD_PACIENTE = :c""", {"c": cd})
    return linhas[0] if linhas else {}


def _so_digitos(v):
    return "".join(ch for ch in str(v or "") if ch.isdigit())


def _plano(cd_convenio, cd_paciente=None, informado=None):
    """CD_CON_PLA do convênio — obrigatório em cada procedimento do aviso.

    Ordem: o plano digitado na tela (se for código válido do convênio), a
    carteira do paciente nesse convênio, o plano mais usado nos avisos do
    convênio e, por fim, o primeiro plano ativo dele."""
    if not cd_convenio:
        return None
    cod = _cod(informado)
    if cod and cod.isdigit():
        if _fetch("SELECT 1 FROM DBAMV.CON_PLA WHERE CD_CONVENIO=:cv AND CD_CON_PLA=:p",
                  {"cv": cd_convenio, "p": int(cod)}):
            return int(cod)
    consultas = []
    if cd_paciente:
        consultas.append(("""
            SELECT CD_CON_PLA FROM DBAMV.CARTEIRA
             WHERE CD_PACIENTE = :pac AND CD_CONVENIO = :cv AND CD_CON_PLA IS NOT NULL
             ORDER BY CASE WHEN SN_CARTEIRA_ATIVO = 'S' THEN 0 ELSE 1 END,
                      DT_VALIDADE DESC NULLS LAST""", {"pac": cd_paciente, "cv": cd_convenio}))
    consultas.append(("""
        SELECT CD_CON_PLA FROM DBAMV.CIRURGIA_AVISO
         WHERE CD_CONVENIO = :cv AND CD_CON_PLA IS NOT NULL
         GROUP BY CD_CON_PLA ORDER BY COUNT(*) DESC""", {"cv": cd_convenio}))
    consultas.append(("""
        SELECT CD_CON_PLA FROM DBAMV.CON_PLA
         WHERE CD_CONVENIO = :cv ORDER BY CASE WHEN SN_ATIVO = 'S' THEN 0 ELSE 1 END,
               CD_CON_PLA""", {"cv": cd_convenio}))
    for sql, params in consultas:
        linhas = _fetch(sql, params)
        if linhas and linhas[0].get("CD_CON_PLA") is not None:
            return int(linhas[0]["CD_CON_PLA"])
    return None


def _sn_ambulatorial(regime, solicitacao_id):
    """'S'/'N' do aviso. Internação → 'N'; Ambulatorial → 'S'. Hospital dia ou
    sem regime: 'N' no Geral (MAX DAY HOSPITAL, como o NEOH) e 'S' nos outros
    (Oftalmo: a recepção liga o atendimento externo ao aviso, caso ABIDENEGO)."""
    regime = (regime or "").strip().upper()
    if regime == "INTERNACAO":
        return "N"
    if regime == "AMBULATORIAL" or not solicitacao_id:
        return "S"
    try:
        from app.utils import fluxo_geral
        from app.utils.database import get_mysql_connection
        conn = get_mysql_connection()
        cur = conn.cursor()
        try:
            return "N" if fluxo_geral.eh_geral(cur, solicitacao_id) else "S"
        finally:
            cur.close()
            conn.close()
    except Exception as e:
        print(f"[MV_AVISO] regime do Geral não conferido ({type(e).__name__}); aviso ambulatorial")
        return "S"


def _tipo_internacao(regime):
    """CD_TIPO_INTERNACAO (obrigatório no aviso). Ambulatorial -> 8 (AC ||
    AMBULATORIO CIRURGICO); o resto -> 2 (IC || INTERNACAO CIRURGICO), que é o
    tipo de 3.120 dos 5.158 atendimentos ligados a avisos dos últimos 180 dias."""
    if (regime or "").strip().upper() == "AMBULATORIAL":
        padrao = os.getenv("SGC_AVISO_TIPO_INTERNACAO_AMBULATORIAL", "8")
    else:
        padrao = os.getenv("SGC_AVISO_TIPO_INTERNACAO", "2")
    try:
        return int(padrao)
    except ValueError:
        return 2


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

    # CID obrigatório: todo aviso do NEOH sai com CID, e o do SGA ficava sem quando
    # o campo era deixado em branco (ex.: ABIDENEGO, aviso 24028).
    if not _cod(dados.get("cid")):
        return None, "Informe o CID (CID-01)."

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
        lado = (p.get("lateralidade") or dados.get("lateralidade") or "").strip().upper()[:1]
        cd_cir = _cod(p.get("vinculado"))
        if not cd_cir:
            cd_cir = cirurgia_por_profat(_cod(p.get("solicitado")))
        if not cd_cir:
            return None, ("Vincule cada procedimento a um procedimento cirúrgico do MV "
                          "(o solicitado não tem correspondência automática).")
        try:
            procedimentos.append({
                "cd_cirurgia": int(cd_cir),
                # O MV aceita D/E/B/N; a tela manda 'A' (ambos) para bilateral.
                "lateralidade": {"A": "B"}.get(lado, lado) or None,
                # Particular no item: usa o convênio PARTICULAR (3, configurável)
                # em vez do convênio do aviso.
                "particular": bool(p.get("particular")),
            })
        except ValueError:
            return None, "Procedimento cirúrgico inválido (esperado código do MV)."
    if not procedimentos:
        return None, "Inclua ao menos um procedimento para o aviso."

    # Paciente: o aviso é sempre de alguém. Sem código NEM nome não há como
    # criar nem cadastrar — antes isto passava daqui e só estourava lá dentro,
    # com a mensagem do cadastro de paciente, que não diz o que fazer.
    if not _cod(dados.get("pacienteCodigo")) and not (dados.get("pacienteNome") or "").strip():
        return None, "Informe o paciente (código do MV ou nome completo)."

    # Convênio: obrigatório, a não ser que TODOS os procedimentos sejam
    # particulares — aí cada item vai com o convênio PARTICULAR.
    if not cd_convenio and not all(p["particular"] for p in procedimentos):
        return None, ("Selecione o convênio do aviso (ou marque os procedimentos "
                      "como particular).")

    # Caráter (L=eletiva, U=urgência, E=emergência) -> TP_PRIORIDADE (B/M/A).
    # TP_NATUREZA NÃO é o caráter: no MV é o potencial de contaminação
    # (Limpa/Contaminada/Infectada/Potencialmente contaminada) e só aceita
    # L/C/I/P — 'U' e 'E' eram recusados. Os 6.139 avisos de 180 dias são 'L'.
    carater = (dados.get("carater") or "").strip().upper()[:1]
    if carater not in ("L", "U", "E"):
        carater = "L"
    prioridade = {"L": "B", "U": "M", "E": "A"}[carater]

    # Contato e sexo: o FNC_INSERE_AVISO_CIRURGIA recusa o aviso sem TP_SEXO,
    # DS_EMAIL_CONTATO, NR_DDD_TELEFONE_CONTATO e NR_TELEFONE_CONTATO. Vale o
    # que veio da tela; o que faltar vem do cadastro do paciente no MV.
    cd_paciente = _cod(dados.get("pacienteCodigo"))
    pac_mv = _paciente_mv(cd_paciente) if cd_paciente else {}

    sexo = (dados.get("sexo") or pac_mv.get("TP_SEXO") or "").strip().upper()[:1]
    if sexo not in ("M", "F"):
        return None, "Informe o sexo do paciente (obrigatório no aviso do MV)."

    email = ((dados.get("email") or "").strip() or (pac_mv.get("EMAIL") or "").strip()
             or os.getenv("SGC_AVISO_EMAIL_PADRAO", "").strip())
    if not email:
        return None, "Informe o e-mail do paciente (obrigatório no aviso do MV)."

    ddd, fone = None, None
    for bruto in (dados.get("telefonePaciente"), dados.get("celular")):
        dig = _so_digitos(bruto)
        if len(dig) >= 10:
            ddd, fone = dig[:2], dig[2:]
            break
    if not fone:
        for d_mv, f_mv in ((pac_mv.get("NR_DDD_CELULAR"), pac_mv.get("NR_CELULAR")),
                           (pac_mv.get("NR_DDD_FONE"), pac_mv.get("NR_FONE"))):
            d_mv, f_mv = _so_digitos(d_mv), _so_digitos(f_mv)
            if len(f_mv) >= 10 and not d_mv:
                d_mv, f_mv = f_mv[:2], f_mv[2:]
            if d_mv and len(f_mv) >= 8:
                ddd, fone = d_mv[-2:], f_mv
                break
    if not fone:
        return None, ("Informe o telefone do paciente com DDD (obrigatório no aviso "
                      "do MV).")

    # Planos: cada procedimento exige CD_CON_PLA do convênio em que vai.
    for proc in procedimentos:
        cv = _convenio_particular() if proc["particular"] else cd_convenio
        proc["cd_convenio"] = cv
        proc["cd_con_pla"] = _plano(cv, cd_paciente,
                                    None if proc["particular"] else dados.get("plano"))
        if not proc["cd_con_pla"]:
            return None, f"Convênio {cv} sem plano cadastrado no MV — informe o plano."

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

    # Previsão de alta (DT_PREV_ALTA) = hora fim. Sem hora fim, o _dt dava a
    # meia-noite do dia, ANTES da entrada: 51 dos 385 avisos do SGI até 23/12/2026
    # saíram assim. Vale a hora fim só se for depois do início; sem ela, início +
    # duração (60 min sem duração), como a tela do MV (alta = fim da agenda + 1 min).
    # Só a hora fim informada (sem duração): ela dá a duração da agenda da sala.
    fim = _dt(dados.get("dataCirurgia"), dados.get("horaFim")) if (dados.get("horaFim") or "").strip() else None
    if fim and fim <= inicio:
        fim = None
    if fim and duracao is None:
        minutos_fim = int((fim - inicio).total_seconds() // 60)
        if 15 <= minutos_fim < 24 * 60:
            duracao = datetime(1900, 1, 1, minutos_fim // 60, minutos_fim % 60)
    if not fim:
        fim = inicio + timedelta(minutes=(duracao.hour * 60 + duracao.minute) if duracao else 60)

    solicitacao = str(dados.get("solicitacaoId") or dados.get("SolicitacaoID") or "").strip()
    return {
        "cd_paciente": int(cd_paciente) if cd_paciente and cd_paciente.isdigit() else None,
        "nm_paciente": (dados.get("pacienteNome") or "").strip().upper() or None,
        # Paciente sem cadastro no MV (cirurgia geral): a idade do aviso sai do nascimento.
        "sem_cadastro": bool(dados.get("semCadastro")),
        "nascimento": dados.get("nascimento") if dados.get("semCadastro") else None,
        "telefone": fone,
        "ddd": int(ddd),
        "sexo": sexo,
        "email": email[:300],
        "inicio": inicio,
        "fim": fim,
        "sala": sala,
        "cd_convenio": cd_convenio,
        "cd_cirurgiao": cd_cirurgiao,
        "cd_anestesista": cd_anestesista,
        # Observação também é obrigatória no MV; sem texto, identifica a origem.
        "obs": ((dados.get("observacao") or "").strip()
                or f"Aviso gerado pelo SGC — solicitação {solicitacao}")[:4000],
        "solicitacao": solicitacao,
        "tipo_internacao": _tipo_internacao(dados.get("regime")),
        "prioridade": prioridade,
        "cid": (_cod(dados.get("cid")) or None),
        "carater": carater,
        "duracao": duracao,
        "sn_uti": _sn(dados.get("reservaUti")),
        # Day clinic: 390 dos 691 avisos agendados do período são ambulatoriais.
        # Sem informação no formulário vale 'N', que é o padrão da tela.
        # Ambulatorial, salvo internação. Antes só "Ambulatorial" marcava 'S', e o
        # aviso de hospital-dia/regime vazio saía como internação: a recepção não
        # achava o aviso para ligar o atendimento externo (caso ABIDENEGO). O NEOH
        # marca 'S' em 363 de 399 avisos de oftalmologia.
        # Geral (MAX DAY HOSPITAL), pedido de 23/12/2026: como o NEOH (397 de 397
        # avisos do Geral em 30 dias com 'N'), internação salvo regime Ambulatorial.
        # Com 'N' a agenda da sala cria a pré-internação (RES_LEI) e o paciente
        # aparece no Painel da Internação › Previsão de Entrada; o aviso 27195
        # (E00129) saiu 'S' e não aparecia lá.
        "sn_ambulatorial": _sn_ambulatorial(dados.get("regime"), solicitacao),
        "sn_congelacao": _sn(dados.get("congelacao")),
        "sn_sangue": _sn(dados.get("reservaSangue")),
        "procedimentos": procedimentos,
    }, None


# ---------------------------------------------------------------------------
# ESCRITA
# ---------------------------------------------------------------------------
def garantir_guia(cur, cd_aviso):
    """Cria (se não houver) a guia do aviso e um item por procedimento, como o NEOH.

    Sem GUIA o aviso não aparece na Central de Guias do MV e a recepção não
    consegue vincular o atendimento. O formato é o das guias do NEOH: guia de
    procedimento ('P'), pendente ('P'), convênio do procedimento principal e o
    paciente; um IT_GUIA por procedimento do aviso, com CD_PRO_FAT =
    CIRURGIA.CD_PRO_FAT (regra seguida por 100% dos itens do MV). A empresa da
    sessão precisa estar atribuída (ATRIBUI_EMPRESA): os gatilhos da GUIA a usam.
    Não commita. Devolve (cd_guia, itens incluídos).
    """
    cur.execute("SELECT MIN(CD_GUIA) FROM DBAMV.GUIA WHERE CD_AVISO_CIRURGIA = :a", {"a": cd_aviso})
    cd_guia = cur.fetchone()[0]
    if not cd_guia:
        cur.execute("SELECT DBAMV.SEQ_GUIA.NEXTVAL FROM DUAL")
        cd_guia = cur.fetchone()[0]
        cur.execute("""
            INSERT INTO DBAMV.GUIA (CD_GUIA, TP_GUIA, CD_CONVENIO, CD_PACIENTE, SN_OBSERVACAO,
                                    DT_GERACAO, CD_AVISO_CIRURGIA, TP_SITUACAO)
            SELECT :g, 'P', ca.CD_CONVENIO, a.CD_PACIENTE, 'N', SYSDATE, a.CD_AVISO_CIRURGIA, 'P'
              FROM DBAMV.AVISO_CIRURGIA a
              JOIN DBAMV.CIRURGIA_AVISO ca ON ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                                          AND ca.SN_PRINCIPAL = 'S'
             WHERE a.CD_AVISO_CIRURGIA = :a""", {"g": cd_guia, "a": cd_aviso})
    else:
        cur.execute("""UPDATE DBAMV.GUIA g SET g.CD_PACIENTE =
                          (SELECT a.CD_PACIENTE FROM DBAMV.AVISO_CIRURGIA a
                            WHERE a.CD_AVISO_CIRURGIA = g.CD_AVISO_CIRURGIA)
                        WHERE g.CD_GUIA = :g AND g.CD_PACIENTE IS NULL""", {"g": cd_guia})
    cur.execute("""
        INSERT INTO DBAMV.IT_GUIA (CD_IT_GUIA, CD_GUIA, CD_PRO_FAT, QT_AUTORIZADO, DT_GERACAO,
                                   CD_USU_GERACAO, TP_PRE_POS_CIRURGICO, SN_FATURA_DIRETO,
                                   TP_SITUACAO, CD_MVTO, CD_IT_MVTO, TP_MVTO, SN_ALTO_CUSTO)
        SELECT DBAMV.SEQ_IT_GUIA.NEXTVAL, :g, c.CD_PRO_FAT, 1, SYSDATE,
               (SELECT a.CD_USUARIO FROM DBAMV.AVISO_CIRURGIA a WHERE a.CD_AVISO_CIRURGIA = :a),
               'PRE', 'N', 'S', ca.CD_AVISO_CIRURGIA, ca.CD_CIRURGIA_AVISO, 'Cirurgia', 'N'
          FROM DBAMV.CIRURGIA_AVISO ca
          JOIN DBAMV.CIRURGIA c ON c.CD_CIRURGIA = ca.CD_CIRURGIA
         WHERE ca.CD_AVISO_CIRURGIA = :a AND c.CD_PRO_FAT IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM DBAMV.IT_GUIA i
                            WHERE i.CD_GUIA = :g AND i.CD_IT_MVTO = ca.CD_CIRURGIA_AVISO)""",
                {"g": cd_guia, "a": cd_aviso})
    return int(cd_guia), cur.rowcount


def _complementos(cur, limpos):
    """O que a tela do MV preenche sozinha e os pacotes não: idade do paciente,
    especialidade e porte de cada procedimento e o nome do plano.

    Faltando isso, o aviso do SGA existia e ocupava a sala, mas o NEOH (que lê
    o centro cirúrgico pelo MV) o mostrava só como "Ocupado", sem paciente nem
    médico. Os avisos feitos pela tela do MV e pelo NEOH têm todos esses campos.
    Especialidade: a do catálogo CIRURGIA; sem ela, a principal do cirurgião
    (ESP_MED), que é o que o NEOH grava.
    """
    fora = {"idade": None, "especialidade": {}, "porte": {}, "planos": {}}
    if limpos.get("cd_paciente"):
        cur.execute("""SELECT TRUNC(MONTHS_BETWEEN(SYSDATE, DT_NASCIMENTO) / 12)
                         FROM DBAMV.PACIENTE WHERE CD_PACIENTE = :p""", {"p": limpos["cd_paciente"]})
        r = cur.fetchone()
        fora["idade"] = int(r[0]) if r and r[0] is not None else None
    elif limpos.get("nascimento"):
        from app.utils.paciente_sem_cadastro import idade
        fora["idade"] = idade(limpos["nascimento"])
    cur.execute("""SELECT MIN(CD_ESPECIALID) FROM DBAMV.ESP_MED
                    WHERE CD_PRESTADOR = :p AND SN_ESPECIAL_PRINCIPAL = 'S'""",
                {"p": limpos["cd_cirurgiao"]})
    r = cur.fetchone()
    esp_cirurgiao = r[0] if r else None
    for proc in limpos["procedimentos"]:
        cur.execute("SELECT CD_ESPECIALID, TP_CIRURGIA FROM DBAMV.CIRURGIA WHERE CD_CIRURGIA = :c",
                    {"c": proc["cd_cirurgia"]})
        r = cur.fetchone() or (None, None)
        fora["especialidade"][proc["cd_cirurgia"]] = r[0] or esp_cirurgiao
        fora["porte"][proc["cd_cirurgia"]] = r[1]
        if proc.get("cd_con_pla"):
            cur.execute("""SELECT DS_CON_PLA FROM DBAMV.CON_PLA
                            WHERE CD_CONVENIO = :cv AND CD_CON_PLA = :pl""",
                        {"cv": proc["cd_convenio"], "pl": proc["cd_con_pla"]})
            r = cur.fetchone()
            fora["planos"][(proc["cd_convenio"], proc["cd_con_pla"])] = r[0] if r else None
    return fora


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
        if limpos["sem_cadastro"]:
            aviso += " Paciente sem cadastro: o aviso iria só com nome, sexo, idade e telefone."
        elif not paciente_ok:
            aviso += (" Obs.: o paciente ainda não existe no MV; ao ligar a gravação "
                      "ele será cadastrado automaticamente (se os dados bastarem).")
        return {"cd_aviso": None, "gravado": False, "resolvido": limpos, "aviso": aviso}, None

    # Gravação ligada: se o paciente não existe, tenta cadastrar (decisão do produto)
    # com os dados disponíveis; se faltarem campos, o mv_cadastro devolve a validação.
    if limpos["sem_cadastro"]:
        # Como o NEOH: o aviso vai sem CD_PACIENTE (o FNC_INSERE_AVISO_CIRURGIA aceita) e
        # a recepção liga o cadastro na admissão. Nada é cadastrado no MV aqui.
        limpos["cd_paciente"] = None
        if not limpos["nm_paciente"] or len(limpos["nm_paciente"].split()) < 2:
            return None, "Paciente sem cadastro: informe o nome completo."
    elif not paciente_ok:
        from app.utils import mv_cadastro
        pac, erro_pac = mv_cadastro.registrar({
            "nome": limpos["nm_paciente"] or "",
            "nascimento": dados.get("nascimento"),
            "sexo": limpos["sexo"],
            "email": limpos["email"],
            "cpf": dados.get("cpf"),
            "mae": dados.get("mae"),
            "ddd": str(limpos["ddd"]),
            "celular": limpos["telefone"],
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
        compl = _complementos(cur, limpos)

        # 1) Cabeçalho do aviso ------------------------------------------------
        v_aviso = cur.var(oracledb.NUMBER)   # POCD_AVISO_CIRURGIA (IN/OUT)
        v_erro = cur.var(str)                # PO_MENSAGEM_ERRO (IN/OUT)
        cur.callfunc("DBAMV.PKG_FSCC_AVISO_CIRURGIA.FNC_INSERE_AVISO_CIRURGIA",
                     oracledb.NUMBER, keyword_parameters={
                         "POCD_AVISO_CIRURGIA": v_aviso,
                         "PDT_AVISO_CIRURGIA": datetime.now(),
                         "PTP_NATUREZA": TP_NATUREZA_LIMPA,
                         "PTP_PRIORIDADE": limpos["prioridade"],
                         "PTP_SITUACAO": TP_SITUACAO_AGENDADA,
                         "PCD_CEN_CIR": _cen_cir(),
                         "PCD_USUARIO": _usuario_mv(),
                         "PCD_MULTI_EMPRESA": 1,
                         "PCD_PACIENTE": limpos["cd_paciente"],
                         "PCD_SAL_CIR": limpos["sala"],
                         "PCD_CID": limpos["cid"],
                         "PNM_PACIENTE": limpos["nm_paciente"],
                         "PTP_SEXO": limpos["sexo"],
                         "PNR_DDD_TELEFONE_CONTATO": limpos["ddd"],
                         "PNR_TELEFONE_CONTATO": limpos["telefone"],
                         "PDS_EMAIL_CONTATO": limpos["email"],
                         "PCD_TIPO_INTERNACAO": limpos["tipo_internacao"],
                         "PDS_OBS_AVISO": limpos["obs"],
                         "PVL_TEMPO_PREVISTO": limpos["duracao"],
                         "PSN_UTI": limpos["sn_uti"],
                         "PSN_UTILIZA_CONGELACAO": limpos["sn_congelacao"],
                         "PSN_UTILIZA_SANGUE": limpos["sn_sangue"],
                         # DT_AGENDAMENTO é o agendamento — 100% dos 6.191
                         # avisos dos últimos 180 dias têm este campo.
                         "PDT_AGENDAMENTO": limpos["inicio"],
                         # DT_INICIO/FIM_CIRURGIA NÃO entram aqui: são a
                         # REALIZAÇÃO. Estão preenchidos em 5.069 de 5.069
                         # avisos realizados e em só 3 de 691 agendados. Mandá-los
                         # na criação faria o aviso nascer parecendo já operado,
                         # sujando os indicadores do centro cirúrgico.
                         # Previsão de internação e de alta: a tela sempre grava
                         # a primeira (100% dos avisos), e é o que a internação
                         # usa para preparar o leito.
                         "PDT_PREV_INTER": limpos["inicio"],
                         "PDT_PREV_ALTA": limpos["fim"],
                         "PSN_AMBULATORIAL": limpos["sn_ambulatorial"],
                         # NOT NULL com default na tabela, mas o pacote insere
                         # o parâmetro como veio (NULL fura o default). Valores
                         # de 100% dos avisos reais: 'A' (a liberar) e 'N'.
                         "PTP_LIBERADO_CIRURGIA": "A",
                         "PTP_LIBERADO_ESTERILIZACAO": "A",
                         "PTP_LIBERADO_INTERNACAO": "A",
                         "PTP_LIBERADO_OPME": "A",
                         "PSN_SUSPENSAO": "N",
                         "PSN_SUBSTITUICAO_CIRURGIA": "N",
                         # Campos que a tela do MV e o NEOH sempre gravam e o
                         # aviso do SGA deixava vazios (ver _complementos).
                         "PSN_CONFIRMADO": "N",
                         "PSN_ANESTESISTA_CC": "N",
                         "PTP_CIRURGIAS": "E" if limpos["carater"] == "L" else "U",
                         # Sem idade (paciente sem cadastro e sem nascimento) vai 0, como o
                         # NEOH grava: o aviso 27195 (E00129) saiu com a idade vazia, o único
                         # assim em 120 dias, e não aparecia no painel do centro cirúrgico.
                         "PVL_IDADE": compl["idade"] if compl["idade"] is not None else 0,
                         "PDS_IDADE": str(compl["idade"]) if compl["idade"] is not None else "0",
                         "PTP_IDADE": "A" if compl["idade"] is not None else None,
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
            cur.callfunc("DBAMV.PKG_FSCC_AVISO_CIRURGIA.FNC_INSERE_CIRURGIA_AVISO",
                         oracledb.NUMBER, keyword_parameters={
                             "PCD_AVISO_CIRURGIA": cd_aviso,
                             "PCD_CIRURGIA": proc["cd_cirurgia"],
                             "POCD_CIRURGIA_AVISO": v_ca,
                             "PSN_PRINCIPAL": "S" if i == 0 else "N",
                             "PTP_NATUREZA": TP_NATUREZA_LIMPA,
                             "PCD_CONVENIO": proc["cd_convenio"],
                             "PCD_CON_PLA": proc["cd_con_pla"],
                             "PDS_LATERALIDADE": proc["lateralidade"],
                             "PCD_ESPECIALID": compl["especialidade"].get(proc["cd_cirurgia"]),
                             "PTP_CIRURGIA": compl["porte"].get(proc["cd_cirurgia"]),
                             "PDS_CON_PLA": compl["planos"].get((proc["cd_convenio"], proc["cd_con_pla"])),
                             "PSN_REOP": "N",
                             # Obrigatórios no pacote (campos de integração):
                             # sequência do item e origem SGC.
                             "PCD_SEQ_INTEGRA": i + 1,
                             "PCD_AVISO_CIRURGIA_INTEGRA": (
                                 f"SGC-{limpos['solicitacao']}"[:50]
                                 if limpos["solicitacao"] else None),
                             "PDT_INTEGRA": datetime.now(),
                             "PDS_OBSERVACAO": ("Observações:" + (limpos["obs"] or ""))[:4000],
                             "PO_MENSAGEM_ERRO": v_e2,
                         })
            msg = (v_e2.getvalue() or "").strip()
            if msg:
                con.rollback()
                return None, f"MV recusou o procedimento {proc['cd_cirurgia']}: {msg}"
            proc["cd_cirurgia_aviso"] = int(v_ca.getvalue())
            # Os campos de integração só servem para o pacote aceitar a chamada.
            # Gravados, o item fica marcado como vindo de OUTRA integração — em
            # 5.136 itens de 60 dias, só os do SGA tinham. Sai igual à tela do MV.
            cur.execute("""UPDATE DBAMV.CIRURGIA_AVISO
                              SET CD_AVISO_CIRURGIA_INTEGRA = NULL, CD_SEQ_INTEGRA = NULL,
                                  DT_INTEGRA = NULL
                            WHERE CD_CIRURGIA_AVISO = :c""", {"c": proc["cd_cirurgia_aviso"]})

        # 3) Equipe: cirurgião (principal) e anestesista ----------------------
        principal = limpos["procedimentos"][0]
        equipe = [(limpos["cd_cirurgiao"], ATI_MED_CIRURGIAO, "S")]
        if limpos["cd_anestesista"]:
            equipe.append((limpos["cd_anestesista"], ATI_MED_ANESTESISTA, "N"))
        for cd_prest, ati, sn_princ in equipe:
            # O nome vai junto: o pacote NÃO o busca sozinho a partir do código,
            # e sem ele PRESTADOR_AVISO.NM_PRESTADOR fica vazio — o aviso tinha
            # o médico (CD_PRESTADOR), mas as telas do MV e o mapa mostravam
            # "sem cirurgião" (caso ABIDENEGO, aviso 24028).
            cur.execute("SELECT NM_PRESTADOR FROM DBAMV.PRESTADOR WHERE CD_PRESTADOR = :c",
                        {"c": cd_prest})
            linha_nome = cur.fetchone()
            nm_prest = (linha_nome[0] if linha_nome else None)
            v_e3 = cur.var(str)
            cur.callfunc("DBAMV.PKG_FSCC_AVISO_CIRURGIA.FNC_INSERE_PRESTADOR_AVISO",
                         oracledb.NUMBER, keyword_parameters={
                             "PCD_AVISO_CIRURGIA": cd_aviso,
                             "PCD_PRESTADOR": cd_prest,
                             "PNM_PRESTADOR": nm_prest,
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

        # 4) Agenda da sala (AGE_CIR) ----------------------------------------
        # É ELA que ocupa o horário. Os pacotes acima criam só o aviso: sem esta
        # linha a cirurgia aparecia no mapa pela data do aviso, mas a sala
        # continuava livre para o MV, e outra tela (MV, NEOH) marcou outra
        # cirurgia por cima (24028 × 24030, sala 1, 14/10 14:00).
        # O bloqueio é do próprio MV: o gatilho TRG_AGE_CIR_A_INS só aceita a
        # agenda dentro de um horário livre da sala (AGE_CIR_LIVRE) e recusa
        # com ORA-20001/20002/20003 — o mesmo que a tela do MV faz. O fim segue
        # o padrão do MV: um minuto antes (14:00–14:29 numa de 30 min).
        dur = limpos["duracao"]
        minutos = (dur.hour * 60 + dur.minute) if dur else 60
        ini = limpos["inicio"]
        fim = ini + timedelta(minutes=minutos - 1)
        try:
            cur.execute("""
                INSERT INTO DBAMV.AGE_CIR
                    (CD_AGE_CIR, DT_INICIO_AGE_CIR, DT_FINAL_AGE_CIR, CD_SAL_CIR,
                     CD_AVISO_CIRURGIA, VL_TEMPO_CIRURGIA, TP_AGENDAMENTO,
                     VL_TEMPO_LIMPEZA, SN_IMPRESSO)
                VALUES (DBAMV.SEQ_AGE_CIR.NEXTVAL, :ini, :fim, :sala, :aviso,
                        TRUNC(SYSDATE) + :minutos / 1440, 'M', TRUNC(SYSDATE), 'S')""",
                        {"ini": ini, "fim": fim, "sala": limpos["sala"],
                         "aviso": cd_aviso, "minutos": minutos})
        except Exception as e:
            con.rollback()
            texto = str(e).splitlines()[0]
            if any(c in texto for c in ("ORA-20001", "ORA-20002", "ORA-20003")):
                return None, (f"Horário ocupado: a sala não tem {minutos} min livres a partir de "
                              f"{ini:%d/%m/%Y %H:%M} no MV (já há cirurgia ou bloqueio). "
                              "Escolha outro horário ou sala.")
            return None, f"MV recusou a agenda da sala: {texto}"

        # 4b) Campos que o pacote exige na chamada, mas que nenhum aviso da tela
        # do MV nem do NEOH tem preenchidos: em 2.102 avisos de 60 dias, só os 4
        # do SGA tinham tipo de internação. O telefone fica num campo só, com o
        # DDD, como a tela grava. A pré-internação criada pela agenda herda o
        # tipo. O e-mail FICA: a equipe usa o do aviso para falar com o paciente.
        cur.execute("""UPDATE DBAMV.AVISO_CIRURGIA
                          SET CD_TIPO_INTERNACAO = NULL,
                              NR_TELEFONE_CONTATO = NR_DDD_TELEFONE_CONTATO || NR_TELEFONE_CONTATO,
                              NR_DDD_TELEFONE_CONTATO = NULL
                        WHERE CD_AVISO_CIRURGIA = :a""", {"a": cd_aviso})
        cur.execute("UPDATE DBAMV.RES_LEI SET CD_TIPO_INTERNACAO = NULL WHERE CD_AVISO_CIRURGIA = :a",
                    {"a": cd_aviso})

        # 4c) Guia do aviso (Central de Guias), como o NEOH cria -------------
        garantir_guia(cur, cd_aviso)

        # 5) Cópia das cirurgias previstas (configuração do FSCC) -------------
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
                         "POBSERVAO_CANCELAMENTO": (observacao or "")[:80] or None,  # DS_MOTIVO_CANCELAMENTO tem 80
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


def alterar_convenio(cd_aviso, cd_convenio, cd_paciente=None, cd_con_pla=None):
    """Troca o convênio de um aviso ainda AGENDADO (o convênio da guia foi editado no SGA).

    O MV não tem rotina de alteração no pacote do aviso (só insere, transfere e
    cancela), então a troca é feita nas mesmas colunas que a tela do MV grava:

      CIRURGIA_AVISO   CD_CONVENIO, CD_CON_PLA e DS_CON_PLA de cada procedimento
                       que estava no convênio antigo — item lançado como
                       Particular continua Particular;
      GUIA             CD_CONVENIO das guias de procedimento do aviso.

    Os gatilhos do MV (guia do aviso, log) rodam como numa edição pela tela.
    Só aviso com situação 'G' (agendado): realizado ou cancelado não muda.
    Devolve (alterou: bool, erro: str|None).
    """
    if not gravacao_habilitada():
        return False, "Gravação no MV desligada (SGC_AVISO_CIRURGIA_MV=0)."
    try:
        cd_aviso, cd_convenio = int(cd_aviso), int(cd_convenio)
    except (TypeError, ValueError):
        return False, "Aviso ou convênio inválido."
    atual = _fetch("""SELECT a.TP_SITUACAO, a.CD_PACIENTE,
                             (SELECT MAX(ca.CD_CONVENIO) FROM DBAMV.CIRURGIA_AVISO ca
                               WHERE ca.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA AND ca.SN_PRINCIPAL = 'S') CONV
                        FROM DBAMV.AVISO_CIRURGIA a WHERE a.CD_AVISO_CIRURGIA = :a""", {"a": cd_aviso})
    if not atual:
        return False, f"Aviso {cd_aviso} não encontrado no MV."
    atual = atual[0]
    if atual["TP_SITUACAO"] != "G":
        return False, f"O aviso {cd_aviso} não está agendado no MV (situação {atual['TP_SITUACAO']}); o convênio não foi trocado lá."
    antigo = atual["CONV"]
    if antigo == cd_convenio:
        return False, None
    plano = _plano(cd_convenio, cd_paciente or atual["CD_PACIENTE"], cd_con_pla)
    if plano is None:
        return False, f"O convênio {cd_convenio} não tem plano no MV."
    ds = _fetch("SELECT DS_CON_PLA FROM DBAMV.CON_PLA WHERE CD_CONVENIO = :c AND CD_CON_PLA = :p",
                {"c": cd_convenio, "p": plano})
    ds_plano = ds[0]["DS_CON_PLA"] if ds else None
    try:
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return False, f"Sem conexão com o MV: {e}"
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        cur.execute("""UPDATE DBAMV.CIRURGIA_AVISO
                          SET CD_CONVENIO = :c, CD_CON_PLA = :p, DS_CON_PLA = :ds
                        WHERE CD_AVISO_CIRURGIA = :a AND (CD_CONVENIO = :antigo OR :antigo IS NULL)""",
                    {"c": cd_convenio, "p": plano, "ds": ds_plano, "a": cd_aviso, "antigo": antigo})
        itens = cur.rowcount
        cur.execute("""UPDATE DBAMV.GUIA SET CD_CONVENIO = :c
                        WHERE CD_AVISO_CIRURGIA = :a AND TP_GUIA = 'P'
                          AND (CD_CONVENIO = :antigo OR :antigo IS NULL)""",
                    {"c": cd_convenio, "a": cd_aviso, "antigo": antigo})
        con.commit()
        return itens > 0, None
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return False, f"O MV recusou a troca do convênio: {str(e).splitlines()[0]}"
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass
