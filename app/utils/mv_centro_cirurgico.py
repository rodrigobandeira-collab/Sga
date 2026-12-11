"""Centro cirúrgico do dia: a cirurgia do aviso até a realização, pelo SGA.

Mapa do que o MV precisa em cada passo (levantado em 19/10/2026 nas tabelas,
gatilhos e rotinas do MV de produção e conferido no de homologação):

ADMITIR (gerar o atendimento)
  Rotina oficial do MV: DBAMV.FNC_INSERE_ATENDIME — a mesma API que as
  integrações usam (grava ATENDIME, a carteira do paciente e, em convênio, a
  guia ambulatorial). O perfil dos atendimentos de oftalmologia com aviso
  realizado nos últimos 60 dias é sempre: tipo 'E' (externo), origem 22
  OFTALMOLOGIA, local do procedimento 5, tipo de internação 16 (OF ||
  OFTALMOLOGIA), especialidade 42 — é o que o SGA manda. Exige: paciente
  cadastrado (CD_PACIENTE no aviso), convênio e plano, cirurgião com
  especialidade principal. O procedimento (CD_PRO_INT) é o PRO_FAT do
  procedimento principal do aviso.

VINCULAR (aviso ↔ atendimento)
  É só AVISO_CIRURGIA.CD_ATENDIMENTO. O resto é dos gatilhos do MV:
    TRG_AVI_CIR_GUIA         leva a guia do aviso para o atendimento
                              (paciente, convênio, CD_ATENDIMENTO);
    TRG_AVI_CIR_UPD_MOV_CEN_CIR  põe o paciente no painel do centro cirúrgico
                              ("Paciente em transporte").
  É exatamente o que o NEOH grava ao vincular (UPDATE aviso/guia).

CONFIRMAR (paciente chegou ao centro cirúrgico)
  Painel do centro cirúrgico: nova linha em MOV_CENTRO_CIRURGICO (e no
  LOG_MOV_CENTRO_CIRURGICO), status 3 "Paciente no Centro Cirurgico" — como o
  gatilho faz para o status 2.

REALIZAR (marcar a cirurgia como realizada)
  AVISO_CIRURGIA: TP_SITUACAO 'R', DT_REALIZACAO, horários (início/fim de
  cirurgia, saída de sala), CD_USUARIO_CONFIRMA e DT_CONFIRMACAO — os mesmos
  campos que a confirmação do MV preenche. O gatilho TRG_AVI_CIR_A_UPD exige o
  atendimento e baixa o estoque da sala; TRG_IMVW_OUT_AVISO_CIR_FIM avisa o NEOH.
  O que o SGA NÃO faz: lançar o procedimento na conta. Na tela do MV esse
  lançamento sai do formulário (não há rotina no banco para o ambulatório), e
  refazer cobrança por fora é o tipo de coisa que já custou caro aqui (repasse
  duplicado). Por isso a realização só é feita quando o procedimento já está
  na conta do atendimento (a recepção lança na admissão, como no 39889); sem
  isso o SGA recusa e diz o que falta.

Autor: a matrícula do MV do recepcionista (app/utils/recepcionistas.py),
posta em PKG_MV_VARIAVEIS e em CD_USUARIO_CONFIRMA / CD_USUARIO_OPERACAO.

Gravação: trava SGC_CENTRO_CIRURGICO_MV (0 = simula: roda tudo no MV e desfaz
no fim, mostrando o resultado). Em modo treinamento grava sempre.
"""
import os
from datetime import datetime, timedelta

ESPECIALIDADE_OFTALMO = 42
ORIGEM_OFTALMO = int(os.getenv("SGC_CC_ORI_ATE", "22"))
LOCAL_PROCED = int(os.getenv("SGC_CC_LOC_PROCED", "5"))
TIPO_INTERNACAO = int(os.getenv("SGC_CC_TIPO_INTERNACAO", "16"))
STATUS_NO_CENTRO = 3          # MOV: "Paciente no Centro Cirurgico"
SISTEMA = "SGA"

STATUS_MOV = {1: "Aguardando paciente", 2: "Paciente em transporte",
              3: "Paciente no centro cirúrgico", 4: "Fora de sala", 5: "Em sala",
              6: "Início anestesia", 7: "Início cirurgia", 8: "Fim cirurgia",
              9: "Fim anestesia", 10: "RPA", 11: "Encaminhado ao leito"}


def gravacao_habilitada():
    from app.utils import mv_modo
    return mv_modo.escrita_liberada("SGC_CENTRO_CIRURGICO_MV")


def _fetch(sql, params=None):
    from conexao_mv import fetch_all
    return fetch_all(sql, params or {})


def _paralelo(consultas):
    """{nome: (sql, binds)} -> {nome: linhas}, as consultas ao mesmo tempo.

    Cada ida ao MV custa ~80 ms só de rede (o banco está na nuvem da MV), e a
    tela do dia fazia dez em fila: ~1 s antes de desenhar. Consultas que não
    dependem uma da outra vão juntas, cada uma numa conexão do pool.

    O modo treinamento escolhe o MV pela sessão da requisição: a thread de
    trabalho recebe uma cópia do contexto, senão leria a produção.
    """
    from concurrent.futures import ThreadPoolExecutor
    from flask import copy_current_request_context, has_request_context
    if len(consultas) <= 1:
        return {k: _fetch(sql, b) for k, (sql, b) in consultas.items()}

    def tarefa(sql, b):
        def rodar():
            return _fetch(sql, b)
        return copy_current_request_context(rodar) if has_request_context() else rodar

    with ThreadPoolExecutor(max_workers=min(len(consultas), 5)) as exe:
        futuros = {k: exe.submit(tarefa(sql, b)) for k, (sql, b) in consultas.items()}
        return {k: f.result() for k, f in futuros.items()}


