"""Separação do fluxo de trabalho entre Cirurgias e Exames.

O SGA tem dois modos de trabalho, mas o fluxo era um só: uma tabela de status e
uma tabela de transições compartilhadas. Na prática isso vazava de um lado para
o outro — "Para Agendar" (exames) aparecia como destino possível numa guia de
cirurgia, e "Validação OPME" (cirurgia) na fila de exames. Quem configura o
fluxo de um módulo também via e editava o do outro.

O que separa o quê:

  STATUS      statusautorizacao.StatusCategoria diz de qual modo a etapa é.
              NULL = dos dois, e é o valor certo para as etapas realmente
              compartilhadas (Documentação, Liberada, Autorizada…), que existem
              nas telas dos dois lados. Não é "não classificado": é "dos dois".

  TRANSIÇÃO   status_transicao ganhou a coluna Modo, e a chave primária passou a
              incluí-la. A mesma passagem pode valer nos dois modos, em um só,
              ou ter destinos diferentes em cada um.

A migração NÃO muda comportamento: cada transição existente é copiada para os
dois modos, menos quando uma das pontas é exclusiva do outro modo — que é
justamente o vazamento. O resto continua como está, e a tela de Configurações
passa a permitir afinar cada lado.
"""
CIRURGIA, EXAMES = "cirurgia", "exames"
MODOS = (CIRURGIA, EXAMES)
ROTULO = {CIRURGIA: "Cirurgias", EXAMES: "Exames"}

# Etapa compartilhada com nome que só faz sentido num dos modos. A 2
# ("Solicitação Agendada") nos exames é o exame marcado no MV; na cirurgia é o
# paciente na agenda do orientador — nas telas de cirurgia o nome diz isso.
NOMES_NO_MODO = {CIRURGIA: {2: "Agendada com Orientador"}}


def nome_no_modo(status_id, nome, modo=CIRURGIA):
    """Nome da etapa como as telas daquele modo mostram."""
    return NOMES_NO_MODO.get(modo, {}).get(status_id, nome)

# Telas de status_etapas_tela por modo. É de onde sai a classificação inicial:
# em que telas a etapa aparece é o registro mais confiável de a quem ela
# pertence — melhor do que adivinhar pelo nome.
TELAS = {
    EXAMES: ("exames", "exames_agendamento"),
    CIRURGIA: ("autorizacao", "autorizacao_orientador",
               "autorizacao_sus", "autorizacao_sus_orientador"),
}


def normalizar(modo):
    """'cirurgia' | 'exames' | None (= os dois)."""
    m = (modo or "").strip().lower()
    if m in ("exame", "exames"):
        return EXAMES
    if m in ("cirurgia", "cirurgias"):
        return CIRURGIA
    return None


def modo_da_sessao(session):
    """Modo em que a pessoa está trabalhando agora (ver app/utils/modo.py)."""
    return EXAMES if session.get("modo_exames") else CIRURGIA


# ----------------------------------------------------------------- migração

def _categorias_pelas_telas(cur):
    """{StatusID: 'cirurgia'|'exames'|None} deduzido de status_etapas_tela."""
    cur.execute("SELECT Tela, StatusID FROM status_etapas_tela")
    por_status = {}
    for linha in cur.fetchall():
        tela, sid = ((linha["Tela"], linha["StatusID"]) if isinstance(linha, dict)
                     else (linha[0], linha[1]))
        modos = por_status.setdefault(sid, set())
        for modo, telas in TELAS.items():
            if tela in telas:
                modos.add(modo)
    fora = {}
    for sid, modos in por_status.items():
        # Nos dois, ou em nenhum conhecido: fica compartilhado (NULL).
        fora[sid] = next(iter(modos)) if len(modos) == 1 else None
    return fora


