"""Ações do mapa cirúrgico que GRAVAM no MV: trocar horário/sala, alterar
duração, suspender e cancelar.

DESLIGADO por padrão (SGC_MAPA_ESCRITA_MV=0). Desligado, cada ação valida tudo
e devolve o que faria, sem tocar no MV — a tela funciona ponta a ponta. Em modo
treinamento grava sempre (a base é de homologação), como o aviso de cirurgia.

Usa as rotinas do próprio MV sempre que existem:
  - trocar horário/sala e alterar duração: PKG_FSCC_AVISO_CIRURGIA.
    FNC_TRANSFERE_AVISO_CIRURGIA. Ela move a AGENDA (AGE_CIR), registra em
    TRANSFERENCIA_CIRURGIA e regera os horários livres das salas envolvidas.
    Alterar duração é uma transferência para o mesmo início e sala, com outro
    fim — é o que a tela do MV faz.
  - cancelar: FNC_CANCELA_AVISO_CIRURGIA.
  - suspender: o MV não tem rotina no pacote; a tela dele grava direto no
    aviso (TP_SITUACAO 'P' + SN_SUSPENSAO 'S' + motivo/usuário/data) e apaga
    a agenda — 255 de 255 suspensos pendentes estão sem AGE_CIR. Fazemos o mesmo.
Nenhuma rotina dá COMMIT: tudo vai numa transação, desfeita a qualquer erro.
"""
import re
from datetime import datetime, timedelta

MOTIVO_TRANSF_PADRAO = 12      # "TRANSFERENCIA DE SALA OU HORARIO" (SN_DEFAULT='S')


def gravacao_habilitada():
    from app.utils import mv_modo
    return mv_modo.escrita_liberada("SGC_MAPA_ESCRITA_MV")


def _fetch(sql, params=None):
    try:
        from conexao_mv import fetch_all
        return fetch_all(sql, params or {})
    except Exception as e:
        print(f"[MV_MAPA_ACOES] {str(e).splitlines()[0]}")
        return []


def _usuario_mv():
    from app.utils import mv_aviso_cirurgia
    return mv_aviso_cirurgia._usuario_mv()


def motivos():
    """Listas dos selects das ações (só ativos)."""
    return {
        "transferencia": [{"cod": r["COD"], "nome": r["NOME"]} for r in _fetch(
            """SELECT CD_MOT_TRANSFERENCIA COD, DS_MOT_TRANSFERENCIA NOME, SN_DEFAULT
                 FROM DBAMV.MOT_TRANSFERENCIA ORDER BY DS_MOT_TRANSFERENCIA""")],
        "cancelamento": [{"cod": r["COD"], "nome": r["NOME"]} for r in _fetch(
            """SELECT CD_MOT_CANC COD, DS_MOT_CANC NOME FROM DBAMV.MOT_CANC
                WHERE SN_ATIVO = 'S' ORDER BY DS_MOT_CANC""")],
        "suspensao": [{"cod": r["COD"], "nome": r["NOME"]} for r in _fetch(
            """SELECT CD_MOTIVO_SUSPENSAO COD, DS_MOTIVO_SUSPENSAO NOME FROM DBAMV.MOTIVO_SUSPENSAO
                WHERE NVL(SN_ATIVO, 'S') = 'S' ORDER BY DS_MOTIVO_SUSPENSAO""")],
        "transferencia_padrao": MOTIVO_TRANSF_PADRAO,
    }


def aviso(cd_aviso):
    """Estado atual do aviso e da agenda dele (None se não existe)."""
    r = _fetch("""
        SELECT a.CD_AVISO_CIRURGIA COD, a.TP_SITUACAO SIT, a.SN_SUSPENSAO SUSP,
               a.CD_CEN_CIR CENTRO, NVL(g.CD_SAL_CIR, a.CD_SAL_CIR) SALA,
               NVL(g.DT_INICIO_AGE_CIR, a.DT_AGENDAMENTO) INICIO, g.DT_FINAL_AGE_CIR FIM,
               g.CD_AGE_CIR AGENDA, a.NM_PACIENTE PACIENTE
          FROM DBAMV.AVISO_CIRURGIA a
          LEFT JOIN DBAMV.AGE_CIR g ON g.CD_AVISO_CIRURGIA = a.CD_AVISO_CIRURGIA
         WHERE a.CD_AVISO_CIRURGIA = :c""", {"c": int(cd_aviso)})
    return r[0] if r else None


def _sala(cd_sala):
    r = _fetch("SELECT CD_SAL_CIR COD, CD_CEN_CIR CENTRO, DS_SAL_CIR NOME FROM DBAMV.SAL_CIR WHERE CD_SAL_CIR = :s",
               {"s": int(cd_sala)})
    return r[0] if r else None