def _binds(prefixo, valores):
    b = {f"{prefixo}{i}": v for i, v in enumerate(valores)}
    return b, ", ".join(f":{k}" for k in b)


# ----------------------------------------------------------------------------
# Leitura: as cirurgias do dia com tudo do paciente
# ----------------------------------------------------------------------------
def dia(data, especialidade=ESPECIALIDADE_OFTALMO):
    """Cirurgias do dia (agendadas e realizadas), por horário, com o mapa completo."""
    from app.utils import mv_cirurgia_mapa
    linhas = mv_cirurgia_mapa.avisos(data, data, situacoes=("G", "R"), especialidade=especialidade)
    if not linhas:
        return []
    cods = [r["COD"] for r in linhas]
    b, ph = _binds("a", cods)

    r1 = _paralelo({
        "det": (f"""
        SELECT a.CD_AVISO_CIRURGIA COD, a.CD_PACIENTE, a.CD_ATENDIMENTO, a.TP_SITUACAO,
               a.DT_REALIZACAO, a.DT_INICIO_CIRURGIA, a.DT_FIM_CIRURGIA, a.DT_SAIDA_SAL_CIR,
               a.DT_CONFIRMACAO, a.CD_USUARIO_CONFIRMA, a.SN_AMBULATORIAL, a.CD_CID,
               p.NM_PACIENTE PAC_NOME, p.DT_NASCIMENTO, p.TP_SEXO, p.NR_CPF,
               p.NR_DDD_CELULAR, p.NR_CELULAR, p.NR_DDD_FONE, p.NR_FONE, p.NM_MAE
          FROM DBAMV.AVISO_CIRURGIA a
          LEFT JOIN DBAMV.PACIENTE p ON p.CD_PACIENTE = a.CD_PACIENTE
         WHERE a.CD_AVISO_CIRURGIA IN ({ph})""", b),
        "procs": (f"""
        SELECT ca.CD_AVISO_CIRURGIA COD, ca.CD_CIRURGIA, ca.SN_PRINCIPAL, ca.DS_LATERALIDADE LADO,
               ca.CD_CONVENIO, ca.CD_CON_PLA, ca.DS_CON_PLA, c.DS_CIRURGIA, c.CD_PRO_FAT,
               cv.TP_CONVENIO
          FROM DBAMV.CIRURGIA_AVISO ca
          LEFT JOIN DBAMV.CIRURGIA c ON c.CD_CIRURGIA = ca.CD_CIRURGIA
          LEFT JOIN DBAMV.CONVENIO cv ON cv.CD_CONVENIO = ca.CD_CONVENIO
         WHERE ca.CD_AVISO_CIRURGIA IN ({ph})
         ORDER BY ca.SN_PRINCIPAL DESC, ca.CD_CIRURGIA_AVISO""", b),
        "cirurgiao": (f"""
        SELECT pa.CD_AVISO_CIRURGIA COD, MIN(pa.CD_PRESTADOR) CD_PRESTADOR
          FROM DBAMV.PRESTADOR_AVISO pa
         WHERE pa.CD_AVISO_CIRURGIA IN ({ph}) AND pa.CD_ATI_MED = '01' AND pa.SN_PRINCIPAL = 'S'
         GROUP BY pa.CD_AVISO_CIRURGIA""", b),
        "guias": (f"""
        SELECT g.CD_AVISO_CIRURGIA COD, g.CD_GUIA, g.NR_GUIA, g.CD_SENHA, g.TP_SITUACAO,
               g.DT_VALIDADE, g.CD_ATENDIMENTO
          FROM DBAMV.GUIA g WHERE g.CD_AVISO_CIRURGIA IN ({ph}) ORDER BY g.CD_GUIA""", b),
        "mov": (f"""
        SELECT m.CD_AVISO_CIRURGIA COD, m.CD_STATUS_CENTRO_CIRURGICO ST, m.DT_INCLUSAO
          FROM DBAMV.MOV_CENTRO_CIRURGICO m
         WHERE m.CD_AVISO_CIRURGIA IN ({ph}) ORDER BY m.DT_INCLUSAO""", b),
    })
    det = {r["COD"]: r for r in r1["det"]}
    procs = {}
    for r in r1["procs"]:
        procs.setdefault(r["COD"], []).append(r)
    cirurgiao = {r["COD"]: r for r in r1["cirurgiao"]}
    guias = {}
    for r in r1["guias"]:
        guias.setdefault(r["COD"], r)
    mov = {}
    for r in r1["mov"]:
        mov[r["COD"]] = r                      # fica a última

    # Segunda leva: depende dos pacientes e atendimentos lidos acima.
    pacientes = sorted({d["CD_PACIENTE"] for d in det.values() if d.get("CD_PACIENTE")})
    atds = sorted({d["CD_ATENDIMENTO"] for d in det.values() if d.get("CD_ATENDIMENTO")})
    segunda = {}
    if pacientes:
        bp, php = _binds("p", pacientes)
        segunda["carteiras"] = (f"""
            SELECT CD_PACIENTE, CD_CONVENIO, CD_CON_PLA, NR_CARTEIRA, DT_VALIDADE
              FROM DBAMV.CARTEIRA WHERE CD_PACIENTE IN ({php}) AND NVL(SN_CARTEIRA_ATIVO, 'S') = 'S'""", bp)
        segunda["atend_dia"] = (f"""
            SELECT t.CD_ATENDIMENTO, t.CD_PACIENTE, t.TP_ATENDIMENTO, t.HR_ATENDIMENTO, t.DT_ALTA,
                   t.CD_CONVENIO, t.NM_USUARIO,
                   (SELECT MIN(x.CD_AVISO_CIRURGIA) FROM DBAMV.AVISO_CIRURGIA x
                     WHERE x.CD_ATENDIMENTO = t.CD_ATENDIMENTO) AVISO
              FROM DBAMV.ATENDIME t
             WHERE t.CD_PACIENTE IN ({php}) AND t.DT_ATENDIMENTO = TRUNC(:d)
             ORDER BY t.HR_ATENDIMENTO""", {**bp, "d": data})
    if atds:
        ba, pha = _binds("t", atds)
        segunda["contas"] = (f"""
            SELECT i.CD_ATENDIMENTO, i.CD_PRO_FAT FROM DBAMV.ITREG_AMB i
             WHERE i.CD_ATENDIMENTO IN ({pha})""", ba)
        # Alta do atendimento (hospitalar e médica): a tela cobra quando a cirurgia já passou
        segunda["altas"] = (f"""
            SELECT t.CD_ATENDIMENTO, NVL(t.HR_ALTA, t.DT_ALTA) ALTA, t.NM_USUARIO_ALTA,
                   NVL(t.HR_ALTA_MEDICA, t.DT_ALTA_MEDICA) ALTA_MEDICA, m.DS_MOT_ALT
              FROM DBAMV.ATENDIME t
              LEFT JOIN DBAMV.MOT_ALT m ON m.CD_MOT_ALT = t.CD_MOT_ALT
             WHERE t.CD_ATENDIMENTO IN ({pha})""", ba)
    r2 = _paralelo(segunda)
    carteiras, atend_dia, contas = {}, {}, {}
    for r in r2.get("carteiras", []):
        carteiras.setdefault((r["CD_PACIENTE"], r["CD_CONVENIO"]), []).append(r)
    for r in r2.get("atend_dia", []):
        atend_dia.setdefault(r["CD_PACIENTE"], []).append(r)
    for r in r2.get("contas", []):
        contas.setdefault(r["CD_ATENDIMENTO"], set()).add(str(r["CD_PRO_FAT"]).strip())
    altas = {r["CD_ATENDIMENTO"]: r for r in r2.get("altas", [])}

    saida = []
    for r in linhas:
        d = det.get(r["COD"], {})
        ps = procs.get(r["COD"], [])
        princ = ps[0] if ps else {}
        g = guias.get(r["COD"]) or {}
        m = mov.get(r["COD"]) or {}
        cdpac = d.get("CD_PACIENTE")
        cart = carteiras.get((cdpac, princ.get("CD_CONVENIO"))) or []
        cart = sorted(cart, key=lambda c: (c["CD_CON_PLA"] != princ.get("CD_CON_PLA"),))
        atd = d.get("CD_ATENDIMENTO")
        candidatos = [a for a in atend_dia.get(cdpac, []) if not a["AVISO"] and not a["DT_ALTA"]]
        conta = contas.get(atd, set())
        pro_fats = [str(p["CD_PRO_FAT"]).strip() for p in ps if p.get("CD_PRO_FAT")]
        fone = "".join(str(x or "") for x in (d.get("NR_DDD_CELULAR"), d.get("NR_CELULAR"))) or \
               "".join(str(x or "") for x in (d.get("NR_DDD_FONE"), d.get("NR_FONE")))
        item = {
            "aviso": r["COD"], "inicio": r["INICIO"], "fim": r.get("AGENDA_FIM"),
            "sala": r.get("SALA_NOME"), "situacao": d.get("TP_SITUACAO") or r.get("SITUACAO"),
            "paciente": r.get("PACIENTE"), "cd_paciente": cdpac,
            "nascimento": d.get("DT_NASCIMENTO"), "sexo": d.get("TP_SEXO"), "cpf": d.get("NR_CPF"),
            "telefone": fone, "mae": d.get("NM_MAE"),
            "cirurgiao": r.get("CIRURGIAO"), "crm": r.get("CRM"),
            "cd_cirurgiao": (cirurgiao.get(r["COD"]) or {}).get("CD_PRESTADOR"),
            "anestesista": r.get("ANESTESISTA"),
            "convenio": r.get("CONVENIO"), "cd_convenio": princ.get("CD_CONVENIO"),
            "cd_con_pla": princ.get("CD_CON_PLA"), "plano": princ.get("DS_CON_PLA"),
            # convênio particular no MV (TP_CONVENIO 'P': Particular, Cortesia, Catarata para todos…):
            # não tem carteira nem guia/senha de operadora
            "particular": princ.get("TP_CONVENIO") == "P",
            "carteira": cart[0]["NR_CARTEIRA"] if cart else None,
            "carteira_validade": cart[0]["DT_VALIDADE"] if cart else None,
            "procedimentos": [{"nome": p["DS_CIRURGIA"], "pro_fat": p["CD_PRO_FAT"],
                               "lado": {"D": "OD", "E": "OE", "B": "AO"}.get(p["LADO"] or "", "")}
                              for p in ps],
            "pro_fat_principal": pro_fats[0] if pro_fats else None,
            "cid": d.get("CD_CID"), "obs": r.get("OBS"),
            "guia": g.get("CD_GUIA"), "guia_nr": g.get("NR_GUIA"), "guia_senha": g.get("CD_SENHA"),
            "guia_situacao": g.get("TP_SITUACAO"), "guia_validade": g.get("DT_VALIDADE"),
            "atendimento": atd, "candidatos": candidatos,
            "mov_status": m.get("ST"), "mov_nome": STATUS_MOV.get(m.get("ST")) if m else None,
            "realizada_em": d.get("DT_REALIZACAO"), "confirmada_por": d.get("CD_USUARIO_CONFIRMA"),
            "proc_na_conta": bool(conta and (set(pro_fats) & conta)),
            "alta": (altas.get(atd) or {}).get("ALTA"),
            "alta_por": (altas.get(atd) or {}).get("NM_USUARIO_ALTA"),
            "alta_motivo": (altas.get(atd) or {}).get("DS_MOT_ALT"),
            "alta_medica": (altas.get(atd) or {}).get("ALTA_MEDICA"),
        }
        item["pendencias"] = _pendencias(item)
        item["bloqueio_admitir"] = _bloqueio_admitir(item)
        item["acoes"] = _acoes(item)
        saida.append(item)
    return saida


