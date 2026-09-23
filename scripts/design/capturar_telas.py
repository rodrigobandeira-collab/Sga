"""Sobe o SGC numa porta própria e tira screenshot das telas, autenticado.

O login é feito injetando no browser o mesmo cookie de sessão que o Flask
assinaria — por isso a SECRET_KEY é fixada aqui, e só aqui. Nada disso toca a
instância que roda no serviço.
"""
import os, sys, time, threading, socket
os.environ["SECRET_KEY"] = "captura-de-tela-somente-local"
sys.path.insert(0, "/home/administrador/www/Cirurgia")

from flask.sessions import SecureCookieSessionInterface
from playwright.sync_api import sync_playwright

TELAS = [
    ("home",                  "/"),
    ("solicitacoes",          "/solicitacao"),
    ("classificar",           "/classificar"),
    ("autorizacao",           "/autorizacao"),
    ("autorizacao_orient",    "/autorizacao_orientador"),
    ("autorizacao_sus",       "/autorizacao_sus_orientador"),
    ("agenda",                "/agenda"),
    ("exames_fila",           "/exames"),
    ("exames_catalogo",       "/exames/catalogo"),
    ("relatorios",            "/relatorios/"),
    ("configuracoes",         "/configuracoes"),
]

SESSAO = {
    "usuario_id": 64, "perfil_id": 1,
    "user": {"UsuarioID": 64, "Nome": "Rodrigo Bandeira", "PerfilID": 1},
    "marcas_permitidas": ["MAX DAY OFTALMO"],
    "tem_acesso_sus": True, "tipo_usuario": "comum", "modo_exames": True,
}

def porta_livre():
    s = socket.socket(); s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]; s.close(); return p

def main(destino, largura=1440, altura=900, sufixo=""):
    from run import app
    app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]
    porta = porta_livre()

    from werkzeug.serving import make_server
    servidor = make_server("127.0.0.1", porta, app, threaded=True)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    time.sleep(1.2)

    serializador = SecureCookieSessionInterface().get_signing_serializer(app)
    cookie = serializador.dumps(dict(SESSAO))

    os.makedirs(destino, exist_ok=True)
    feitos = []
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        ctx = navegador.new_context(viewport={"width": largura, "height": altura},
                                    device_scale_factor=1)
        ctx.add_cookies([{"name": "session", "value": cookie,
                          "domain": "127.0.0.1", "path": "/"}])
        pagina = ctx.new_page()
        pagina.on("pageerror", lambda e: None)
        for nome, rota in TELAS:
            try:
                pagina.goto(f"http://127.0.0.1:{porta}{rota}", wait_until="networkidle", timeout=25000)
                pagina.wait_for_timeout(600)   # deixa overlay/animação assentar
                caminho = os.path.join(destino, f"{nome}{sufixo}.png")
                pagina.screenshot(path=caminho, full_page=False)
                feitos.append(f"  OK   {nome:22s} {rota}")
            except Exception as e:
                feitos.append(f"  ERRO {nome:22s} {rota}  {type(e).__name__}: {str(e)[:70]}")
        navegador.close()
    servidor.shutdown()
    print("\n".join(feitos))

if __name__ == "__main__":
    destino = sys.argv[1] if len(sys.argv) > 1 else "/tmp/telas"
    sufixo = sys.argv[2] if len(sys.argv) > 2 else ""
    main(destino, sufixo=sufixo)
