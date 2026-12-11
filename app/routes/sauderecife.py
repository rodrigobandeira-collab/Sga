"""Saúde Recife: rodar agora o ciclo da automação do portal e ver o que ela fez numa guia (app/utils/sauderecife_auto.py)."""
import threading

from flask import Blueprint, jsonify, request, session
from flask_login import login_required

from app.utils.database import get_mysql_connection

bp = Blueprint("sauderecife", __name__, url_prefix="/sauderecife")
_rodando = threading.Event()


@bp.route("/ciclo", methods=["POST"])
@login_required
def ciclo():
    """Roda um ciclo agora, em segundo plano (administrador e gestor)."""
    if session.get("perfil_id") not in (1, 2):
        return jsonify(ok=False, erro="Só administrador ou gestor."), 403
    if _rodando.is_set():
        return jsonify(ok=False, erro="Já tem um ciclo rodando.")
    from app.utils import sauderecife_auto

    def rodar():
        _rodando.set()
        try:
            sauderecife_auto.rodar_uma_vez()
        finally:
            _rodando.clear()
    threading.Thread(target=rodar, name="sr-portal-manual", daemon=True).start()
    return jsonify(ok=True, mensagem="Ciclo do portal Saúde Recife iniciado. Os cards se atualizam ao terminar.")


@bp.route("/estado/<solicitacao_id>")
@login_required
def estado(solicitacao_id):
    from app.utils import sauderecife_auto
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        sauderecife_auto.garantir(cur)
        cur.execute("SELECT * FROM sr_portal WHERE SolicitacaoID = %s", (solicitacao_id,))
        r = cur.fetchone()
        return jsonify(ok=True, estado=r)
    finally:
        cur.close()
        conn.close()


# ==========================================================
# Ajustar pendência da automação: abre só os campos que faltam
# ==========================================================
def _nome_usuario():
    return (session.get("UsuarioNome") or (session.get("user") or {}).get("Nome")
            or session.get("nome") or "Usuário")


@bp.route("/ajustar/<solicitacao_id>", methods=["GET"])
@login_required
def ajustar_ver(solicitacao_id):
    """O que falta na guia para a automação pedir no portal, campo a campo."""
    from app.utils import sauderecife_auto
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("""SELECT MAX(PacienteNome) Paciente, MAX(PacienteID) Pront FROM solicitacoes
                        WHERE SolicitacaoID = %s""", (solicitacao_id,))
        g = cur.fetchone() or {}
        cur.execute("SELECT Mensagem FROM sr_portal WHERE SolicitacaoID = %s", (solicitacao_id,))
        msg = (cur.fetchone() or {}).get("Mensagem") or ""
        campos = sauderecife_auto.ajustes(cur, solicitacao_id)
        return jsonify(ok=True, paciente=g.get("Paciente"), prontuario=g.get("Pront"),
                       mensagem=msg, campos=campos)
    except Exception as e:
        print(f"[SR_AJUSTAR] {solicitacao_id}: {e}")
        return jsonify(ok=False, erro="Não foi possível ler o que falta na guia."), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/ajustar/<solicitacao_id>", methods=["POST"])
@login_required
def ajustar_salvar(solicitacao_id):
    """Grava os campos e, se não faltar mais nada, devolve a guia para a automação pedir."""
    from app.utils import sauderecife_auto
    from app.routes.auditoria import auditar_acao
    dados = request.get_json(silent=True) or {}
    usuario = _nome_usuario()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("SET @usuario_id = %s", (session.get("usuario_id") or session.get("UsuarioID") or 0,))
        feitos, erros = sauderecife_auto.aplicar_ajustes(cur, solicitacao_id, dados, usuario)
        conn.commit()
        restam = sauderecife_auto.ajustes(cur, solicitacao_id)
        devolvida = False
        if not restam and not erros:
            erro = sauderecife_auto.devolver_para_pedir(cur, solicitacao_id, usuario,
                                                        feitos or ["documentos conferidos"])
            if erro:
                erros.append(f"guia não voltou para Pré Autorização: {erro}")
            else:
                devolvida = True
            conn.commit()
        if devolvida:
            # "Salvar e pedir no portal": pede já, sem esperar a rodada de 30 minutos.
            threading.Thread(target=sauderecife_auto.pedir_agora, args=(solicitacao_id, usuario),
                             name=f"sr-pedir-{solicitacao_id}", daemon=True).start()
    except Exception as e:
        conn.rollback()
        print(f"[SR_AJUSTAR] gravar {solicitacao_id}: {e}")
        return jsonify(ok=False, erro="Não foi possível gravar os ajustes."), 500
    finally:
        cur.close()
        conn.close()
    if feitos or devolvida:
        try:
            auditar_acao(modulo="Autorizacao", acao="AJUSTAR_PENDENCIA_SR",
                         descricao=f"Pendência do Saúde Recife ajustada: {', '.join(feitos)}",
                         solicitacao_id=solicitacao_id, campos={"Feitos": feitos, "Erros": erros},
                         origem="SGC")
        except Exception as e:
            print(f"[SR_AJUSTAR] auditoria: {e}")
    return jsonify(ok=not erros, feitos=feitos, erros=erros, restam=restam, devolvida=devolvida)


