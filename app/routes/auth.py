"""
Blueprint de autenticação (Login, Logout, Preencher Dados)

Duas formas de entrar, nesta ordem:

1. Local — usuário e senha da tabela `usuarios` (Login / SenhaHash).
2. MV — CPF ou CD_USUARIO com a senha do próprio MV, conferida pela rotina
   do MV (app/utils/mv_auth.py). Desligue com SGC_LOGIN_MV=0.

O local vem primeiro de propósito: é o caminho que não depende de rede nem do
Oracle, então uma queda do MV não tranca ninguém para fora. O login por domínio
(LDAP/AD) foi removido.
"""
from flask import Blueprint, session, redirect, url_for, render_template, request, flash
from flask_login import login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash
from app.utils.database import get_mysql_connection
from app.extensions import UsuarioLogin
from app.utils.decorators import login_required
from datetime import datetime, timedelta

from app.config import Config
from app.utils import mv_auth

bp = Blueprint('auth', __name__)


# Perfis que não veem a auditoria das guias (linha do tempo com usuários, valores antigos etc.).
PERFIS_SEM_AUDITORIA = {12}  # Secretária de médico


def pode_ver_auditoria():
    try:
        return int(session.get("perfil_id") or 0) not in PERFIS_SEM_AUDITORIA
    except (TypeError, ValueError):
        return True


def init_context_processors(app):
    """Registra context processors para templates"""

    @app.context_processor
    def _ver_auditoria():
        return {"ver_auditoria": pode_ver_auditoria()}
    
    @app.before_request
    def _aplicar_duracao_sessao():
        """Faz 'Manter conectado' valer, sessão a sessão.

        O Flask lê app.permanent_session_lifetime ao gravar o cookie, no fim do
        request; ajustando aqui, cada requisição grava com a duração escolhida
        por aquele usuário. O valor é reposto ao padrão para quem não marcou, de
        modo que a escolha de um não vaza para o outro.
        """
        if session.get("manter_conectado"):
            app.permanent_session_lifetime = timedelta(days=7)
        else:
            app.permanent_session_lifetime = Config.PERMANENT_SESSION_LIFETIME

    @app.before_request
    def _exigir_troca_de_senha():
        """Quem recebeu uma senha inicial (usuarios.TrocarSenha=1) só usa o sistema
        depois de trocá-la em Minha conta. Sair e arquivos estáticos continuam livres."""
        if not session.get("trocar_senha_obrigatoria"):
            return None
        if request.endpoint in ("auth.trocar_senha", "auth.logout", "static") or (request.endpoint or "").endswith(".static"):
            return None
        return redirect(url_for("auth.trocar_senha"))

    @app.context_processor
    def inject_user():
        """Usuário logado, tipo e MODO DE TRABALHO, em todos os templates.

        O modo (Cirurgias / Exames) troca o contexto da interface inteira, como
        o modo médico faz. Sai daqui para o menu não precisar consultar a sessão
        por conta própria e acabar discordando do painel.
        """
        from app.utils import modo as modo_util

        user = session.get("user", {})
        tipo_usuario = session.get("tipo_usuario", "comum")
        try:
            atual = modo_util.modo_atual()
            disponiveis = modo_util.modos_disponiveis()
        except Exception as e:
            # Um erro aqui apagaria TODAS as telas: melhor cair no padrão.
            print(f"[MODO] Falha ao resolver o modo: {e}")
            atual, disponiveis = "cirurgia", []

        # Secretária de médico: modo médico com um ou mais médicos. O topo e
        # os filtros mostram de quem ela vê as solicitações.
        secretaria_medicos = None
        try:
            if session.get("usuario_id"):
                from app.utils import modo_medico
                ctx = modo_medico.contexto_medico()
                if ctx is not None and ctx.get("secretaria"):
                    secretaria_medicos = modo_medico.nomes_do_ctx(ctx)
        except Exception as e:
            print(f"[MODO_MEDICO] contexto do template: {e}")

        return dict(current_user=user, tipo_usuario=tipo_usuario,
                    secretaria_medicos=secretaria_medicos,
                    modo_exames=(atual == "exames"),
                    modo_atual=atual,
                    modos_disponiveis=disponiveis,
                    pode_trocar_modo=len(disponiveis) > 1)

    @app.context_processor
    def inject_modulos():
        """Disponibiliza os módulos do perfil do usuário. Em caso de falha MySQL, retorna vazio para não derrubar a app."""
        perfil_id = session.get("perfil_id")
        modulos_permitidos = []
        tem_acesso_sus = False
        tem_perfil_sus = False
        menus_sidebar = []

        try:
            if perfil_id:
                db = get_mysql_connection()
                cursor = db.cursor(dictionary=True)
                cursor.execute("SELECT Modulo FROM perfil_modulo WHERE PerfilID=%s", (perfil_id,))
                modulos_permitidos = [row["Modulo"] for row in cursor.fetchall()]

                # Menus de etapa para o sidebar (mesmos do painel lateral - Autorização, Autorização SUS, etc.)
                try:
                    from app.routes.configuracoes import _ensure_tela_table, _ensure_menu_etapa_tables
                    _ensure_tela_table(cursor)
                    _ensure_menu_etapa_tables(cursor)
                    cursor.execute("SHOW TABLES LIKE 'menu_etapa'")
                    if cursor.fetchone():
                        cursor.execute("""
                            SELECT m.MenuID, m.MenuNome, m.Tela, m.Ordem
                            FROM menu_etapa m
                            JOIN menu_etapa_perfil mep ON mep.MenuID = m.MenuID AND mep.PerfilID = %s
                            WHERE m.Ativo = 1 AND m.Tela IS NOT NULL AND m.Tela != ''
                            ORDER BY m.Ordem, m.MenuNome
                        """, (perfil_id,))
                        menus_sidebar = cursor.fetchall() or []
                except Exception:
                    pass

                cursor.close()
                db.close()

            from app.utils.sus import usuario_tem_acesso_sus, usuario_tem_perfil_sus
            tem_acesso_sus = usuario_tem_acesso_sus()
            tem_perfil_sus = usuario_tem_perfil_sus()
        except Exception as e:
            print(f"[AVISO] inject_modulos: falha ao carregar (MySQL/conexão): {e}")

        # Telas de autorização cujo menu está desativado para o perfil: o menu
        # lateral as esconde já na próxima página (ver app/utils/menus.py).
        try:
            from app.utils.menus import telas_bloqueadas
            bloqueadas = telas_bloqueadas(perfil_id) if perfil_id else set()
        except Exception:
            bloqueadas = set()
        return dict(modulos=modulos_permitidos, tem_acesso_sus=tem_acesso_sus, tem_perfil_sus=tem_perfil_sus,
                    menus_sidebar=menus_sidebar, telas_bloqueadas=bloqueadas)

    @app.context_processor
    def inject_marcas():
        """Disponibiliza as marcas permitidas do usuário em todos os templates"""
        marcas = session.get("marcas_permitidas", [])
        return dict(marcas_permitidas=marcas)

    @app.context_processor
    def inject_perfil():
        """Disponibiliza o perfil ID do usuário em todos os templates"""
        return dict(perfil_id=session.get("perfil_id", 0))

    @app.context_processor
    def inject_now():
        """Disponibiliza o ano atual"""
        return dict(ano_atual=datetime.now().year)


