"""
Utilitários de conexão com banco de dados
"""
import os
import threading

import mysql.connector
from mysql.connector import Error, pooling

from app.config import Config


_POOL = None
_POOL_LOCK = threading.Lock()


def _blindar_close_do_pool():
    """Fechar a mesma conexão duas vezes não pode corromper o pool.

    O código fecha a conexão num `return` antecipado e de novo no `finally` em
    vários lugares. No driver, o 2º close() de uma conexão do pool chama
    add_connection(None), que ABRE UMA CONEXÃO NOVA e a enfia na fila: o pool
    passa a ter mais conexões do que o tamanho dele, e mais tarde quem devolve
    a sua de verdade recebe "Failed adding connection; queue is full" (Agenda e
    automação do Saúde Recife, 30/11/2026).

    Aqui: o 2º close() não faz nada; e se a fila estiver cheia ao devolver, a
    conexão é fechada de verdade em vez de derrubar a tela.
    """
    original = pooling.PooledMySQLConnection.close
    if getattr(original, "_blindado", False):
        return

    def close(self):
        cnx = getattr(self, "_cnx", None)
        if cnx is None:
            return
        try:
            original(self)
        except pooling.errors.PoolError:
            self._cnx = None
            try:
                if cnx is not None:
                    cnx.close()
            except Exception:
                pass

    close._blindado = True
    pooling.PooledMySQLConnection.close = close


_blindar_close_do_pool()


def _tamanho_pool():
    """Uma conexão por thread do waitress, com teto do driver (32).

    O serviço roda com --threads=16. Menos que isso e uma tela que abre várias
    conexões passa a esperar por outra requisição.
    """
    try:
        desejado = int(os.environ.get("MYSQL_POOL_SIZE", "16"))
    except ValueError:
        desejado = 16
    return max(1, min(desejado, 32))


def _criar_pool():
    return pooling.MySQLConnectionPool(
        pool_name="sgc",
        pool_size=_tamanho_pool(),
        pool_reset_session=True,   # devolve a sessão limpa ao pool
        host=Config.MYSQL_HOST,
        port=Config.MYSQL_PORT,
        user=Config.MYSQL_USER,
        password=Config.MYSQL_PASSWORD,
        database=Config.MYSQL_DATABASE,
        connection_timeout=Config.MYSQL_CONNECTION_TIMEOUT,
        autocommit=False,
        raise_on_warnings=False,
    )


def get_mysql_connection():
    """Devolve uma conexão do pool, com a mesma semântica de antes.

    Antes cada chamada abria conexão nova, e uma tela abre muitas: a home fazia
    16 conexões por request, cada uma com handshake TCP, autenticação e dois
    `SET SESSION`. Contra um MySQL na mesma máquina isso quase não aparece;
    contra o banco em outro host, são 16 idas e voltas de rede antes de a
    primeira consulta rodar.

    O contrato não mudou: quem chama continua usando `conn.close()`, que aqui
    devolve a conexão ao pool em vez de derrubá-la. Cada chamada recebe uma
    conexão distinta, então transações seguem isoladas entre si.

    MYSQL_POOL_SIZE ajusta o tamanho; MYSQL_POOL=0 desliga o pool e volta ao
    comportamento antigo, caso algum dia seja preciso descartar essa hipótese.
    """
    global _POOL

    if os.environ.get("MYSQL_POOL") == "0":
        return _conectar_direto()

    if _POOL is None:
        with _POOL_LOCK:
            if _POOL is None:
                _POOL = _criar_pool()

    try:
        conn = _POOL.get_connection()
    except Error as e:
        # Pool esgotado ou indisponível: a requisição vale mais que a economia.
        print(f"[AVISO] Pool indisponível ({e}); abrindo conexão direta.")
        return _conectar_direto()

    # `wait_timeout` do servidor pode ter matado a conexão enquanto ela esperava
    # no pool. ping(reconnect=True) revive antes de devolver ao chamador, senão o
    # erro só apareceria na primeira query de quem pediu.
    try:
        conn.ping(reconnect=True, attempts=2, delay=0)
    except Error as e:
        print(f"[AVISO] Conexão do pool não respondeu ({e}); abrindo conexão direta.")
        try:
            conn.close()
        except Exception:
            pass
        return _conectar_direto()

    return conn


def _conectar_direto():
    """Conexão fora do pool — usada como reserva e quando MYSQL_POOL=0."""
    try:
        return mysql.connector.connect(
            host=Config.MYSQL_HOST,
            port=Config.MYSQL_PORT,
            user=Config.MYSQL_USER,
            password=Config.MYSQL_PASSWORD,
            database=Config.MYSQL_DATABASE,
            connection_timeout=Config.MYSQL_CONNECTION_TIMEOUT,
            autocommit=False,
            raise_on_warnings=False,
        )
    except Error as e:
        print(f"[ERRO] Erro ao conectar ao MySQL: {e}")
        raise


# A conexão com o SQL Server (NAJA) foi removida — o sistema opera sobre o MV
# (Oracle) e o MySQL do SGC. Não há mais get_sqlserver_connection.
