"""
Conexão com o Oracle do MV (schema DBAMV), somente leitura.

Fica na raiz, e não em app/, para que os sincronizadores rodem sem carregar o Flask.

Lógica portada de `../API/db.py`, que já roda essa conexão em produção. O modo thick
(Instant Client) é o que está homologado ali; o thin não foi testado contra este MV.

Variáveis de ambiente:
    MV_USER, MV_PASSWORD, MV_HOST, MV_PORT, MV_SERVICE
    ORACLE_CLIENT_LIB_DIR  (opcional — caminho do Instant Client)
    MV_POOL_MAX            (opcional — 0 desliga o pool)

MODO TESTE
----------
As mesmas variáveis com o prefixo MV_TESTE_ apontam para o MV de homologação
(TST14692). Quando o modo teste está ligado, TODA conversa com o MV — leitura e
escrita — vai para lá, e o de produção não é tocado.

Há dois pools, um por ambiente, escolhidos a cada conexão. Um pool só, trocando
de DSN, entregaria conexões do banco errado para quem pegasse uma já aberta.

Quem decide o modo é `definir_resolvedor`: o Flask registra uma função que lê a
sessão do usuário, de modo que uma pessoa testa sem levar o hospital junto.
Fora do Flask (sincronizadores, scripts) vale só a variável SGC_MV_TESTE, que
nasce desligada — script nenhum entra em teste por engano.
"""
import os
from pathlib import Path

import oracledb

BASE_DIR = Path(__file__).resolve().parent

_CLIENT_INICIALIZADO = False
_POOLS = {}          # "producao" | "teste" -> pool

PRODUCAO, TESTE = "producao", "teste"


def _ligado(valor):
    return (valor or "").strip().lower() in ("1", "true", "sim", "on")


def _modo_do_ambiente():
    return TESTE if _ligado(os.getenv("SGC_MV_TESTE", "0")) else PRODUCAO


_RESOLVEDOR = _modo_do_ambiente


def definir_resolvedor(funcao):
    """Quem responde 'produção ou teste?' a cada conexão.

    Existe para o Flask poder decidir pela sessão do usuário sem que este
    módulo precise importar Flask — ele roda também nos scripts.
    """
    global _RESOLVEDOR
    _RESOLVEDOR = funcao or _modo_do_ambiente


def modo_atual():
    try:
        return TESTE if _RESOLVEDOR() == TESTE else PRODUCAO
    except Exception as e:
        # Falhar aqui não pode mandar ninguém para o banco errado: na dúvida,
        # produção é o ambiente que já estava valendo.
        print(f"[MV] resolvedor de modo falhou ({e}); usando produção")
        return PRODUCAO


def em_teste():
    return modo_atual() == TESTE


def _var(nome, padrao=""):
    """Variável do ambiente ativo: MV_TESTE_<nome> em teste, MV_<nome> fora."""
    if modo_atual() == TESTE:
        valor = os.getenv(f"MV_TESTE_{nome}", "").strip()
        if valor:
            return valor
    return os.getenv(f"MV_{nome}", padrao).strip()


def descricao():
    """Texto curto do que está valendo, para log e para a tela."""
    return f"{modo_atual()} · {_var('SERVICE') or '(sem service)'}"


def alvo():
    """(host, porta, service) do ambiente ativo — para diagnóstico."""
    return _var("HOST"), _var("PORT", "1521"), _var("SERVICE")

# O Instant Client costuma morar num projeto irmão; aceita caminho relativo no .env.
_RAIZES_INSTANT_CLIENT = (
    BASE_DIR,
    BASE_DIR.parent / "Repasse Médico",
    BASE_DIR.parent / "API",
    BASE_DIR.parent,
)
_PADROES_INSTANT_CLIENT = tuple(
    raiz / "instantclient-basic-linux.x64-23.26.1.0.0" / "instantclient_23_26"
    for raiz in _RAIZES_INSTANT_CLIENT
) + (
    Path("/opt/oracle/instantclient_23_26"),
    # Instalação do próprio servidor. Sem ela, este host não achava biblioteca
    # nenhuma e o erro que saía era DPI-1047 ("Cannot locate a 64-bit Oracle
    # Client library: libnnz.so"), que não diz onde o cliente deveria estar.
    Path("/home/administrador/oracle/instantclient_23_4"),
)