def garantir_esquema(cur):
    """Coluna Modo em status_transicao + StatusCategoria preenchida. Idempotente."""
    cur.execute("SHOW COLUMNS FROM status_transicao LIKE 'Modo'")
    if cur.fetchone():
        return False

    categorias = _categorias_pelas_telas(cur)

    # 1) Classifica os status que ainda não têm categoria. Só os vazios: uma
    #    classificação feita à mão na tela não pode ser desfeita por migração.
    for sid, modo in categorias.items():
        if modo:
            cur.execute("""UPDATE statusautorizacao SET StatusCategoria=%s
                            WHERE StatusID=%s AND (StatusCategoria IS NULL
                                                   OR StatusCategoria='')""",
                        (modo, sid))

    # 2) Guarda as transições de hoje antes de mexer na chave primária.
    cur.execute("SELECT StatusOrigemID, StatusDestinoID FROM status_transicao")
    antigas = [((r["StatusOrigemID"], r["StatusDestinoID"]) if isinstance(r, dict)
                else (r[0], r[1])) for r in cur.fetchall()]

    cur.execute("ALTER TABLE status_transicao ADD COLUMN Modo VARCHAR(12) NULL")
    # A PK era (Origem, Destino). Com o modo, a mesma passagem pode existir uma
    # vez por modo — sem trocar a chave, a segunda cópia seria recusada.
    try:
        cur.execute("ALTER TABLE status_transicao DROP PRIMARY KEY")
    except Exception as e:
        print(f"[FLUXO] sem PK anterior para remover: {e}")
    cur.execute("DELETE FROM status_transicao")
    cur.execute("ALTER TABLE status_transicao MODIFY COLUMN Modo VARCHAR(12) NOT NULL")
    cur.execute("ALTER TABLE status_transicao "
                "ADD PRIMARY KEY (StatusOrigemID, StatusDestinoID, Modo)")

    # 3) Reinsere por modo. Uma transição só não entra no modo em que uma das
    #    pontas pertence EXCLUSIVAMENTE ao outro — é o vazamento que se quer
    #    acabar. Todo o resto continua valendo igual, nos dois lados.
    novas = []
    for origem, destino in antigas:
        co, cd = categorias.get(origem), categorias.get(destino)
        cabe = [m for m in MODOS
                if not ((co and co != m) or (cd and cd != m))]
        if not cabe:
            # Regra que atravessa os dois lados (origem exclusiva de um, destino
            # exclusiva do outro). Some se aplicada a regra acima, então fica
            # com o modo da ORIGEM: é dele a tela em que alguém aperta o botão.
            cabe = [co] if co else list(MODOS)
        novas.extend((origem, destino, m) for m in cabe)
    if novas:
        cur.executemany("""INSERT IGNORE INTO status_transicao
                           (StatusOrigemID, StatusDestinoID, Modo) VALUES (%s,%s,%s)""",
                        novas)
    print(f"[FLUXO] status_transicao separada por modo: "
          f"{len(antigas)} regra(s) viraram {len(novas)}")
    return True


# ------------------------------------------------------------------ consulta

def onde_modo(coluna="Modo", modo=None):
    """(fragmento, params) para filtrar por modo; vazio quando modo é None."""
    if not modo:
        return "", []
    return f" AND {coluna} = %s", [modo]


def status_do_modo(cur, modo=None, so_ativos=False):
    """Status do modo pedido, mais os compartilhados (StatusCategoria NULL)."""
    onde, params = [], []
    if modo:
        onde.append("(StatusCategoria = %s OR StatusCategoria IS NULL OR StatusCategoria = '')")
        params.append(modo)
    if so_ativos:
        onde.append("(Ativo = 1 OR Ativo IS NULL)")
    sql = "SELECT StatusID, StatusNome, StatusCategoria, Ativo FROM statusautorizacao"
    if onde:
        sql += " WHERE " + " AND ".join(onde)
    cur.execute(sql + " ORDER BY StatusID", params)
    return cur.fetchall()


def status_inativo(cur, status_id):
    """Nome do status quando ele está DESATIVADO (Configurações › Fluxo), senão
    None. Status desativado não é destino: nenhuma tela manda guia para ele."""
    cur.execute("SELECT StatusNome, Ativo FROM statusautorizacao WHERE StatusID = %s", (status_id,))
    r = cur.fetchone()
    if not r:
        return None
    nome, ativo = (r["StatusNome"], r["Ativo"]) if isinstance(r, dict) else (r[0], r[1])
    return nome if ativo is not None and int(ativo) == 0 else None


def msg_inativo(nome):
    return f"A etapa '{nome}' está desativada em Configurações › Fluxo: não recebe guias."


def transicoes(cur, modo=None, so_ativos=False):
    """{origem: [destinos]} do modo pedido. so_ativos tira os destinos que
    estão desativados — é o que os modais de "Enviar para" oferecem."""
    onde, params = onde_modo("Modo", modo)
    if so_ativos:
        onde += (" AND StatusDestinoID NOT IN (SELECT StatusID FROM statusautorizacao"
                 " WHERE Ativo = 0)")
    cur.execute("SELECT StatusOrigemID, StatusDestinoID FROM status_transicao "
                f"WHERE 1=1{onde} ORDER BY StatusOrigemID, StatusDestinoID", params)
    fora = {}
    for r in cur.fetchall():
        o, d = ((r["StatusOrigemID"], r["StatusDestinoID"]) if isinstance(r, dict)
                else (r[0], r[1]))
        if o is not None and d is not None:
            fora.setdefault(o, []).append(d)
    return fora


