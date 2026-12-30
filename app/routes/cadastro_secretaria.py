"""Cadastro de secretária pelo link e a lista de aprovação (app/utils/cadastro_secretaria.py)."""
import os

from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for

from app.utils import cadastro_secretaria as cs
from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required, perfil_required

publico = Blueprint("cadastro_publico", __name__)
bp = Blueprint("cadastro_secretaria", __name__, url_prefix="/configuracoes/cadastros_secretaria")


def _acesso():
    """(pode_aprovar, tem_configuracoes) do usuário logado (uma consulta por requisição)."""
    from flask import g
    if "_acesso_cad_sec" in g:
        return g._acesso_cad_sec
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cfg = cs.tem_configuracoes(cur, session.get("perfil_id"))
        apr = cfg or cs.eh_aprovador(cur, session.get("usuario_id"))
        conn.commit()
        g._acesso_cad_sec = (apr, cfg)
        return apr, cfg
    finally:
        cur.close()
        conn.close()


def aprovador_required(so_config=False):
    """Configurações (módulo) ou aprovador escolhido na tela; so_config: só Configurações."""
    from functools import wraps

    def deco(f):
        @wraps(f)
        def w(*a, **k):
            apr, cfg = _acesso()
            if not (cfg if so_config else apr):
                flash("Você não tem permissão para aprovar cadastros de secretárias.", "error")
                return redirect(url_for("core.index"))
            return f(*a, **k)
        return w
    return deco


@bp.app_template_global("pode_aprovar_secretaria")
def pode_aprovar_secretaria():
    if not session.get("usuario_id"):
        return False
    try:
        return _acesso()[0]
    except Exception:
        return False


def _url_publica():
    return os.getenv("SGC_URL_PUBLICA", "https://agendamento.maxdayhospital.com").rstrip("/")