def _resolver_instant_client(caminho_bruto):
    """Caminho absoluto do Instant Client, aceitando valor relativo do .env."""
    if caminho_bruto:
        p = Path(caminho_bruto)
        if p.is_absolute():
            return p.resolve() if p.is_dir() else None
        for raiz in _RAIZES_INSTANT_CLIENT:
            candidato = (raiz / p).resolve()
            if candidato.is_dir():
                return candidato
        return None

    for candidato in _PADROES_INSTANT_CLIENT:
        if candidato.is_dir():
            return candidato.resolve()
    return None


def _preparar_libaio(p: Path) -> str:
    """Ubuntu 24.04+ expõe só libaio.so.1t64; o Instant Client procura libaio.so.1."""
    link = p / "libaio.so.1"
    if not link.exists():
        for candidato in (
            Path("/lib/x86_64-linux-gnu/libaio.so.1t64"),
            Path("/lib/x86_64-linux-gnu/libaio.so.1"),
            Path("/usr/lib/x86_64-linux-gnu/libaio.so.1t64"),
            Path("/usr/lib/x86_64-linux-gnu/libaio.so.1"),
        ):
            if candidato.is_file():
                try:
                    link.symlink_to(candidato)
                except OSError:
                    pass
                break
    return str(p)


def _acrescentar_ld_library_path(dir_ic: str) -> None:
    """Evita DPI-1047 (libnnz.so): o diretório precisa estar no LD_LIBRARY_PATH."""
    ic = os.path.normpath(dir_ic)
    atual = os.environ.get("LD_LIBRARY_PATH", "")
    if not atual:
        os.environ["LD_LIBRARY_PATH"] = ic
        return
    partes = [p for p in atual.split(":") if p]
    if ic in {os.path.normpath(p) for p in partes}:
        return
    os.environ["LD_LIBRARY_PATH"] = f"{ic}:{atual}"


def init_client():
    """Inicializa o Instant Client uma única vez por processo."""
    global _CLIENT_INICIALIZADO
    if _CLIENT_INICIALIZADO:
        return

    dir_ic = _resolver_instant_client(os.getenv("ORACLE_CLIENT_LIB_DIR", "").strip())
    if dir_ic:
        lib_dir = _preparar_libaio(dir_ic)
        _acrescentar_ld_library_path(lib_dir)
        oracledb.init_oracle_client(lib_dir=lib_dir)
    _CLIENT_INICIALIZADO = True


def mv_dsn() -> str:
    """DSN do ambiente ativo, com teto de espera na conexão.

    O teto vai no DESCRITOR, e não em tcp_connect_timeout: no modo thick o
    parâmetro do create_pool é ignorado e a espera continuava nos 20s padrão —
    tempo em que a tela inteira fica parada quando o MV não responde.
    """
    host = _var("HOST")
    port = int(_var("PORT", "1521") or 1521)
    service = _var("SERVICE")
    try:
        espera = max(1, int(float(os.getenv("MV_CONNECT_TIMEOUT", "6"))))
    except ValueError:
        espera = 6
    return (f"(DESCRIPTION=(CONNECT_TIMEOUT={espera})(TRANSPORT_CONNECT_TIMEOUT={espera})"
            f"(RETRY_COUNT=0)"
            f"(ADDRESS=(PROTOCOL=TCP)(HOST={host})(PORT={port}))"
            f"(CONNECT_DATA=(SERVICE_NAME={service})))")