def _fazer_login_usuario(cursor, user, password):
    """Configura sessão e retorna True se login ok. Redireciona para preencher_dados se necessário."""
    if not user or not user.get("UsuarioID"):
        return False, "Usuário não encontrado."
    if not user.get("Ativo", 1):
        return False, "Usuário desativado."
    # Avisos "faça login para continuar" acumulados antes de entrar (a tela de
    # login não os mostra): sem isto apareciam todos de uma vez, logo depois do login.
    session.pop("_flashes", None)
    session["usuario_id"] = user["UsuarioID"]
    session["perfil_id"] = user.get("PerfilID")
    session["user"] = user
    # Buscar marcas, tipo usuário, etc. (lógica reutilizada)
    cursor.execute("SELECT Marca FROM usuario_marcas WHERE UsuarioID=%s", (user["UsuarioID"],))
    marcas_usuario = [r["Marca"].strip() for r in cursor.fetchall()]
    marcas_perfil = []
    if user.get("PerfilID"):
        cursor.execute("SHOW TABLES LIKE 'perfil_marcas'")
        if cursor.fetchone():
            cursor.execute("SELECT Marca FROM perfil_marcas WHERE PerfilID=%s", (user["PerfilID"],))
            marcas_perfil = [r["Marca"].strip() for r in cursor.fetchall()]
    marcas = sorted(list(set(m for m in marcas_usuario + marcas_perfil if m)))
    # Só existe uma marca no sistema hoje (MAX DAY OFTALMO). Usuários sem marca
    # cadastrada — o caso dos orientadores — ficavam com a tela vazia, como se a
    # marca fosse pedida. Sem marca, assume a padrão, e a tela abre normal.
    if not marcas:
        import os
        marcas = [os.getenv("MV_MARCA_PADRAO", "MAX DAY OFTALMO").strip()]
    session["marcas_permitidas"] = marcas
    session["tem_acesso_sus"] = "SUS" in marcas
    cursor.execute("SELECT COUNT(*) AS total FROM usuario_medico WHERE UsuarioID=%s", (user["UsuarioID"],))
    session["tipo_usuario"] = "medico" if (cursor.fetchone() or {}).get("total", 0) > 0 else "comum"
    if "modulos_permitidos_cache" in session:
        del session["modulos_permitidos_cache"]
    return True, None


