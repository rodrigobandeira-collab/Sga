"""
Conexão com o Oracle do MV (schema DBAMV), somente leitura.

Fica na raiz, e não em app/, para que os sincronizadores rodem sem carregar o Flask.

Lógica portada de `../API/db.py`, que já roda essa conexão em produção. O modo thick
(Instant Client) é o que está homologado ali; o thin não foi testado contra este MV.

Variáveis de ambiente:
    MV_USER, MV_PASSWORD, MV_HOST, MV_PORT, MV_SERVICE
    ORACLE_CLIENT_LIB_DIR  (opcional — caminho do Instant Client)
    MV_POOL_MAX            (opcional — 0 desliga o pool)
"""
import os
from pathlib import Path

import oracledb

BASE_DIR = Path(__file__).resolve().parent

_CLIENT_INICIALIZADO = False
_POOL = None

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
    host = os.getenv("MV_HOST", "").strip()
    port = int(os.getenv("MV_PORT", "1521"))
    service = os.getenv("MV_SERVICE", "").strip()
    return f"//{host}:{port}/{service}"


def _pool():
    global _POOL
    pool_max = int(os.getenv("MV_POOL_MAX", "2"))
    if pool_max <= 0:
        return None
    if _POOL is None:
        init_client()
        _POOL = oracledb.create_pool(
            user=os.getenv("MV_USER", "").strip(),
            password=os.getenv("MV_PASSWORD", "").strip(),
            dsn=mv_dsn(),
            min=1,
            max=pool_max,
            increment=1,
            getmode=oracledb.POOL_GETMODE_WAIT,
            timeout=300,
        )
    return _POOL


def get_mv_connection():
    """Conexão com o Oracle do MV."""
    init_client()
    pool = _pool()
    if pool is not None:
        return pool.acquire()
    return oracledb.connect(
        user=os.getenv("MV_USER", "").strip(),
        password=os.getenv("MV_PASSWORD", "").strip(),
        dsn=mv_dsn(),
    )


def fechar_pool():
    global _POOL
    if _POOL is not None:
        _POOL.close(force=True)
        _POOL = None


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