def _ip():
    return (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()


def _autor():
    return (session.get("UsuarioNome") or (session.get("user") or {}).get("Nome") or "Usuário")


# ------------------------------------------------------------------ link público (sem login)
# Link curto (/sec/<token>); o endereço longo do começo continua aceito.
@publico.route("/cadastro/secretaria/<token>", methods=["GET", "POST"])
@publico.route("/sec/<token>", methods=["GET", "POST"])   # este (o de baixo) é o que o url_for monta
def secretaria(token):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        if not cs.token_valido(cur, token):
            return render_template("cadastro_secretaria/publico.html", estado="invalido"), 404
        erros, v = [], {}
        if request.method == "POST":
            if request.form.get("site"):          # campo escondido: só robô preenche
                return render_template("cadastro_secretaria/publico.html", estado="ok", primeiro="")
            mais = request.form.get("Modo") == "medicos"
            if cs.excedeu_limite(cur, _ip()):
                erros = ["Muitos cadastros enviados daqui hoje. Tente amanhã ou fale com a equipe do Max Day Hospital."]
            elif mais:
                d, erros = cs.validar_mais_medicos(cur, request.form)
            else:
                d, erros = cs.validar(cur, request.form)
            if not erros and mais:
                cid = cs.registrar_mais_medicos(cur, d, _ip())
                cur.execute("""INSERT INTO auditoria (UsuarioID, Modulo, Acao, Descricao, Origem)
                               VALUES (%s, 'Configuracoes', 'CADASTRO_SECRETARIA', %s, 'SGC')""",
                            (d["Usuario"]["UsuarioID"],
                             f"Pedido nº {cid} pelo link: {d['Usuario']['Nome']} pede para acrescentar "
                             + ", ".join(m["MedicoNome"] for m in d["Medicos"]) + " (aguardando aprovação)"))
                conn.commit()
                return render_template("cadastro_secretaria/publico.html", estado="ok_medicos",
                                       primeiro=d["Usuario"]["Nome"].split(" ")[0].title())
            if not erros:
                cid = cs.registrar(cur, d, _ip())
                cur.execute("""INSERT INTO auditoria (UsuarioID, Modulo, Acao, Descricao, Origem)
                               VALUES (NULL, 'Configuracoes', 'CADASTRO_SECRETARIA', %s, 'SGC')""",
                            (f"Cadastro de secretária nº {cid} enviado pelo link: {d['Nome']} "
                             f"({len(d['Medicos'])} médico(s)), aguardando aprovação",))
                conn.commit()
                return render_template("cadastro_secretaria/publico.html", estado="ok",
                                       primeiro=d["Nome"].split(" ")[0].title())
            nomes = {m["MedicoCod"]: m["MedicoNome"] for m in cs.medicos(cur)}
            v = {"Nome": request.form.get("Nome") or "", "Telefone": request.form.get("Telefone") or "",
                 "CPF": request.form.get("CPF") or "", "Modo": "medicos" if mais else "novo",
                 "Email": request.form.get("Email") or "",
                 "Medicos": [{"MedicoCod": c, "MedicoNome": nomes[c]} for c in request.form.getlist("Medicos") if c in nomes]}
        conn.commit()
        return render_template("cadastro_secretaria/publico.html", estado="form", erros=erros, v=v,
                               url_busca=url_for("cadastro_publico.buscar_medico", token=token),
                               url_cpf=url_for("cadastro_publico.consultar_cpf", token=token))
    finally:
        cur.close()
        conn.close()


@publico.route("/sec/<token>/cpf", methods=["POST"])
def consultar_cpf(token):
    """Se o CPF já tem cadastro. Não devolve nome nem médicos: para ver e pedir mais
    médicos, a secretária confirma com a senha dela no envio."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        if not cs.token_valido(cur, token):
            return jsonify(estado="invalido"), 404
        cpf = cs.so_digitos(request.form.get("cpf"))
        if not cs.cpf_valido(cpf):
            return jsonify(estado="cpf_invalido")
        estado, _u = cs.situacao_cpf(cur, cpf)
        conn.commit()
        return jsonify(estado=estado)
    finally:
        cur.close()
        conn.close()


@publico.route("/sec/<token>/medicos")
def buscar_medico(token):
    """Busca de médico do link: a lista inteira nunca vai para a página, só até 10 nomes
    que contenham o que foi digitado (3 letras ou mais)."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        if not cs.token_valido(cur, token):
            return jsonify(itens=[]), 404
        itens = [{"MedicoCod": m["MedicoCod"], "MedicoNome": m["MedicoNome"], "CRM": m.get("CRM") or ""}
                 for m in cs.buscar_medicos(cur, request.args.get("q"))]
        return jsonify(itens=itens)
    finally:
        cur.close()
        conn.close()


# ------------------------------------------------------------------ aprovação (Configurações)
@bp.route("/", methods=["GET"])
@login_required
@aprovador_required()
def lista():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        token = cs.token_atual(cur, usuario=_autor())
        aba = "analisados" if request.args.get("aba") == "analisados" else "pendentes"
        pend = cs.listar(cur, "P")
        for r in pend:
            r["MarcasSugeridas"] = cs.marcas_sugeridas(cur, r["MedicosLista"])
            if r.get("Tipo") == "M" and r.get("UsuarioID"):
                r["MedicosAtuais"] = cs.medicos_do_usuario(cur, r["UsuarioID"])
                r["MarcasAtuais"] = cs.marcas_do_usuario(cur, r["UsuarioID"])
                r["MarcasSugeridas"] = list(dict.fromkeys(r["MarcasAtuais"] + r["MarcasSugeridas"]))
        feitos = cs.listar(cur, "X", limite=50)
        _apr, cfg = _acesso()
        lista_aprov = cs.aprovadores(cur) if cfg else []
        usuarios = []
        if cfg:
            cur.execute("""SELECT UsuarioID, Nome, Login FROM usuarios
                            WHERE Ativo = 1 AND COALESCE(PerfilID, 0) NOT IN (7, 11, 12) ORDER BY Nome""")
            usuarios = cur.fetchall()
        conn.commit()
    finally:
        cur.close()
        conn.close()
    link = _url_publica() + url_for("cadastro_publico.secretaria", token=token)
    return render_template("cadastro_secretaria/lista.html", pendentes=pend, feitos=feitos, link=link,
                           marcas=cs.MARCAS, tem_config=cfg, aprovadores=lista_aprov, usuarios=usuarios, aba=aba)


@bp.route("/aprovador", methods=["POST"])
@login_required
@aprovador_required(so_config=True)
def aprovador():
    """Liga/desliga quem aprova cadastros sem ter Configurações (ex.: um gestor)."""
    from app.routes.auditoria import auditar_acao
    uid = request.form.get("UsuarioID", type=int)
    ligar = request.form.get("acao") != "remover"
    if not uid:
        flash("Escolha o usuário.", "error")
        return redirect(url_for("cadastro_secretaria.lista"))
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute("SELECT Nome FROM usuarios WHERE UsuarioID = %s", (uid,))
        u = cur.fetchone()
        if not u:
            flash("Usuário não encontrado.", "error")
            return redirect(url_for("cadastro_secretaria.lista"))
        cs.definir_aprovador(cur, uid, ligar, _autor())
        conn.commit()
    finally:
        cur.close()
        conn.close()
    try:
        auditar_acao(modulo="Configuracoes", acao="CADASTRO_SECRETARIA",
                     descricao=f"{u['Nome']} {'pode agora' if ligar else 'não pode mais'} aprovar cadastros de secretárias "
                               f"(por {_autor()}).")
    except Exception as e:
        print(f"[CADASTRO_SECRETARIA] auditoria: {e}")
    flash(f"{u['Nome']} {'agora aprova' if ligar else 'não aprova mais'} cadastros de secretárias.")
    return redirect(url_for("cadastro_secretaria.lista"))


@bp.route("/medicos")
@login_required
@aprovador_required()
def buscar_medico_aprovacao():
    """Busca de médico na aprovação (trocar ou acrescentar médico)."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        return jsonify(itens=[{"MedicoCod": m["MedicoCod"], "MedicoNome": m["MedicoNome"], "CRM": m.get("CRM") or ""}
                              for m in cs.buscar_medicos(cur, request.args.get("q"), limite=15)])
    finally:
        cur.close()
        conn.close()


@bp.route("/novo_link", methods=["POST"])
@login_required
@aprovador_required()
def novo_link():
    from app.routes.auditoria import auditar_acao
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cs.novo_token(cur, _autor())
        conn.commit()
    finally:
        cur.close()
        conn.close()
    try:
        auditar_acao(modulo="Configuracoes", acao="CADASTRO_SECRETARIA",
                     descricao=f"Novo link de cadastro de secretária gerado por {_autor()} (o anterior deixou de valer).")
    except Exception as e:
        print(f"[CADASTRO_SECRETARIA] auditoria: {e}")
    flash("Novo link gerado. O link anterior não funciona mais.")
    return redirect(url_for("cadastro_secretaria.lista"))


@bp.route("/<int:cid>/aprovar", methods=["POST"])
@login_required
@aprovador_required()
def aprovar(cid):
    from app.routes.auditoria import auditar_acao
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cs.garantir(cur)
        uid, erro = cs.aprovar(cur, cid, request.form.get("Nome"), request.form.getlist("Marcas"),
                               request.form.getlist("Medicos"), _autor())
        if erro:
            conn.rollback()
            flash(erro, "error")
            return redirect(url_for("cadastro_secretaria.lista"))
        conn.commit()
        r = cs.ler(cur, cid)
    finally:
        cur.close()
        conn.close()
    if r.get("Tipo") == "M":
        try:
            auditar_acao(modulo="Configuracoes", acao="CADASTRO_SECRETARIA",
                         descricao=f"Pedido nº {cid} aprovado por {_autor()}: {r['Nome']} agora também é secretária de "
                                   + ", ".join(m["MedicoNome"] for m in r["MedicosLista"]))
        except Exception as e:
            print(f"[CADASTRO_SECRETARIA] auditoria: {e}")
        enviado = cs.avisar_por_email(r, True)
        flash(f"Médico(s) acrescentado(s) a {r['Nome']}." + (" A secretária foi avisada por e-mail." if enviado else ""))
        return redirect(url_for("cadastro_secretaria.lista"))
    try:
        auditar_acao(modulo="Configurações", acao="INSERIR",
                     descricao=f"Usuário '{r['Nome']}' (Secretária, login {r['Email']}) criado por {_autor()} "
                               f"ao aprovar o cadastro nº {cid}; médicos: "
                               + ", ".join(m["MedicoNome"] for m in r["MedicosLista"]))
    except Exception as e:
        print(f"[CADASTRO_SECRETARIA] auditoria: {e}")
    enviado = cs.avisar_por_email(r, True, _url_publica() + "/login")
    flash(f"Cadastro aprovado: usuário {r['Email']} criado como Secretária."
          + (" A secretária foi avisada por e-mail." if enviado else
             " Não foi possível enviar o e-mail: avise a secretária que já pode entrar com o e-mail e a senha dela."))
    return redirect(url_for("cadastro_secretaria.lista"))


@bp.route("/<int:cid>/recusar", methods=["POST"])
@login_required
@aprovador_required()
def recusar(cid):
    from app.routes.auditoria import auditar_acao
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cs.garantir(cur)
        erro = cs.recusar(cur, cid, request.form.get("Motivo"), _autor())
        if erro:
            conn.rollback()
            flash(erro, "error")
            return redirect(url_for("cadastro_secretaria.lista"))
        conn.commit()
        r = cs.ler(cur, cid)
    finally:
        cur.close()
        conn.close()
    try:
        auditar_acao(modulo="Configuracoes", acao="CADASTRO_SECRETARIA",
                     descricao=f"Cadastro de secretária nº {cid} ({r['Nome']}) recusado por {_autor()}: {r['Motivo']}")
    except Exception as e:
        print(f"[CADASTRO_SECRETARIA] auditoria: {e}")
    enviado = cs.avisar_por_email(r, False)
    flash("Cadastro recusado." + (" A secretária foi avisada por e-mail." if enviado else " O e-mail não foi enviado."))
    return redirect(url_for("cadastro_secretaria.lista"))