def _usuario_local_do_mv(cursor, conexao, mv):
    """Casa a pessoa do MV com o cadastro local, criando-o se ainda não existir.

    A busca vai do mais específico ao mais frouxo — SSO_Identificador (gravado
    da primeira vez), depois Login, depois e-mail. Sem essa ordem, quem já tinha
    cadastro local ganharia um segundo registro e perderia perfil e marcas.

    O registro novo nasce SEM PerfilID. Entrar não é ter permissão: a pessoa cai
    na tela "sem perfil" e um administrador decide o que ela pode ver. Nasce
    também sem SenhaHash, então esse cadastro só entra pelo MV — não se cria
    senha local sem alguém ter escolhido uma.
    """
    cd = mv["cd_usuario"]
    for coluna, valor in (("SSO_Identificador", cd),
                          ("Login", cd),
                          ("Login", mv["cpf"]),
                          ("Email", mv["email"])):
        if not valor:
            continue
        cursor.execute(f"""
            SELECT UsuarioID, PerfilID, Nome, Email, Telefone, Ativo, SSO_Identificador
              FROM usuarios WHERE {coluna} = %s LIMIT 1
        """, (valor,))
        achado = cursor.fetchone()
        if achado:
            # Carimba a identidade do MV no cadastro que já existia, para a
            # próxima entrada casar pelo caminho mais direto.
            if not achado.get("SSO_Identificador"):
                cursor.execute("UPDATE usuarios SET SSO_Identificador = %s WHERE UsuarioID = %s",
                               (cd, achado["UsuarioID"]))
                conexao.commit()
            return achado, False

    cursor.execute("""
        INSERT INTO usuarios (Nome, Login, Email, SSO_Identificador, PerfilID, Ativo)
        VALUES (%s, %s, %s, %s, NULL, 1)
    """, (mv["nome"] or cd, cd, mv["email"], cd))
    conexao.commit()
    novo_id = cursor.lastrowid
    print(f"[LOGIN_MV] Cadastro local criado para {cd} ({mv['nome']}) — sem perfil")

    cursor.execute("""
        SELECT UsuarioID, PerfilID, Nome, Email, Telefone, Ativo, SSO_Identificador
          FROM usuarios WHERE UsuarioID = %s
    """, (novo_id,))
    return cursor.fetchone(), True


def _ctx_login():
    """Dados de rodapé da tela de login (versão e contato do suporte)."""
    return {"versao_sgc": Config.SGC_VERSAO, "suporte_sgc": Config.SGC_SUPORTE}