def _conflitos(cd_aviso, sala, inicio, fim):
    """Outras cirurgias (agendadas/realizadas) que se sobrepõem ao novo horário."""
    return _fetch("""
        SELECT a.CD_AVISO_CIRURGIA COD, a.NM_PACIENTE PACIENTE, g.DT_INICIO_AGE_CIR INI, g.DT_FINAL_AGE_CIR FIM
          FROM DBAMV.AGE_CIR g
          JOIN DBAMV.AVISO_CIRURGIA a ON a.CD_AVISO_CIRURGIA = g.CD_AVISO_CIRURGIA
         WHERE g.CD_SAL_CIR = :sala AND a.CD_AVISO_CIRURGIA <> :av
           AND a.TP_SITUACAO IN ('G', 'R')
           AND g.DT_INICIO_AGE_CIR < :fim AND g.DT_FINAL_AGE_CIR > :ini""",
                  {"sala": int(sala), "av": int(cd_aviso), "ini": inicio, "fim": fim})


def _executar(trabalho, descricao):
    """Roda `trabalho(cur, oracledb)` numa transação. Devolve (resultado, erro)."""
    try:
        import oracledb
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return None, f"Sem conexão com o MV: {e}"
    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        erro = trabalho(cur, oracledb)
        if erro:
            con.rollback()
            return None, erro
        con.commit()
        return {"gravado": True, "aviso": descricao}, None
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return None, f"Falha no MV: {str(e).splitlines()[0]}"
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass


def _nao_gravado(texto):
    return {"gravado": False,
            "aviso": texto + " — validado, mas a gravação do mapa no MV está desligada "
                             "(SGC_MAPA_ESCRITA_MV=0). Nada foi gravado."}, None


# ---------------------------------------------------------------------------
def transferir(cd_aviso, inicio, minutos, cd_sala, cd_motivo=None, ignorar_conflito=False):
    """Troca horário e/ou sala (e a duração, pelo fim). inicio = datetime."""
    av = aviso(cd_aviso)
    if not av:
        return None, "Aviso não encontrado no MV."
    if av["SIT"] in ("C", "R"):
        return None, "Cirurgia cancelada ou realizada não pode ser transferida."
    if not av.get("AGENDA"):
        return None, "Este aviso não tem agenda no MV (suspenso?) — reagende pelo MV."
    sala = _sala(cd_sala)
    if not sala:
        return None, "Sala inválida."
    try:
        minutos = int(minutos)
    except (TypeError, ValueError):
        return None, "Duração inválida."
    if minutos < 15 or minutos > 24 * 60:
        return None, "Duração deve ficar entre 15 minutos e 24 horas."
    if not isinstance(inicio, datetime):
        return None, "Informe data e hora de início."
    # O MV grava o fim um minuto antes (07:00–07:59).
    fim = inicio + timedelta(minutes=minutos) - timedelta(minutes=1)
    motivo = int(cd_motivo or MOTIVO_TRANSF_PADRAO)

    conflitos = _conflitos(cd_aviso, sala["COD"], inicio, fim)
    if conflitos and not ignorar_conflito:
        nomes = ", ".join(f"{c['PACIENTE']} ({c['INI']:%H:%M}–{(c['FIM'] + timedelta(minutes=1)):%H:%M})"
                          for c in conflitos[:3])
        return {"conflito": True, "aviso": f"O horário encosta em: {nomes}. Confirme para manter assim mesmo."}, None

    texto = (f"Aviso {cd_aviso}: {inicio:%d/%m/%Y %H:%M}–{fim + timedelta(minutes=1):%H:%M} "
             f"na {sala['NOME']}")
    if not gravacao_habilitada():
        return _nao_gravado(texto)

    def trabalho(cur, oracledb):
        v_alerta, v_erro = cur.var(str), cur.var(str)
        ok = cur.callfunc("DBAMV.PKG_FSCC_AVISO_CIRURGIA.FNC_TRANSFERE_AVISO_CIRURGIA",
                          oracledb.NUMBER, keyword_parameters={
                              "PCD_AVISO_CIRURGIA": int(cd_aviso),
                              "PCD_MOTIVO_TRANSF": motivo,
                              "PDT_AVISO_INICIAL": inicio,
                              "PDT_AVISO_FINAL": fim,
                              "PCD_CEN_CIR_DEST": int(sala["CENTRO"]),
                              "PCD_SAL_CIR_DEST": int(sala["COD"]),
                              "PO_ALERTA": v_alerta,
                              "PO_MENSAGEM_ERRO": v_erro,
                          })
        msg = (v_erro.getvalue() or "").strip()
        if msg or not ok:
            return f"MV recusou a transferência: {msg or 'sem detalhe'}"
        # A rotina não mexe na duração prevista do aviso; mantém as duas iguais.
        cur.execute("""UPDATE DBAMV.AVISO_CIRURGIA
                          SET VL_TEMPO_PREVISTO = TRUNC(SYSDATE) + :m / 1440
                        WHERE CD_AVISO_CIRURGIA = :c""", {"m": minutos, "c": int(cd_aviso)})
        # Nem no tempo da agenda: move início/fim e deixa VL_TEMPO_CIRURGIA com a
        # duração antiga. O NEOH desenha o bloco por esse tempo — o aviso 24333,
        # criado com 60 min e reduzido para 30, ocupava 17:30–18:30 lá.
        cur.execute("""UPDATE DBAMV.AGE_CIR
                          SET VL_TEMPO_CIRURGIA = TRUNC(SYSDATE) + :m / 1440
                        WHERE CD_AVISO_CIRURGIA = :c""", {"m": minutos, "c": int(cd_aviso)})
        return None

    return _executar(trabalho, texto + " — gravado no MV.")


