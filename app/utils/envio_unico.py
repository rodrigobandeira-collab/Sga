"""Envio único: o mesmo POST repetido não executa duas vezes.

Com o MV lento, o clique demora a responder e a pessoa clica de novo — e cada
clique gerava um orçamento, um crédito, um agendamento no MV. O navegador
também segura o botão (static/js/envio-unico.js), mas a garantia tem de estar
aqui: requisição repetida por qualquer caminho (duplo clique, F5 que reenvia,
script de tela que não trava o botão) não pode virar transação repetida.

Como funciona: a "mesma requisição" é o mesmo usuário + método + URL + corpo.

  - Enquanto a primeira está em andamento, a repetida ESPERA por ela e devolve
    a mesma resposta — sem executar nada. É a resposta da repetida que o
    navegador mostra (ele abandona a primeira navegação), então ela precisa
    trazer o resultado verdadeiro, não um "aguarde".
  - Terminada a primeira, uma repetida dentro de JANELA segundos recebe a mesma
    resposta (o clique duplo que chegou depois de uma resposta rápida).

Vale para um processo só (o waitress do sgc.service roda um, com threads).
"""
import hashlib
import os
import threading
import time

from flask import g, request, session

METODOS = ("POST", "PUT", "PATCH", "DELETE")
JANELA = float(os.environ.get("SGC_ENVIO_UNICO_JANELA", "5"))
ESPERA_MAX = 300            # segundos que a repetida espera pela primeira
CORPO_MAX = 5 * 1024 * 1024  # respostas maiores não são guardadas para repetir

# Login/logout repetidos não são transação, e o login mexe na própria sessão
# que identifica o usuário.
IGNORAR = ("/login", "/logout", "/static/")

_trava = threading.Lock()
_registro = {}              # chave -> _Envio


class _Envio:
    __slots__ = ("evento", "resposta", "fim")

    def __init__(self):
        self.evento = threading.Event()
        self.resposta = None    # (corpo, status, headers, flashes)
        self.fim = None


def _quem():
    uid = session.get("usuario_id")
    if uid:
        return f"u{uid}"
    return f"a{request.remote_addr}|{request.headers.get('User-Agent', '')}"


def _chave():
    corpo = request.get_data(cache=True)     # o form continua legível depois
    h = hashlib.sha256()
    for parte in (_quem(), request.method, request.full_path):
        h.update(parte.encode("utf-8", "replace"))
        h.update(b"\0")
    h.update(corpo or b"")
    return h.hexdigest()


def _limpar(agora):
    for k in [k for k, e in _registro.items()
              if e.fim is not None and agora - e.fim > JANELA]:
        del _registro[k]


def antes():
    if request.method not in METODOS or request.path.startswith(IGNORAR):
        return None
    try:
        chave = _chave()
    except Exception:
        return None                      # corpo ilegível: segue sem a proteção
    agora = time.monotonic()
    with _trava:
        _limpar(agora)
        anterior = _registro.get(chave)
        if anterior is None:
            _registro[chave] = _Envio()
            g._envio_unico = chave
            return None
    print(f"[ENVIO_UNICO] repetido {request.method} {request.path}", flush=True)
    anterior.evento.wait(ESPERA_MAX)
    return _repetir(anterior)


def _repetir(envio):
    from flask import Response, jsonify
    if not envio.resposta:
        # A primeira falhou sem resposta guardável (ou ainda não terminou).
        r = jsonify({"ok": False, "erro": "Esta operação já foi enviada e está "
                     "sendo processada. Aguarde e confira o resultado."})
        r.status_code = 409
        return r
    corpo, status, headers, flashes = envio.resposta
    r = Response(corpo, status=status, headers=headers)
    # A mensagem (flash) da primeira ia no cookie dela, que o navegador
    # descartou ao abandonar aquela navegação: vai de novo nesta sessão.
    if flashes:
        session["_flashes"] = list(session.get("_flashes", [])) + list(flashes)
    return r


def depois(resposta):
    chave = g.pop("_envio_unico", None)
    if not chave:
        return resposta
    envio = _registro.get(chave)
    # Erro do servidor não se repete: a próxima tentativa tem de executar.
    if envio is not None and resposta.status_code < 500 \
            and not resposta.direct_passthrough and not resposta.is_streamed:
        try:
            corpo = resposta.get_data()
            if len(corpo) <= CORPO_MAX:
                headers = [(n, v) for n, v in resposta.headers.items()
                           if n.lower() not in ("set-cookie", "content-length")]
                envio.resposta = (corpo, resposta.status_code, headers,
                                  list(session.get("_flashes", [])))
        except Exception:
            pass
    g._envio_unico_fim = chave
    return resposta


def encerrar(_erro=None):
    chave = g.pop("_envio_unico_fim", None) or g.pop("_envio_unico", None)
    if not chave:
        return
    envio = _registro.get(chave)
    if envio is not None:
        envio.fim = time.monotonic()
        if envio.resposta is None:
            # Falhou: quem esperava recebe o aviso, e tentar de novo executa.
            with _trava:
                _registro.pop(chave, None)
        envio.evento.set()


def instalar(app):
    app.before_request(antes)
    app.after_request(depois)
    app.teardown_request(encerrar)
