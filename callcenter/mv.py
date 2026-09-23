#!/usr/bin/env python3
"""
Camada de acesso ao MV (Oracle) para o painel de call-center da agenda.

Modelo do MV usado aqui:

    ESCALA_CENTRAL            escala (molde): dia da semana + faixa de horário +
                              prestador/setor. É o que o call-center chama de
                              "agenda aberta do médico".
      └─ ESCALA_CENTRAL_HORARIO   horários (slots) do molde
      └─ ESCALA_CENTRAL_CONVENIO  convênios aceitos
      └─ ESCALA_CENTRAL_ITEM_AGENDA  itens (procedimentos) agendáveis

    AGENDA_CENTRAL            o dia gerado a partir da escala (DT_AGENDA)
      └─ IT_AGENDA_CENTRAL        cada horário do dia: livre, marcado ou bloqueado

    LOG_OPERA_AGENDA_CENTRAL  log de operações do próprio MV (A, CP, B, D, T, E…)

Escrita: só acontece quando CC_ESCRITA=1 no .env. Fora disso, as funções de
escrita rodam em modo simulação (validam e devolvem o que fariam, sem commit).
"""
from __future__ import annotations

import datetime as dt
import os
import threading
from pathlib import Path
from typing import Any

import oracledb

BASE_DIR = Path(__file__).resolve().parent
# O .env do BI (pasta acima) já traz as chaves ORACLE_*; o .env local só
# acrescenta/ sobrescreve o que é específico do call-center.
_ENV_FILES = [BASE_DIR.parent / ".env", BASE_DIR / ".env"]

_pool: oracledb.ConnectionPool | None = None
_pool_lock = threading.Lock()

# Domínios do MV (verificados nos dados da base)
TP_ESCALA = {"A": "Consulta", "I": "Exame / item", "L": "Livre"}
TP_AGENDA = TP_ESCALA
DIAS_SEMANA = {1: "Domingo", 2: "Segunda", 3: "Terça", 4: "Quarta",
               5: "Quinta", 6: "Sexta", 7: "Sábado"}
DIAS_SEMANA_CURTO = {1: "Dom", 2: "Seg", 3: "Ter", 4: "Qua",
                     5: "Qui", 6: "Sex", 7: "Sáb"}
# TP_OPERACAO gravado em LOG_OPERA_AGENDA_CENTRAL. Só usamos os códigos cujo
# significado foi confirmado nos registros existentes da base.
OP_AGENDAMENTO = "A"
OP_CANCELA_PACIENTE = "CP"
OP_BLOQUEIO = "B"
OP_DESBLOQUEIO = "D"
OP_TRANSFERENCIA = "T"
OP_EXCLUSAO = "E"
OP_ALTERACAO = "AA"
DS_TELA = "PAINEL_CALL_CENTER"


def _load_env() -> dict[str, str]:
    out: dict[str, str] = {}
    for path in _ENV_FILES:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip()
    out.update({k: v for k, v in os.environ.items() if k.startswith(("ORACLE_", "CC_"))})
    return out


CFG = _load_env()
ESCRITA_LIBERADA = CFG.get("CC_ESCRITA", "0") == "1"


class MVErro(Exception):
    """Erro de regra de negócio — vira 400 na API, com a mensagem para a tela."""


class SomenteLeitura(MVErro):
    """Tentativa de escrita com CC_ESCRITA=0."""


def _get_pool() -> oracledb.ConnectionPool:
    global _pool
    if _pool is not None:
        return _pool
    with _pool_lock:
        if _pool is not None:
            return _pool
        lib = CFG["ORACLE_CLIENT_LIB_DIR"]
        if not os.path.isabs(lib):
            lib = str(BASE_DIR.parent / lib)
        try:
            oracledb.init_oracle_client(lib_dir=lib)
        except oracledb.ProgrammingError:
            pass  # já inicializado neste processo
        _pool = oracledb.create_pool(
            user=CFG["ORACLE_USER"], password=CFG["ORACLE_PASSWORD"],
            dsn=f"//{CFG['ORACLE_HOST']}:{CFG['ORACLE_PORT']}/{CFG['ORACLE_SERVICE']}",
            min=1, max=int(CFG.get("CC_ORACLE_POOL_MAX", "6")), increment=1,
            getmode=oracledb.POOL_GETMODE_WAIT, timeout=300,
        )
        return _pool