def _pendencias(c):
    """O que falta para cada passo — a tela mostra antes de a pessoa clicar."""
    p = []
    if not c["cd_paciente"]:
        p.append("Paciente sem cadastro no MV (aviso só com o nome).")
    if not c["cd_convenio"] or not c["cd_con_pla"]:
        p.append("Aviso sem convênio/plano no procedimento.")
    if not c["cd_cirurgiao"]:
        p.append("Aviso sem cirurgião principal.")
    if not c["pro_fat_principal"]:
        p.append("Procedimento sem código de faturamento (PRO_FAT).")
    if not c.get("particular"):
        if c["guia"] and not c["guia_senha"]:
            p.append("Guia sem senha de autorização.")
        if not c["carteira"]:
            p.append("Paciente sem carteira ativa desse convênio.")
    if c["atendimento"] and not c["proc_na_conta"] and c["situacao"] != "R":
        p.append("Procedimento ainda não lançado na conta do atendimento.")
    return p


def _bloqueio_admitir(c):
    """Pendência que impede gerar o atendimento (a mesma que admitir() recusa), ou None."""
    for p in c["pendencias"]:
        # "sem cadastro" não trava: o modal do Admitir pede o cadastro do paciente.
        if "sem convênio" in p or "sem cirurgião" in p or "PRO_FAT" in p:
            return p
    return None


