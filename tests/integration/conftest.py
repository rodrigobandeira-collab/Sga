"""Testes de integração: rodam contra o SGI DEMO, nunca contra a produção.

O Demo (sgi-demo.service) é o mesmo código, com banco próprio de dados
fictícios (MariaDB na porta 3317) e as leituras do MV desligadas. Os testes
falam HTTP com ele, como o navegador, e montam a sessão de cada perfil com a
mesma chave do serviço — por isso precisam do arquivo de ambiente do Demo.

Variáveis:
    SGI_TESTE_URL   endereço do Demo (padrão http://127.0.0.1:5071)
    SGI_TESTE_ENV   arquivo de ambiente do Demo (padrão ~/sgi-demo/demo.env)

Travas (os testes param antes de enviar qualquer coisa se alguma falhar):
    - o ambiente carregado tem SGI_DEMO=1;
    - o banco é o do Demo (porta 3317, nome terminado em _demo);
    - a URL não aponta para a porta 5051 da produção.
"""
import os
import urllib.error
import urllib.parse
import urllib.request

import pytest

AGENTE = "pytest-sgi"
URL = os.environ.get("SGI_TESTE_URL", "http://127.0.0.1:5071").rstrip("/")
ENV = os.path.expanduser(os.environ.get("SGI_TESTE_ENV", "~/sgi-demo/demo.env"))


def _carregar_env(caminho):
    with open(caminho, encoding="utf-8") as fh:
        for linha in fh:
            linha = linha.strip()
            if not linha or linha.startswith("#") or "=" not in linha:
                continue
            k, v = linha.split("=", 1)
            os.environ[k.strip()] = v.strip().strip('"').strip("'")
    if os.environ.get("MYSQL_PASSWORD") and not os.environ.get("MYSQL_PASS"):
        os.environ["MYSQL_PASS"] = os.environ["MYSQL_PASSWORD"]


def _travas():
    porta = urllib.parse.urlparse(URL).port
    if porta == 5051:
        pytest.exit("SGI_TESTE_URL aponta para a produção (5051). Testes só no Demo.", 2)
    if not os.path.exists(ENV):
        pytest.skip(f"ambiente do Demo não encontrado ({ENV})", allow_module_level=True)
    _carregar_env(ENV)
    banco = os.environ.get("MYSQL_DATABASE") or os.environ.get("MYSQL_DB") or ""  # mesma ordem do Config
    if os.environ.get("SGI_DEMO") != "1" or not banco.endswith("_demo") \
            or str(os.environ.get("MYSQL_PORT")) != "3317":
        pytest.exit("O ambiente carregado não é o do Demo. Nada foi enviado.", 2)


_travas()


class _SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Resposta:
    def __init__(self, status, headers, corpo):
        self.status, self.headers, self.corpo = status, headers, corpo

    @property
    def texto(self):
        return self.corpo.decode("utf-8", "replace")

    def json(self):
        import json
        return json.loads(self.corpo)

    @property
    def destino(self):
        return self.headers.get("Location") or ""


class Cliente:
    """HTTP com a sessão de um usuário, sem seguir redirecionamento."""

    def __init__(self, cookie=None):
        self.cookie = cookie
        self._op = urllib.request.build_opener(_SemRedirect)

    def _req(self, metodo, caminho, dados=None, timeout=30):
        corpo = urllib.parse.urlencode(dados).encode() if dados is not None else None
        h = {"X-Requested-With": "fetch", "User-Agent": AGENTE}
        if self.cookie:
            h["Cookie"] = self.cookie
        if corpo is not None:
            h["Content-Type"] = "application/x-www-form-urlencoded"
        r = urllib.request.Request(URL + caminho, data=corpo, headers=h, method=metodo)
        try:
            with self._op.open(r, timeout=timeout) as resp:
                return Resposta(resp.status, resp.headers, resp.read())
        except urllib.error.HTTPError as e:
            return Resposta(e.code, e.headers, e.read() or b"")

    def get(self, caminho, **kw):
        return self._req("GET", caminho, **kw)

    def post(self, caminho, dados=None, **kw):
        return self._req("POST", caminho, dados or {}, **kw)


@pytest.fixture(scope="session")
def app_demo():
    from app import create_app
    return create_app()


@pytest.fixture(scope="session")
def banco(app_demo):
    from app.utils.database import get_mysql_connection
    conn = get_mysql_connection()
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def usuario_do_perfil(banco):
    def _achar(perfil):
        cur = banco.cursor(dictionary=True)
        cur.execute("SELECT * FROM usuarios WHERE PerfilID=%s AND Ativo=1 ORDER BY UsuarioID LIMIT 1",
                    (perfil,))
        u = cur.fetchone()
        cur.close()
        if not u:
            pytest.skip(f"Demo sem usuário ativo do perfil {perfil}")
        return u
    return _achar


@pytest.fixture(scope="session")
def cliente_do_perfil(app_demo, usuario_do_perfil):
    """cliente_do_perfil(1) -> Cliente logado como o 1º usuário ativo do perfil."""
    def _cliente(perfil, outro=False):
        u = usuario_do_perfil(perfil)
        if outro:
            from app.utils.database import get_mysql_connection
            c = get_mysql_connection()
            cur = c.cursor(dictionary=True)
            cur.execute("""SELECT * FROM usuarios WHERE PerfilID=%s AND Ativo=1 AND UsuarioID<>%s
                            ORDER BY UsuarioID LIMIT 1""", (perfil, u["UsuarioID"]))
            u = cur.fetchone()
            cur.close()
            c.close()
            if not u:
                pytest.skip(f"Demo sem um segundo usuário do perfil {perfil}")
        sess = {"_user_id": str(u["UsuarioID"]), "_fresh": True, "usuario_id": u["UsuarioID"],
                "perfil_id": perfil, "tipo_usuario": "comum",
                "marcas_permitidas": ["MAX DAY HOSPITAL", "MAX DAY OFTALMO"],
                "user": {k: (str(v) if v is not None else None)
                         for k, v in u.items() if k != "SenhaHash"}}
        # session_protection="strong" do Flask-Login confere um hash do IP e do
        # navegador (_id); sem ele as rotas com @login_required mandam ao login.
        from flask_login.utils import _create_identifier
        with app_demo.test_request_context(environ_base={"REMOTE_ADDR": "127.0.0.1"},
                                           headers={"User-Agent": AGENTE}):
            sess["_id"] = _create_identifier()
        valor = app_demo.session_interface.get_signing_serializer(app_demo).dumps(sess)
        cli = Cliente(f"{app_demo.config.get('SESSION_COOKIE_NAME', 'session')}={valor}")
        cli.usuario_id = u["UsuarioID"]
        return cli
    return _cliente


@pytest.fixture
def anonimo():
    return Cliente()
