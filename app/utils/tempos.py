"""Tempos configuráveis: alerta por etapa e devolução da agenda.

Dois números que até aqui viviam em variável de ambiente e no código:

  ALERTA       a partir de quantas horas parado o card fica em alerta. Era um
               SGC_URGENT_HOURS único para o sistema inteiro — o que trata
               "Documentação" e "Aguardando Autorização - Unimed" como se
               tivessem o mesmo ritmo, e eles não têm. Agora há um padrão e,
               por cima dele, um valor por etapa.

  RETORNO      quantas horas depois do horário marcado um agendamento sem
               baixa volta para a fila de entrada (ver retorno_agenda.py).

Ambos passam a ser editáveis em Configurações › Tempos e alertas. As variáveis
de ambiente continuam valendo como PADRÃO enquanto ninguém salvou nada, para
que nada mude de comportamento só por instalar esta versão.

Leitura é barata (uma tabela de poucas linhas) e acontece uma vez por tela, de
propósito: um cache aqui significaria salvar a configuração e não ver efeito,
que é o tipo de coisa que faz a equipe achar que a tela está quebrada.
"""
import os

from flask import g, has_request_context

from app.utils.esquema import uma_vez

from app.utils.database import get_mysql_connection

CHAVE_ALERTA = "alerta"
CHAVE_RETORNO = "retorno_agenda"
# Cor do card atrasado: StatusID 1 = horas após o prazo para laranja,
# StatusID 2 = para vermelho. Antes delas, vencido é amarelo.
CHAVE_FAIXA = "faixa_atraso"
FAIXAS_PADRAO = (24, 72)
# Etapa para onde a devolução move a solicitação, por motivo. Guardadas aqui
# porque são da mesma decisão ("o que acontece quando a agenda devolve") e a
# tela que as edita é a mesma.
CHAVE_DESTINO_FALTA = "destino_falta"
CHAVE_DESTINO_SEM_BAIXA = "destino_sem_baixa"
CHAVE_DESTINO_CONCLUIDO = "destino_concluido"

# 18 = "Faltou". É a etapa que a fila de entrada já reconhecia como "voltou para
# ser tratado" antes de tudo isto (ver a exceção h.StatusID = 18 em
# routes/solicitacao.py), então é o destino natural.
DESTINO_PADRAO = 18

# 4 = "Documentação". O atendimento realizado não devolve ninguém para a fila:
# ele EMPURRA o processo adiante, para a etapa em que os papéis são reunidos.
DESTINO_CONCLUIDO_PADRAO = 4

# StatusID 0 é o registro global da chave; > 0 é o ajuste daquela etapa.
GLOBAL = 0

LIMITES = (1, 24 * 365)   # 1 hora a um ano: o resto é engano de digitação


def _padrao_alerta():
    try:
        return int(os.environ.get("SGC_URGENT_HOURS", "20"))
    except (TypeError, ValueError):
        return 20


def _padrao_retorno():
    try:
        return int(os.environ.get("SGC_RETORNO_HORAS", "48"))
    except (TypeError, ValueError):
        return 48


