"""Vigia de requisições presas: quando uma passa do limite, o log ganha a pilha.

O `[LENTO]` diz QUANTO uma requisição demorou, mas só no fim, e não diz ONDE ela
ficou parada. Em 04/12 dezenas de /lembretes/pendentes (duas consultas de
milissegundos) levaram até 118 s e terminaram todas no mesmo segundo: o processo
inteiro estava esperando alguma coisa, e o log não tinha como dizer o quê.

Aqui, uma thread olha a cada poucos segundos as requisições em andamento. Se
alguma passou de SGC_VIGIA_SEG (padrão 20 s), escreve no log a pilha de TODAS as
threads do processo (arquivo, linha e função; nada de variáveis, então nenhum
dado de paciente), no máximo uma vez a cada SGC_VIGIA_INTERVALO_SEG (120 s).
A rota sai sem a query string, que pode trazer nome de paciente.

SGC_VIGIA=0 desliga.
"""
import os
import sys
import threading
import time
import traceback

_ativas = {}            # ident da thread -> (início, método, rota)
_lock = threading.Lock()
_iniciado = False


def entrou(metodo, rota):
    with _lock:
        _ativas[threading.get_ident()] = (time.monotonic(), metodo, rota)


def saiu():
    with _lock:
        _ativas.pop(threading.get_ident(), None)


def em_andamento():
    """[(segundos, método, rota)] das requisições abertas agora, mais antigas primeiro."""
    agora = time.monotonic()
    with _lock:
        itens = list(_ativas.values())
    return sorted(((agora - ini, m, r) for ini, m, r in itens), reverse=True)


def _pilhas(nomes):
    linhas = []
    for ident, frame in sys._current_frames().items():
        if ident == threading.get_ident():
            continue
        quadro = traceback.extract_stack(frame)
        # Só o trecho que é do sistema (app/, conexao_mv) e o último quadro, que
        # é onde a thread está parada (socket, lock, banco...).
        nossos = [q for q in quadro if "/app/" in q.filename or "conexao_mv" in q.filename]
        mostrar = (nossos[-6:] + [quadro[-1]]) if nossos else quadro[-3:]
        if not nossos and any(x in quadro[-1].filename for x in ("waitress", "threading.py", "selectors")):
            continue    # thread ociosa do waitress esperando trabalho
        linhas.append(f"  -- thread {nomes.get(ident, ident)}")
        vistos = set()
        for q in mostrar:
            chave = (q.filename, q.lineno)
            if chave in vistos:
                continue
            vistos.add(chave)
            arq = q.filename.split("/Cirurgia/")[-1]
            linhas.append(f"     {arq}:{q.lineno} {q.name}")
    return linhas


def _laco(limite, intervalo):
    ultimo = 0.0
    while True:
        time.sleep(5)
        try:
            abertas = em_andamento()
            if not abertas or abertas[0][0] < limite:
                continue
            if time.monotonic() - ultimo < intervalo:
                continue
            ultimo = time.monotonic()
            nomes = {t.ident: t.name for t in threading.enumerate()}
            saida = [f"[VIGIA] {len(abertas)} requisição(ões) em andamento "
                     f"@{time.strftime('%d/%m %H:%M:%S')}; a mais antiga há {abertas[0][0]:.0f}s:"]
            saida += [f"  {s:6.1f}s {m} {r}" for s, m, r in abertas[:20]]
            saida.append("  pilhas:")
            saida += _pilhas(nomes)
            print("\n".join(saida), flush=True)
        except Exception as e:      # o vigia nunca pode derrubar o serviço
            print(f"[VIGIA] falhou: {e}", flush=True)


def iniciar():
    global _iniciado
    if _iniciado or os.environ.get("SGC_VIGIA", "1") == "0":
        return
    _iniciado = True
    limite = float(os.environ.get("SGC_VIGIA_SEG", "20"))
    intervalo = float(os.environ.get("SGC_VIGIA_INTERVALO_SEG", "120"))
    threading.Thread(target=_laco, args=(limite, intervalo), name="vigia", daemon=True).start()