@bp.route("/login", methods=["GET", "POST"])
def login():
    """Login local: usuário e senha cadastrados na tabela `usuarios`."""
    erro = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        if not username or not password:
            return render_template("login.html", **_ctx_login(), erro="Por favor, preencha usuário e senha.")

        db = cursor = None
        try:
            db = get_mysql_connection()
            cursor = db.cursor(dictionary=True)
            cursor.execute("""
                SELECT UsuarioID, PerfilID, Nome, Email, Telefone, Ativo, SenhaHash
                FROM usuarios
                WHERE Login = %s AND SenhaHash IS NOT NULL
            """, (username,))
            user = cursor.fetchone()
            via_mv = False

            if not user or not check_password_hash(user["SenhaHash"], password):
                # Não encontrou local, ou a senha local não conferiu: pode ser
                # gente do MV. Quem digitou CPF nunca teria cadastro local.
                mv, motivo = mv_auth.autenticar(username, password)
                if mv:
                    user, criado = _usuario_local_do_mv(cursor, db, mv)
                    via_mv = True
                    print(f"[LOGIN] {username} entrou pelo MV como {mv['cd_usuario']}"
                          f"{' (cadastro novo)' if criado else ''}")
                else:
                    print(f"[LOGIN] Falha para o usuario {username} (MV: {motivo})")
                    if motivo == "indisponivel":
                        return render_template(
                            "login.html", **_ctx_login(),
                            erro="Não foi possível confirmar a senha no MV agora. "
                                 "Tente de novo em instantes.")
                    if motivo == "inativo_no_mv":
                        return render_template(
                            "login.html", **_ctx_login(),
                            erro="Usuário inativo no MV. Procure o administrador.")
                    return render_template("login.html", **_ctx_login(),
                                           erro="Usuário ou senha inválidos.")

            if not user.get("Ativo"):
                return render_template("login.html", **_ctx_login(), erro="Usuário inativo. Procure o administrador.")

            # "Manter conectado" governa a duração da sessão de verdade — um
            # checkbox que não muda nada seria pior do que não existir. A escolha
            # fica na própria sessão; quem aplica é o before_request registrado
            # em init_context_processors, porque no Flask a duração vem de
            # app.permanent_session_lifetime, lido ao gravar o cookie.
            session.permanent = True
            session["manter_conectado"] = bool(request.form.get("manter_conectado"))
            user_clean = {k: v for k, v in user.items() if k != "SenhaHash"}
            session["login_via_mv"] = via_mv
            ok, err = _fazer_login_usuario(cursor, user_clean, password)
            if not ok:
                return render_template("login.html", **_ctx_login(), erro=err or "Erro ao fazer login.")
            # Entrada registrada para "Minha conta" (últimos acessos) e para a auditoria.
            try:
                from app.routes.auditoria import auditar_acao
                ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()
                auditar_acao(modulo="Login", acao="ENTRAR", origem="SGC",
                             descricao=f"{'Senha do MV' if via_mv else 'Senha local'}"
                                       f"{' · ' + ip if ip else ''}")
            except Exception as e:
                print(f"[LOGIN] auditoria: {e}")

            # Senha inicial entregue pelo administrador: troca antes de qualquer tela
            # (o before_request _exigir_troca_de_senha segura as outras rotas).
            session.pop("trocar_senha_obrigatoria", None)
            if not via_mv:
                try:
                    cursor.execute("SELECT TrocarSenha FROM usuarios WHERE UsuarioID = %s", (user["UsuarioID"],))
                    if (cursor.fetchone() or {}).get("TrocarSenha"):
                        session["trocar_senha_obrigatoria"] = True
                except Exception as e:
                    print(f"[LOGIN] TrocarSenha: {e}")

            if not user.get("Nome") or not user.get("Email") or not user.get("Telefone"):
                return redirect(url_for("auth.preencher_dados"))

            login_user(UsuarioLogin(user["UsuarioID"], user["Nome"], user["Email"]))
            if session.get("trocar_senha_obrigatoria"):
                return redirect(url_for("auth.trocar_senha"))
            return redirect(url_for("core.index"))

        except Exception as e:
            print(f"[LOGIN] Erro: {e}")
            import traceback
            traceback.print_exc()
            erro = "Não foi possível entrar. Tente novamente."
        finally:
            try:
                if cursor: cursor.close()
                if db: db.close()
            except Exception:
                pass

    return render_template("login.html", **_ctx_login(), erro=erro)


@bp.route("/logout")
def logout():
    """Limpa sessão e encerra login"""
    session.clear()
    logout_user()
    return redirect(url_for("auth.login"))


