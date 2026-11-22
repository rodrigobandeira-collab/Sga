"""
Aplicação Flask - Factory Pattern
"""
import threading
from flask import Flask
from app.config import Config
from app.extensions import login_manager


def create_app(config_class=Config):
    """
    Factory function para criar e configurar a aplicação Flask.
    
    Args:
        config_class: Classe de configuração a ser usada
        
    Returns:
        Flask app instance configurada
    """
    import os
    base_dir = os.path.dirname(os.path.abspath(__file__))
    app = Flask(__name__, 
                template_folder=os.path.join(base_dir, 'templates'),
                static_folder=os.path.join(base_dir, 'static'))
    app.config.from_object(config_class)

    # Publicação atrás do Nginx num SUBCAMINHO (ex.: /sga). O proxy remove o
    # prefixo e manda X-Forwarded-Prefix; o ProxyFix transforma isso em
    # SCRIPT_NAME, e daí todo url_for já sai com o prefixo. Sem prefixo (acesso
    # direto por IP:5051) nada muda — X-Forwarded-Prefix simplesmente não vem.
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    # Configurações adicionais
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.jinja_env.auto_reload = True
    # Estático cacheável por um ano porque a URL carrega a data do arquivo (ver
    # _versionar_estatico): trocar o arquivo troca a URL, então nunca se serve
    # versão velha. Antes era 0 — cada navegação revalidava ~18 arquivos, e a
    # equipe precisava de Ctrl+F5 a cada ajuste de CSS.
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 31536000

    @app.url_defaults
    def _versionar_estatico(endpoint, values):
        """Acrescenta ?v=<mtime> a toda URL de /static."""
        if endpoint != "static" or "filename" not in values:
            return
        caminho = os.path.join(app.static_folder, values["filename"])
        try:
            values["v"] = int(os.stat(caminho).st_mtime)
        except OSError:
            pass  # arquivo inexistente: deixa a URL como está

    # Envio único: o mesmo POST repetido (duplo clique, lentidão) não executa
    # duas vezes. Registrado antes de tudo para o after_request dele rodar por
    # último e guardar a resposta final. Ver app/utils/envio_unico.py.
    from app.utils import envio_unico
    envio_unico.instalar(app)

    import time as _time
    from flask import g as _g, request as _request

    # Injeta o prefixo de publicação em toda página HTML. Fica aqui, e não nos
    # templates, porque há telas que não estendem base nenhuma (login,
    # autorizacao, autorizacao_orientador…): um único ponto cobre todas, e
    # QUANDO NÃO HÁ PREFIXO nada é injetado — o acesso direto por IP:porta
    # segue byte a byte igual ao de hoje.
    @app.after_request
    def _injetar_raiz(resposta):
        raiz = _request.script_root or ""
        if not resposta.content_type or \
                not resposta.content_type.startswith("text/html"):
            return resposta
        try:
            corpo = resposta.get_data(as_text=True)
        except (UnicodeDecodeError, RuntimeError):
            return resposta
        if "<head" not in corpo or "SGA_RAIZ" in corpo:
            return resposta
        # A documentação pública é uma página fechada em si: injetar o aviso de
        # lembretes ali faria a página chamar /lembretes/pendentes sem sessão e
        # cair no login — um erro no console de quem só quer ler o documento.
        if (_request.endpoint or "") == "core.docs":
            return resposta
        marca = corpo.index("<head")
        fim = corpo.index(">", marca) + 1
        # Sem prefixo entra só a função identidade: o SGA_URL dos redirects
        # precisa existir sempre, senão quem clica em "Agendar" no acesso
        # direto toma ReferenceError. Com prefixo, entra o arquivo inteiro.
        if raiz:
            script = (f'<script>window.SGA_RAIZ="{raiz}";</script>'
                      f'<script src="{raiz}/static/js/raiz.js"></script>')
        else:
            script = ('<script>window.SGA_RAIZ="";'
                      'window.SGA_URL=function(u){return u;};</script>')
        # Aviso de lembretes vencidos: entra em TODA tela pelo mesmo motivo que
        # o raiz.js — várias telas não estendem base nenhuma, e o alerta não
        # pode depender de a pessoa abrir justo a tela do card.
        # Caixas de confirmação/aviso do sistema (dialogo.js) em TODA tela: as que
        # não estendem base nenhuma caíam no confirm()/alert() do navegador.
        if "dialogo.js" not in corpo:
            script += (f'<link rel="stylesheet" href="{raiz}/static/css/dialogo.css?v=20260930a">'
                       f'<script src="{raiz}/static/js/dialogo.js?v=20260930a"></script>')
        # Trava o clique repetido em formulários e chamadas que gravam (o
        # servidor também barra: app/utils/envio_unico.py).
        script += f'<script src="{raiz}/static/js/envio-unico.js?v=20261001a"></script>'
        script += (f'<link rel="stylesheet" href="{raiz}/static/css/lembrete-alerta.css?v=20260930a">'
                   f'<script src="{raiz}/static/js/lembretes-alerta.js?v=20260930a" defer></script>')
        # Faixa de TREINAMENTO. Entra aqui, e não nos templates, pelo mesmo
        # motivo do resto: há telas que não estendem base nenhuma, e esta é a
        # marca que impede alguém de achar que está atendendo de verdade.
        try:
            from app.utils import mv_modo
            if mv_modo.ativo():
                script += (f'<link rel="stylesheet" href="{raiz}/static/css/treinamento.css">'
                           f'<script src="{raiz}/static/js/treinamento.js" defer></script>')
        except Exception:
            pass
        resposta.set_data(corpo[:fim] + script + corpo[fim:])
        return resposta

    # Requisição lenta vira linha no log, com o tempo. Sem isso, "o sistema está
    # lento" não tem como virar diagnóstico: o log dizia qual rota foi chamada,
    # mas não quanto demorou.
    LIMITE_LENTO = float(os.environ.get("SGC_LOG_LENTO_SEG", "1.0"))

    @app.before_request
    def _marcar_inicio():
        _g._inicio_req = _time.perf_counter()

    # Modo médico (prestador) é só consulta: nenhuma gravação — comentar,
    # anexar, mover etapa, lembrete, pendência — em tela nenhuma. Esconder os
    # botões não basta, porque botão escondido não impede um POST.
    LIVRES_MEDICO = {"auth.login", "auth.logout", "auth.trocar_senha", "auth.preencher_dados",
                     "relatorios.executar", "static"}
    LIVRES_SECRETARIA = {"solicitacao.inserir_solicitacao_externa", "lookups.cadastrar_paciente_mv"}

    @app.before_request
    def _medico_somente_leitura():
        if _request.method in ("GET", "HEAD", "OPTIONS") or _request.endpoint in LIVRES_MEDICO:
            return None
        from flask import session as _sess, jsonify as _json
        if not _sess.get("usuario_id"):
            return None
        from app.utils import modo_medico
        ctx = modo_medico.contexto_medico()
        if ctx is None:
            return None
        # Secretária de médico consulta como o médico, mas abre solicitação
        # (e cadastra o paciente no MV, quando ele ainda não existe lá). O
        # médico da solicitação é travado na própria rota.
        if ctx.get("secretaria") and _request.endpoint in LIVRES_SECRETARIA:
            return None
        msg = "Seu acesso é só de consulta."
        return _json({"ok": False, "sucesso": False, "erro": msg, "error": msg, "mensagem": msg}), 403

    @app.after_request
    def _registrar_lentidao(resposta):
        inicio = getattr(_g, "_inicio_req", None)
        if inicio is not None:
            segundos = _time.perf_counter() - inicio
            if segundos >= LIMITE_LENTO:
                print(f"[LENTO] {segundos:.2f}s {_request.method} {_request.full_path} "
                      f"-> {resposta.status_code}", flush=True)
        return resposta
    
    # Inicializa extensões
    login_manager.init_app(app)
    login_manager.session_protection = "strong"
    
    # Registra context processors
    from app.routes.auth import init_context_processors
    init_context_processors(app)

    # Modo treinamento: liga o resolvedor que manda as conexões do MV para o
    # ambiente de homologação de quem estiver treinando. Antes dos blueprints
    # porque as rotas já consultam o MV no primeiro acesso.
    try:
        from app.utils import mv_modo
        mv_modo.instalar(app)
        if mv_modo.permitido():
            print("OK: modo treinamento disponivel (MV de homologacao configurado)")
    except Exception as e:
        print(f"[AVISO] modo treinamento: {e}")
    
    # Registra blueprints - Rotas principais
    from app.routes import auth, core, agenda, autorizacao, solicitacao, quimio
    from app.routes import comentarios, lookups, exames, painel
    
    app.register_blueprint(auth.bp)
    app.register_blueprint(core.bp)
    app.register_blueprint(agenda.bp)
    app.register_blueprint(autorizacao.bp)
    app.register_blueprint(solicitacao.bp)
    app.register_blueprint(comentarios.bp)
    app.register_blueprint(lookups.bp)
    app.register_blueprint(exames.bp)
    app.register_blueprint(painel.bp)
    from app.routes import sauderecife
    app.register_blueprint(sauderecife.bp)
    from app.routes import agendar_paciente
    app.register_blueprint(agendar_paciente.bp)
    from app.routes import orcamento
    app.register_blueprint(orcamento.bp)
    from app.routes import central
    app.register_blueprint(central.bp)
    
    # Registra blueprints - Módulos individuais
    from app.routes import anexos, auditoria, cirurgia, configuracoes
    from app.routes import duplicar, historico, lembretes, pendencia
    from app.routes import relatorios, tratamento
    
    app.register_blueprint(anexos.bp)
    app.register_blueprint(auditoria.bp)
    app.register_blueprint(cirurgia.bp)
    app.register_blueprint(configuracoes.bp)
    app.register_blueprint(duplicar.bp)
    app.register_blueprint(historico.bp)
    app.register_blueprint(lembretes.bp)
    app.register_blueprint(pendencia.bp)
    app.register_blueprint(relatorios.bp)
    app.register_blueprint(quimio.bp)
    app.register_blueprint(tratamento.bp)
    # Secretária de médico: solicitações dos médicos dela, por etapa.
    from app.routes import secretaria
    app.register_blueprint(secretaria.bp)
    from app.routes import equipe
    app.register_blueprint(equipe.bp)
    from app.routes import opme
    app.register_blueprint(opme.bp)
    
    # Garante tabelas essenciais (perfil_modulo para menus por perfil)
    try:
        from app.routes.configuracoes import _ensure_perfil_modulo_table
        _ensure_perfil_modulo_table()
    except Exception as e:
        print(f"[AVISO] perfil_modulo: {e}")

    # A sincronização com o NAJA (SQL Server) foi removida — o sistema opera
    # sobre o MV. Não há mais serviço de sincronização em background.

    # Middleware para monitoramento de rotas (apenas em desenvolvimento)
    if app.config.get("DEBUG"):
        @app.before_request
        def monitorar_rotas():
            from flask import request
            print(f"[REQUISIÇÃO] Rota chamada: {request.path} | Método: {request.method}")
    
    _aquecer(app)

    print("OK: Aplicacao Flask inicializada com sucesso")

    return app


