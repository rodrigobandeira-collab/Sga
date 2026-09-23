#!/usr/bin/env python3
"""
Painel de agenda do call-center — MV (Oracle), independente do Metabase.

Navegação em drill-down:
    /mapa                mapa do dia: recursos × horários  →  clique no bloco
    /                    escalas abertas  →  clique
    /escala/<cd>         dias gerados da escala  →  clique no dia
    /agenda/<cd>         grade de horários do dia (tela de agendamento)
    /pacientes           busca de paciente e seus agendamentos
    /auditoria           o que o painel gravou (ou simulou)

A API fica sob /api. Escrita só ocorre com CC_ESCRITA=1 no .env; fora disso as
ações são validadas e respondidas como simulação.
"""
from __future__ import annotations

import datetime as dt
import functools
import os
import secrets
from typing import Any

from flask import (Flask, jsonify, redirect, render_template, request, session,
                   url_for)

import auditoria
import consultas
import escalas_ops
import operacoes
import usuarios
from mv import CFG, ESCRITA_LIBERADA, MVErro, SomenteLeitura


class PrefixoProxy:
    """Faz o app funcionar publicado em um subcaminho do nginx (ex.: /callcenter/).

    Sem isso, url_for geraria /static/app.css em vez de /callcenter/static/app.css
    e a tela abriria sem CSS e com os links quebrados. O nginx precisa mandar
    `proxy_set_header X-Forwarded-Prefix /callcenter;` — quando o cabeçalho não
    vem (acesso direto na porta), nada muda.
    """

    def __init__(self, app, prefixo_fixo: str = ""):
        self.app = app
        self.prefixo_fixo = prefixo_fixo

    def __call__(self, environ, start_response):
        prefixo = (environ.get("HTTP_X_FORWARDED_PREFIX")
                   or self.prefixo_fixo or "").rstrip("/")
        if prefixo:
            environ["SCRIPT_NAME"] = prefixo
            caminho = environ.get("PATH_INFO", "")
            if caminho.startswith(prefixo):
                environ["PATH_INFO"] = caminho[len(prefixo):] or "/"
        esquema = environ.get("HTTP_X_FORWARDED_PROTO")
        if esquema:
            environ["wsgi.url_scheme"] = esquema
        return self.app(environ, start_response)


app = Flask(__name__)
app.wsgi_app = PrefixoProxy(app.wsgi_app, CFG.get("CC_PREFIXO", ""))
app.secret_key = CFG.get("CC_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=dt.timedelta(hours=12),
    JSON_SORT_KEYS=False,
)


# ── Sessão e permissões ────────────────────────────────────────────────────

def _usuario() -> dict[str, Any] | None:
    return session.get("usuario")


def login_obrigatorio(f):
    @functools.wraps(f)
    def wrapper(*a, **kw):
        if not _usuario():
            if request.path.startswith("/api/"):
                return jsonify({"erro": "sessão expirada"}), 401
            return redirect(url_for("login", next=request.path))
        return f(*a, **kw)
    return wrapper


def exige_perfil(*perfis: str):
    def deco(f):
        @functools.wraps(f)
        def wrapper(*a, **kw):
            u = _usuario()
            if not u:
                return jsonify({"erro": "sessão expirada"}), 401
            if u["perfil"] not in perfis:
                return jsonify({
                    "erro": f"Seu perfil ({u['perfil']}) não permite esta ação."
                }), 403
            return f(*a, **kw)
        return wrapper
    return deco


@app.context_processor
def _globais():
    return {
        "usuario": _usuario(),
        "escrita_liberada": ESCRITA_LIBERADA,
        "hoje": dt.date.today().isoformat(),
    }


