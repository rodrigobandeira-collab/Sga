"""Fluxo Particular do Geral: lançar a solicitação e completar os dados do
paciente (o quadro é /fluxo_particular, em autorizacao.py; a regra das etapas
em app/utils/fluxo_particular.py)."""
import os

from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for

from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required, perfil_required
from app.utils import fluxo_particular as fp

bp = Blueprint("particular", __name__, url_prefix="/fluxo_particular")
# Formulário que o paciente abre pelo link (sem login): app/templates/particular/publico.html
publico = Blueprint("particular_publico", __name__, url_prefix="/paciente")


def _usuario():
    u = session.get("user")
    nome = (u.get("Nome") if isinstance(u, dict) else None) or session.get("usuario_nome") or session.get("UsuarioNome")
    uid = session.get("usuario_id") or (u.get("UsuarioID") if isinstance(u, dict) else None)
    return (int(uid) if str(uid or "").isdigit() else None), (nome or "Usuário")


def _tem_geral():
    return fp.MARCA in (session.get("marcas_permitidas") or [])


@bp.route("/nova", methods=["GET", "POST"])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "FluxoParticular")
def nova():
    if not _tem_geral():
        flash("Seu usuário não tem acesso ao Geral (MAX DAY HOSPITAL).", "error")
        return redirect(url_for("core.index"))
    form = request.form if request.method == "POST" else {}
    erro = None
    if request.method == "POST":
        uid, nome = _usuario()
        sid, erro = fp.criar({
            "paciente_id": form.get("paciente_id") if form.get("modo_paciente") == "mv" else None,
            "nome": form.get("nome"), "telefone": form.get("telefone"),
            "contato_medico_telefone": form.get("contato_medico_telefone"),
            "contato_medico_nome": form.get("contato_medico_nome"),
            "medico_cod": form.get("medico_cod"), "medico_nome": form.get("medico_nome"),
        }, usuario_id=uid, usuario_nome=nome)
        if sid:
            flash(f"Solicitação particular {sid} lançada em Solicitações.")
            return redirect(url_for("autorizacao.fluxo_particular", status_id=fp.SOLICITACAO, busca=sid))
    return render_template("particular/nova.html", form=form, erro=erro)


@bp.route("/<sid>/dados", methods=["GET", "POST"])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "FluxoParticular")
def dados(sid):
    if not _tem_geral():
        flash("Seu usuário não tem acesso ao Geral (MAX DAY HOSPITAL).", "error")
        return redirect(url_for("core.index"))
    sid = (sid or "").strip().upper()
    fp.garantir()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        atual = fp.ler(cur, sid)
        etapa = fp.etapa_atual(cur, sid) if atual else None
    finally:
        cur.close()
        conn.close()
    if not atual:
        flash(f"A guia {sid} não é do Fluxo Particular.")
        return redirect(url_for("autorizacao.fluxo_particular"))
    proximo = request.values.get("proximo") or ""

    erros = []
    if request.method == "POST":
        d, erros = fp.validar(request.form, parcial=True)
        plano = None
        if not erros:
            # Guia sem prontuário: CPF achado no MV liga o prontuário escolhido;
            # não achado (ou "cadastrar novo"), cadastra o paciente no MV.
            plano, erro_mv = fp.plano_prontuario(sid, d, request.form)
            if erro_mv:
                erros.append(erro_mv)
        if not erros:
            uid, nome = _usuario()
            extra = fp.salvar_dados(sid, d, usuario_id=uid, usuario_nome=nome, ligar_cpf=False)
            try:
                msg_mv = fp.executar_prontuario(sid, plano, usuario_id=uid, usuario_nome=nome)
            except Exception as e:
                print(f"[PARTICULAR] prontuário de {sid}: {e}")
                msg_mv = f"Atenção: não foi possível ligar/cadastrar o paciente no MV ({e})."
            flash("Dados do paciente salvos." + "".join(f" {x}" for x in (extra, msg_mv) if x))
            if proximo == "orcamento":
                return redirect(url_for("orcamento.novo", solicitacao=sid,
                                        voltar=url_for("autorizacao.fluxo_particular", status_id=fp.ORCAMENTO)))
            # Pago esperando só os dados: já libera.
            try:
                if fp.sincronizar(sid, ligar_pagamentos=False):
                    flash("Pagamento já registrado: a guia foi para Liberado para agendamento.")
                    etapa = fp.LIBERADO
            except Exception as e:
                print(f"[PARTICULAR] sincronizar após os dados: {e}")
            return redirect(url_for("autorizacao.fluxo_particular", status_id=etapa or fp.SOLICITACAO, busca=sid))
        valores = dict(request.form)
    else:
        # Paciente do MV: o que o cadastro de lá já tem preenche o que falta aqui.
        valores = fp.valores_iniciais(atual)
    return render_template("particular/dados.html", sid=sid, guia=atual, v=valores, erros=erros,
                           campos=fp.CAMPOS, proximo=proximo)


