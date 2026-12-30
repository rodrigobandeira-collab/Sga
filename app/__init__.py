"""
Aplicação Flask - Factory Pattern
"""
import threading
from flask import Flask
from app.config import Config
from app.extensions import login_manager
from app.utils import demo as _demo

# Modo demonstração: corta MV, e-mail e portais antes de qualquer outro import
# do app poder guardar a função original (ver app/utils/demo.py).
_demo.bloquear()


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
    _demo.instalar(app)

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
                   f'<script src="{raiz}/static/js/lembretes-alerta.js?v=20261210a" defer></script>')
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
    # Teto de cada chamada ao MV nas telas (conexao_mv.get_mv_connection).
    os.environ.setdefault("MV_CALL_TIMEOUT_MS", "90000")

    @app.before_request
    def _marcar_inicio():
        _g._inicio_req = _time.perf_counter()

    # Modo médico (prestador) é só consulta: nenhuma gravação — comentar,
    # anexar, mover etapa, lembrete, pendência — em tela nenhuma. Esconder os
    # botões não basta, porque botão escondido não impede um POST.
    LIVRES_MEDICO = {"auth.login", "auth.logout", "auth.trocar_senha", "auth.preencher_dados",
                     "relatorios.executar", "static", "treinamento.assistido",
                     "particular_publico.cadastro", "cadastro_publico.secretaria"}
    # Médico e secretária abrem solicitação no nome do(s) médico(s) do vínculo
    # (inserir_externa trava o médico; pedido_completo.salvar grava por ela).
    LIVRES_SECRETARIA = {"solicitacao.inserir_solicitacao_externa", "lookups.cadastrar_paciente_mv",
                         "pedido_completo.salvar"}

    # Cirurgia Agendada (14) e Realizada (15) só mudam pelo mapa cirúrgico ou pelo
    # MV (app/utils/fluxo.py, TRAVADAS_MANUAL). Estas são as rotas de mover à mão.
    MOVER_A_MAO = {"autorizacao.mover_status", "autorizacao.desfazer_status", "autorizacao.autorizar",
                   "pendencia.registrar_pendencia", "pendencia.resolver_pendencia",
                   "pendencia.confirmar_pendencia", "pendencia.devolver_pendencia"}
    LISTAS_QUE_MOVEM = {"autorizacao.autorizacao", "autorizacao.autorizacao_orientador",
                        "autorizacao.autorizacao_sus", "autorizacao.autorizacao_sus_orientador",
                        "autorizacao.fluxo_autorizacao", "autorizacao.fluxo_geral", "autorizacao.fluxo_particular",
                        "autorizacao.alterar_status"}

    @app.before_request
    def _trava_cirurgia_agendada():
        if _request.method != "POST":
            return None
        ep = _request.endpoint
        if ep not in MOVER_A_MAO and not (ep in LISTAS_QUE_MOVEM and _request.form.get("StatusID")):
            return None
        sid = (_request.form.get("SolicitacaoID") or _request.form.get("solicitacao_id") or "").strip()
        aid = (_request.form.get("AutorizacaoID") or "").strip()
        if not sid and not aid:
            return None
        # Sem login, quem responde é o @login_required da rota (a trava diria o nº do aviso).
        from flask_login import current_user as _cu
        if not _cu.is_authenticated:
            return None
        from app.utils import fluxo as _fl
        from app.utils.database import get_mysql_connection as _con
        c = _con(); cur = c.cursor(dictionary=True, buffered=True)
        try:
            msg = _fl.trava_manual(cur, sid or None, aid or None)
        except Exception as e:
            print(f"[TRAVA_AGENDADA] não avaliada: {e}")
            msg = None
        finally:
            cur.close(); c.close()
        if not msg:
            return None
        if ep == "autorizacao.desfazer_status":
            from flask import jsonify as _json
            return _json({"error": msg}), 400
        if ep.startswith("pendencia."):
            from flask import jsonify as _json
            return _json(success=False, error=msg)
        if ep in LISTAS_QUE_MOVEM:
            from flask import flash as _flash, redirect as _redirect
            _flash(msg, "error")
            return _redirect(_request.referrer or _request.full_path)
        return "❌ " + msg, 400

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
        if _request.endpoint in LIVRES_SECRETARIA:
            return None
        # Anexos do pedido completo, logo depois de criar a guia: só em guia de
        # um dos médicos dela (modo_medico.solicitacao_alheia).
        # Contar páginas de um PDF não grava nada (é o "Separar páginas" antes de anexar).
        if _request.endpoint == "anexos.pdf_info":
            return None
        if _request.endpoint in ("anexos.salvar_anexos", "anexos.dividir_anexo_pdf"):
            sid = (_request.form.get("solicitacao_id") or "").strip()
            if sid and not modo_medico.solicitacao_alheia(sid):
                return None
        # Remover ou trocar o tipo: só do anexo que ELE MESMO enviou, em guia do vínculo.
        if _request.endpoint in ("anexos.remover_anexo", "anexos.alterar_tipo_anexo"):
            if modo_medico.anexo_proprio((_request.view_args or {}).get("anexo_id")):
                return None
            msg = "Você só pode alterar ou remover os anexos que você mesmo enviou."
            return _json({"ok": False, "sucesso": False, "status": "erro", "erro": msg, "error": msg,
                          "mensagem": msg}), 403
        msg = "Seu acesso é só de consulta."
        return _json({"ok": False, "sucesso": False, "erro": msg, "error": msg, "mensagem": msg}), 403

    @app.after_request
    def _registrar_lentidao(resposta):
        inicio = getattr(_g, "_inicio_req", None)
        if inicio is not None:
            segundos = _time.perf_counter() - inicio
            if segundos >= LIMITE_LENTO:
                # Só os NOMES dos parâmetros: o valor de ?busca= ou ?nome= pode
                # ser nome de paciente, e log não é lugar de dado de paciente.
                chaves = "&".join(sorted(_request.args.keys()))
                print(f"[LENTO] {segundos:.2f}s {_request.method} {_request.path}"
                      f"{'?' + chaves if chaves else ''} "
                      f"@{_time.strftime('%d/%m %H:%M:%S')} "
                      f"-> {resposta.status_code}", flush=True)
        return resposta

    # Vigia: requisição presa há mais de SGC_VIGIA_SEG põe no log a pilha de
    # todas as threads — o [LENTO] só diz quanto demorou, não onde parou.
    from app.utils import vigia as _vigia
    _vigia.iniciar()

    @app.before_request
    def _vigia_entrou():
        if _request.endpoint not in ("static", "saude.live", "saude.ready"):
            _vigia.entrou(_request.method, _request.path)

    @app.teardown_request
    def _vigia_saiu(_erro=None):
        _vigia.saiu()
    
    # Inicializa extensões
    login_manager.init_app(app)
    login_manager.session_protection = "strong"
    
    # Registra context processors
    from app.routes.auth import init_context_processors
    init_context_processors(app)

    # Menu de módulos (atalho para os outros sistemas do hospital): só a equipe, nas telas com o menu lateral.
    # Médico e modo demonstração ficam de fora.
    from flask import session as _sess, url_for as _url_for
    from flask_login import current_user as _cu
    from app.utils import sgi_modulos, sso_sgc as _sso
    sgi_modulos.registrar(
        app, "sgi", "#sidebar .sidebar__brand|depois", 'id="sidebar"',
        lambda: bool(_cu.is_authenticated and _sess.get("tipo_usuario") != "medico" and not _demo.ativo()),
        lambda n: _url_for("static", filename=n), app.static_folder,
        sso={"segredo": "" if _demo.ativo() else os.getenv("SGI_SSO_SEGREDO", ""), "pasta": os.path.join(os.path.dirname(base_dir), "instance", "sso"),
             "quem": lambda: _sso.quem(), "achar": lambda i: _sso.achar(i), "logar": lambda c: _sso.logar(c),
             "url_login": lambda: _url_for("auth.login"), "completar": lambda i: _sso.completar(i),
             "login_endpoint": "auth.login", "inicio": lambda: _url_for("core.index"), "sair": lambda: _sso.sair()},
        liberados=os.getenv("SGI_MODULOS_LIBERADOS", ""),
        central=os.getenv("SGI_LOGIN_CENTRAL", "") == "1" and not _demo.ativo())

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
    from app.routes import pedido_completo
    app.register_blueprint(pedido_completo.bp)
    from app.routes import particular
    app.register_blueprint(particular.bp)
    app.register_blueprint(particular.publico)   # link do paciente, sem login
    from app.routes import cadastro_secretaria as _cad_sec
    app.register_blueprint(_cad_sec.bp)
    app.register_blueprint(_cad_sec.publico)    # link de cadastro da secretária, sem login
    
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
    from app.routes import treinamento
    app.register_blueprint(treinamento.bp)
    # /health/live e /health/ready, sem login, para o monitoramento.
    from app.routes import saude
    app.register_blueprint(saude.bp)
    from app.routes import irh as _irh
    app.register_blueprint(_irh.bp)
    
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
            return
        # Lista de documentos do Centro cirúrgico do dia: ~7 s para montar.
        try:
            from app.utils import mv_documentos
            mv_documentos.documentos()
        except Exception as e:
            print(f"[AQUECIMENTO] documentos do MV: {str(e).splitlines()[0]}")

    if _demo.ativo():
        return
    try:
        threading.Thread(target=_aquecer_mv, name="aquecer-mv", daemon=True).start()
    except Exception as e:
        print(f"[AQUECIMENTO] MV não agendado: {e}")
    # Guia em Cirurgia Agendada com o aviso cancelado no MV vai para Cirurgia Cancelada.
    try:
        from app.utils import mv_status_cirurgia as _msc
        _msc.iniciar_vigia_canceladas()
    except Exception as e:
        print(f"[CANCELADAS_MV] não agendado: {e}")