@app.route("/login", methods=["GET", "POST"])
def login():
    erro = None
    if request.method == "POST":
        u = usuarios.autentica(request.form.get("login", ""),
                               request.form.get("senha", ""))
        if u:
            session.permanent = True
            session["usuario"] = u
            destino = request.args.get("next") or url_for("tela_escalas")
            return redirect(destino if destino.startswith("/") else url_for("tela_escalas"))
        erro = "Login ou senha inválidos."
    return render_template("login.html", erro=erro)


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ── Telas ──────────────────────────────────────────────────────────────────

@app.get("/")
@login_obrigatorio
def tela_escalas():
    return render_template("escalas.html")


@app.get("/escala/<int:cd>")
@login_obrigatorio
def tela_escala(cd: int):
    esc = consultas.escala(cd)
    if not esc:
        return render_template("erro.html", msg=f"Escala {cd} não encontrada."), 404
    return render_template("escala.html", escala=esc)


@app.get("/agenda/<int:cd>")
@login_obrigatorio
def tela_agenda(cd: int):
    age = consultas.agenda(cd)
    if not age:
        return render_template("erro.html", msg=f"Agenda {cd} não encontrada."), 404
    return render_template("agenda.html", agenda=age)


@app.get("/mapa")
@login_obrigatorio
def tela_mapa():
    """Mapa do dia: recursos × horários, com o que falta gerar."""
    dia = request.args.get("dia") or dt.date.today().isoformat()
    try:
        dt.date.fromisoformat(dia)
    except ValueError:
        dia = dt.date.today().isoformat()
    return render_template("mapa.html", dia=dia)


@app.get("/pacientes")
@login_obrigatorio
def tela_pacientes():
    return render_template("pacientes.html")


@app.get("/auditoria")
@login_obrigatorio
def tela_auditoria():
    return render_template("auditoria.html")


# ── API: leitura ───────────────────────────────────────────────────────────

def _int(nome: str) -> int | None:
    v = request.args.get(nome)
    return int(v) if v and v.strip() else None


@app.get("/api/lookups")
@login_obrigatorio
def api_lookups():
    return jsonify(consultas.lookups())


@app.get("/api/escalas")
@login_obrigatorio
def api_escalas():
    return jsonify(consultas.escalas(
        so_ativas=request.args.get("todas") != "1",
        cd_setor=_int("setor"), cd_prestador=_int("prestador"),
        dia_semana=_int("dia"), tp_escala=request.args.get("tipo") or None,
        busca=request.args.get("q") or None,
    ))


@app.get("/api/escalas/<int:cd>")
@login_obrigatorio
def api_escala(cd: int):
    esc = consultas.escala(cd)
    if not esc:
        return jsonify({"erro": "escala não encontrada"}), 404
    return jsonify({
        "escala": esc,
        "horarios": consultas.escala_horarios(cd),
        "convenios": consultas.escala_convenios(cd),
        "itens": consultas.escala_itens(cd),
    })


@app.get("/api/escalas/<int:cd>/dias")
@login_obrigatorio
def api_escala_dias(cd: int):
    hoje = dt.date.today()
    ini = request.args.get("ini") or hoje.isoformat()
    fim = request.args.get("fim") or (hoje + dt.timedelta(days=90)).isoformat()
    return jsonify(consultas.dias(cd_escala=cd, dt_ini=ini, dt_fim=fim))


@app.get("/api/dias")
@login_obrigatorio
def api_dias():
    """Agenda do dia por médico/setor — a visão 'o que tem hoje'."""
    hoje = dt.date.today()
    ini = request.args.get("ini") or hoje.isoformat()
    fim = request.args.get("fim") or ini
    return jsonify(consultas.dias(cd_prestador=_int("prestador"),
                                  cd_setor=_int("setor"), dt_ini=ini, dt_fim=fim))


@app.get("/api/mapa")
@login_obrigatorio
def api_mapa():
    """Tudo de um dia, agrupado por recurso (a tela /mapa)."""
    dia = request.args.get("dia") or dt.date.today().isoformat()
    return jsonify(consultas.mapa_dia(dia, cd_setor=_int("setor")))


