"""
Aplicação Flask - Factory Pattern
"""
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

    # Requisição lenta vira linha no log, com o tempo. Sem isso, "o sistema está
    # lento" não tem como virar diagnóstico: o log dizia qual rota foi chamada,
    # mas não quanto demorou.
    import time as _time
    from flask import g as _g, request as _request

    LIMITE_LENTO = float(os.environ.get("SGC_LOG_LENTO_SEG", "1.0"))

    @app.before_request
    def _marcar_inicio():
        _g._inicio_req = _time.perf_counter()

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
    
    # Registra blueprints - Rotas principais
    from app.routes import auth, core, agenda, autorizacao, solicitacao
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
    app.register_blueprint(tratamento.bp)
    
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