@bp.route("/<sid>/nome", methods=["POST"])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "FluxoParticular")
def nome(sid):
    """Corrige só o nome do paciente, sem exigir os outros dados (Completar dados)."""
    if not _tem_geral():
        flash("Seu usuário não tem acesso ao Geral (MAX DAY HOSPITAL).", "error")
        return redirect(url_for("core.index"))
    sid = (sid or "").strip().upper()
    fp.garantir()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        existe = fp.ler(cur, sid)
    finally:
        cur.close()
        conn.close()
    if not existe:
        flash(f"A guia {sid} não é do Fluxo Particular.", "error")
        return redirect(url_for("autorizacao.fluxo_particular"))
    uid, usuario = _usuario()
    ok, msg = fp.salvar_nome(sid, request.form.get("NomeCompleto"), usuario_id=uid, usuario_nome=usuario)
    flash(msg, "success" if ok else "error")
    return redirect(url_for("particular.dados", sid=sid, proximo=request.form.get("proximo") or None))


@bp.route("/<sid>/contatos", methods=["POST"])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "FluxoParticular")
def contatos(sid):
    """Telefone do paciente e contato do médico (tela Dados do paciente)."""
    if not _tem_geral():
        flash("Seu usuário não tem acesso ao Geral (MAX DAY HOSPITAL).", "error")
        return redirect(url_for("core.index"))
    sid = (sid or "").strip().upper()
    uid, nome = _usuario()
    ok, msg = fp.salvar_contatos(sid, request.form.get("telefone_paciente"), request.form.get("contato_medico_telefone"),
                                 request.form.get("contato_medico_nome"), usuario_id=uid, usuario_nome=nome)
    flash(msg, "success" if ok else "error")
    return redirect(url_for("particular.dados", sid=sid))


@bp.route("/<sid>/cpf_mv")
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "FluxoParticular")
def cpf_mv(sid):
    """Completar dados: pacientes do MV com o CPF digitado (para ligar o prontuário)."""
    cpf = fp.so_digitos(request.args.get("cpf"))
    if len(cpf) != 11 or not fp.cpf_valido(cpf):
        return jsonify(ok=False, erro="CPF inválido."), 400
    try:
        return jsonify(ok=True, achados=fp.pacientes_mv_por_cpf(cpf))
    except Exception as e:
        print(f"[PARTICULAR] CPF no MV: {e}")
        return jsonify(ok=False, erro="Não foi possível consultar o MV agora."), 502


@bp.route("/<sid>/agendar")
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "FluxoParticular")
def agendar(sid):
    """Agendamento rápido: guia sem prontuário vai como paciente sem cadastro
    (aviso no MV só com nome, sexo, telefone e idade, como o NEOH) e abre a
    tela de agendar de sempre."""
    if not _tem_geral():
        flash("Seu usuário não tem acesso ao Geral (MAX DAY HOSPITAL).", "error")
        return redirect(url_for("core.index"))
    sid = (sid or "").strip().upper()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        guia = fp.ler(cur, sid)
        etapa = fp.etapa_atual(cur, sid) if guia else None
        pode = bool(guia) and fp.pode_agendar_rapido(cur, sid, etapa)
        cur.execute("SELECT AutorizacaoID FROM autorizacao WHERE SolicitacaoID=%s", (sid,))
        aut = (cur.fetchone() or {}).get("AutorizacaoID")
    finally:
        cur.close()
        conn.close()
    if not guia:
        flash(f"A guia {sid} não é do Fluxo Particular.", "error")
        return redirect(url_for("autorizacao.fluxo_particular"))
    if not pode:
        flash("O agendamento rápido é feito em Solicitações, em Liberado para agendamento ou depois do orçamento feito (Aguardando pagamento).", "error")
        return redirect(url_for("autorizacao.fluxo_particular", status_id=etapa, busca=sid))
    _uid, nome = _usuario()
    try:
        fp.preparar_agendamento(sid, usuario_nome=nome)
    except Exception as e:
        print(f"[PARTICULAR] agendamento rápido de {sid}: {e}")
        flash(f"Não foi possível preparar o agendamento: {e}", "error")
        return redirect(url_for("autorizacao.fluxo_particular", status_id=etapa, busca=sid))
    return redirect(url_for("cirurgia.agendar_cirurgia", solicitacao_id=sid, autorizacao=aut or "",
                            origem=url_for("autorizacao.fluxo_particular", status_id=etapa, busca=sid)))