@bp.route("/trocar_senha", methods=["GET", "POST"])
@login_required
def trocar_senha():
    """Minha conta (item "Minha conta" do menu, antes "Trocar senha"): cada usuário
    vê e corrige os próprios dados de contato, troca a senha local e confere o que
    o perfil dele libera, de onde entrou por último e o que fez no sistema.

    Quem não tem senha local entra só com a senha do MV — essa se troca no MV,
    e a tela apenas avisa. Perfil, módulos e vínculos só um administrador muda
    (Configurações); aqui é só consulta."""
    import re
    from app.routes.auditoria import auditar_acao
    from app.utils.modulos import MODULOS
    uid = session.get("usuario_id")
    if not uid:
        return redirect(url_for("auth.login"))
    db = get_mysql_connection()
    cursor = db.cursor(dictionary=True)
    erro = ok = None
    secao = None          # qual cartão a mensagem acompanha: 'senha' ou 'dados'
    try:
        cursor.execute("""
            SELECT u.Nome, u.Login, u.SenhaHash, u.Email, u.Telefone, u.UsuarioMV,
                   p.PerfilNome, o.OrientadorNome, a.AutorizadorNome
            FROM usuarios u
            LEFT JOIN perfis p ON p.PerfilID = u.PerfilID
            LEFT JOIN orientadores o ON o.OrientadorID = u.OrientadorID
            LEFT JOIN autorizadores a ON a.AutorizadorID = u.AutorizadorID
            WHERE u.UsuarioID = %s""", (uid,))
        user = cursor.fetchone() or {}
        tem_local = bool(user.get("SenhaHash") and user.get("Login"))
        acao = request.form.get("acao") or "senha"

        if request.method == "POST" and acao == "senha" and tem_local:
            secao = "senha"
            atual = request.form.get("atual") or ""
            nova = request.form.get("nova") or ""
            confirma = request.form.get("confirma") or ""
            if not check_password_hash(user["SenhaHash"], atual):
                erro = "A senha atual não confere."
            elif len(nova) < 6:
                erro = "A nova senha precisa ter pelo menos 6 caracteres."
            elif nova != confirma:
                erro = "A confirmação não é igual à nova senha."
            elif nova == atual:
                erro = "A nova senha precisa ser diferente da atual."
            elif user.get("Login") and nova.strip().lower() == user["Login"].strip().lower():
                erro = "A nova senha não pode ser igual ao seu usuário."
            else:
                cursor.execute("UPDATE usuarios SET SenhaHash = %s WHERE UsuarioID = %s",
                               (generate_password_hash(nova, method="pbkdf2:sha256"), uid))
                try:
                    cursor.execute("UPDATE usuarios SET TrocarSenha = 0 WHERE UsuarioID = %s", (uid,))
                except Exception as e:
                    print(f"[TROCAR_SENHA] TrocarSenha: {e}")
                db.commit()
                session.pop("trocar_senha_obrigatoria", None)
                ok = "Senha alterada. Use a nova senha no próximo login."
                try:
                    auditar_acao(modulo="Usuarios", acao="TROCAR_SENHA",
                                 descricao=f"{user.get('Nome')} trocou a própria senha.", origem="SGC")
                except Exception as e:
                    print(f"[TROCAR_SENHA] auditoria: {e}")

        elif request.method == "POST" and acao == "dados":
            secao = "dados"
            nome = " ".join((request.form.get("nome") or "").split())
            email = (request.form.get("email") or "").strip()
            telefone = " ".join((request.form.get("telefone") or "").split())
            digitos = re.sub(r"\D", "", telefone)
            if not nome:
                erro = "Informe o seu nome."
            elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                erro = "Informe um e-mail válido."
            elif not 10 <= len(digitos) <= 13:
                erro = "Informe o telefone com DDD."
            else:
                antes = {k: user.get(k) for k in ("Nome", "Email", "Telefone")}
                depois = {"Nome": nome, "Email": email, "Telefone": telefone}
                mudou = {k: {"de": antes[k], "para": v} for k, v in depois.items() if (antes[k] or "") != v}
                if not mudou:
                    ok = "Nada mudou nos seus dados."
                else:
                    cursor.execute("UPDATE usuarios SET Nome=%s, Email=%s, Telefone=%s WHERE UsuarioID=%s",
                                   (nome, email, telefone, uid))
                    db.commit()
                    user.update(depois)
                    if isinstance(session.get("user"), dict):
                        session["user"].update(depois)
                        session.modified = True
                    ok = "Dados atualizados."
                    try:
                        auditar_acao(modulo="Usuarios", acao="MEUS_DADOS",
                                     descricao=f"{nome} atualizou os próprios dados: {', '.join(mudou)}.",
                                     campos=mudou, origem="SGC")
                    except Exception as e:
                        print(f"[MEUS_DADOS] auditoria: {e}")

        elif request.method == "POST" and acao == "inicio":
            from app.utils import tela_inicial
            secao = "inicio"
            rotulo = tela_inicial.salvar(uid, session.get("perfil_id"), request.form.get("tela"))
            if rotulo is None:
                erro = "Essa tela não está liberada para o seu perfil."
            else:
                ok = f"Tela inicial: {rotulo}. Vale a partir do próximo login."

        # Acesso: o que o perfil libera, na ordem e com os nomes da grade de Perfis.
        modulos = []
        if session.get("perfil_id"):
            cursor.execute("SELECT Modulo FROM perfil_modulo WHERE PerfilID = %s", (session["perfil_id"],))
            meus = {r["Modulo"] for r in cursor.fetchall()}
            modulos = [{"rotulo": r, "desc": d} for k, r, d in MODULOS if k in meus]
        cursor.execute("SELECT MedicoNome FROM usuario_medico WHERE UsuarioID = %s ORDER BY MedicoNome", (uid,))
        medicos = [r["MedicoNome"] for r in cursor.fetchall() if r.get("MedicoNome")]

        # Entradas (gravadas a partir de 04/12/2026) e o que a pessoa fez.
        cursor.execute("""
            SELECT Descricao, DataHora FROM auditoria
            WHERE UsuarioID = %s AND Modulo = 'Login' ORDER BY DataHora DESC LIMIT 6""", (uid,))
        acessos = cursor.fetchall()
        cursor.execute("""
            SELECT Modulo, Acao, Descricao, SolicitacaoID, DataHora FROM auditoria
            WHERE UsuarioID = %s AND Modulo <> 'Login' ORDER BY DataHora DESC LIMIT 12""", (uid,))
        atividade = cursor.fetchall()
        cursor.execute("""
            SELECT COUNT(*) AS n FROM auditoria
            WHERE UsuarioID = %s AND Modulo <> 'Login' AND DataHora >= NOW() - INTERVAL 30 DAY""", (uid,))
        acoes_30d = (cursor.fetchone() or {}).get("n", 0)
        from app.utils import tela_inicial
        telas_inicio = tela_inicial.opcoes(session.get("perfil_id"))
        tela_atual = tela_inicial.escolhida(uid)
    finally:
        cursor.close()
        db.close()
    return render_template(
        "trocar_senha.html", user=user, tem_local=tem_local, login=user.get("Login"),
        erro=erro, ok=ok, secao=secao, meus_modulos=modulos, medicos=medicos,
        telas_inicio=telas_inicio, tela_atual=tela_atual,
        marcas=session.get("marcas_permitidas") or [], acessos=acessos, atividade=atividade,
        acoes_30d=acoes_30d, via_mv=bool(session.get("login_via_mv")),
        manter=bool(session.get("manter_conectado")),
        trocar_obrigatoria=bool(session.get("trocar_senha_obrigatoria")))