def _acoes(c):
    sit, atd = c["situacao"], c["atendimento"]
    return {
        "admitir": sit == "G" and not atd and not _bloqueio_admitir(c),
        "vincular": sit == "G" and not atd and bool(c["candidatos"]),
        "confirmar": sit == "G" and bool(atd) and (c["mov_status"] or 0) < STATUS_NO_CENTRO,
        "realizar": sit == "G" and bool(atd),
    }


# ----------------------------------------------------------------------------
# Gravação
# ----------------------------------------------------------------------------
def _executar(trabalho, descricao, usuario_mv):
    """Roda `trabalho(cur, oracledb)` numa transação do MV.

    Gravação desligada: roda igual e desfaz no fim — a pessoa vê o resultado
    real do MV (número do atendimento, erro de convênio…) sem nada ficar gravado.
    """
    import oracledb
    from conexao_mv import get_mv_connection
    grava = gravacao_habilitada()
    if not (usuario_mv or "").strip():
        return None, "Usuário do MV não informado (cadastro de recepcionista)."
    try:
        con = get_mv_connection()
    except Exception as e:
        return None, f"Sem conexão com o MV: {e}"
    cur = con.cursor()
    usuario_antes = None
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        # O MV registra como autor quem está aqui (ATENDIME.NM_USUARIO usa
        # PKG_MV_VARIAVEIS; sem isso sairia o usuário do banco, DBAMV).
        cur.execute("SELECT DBAMV.PKG_MV_VARIAVEIS.FNC_GET_USUARIO FROM DUAL")
        usuario_antes = cur.fetchone()[0]
        cur.callproc("DBAMV.PKG_MV_VARIAVEIS.PRC_SET_USUARIO", [usuario_mv])
        res, erro = trabalho(cur, oracledb)
        if erro:
            con.rollback()
            return None, erro
        if grava:
            con.commit()
            return {"gravado": True, "texto": descricao(res)}, None
        con.rollback()
        return {"gravado": False,
                "texto": descricao(res) + " — SIMULAÇÃO: o MV aceitou, mas nada foi gravado "
                                          "(SGC_CENTRO_CIRURGICO_MV=0)."}, None
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return None, f"O MV recusou: {_msg_oracle(e)}"
    finally:
        # A conexão volta para o pool: sem isso a próxima gravação do SGA que
        # pegasse esta sessão sairia no MV em nome deste recepcionista.
        try:
            if usuario_antes is not None:
                cur.callproc("DBAMV.PKG_MV_VARIAVEIS.PRC_SET_USUARIO", [usuario_antes])
        except Exception:
            pass
        try:
            cur.close(); con.close()
        except Exception:
            pass


def _msg_oracle(e):
    texto = str(e).splitlines()[0]
    if "ORA-2" in texto and ":" in texto:          # erro de regra do MV: só a mensagem
        texto = texto.split(":", 1)[1].strip()
    return texto


def _carregar(cur, cd_aviso):
    lista = [c for c in dia_do_aviso(cur, cd_aviso)]
    return lista[0] if lista else None


def dia_do_aviso(cur, cd_aviso):
    """O item da tela para um aviso, relido do MV na hora da ação."""
    cur.execute("""SELECT NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO) FROM DBAMV.AVISO_CIRURGIA a
                     LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
                    WHERE a.CD_AVISO_CIRURGIA = :a""", {"a": int(cd_aviso)})
    r = cur.fetchone()
    if not r or not r[0]:
        return []
    return [c for c in dia(r[0].date(), especialidade=None) if c["aviso"] == int(cd_aviso)]