@bp.route("/pedir/<solicitacao_id>", methods=["POST"])
@login_required
def pedir(solicitacao_id):
    """Botão "Pedir pela automação": pede esta guia no portal agora, em segundo plano."""
    from app.utils import sauderecife_auto
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("""SELECT MAX(s.ConvenioCod) Conv,
                              (SELECT h.StatusID FROM autorizacaostatushistorico h WHERE h.SolicitacaoID = %s
                                ORDER BY h.StatusHistoricoID DESC LIMIT 1) Etapa,
                              (SELECT Etapa FROM sr_portal WHERE SolicitacaoID = %s) Portal
                         FROM solicitacoes s WHERE s.SolicitacaoID = %s""",
                    (solicitacao_id, solicitacao_id, solicitacao_id))
        g = cur.fetchone() or {}
    finally:
        cur.close()
        conn.close()
    if not sauderecife_auto.pode_pedir_agora(g.get("Etapa"), g.get("Conv"), g.get("Portal")):
        return jsonify(ok=False, erro="Só guia do Saúde Recife em Pré Autorização, ainda não pedida no portal."), 400
    usuario = _nome_usuario()
    threading.Thread(target=sauderecife_auto.pedir_agora, args=(solicitacao_id, usuario),
                     name=f"sr-pedir-{solicitacao_id}", daemon=True).start()
    return jsonify(ok=True, mensagem="Pedido enviado à automação. Em 1 a 2 minutos o card mostra o número da guia "
                                     "do portal ou o que faltou.")


# ==========================================================
# De-para TUSS → código do Saúde Recife (sr_procedimento)
# ==========================================================
# A automação só pede no portal o procedimento que tem aqui o código do Saúde Recife. Guia com TUSS fora da
# tabela espera em Pré Autorização; ao cadastrar o código, a próxima rodada pede.
from app.utils.decorators import bloquear_perfil_sus, login_required as _login_sga  # noqa: E402


def _pode_editar_de_para():
    return session.get("perfil_id") in (1, 2)


@bp.route("/procedimentos")
@_login_sga
@bloquear_perfil_sus
def procedimentos():
    from flask import render_template
    from app.utils import sauderecife_auto
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        itens = sauderecife_auto.de_para(cur)
        faltam = sauderecife_auto.tuss_sem_codigo(cur)
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return render_template("configuracoes/sr_procedimentos.html", itens=itens, faltam=faltam,
                           pode_editar=_pode_editar_de_para())


@bp.route("/procedimentos/salvar", methods=["POST"])
@_login_sga
@bloquear_perfil_sus
def procedimentos_salvar():
    if not _pode_editar_de_para():
        return jsonify(ok=False, erro="Só administrador ou gestor altera o de-para."), 403
    from app.utils import sauderecife_auto
    from app.routes.auditoria import auditar_acao
    d = request.get_json(silent=True) or {}
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        erro = sauderecife_auto.salvar_de_para(cur, d.get("tuss"), d.get("codigo_sr"), d.get("descricao"),
                                               bool(d.get("anestesia", True)), bool(d.get("ativo", True)))
        if erro:
            return jsonify(ok=False, erro=erro), 400
        conn.commit()
    finally:
        cur.close()
        conn.close()
    try:
        auditar_acao(modulo="SaudeRecife", acao="DE_PARA",
                     descricao=f"TUSS {d.get('tuss')} → Saúde Recife {d.get('codigo_sr')} "
                               f"({'ativo' if d.get('ativo', True) else 'inativo'}) por {_nome_usuario()}")
    except Exception as e:
        print(f"[SR_DE_PARA] auditoria: {e}")
    return jsonify(ok=True)


@bp.route("/procedimentos/buscar", methods=["POST"])
@_login_sga
@bloquear_perfil_sus
def procedimentos_buscar():
    """Procura códigos na tabela do portal (só leitura). Demora: o portal abre num navegador."""
    if not _pode_editar_de_para():
        return jsonify(ok=False, erro="Só administrador ou gestor."), 403
    from app.utils import sauderecife_auto
    textos = (request.get_json(silent=True) or {}).get("textos") or []
    try:
        return jsonify(ok=True, achados=sauderecife_auto.buscar_no_portal(textos))
    except Exception as e:
        print(f"[SR_DE_PARA] busca: {e}")
        return jsonify(ok=False, erro=str(e).splitlines()[0][:300]), 500
