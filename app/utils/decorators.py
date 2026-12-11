"""
Decorators para autenticação e autorização
"""
from functools import wraps
from flask import session, redirect, url_for, render_template, flash, request, jsonify
from flask_login import current_user
from werkzeug.exceptions import HTTPException
from app.utils.database import get_mysql_connection
import traceback


# ======================================================
# 🔹 Bloqueia acesso de perfil SUS a rotas não permitidas
# ======================================================
def bloquear_perfil_sus(f):
    """
    Decorator que bloqueia acesso de usuários com perfil SUS a rotas não permitidas.
    Perfil SUS só pode acessar: Autorização SUS e Histórico.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        try:
            from app.utils.sus import usuario_tem_perfil_sus
            from flask import request
            
            if usuario_tem_perfil_sus():
                # Rotas permitidas para perfil SUS
                path = request.path.lower()
                rotas_permitidas = [
                    '/autorizacao_sus',
                    '/autorizacao_sus_orientador',
                    '/desfazer_status',
                    '/historico',
                    '/static/',  # Arquivos estáticos sempre permitidos
                    '/lembretes/',  # Lembretes podem ser necessários
                    '/autorizacao_sus/contadores',
                    '/autorizacao_sus_orientador/contadores',
                    '/buscar_',  # Lookups podem ser necessários
                    '/prox_solicitacao_id_sus',  # Para inserir solicitação SUS
                    '/buscar_convenios_sus',
                    '/buscar_empresa_sus',
                    '/inserir_solicitacao_sus',
                    '/cirurgia/agendar_sus/',  # Agendamento SUS
                    '/pesquisa_solicitacao',  # Buscar solicitação no modal
                ]
                
                # Verifica se a rota atual está nas permitidas
                rota_permitida = any(path.startswith(rota) for rota in rotas_permitidas)
                
                if not rota_permitida:
                    # Rota não permitida - redireciona para Autorização SUS
                    print(f"[BLOQUEIO_PERFIL_SUS] Bloqueando acesso à rota: {path}")
                    flash("Usuários com perfil SUS têm acesso apenas a Autorização SUS e Histórico.", "error")
                    return redirect(url_for("autorizacao.autorizacao_sus_orientador"))
                else:
                    print(f"[BLOQUEIO_PERFIL_SUS] Permitindo acesso à rota: {path}")
            
            return f(*args, **kwargs)
        except HTTPException:
            # Sem este ramo, um abort() da rota caía no except abaixo e a rota
            # era EXECUTADA DE NOVO — em um POST isso gravava duas vezes.
            raise
        except Exception as e:
            print(f"[ERRO] Erro no decorator bloquear_perfil_sus: {e}")
            import traceback
            traceback.print_exc()
            # Em caso de erro, permite acesso para não bloquear tudo
            return f(*args, **kwargs)
    
    return decorated_function


# ======================================================
# 🔹 Verifica se o usuário está logado
# ======================================================
def login_required(f):
    # Mesmo sentinela do perfil_required: a checagem diz "pode seguir", e quem
    # chama a rota é o wrapper, fora do try.
    SEGUE = object()

    @wraps(f)
    def decorated_function(*args, **kwargs):
        # A rota roda FORA do try abaixo. Enquanto rodava dentro, QUALQUER erro
        # dentro de QUALQUER rota protegida (um template com variável que não
        # existe, uma coluna nova ainda não criada) caía no except de
        # autenticação e virava um redirect para /login: para quem estava
        # usando, o sistema simplesmente "deslogava" ao abrir a tela.
        resposta = checar_login(*args, **kwargs)
        if resposta is not SEGUE:
            return resposta
        return f(*args, **kwargs)

    def checar_login(*args, **kwargs):
        try:
            # 🔸 Verifica se o Flask-Login já reconhece o usuário
            if not getattr(current_user, "is_authenticated", False):
                # 🔸 Fallback: verifica sessão manual (compatibilidade antiga)
                if "user" not in session:
                    # Chamada em segundo plano (contadores, busca): só 401, sem
                    # aviso — o aviso ficava guardado e aparecia depois do login.
                    if request.headers.get("X-Requested-With") or request.accept_mimetypes.best == "application/json":
                        return jsonify(success=False, error="Sessão expirada. Entre de novo."), 401
                    return redirect(url_for("auth.login"))

            # 🔸 Verifica se o perfil está atribuído
            if not session.get("perfil_id"):
                return render_template("sem_perfil.html", usuario=session.get("user"))

            return SEGUE
        except HTTPException:
            # abort(404), abort(403), abort(500)... são HTTPException. Sem este
            # ramo, o except abaixo os engolia e devolvia um redirect para o
            # login: qualquer erro dentro de QUALQUER rota protegida aparecia
            # para o usuário como "faça login de novo", escondendo a causa real.
            # (Foi o que acontecia ao abrir um anexo cujo arquivo não existe.)
            raise
        except Exception as e:
            print(f"[ERRO] Erro no decorator login_required: {e}")
            print(traceback.format_exc())
            flash("Erro ao verificar autenticação. Por favor, tente novamente.", "error")
            return redirect(url_for("auth.login"))

    return decorated_function


# ======================================================
# 🔹 Verifica se o perfil tem acesso ao módulo
# ======================================================
def perfil_required(*modulos):
    """
    Decorator que verifica se o usuário logado possui acesso ao módulo.
    Usa cache na sessão para evitar queries repetidas.

    Args:
        *modulos: um ou mais módulos. Com mais de um, basta ter QUALQUER um —
            é o caso das telas que servem os dois modos de trabalho, como
            Orçamentos e Créditos, que valem tanto para cirurgia quanto para
            exames. Quem não tem nenhum dos dois não entra.

    Exemplo:
        @perfil_required("Solicitacao")
        @perfil_required("Solicitacao", "Exames")
    """
    # Compatibilidade: o corpo abaixo foi escrito para um módulo só. `modulo`
    # segue existindo para as mensagens e para as exceções do perfil SUS, que
    # olham o nome; `_tem_acesso` é quem decide.
    modulo = modulos[0] if modulos else ""

    def _tem_acesso(permitidos):
        return any(m in permitidos for m in modulos)
    # Sentinela: a checagem devolve isto quando o acesso está liberado, em vez
    # de já chamar a rota. Ver o comentário em decorated_function.
    SEGUE = object()

    def decorator(f):
        def checar_permissao(*args, **kwargs):
            db = None
            cursor = None
            try:
                # 1️⃣ Garante que o usuário esteja logado (Flask-Login ou sessão)
                is_authenticated = getattr(current_user, "is_authenticated", False)
                has_session_user = "user" in session
                
                if not is_authenticated and not has_session_user:
                    return redirect(url_for("auth.login"))

                # 2️⃣ Verifica perfil ativo
                perfil_id = session.get("perfil_id")
                
                if not perfil_id:
                    return render_template("sem_perfil.html", usuario=session.get("user"))

                # 3️⃣ Verifica cache na sessão primeiro
                # Sem cache entre páginas: o cache na sessão fazia mudança de
                # perfil em Configurações só valer depois de sair e entrar de
                # novo. A consulta é uma linha por módulo, pela chave do perfil.
                session.pop("modulos_permitidos_cache", None)
                modulos_permitidos_cache = {}
                cache_key = f"perfil_{perfil_id}_modulos"
                
                # Se já temos os módulos em cache, usa direto
                if cache_key in modulos_permitidos_cache:
                    modulos_permitidos = modulos_permitidos_cache[cache_key]
                    if _tem_acesso(modulos_permitidos):
                        return SEGUE
                    else:
                        # Exceção: Perfil SUS ou Modo Médico pode acessar Histórico mesmo sem módulo atribuído
                        from app.utils.sus import usuario_tem_perfil_sus
                        from flask import request
                        tem_perfil_sus = usuario_tem_perfil_sus()
                        tipo_usuario = session.get("tipo_usuario", "comum")
                        if tem_perfil_sus and modulo == "Historico":
                            print(f"[PERFIL_REQUIRED] Perfil SUS permitido acessar {modulo} mesmo sem módulo atribuído (cache).")
                            return SEGUE
                        if tipo_usuario == "medico" and modulo == "Historico":
                            print(f"[PERFIL_REQUIRED] Modo Médico permitido acessar {modulo} mesmo sem módulo atribuído (cache).")
                            return SEGUE
                        from flask import request
                        if tem_perfil_sus and modulo == "Solicitacao" and request.path.startswith("/pesquisa_solicitacao"):
                            return SEGUE
                        if tem_perfil_sus and modulo == "Solicitacao" and request.path == "/cirurgia/inserir":
                            print(f"[PERFIL_REQUIRED] Perfil SUS permitido inserir cirurgia (cache).")
                            return SEGUE
                        flash("Você não tem permissão para acessar este módulo.", "error")
                        return redirect(url_for("core.index"))

                # 4️⃣ Se não tem cache, busca do banco e armazena
                db = get_mysql_connection()
                cursor = db.cursor(dictionary=True, buffered=True)
                
                cursor.execute("""
                    SELECT pm.Modulo 
                    FROM perfil_modulo pm
                    WHERE pm.PerfilID = %s
                """, (perfil_id,))
                modulos_db = cursor.fetchall()
                
                # Cria lista de módulos permitidos
                modulos_permitidos = [m["Modulo"] for m in modulos_db]
                
                # Armazena no cache da sessão
                
                cursor.close()
                cursor = None
                db.close()
                db = None

                # 5️⃣ Verifica se tem acesso ao módulo solicitado
                # Exceção: Perfil SUS pode acessar Histórico mesmo sem módulo atribuído
                from app.utils.sus import usuario_tem_perfil_sus
                tem_perfil_sus = usuario_tem_perfil_sus()
                
                if not _tem_acesso(modulos_permitidos):
                    from flask import request
                    # Se for perfil SUS e o módulo for Histórico, permite acesso
                    if tem_perfil_sus and modulo == "Historico":
                        print(f"[PERFIL_REQUIRED] Perfil SUS permitido acessar {modulo} mesmo sem módulo atribuído")
                        return SEGUE
                    # Modo Médico pode acessar Histórico mesmo sem módulo atribuído
                    tipo_usuario = session.get("tipo_usuario", "comum")
                    if tipo_usuario == "medico" and modulo == "Historico":
                        print(f"[PERFIL_REQUIRED] Modo Médico permitido acessar {modulo} mesmo sem módulo atribuído")
                        return SEGUE
                    # Perfil SUS pode buscar solicitações (modal Buscar)
                    if tem_perfil_sus and modulo == "Solicitacao" and request.path.startswith('/pesquisa_solicitacao'):
                        print(f"[PERFIL_REQUIRED] Perfil SUS permitido pesquisa_solicitacao")
                        return SEGUE
                    # Se for perfil SUS e estiver inserindo cirurgia (fluxo agendar_sus), permite
                    if tem_perfil_sus and modulo == "Solicitacao" and request.path == "/cirurgia/inserir":
                        print(f"[PERFIL_REQUIRED] Perfil SUS permitido inserir cirurgia (agendar_sus)")
                        return SEGUE
                    
                    flash("Você não tem permissão para acessar este módulo.", "error")
                    return redirect(url_for("core.index"))

                # 6️⃣ Permite continuar a execução da rota
                return SEGUE
                
            except HTTPException:
                # Erro levantado pela própria rota (abort). Não é falha de
                # permissão: deixa subir para o handler de erro do Flask, em
                # vez de virar a página de "Erro ao Verificar Permissões".
                if cursor:
                    try:
                        cursor.close()
                    except Exception:
                        pass
                if db:
                    try:
                        db.close()
                    except Exception:
                        pass
                raise
            except Exception as e:
                print(f"[ERRO] [PERFIL_REQUIRED] ERRO ao verificar perfil: {e}")
                print(f"[ERRO] [PERFIL_REQUIRED] Tipo: {type(e).__name__}")
                traceback.print_exc()
                # Limpa recursos mesmo em caso de erro
                if cursor:
                    try:
                        cursor.close()
                    except:
                        pass
                if db:
                    try:
                        db.close()
                    except:
                        pass
                # Página de erro montada como HTML puro, e não com
                # render_template_string: o traceback é texto arbitrário e
                # costuma conter chaves do Jinja (ex.: uma linha de template no
                # rastro). Passá-lo pelo motor fazia a própria página de erro
                # estourar, e a exceção nova subia até o login_required — o
                # usuário via "faça login de novo" em vez da causa.
                from html import escape

                erro_html = (
                    "<h1>Erro ao Verificar Permissões</h1>"
                    f"<p><strong>Erro:</strong> {escape(str(e))}</p>"
                    f"<p><strong>Tipo:</strong> {escape(type(e).__name__)}</p>"
                    f"<pre>{escape(traceback.format_exc())}</pre>"
                    f'<a href="{escape(url_for("core.index"))}">Voltar para o painel</a>'
                )
                flash(f"Erro ao verificar permissões: {str(e)}. Tente novamente.", "error")
                return erro_html, 500


        @wraps(f)
        def decorated_function(*args, **kwargs):
            # A rota roda FORA do try da checagem. Quando rodava dentro, uma
            # falha da rota (um template com variável inexistente, por exemplo)
            # era tratada como falha de permissão: virava a página "Erro ao
            # Verificar Permissões" que, ao ser renderizada com o traceback
            # dentro, estourava de novo e caía no login_required de fora, que
            # redireciona para o login. Na tela, qualquer erro de rota parecia
            # que o sistema tinha deslogado o usuário.
            resposta = checar_permissao(*args, **kwargs)
            if resposta is not SEGUE:
                return resposta
            return f(*args, **kwargs)

        return decorated_function
    return decorator