def _vincular(cur, cd_aviso, cd_atendimento):
    # Atendimento externo só aceita guia de procedimento ('P'). Aviso
    # ambulatorial com guia de internação ('I', ainda sem atendimento) é recusado
    # pelo MV ("Tipo da Guia (I) incompativel com o atendimento") — a guia passa a
    # 'P', que é o tipo dos 450 avisos ambulatoriais com atendimento externo dos
    # últimos 45 dias, e o que o próprio gatilho do MV faz em outros casos.
    cur.execute("SELECT TP_ATENDIMENTO FROM DBAMV.ATENDIME WHERE CD_ATENDIMENTO = :t",
                {"t": int(cd_atendimento)})
    tipo = (cur.fetchone() or [None])[0]
    # 18/11/2026: a conversão valia só para aviso marcado ambulatorial; aviso
    # com SN_AMBULATORIAL = 'N' (ex.: SUS OCI, aviso 25791) caía no mesmo erro.
    # Vale para todo aviso que recebe atendimento externo — é o que a recepção
    # já fez nos 32 avisos não ambulatoriais com atendimento 'E' em 60 dias
    # (todos com guia 'P'). Guia 'C' e 'R' também são recusadas pelo
    # TRG_GUIA_AJUSTA_CAMPOS em atendimento 'E'; a de OPME ('O') fica como está.
    if tipo == "E":
        cur.execute("""UPDATE DBAMV.GUIA SET TP_GUIA = 'P'
                        WHERE CD_AVISO_CIRURGIA = :a AND TP_GUIA IN ('I', 'C', 'R')
                          AND CD_ATENDIMENTO IS NULL""",
                    {"a": int(cd_aviso)})
    cur.execute("UPDATE DBAMV.AVISO_CIRURGIA SET CD_ATENDIMENTO = :t WHERE CD_AVISO_CIRURGIA = :a "
                "AND CD_ATENDIMENTO IS NULL", {"t": int(cd_atendimento), "a": int(cd_aviso)})
    if cur.rowcount != 1:
        return "O aviso já tem atendimento (alguém vinculou antes)."
    # O atendimento passa a apontar para a guia do aviso, como nos feitos pela recepção.
    cur.execute("""UPDATE DBAMV.ATENDIME t SET CD_GUIA = (SELECT MIN(g.CD_GUIA) FROM DBAMV.GUIA g
                                                          WHERE g.CD_AVISO_CIRURGIA = :a)
                    WHERE t.CD_ATENDIMENTO = :t AND t.CD_GUIA IS NULL""",
                {"a": int(cd_aviso), "t": int(cd_atendimento)})
    return None


def buscar_pacientes(termo, cd_convenio=None, limite=15):
    """Cadastros do MV para vincular ao aviso: por prontuário, CPF ou nome.

    Nome: cada palavra precisa começar uma palavra do nome (MARIA LUCIA OLIVEIRA
    acha MARIA LUCIA MARINHO DE OLIVEIRA). Vem a carteira ativa do convênio do aviso, para o
    modal do Admitir já preencher.
    """
    termo = " ".join((termo or "").upper().split())
    so_dig = "".join(ch for ch in termo if ch.isdigit())
    b = {"conv": int(cd_convenio) if cd_convenio else None, "lim": int(limite)}
    if so_dig and len(so_dig) == len(termo.replace(".", "").replace("-", "").replace(" ", "")):
        if len(so_dig) == 11:
            filtro = "(p.NR_CPF = :cpf OR p.CD_PACIENTE = :cod)"
            b.update(cpf=so_dig, cod=int(so_dig))
        else:
            filtro = "p.CD_PACIENTE = :cod"
            b["cod"] = int(so_dig)
    else:
        palavras = [w for w in termo.split() if len(w) > 1 and w not in ("DE", "DA", "DO", "DAS", "DOS", "E")][:6]
        if not palavras:
            return []
        # Começo de palavra: LUCIA não traz GERLUCIA.
        filtro = " AND ".join(f"(' ' || p.NM_PACIENTE) LIKE :w{i}" for i in range(len(palavras)))
        b.update({f"w{i}": f"% {w}%" for i, w in enumerate(palavras)})
    return [{
        "cd_paciente": r["CD_PACIENTE"], "nome": r["NM_PACIENTE"],
        "nascimento": r["DT_NASCIMENTO"].strftime("%d/%m/%Y") if r["DT_NASCIMENTO"] else None,
        "sexo": r["TP_SEXO"], "cpf": r["NR_CPF"], "mae": r["NM_MAE"],
        "telefone": "".join(str(x or "") for x in (r["NR_DDD_CELULAR"], r["NR_CELULAR"])) or None,
        "carteira": r["NR_CARTEIRA"],
        "carteira_validade": r["DT_VALIDADE"].strftime("%Y-%m-%d") if r["DT_VALIDADE"] else None,
    } for r in _fetch(f"""
        SELECT p.CD_PACIENTE, p.NM_PACIENTE, p.DT_NASCIMENTO, p.TP_SEXO, p.NR_CPF, p.NM_MAE,
               p.NR_DDD_CELULAR, p.NR_CELULAR, c.NR_CARTEIRA, c.DT_VALIDADE
          FROM DBAMV.PACIENTE p
          LEFT JOIN (SELECT CD_PACIENTE, MAX(NR_CARTEIRA) NR_CARTEIRA, MAX(DT_VALIDADE) DT_VALIDADE
                       FROM DBAMV.CARTEIRA
                      WHERE CD_CONVENIO = :conv AND NVL(SN_CARTEIRA_ATIVO, 'S') = 'S'
                      GROUP BY CD_PACIENTE) c ON c.CD_PACIENTE = p.CD_PACIENTE
         WHERE {filtro}
         ORDER BY p.NM_PACIENTE, p.DT_NASCIMENTO
         FETCH FIRST :lim ROWS ONLY""", b)]