def alterar_duracao(cd_aviso, minutos, cd_motivo=None):
    av = aviso(cd_aviso)
    if not av:
        return None, "Aviso não encontrado no MV."
    return transferir(cd_aviso, av["INICIO"], minutos, av["SALA"], cd_motivo, ignorar_conflito=False)


def suspender(cd_aviso, cd_motivo, observacao=""):
    av = aviso(cd_aviso)
    if not av:
        return None, "Aviso não encontrado no MV."
    if av["SIT"] in ("C", "R"):
        return None, "Cirurgia cancelada ou realizada não pode ser suspensa."
    if av.get("SUSP") == "S":
        return None, "Esta cirurgia já está suspensa."
    try:
        cd_motivo = int(cd_motivo)
    except (TypeError, ValueError):
        return None, "Escolha o motivo da suspensão."
    texto = f"Aviso {cd_aviso} ({av['PACIENTE']}) suspenso"
    if not gravacao_habilitada():
        return _nao_gravado(texto)

    def trabalho(cur, _oracledb):
        cur.execute("""UPDATE DBAMV.AVISO_CIRURGIA
                          SET TP_SITUACAO = 'P', SN_SUSPENSAO = 'S',
                              CD_MOTIVO_SUSPENSAO = :m, DS_OBS_MOTIVO_SUSPENSAO = :o,
                              CD_USUARIO_SUSPENSAO = :u, DT_HR_SUSPENSAO = SYSDATE
                        WHERE CD_AVISO_CIRURGIA = :c""",
                    {"m": cd_motivo, "o": (observacao or "")[:255] or None,
                     "u": _usuario_mv(), "c": int(cd_aviso)})
        cur.execute("DELETE FROM DBAMV.AGE_CIR WHERE CD_AVISO_CIRURGIA = :c", {"c": int(cd_aviso)})
        return None

    return _executar(trabalho, texto + " no MV.")


def cancelar(cd_aviso, cd_motivo, observacao=""):
    av = aviso(cd_aviso)
    if not av:
        return None, "Aviso não encontrado no MV."
    if av["SIT"] == "C":
        return None, "Esta cirurgia já está cancelada."
    if av["SIT"] == "R":
        return None, "Cirurgia realizada não pode ser cancelada."
    try:
        cd_motivo = int(cd_motivo)
    except (TypeError, ValueError):
        return None, "Escolha o motivo do cancelamento."
    if not (observacao or "").strip():
        return None, "Descreva o motivo do cancelamento."
    texto = f"Aviso {cd_aviso} ({av['PACIENTE']}) cancelado"
    if not gravacao_habilitada():
        return _nao_gravado(texto)

    def trabalho(cur, oracledb):
        v_erro = cur.var(str)
        cur.callfunc("DBAMV.PKG_FSCC_AVISO_CIRURGIA.FNC_CANCELA_AVISO_CIRURGIA",
                     oracledb.NUMBER, keyword_parameters={
                         "PCD_AVISO_CIRURGIA": int(cd_aviso),
                         "PCD_MOTIVO_CANCELAMENTO": cd_motivo,
                         "PDELETA_MOVIMENTACOES_RPA": "S",   # como em mv_aviso_cirurgia.cancelar_aviso
                         "POBSERVAO_CANCELAMENTO": observacao.strip()[:80],  # DS_MOTIVO_CANCELAMENTO tem 80
                         "PO_MENSAGEM_ERRO": v_erro,
                     })
        msg = (v_erro.getvalue() or "").strip()
        return f"MV recusou o cancelamento: {msg}" if msg else None

    return _executar(trabalho, texto + " no MV.")