def permite(cur, origem, destino, modo):
    """A passagem origem->destino é permitida neste modo?"""
    cur.execute("""SELECT 1 FROM status_transicao
                    WHERE StatusOrigemID=%s AND StatusDestinoID=%s AND Modo=%s LIMIT 1""",
                (origem, destino, modo))
    return cur.fetchone() is not None


def reparar_saidas(cur):
    """Devolve as saídas que a separação por modo tirou demais. Idempotente.

    A primeira separação classificou cada transição pelas DUAS pontas: se a
    ORIGEM fosse exclusiva de um modo, a regra ia só para aquele modo. Isso
    partiu do princípio de que a etapa pertence a quem a exibe em tela — e não
    é verdade. "Solicitação Agendada" só aparece nas telas de exames, mas o
    fluxo de cirurgia passa por ela; "Faltou" não aparece em tela nenhuma e é o
    destino da devolução automática.

    O resultado foi etapa sem saída: o card chegava lá e não tinha para onde
    ir. Um paciente travado é muito pior do que um destino a mais na lista.

    Duas correções, ambas só ACRESCENTAM (nunca apagam, para não desfazer o que
    alguém ajustou na tela de Configurações):

      1. a regra passa a ser decidida pelo DESTINO, que é o que aparece no menu
         "mover para" — é ali que estava o vazamento que se queria acabar;
      2. nenhuma etapa fica sem saída: se depois disso alguma ficar zerada num
         modo em que ela é usada, todas as saídas originais dela voltam.

    Devolve a lista de (origem, destino, modo) inseridos.
    """
    cur.execute("SELECT DISTINCT StatusOrigemID, StatusDestinoID FROM status_transicao")
    pares = [((r["StatusOrigemID"], r["StatusDestinoID"]) if isinstance(r, dict)
              else (r[0], r[1])) for r in cur.fetchall()]
    if not pares:
        return []

    cur.execute("SELECT StatusID, StatusCategoria FROM statusautorizacao")
    categoria = {}
    for r in cur.fetchall():
        sid, cat = ((r["StatusID"], r["StatusCategoria"]) if isinstance(r, dict) else (r[0], r[1]))
        categoria[sid] = (cat or "").strip().lower() or None

    cur.execute("SELECT StatusOrigemID, StatusDestinoID, Modo FROM status_transicao")
    tem = set()
    for r in cur.fetchall():
        o, d, m = ((r["StatusOrigemID"], r["StatusDestinoID"], r["Modo"]) if isinstance(r, dict)
                   else (r[0], r[1], r[2]))
        tem.add((o, d, m))

    novas = []

    def marcar(o, d, m):
        if (o, d, m) not in tem:
            tem.add((o, d, m))
            novas.append((o, d, m))

    # 1) pelo destino
    for o, d in pares:
        for modo in MODOS:
            cat_d = categoria.get(d)
            if cat_d and cat_d != modo:
                continue
            marcar(o, d, modo)

    # 2) nenhuma etapa sem saída
    origens = {}
    for o, d in pares:
        origens.setdefault(o, []).append(d)
    for o, destinos_o in origens.items():
        cat_o = categoria.get(o)
        for modo in MODOS:
            if cat_o and cat_o != modo:
                continue          # etapa que não é deste modo: pode ficar sem saída
            if any((o, d, modo) in tem for d in destinos_o):
                continue
            for d in destinos_o:
                marcar(o, d, modo)

    if novas:
        cur.executemany("""INSERT IGNORE INTO status_transicao
                           (StatusOrigemID, StatusDestinoID, Modo) VALUES (%s,%s,%s)""", novas)
        print(f"[FLUXO] {len(novas)} saída(s) devolvida(s) ao fluxo por modo")
    return novas


def modo_da_tela(tela):
    """De qual modo é a tela (as de autorização são de cirurgia; as de exames,
    de exames). Devolve None para tela desconhecida."""
    alvo = (tela or "").strip().lower()
    for modo, telas in TELAS.items():
        if alvo in telas:
            return modo
    return None


# ---------------------------------------------------------------------------
# Cirurgia Agendada e Realizada não se movem à mão (pedido de 10/12/2026).
#
# Quem mexe nelas é o centro cirúrgico: as ações do mapa cirúrgico (suspender
# → Cirurgia Suspensa; cancelar/realizar no MV, que o sincronismo traz) e o
# próprio MV. "Enviar para", pendência, autorizar, desfazer e o "Alterar etapa"
# do mapa recusam a guia que está numa delas (trava em app/__init__.py).
TRAVADAS_MANUAL = {14: "Cirurgia Agendada", 15: "Cirurgia Realizada",
                   44: "Cirurgia Agendada (Aguardando Pagamento)"}   # 44: Fluxo Particular