def _pool():
    # Quantas conversas com o MV podem correr ao mesmo tempo.
    #
    # Eram 2, e o serviço web roda com --threads=16: a partir da terceira
    # pessoa usando ao mesmo tempo uma tela que lê o MV (agenda, mapa
    # cirúrgico, busca de paciente, orçamento), as demais FICAVAM NA FILA
    # esperando uma conexão se soltar. Medido aqui, com 6 pessoas buscando
    # paciente ao mesmo tempo:
    #
    #     pool 2 -> mediana 507 ms      pool 8 -> mediana 137 ms
    #
    # E a fila piora com o que demora: uma consulta lenta ao MV segurava uma
    # das DUAS conexões e travava todo mundo pelo tempo dela.
    #
    # 8 e não 16 porque cada conexão é uma sessão no Oracle do hospital, que
    # não é só nosso. MV_POOL_MAX ajusta sem mexer no código.
    pool_max = int(os.getenv("MV_POOL_MAX", "8"))
    if pool_max <= 0:
        return None
    modo = modo_atual()
    if modo not in _POOLS:
        init_client()
        dsn = mv_dsn()
        print(f"[MV] abrindo pool de {modo}: {dsn}")
        # tcp_connect_timeout curto: se o host não responde — caso típico do
        # ambiente de treinamento sem liberação de rede — o padrão de 20s
        # congela a tela inteira antes de dizer qualquer coisa.
        _POOLS[modo] = oracledb.create_pool(
            user=_var("USER"),
            password=_var("PASSWORD"),
            dsn=dsn,
            # Duas conexões já abertas e crescimento de duas em duas: cada
            # conexão nova custa um handshake com o Oracle, e pagá-lo de uma em
            # uma no meio do expediente é o mesmo atraso repartido em fatias.
            min=2,
            max=pool_max,
            increment=2,
            getmode=oracledb.POOL_GETMODE_TIMEDWAIT,
            # Espera no MÁXIMO 15s por uma conexão livre. Antes a espera era
            # sem prazo: com o pool ocupado, a tela ficava girando para sempre
            # em vez de dizer que o MV não respondeu. Falhar em 15s é ruim;
            # não falhar nunca é pior.
            wait_timeout=15000,
            timeout=300,
        )
    return _POOLS[modo]


def get_mv_connection():
    """Conexão com o Oracle do MV do ambiente ATIVO (produção ou teste)."""
    init_client()
    pool = _pool()
    if pool is not None:
        conn = pool.acquire()
    else:
        conn = oracledb.connect(user=_var("USER"), password=_var("PASSWORD"), dsn=mv_dsn())
    # Teto por chamada ao Oracle. Sem ele, uma consulta presa no MV segurava a
    # thread do SGA para sempre (dez/2026: um documento do centro cirúrgico
    # ficou 1025 s carregando) e, junto, uma das conexões do pool.
    # Só vale onde MV_CALL_TIMEOUT_MS existe — o serviço web define 90 s em
    # app/__init__.py; os sincronizadores, com consultas longas de propósito,
    # ficam sem teto.
    try:
        ms = int(os.getenv("MV_CALL_TIMEOUT_MS", "0") or 0)
        if ms > 0:
            conn.call_timeout = ms
    except Exception:
        pass
    return conn


def testar(modo=None):
    """(ok, mensagem) de uma conexão ao ambiente pedido. Não levanta.

    Serve para a tela não deixar alguém entrar num modo que não conversa com
    nada — o pior dos dois mundos: acha que está treinando e nada funciona.
    """
    anterior = _RESOLVEDOR
    if modo:
        definir_resolvedor(lambda: modo)
    try:
        with get_mv_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT SYS_CONTEXT('USERENV','DB_NAME') FROM DUAL")
                nome = (cur.fetchone() or [""])[0]
        return True, nome
    except Exception as e:
        return False, str(e).splitlines()[0]
    finally:
        definir_resolvedor(anterior)


def fechar_pool():
    for modo, pool in list(_POOLS.items()):
        try:
            pool.close(force=True)
        except Exception as e:
            print(f"[MV] falha ao fechar pool de {modo}: {e}")
        _POOLS.pop(modo, None)


def fetch_all(sql, params=None):
    """Executa um SELECT e devolve lista de dicionários."""
    with get_mv_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params or {})
            colunas = [d[0] for d in cur.description]
            return [dict(zip(colunas, linha)) for linha in cur.fetchall()]


def ping() -> bool:
    """Testa a conexão. Levanta exceção se o MV estiver inacessível."""
    with get_mv_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM DUAL")
            cur.fetchone()
    return True
