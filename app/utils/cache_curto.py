"""Cache de poucos segundos, com uma só execução por chave ao mesmo tempo.

Para leituras pesadas do MV que a mesma pessoa (ou várias) repete em rajada:
em 09/12, às 16:38, o mapa de procedimentos do dia foi pedido 37 vezes em
poucos minutos, cada pedido abrindo as mesmas consultas no MV. Com o pool do
MV em 8 conexões, a fila travou o mapa e as outras telas que leem o MV.

    memo(("mapa", args...), 20, lambda: gerar(...))

- Dentro do prazo devolve a cópia guardada.
- Se dois pedidos iguais chegam juntos, o segundo espera o primeiro e usa o
  resultado dele, em vez de repetir a consulta ("single flight").
- Erro não é guardado: a próxima chamada tenta de novo.
- Devolve uma cópia (deepcopy), então quem chama pode mexer no resultado.

Só para leitura e com prazo curto: não é lugar de dado que precisa estar certo
no segundo (agenda para marcar, saldo). A chave deve incluir tudo que muda o
resultado — inclusive quem pergunta, quando a resposta depende do usuário.
"""
import copy
import threading
import time

_dados = {}          # chave -> (validade, valor)
_travas = {}         # chave -> Lock
_geral = threading.Lock()
_MAX = 500


def memo(chave, ttl, funcao):
    agora = time.monotonic()
    item = _dados.get(chave)
    if item and item[0] > agora:
        return copy.deepcopy(item[1])
    with _geral:
        trava = _travas.setdefault(chave, threading.Lock())
    with trava:
        item = _dados.get(chave)
        if item and item[0] > time.monotonic():
            return copy.deepcopy(item[1])
        valor = funcao()
        if len(_dados) >= _MAX:
            _limpar()
        _dados[chave] = (time.monotonic() + ttl, valor)
        return copy.deepcopy(valor)


def _limpar():
    agora = time.monotonic()
    for k in [k for k, (v, _x) in list(_dados.items()) if v <= agora]:
        _dados.pop(k, None)
        _travas.pop(k, None)
    if len(_dados) >= _MAX:
        _dados.clear()