def garantir_tabela(cur):
    """Cria a tabela (e migra a versão de desenvolvimento que usava `Horas`).

    Uma vez por processo: isto rodava a cada requisição, e a tela de
    solicitações sozinha fazia quatro CREATE e quatro SHOW COLUMNS por abertura
    (ver app/utils/esquema.py).
    """
    if not uma_vez("configuracoes_tempo"):
        return
    cur.execute("""
        CREATE TABLE IF NOT EXISTS configuracoes_tempo (
            Chave         VARCHAR(40) NOT NULL,
            StatusID      INT NOT NULL DEFAULT 0,
            Valor         INT NOT NULL,
            AtualizadoEm  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                          ON UPDATE CURRENT_TIMESTAMP,
            AtualizadoPor VARCHAR(150),
            PRIMARY KEY (Chave, StatusID)
        ) ENGINE=InnoDB
    """)
    # Tempo de alerta por CONVÊNIO: a mesma etapa anda em ritmos diferentes
    # conforme a operadora (a Unimed responde em dias; outras, em horas).
    # StatusID = 0 vale para todas as etapas daquele convênio.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tempos_convenio (
            ConvenioCod   INT NOT NULL,
            StatusID      INT NOT NULL DEFAULT 0,
            Horas         INT NOT NULL,
            AtualizadoEm  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                          ON UPDATE CURRENT_TIMESTAMP,
            AtualizadoPor VARCHAR(150),
            PRIMARY KEY (ConvenioCod, StatusID)
        ) ENGINE=InnoDB
    """)
    # A primeira versão desta tabela chamava a coluna de Horas. Ela passou a
    # guardar também StatusID de destino, e o nome antigo mentiria.
    cur.execute("SHOW COLUMNS FROM configuracoes_tempo LIKE 'Horas'")
    if cur.fetchone():
        cur.execute("ALTER TABLE configuracoes_tempo CHANGE Horas Valor INT NOT NULL")


class Alertas:
    """Quantas horas cada etapa tolera antes do card virar alerta.

    Com convênio, vale o mais específico: convênio + etapa, depois o convênio
    em todas as etapas, depois a etapa, depois o padrão.
    """

    def __init__(self, padrao, por_etapa=None, por_convenio=None, faixas=None):
        self.padrao = padrao
        self.por_etapa = por_etapa or {}
        self.por_convenio = por_convenio or {}     # {(ConvenioCod, StatusID|0): horas}
        # Horas APÓS o prazo em que o card muda de cor: (laranja, vermelho).
        self.faixas = faixas or FAIXAS_PADRAO

    def faixa(self, horas_paradas, status_id=None, convenio=None):
        """Cor do card pelo atraso: 0 no prazo · 1 vencido (amarelo) ·
        2 atraso ≥ 1ª faixa (laranja) · 3 atraso ≥ 2ª faixa (vermelho)."""
        if horas_paradas is None:
            return 0
        atraso = horas_paradas - self.horas(status_id, convenio)
        if atraso < 0:
            return 0
        if atraso >= self.faixas[1]:
            return 3
        if atraso >= self.faixas[0]:
            return 2
        return 1

    def horas(self, status_id=None, convenio=None):
        """Limite da etapa, caindo no padrão quando ela não tem ajuste próprio."""
        try:
            sid = int(status_id)
        except (TypeError, ValueError):
            sid = None
        try:
            conv = int(convenio) if convenio not in (None, "") else None
        except (TypeError, ValueError):
            conv = None
        if conv is not None and self.por_convenio:
            if sid is not None and (conv, sid) in self.por_convenio:
                return self.por_convenio[(conv, sid)]
            if (conv, GLOBAL) in self.por_convenio:
                return self.por_convenio[(conv, GLOBAL)]
        if sid is None:
            return self.padrao
        return self.por_etapa.get(sid, self.padrao)

    def urgente(self, horas_paradas, status_id=None, convenio=None):
        if horas_paradas is None:
            return False
        return horas_paradas >= self.horas(status_id, convenio)

    def __int__(self):
        # Compatibilidade: as telas ainda imprimem "esperando +Nh" no cabeçalho.
        return self.padrao


def _ler(cur):
    """{(chave, status_id): horas} — tolera a tabela não existir ainda.

    UMA leitura por requisição. A tabela toda cabe em poucas linhas, e quem a
    usa a pede várias vezes na mesma tela (alerta da etapa, horas de retorno e
    destinos da devolução são três perguntas à MESMA tabela) — a de
    solicitações fazia quatro leituras idênticas por abertura.

    O cache vive no `g` do Flask e morre com a requisição, então salvar a
    configuração e recarregar a tela mostra o valor novo. Fora de requisição
    (sincronizadores, scripts) lê direto, como antes.
    """
    if has_request_context() and "_tempos" in g:
        return g._tempos
    dados = _ler_do_banco(cur)
    if has_request_context():
        g._tempos = dados
    return dados


def _ler_do_banco(cur):
    try:
        garantir_tabela(cur)
        cur.execute("SELECT Chave, StatusID, Valor FROM configuracoes_tempo")
        linhas = cur.fetchall()
    except Exception as e:
        print(f"[TEMPOS] leitura: {e}")
        return {}
    fora = {}
    for r in linhas:
        # cursor(dictionary=True) ou tupla: as duas formas aparecem no projeto.
        if isinstance(r, dict):
            fora[(r["Chave"], int(r["StatusID"]))] = int(r["Valor"])
        else:
            fora[(r[0], int(r[1]))] = int(r[2])
    return fora


def _com_cursor(cur, funcao):
    """Executa com o cursor recebido, ou abre um só para isto."""
    if cur is not None:
        return funcao(cur)
    conn = get_mysql_connection()
    c = conn.cursor(dictionary=True)
    try:
        return funcao(c)
    finally:
        c.close()
        conn.close()


def carregar(cur=None):
    """Alertas prontos para a tela."""
    def _faz(c):
        _auto_diario()
        dados = _ler(c)
        padrao = dados.get((CHAVE_ALERTA, GLOBAL), _padrao_alerta())
        por_etapa = {sid: h for (chave, sid), h in dados.items()
                     if chave == CHAVE_ALERTA and sid != GLOBAL}
        faixas = (dados.get((CHAVE_FAIXA, 1), FAIXAS_PADRAO[0]),
                  dados.get((CHAVE_FAIXA, 2), FAIXAS_PADRAO[1]))
        return Alertas(padrao, por_etapa, por_convenio(c), faixas)
    return _com_cursor(cur, _faz)


def por_convenio(cur):
    """{(ConvenioCod, StatusID): horas} — StatusID 0 = todas as etapas."""
    if has_request_context() and "_tempos_conv" in g:
        return g._tempos_conv
    try:
        garantir_tabela(cur)
        cur.execute("SELECT ConvenioCod, StatusID, Horas FROM tempos_convenio")
        linhas = cur.fetchall()
    except Exception as e:
        print(f"[TEMPOS] por convênio: {e}")
        linhas = []
    saida = {}
    for r in linhas:
        v = list(r.values()) if isinstance(r, dict) else list(r)
        saida[(int(v[0]), int(v[1]))] = int(v[2])
    if has_request_context():
        g._tempos_conv = saida
    return saida


def salvar_convenio(cur, convenio, geral=None, por_etapa=None, usuario=None):
    """Troca os ajustes de UM convênio. Vazio = segue a regra geral da etapa."""
    if has_request_context():
        g.pop("_tempos_conv", None)
    garantir_tabela(cur)
    conv = int(convenio)
    # Valor automático (média) que volta igual continua automático: salvar o
    # convênio por outra etapa não pode congelar a média de Em Análise.
    cur.execute("SELECT StatusID, Horas FROM tempos_convenio WHERE ConvenioCod = %s AND AtualizadoPor = %s",
                (conv, AUTOMATICO))
    autos = {}
    for r in cur.fetchall():
        v = list(r.values()) if isinstance(r, dict) else list(r)
        autos[int(v[0])] = int(v[1])
    cur.execute("DELETE FROM tempos_convenio WHERE ConvenioCod = %s", (conv,))
    itens = [(GLOBAL, geral)] + list((por_etapa or {}).items())
    gravados = 0
    for sid, horas in itens:
        try:
            sid = int(sid)
        except (TypeError, ValueError):
            continue
        h = _valido(horas)
        if h:
            quem = AUTOMATICO if autos.get(sid) == h else (usuario or "")[:150]
            cur.execute("""INSERT INTO tempos_convenio (ConvenioCod, StatusID, Horas, AtualizadoPor)
                           VALUES (%s, %s, %s, %s)""", (conv, sid, h, quem))
            gravados += 1
    return gravados


# ---------------------------------------------------------------- automático
# Em Análise (6) por convênio: o prazo padrão é o TEMPO MÉDIO que as guias
# daquele convênio passaram na etapa nos últimos 180 dias (só convênios com 3+
# passagens). Recalculado uma vez por dia; valor que alguém ajustou à mão não
# é sobrescrito (AtualizadoPor diferente de AUTOMATICO).
AUTOMATICO = "Automático (média)"
ETAPAS_AUTOMATICAS = (6,)
CHAVE_MEDIA = "media_auto"
DIAS_MEDIA, MINIMO_PASSAGENS = 180, 3


def medias_por_convenio(cur, status_id=6, dias=DIAS_MEDIA, minimo=MINIMO_PASSAGENS):
    """{ConvenioCod: (horas, passagens)} — tempo médio na etapa, por convênio."""
    cur.execute("""
        SELECT s.ConvenioCod AS conv, COUNT(*) AS n,
               AVG(TIMESTAMPDIFF(MINUTE, h.DataRegistro, nx.DataRegistro)) / 60 AS horas
          FROM autorizacaostatushistorico h
          JOIN autorizacaostatushistorico nx ON nx.StatusHistoricoID = (
               SELECT MIN(x.StatusHistoricoID) FROM autorizacaostatushistorico x
                WHERE x.SolicitacaoID = h.SolicitacaoID AND x.StatusHistoricoID > h.StatusHistoricoID)
          JOIN (SELECT SolicitacaoID, MAX(ConvenioCod) AS ConvenioCod FROM solicitacoes
                 GROUP BY SolicitacaoID) s ON s.SolicitacaoID = h.SolicitacaoID
         WHERE h.StatusID = %s AND h.DataRegistro >= NOW() - INTERVAL %s DAY
           AND s.ConvenioCod IS NOT NULL
         GROUP BY s.ConvenioCod
        HAVING COUNT(*) >= %s""", (int(status_id), int(dias), int(minimo)))
    saida = {}
    for r in cur.fetchall():
        v = r if isinstance(r, dict) else dict(zip(("conv", "n", "horas"), r))
        h = int(round(float(v["horas"] or 0)))
        if h >= LIMITES[0]:
            saida[int(v["conv"])] = (min(h, LIMITES[1]), int(v["n"]))
    return saida


def atualizar_automatico(cur, forcar=False):
    """Grava a média de cada convênio nas etapas automáticas. Uma vez por dia
    (ou já, com forcar). Não toca em valor ajustado à mão. Devolve quantos gravou."""
    from datetime import date
    garantir_tabela(cur)
    hoje = date.today().toordinal()
    cur.execute("SELECT Valor FROM configuracoes_tempo WHERE Chave = %s AND StatusID = 0", (CHAVE_MEDIA,))
    r = cur.fetchone()
    ultimo = (list(r.values())[0] if isinstance(r, dict) else r[0]) if r else None
    if not forcar and ultimo == hoje:
        return 0
    gravados = 0
    for sid in ETAPAS_AUTOMATICAS:
        cur.execute("SELECT ConvenioCod, AtualizadoPor FROM tempos_convenio WHERE StatusID = %s", (sid,))
        manuais = set()
        for x in cur.fetchall():
            v = list(x.values()) if isinstance(x, dict) else list(x)
            if (v[1] or "") != AUTOMATICO:
                manuais.add(int(v[0]))
        for conv, (horas, _n) in medias_por_convenio(cur, sid).items():
            if conv in manuais:
                continue
            cur.execute("""INSERT INTO tempos_convenio (ConvenioCod, StatusID, Horas, AtualizadoPor)
                           VALUES (%s, %s, %s, %s)
                           ON DUPLICATE KEY UPDATE Horas = VALUES(Horas), AtualizadoPor = VALUES(AtualizadoPor)""",
                        (conv, sid, horas, AUTOMATICO))
            gravados += 1
    cur.execute("""INSERT INTO configuracoes_tempo (Chave, StatusID, Valor, AtualizadoPor)
                   VALUES (%s, 0, %s, %s) ON DUPLICATE KEY UPDATE Valor = VALUES(Valor)""",
                (CHAVE_MEDIA, hoje, AUTOMATICO))
    if has_request_context():
        g.pop("_tempos_conv", None)
    return gravados


def retorno_horas(cur=None):
    def _faz(c):
        return _ler(c).get((CHAVE_RETORNO, GLOBAL), _padrao_retorno())
    return _com_cursor(cur, _faz)


def destinos(cur=None):
    """{motivo: StatusID} para onde a devolução move a solicitação.

    Devolvido como dicionário e não como duas funções porque quem usa precisa
    das duas juntas: a fila de entrada monta um IN com elas, e a tela decide a
    marca vermelha comparando a etapa atual com o destino do motivo.
    """
    def _faz(c):
        dados = _ler(c)
        return {
            "falta": dados.get((CHAVE_DESTINO_FALTA, GLOBAL), DESTINO_PADRAO),
            "sem_baixa": dados.get((CHAVE_DESTINO_SEM_BAIXA, GLOBAL), DESTINO_PADRAO),
            "concluido": dados.get((CHAVE_DESTINO_CONCLUIDO, GLOBAL),
                                   DESTINO_CONCLUIDO_PADRAO),
        }
    return _com_cursor(cur, _faz)


def _valido(horas):
    try:
        h = int(horas)
    except (TypeError, ValueError):
        return None
    return h if LIMITES[0] <= h <= LIMITES[1] else None


def salvar(cur, padrao=None, retorno=None, por_etapa=None, usuario=None,
           destino_falta=None, destino_sem_baixa=None, destino_concluido=None,
           faixa1=None, faixa2=None):
    """Grava o que veio do formulário. Devolve quantos registros mudaram.

    Um valor vazio APAGA o ajuste da etapa em vez de gravar zero: é assim que
    a etapa volta a seguir o padrão, e é o que o campo em branco comunica.
    """
    # O que acabou de mudar não pode ser lido do cache da requisição.
    if has_request_context() and "_tempos" in g:
        g.pop("_tempos", None)
    garantir_tabela(cur)
    gravados = 0

    def _grava(chave, sid, horas):
        nonlocal gravados
        cur.execute("""
            INSERT INTO configuracoes_tempo (Chave, StatusID, Valor, AtualizadoPor)
            VALUES (%s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE Valor = VALUES(Valor),
                                    AtualizadoPor = VALUES(AtualizadoPor)
        """, (chave, sid, horas, (usuario or "")[:150]))
        gravados += 1

    h = _valido(padrao)
    if h:
        _grava(CHAVE_ALERTA, GLOBAL, h)
    h = _valido(retorno)
    if h:
        _grava(CHAVE_RETORNO, GLOBAL, h)
    # Faixas de cor: a 2ª nunca antes da 1ª (senão o laranja nunca apareceria).
    f1, f2 = _valido(faixa1), _valido(faixa2)
    if f1:
        _grava(CHAVE_FAIXA, 1, f1)
    if f2:
        _grava(CHAVE_FAIXA, 2, max(f2, f1 or 0))

    # Destinos: StatusID, não horas — por isso não passam por _valido.
    for chave, valor in ((CHAVE_DESTINO_FALTA, destino_falta),
                         (CHAVE_DESTINO_SEM_BAIXA, destino_sem_baixa),
                         (CHAVE_DESTINO_CONCLUIDO, destino_concluido)):
        try:
            sid = int(valor)
        except (TypeError, ValueError):
            continue
        if sid > 0:
            _grava(chave, GLOBAL, sid)

    for sid, horas in (por_etapa or {}).items():
        try:
            sid = int(sid)
        except (TypeError, ValueError):
            continue
        if sid <= 0:
            continue
        h = _valido(horas)
        if h:
            _grava(CHAVE_ALERTA, sid, h)
        else:
            cur.execute("DELETE FROM configuracoes_tempo WHERE Chave=%s AND StatusID=%s",
                        (CHAVE_ALERTA, sid))
            gravados += 1
    return gravados


_AUTO_DIA = None


def _auto_diario():
    """Roda atualizar_automatico uma vez por dia por processo, na própria conexão."""
    global _AUTO_DIA
    from datetime import date
    if _AUTO_DIA == date.today():
        return
    _AUTO_DIA = date.today()
    try:
        conn = get_mysql_connection(); c = conn.cursor(dictionary=True, buffered=True)
        try:
            atualizar_automatico(c)
            conn.commit()
        finally:
            c.close(); conn.close()
    except Exception as e:
        print(f"[TEMPOS] média automática não atualizada: {e}")