def _vincular_paciente(cur, cd_aviso, cd_paciente):
    """Põe o cadastro do paciente no aviso feito só com o nome.

    Só antes do atendimento: depois dele, o próprio MV (TRG_AVI_CIR_UPD_CD_PACIENTE)
    copia o paciente do atendimento para o aviso. A guia do aviso e o painel do
    centro cirúrgico também guardam o paciente e vão junto.
    """
    cur.execute("SELECT NM_PACIENTE FROM DBAMV.PACIENTE WHERE CD_PACIENTE = :p", {"p": int(cd_paciente)})
    r = cur.fetchone()
    if not r:
        return f"Prontuário {cd_paciente} não existe no MV."
    cur.execute("""UPDATE DBAMV.AVISO_CIRURGIA SET CD_PACIENTE = :p, NM_PACIENTE = :n
                    WHERE CD_AVISO_CIRURGIA = :a AND CD_ATENDIMENTO IS NULL""",
                {"p": int(cd_paciente), "n": r[0], "a": int(cd_aviso)})
    if cur.rowcount != 1:
        return "O aviso já tem atendimento: o paciente vem do atendimento."
    cur.execute("""UPDATE DBAMV.GUIA SET CD_PACIENTE = :p
                    WHERE CD_AVISO_CIRURGIA = :a AND CD_ATENDIMENTO IS NULL""",
                {"p": int(cd_paciente), "a": int(cd_aviso)})
    cur.execute("""UPDATE DBAMV.MOV_CENTRO_CIRURGICO SET CD_PACIENTE = :p
                    WHERE CD_AVISO_CIRURGIA = :a AND CD_ATENDIMENTO IS NULL""",
                {"p": int(cd_paciente), "a": int(cd_aviso)})
    return None


def vincular_paciente(cd_aviso, cd_paciente, usuario_mv):
    def trabalho(cur, oracledb):
        c = _carregar(cur, cd_aviso)
        if not c:
            return None, "Aviso não encontrado."
        if c["atendimento"] or c["situacao"] != "G":
            return None, "Só dá para trocar o paciente de aviso agendado e ainda sem atendimento."
        return int(cd_paciente), _vincular_paciente(cur, cd_aviso, cd_paciente)

    return _executar(trabalho, lambda p: f"Aviso {cd_aviso} vinculado ao prontuário {p}", usuario_mv)


def admitir(cd_aviso, usuario_mv, dados=None):
    """Gera o atendimento externo de oftalmologia e vincula ao aviso.

    `dados` traz o que a recepção digitou no card — carteira, validade, nº da
    guia e senha — e vale sobre o que o MV tem. Convênio que exige carteira
    recusa o atendimento sem ela ("É necessário informar o número da
    carteira"); a própria FNC_INSERE_ATENDIME grava a carteira nova no cadastro
    do paciente. Nº da guia e senha vão para a guia do aviso, que o vínculo leva
    ao atendimento.
    """
    dados = dados or {}

    def trabalho(cur, oracledb):
        c = _carregar(cur, cd_aviso)
        if not c:
            return None, "Aviso não encontrado."
        if _bloqueio_admitir(c):
            return None, _bloqueio_admitir(c)
        if not c["acoes"]["admitir"]:
            return None, "Este aviso já tem atendimento ou não está agendado."
        # Paciente escolhido no modal: entra no aviso antes do atendimento. A
        # carteira que o card tinha era do cadastro anterior (ou de nenhum).
        novo = dados.get("cd_paciente")
        if novo and int(novo) != (c["cd_paciente"] or 0):
            erro = _vincular_paciente(cur, cd_aviso, novo)
            if erro:
                return None, erro
            c["cd_paciente"], c["carteira"], c["carteira_validade"] = int(novo), None, None
        if not c["cd_paciente"]:
            return None, "Escolha o cadastro do paciente no MV antes de admitir."
        carteira = dados.get("carteira") or c["carteira"]
        validade = dados.get("validade") or (c["carteira_validade"] if carteira == c["carteira"] else None)
        senha = dados.get("senha") or c["guia_senha"]
        guia_nr = dados.get("guia_nr")
        if c["guia"] and ((guia_nr and guia_nr != c["guia_nr"]) or (senha and senha != c["guia_senha"])):
            cur.execute("""UPDATE DBAMV.GUIA SET NR_GUIA = NVL(:nr, NR_GUIA), CD_SENHA = NVL(:s, CD_SENHA)
                            WHERE CD_GUIA = :g""",
                        {"nr": guia_nr, "s": senha, "g": int(c["guia"])})
        atd = cur.callfunc("DBAMV.FNC_INSERE_ATENDIME", oracledb.NUMBER, keyword_parameters={
            "PSISTEMA": SISTEMA,
            "PCD_PRESTADOR": int(c["cd_cirurgiao"]),
            "PCD_PRO_INT": c["pro_fat_principal"],
            "PCD_PACIENTE": int(c["cd_paciente"]),
            "PCD_CONVENIO": int(c["cd_convenio"]),
            "PTP_ATENDIMENTO": "E",
            "PMAQUINA": SISTEMA,
            "PNR_SENHA": senha,
            "PCD_CON_PLA": int(c["cd_con_pla"]),
            "PNRCARTEIRA": carteira,
            "PDTVALIDADE": validade,
            "PCDMULTIEMPRESA": 1,
            "PCDORIATE": ORIGEM_OFTALMO,
            "PCD_CID": c["cid"],
            "PCDLOCPROCED": LOCAL_PROCED,
            "PCDTIPOINTERNACAO": TIPO_INTERNACAO,
        })
        atd = int(atd)
        erro = _vincular(cur, cd_aviso, atd)
        return atd, erro

    return _executar(trabalho, lambda atd: f"Atendimento {atd} gerado e vinculado ao aviso {cd_aviso}", usuario_mv)


def vincular(cd_aviso, cd_atendimento, usuario_mv):
    def trabalho(cur, oracledb):
        c = _carregar(cur, cd_aviso)
        if not c:
            return None, "Aviso não encontrado."
        if c["atendimento"]:
            return None, f"O aviso já está vinculado ao atendimento {c['atendimento']}."
        if int(cd_atendimento) not in {a["CD_ATENDIMENTO"] for a in c["candidatos"]}:
            return None, "Atendimento não é deste paciente no dia ou já tem aviso."
        return int(cd_atendimento), _vincular(cur, cd_aviso, cd_atendimento)

    return _executar(trabalho, lambda atd: f"Aviso {cd_aviso} vinculado ao atendimento {atd}", usuario_mv)