@app.get("/api/mapa/faixa")
@login_obrigatorio
def api_mapa_faixa():
    """Totais por dia — a régua de dias do topo do mapa."""
    hoje = dt.date.today()
    ini = request.args.get("ini") or hoje.isoformat()
    fim = request.args.get("fim") or (dt.date.fromisoformat(ini)
                                      + dt.timedelta(days=13)).isoformat()
    return jsonify(consultas.mapa_faixa(ini, fim, cd_setor=_int("setor")))


@app.get("/api/agendas/<int:cd>")
@login_obrigatorio
def api_agenda(cd: int):
    age = consultas.agenda(cd)
    if not age:
        return jsonify({"erro": "agenda não encontrada"}), 404
    return jsonify({"agenda": age, "slots": consultas.slots(cd)})


@app.get("/api/agendas/<int:cd>/historico")
@login_obrigatorio
def api_agenda_historico(cd: int):
    return jsonify({"itens": consultas.historico_agenda(cd),
                    "operacoes": consultas.OPERACOES_LOG})


@app.get("/api/pacientes")
@login_obrigatorio
def api_pacientes():
    return jsonify(consultas.busca_paciente(request.args.get("q", "")))


@app.get("/api/pacientes/agendamentos")
@login_obrigatorio
def api_pacientes_agendamentos():
    cd = _int("cd")
    nome = request.args.get("nome") or None
    if not cd and not nome:
        return jsonify({"erro": "informe cd ou nome"}), 400
    return jsonify(consultas.agendamentos_paciente(cd_paciente=cd, nome=nome))


@app.get("/api/prestadores")
@login_obrigatorio
def api_prestadores():
    return jsonify(consultas.prestadores_busca(request.args.get("q", "")))


@app.get("/api/itens-agendamento")
@login_obrigatorio
def api_itens():
    return jsonify(consultas.itens_agendamento(request.args.get("q", "")))


@app.get("/api/auditoria")
@login_obrigatorio
def api_auditoria():
    return jsonify(auditoria.listar(limite=int(request.args.get("limite", 200)),
                                    usuario=request.args.get("usuario") or None,
                                    acao=request.args.get("acao") or None))


# ── API: escrita ───────────────────────────────────────────────────────────

def _body() -> dict[str, Any]:
    return request.get_json(silent=True) or {}


def _executa(fn, **kw):
    """Roda a operação traduzindo erro de regra em 400 e registrando a falha."""
    u = _usuario()
    try:
        return jsonify(fn(usuario=u["cd_usuario_mv"], **kw))
    except SomenteLeitura as e:
        return jsonify({"ok": False, "simulado": True, "erro": str(e)}), 200
    except MVErro as e:
        auditoria.registrar(acao=fn.__name__, usuario=u["cd_usuario_mv"],
                            alvo=kw, detalhe={}, afetados=0,
                            simulado=not ESCRITA_LIBERADA, erro=str(e))
        return jsonify({"ok": False, "erro": str(e)}), 400
    except Exception as e:                                   # erro técnico
        app.logger.exception("falha em %s", fn.__name__)
        auditoria.registrar(acao=fn.__name__, usuario=u["cd_usuario_mv"],
                            alvo=kw, detalhe={}, afetados=0,
                            simulado=not ESCRITA_LIBERADA, erro=repr(e))
        return jsonify({"ok": False, "erro": f"Erro no MV: {e}"}), 500


@app.post("/api/slots/<int:cd_it>/agendar")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ESCREVER)
def api_agendar(cd_it: int):
    b = _body()
    return _executa(operacoes.agendar, cd_it=cd_it,
                    nm_paciente=b.get("nm_paciente", ""),
                    cd_paciente=b.get("cd_paciente"),
                    dt_nascimento=b.get("dt_nascimento"),
                    tp_sexo=b.get("tp_sexo"),
                    cd_convenio=b.get("cd_convenio"),
                    cd_item_agendamento=b.get("cd_item_agendamento"),
                    cd_tip_mar=b.get("cd_tip_mar"),
                    ddd=b.get("ddd"), celular=b.get("celular"),
                    nr_carteira=b.get("nr_carteira"),
                    observacao=b.get("observacao"))