@bp.route("/preencher_dados", methods=["GET", "POST"])
@login_required
def preencher_dados():
    """Rota para preencher dados do usuário"""
    if "usuario_id" not in session:
        return redirect(url_for("auth.login"))

    db = get_mysql_connection()
    cursor = db.cursor(dictionary=True)

    cursor.execute(
        "SELECT Nome, Email, Telefone FROM usuarios WHERE UsuarioID=%s",
        (session["usuario_id"],)
    )
    user = cursor.fetchone()

    if request.method == "POST":
        nome = request.form.get("nome") or user["Nome"]
        email = request.form.get("email") or user["Email"]
        telefone = request.form.get("telefone") or user["Telefone"]

        if not nome or not email or not telefone:
            flash("Todos os campos são obrigatórios.", "error")
            return render_template("preencher_dados.html", user=user)

        cursor.execute("""
            UPDATE usuarios SET Nome=%s, Email=%s, Telefone=%s WHERE UsuarioID=%s
        """, (nome, email, telefone, session["usuario_id"]))
        db.commit()

        # 🔹 Atualiza a sessão
        session["user"].update({"Nome": nome, "Email": email, "Telefone": telefone})

        # 🔹 Revalida se é médico
        cursor.execute("""
            SELECT COUNT(*) AS total
            FROM usuario_medico
            WHERE UsuarioID = %s
        """, (session["usuario_id"],))
        medico_row = cursor.fetchone()
        session["tipo_usuario"] = "medico" if medico_row and medico_row["total"] > 0 else "comum"

        cursor.close()
        db.close()
        return redirect(url_for("core.index"))

    cursor.close()
    db.close()
    return render_template("preencher_dados.html", user=user)