def _aquecer(app):
    """Compila as telas mais usadas e abre uma conexão antes do primeiro acesso.

    Jinja compila cada template no primeiro uso, e o pool do MySQL abre as
    conexões sob demanda: quem abrisse a primeira tela depois de um restart
    pagava tudo isso junto — medimos 16 segundos numa tela que, aquecida,
    responde em 80 ms. O custo passa para o boot do serviço, onde não há
    ninguém esperando.

    Falha aqui não pode derrubar o serviço: é otimização, não requisito.
    """
    telas = [
        "base.html", "base_sga.html",
        "exames/fila.html", "exames/_lista_fila.html",
        "exames/demanda.html", "exames/_lista_demanda.html", "exames/catalogo.html",
        "central/escalas.html", "central/mapa.html", "central/cirurgia.html",
        "orcamento/creditos.html", "orcamento/consulta.html", "orcamento/impressao.html", "agenda/_lista.html", "agenda/_detalhe.html",
        "autorizacao/index.html", "autorizacao/_lista.html",
        "painel/index.html", "historico.html", "config_usuarios.html",
        "solicitacoes.html", "quimio/index.html", "quimio/tratamento.html",
        "orcamento/novo.html",
    ]
    for tela in telas:
        try:
            app.jinja_env.get_template(tela)
        except Exception as e:
            print(f"[AQUECIMENTO] {tela}: {e}")
    try:
        from app.utils.database import get_mysql_connection

        conn = get_mysql_connection()
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.fetchall()
        cur.close()
        conn.close()
    except Exception as e:
        print(f"[AQUECIMENTO] banco: {e}")

    # O pool do MV (Oracle) também nascia sob demanda, e ninguém o aquecia:
    # a primeira tela que falasse com o MV depois de um restart pagava a
    # criação do pool inteira. Medido em /central/cirurgia: 3.159 ms na
    # primeira vez, 955 ms nas seguintes — dois segundos que eram só abertura
    # de conexão.
    #
    # Em thread porque o MV pode estar fora do ar (o ambiente de treinamento
    # costuma estar): esperar o timeout aqui atrasaria o boot do serviço sem
    # necessidade. Se falhar, o primeiro acesso volta a abrir sob demanda,
    # que é o comportamento de antes.
    def _aquecer_mv():
        try:
            from conexao_mv import get_mv_connection

            con = get_mv_connection()
            cur = con.cursor()
            cur.execute("SELECT 1 FROM DUAL")
            cur.fetchall()
            cur.close(); con.close()
            print("OK: pool do MV aquecido")
        except Exception as e:
            print(f"[AQUECIMENTO] MV: {str(e).splitlines()[0]}")

    try:
        threading.Thread(target=_aquecer_mv, name="aquecer-mv", daemon=True).start()
    except Exception as e:
        print(f"[AQUECIMENTO] MV não agendado: {e}")
