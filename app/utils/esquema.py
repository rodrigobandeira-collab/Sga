"""Garantias de esquema que só precisam rodar uma vez por processo.

Vários módulos guardam o próprio `garantir_tabela(cur)` — criam o que falta e
migram coluna antiga — e chamam isso no começo de cada função que usa a tabela.
Como ideia está certo: a tabela existe sempre, sem passo manual de instalação.

O problema é a FREQUÊNCIA. Eram DDLs a cada requisição: a tela de solicitações
rodava `CREATE TABLE IF NOT EXISTS configuracoes_tempo` quatro vezes, mais
quatro `SHOW COLUMNS`, toda vez que alguém a abria. `CREATE TABLE IF NOT
EXISTS` não é de graça — pega trava de metadados no servidor — e `SHOW COLUMNS`
é uma ida e volta inteira para perguntar algo que a resposta nunca muda em
produção.

A tabela não deixa de existir no meio da tarde. Basta garanti-la na PRIMEIRA
vez, dentro de cada processo. Se alguém apagar a tabela com o serviço no ar,
um restart volta a criá-la — e apagar tabela em produção já pede restart.

    from app.utils.esquema import uma_vez

    def garantir_tabela(cur):
        if not uma_vez("configuracoes_tempo"):
            return
        cur.execute("CREATE TABLE IF NOT EXISTS ...")
"""

import threading

_FEITAS = set()
_TRAVA = threading.Lock()


def uma_vez(chave):
    """True na primeira chamada com esta chave neste processo; False depois.

    Com trava porque o serviço é multi-thread (waitress, 16): duas requisições
    simultâneas chegariam juntas na primeira vez e as duas rodariam o DDL.
    """
    with _TRAVA:
        if chave in _FEITAS:
            return False
        _FEITAS.add(chave)
        return True


def esquecer(chave=None):
    """Faz a próxima chamada valer de novo. Para teste e para quem precise
    forçar a recriação sem derrubar o serviço."""
    with _TRAVA:
        if chave is None:
            _FEITAS.clear()
        else:
            _FEITAS.discard(chave)
