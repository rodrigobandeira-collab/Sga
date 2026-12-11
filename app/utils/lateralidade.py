"""Guia de cirurgia não muda de etapa sem a lateralidade informada.

POR QUE
-------
A regra nasceu na quimio ocular, onde a falta do olho tem consequência imediata:
duas aplicações que são um olho cada caem no mesmo bloco de três, e o paciente
aparece como "2 de 3" quando são dois tratamentos correndo em paralelo. Foi o
caso da JOSILDA.

O hospital estendeu a exigência a TODA cirurgia. Faz sentido além da quimio: a
lateralidade é o que o centro cirúrgico precisa para preparar o lado certo, e
descobrir isso no dia é tarde. Cobrar na primeira mudança de etapa é o momento
em que ainda há quem saiba responder — depois a guia anda, troca de mão, e
corrigir vira caça ao médico que pediu.

OD OU OE — e AO só na Unimed. O "AO" (ambos) foi retirado a pedido do hospital:
quando os dois olhos são operados, são dois procedimentos — uma linha cada, cada
uma com o seu lado. Um "AO" numa linha só esconderia o segundo lado dentro do
primeiro. A exceção (22/10/2026) é a Unimed, que autoriza os dois olhos numa
guia só: lá a tela oferece AO, e o editar_solicitacao recusa AO fora dela. A
Saúde Recife entrou na mesma exceção em 26/10/2026.

O QUE NÃO É BLOQUEADO
---------------------
Movimentação AUTOMÁTICA: a devolução da agenda (não compareceu, sem baixa) e o
que vem do MV. Elas não são alguém empurrando a guia adiante — são o sistema
registrando o que já aconteceu. Travar a devolução deixaria a solicitação parada
numa etapa que não corresponde mais à realidade, e travar o MV faria o SGC
divergir do prontuário. A cobrança é de quem move à mão.

Exames (solicitacoes_exames) estão fora: lateralidade ali é opcional e não
divide tratamento nenhum.
"""

# Convênios que autorizam os dois olhos numa guia só (AO). Casa pelo nome, sem
# acento: "UNIMED" cobre UNIMED RECIFE, PF, INTERCÂMBIO e CEMER UNIMED. As telas
# (modal-edicao.js, modal-inserir-externo.js) repetem esta lista.
CONVENIOS_AO = ("UNIMED", "SAUDE RECIFE")
MSG_AO = "Ambos os olhos (AO) só vale para Unimed e Saúde Recife."
LIBERA_AO_TODOS = True


def permite_ao(convenio_nome):
    """Desde 16/11/2026 o AO vale para TODA solicitação de cirurgia, em
    qualquer convênio (pedido do hospital). A lista acima fica só como
    histórico; para voltar à exceção, troque LIBERA_AO_TODOS para False."""
    if LIBERA_AO_TODOS:
        return True
    import unicodedata
    nome = unicodedata.normalize("NFKD", convenio_nome or "").encode("ascii", "ignore").decode().upper()
    return any(c in nome for c in CONVENIOS_AO)


# Lados aceitos. Oftalmologia (MAX DAY OFTALMO) usa o olho; a cirurgia geral
# (MAX DAY HOSPITAL, desde 25/11/2026) usa o lado do corpo, e "Não se aplica"
# conta como informado — é a resposta para cirurgia sem lado (ex.: umbigo).
LADOS_OLHO = ("OD", "OE", "AO")
LADOS_GERAL = ("DIREITO", "ESQUERDO", "BILATERAL", "NAO SE APLICA", "SUPERIOR", "INFERIOR")
LADOS_VALIDOS = LADOS_OLHO + LADOS_GERAL
# Rótulo de tela de cada valor gravado.
ROTULOS = {"OD": "olho direito", "OE": "olho esquerdo", "AO": "ambos os olhos",
           "BI": "ambos os olhos", "DIREITO": "lado direito", "ESQUERDO": "lado esquerdo",
           "BILATERAL": "bilateral", "NAO SE APLICA": "não se aplica",
           "SUPERIOR": "superior", "INFERIOR": "inferior"}
# Para o aviso de cirurgia no MV (DS_LATERALIDADE aceita D/E/B/N).
PARA_MV = {"OD": "D", "OE": "E", "AO": "A", "DIREITO": "D", "ESQUERDO": "E",
           "BILATERAL": "A", "NAO SE APLICA": "N", "SUPERIOR": "N", "INFERIOR": "N"}

MSG = ("Informe a lateralidade de todos os procedimentos em "
       "Ajustar dados (lápis) › Lateralidade antes de mover a guia.")


def sem_lateralidade(cur, solicitacao_ids):
    """Quais destas guias têm alguma linha sem lateralidade. Devolve um set.

    Falha silenciosa devolve set(). A trava é precaução: derrubar a tela de
    autorização inteira porque a checagem não pôde ser feita seria pior do que
    deixar uma guia andar sem o lado.
    """
    ids = [i for i in (solicitacao_ids or []) if i]
    if not ids:
        return set()
    try:
        marcas = ", ".join(["%s"] * len(ids))
        cur.execute(f"""
            SELECT DISTINCT SolicitacaoID FROM solicitacoes
             WHERE SolicitacaoID IN ({marcas})
               AND (Lateralidade IS NULL OR TRIM(Lateralidade) = '')
        """, ids)
        return {(r["SolicitacaoID"] if isinstance(r, dict) else r[0])
                for r in cur.fetchall()}
    except Exception as e:
        print(f"[LATERALIDADE] checagem não avaliada: {e}")
        return set()


def travada(cur, solicitacao_id):
    """Esta guia está travada? Atalho para quem checa uma só."""
    return solicitacao_id in sem_lateralidade(cur, [solicitacao_id])


def marcar(cur, cards):
    """Põe `SemLateralidade` em cada card. O aviso da tela sai daqui.

    O botão desabilitado é cortesia, não segurança: quem recusa de fato é o
    endpoint de mover, porque botão desabilitado não impede um POST.
    """
    try:
        travadas = sem_lateralidade(cur, [c.get("SolicitacaoID") for c in cards])
    except Exception as e:
        print(f"[LATERALIDADE] marca não aplicada: {e}")
        travadas = set()
    for c in cards:
        c["SemLateralidade"] = c.get("SolicitacaoID") in travadas
    return len(travadas)