def confirmar(cd_aviso, usuario_mv):
    """Paciente no centro cirúrgico (painel do MV, status 3)."""
    def trabalho(cur, oracledb):
        c = _carregar(cur, cd_aviso)
        if not c:
            return None, "Aviso não encontrado."
        if not c["acoes"]["confirmar"]:
            return None, "Precisa de atendimento vinculado e ainda não estar no centro cirúrgico."
        cur.execute("""SELECT CD_SAL_CIR, CD_CIRURGIA, DH_CIRURGIA, CD_PACIENTE
                         FROM DBAMV.MOV_CENTRO_CIRURGICO WHERE CD_AVISO_CIRURGIA = :a
                        ORDER BY DT_INCLUSAO DESC FETCH FIRST 1 ROWS ONLY""", {"a": int(cd_aviso)})
        base = cur.fetchone()
        if not base:
            return None, "O aviso não está no painel do centro cirúrgico do MV."
        cur.execute("SELECT DBAMV.SEQ_MOV_CENTRO_CIRURGICO.NEXTVAL FROM DUAL")
        nid = cur.fetchone()[0]
        valores = {"id": nid, "a": int(cd_aviso), "pac": base[3], "atd": int(c["atendimento"]),
                   "sala": base[0], "cir": base[1], "st": STATUS_NO_CENTRO, "dh": base[2],
                   "usu": usuario_mv}
        cur.execute("""INSERT INTO DBAMV.MOV_CENTRO_CIRURGICO
                          (CD_MOV_CENTRO_CIRURGICO, CD_AVISO_CIRURGIA, CD_PACIENTE, CD_ATENDIMENTO,
                           CD_SAL_CIR, CD_CIRURGIA, CD_STATUS_CENTRO_CIRURGICO, DH_CIRURGIA,
                           DT_INCLUSAO, SN_FICHA_ANESTESICA, SN_TERMO_CONSENTIMENTO, SN_EM_ATRASO,
                           CD_MULTI_EMPRESA, CD_USUARIO_OPERACAO)
                       VALUES (:id, :a, :pac, :atd, :sala, :cir, :st, :dh, SYSDATE, 'N', 'N', 'N', 1, :usu)""",
                    valores)
        cur.execute("""INSERT INTO DBAMV.LOG_MOV_CENTRO_CIRURGICO
                          (CD_LOG_MOV_CENTRO_CIRURGICO, CD_MOV_CENTRO_CIRURGICO, CD_AVISO_CIRURGIA,
                           CD_PACIENTE, CD_ATENDIMENTO, CD_SAL_CIR, CD_CIRURGIA,
                           CD_STATUS_CENTRO_CIRURGICO, DH_CIRURGIA, DT_INCLUSAO,
                           SN_FICHA_ANESTESICA, SN_TERMO_CONSENTIMENTO, CD_MULTI_EMPRESA,
                           CD_USUARIO_OPERACAO)
                       VALUES (:id, :id, :a, :pac, :atd, :sala, :cir, :st, :dh, SYSDATE, 'N', 'N', 1, :usu)""",
                    valores)
        return None, None

    return _executar(trabalho, lambda _: f"Aviso {cd_aviso}: paciente no centro cirúrgico", usuario_mv)


def realizar(cd_aviso, usuario_mv, inicio=None, fim=None):
    """Marca a cirurgia como realizada (exige atendimento e procedimento na conta)."""
    def trabalho(cur, oracledb):
        c = _carregar(cur, cd_aviso)
        if not c:
            return None, "Aviso não encontrado."
        if not c["acoes"]["realizar"]:
            return None, "Precisa de atendimento vinculado e a cirurgia estar agendada."
        if not c["proc_na_conta"]:
            return None, ("O procedimento ainda não está na conta do atendimento "
                          f"{c['atendimento']}. Lance na conta pelo MV e marque a realização de novo.")
        ini = inicio or c["inicio"]
        fim_ = fim or (c["fim"] + timedelta(minutes=1) if c.get("fim") else ini + timedelta(minutes=30))
        if fim_ <= ini:
            return None, "O fim da cirurgia precisa ser depois do início."
        if ini > datetime.now() + timedelta(minutes=5):
            return None, "Não dá para marcar realização com início no futuro."
        cur.execute("""UPDATE DBAMV.AVISO_CIRURGIA
                          SET TP_SITUACAO = 'R', DT_REALIZACAO = :ini,
                              DT_INICIO_CIRURGIA = :ini, DT_FIM_CIRURGIA = :fim,
                              DT_SAIDA_SAL_CIR = :fim,
                              CD_USUARIO_CONFIRMA = :usu, DT_CONFIRMACAO = SYSDATE
                        WHERE CD_AVISO_CIRURGIA = :a AND TP_SITUACAO = 'G'""",
                    {"ini": ini, "fim": fim_, "usu": usuario_mv, "a": int(cd_aviso)})
        if cur.rowcount != 1:
            return None, "O aviso mudou de situação no MV; recarregue a tela."
        return (ini, fim_), None

    return _executar(trabalho, lambda r: f"Aviso {cd_aviso} realizado ({r[0]:%H:%M}–{r[1]:%H:%M})", usuario_mv)