@app.post("/api/slots/<int:cd_it>/cancelar")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ESCREVER)
def api_cancelar(cd_it: int):
    b = _body()
    return _executa(operacoes.cancelar_agendamento, cd_it=cd_it,
                    cd_mot_canc=b.get("cd_mot_canc"), motivo=b.get("motivo"))


@app.post("/api/slots/<int:cd_it>/bloquear")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ESCREVER)
def api_bloquear(cd_it: int):
    b = _body()
    if not b.get("cd_tipo_bloqueio"):
        return jsonify({"ok": False, "erro": "Informe o tipo de bloqueio."}), 400
    return _executa(operacoes.bloquear_horario, cd_it=cd_it,
                    cd_tipo_bloqueio=int(b["cd_tipo_bloqueio"]),
                    motivo=b.get("motivo"))


@app.post("/api/slots/<int:cd_it>/desbloquear")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ESCREVER)
def api_desbloquear(cd_it: int):
    return _executa(operacoes.desbloquear_horario, cd_it=cd_it,
                    motivo=_body().get("motivo"))


@app.post("/api/slots/<int:cd_it>/transferir")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ESCREVER)
def api_transferir(cd_it: int):
    b = _body()
    if not b.get("cd_it_destino"):
        return jsonify({"ok": False, "erro": "Informe o horário de destino."}), 400
    return _executa(operacoes.transferir_agendamento, cd_it_origem=cd_it,
                    cd_it_destino=int(b["cd_it_destino"]), motivo=b.get("motivo"))


@app.post("/api/agendas/<int:cd>/bloquear")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ESCREVER)
def api_bloquear_dia(cd: int):
    b = _body()
    if not b.get("cd_tipo_bloqueio"):
        return jsonify({"ok": False, "erro": "Informe o tipo de bloqueio."}), 400
    return _executa(operacoes.bloquear_dia, cd_agenda=cd,
                    cd_tipo_bloqueio=int(b["cd_tipo_bloqueio"]),
                    motivo=b.get("motivo"))


@app.post("/api/agendas/<int:cd>/desbloquear")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ESCREVER)
def api_desbloquear_dia(cd: int):
    return _executa(operacoes.desbloquear_dia, cd_agenda=cd,
                    motivo=_body().get("motivo"))


@app.post("/api/agendas/<int:cd>/substituir-medico")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ESCREVER)
def api_substituir_medico(cd: int):
    b = _body()
    if not b.get("cd_prestador"):
        return jsonify({"ok": False, "erro": "Informe o médico substituto."}), 400
    return _executa(operacoes.substituir_prestador, cd_agenda=cd,
                    cd_prestador_novo=int(b["cd_prestador"]), motivo=b.get("motivo"))


@app.post("/api/agendas/<int:cd>/cancelar")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ESCREVER)
def api_cancelar_dia(cd: int):
    b = _body()
    return _executa(operacoes.cancelar_dia, cd_agenda=cd, motivo=b.get("motivo"),
                    forcar=bool(b.get("forcar")))


@app.post("/api/agendas/<int:cd>/reativar")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ESCREVER)
def api_reativar_dia(cd: int):
    return _executa(operacoes.reativar_dia, cd_agenda=cd)


@app.post("/api/agendas/<int:cd>/excluir")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ADMINISTRAR)
def api_excluir_dia(cd: int):
    return _executa(operacoes.excluir_dia, cd_agenda=cd, motivo=_body().get("motivo"))