def _rows(cur) -> list[dict[str, Any]]:
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def consulta(sql: str, **binds: Any) -> list[dict[str, Any]]:
    with _get_pool().acquire() as con, con.cursor() as cur:
        cur.execute(sql, binds)
        return _rows(cur)


def consulta_um(sql: str, **binds: Any) -> dict[str, Any] | None:
    out = consulta(sql, **binds)
    return out[0] if out else None


# ── Escrita ────────────────────────────────────────────────────────────────

def _guard() -> None:
    if not ESCRITA_LIBERADA:
        raise SomenteLeitura(
            "Painel em modo somente-leitura (CC_ESCRITA=0). "
            "A ação foi validada mas nada foi gravado no MV."
        )


def _log_mv(cur, *, tp_operacao: str, cd_agenda: int | None = None,
            cd_it: int | None = None, cd_paciente: int | None = None,
            nm_paciente: str | None = None, usuario: str,
            motivo: str | None = None, cd_tipo_bloqueio: int | None = None,
            cd_mot_canc: int | None = None, cd_prestador: int | None = None,
            cd_setor: int | None = None, dt_agenda: dt.date | None = None,
            hr_agenda: dt.datetime | None = None,
            cd_escala: int | None = None) -> None:
    """Grava a operação no log do próprio MV, como as telas do MV fazem."""
    cur.execute(
        """
        INSERT INTO DBAMV.LOG_OPERA_AGENDA_CENTRAL
            (CD_LOG_OPERA_AGENDA, DT_OPERA_AGENDA, TP_OPERACAO, CD_AGENDA_CENTRAL,
             CD_USUARIO, HR_INICIO_OPERACAO, HR_FIM_OPERACAO, DS_MOTIVO,
             CD_PACIENTE, NM_PACIENTE, CD_IT_AGENDA_CENTRAL, CD_ESCALA_CENTRAL,
             CD_PRESTADOR, CD_SETOR, DT_AGENDA, HR_AGENDA,
             CD_TIPO_BLOQUEIO, CD_MOT_CANC, DS_TELA)
        VALUES
            (DBAMV.SEQ_LOG_OPERA_AGENDA_CENTRAL.NEXTVAL, SYSDATE, :tp, :age,
             :usu, SYSDATE, SYSDATE, :motivo,
             :pac, :nm, :it, :esc,
             :prest, :setor, :dtage, :hrage,
             :tpbloq, :motcanc, :tela)
        """,
        tp=tp_operacao, age=cd_agenda, usu=usuario[:30], motivo=(motivo or None),
        pac=cd_paciente, nm=(nm_paciente or None)[:200] if nm_paciente else None,
        it=cd_it, esc=cd_escala, prest=cd_prestador, setor=cd_setor,
        dtage=dt_agenda, hrage=hr_agenda, tpbloq=cd_tipo_bloqueio,
        motcanc=cd_mot_canc, tela=DS_TELA,
    )


class Transacao:
    """Bloco de escrita: commit no fim, rollback em erro, rollback em simulação."""

    def __init__(self) -> None:
        self.simulado = not ESCRITA_LIBERADA

    def __enter__(self):
        self._con = _get_pool().acquire()
        self._cur = self._con.cursor()
        return self._cur

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None and not self.simulado:
                self._con.commit()
            else:
                self._con.rollback()
        finally:
            self._cur.close()
            self._con.close()
        return False