def msg_travada(nome):
    return (f"A guia está em {nome}: essa etapa só muda pelas ações do mapa cirúrgico "
            f"(suspender, cancelar, transferir) ou pelo MV.")


def etapa_travada(cur, solicitacao_id=None, autorizacao_id=None):
    """Nome da etapa travada em que a guia está, ou None."""
    if not solicitacao_id and autorizacao_id:
        cur.execute("SELECT SolicitacaoID FROM autorizacao WHERE AutorizacaoID = %s LIMIT 1", (autorizacao_id,))
        r = cur.fetchone()
        solicitacao_id = (r.get("SolicitacaoID") if isinstance(r, dict) else r[0]) if r else None
    if not solicitacao_id:
        return None
    cur.execute("""SELECT StatusID FROM autorizacaostatushistorico WHERE SolicitacaoID = %s
                    ORDER BY Posicao DESC, DataRegistro DESC LIMIT 1""", (solicitacao_id,))
    r = cur.fetchone()
    sid = (r.get("StatusID") if isinstance(r, dict) else r[0]) if r else None
    return TRAVADAS_MANUAL.get(sid)


# Cirurgia Agendada só sai à mão quando o aviso foi CANCELADO no MV (pedido de 11/12/2026).
# Em 04/12 a M97835 voltou de Agendada para Autorizada com o aviso 26357 ainda agendado no
# MV; no reagendamento o SGI recusou por já haver aviso vivo. Avisos da guia: os que o SGI
# criou (avisos_sga) e o vinculado (solicitacoes.CirurgiaISN). Libera se tem ao menos um e
# todos estão com TP_SITUACAO 'C'. Sem aviso, ou MV fora do ar, continua travada.
def _avisos_da_guia(cur, solicitacao_id):
    from app.utils import painel_cirurgias
    painel_cirurgias.garantir(cur)
    cur.execute("""SELECT CdAviso FROM avisos_sga WHERE SolicitacaoID = %s
                   UNION SELECT CirurgiaISN FROM solicitacoes
                    WHERE SolicitacaoID = %s AND CirurgiaISN IS NOT NULL""", (solicitacao_id, solicitacao_id))
    avisos = set()
    for r in cur.fetchall():
        v = r.get("CdAviso") if isinstance(r, dict) else r[0]
        try:
            if v and int(v) > 0:
                avisos.add(int(v))
        except (TypeError, ValueError):
            pass
    return avisos


def trava_manual(cur, solicitacao_id=None, autorizacao_id=None):
    """Mensagem de recusa para mover a guia à mão, ou None se pode mover."""
    if not solicitacao_id and autorizacao_id:
        cur.execute("SELECT SolicitacaoID FROM autorizacao WHERE AutorizacaoID = %s LIMIT 1", (autorizacao_id,))
        r = cur.fetchone()
        solicitacao_id = (r.get("SolicitacaoID") if isinstance(r, dict) else r[0]) if r else None
    nome = etapa_travada(cur, solicitacao_id)
    if not nome:
        return None
    if nome not in (TRAVADAS_MANUAL[14], TRAVADAS_MANUAL[44]):
        return msg_travada(nome)
    avisos = _avisos_da_guia(cur, solicitacao_id)
    if not avisos:
        return (f"A guia está em {nome} sem aviso do MV ligado a ela: essa etapa só muda "
                "pelas ações do mapa cirúrgico ou pelo MV.")
    try:
        from conexao_mv import fetch_all
        ph = ",".join(str(n) for n in sorted(avisos))
        linhas = fetch_all(f"""SELECT CD_AVISO_CIRURGIA, TP_SITUACAO FROM DBAMV.AVISO_CIRURGIA
                                WHERE CD_AVISO_CIRURGIA IN ({ph})""")
    except Exception as e:
        print(f"[TRAVA_AGENDADA] MV não consultado ({type(e).__name__}); guia segue travada")
        return ("Não foi possível conferir o aviso de cirurgia no MV agora. "
                "A guia em Cirurgia Agendada só sai depois que o aviso for cancelado no MV; tente de novo.")
    situacao = {int(r["CD_AVISO_CIRURGIA"]): r["TP_SITUACAO"] for r in linhas}
    ativos = sorted(n for n in avisos if situacao.get(n) != "C")
    if not ativos:
        return None
    lista = ", ".join(f"nº {n}" for n in ativos)
    return (f"A guia está em {nome} e o aviso de cirurgia {lista} não está cancelado no MV. "
            f"Ela só sai daqui depois que o aviso for cancelado (pelo mapa cirúrgico ou no MV); "
            f"para mudar data ou sala, transfira o aviso.")