def desfazer_admissao(cd_aviso, usuario_mv, motivo):
    """Volta o aviso para antes da admissão (paciente errado, admissão por engano).

    O MV não tem rotina de "cancelar atendimento": a tela do MV EXCLUI o
    atendimento (TRG_ATENDIME_B_DEL limpa MOV_PRESTADOR). Aqui:
      1. tira o "paciente no centro cirúrgico" que o Confirmar lançou (MOV status ≥ 3);
      2. desvincula o atendimento do aviso, da guia e do painel do centro cirúrgico;
      3. se o atendimento foi gerado pelo SGA (ATENDIME.CD_SISTEMA = 'SGA') e não
         tem nada lançado, exclui o atendimento — como a tela do MV faria.
    Atendimento da recepção (vinculado, não gerado aqui) só é desvinculado.
    Recusa: cirurgia já realizada, ou atendimento com conta lançada (ITREG_AMB /
    ITREG_FAT) — esse precisa ser estornado no próprio MV.
    """
    def trabalho(cur, oracledb):
        c = _carregar(cur, cd_aviso)
        if not c:
            return None, "Aviso não encontrado."
        atd = c.get("atendimento")
        if not atd:
            return None, "Este aviso não tem atendimento para desfazer."
        if c["situacao"] == "R":
            return None, "A cirurgia já está realizada no MV. Desfaça a realização no MV antes."
        atd = int(atd)
        cur.execute("""SELECT (SELECT COUNT(*) FROM DBAMV.ITREG_AMB WHERE CD_ATENDIMENTO = :t)
                            + (SELECT COUNT(*) FROM DBAMV.ITREG_FAT f JOIN DBAMV.REG_FAT r
                                 ON r.CD_REG_FAT = f.CD_REG_FAT WHERE r.CD_ATENDIMENTO = :t)
                         FROM DUAL""", {"t": atd})
        lanc = int(cur.fetchone()[0] or 0)
        cur.execute("SELECT CD_SISTEMA, CD_PACIENTE FROM DBAMV.ATENDIME WHERE CD_ATENDIMENTO = :t", {"t": atd})
        r = cur.fetchone()
        do_sga = bool(r and (r[0] or "").strip().upper() == SISTEMA)
        if lanc and do_sga:
            return None, (f"O atendimento {atd} já tem {lanc} lançamento(s) na conta. "
                          "Estorne a conta no MV antes de desfazer a admissão.")
        # 1. "No centro cirúrgico" lançado pelo Confirmar.
        cur.execute("""DELETE FROM DBAMV.MOV_CENTRO_CIRURGICO
                        WHERE CD_AVISO_CIRURGIA = :a AND CD_ATENDIMENTO = :t
                          AND CD_STATUS_CENTRO_CIRURGICO >= :st""",
                    {"a": int(cd_aviso), "t": atd, "st": STATUS_NO_CENTRO})
        # 2. Desvincula.
        cur.execute("UPDATE DBAMV.AVISO_CIRURGIA SET CD_ATENDIMENTO = NULL "
                    "WHERE CD_AVISO_CIRURGIA = :a AND CD_ATENDIMENTO = :t", {"a": int(cd_aviso), "t": atd})
        if cur.rowcount != 1:
            return None, "O aviso mudou no MV; recarregue a tela."
        cur.execute("UPDATE DBAMV.GUIA SET CD_ATENDIMENTO = NULL WHERE CD_AVISO_CIRURGIA = :a AND CD_ATENDIMENTO = :t",
                    {"a": int(cd_aviso), "t": atd})
        cur.execute("UPDATE DBAMV.MOV_CENTRO_CIRURGICO SET CD_ATENDIMENTO = NULL "
                    "WHERE CD_AVISO_CIRURGIA = :a AND CD_ATENDIMENTO = :t", {"a": int(cd_aviso), "t": atd})
        # 3. Exclui o atendimento gerado pelo SGA.
        excluido = False
        if do_sga:
            cur.execute("SELECT COUNT(*) FROM DBAMV.AVISO_CIRURGIA WHERE CD_ATENDIMENTO = :t", {"t": atd})
            if cur.fetchone()[0] == 0:
                cur.execute("UPDATE DBAMV.ATENDIME SET CD_GUIA = NULL WHERE CD_ATENDIMENTO = :t", {"t": atd})
                if gravacao_habilitada():
                    # A pasta parcial (SAME) criada na admissão precisa sair antes:
                    # o gatilho de exclusão do atendimento tenta apagá-la e a rotina
                    # dele faz COMMIT, o que dentro de gatilho dá ORA-04092. É o que
                    # a tela do MV faz. A rotina confirma (COMMIT) o desvínculo acima.
                    # Situação do atendimento (MOV_HOSP) que a FNC_INSERE_ATENDIME cria:
                    # sem gatilho, e a exclusão do atendimento a exige vazia.
                    cur.execute("DELETE FROM DBAMV.MOV_HOSP WHERE CD_ATENDIMENTO = :t", {"t": atd})
                    erro_pasta = cur.var(oracledb.STRING, 4000)
                    cur.callproc("DBAMV.PKG_MOVDOC_PASTA_PARCIAL.PRC_EXCLUI_PASTAS_ATENDIMENTO",
                                 [atd, "N", erro_pasta])
                    if erro_pasta.getvalue():
                        return None, f"O MV não deixou excluir a pasta do atendimento {atd}: {erro_pasta.getvalue()}"
                    try:
                        cur.execute("DELETE FROM DBAMV.ATENDIME WHERE CD_ATENDIMENTO = :t", {"t": atd})
                        excluido = cur.rowcount == 1
                    except Exception as e:
                        return None, (f"O atendimento {atd} foi desvinculado do aviso, mas o MV não deixou "
                                      f"excluí-lo ({_msg_oracle(e)}). Exclua o atendimento pelo MV.")
        return {"atd": atd, "excluido": excluido, "motivo": motivo}, None

    def descricao(r):
        return (f"Admissão desfeita no aviso {cd_aviso}: atendimento {r['atd']} "
                + ("excluído" if r["excluido"] else "desvinculado") + f". Motivo: {r['motivo']}")

    return _executar(trabalho, descricao, usuario_mv)
