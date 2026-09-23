#!/usr/bin/env python3
"""
Operações de escrita na agenda do MV.

Tudo aqui respeita o flag CC_ESCRITA: com CC_ESCRITA=0 a operação é executada
dentro de uma transação que sofre rollback no final — valida as regras e devolve
o efeito que teria, sem gravar. Toda operação também é registrada:

  • no log do próprio MV (LOG_OPERA_AGENDA_CENTRAL, DS_TELA='PAINEL_CALL_CENTER'),
    usando apenas os TP_OPERACAO cujo significado foi confirmado na base;
  • na auditoria local do painel (SQLite), com o payload completo.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

import auditoria
from mv import (
    ESCRITA_LIBERADA, MVErro, OP_AGENDAMENTO, OP_ALTERACAO, OP_BLOQUEIO,
    OP_CANCELA_PACIENTE, OP_DESBLOQUEIO, OP_EXCLUSAO, OP_TRANSFERENCIA,
    Transacao, _log_mv, consulta_um,
)

# Campos do paciente em IT_AGENDA_CENTRAL — limpos no cancelamento, copiados na
# transferência. Mantidos em um lugar só para as duas operações não divergirem.
CAMPOS_MARCACAO = (
    "CD_PACIENTE", "NM_PACIENTE", "DT_NASCIMENTO", "TP_SEXO", "VL_ALTURA", "QT_PESO",
    "CD_CONVENIO", "CD_CON_PLA", "CD_ITEM_AGENDAMENTO", "CD_TIP_MAR", "CD_SER_DIS",
    "NR_DDD_CELULAR", "NR_CELULAR", "NR_DDD_FONE", "NR_FONE", "DS_EMAIL",
    "NR_CARTEIRA", "CD_SENHA", "NR_GUIA", "DS_OBSERVACAO", "DS_OBSERVACAO_GERAL",
    "CD_PRESTADOR_SOLICITANTE", "CD_ESPECIALID", "CD_CID", "DS_INDICACAO_CLINICA",
)


def _ctx_slot(cur, cd_it: int) -> dict[str, Any]:
    """Slot + cabeçalho do dia, com lock, para decidir as regras da operação."""
    cur.execute("""
        SELECT I.CD_IT_AGENDA_CENTRAL, I.CD_AGENDA_CENTRAL, I.HR_AGENDA,
               I.CD_PACIENTE, I.NM_PACIENTE, I.TP_SITUACAO, I.CD_ATENDIMENTO,
               NVL(I.SN_BLOQUEADO,'N') SN_BLOQUEADO, I.CD_TIPO_BLOQUEIO,
               NVL(I.SN_ATENDIDO,'N') SN_ATENDIDO, NVL(I.SN_ENCAIXE,'N') SN_ENCAIXE,
               A.DT_AGENDA, A.CD_PRESTADOR, A.CD_SETOR, A.CD_ESCALA_CENTRAL,
               A.SN_ATIVO, A.TP_AGENDA, A.CD_MULTI_EMPRESA
          FROM DBAMV.IT_AGENDA_CENTRAL I
          JOIN DBAMV.AGENDA_CENTRAL A ON A.CD_AGENDA_CENTRAL = I.CD_AGENDA_CENTRAL
         WHERE I.CD_IT_AGENDA_CENTRAL = :cd
           FOR UPDATE OF I.CD_PACIENTE NOWAIT
    """, cd=cd_it)
    cols = [d[0] for d in cur.description]
    row = cur.fetchone()
    if not row:
        raise MVErro(f"Horário {cd_it} não encontrado.")
    return dict(zip(cols, row))


def _ctx_agenda(cur, cd_agenda: int) -> dict[str, Any]:
    cur.execute("""
        SELECT A.CD_AGENDA_CENTRAL, A.DT_AGENDA, A.CD_PRESTADOR, A.CD_SETOR,
               A.CD_ESCALA_CENTRAL, A.SN_ATIVO, A.TP_AGENDA, A.CD_MULTI_EMPRESA,
               (SELECT COUNT(*) FROM DBAMV.IT_AGENDA_CENTRAL I
                 WHERE I.CD_AGENDA_CENTRAL = A.CD_AGENDA_CENTRAL
                   AND I.NM_PACIENTE IS NOT NULL) QT_OCUP
          FROM DBAMV.AGENDA_CENTRAL A
         WHERE A.CD_AGENDA_CENTRAL = :cd
    """, cd=cd_agenda)
    cols = [d[0] for d in cur.description]
    row = cur.fetchone()
    if not row:
        raise MVErro(f"Agenda {cd_agenda} não encontrada.")
    return dict(zip(cols, row))


def _resultado(acao: str, usuario: str, alvo: dict, detalhe: dict,
               afetados: int) -> dict:
    auditoria.registrar(acao=acao, usuario=usuario, alvo=alvo, detalhe=detalhe,
                        afetados=afetados, simulado=not ESCRITA_LIBERADA)
    return {
        "ok": True,
        "simulado": not ESCRITA_LIBERADA,
        "afetados": afetados,
        "acao": acao,
        "mensagem": ("Simulação: a operação foi validada, mas o painel está em "
                     "modo somente-leitura (CC_ESCRITA=0) e nada foi gravado no MV."
                     if not ESCRITA_LIBERADA else "Operação gravada no MV."),
    }


# ── Marcar / desmarcar ─────────────────────────────────────────────────────

def agendar(*, cd_it: int, usuario: str, nm_paciente: str,
            cd_paciente: int | None = None, dt_nascimento: str | None = None,
            tp_sexo: str | None = None, cd_convenio: int | None = None,
            cd_item_agendamento: int | None = None, cd_tip_mar: int | None = None,
            ddd: int | None = None, celular: str | None = None,
            nr_carteira: str | None = None, observacao: str | None = None,
            permitir_sobrescrever: bool = False) -> dict:
    """Marca um paciente em um horário livre."""
    nm_paciente = (nm_paciente or "").strip()
    if not nm_paciente:
        raise MVErro("Informe o nome do paciente.")
    with Transacao() as cur:
        s = _ctx_slot(cur, cd_it)
        if s["SN_ATIVO"] != "S":
            raise MVErro("A agenda deste dia está inativa/cancelada.")
        if s["SN_BLOQUEADO"] == "S":
            raise MVErro("Horário bloqueado — desbloqueie antes de agendar.")
        if s["NM_PACIENTE"] and not permitir_sobrescrever:
            raise MVErro(f"Horário já ocupado por {s['NM_PACIENTE']}.")
        cur.execute("""
            UPDATE DBAMV.IT_AGENDA_CENTRAL
               SET CD_PACIENTE = :pac, NM_PACIENTE = :nm,
                   DT_NASCIMENTO = TO_DATE(:dtnasc,'YYYY-MM-DD'), TP_SEXO = :sexo,
                   CD_CONVENIO = :conv, CD_ITEM_AGENDAMENTO = :item,
                   CD_TIP_MAR = :tipmar, NR_DDD_CELULAR = :ddd, NR_CELULAR = :cel,
                   NR_CARTEIRA = :cart, DS_OBSERVACAO = :obs,
                   CD_USUARIO = :usu, DT_GRAVACAO = SYSDATE,
                   TP_SITUACAO = NULL, SN_ATENDIDO = 'N',
                   TP_FORMA_AGENDAMENTO = 'T'
             WHERE CD_IT_AGENDA_CENTRAL = :cd
        """, pac=cd_paciente, nm=nm_paciente[:200], dtnasc=dt_nascimento,
             sexo=tp_sexo, conv=cd_convenio, item=cd_item_agendamento,
             tipmar=cd_tip_mar, ddd=ddd, cel=(celular or None),
             cart=(nr_carteira or None), obs=(observacao or None)[:600] if observacao else None,
             usu=usuario[:30], cd=cd_it)
        n = cur.rowcount
        _log_mv(cur, tp_operacao=OP_AGENDAMENTO, cd_agenda=s["CD_AGENDA_CENTRAL"],
                cd_it=cd_it, cd_paciente=cd_paciente, nm_paciente=nm_paciente,
                usuario=usuario, cd_prestador=s["CD_PRESTADOR"], cd_setor=s["CD_SETOR"],
                dt_agenda=s["DT_AGENDA"], hr_agenda=s["HR_AGENDA"],
                cd_escala=s["CD_ESCALA_CENTRAL"])
    return _resultado("agendar", usuario,
                      {"cd_it": cd_it, "cd_agenda": s["CD_AGENDA_CENTRAL"]},
                      {"paciente": nm_paciente, "cd_paciente": cd_paciente,
                       "convenio": cd_convenio, "item": cd_item_agendamento}, n)


def cancelar_agendamento(*, cd_it: int, usuario: str, cd_mot_canc: int | None = None,
                         motivo: str | None = None) -> dict:
    """Desmarca o paciente e devolve o horário para a fila de livres."""
    with Transacao() as cur:
        s = _ctx_slot(cur, cd_it)
        if not s["NM_PACIENTE"]:
            raise MVErro("Horário já está livre.")
        if s["CD_ATENDIMENTO"]:
            raise MVErro(
                f"Paciente já tem atendimento aberto ({s['CD_ATENDIMENTO']}) — "
                "o cancelamento precisa ser feito no MV.")
        _log_mv(cur, tp_operacao=OP_CANCELA_PACIENTE, cd_agenda=s["CD_AGENDA_CENTRAL"],
                cd_it=cd_it, cd_paciente=s["CD_PACIENTE"], nm_paciente=s["NM_PACIENTE"],
                usuario=usuario, motivo=motivo, cd_mot_canc=cd_mot_canc,
                cd_prestador=s["CD_PRESTADOR"], cd_setor=s["CD_SETOR"],
                dt_agenda=s["DT_AGENDA"], hr_agenda=s["HR_AGENDA"],
                cd_escala=s["CD_ESCALA_CENTRAL"])
        cur.execute(f"""
            UPDATE DBAMV.IT_AGENDA_CENTRAL
               SET {', '.join(f'{c} = NULL' for c in CAMPOS_MARCACAO)},
                   SN_ATENDIDO = 'N', TP_SITUACAO = NULL,
                   TP_PRESENCA_FALTA = NULL, DH_PRESENCA_FALTA = NULL,
                   CD_USUARIO = :usu, DT_GRAVACAO = SYSDATE
             WHERE CD_IT_AGENDA_CENTRAL = :cd
        """, usu=usuario[:30], cd=cd_it)
        n = cur.rowcount
    return _resultado("cancelar_agendamento", usuario,
                      {"cd_it": cd_it, "cd_agenda": s["CD_AGENDA_CENTRAL"]},
                      {"paciente": s["NM_PACIENTE"], "motivo": motivo,
                       "cd_mot_canc": cd_mot_canc}, n)


def transferir_agendamento(*, cd_it_origem: int, cd_it_destino: int, usuario: str,
                           motivo: str | None = None) -> dict:
    """Move a marcação de um horário para outro (mesmo dia ou outro dia)."""
    if cd_it_origem == cd_it_destino:
        raise MVErro("Origem e destino são o mesmo horário.")
    with Transacao() as cur:
        org = _ctx_slot(cur, cd_it_origem)
        dst = _ctx_slot(cur, cd_it_destino)
        if not org["NM_PACIENTE"]:
            raise MVErro("O horário de origem está livre.")
        if org["CD_ATENDIMENTO"]:
            raise MVErro("Paciente já tem atendimento aberto — transfira pelo MV.")
        if dst["NM_PACIENTE"]:
            raise MVErro(f"Horário de destino já ocupado por {dst['NM_PACIENTE']}.")
        if dst["SN_BLOQUEADO"] == "S":
            raise MVErro("Horário de destino está bloqueado.")
        if dst["SN_ATIVO"] != "S":
            raise MVErro("A agenda de destino está inativa.")
        cur.execute(f"""
            UPDATE DBAMV.IT_AGENDA_CENTRAL D
               SET ({', '.join(CAMPOS_MARCACAO)}) = (
                       SELECT {', '.join(CAMPOS_MARCACAO)}
                         FROM DBAMV.IT_AGENDA_CENTRAL O
                        WHERE O.CD_IT_AGENDA_CENTRAL = :org),
                   CD_USUARIO = :usu, DT_GRAVACAO = SYSDATE, TP_SITUACAO = NULL
             WHERE D.CD_IT_AGENDA_CENTRAL = :dst
        """, org=cd_it_origem, usu=usuario[:30], dst=cd_it_destino)
        n = cur.rowcount
        cur.execute(f"""
            UPDATE DBAMV.IT_AGENDA_CENTRAL
               SET {', '.join(f'{c} = NULL' for c in CAMPOS_MARCACAO)},
                   SN_ATENDIDO = 'N', TP_SITUACAO = NULL,
                   CD_USUARIO = :usu, DT_GRAVACAO = SYSDATE
             WHERE CD_IT_AGENDA_CENTRAL = :cd
        """, usu=usuario[:30], cd=cd_it_origem)
        for ctx, it in ((org, cd_it_origem), (dst, cd_it_destino)):
            _log_mv(cur, tp_operacao=OP_TRANSFERENCIA, cd_agenda=ctx["CD_AGENDA_CENTRAL"],
                    cd_it=it, cd_paciente=org["CD_PACIENTE"], nm_paciente=org["NM_PACIENTE"],
                    usuario=usuario, motivo=motivo, cd_prestador=ctx["CD_PRESTADOR"],
                    cd_setor=ctx["CD_SETOR"], dt_agenda=ctx["DT_AGENDA"],
                    hr_agenda=ctx["HR_AGENDA"], cd_escala=ctx["CD_ESCALA_CENTRAL"])
    return _resultado("transferir_agendamento", usuario,
                      {"cd_it_origem": cd_it_origem, "cd_it_destino": cd_it_destino},
                      {"paciente": org["NM_PACIENTE"], "motivo": motivo}, n)


# ── Bloqueio ───────────────────────────────────────────────────────────────

def bloquear_horario(*, cd_it: int, usuario: str, cd_tipo_bloqueio: int,
                     motivo: str | None = None) -> dict:
    with Transacao() as cur:
        s = _ctx_slot(cur, cd_it)
        if s["NM_PACIENTE"]:
            raise MVErro(
                f"Horário ocupado por {s['NM_PACIENTE']} — cancele o agendamento "
                "antes de bloquear.")
        if s["SN_BLOQUEADO"] == "S":
            raise MVErro("Horário já está bloqueado.")
        cur.execute("""
            UPDATE DBAMV.IT_AGENDA_CENTRAL
               SET SN_BLOQUEADO = 'S', CD_TIPO_BLOQUEIO = :tp,
                   DS_OBSERVACAO = :obs, CD_USUARIO = :usu, DT_GRAVACAO = SYSDATE
             WHERE CD_IT_AGENDA_CENTRAL = :cd
        """, tp=cd_tipo_bloqueio, obs=(motivo or None)[:600] if motivo else None,
             usu=usuario[:30], cd=cd_it)
        n = cur.rowcount
        _log_mv(cur, tp_operacao=OP_BLOQUEIO, cd_agenda=s["CD_AGENDA_CENTRAL"],
                cd_it=cd_it, usuario=usuario, motivo=motivo,
                cd_tipo_bloqueio=cd_tipo_bloqueio, cd_prestador=s["CD_PRESTADOR"],
                cd_setor=s["CD_SETOR"], dt_agenda=s["DT_AGENDA"],
                hr_agenda=s["HR_AGENDA"], cd_escala=s["CD_ESCALA_CENTRAL"])
    return _resultado("bloquear_horario", usuario,
                      {"cd_it": cd_it, "cd_agenda": s["CD_AGENDA_CENTRAL"]},
                      {"cd_tipo_bloqueio": cd_tipo_bloqueio, "motivo": motivo}, n)


def desbloquear_horario(*, cd_it: int, usuario: str, motivo: str | None = None) -> dict:
    with Transacao() as cur:
        s = _ctx_slot(cur, cd_it)
        if s["SN_BLOQUEADO"] != "S":
            raise MVErro("Horário não está bloqueado.")
        if s["CD_TIPO_BLOQUEIO"]:
            irrev = consulta_um("""
                SELECT NVL(SN_IRREVERSIVEL,'N') SN_IRREVERSIVEL
                  FROM DBAMV.TIPO_BLOQUEIO_HORARIO WHERE CD_TIPO_BLOQUEIO = :t
            """, t=s["CD_TIPO_BLOQUEIO"])
            if irrev and irrev["SN_IRREVERSIVEL"] == "S":
                raise MVErro("Este tipo de bloqueio é irreversível no MV.")
        cur.execute("""
            UPDATE DBAMV.IT_AGENDA_CENTRAL
               SET SN_BLOQUEADO = 'N', CD_TIPO_BLOQUEIO = NULL,
                   CD_USUARIO = :usu, DT_GRAVACAO = SYSDATE
             WHERE CD_IT_AGENDA_CENTRAL = :cd
        """, usu=usuario[:30], cd=cd_it)
        n = cur.rowcount
        _log_mv(cur, tp_operacao=OP_DESBLOQUEIO, cd_agenda=s["CD_AGENDA_CENTRAL"],
                cd_it=cd_it, usuario=usuario, motivo=motivo,
                cd_tipo_bloqueio=s["CD_TIPO_BLOQUEIO"], cd_prestador=s["CD_PRESTADOR"],
                cd_setor=s["CD_SETOR"], dt_agenda=s["DT_AGENDA"],
                hr_agenda=s["HR_AGENDA"], cd_escala=s["CD_ESCALA_CENTRAL"])
    return _resultado("desbloquear_horario", usuario,
                      {"cd_it": cd_it, "cd_agenda": s["CD_AGENDA_CENTRAL"]},
                      {"motivo": motivo}, n)


def bloquear_dia(*, cd_agenda: int, usuario: str, cd_tipo_bloqueio: int,
                 motivo: str | None = None) -> dict:
    """Bloqueia de uma vez todos os horários ainda livres do dia."""
    with Transacao() as cur:
        a = _ctx_agenda(cur, cd_agenda)
        cur.execute("""
            UPDATE DBAMV.IT_AGENDA_CENTRAL
               SET SN_BLOQUEADO = 'S', CD_TIPO_BLOQUEIO = :tp,
                   DS_OBSERVACAO = :obs, CD_USUARIO = :usu, DT_GRAVACAO = SYSDATE
             WHERE CD_AGENDA_CENTRAL = :age
               AND NM_PACIENTE IS NULL
               AND NVL(SN_BLOQUEADO,'N') = 'N'
        """, tp=cd_tipo_bloqueio, obs=(motivo or None)[:600] if motivo else None,
             usu=usuario[:30], age=cd_agenda)
        n = cur.rowcount
        _log_mv(cur, tp_operacao=OP_BLOQUEIO, cd_agenda=cd_agenda, usuario=usuario,
                motivo=motivo, cd_tipo_bloqueio=cd_tipo_bloqueio,
                cd_prestador=a["CD_PRESTADOR"], cd_setor=a["CD_SETOR"],
                dt_agenda=a["DT_AGENDA"], cd_escala=a["CD_ESCALA_CENTRAL"])
    return _resultado("bloquear_dia", usuario, {"cd_agenda": cd_agenda},
                      {"cd_tipo_bloqueio": cd_tipo_bloqueio, "motivo": motivo,
                       "ocupados_mantidos": a["QT_OCUP"]}, n)


def desbloquear_dia(*, cd_agenda: int, usuario: str, motivo: str | None = None) -> dict:
    with Transacao() as cur:
        a = _ctx_agenda(cur, cd_agenda)
        cur.execute("""
            UPDATE DBAMV.IT_AGENDA_CENTRAL I
               SET I.SN_BLOQUEADO = 'N', I.CD_TIPO_BLOQUEIO = NULL,
                   I.CD_USUARIO = :usu, I.DT_GRAVACAO = SYSDATE
             WHERE I.CD_AGENDA_CENTRAL = :age
               AND NVL(I.SN_BLOQUEADO,'N') = 'S'
               AND NOT EXISTS (SELECT 1 FROM DBAMV.TIPO_BLOQUEIO_HORARIO T
                                WHERE T.CD_TIPO_BLOQUEIO = I.CD_TIPO_BLOQUEIO
                                  AND NVL(T.SN_IRREVERSIVEL,'N') = 'S')
        """, usu=usuario[:30], age=cd_agenda)
        n = cur.rowcount
        _log_mv(cur, tp_operacao=OP_DESBLOQUEIO, cd_agenda=cd_agenda, usuario=usuario,
                motivo=motivo, cd_prestador=a["CD_PRESTADOR"], cd_setor=a["CD_SETOR"],
                dt_agenda=a["DT_AGENDA"], cd_escala=a["CD_ESCALA_CENTRAL"])
    return _resultado("desbloquear_dia", usuario, {"cd_agenda": cd_agenda},
                      {"motivo": motivo}, n)


# ── Dia (AGENDA_CENTRAL) ───────────────────────────────────────────────────

def substituir_prestador(*, cd_agenda: int, cd_prestador_novo: int, usuario: str,
                         motivo: str | None = None) -> dict:
    """Troca o médico do dia, mantendo os pacientes já marcados."""
    with Transacao() as cur:
        a = _ctx_agenda(cur, cd_agenda)
        if a["CD_PRESTADOR"] == cd_prestador_novo:
            raise MVErro("O médico informado já é o titular deste dia.")
        novo = consulta_um("""
            SELECT CD_PRESTADOR, NM_PRESTADOR FROM DBAMV.PRESTADOR
             WHERE CD_PRESTADOR = :cd
        """, cd=cd_prestador_novo)
        if not novo:
            raise MVErro(f"Prestador {cd_prestador_novo} não encontrado.")
        cur.execute("""
            UPDATE DBAMV.AGENDA_CENTRAL
               SET CD_PRESTADOR = :novo, CD_USUARIO_REGERACAO = :usu,
                   DT_REGERACAO = SYSDATE
             WHERE CD_AGENDA_CENTRAL = :age
        """, novo=cd_prestador_novo, usu=usuario[:30], age=cd_agenda)
        n = cur.rowcount
        _log_mv(cur, tp_operacao=OP_ALTERACAO, cd_agenda=cd_agenda, usuario=usuario,
                motivo=(f"SUBSTITUICAO DE PRESTADOR: {a['CD_PRESTADOR']} -> "
                        f"{cd_prestador_novo}. {motivo or ''}").strip()[:600],
                cd_prestador=cd_prestador_novo, cd_setor=a["CD_SETOR"],
                dt_agenda=a["DT_AGENDA"], cd_escala=a["CD_ESCALA_CENTRAL"])
    return _resultado("substituir_prestador", usuario, {"cd_agenda": cd_agenda},
                      {"de": a["CD_PRESTADOR"], "para": cd_prestador_novo,
                       "nm_novo": novo["NM_PRESTADOR"], "motivo": motivo,
                       "pacientes_mantidos": a["QT_OCUP"]}, n)


def cancelar_dia(*, cd_agenda: int, usuario: str, motivo: str | None = None,
                 forcar: bool = False) -> dict:
    """Inativa o dia (SN_ATIVO='N'): some da marcação sem apagar o histórico."""
    with Transacao() as cur:
        a = _ctx_agenda(cur, cd_agenda)
        if a["SN_ATIVO"] != "S":
            raise MVErro("Esta agenda já está inativa.")
        if a["QT_OCUP"] and not forcar:
            raise MVErro(
                f"Existem {a['QT_OCUP']} paciente(s) marcado(s). Cancele-os antes, "
                "ou confirme o cancelamento forçado.")
        cur.execute("""
            UPDATE DBAMV.AGENDA_CENTRAL SET SN_ATIVO = 'N',
                   CD_USUARIO_REGERACAO = :usu, DT_REGERACAO = SYSDATE
             WHERE CD_AGENDA_CENTRAL = :age
        """, usu=usuario[:30], age=cd_agenda)
        n = cur.rowcount
        _log_mv(cur, tp_operacao=OP_BLOQUEIO, cd_agenda=cd_agenda, usuario=usuario,
                motivo=(f"CANCELAMENTO DA AGENDA DO DIA. {motivo or ''}").strip()[:600],
                cd_prestador=a["CD_PRESTADOR"], cd_setor=a["CD_SETOR"],
                dt_agenda=a["DT_AGENDA"], cd_escala=a["CD_ESCALA_CENTRAL"])
    return _resultado("cancelar_dia", usuario, {"cd_agenda": cd_agenda},
                      {"motivo": motivo, "ocupados": a["QT_OCUP"], "forcar": forcar}, n)


def reativar_dia(*, cd_agenda: int, usuario: str) -> dict:
    with Transacao() as cur:
        a = _ctx_agenda(cur, cd_agenda)
        if a["SN_ATIVO"] == "S":
            raise MVErro("Esta agenda já está ativa.")
        cur.execute("""
            UPDATE DBAMV.AGENDA_CENTRAL SET SN_ATIVO = 'S',
                   CD_USUARIO_REGERACAO = :usu, DT_REGERACAO = SYSDATE
             WHERE CD_AGENDA_CENTRAL = :age
        """, usu=usuario[:30], age=cd_agenda)
        n = cur.rowcount
        _log_mv(cur, tp_operacao=OP_DESBLOQUEIO, cd_agenda=cd_agenda, usuario=usuario,
                motivo="REATIVACAO DA AGENDA DO DIA", cd_prestador=a["CD_PRESTADOR"],
                cd_setor=a["CD_SETOR"], dt_agenda=a["DT_AGENDA"],
                cd_escala=a["CD_ESCALA_CENTRAL"])
    return _resultado("reativar_dia", usuario, {"cd_agenda": cd_agenda}, {}, n)


def excluir_dia(*, cd_agenda: int, usuario: str, motivo: str | None = None) -> dict:
    """Apaga o dia e seus horários. Só permitido se nenhum paciente estiver marcado."""
    with Transacao() as cur:
        a = _ctx_agenda(cur, cd_agenda)
        if a["QT_OCUP"]:
            raise MVErro(
                f"Não é possível excluir: {a['QT_OCUP']} paciente(s) marcado(s). "
                "Cancele os agendamentos ou use 'Cancelar dia'.")
        cur.execute("""
            SELECT COUNT(*) FROM DBAMV.IT_AGENDA_CENTRAL
             WHERE CD_AGENDA_CENTRAL = :age AND CD_ATENDIMENTO IS NOT NULL
        """, age=cd_agenda)
        if cur.fetchone()[0]:
            raise MVErro("Há horários com atendimento vinculado — exclusão bloqueada.")
        _log_mv(cur, tp_operacao=OP_EXCLUSAO, cd_agenda=cd_agenda, usuario=usuario,
                motivo=motivo, cd_prestador=a["CD_PRESTADOR"], cd_setor=a["CD_SETOR"],
                dt_agenda=a["DT_AGENDA"], cd_escala=a["CD_ESCALA_CENTRAL"])
        cur.execute("DELETE FROM DBAMV.IT_AGENDA_CENTRAL WHERE CD_AGENDA_CENTRAL = :a",
                    a=cd_agenda)
        n = cur.rowcount
        for tab in ("AGENDA_CENTRAL_CONVENIO", "AGENDA_CENTRAL_ITEM_AGENDA",
                    "AGENDA_CENTRAL_SER_TIPO"):
            cur.execute(f"DELETE FROM DBAMV.{tab} WHERE CD_AGENDA_CENTRAL = :a",
                        a=cd_agenda)
        cur.execute("DELETE FROM DBAMV.AGENDA_CENTRAL WHERE CD_AGENDA_CENTRAL = :a",
                    a=cd_agenda)
    return _resultado("excluir_dia", usuario, {"cd_agenda": cd_agenda},
                      {"motivo": motivo, "horarios_removidos": n}, n)