@bp.route("/<sid>/liberar", methods=["POST"])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "FluxoParticular")
def liberar(sid):
    """Administrador: libera um card específico para agendamento sem o pagamento."""
    if not _tem_geral():
        return jsonify(ok=False, erro="Seu usuário não tem acesso ao Geral."), 403
    if not fp.eh_admin():
        return jsonify(ok=False, erro="Só o administrador libera para agendamento sem o pagamento."), 403
    uid, nome = _usuario()
    ok, msg = fp.liberar_pelo_admin((sid or "").strip().upper(), (request.get_json(silent=True) or request.form).get("motivo"),
                                    usuario_id=uid, usuario_nome=nome)
    return jsonify(ok=ok, mensagem=msg, erro=None if ok else msg), (200 if ok else 400)


@bp.route("/<sid>/link", methods=["POST"])
@login_required
@perfil_required("Autorizacao", "AutorizacaoOrientador", "FluxoParticular")
def gerar_link(sid):
    """Link para o paciente preencher os dados (uso único, LINK_DIAS dias).
    O anterior da guia deixa de valer."""
    if not _tem_geral():
        return jsonify(ok=False, erro="Seu usuário não tem acesso ao Geral."), 403
    sid = (sid or "").strip().upper()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        guia = fp.ler(cur, sid)
    finally:
        cur.close()
        conn.close()
    if not guia:
        return jsonify(ok=False, erro=f"A guia {sid} não é do Fluxo Particular."), 404
    uid, nome = _usuario()
    token, expira = fp.gerar_link(sid, usuario_id=uid, usuario_nome=nome)
    base = os.getenv("SGC_URL_PUBLICA", "https://agendamento.maxdayhospital.com").rstrip("/")
    url = base + url_for("particular_publico.cadastro", token=token)
    fone = fp.so_digitos(guia.get("PacienteTelefone"))
    if fone and not fone.startswith("55"):
        fone = "55" + fone
    primeiro = (guia.get("PacienteNome") or "").split(" ")[0].title()
    msg = (f"Olá{(' ' + primeiro) if primeiro else ''}! Aqui é do Max Day Hospital. Para seguirmos com o seu "
           f"atendimento particular, preencha seus dados neste link (vale até {expira:%d/%m/%Y}): {url}")
    return jsonify(ok=True, url=url, expira=expira.strftime("%d/%m/%Y %H:%M"), mensagem=msg,
                   whatsapp=(f"https://wa.me/{fone}" if len(fone) >= 12 else "https://wa.me/"))


@publico.route("/cadastro/<token>", methods=["GET", "POST"])
def cadastro(token):
    """O paciente preenche os próprios dados. Nada da guia aparece além do
    primeiro nome; o link vale uma vez."""
    sid = fp.guia_do_link(token)
    if not sid:
        return render_template("particular/publico.html", estado="invalido"), 404
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        guia = fp.ler(cur, sid) or {}
    finally:
        cur.close()
        conn.close()
    primeiro = (guia.get("PacienteNome") or "").split(" ")[0].title()
    # O paciente confere o que o sistema já tem e completa o resto.
    erros, valores = [], (fp.valores_iniciais(guia) if request.method == "GET" else {})
    if request.method == "POST":
        d, erros = fp.validar(request.form)
        if not erros:
            if fp.dados_pelo_link(token, d):
                return render_template("particular/publico.html", estado="ok", primeiro=primeiro)
            return render_template("particular/publico.html", estado="invalido"), 404
        valores = {k: request.form.get(k, "") for k, _r, _o in fp.CAMPOS}
    return render_template("particular/publico.html", estado="form", primeiro=primeiro, v=valores,
                           erros=erros, campos=fp.CAMPOS)