@app.post("/api/escalas")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ADMINISTRAR)
def api_criar_escala():
    b = _body()
    obrigatorios = ("tp_escala", "hr_inicio", "hr_fim", "cd_setor")
    faltando = [c for c in obrigatorios if not b.get(c)]
    if faltando:
        return jsonify({"ok": False, "erro": f"Campos obrigatórios: {', '.join(faltando)}"}), 400
    # dias_semana (vários dias = uma escala por dia) ou tp_dia_semana (um só)
    dias = [int(d) for d in (b.get("dias_semana") or []) if str(d).strip()]
    if not dias and not b.get("tp_dia_semana"):
        return jsonify({"ok": False, "erro": "Escolha pelo menos um dia da semana."}), 400
    return _executa(escalas_ops.criar_escala,
                    tp_escala=b["tp_escala"], dias_semana=dias,
                    tp_dia_semana=int(b["tp_dia_semana"]) if b.get("tp_dia_semana") else None,
                    hr_inicio=b["hr_inicio"], hr_fim=b["hr_fim"],
                    cd_setor=int(b["cd_setor"]),
                    cd_prestador=b.get("cd_prestador"),
                    cd_recurso_central=b.get("cd_recurso_central"),
                    cd_unidade_atendimento=b.get("cd_unidade_atendimento"),
                    qt_atendimento=int(b.get("qt_atendimento") or 0),
                    qt_encaixe=int(b.get("qt_encaixe") or 0),
                    ds_consultorio=b.get("ds_consultorio"),
                    sn_atende_feriado=b.get("sn_atende_feriado", "N"),
                    sn_agenda_publica=b.get("sn_agenda_publica", "N"),
                    cd_multi_empresa=int(b.get("cd_multi_empresa") or 1),
                    horarios=b.get("horarios"), convenios=b.get("convenios"),
                    itens=b.get("itens"),
                    dt_ini=b.get("dt_ini") or None, dt_fim=b.get("dt_fim") or None,
                    tp_periodo=b.get("tp_periodo", "S"))


@app.post("/api/escalas/<int:cd>/status")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ADMINISTRAR)
def api_status_escala(cd: int):
    return _executa(escalas_ops.alterar_status_escala, cd_escala=cd,
                    ativa=bool(_body().get("ativa")))


@app.post("/api/escalas/<int:cd>/previa-geracao")
@login_obrigatorio
def api_previa_geracao(cd: int):
    b = _body()
    try:
        return jsonify(escalas_ops.previa_geracao(
            cd_escala=cd, dt_ini=b.get("dt_ini"), dt_fim=b.get("dt_fim"),
            tp_periodo=b.get("tp_periodo", "S")))
    except MVErro as e:
        return jsonify({"ok": False, "erro": str(e)}), 400


@app.post("/api/escalas/<int:cd>/gerar-agenda")
@login_obrigatorio
@exige_perfil(*usuarios.PODE_ADMINISTRAR)
def api_gerar_agenda(cd: int):
    b = _body()
    if not b.get("dt_ini") or not b.get("dt_fim"):
        return jsonify({"ok": False, "erro": "Informe o período (dt_ini, dt_fim)."}), 400
    return _executa(escalas_ops.gerar_agenda, cd_escala=cd,
                    dt_ini=b["dt_ini"], dt_fim=b["dt_fim"],
                    tp_periodo=b.get("tp_periodo", "S"))


@app.get("/healthz")
def healthz():
    try:
        from mv import consulta_um
        consulta_um("SELECT 1 AS OK FROM DUAL")
        return jsonify({"ok": True, "escrita": ESCRITA_LIBERADA})
    except Exception as e:
        return jsonify({"ok": False, "erro": str(e)}), 503


if __name__ == "__main__":
    app.run(host=CFG.get("CC_HOST", "0.0.0.0"),
            port=int(CFG.get("CC_PORT", "5010")),
            debug=os.environ.get("CC_DEBUG") == "1")