# ---------------------------------------------------------------------------
# Observação do aviso
#
# A observação que o MV mostra no aviso (e que sai no mapa impresso) fica em
# CIRURGIA_AVISO.DS_OBSERVACAO, por procedimento — e não em
# AVISO_CIRURGIA.DS_OBS_AVISO, que nos avisos feitos no MV só acumula
# "INDICAÇÃO CLÍNICA: / Motivo: … " das transferências. O texto costuma vir
# com o rótulo "Observações:" e, às vezes, linhas do MV antes dele
# ("PROCEDIMENTO: BLEFAROPLASTIA QTD: 2"). Só o que vem depois do rótulo é
# editado; o resto é preservado como está.
_ROTULO_OBS = re.compile(r"OBSERVA[ÇC][ÕO]ES\s*:\s*", re.I)


def _partes_obs(texto):
    """(antes do texto, texto editável). Sem rótulo, o texto todo é editável."""
    texto = texto or ""
    m = _ROTULO_OBS.search(texto)
    if not m:
        return "", texto
    return texto[:m.end()], texto[m.end():]


def _itens_obs(cd_aviso):
    return _fetch("""
        SELECT CD_CIRURGIA_AVISO ITEM, SN_PRINCIPAL PRINC, DS_OBSERVACAO OBS
          FROM DBAMV.CIRURGIA_AVISO
         WHERE CD_AVISO_CIRURGIA = :c
         ORDER BY DECODE(SN_PRINCIPAL, 'S', 0, 1), CD_CIRURGIA_AVISO""", {"c": int(cd_aviso)})


def _item_obs(itens):
    """O procedimento cuja observação vale: o principal se tiver texto, senão o
    primeiro com texto, senão o principal."""
    return next((i for i in itens if (i["OBS"] or "").strip()), itens[0] if itens else None)


def observacao(cd_aviso):
    """Observação atual do aviso para editar: {texto, situacao} ou None."""
    av = aviso(cd_aviso)
    if not av:
        return None
    item = _item_obs(_itens_obs(cd_aviso))
    texto = (_partes_obs(item["OBS"])[1] if item else "").replace("\r\n", "\n").strip()
    # Carimbo do aviso que o SGA criou sem observação: não é texto de ninguém.
    if re.match(r"AVISO GERADO PELO SGC\b", texto, re.I):
        texto = ""
    return {"texto": texto, "situacao": av["SIT"],
            "realizada": av["SIT"] == "R", "cancelada": av["SIT"] == "C"}


def alterar_observacao(cd_aviso, texto):
    av = aviso(cd_aviso)
    if not av:
        return None, "Aviso não encontrado no MV."
    if av["SIT"] == "R":
        return None, "Cirurgia já realizada: a observação não pode mais ser alterada."
    if av["SIT"] == "C":
        return None, "Cirurgia cancelada: a observação não pode mais ser alterada."
    itens = _itens_obs(cd_aviso)
    item = _item_obs(itens)
    if not item:
        return None, "O aviso não tem procedimento no MV."
    novo = (texto or "").replace("\r\n", "\n").strip().replace("\n", "\r\n")
    original = item["OBS"]
    antes, corpo_antigo = _partes_obs(original)
    if not original:
        antes = "Observações:"
    valor = antes + novo
    if len(valor) > 2000:
        return None, f"A observação passou do limite do MV (2000 caracteres; ficou com {len(valor)})."
    texto_aviso = f"Observação do aviso {cd_aviso} ({av['PACIENTE']}) alterada"
    if not gravacao_habilitada():
        return _nao_gravado(texto_aviso)

    def trabalho(cur, _oracledb):
        # Aviso do SGA repete a observação em todos os procedimentos: troca
        # em todos os que tinham o mesmo texto do escolhido.
        if original:
            cur.execute("""UPDATE DBAMV.CIRURGIA_AVISO SET DS_OBSERVACAO = :v
                            WHERE CD_AVISO_CIRURGIA = :c AND DS_OBSERVACAO = :o""",
                        {"v": valor, "c": int(cd_aviso), "o": original})
        else:
            cur.execute("""UPDATE DBAMV.CIRURGIA_AVISO SET DS_OBSERVACAO = :v
                            WHERE CD_CIRURGIA_AVISO = :i""", {"v": valor, "i": item["ITEM"]})
        # No aviso do SGA o cabeçalho tem a mesma observação: acompanha.
        cur.execute("""UPDATE DBAMV.AVISO_CIRURGIA SET DS_OBS_AVISO = :v
                        WHERE CD_AVISO_CIRURGIA = :c
                          AND TRIM(REPLACE(DS_OBS_AVISO, CHR(13))) = :o""",
                    {"v": (novo or ".")[:4000], "c": int(cd_aviso),
                     "o": corpo_antigo.replace("\r", "").strip() or "-"})
        return None

    return _executar(trabalho, texto_aviso + " no MV.")
