"""Agenda de exames no MV (AGENDA_CENTRAL) — leitura de horários livres e
agendamento pela API oficial do portal (PKG_AGENDAMENTO_WEB).

Como o MV agenda exame (descoberto no banco real):
  - O exame do SGC (`solicitacoes_exames.CodigoExame`) é o CD_EXA_RX (IMAGEM) ou
    CD_EXA_LAB (LABORATORIO) do MV.
  - Cada exame vira um ITEM_AGENDAMENTO (CD_ITEM_AGENDAMENTO, TP_ITEM 'I'/'L').
  - O exame é feito numa agenda por SETOR + RECURSO (AGENDA_CENTRAL, TP_AGENDA='I'),
    não por médico (só alguns vão a prestador). Cada AGENDA_CENTRAL é um TURNO
    de um dia (manhã 08:00-12:00, tarde 13:00-17:00): as vagas são linhas em
    IT_AGENDA_CENTRAL; as vazias (sem CD_PACIENTE) são as LIVRES.
  - AGENDA_CENTRAL.TP_HORARIO diz COMO o turno funciona:
        'M'  hora marcada   — cada vaga é um horário de verdade;
        'C'  por chegada    — o turno tem QT_ATENDIMENTO vagas e quem chega
                              primeiro é atendido primeiro.
    Nas agendas 'C' o MV ainda preenche HR_AGENDA, dividindo o turno em partes
    iguais (08:00, 08:08, 08:16…), mas isso é só a ordem interna das vagas —
    NÃO é hora marcada. Mostrar esse valor ao paciente como se fosse horário é
    prometer uma hora que ninguém vai cumprir; o que vale é o turno e a
    posição na fila.
    Hoje TODAS as agendas de exame da oftalmologia são 'C'.
  - Agendar = PRC_CONCLUI_AGENDAMENTO_WEB (paciente, item, tipo, agenda, slot).

Leitura é SOMENTE LEITURA. A gravação (`agendar`) está atrás de
SGC_AGENDA_EXAME_MV=1 — desligada, valida tudo e não grava.
"""
import os
from datetime import date


def gravacao_habilitada() -> bool:
    """Gravação liberada? Em modo treinamento sempre — a base é de teste,
    e é justamente gravar que se quer exercitar (ver app/utils/mv_modo.py)."""
    from app.utils import mv_modo
    return mv_modo.escrita_liberada("SGC_AGENDA_EXAME_MV")


def _fetch(sql, params):
    try:
        from conexao_mv import fetch_all
        return fetch_all(sql, params)
    except Exception as e:
        print(f"[MV_AGENDA_EXAME] {str(e).splitlines()[0]}")
        return []


# Coluna do código do exame no ITEM_AGENDAMENTO conforme o tipo do SGC.
_COL_EXAME = {"IMAGEM": "CD_EXA_RX", "LABORATORIO": "CD_EXA_LAB"}


def _agenda_vinculada(tipo_exame, codigo_exame):
    """(setor, recurso) vinculados ao exame no catálogo do SGC, ou None."""
    try:
        from app.utils.database import get_mysql_connection
        conn = get_mysql_connection(); cur = conn.cursor(dictionary=True)
        try:
            cur.execute("""SELECT AgendaSetor, AgendaRecurso FROM exames_catalogo
                            WHERE TipoExame=%s AND CodigoExame=%s
                              AND AgendaSetor IS NOT NULL AND AgendaRecurso IS NOT NULL
                            LIMIT 1""", ((tipo_exame or "").upper(), str(codigo_exame)))
            r = cur.fetchone()
        finally:
            cur.close(); conn.close()
        return (r["AgendaSetor"], r["AgendaRecurso"]) if r else None
    except Exception:
        return None


def mapear_exame(tipo_exame, codigo_exame):
    """Do exame do SGC para o item de agendamento do MV + onde é feito.

    Devolve {cd_item_agendamento, tp_item, ds_item, locais:[{setor,recurso,prestador}]}
    ou None se o exame não tiver item de agendamento no MV.

    Se houver uma agenda VINCULADA ao exame no catálogo (AgendaSetor/Recurso), só
    ela é oferecida. Senão, os locais saem das agendas em que o item já foi
    marcado (histórico)."""
    col = _COL_EXAME.get((tipo_exame or "").upper())
    if not col or not codigo_exame:
        return None
    try:
        cod = int(str(codigo_exame).strip())
    except (TypeError, ValueError):
        return None

    it = _fetch(f"""
        SELECT CD_ITEM_AGENDAMENTO, DS_ITEM_AGENDAMENTO, TP_ITEM
          FROM DBAMV.ITEM_AGENDAMENTO
         WHERE {col} = :cod AND SN_ATIVO = 'S' AND ROWNUM <= 1
    """, {"cod": cod})
    if not it:
        return None
    item = it[0]
    cdi = item["CD_ITEM_AGENDAMENTO"]

    vinculo = _agenda_vinculada(tipo_exame, codigo_exame)
    if vinculo:
        # Agenda vinculada: só esse setor/recurso (o prestador não fixa aqui).
        locais = [{"CD_SETOR": vinculo[0], "CD_RECURSO_CENTRAL": vinculo[1], "CD_PRESTADOR": None}]
    else:
        # Onde esse item é feito, pelas agendas em que já foi marcado.
        locais = _fetch("""
            SELECT DISTINCT ac.CD_SETOR, ac.CD_RECURSO_CENTRAL, ac.CD_PRESTADOR
              FROM DBAMV.IT_AGENDA_CENTRAL it
              JOIN DBAMV.AGENDA_CENTRAL ac ON ac.CD_AGENDA_CENTRAL = it.CD_AGENDA_CENTRAL
             WHERE it.CD_ITEM_AGENDAMENTO = :i AND ac.TP_AGENDA = 'I'
        """, {"i": cdi})

    nomes = _nomes_locais([(r["CD_SETOR"], r["CD_RECURSO_CENTRAL"]) for r in locais])
    return {
        "cd_item_agendamento": cdi,
        "tp_item": item["TP_ITEM"],
        "ds_item": (item["DS_ITEM_AGENDAMENTO"] or "").strip(),
        "vinculada": bool(vinculo),
        "locais": [{"setor": r["CD_SETOR"], "recurso": r["CD_RECURSO_CENTRAL"],
                    "prestador": r["CD_PRESTADOR"],
                    "agenda_nome": nomes.get((r["CD_SETOR"], r["CD_RECURSO_CENTRAL"]), "")}
                   for r in locais],
    }


def listar_agendas_exame():
    """Agendas de exame do MV (setor/recurso ativos, TP='I'), para o vínculo no
    catálogo. Cada uma: {setor, recurso, nome}."""
    linhas = _fetch("""
        SELECT ac.CD_SETOR, ac.CD_RECURSO_CENTRAL, COUNT(*) N
          FROM DBAMV.AGENDA_CENTRAL ac
         WHERE ac.TP_AGENDA = 'I' AND ac.SN_ATIVO = 'S'
           AND ac.DT_AGENDA >= TRUNC(SYSDATE) - 60
         GROUP BY ac.CD_SETOR, ac.CD_RECURSO_CENTRAL
         ORDER BY COUNT(*) DESC
    """, {})
    pares = [(r["CD_SETOR"], r["CD_RECURSO_CENTRAL"]) for r in linhas
             if r["CD_SETOR"] is not None and r["CD_RECURSO_CENTRAL"] is not None]
    nomes = _nomes_locais(pares)
    return [{"setor": s, "recurso": r, "nome": nomes.get((s, r), f"setor {s} / recurso {r}")}
            for s, r in pares]


def _nomes_locais(pares):
    """{(setor, recurso): 'SETOR · RECURSO'} para os pares informados."""
    pares = [(s, r) for s, r in pares if s is not None and r is not None]
    if not pares:
        return {}
    setores = sorted({s for s, _ in pares})
    recursos = sorted({r for _, r in pares})
    ins_s = ",".join(str(int(s)) for s in setores)
    ins_r = ",".join(str(int(r)) for r in recursos)
    ns = {row["CD_SETOR"]: (row["NM_SETOR"] or "").strip()
          for row in _fetch(f"SELECT CD_SETOR, NM_SETOR FROM DBAMV.SETOR WHERE CD_SETOR IN ({ins_s})", {})}
    nr = {row["CD_RECURSO_CENTRAL"]: (row["DS_RECURSO_CENTRAL"] or "").strip()
          for row in _fetch(f"SELECT CD_RECURSO_CENTRAL, DS_RECURSO_CENTRAL FROM DBAMV.RECURSO_CENTRAL WHERE CD_RECURSO_CENTRAL IN ({ins_r})", {})}
    out = {}
    for s, r in pares:
        partes = [p for p in (ns.get(s), nr.get(r)) if p]
        out[(s, r)] = " · ".join(partes) if partes else f"setor {s} / recurso {r}"
    return out


def _turno(hr_inicio):
    """Rótulo do turno a partir da hora em que ele abre.

    O MV não guarda "manhã"/"tarde": guarda HR_INICIO. O rótulo é o que a
    recepção usa para falar com o paciente, e é o que vai na tela.
    """
    try:
        hora = int((hr_inicio or "").split(":")[0])
    except (ValueError, IndexError):
        return ""
    if hora < 12:
        return "Manhã"
    if hora < 18:
        return "Tarde"
    return "Noite"


# Quantas vagas de cada turno a tela precisa receber. Ela nunca usa todas: o
# agendamento pega as primeiras livres, uma por exame, e a CAPACIDADE do turno
# vem de LIVRES_REAIS, contada no banco. Mandar 80 vagas por turno para 6 exames
# era 1 MB de JSON para usar 6 delas -- e era o que estourava o teto de linhas
# que escondia metade dos dias. 40 cobre pedido grande com folga.
VAGAS_POR_BLOCO = 40


def agendas_livres(tipo_exame, codigo_exame, dias=45, max_datas=45):
    """Horários livres do exame, agrupados por AGENDA (local) → data → horário.

    Devolve {"item": <mapa>, "agendas": [{setor, recurso, prestador, agenda_nome,
    datas: [{data, data_fmt, agenda_central, horarios: [{slot_id, hora}]}]}]}.
    Assim a tela deixa escolher a agenda (setor/recurso), depois a data e a hora.
    Horário livre = linha de IT_AGENDA_CENTRAL sem paciente numa AGENDA_CENTRAL
    futura ativa do setor/recurso que faz o exame."""
    mapa = mapear_exame(tipo_exame, codigo_exame)
    if not mapa or not mapa["locais"]:
        return {"item": mapa, "agendas": []}

    pares = [(l["setor"], l["recurso"]) for l in mapa["locais"]
             if l["setor"] is not None and l["recurso"] is not None]
    if not pares:
        return {"item": mapa, "agendas": []}

    cond = " OR ".join(f"(ac.CD_SETOR = :s{i} AND ac.CD_RECURSO_CENTRAL = :r{i})"
                       for i in range(len(pares)))
    binds = {"dias": dias, "por_bloco": VAGAS_POR_BLOCO}
    for i, (s, r) in enumerate(pares):
        binds[f"s{i}"] = s
        binds[f"r{i}"] = r

    # A ordem da vaga é calculada sobre TODAS as vagas do turno (ROW_NUMBER na
    # subconsulta interna) e só depois as ocupadas são descartadas. Contada
    # apenas sobre as livres, a "posição 3" mudaria de significado a cada
    # agendamento de outra pessoa.
    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT t.*,
                   -- Quantas vagas livres o turno TEM, contadas no banco. Antes
                   -- a contagem era o tamanho da lista devolvida, e a lista era
                   -- cortada pelo teto de linhas: a tela dizia 41 livres num
                   -- turno com 80, e os dias além do corte simplesmente não
                   -- existiam para ela -- metade da agenda escondida.
                   COUNT(*) OVER (PARTITION BY t.CD_AGENDA_CENTRAL)     AS LIVRES_REAIS,
                   -- Posição entre as LIVRES, para cortar por turno em vez de
                   -- cortar a consulta inteira.
                   ROW_NUMBER() OVER (PARTITION BY t.CD_AGENDA_CENTRAL
                                      ORDER BY t.HR, t.CD_IT_AGENDA_CENTRAL) AS SEQ_LIVRE
              FROM (
                SELECT ac.CD_AGENDA_CENTRAL, ac.DT_AGENDA, ac.CD_SETOR, ac.CD_RECURSO_CENTRAL,
                       ac.CD_PRESTADOR, ac.TP_HORARIO, ac.QT_ATENDIMENTO,
                       TO_CHAR(ac.HR_INICIO, 'HH24:MI') HR_INICIO,
                       TO_CHAR(ac.HR_FIM, 'HH24:MI') HR_FIM,
                       it.CD_IT_AGENDA_CENTRAL, TO_CHAR(it.HR_AGENDA, 'HH24:MI') HR,
                       it.CD_PACIENTE,
                       -- Vaga livre pela MESMA regra do MV. A procedure de
                       -- agendamento recusa com "Horário ocupado" quando
                       -- cd_paciente||nm_paciente||cd_grupo_agenda não é nulo.
                       -- Olhando só o paciente, o SGA oferecia vaga que o MV
                       -- nunca aceitaria, e a pessoa tentava sem entender.
                       it.CD_PACIENTE || it.NM_PACIENTE || it.CD_GRUPO_AGENDA AS OCUPADA,
                       ROW_NUMBER() OVER (PARTITION BY ac.CD_AGENDA_CENTRAL
                                          ORDER BY it.HR_AGENDA, it.CD_IT_AGENDA_CENTRAL) ORDEM
                  FROM DBAMV.AGENDA_CENTRAL ac
                  JOIN DBAMV.IT_AGENDA_CENTRAL it ON it.CD_AGENDA_CENTRAL = ac.CD_AGENDA_CENTRAL
                 WHERE ac.TP_AGENDA = 'I' AND ac.SN_ATIVO = 'S'
                   AND ac.DT_AGENDA >= TRUNC(SYSDATE)
                   AND ac.DT_AGENDA < TRUNC(SYSDATE) + :dias
                   AND ({cond})
                   AND NVL(it.SN_BLOQUEADO, 'N') <> 'S'
            ) t
            WHERE t.OCUPADA IS NULL
        )
        WHERE SEQ_LIVRE <= :por_bloco
        ORDER BY CD_SETOR, CD_RECURSO_CENTRAL, DT_AGENDA, ORDEM
    """, binds)

    nomes = _nomes_locais(pares)
    # agenda (setor/recurso) -> data -> horários
    agendas = {}
    ordem_ag = []
    for r in linhas:
        local = (r["CD_SETOR"], r["CD_RECURSO_CENTRAL"])
        if local not in agendas:
            agendas[local] = {"setor": r["CD_SETOR"], "recurso": r["CD_RECURSO_CENTRAL"],
                              "prestador": r["CD_PRESTADOR"],
                              "agenda_nome": nomes.get(local, f"setor {local[0]} / recurso {local[1]}"),
                              "_datas": {}, "_ordem": [], "_dias": set()}
            ordem_ag.append(local)
        d = r["DT_AGENDA"].date() if hasattr(r["DT_AGENDA"], "date") else r["DT_AGENDA"]
        ag = agendas[local]
        chave = (d, r["CD_AGENDA_CENTRAL"])
        if chave not in ag["_datas"]:
            # O limite é de DIAS, não de blocos. Contando blocos, um dia com
            # manhã e tarde valia dois e o limite de 30 virava 15 dias — a tela
            # via 15 de 26 dias disponíveis, e os outros 11 nunca entravam na
            # conta de "que dia serve para todos os exames".
            if (d not in ag["_dias"]) and len(ag["_dias"]) >= max_datas:
                continue
            ag["_dias"].add(d)
            por_ordem = (r.get("TP_HORARIO") or "").upper() == "C"
            ag["_datas"][chave] = {
                "data": d.isoformat(), "data_fmt": d.strftime("%d/%m/%Y"),
                "agenda_central": r["CD_AGENDA_CENTRAL"],
                "tp_horario": r.get("TP_HORARIO"),
                # por_ordem: o turno é por quantidade, não por hora marcada.
                "por_ordem": por_ordem,
                "hr_inicio": r.get("HR_INICIO"), "hr_fim": r.get("HR_FIM"),
                "turno": _turno(r.get("HR_INICIO")),
                "total": int(r.get("QT_ATENDIMENTO") or 0),
                "livres": int(r.get("LIVRES_REAIS") or 0),
                "horarios": [],
            }
            ag["_ordem"].append(chave)
        ag["_datas"][chave]["horarios"].append({
            "slot_id": r["CD_IT_AGENDA_CENTRAL"], "hora": r["HR"],
            "ordem": int(r.get("ORDEM") or 0),
        })

    saida = []
    for local in ordem_ag:
        ag = agendas[local]
        blocos = []
        for k in ag["_ordem"]:
            b = ag["_datas"][k]
            # Do banco, não do tamanho da lista: a lista é cortada em
            # VAGAS_POR_BLOCO e mostrar o corte como capacidade faria a tela
            # recusar turnos que estão abertos.
            if not b.get("livres"):
                b["livres"] = len(b["horarios"])
            if not b["total"]:
                b["total"] = b["livres"]
            blocos.append(b)
        saida.append({"setor": ag["setor"], "recurso": ag["recurso"], "prestador": ag["prestador"],
                      "agenda_nome": ag["agenda_nome"], "datas": blocos})
    return {"item": mapa, "agendas": saida}


# PRETORNO de PRC_CONCLUI_AGENDAMENTO_WEB. Os valores saem do corpo da própria
# procedure no MV: 1 é o único caso em que ela faz commit e o agendamento existe.
RET_OK = 1
# A vaga foi tomada. É o único retorno em que tentar outra vaga faz sentido.
RET_VAGA_OCUPADA = 4
RET_MENSAGEM = {
    2: "O MV não concluiu o agendamento. Tente outro horário.",
    3: "O MV recusou o agendamento nesta vaga (validação de horário, convênio ou paciente).",
    # A VAGA JÁ TEM DONO. Lido no corpo da procedure: o 4 sai quando
    # prc_valida_horario devolve "Atenção: Horário ocupado", e a checagem dela é
    #     cd_paciente || nm_paciente || cd_grupo_agenda  IS NOT NULL
    # na linha do IT_AGENDA_CENTRAL. Não é trava de banco: é vaga ocupada.
    # A mensagem antiga dizia "tente de novo em instantes", e mandava a pessoa
    # repetir uma coisa que nunca ia dar certo — a vaga não volta a vazar.
    4: ("Esta vaga já está ocupada no MV. Recarregue os horários e escolha outra."),
    None: "O MV não respondeu se agendou. Nada foi confirmado.",
}


def agendar(cd_paciente, cd_item_agendamento, tp_item, cd_agenda_central, slot_id,
            cd_prestador_solicitante=None):
    """Agenda o exame no MV pela procedure oficial PRC_CONCLUI_AGENDAMENTO_WEB.

    Se `cd_prestador_solicitante` (o médico que pediu o exame) vier, grava-o no
    slot agendado (IT_AGENDA_CENTRAL.CD_PRESTADOR_SOLICITANTE) — a procedure de
    agendamento não recebe esse campo, então gravamos direto no slot que acabou
    de ser marcado.

    Devolve (ok, mensagem). Gravação real só com SGC_AGENDA_EXAME_MV=1;
    desligada, valida e devolve ok=False com aviso, sem tocar na produção."""
    if not all([cd_paciente, cd_item_agendamento, tp_item, cd_agenda_central, slot_id]):
        return False, "Dados incompletos para agendar."

    # Já agendado neste dia? Então não agenda de novo.
    #
    # Cada item é agendado por si e com commit próprio, então um pedido em que
    # parte dá certo e parte falha fica gravado pela metade. Quem está na tela
    # vê o erro e tenta outra vez — e a tentativa nova reservava MAIS uma vaga
    # para os exames que já tinham entrado. Foi o que aconteceu no ensaio: seis
    # exames, três tentativas, dezessete vagas presas no nome do paciente.
    #
    # O critério é dia + exame (CD_ITEM_AGENDAMENTO), e não o pedido: repetir o
    # mesmo exame noutro dia é legítimo (retorno, controle), duas vezes no mesmo
    # dia é sempre a mesma marcação contada duas vezes.
    ja = _fetch("""
        SELECT it.CD_IT_AGENDA_CENTRAL, TO_CHAR(ac.DT_AGENDA, 'DD/MM/YYYY') DIA
          FROM DBAMV.IT_AGENDA_CENTRAL it
          JOIN DBAMV.AGENDA_CENTRAL ac ON ac.CD_AGENDA_CENTRAL = it.CD_AGENDA_CENTRAL
         WHERE it.CD_PACIENTE = :pac
           AND it.CD_ITEM_AGENDAMENTO = :item
           AND ac.DT_AGENDA = (SELECT DT_AGENDA FROM DBAMV.AGENDA_CENTRAL
                                WHERE CD_AGENDA_CENTRAL = :ag)
           AND it.CD_IT_AGENDA_CENTRAL <> :slot
    """, {"pac": int(cd_paciente), "item": int(cd_item_agendamento),
          "ag": int(cd_agenda_central), "slot": int(slot_id)})
    if ja:
        return True, (f"Este exame já estava agendado para {ja[0]['DIA']} "
                      f"(vaga {int(ja[0]['CD_IT_AGENDA_CENTRAL'])}). "
                      f"Nenhuma vaga nova foi reservada.")

    if not gravacao_habilitada():
        return False, ("Agendamento validado, mas a gravação no MV está desligada "
                       "(SGC_AGENDA_EXAME_MV=0). Nada foi gravado.")

    try:
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return False, f"Sem conexão com o MV: {e}"

    cur = con.cursor()
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])
        import oracledb
        retorno = cur.var(oracledb.NUMBER)
        # PRC_CONCLUI_AGENDAMENTO_WEB(paciente, item, tp_item, agenda_central,
        #   it_agenda_ini, it_agenda_fim, cd_rp, OUT retorno). Slot único: ini=fim.
        cur.callproc("DBAMV.PKG_AGENDAMENTO_WEB.PRC_CONCLUI_AGENDAMENTO_WEB", [
            int(cd_paciente), int(cd_item_agendamento), tp_item,
            int(cd_agenda_central), int(slot_id), int(slot_id), None, retorno,
        ])

        # A procedure não levanta exceção quando recusa: ela DEVOLVE o motivo em
        # PRETORNO e faz rollback por dentro. Enquanto este retorno servia só
        # para compor a mensagem, qualquer recusa virava "Exame agendado no MV"
        # — o pedido era marcado como agendado no SGC e não havia vaga nenhuma
        # reservada no MV. Ninguém descobria até o paciente chegar.
        codigo = retorno.getvalue()
        codigo = int(codigo) if codigo is not None else None
        if codigo != RET_OK:
            con.rollback()
            return False, RET_MENSAGEM.get(codigo, f"O MV recusou o agendamento (retorno {codigo}).")

        # Médico solicitante: grava no slot que acabou de ser marcado (só se estava
        # vazio e é o nosso paciente — evita tocar em qualquer outro registro).
        if cd_prestador_solicitante:
            try:
                cur.execute("""
                    UPDATE DBAMV.IT_AGENDA_CENTRAL
                       SET CD_PRESTADOR_SOLICITANTE = :med
                     WHERE CD_IT_AGENDA_CENTRAL = :slot
                       AND CD_PACIENTE = :pac
                       AND CD_PRESTADOR_SOLICITANTE IS NULL
                """, {"med": int(cd_prestador_solicitante),
                       "slot": int(slot_id), "pac": int(cd_paciente)})
            except Exception as e:
                print(f"[MV_AGENDA_EXAME] agendou, mas não gravou o solicitante: {e}")

        con.commit()

        # Confirmação no banco: o retorno 1 diz que a procedure concluiu, mas
        # quem manda é o que ficou gravado. Sem esta leitura, uma mudança de
        # comportamento do MV voltaria a produzir "agendado" sem vaga.
        cur.execute("""SELECT CD_PACIENTE FROM DBAMV.IT_AGENDA_CENTRAL
                        WHERE CD_IT_AGENDA_CENTRAL = :slot""", {"slot": int(slot_id)})
        linha = cur.fetchone()
        gravado = linha[0] if linha else None
        if gravado is None or int(gravado) != int(cd_paciente):
            return False, ("O MV respondeu que agendou, mas a vaga continua sem este "
                           "paciente. Nada foi confirmado.")
        return True, "Exame agendado no MV."
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        return False, f"Falha ao agendar no MV: {str(e).splitlines()[0]}"
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass


# ==========================================================================
# PEDIDO INTEIRO — tudo ou nada
# ==========================================================================
# Um pedido de exames é uma coisa só para quem está atendendo: o paciente sai
# com todas as vagas ou com nenhuma. Antes cada exame era agendado por si, e um
# pedido em que parte dava certo ficava gravado pela metade; o atendente via o
# erro, tentava outra vez, e a tentativa nova reservava MAIS uma vaga para quem
# já tinha entrado (seis exames, três tentativas, dezessete vagas presas).
#
# Não dá para resolver com uma transação só: PRC_CONCLUI_AGENDAMENTO_WEB chama
# PKG_CENTRAL_MARCACOES.PRC_COMMIT por dentro — um `commit` puro — antes de
# devolver o controle. Quando a segunda vaga falha, a primeira já está gravada
# e nenhum rollback nosso a alcança.
#
# Então o tudo-ou-nada é feito em três tempos:
#
#   1  CONFERIR   PRC_VALIDA_HORARIO em todas as vagas. É a validação do próprio
#                 MV e não escreve nada (conferi o corpo dela). Se qualquer uma
#                 reclamar, o pedido para aqui e nada foi agendado.
#   2  AGENDAR    uma vaga por exame, na ordem.
#   3  DESFAZER   se ainda assim alguma falhar, as que entraram são canceladas
#                 por PRC_EXCLUIR_AGD_WEB. O MV volta ao estado anterior.
#
# O passo 1 é o que faz o 3 ser raro; o 3 é o que faz o resultado ser correto
# quando o 1 não basta — duas pessoas agendando a mesma vaga no mesmo segundo.
MOTIVO_DESFEZ = "SGA: AGENDAMENTO DESFEITO - FALHA EM OUTRO EXAME DO PEDIDO"


def _ja_agendado(cur, cd_paciente, cd_item_agendamento, cd_agenda_central, slot_id):
    """Vaga deste exame para este paciente no mesmo dia, se houver."""
    cur.execute("""
        SELECT it.CD_IT_AGENDA_CENTRAL, TO_CHAR(ac.DT_AGENDA, 'DD/MM/YYYY') DIA
          FROM DBAMV.IT_AGENDA_CENTRAL it
          JOIN DBAMV.AGENDA_CENTRAL ac ON ac.CD_AGENDA_CENTRAL = it.CD_AGENDA_CENTRAL
         WHERE it.CD_PACIENTE = :pac
           AND it.CD_ITEM_AGENDAMENTO = :item
           AND ac.DT_AGENDA = (SELECT DT_AGENDA FROM DBAMV.AGENDA_CENTRAL
                                WHERE CD_AGENDA_CENTRAL = :ag)
           AND it.CD_IT_AGENDA_CENTRAL <> :slot
    """, {"pac": int(cd_paciente), "item": int(cd_item_agendamento),
          "ag": int(cd_agenda_central), "slot": int(slot_id)})
    linha = cur.fetchone()
    return (int(linha[0]), linha[1]) if linha else (None, None)


def _conferir_vaga(cur, cd_paciente, item):
    """A validação do MV para uma vaga. Devolve a reclamação, ou None se serve."""
    import oracledb
    mensagem = cur.var(oracledb.STRING, 4000)
    cur.callproc("DBAMV.PKG_AGENDAMENTO_WEB.PRC_VALIDA_HORARIO", [
        int(cd_paciente), int(item["agenda_central"]), int(item["slot_id"]),
        int(item["slot_id"]), int(item["cd_item_agendamento"]), None, mensagem,
    ])
    texto = (mensagem.getvalue() or "").strip()
    return texto or None


def _desfazer_vaga(cur, slot_id, motivo=None):
    """Cancela uma vaga pela rotina do MV. Devolve (ok, retorno).

    `motivo` vai para LOG_OPERA_AGENDA_CENTRAL.DS_MOTIVO, que é texto livre — é
    o que alguém vai ler no MV para entender por que a vaga sumiu.
    """
    import oracledb
    retorno = cur.var(oracledb.STRING, 10)
    cur.callproc("DBAMV.PKG_AGENDAMENTO_WEB.PRC_EXCLUIR_AGD_WEB", [
        int(slot_id), (motivo or MOTIVO_DESFEZ)[:200], retorno,
    ])
    codigo = (retorno.getvalue() or "").strip().upper()
    # 'S' cancelou, 'N' não deu, 'D' a vaga já passou (não se cancela o passado).
    return codigo == "S", codigo


# Quantas vagas seguintes tentar quando a escolhida é tomada no meio do
# caminho. Cinco cobre a disputa real (duas ou três pessoas agendando no mesmo
# minuto) sem virar uma varredura do turno inteiro se algo estiver errado.
TENTATIVAS_VAGA = 5


def _por_ordem_de_chegada(cur, cd_agenda_central):
    """A agenda é por ordem de chegada? Decide se a vaga pode ser trocada.

    Em agenda 'C' a vaga é só a posição na fila do turno — o que se promete ao
    paciente é o dia e o turno, e trocar 08:00 por 08:08 não muda nada para ele.
    Em 'M' a hora É a promessa, e trocar por conta própria mandaria a pessoa
    para um horário que ninguém combinou com ela.
    """
    cur.execute("""SELECT TP_HORARIO FROM DBAMV.AGENDA_CENTRAL
                    WHERE CD_AGENDA_CENTRAL = :ag""", {"ag": int(cd_agenda_central)})
    linha = cur.fetchone()
    return bool(linha) and (linha[0] or "").upper() == "C"


def _vagas_seguintes(cur, cd_agenda_central, depois_de, excluir, limite):
    """Próximas vagas livres do mesmo turno, na ordem da fila.

    Livre pela regra do MV (cd_paciente||nm_paciente||cd_grupo_agenda nulo), a
    mesma que a procedure usa para recusar — pedir uma vaga que ela considera
    ocupada só trocaria um erro por outro.
    """
    cur.execute("""
        SELECT CD_IT_AGENDA_CENTRAL FROM DBAMV.IT_AGENDA_CENTRAL
         WHERE CD_AGENDA_CENTRAL = :ag
           AND NVL(SN_BLOQUEADO, 'N') <> 'S'
           AND CD_PACIENTE || NM_PACIENTE || CD_GRUPO_AGENDA IS NULL
           AND CD_IT_AGENDA_CENTRAL > :depois
         ORDER BY HR_AGENDA, CD_IT_AGENDA_CENTRAL
    """, {"ag": int(cd_agenda_central), "depois": int(depois_de)})
    fora = []
    for (slot,) in cur.fetchall():
        if int(slot) in excluir:
            continue
        fora.append(int(slot))
        if len(fora) >= limite:
            break
    return fora


def agendar_pedido(cd_paciente, itens, cd_prestador_solicitante=None):
    """Agenda todos os exames do pedido, ou nenhum.

    `itens`: [{solicitacao_exame_id, codigo, nome, cd_item_agendamento, tp_item,
               agenda_central, slot_id}]

    Devolve {"ok", "erro", "resultados": [...], "desfeitos": [...]}, com um
    resultado por item na mesma ordem em que entraram.
    """
    resultados = [{"solicitacao_exame_id": i.get("solicitacao_exame_id"),
                   "codigo": i.get("codigo"), "ok": False, "msg": ""} for i in itens]

    def falhar(erro, i=None, msg=None):
        if i is not None:
            resultados[i]["msg"] = msg or erro
        for r in resultados:
            if not r["ok"] and not r["msg"]:
                r["msg"] = "Não agendado: o pedido inteiro foi recusado."
        return {"ok": False, "erro": erro, "resultados": resultados, "desfeitos": []}

    if not itens:
        return falhar("Nenhum exame para agendar.")
    if not cd_paciente:
        return falhar("Paciente não informado.")

    try:
        from conexao_mv import get_mv_connection
        con = get_mv_connection()
    except Exception as e:
        return falhar(f"Sem conexão com o MV: {e}")

    cur = con.cursor()
    marcadas = []
    try:
        cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [1])

        # ---- 1. conferir tudo antes de gravar qualquer coisa ----------------
        agendar_agora = []
        for n, item in enumerate(itens):
            if not all([item.get("cd_item_agendamento"), item.get("tp_item"),
                        item.get("agenda_central"), item.get("slot_id")]):
                return falhar(f"Dados incompletos para agendar "
                              f"\"{item.get('nome') or item.get('codigo')}\".", n)

            slot, dia = _ja_agendado(cur, cd_paciente, item["cd_item_agendamento"],
                                     item["agenda_central"], item["slot_id"])
            if slot:
                # Já tem vaga hoje: não é falha e não se agenda de novo. É o que
                # impede a segunda tentativa de dobrar o que a primeira marcou.
                resultados[n].update(ok=True, msg=(f"Já estava agendado para {dia} "
                                                   f"(vaga {slot})."))
                continue

            reclamacao = _conferir_vaga(cur, cd_paciente, item)
            if reclamacao:
                return falhar(
                    f"\"{item.get('nome') or item.get('codigo')}\": {reclamacao} "
                    f"Nenhum exame do pedido foi agendado.", n, reclamacao)
            agendar_agora.append(n)

        if not agendar_agora:
            return {"ok": True, "erro": None, "resultados": resultados, "desfeitos": []}

        if not gravacao_habilitada():
            return falhar("Agendamento validado, mas a gravação no MV está desligada "
                          "(SGC_AGENDA_EXAME_MV=0). Nada foi gravado.")

        # ---- 2. agendar ----------------------------------------------------
        # A vaga pode ser tomada ENTRE a conferência e a gravação: duas pessoas
        # agendando no mesmo minuto, ou alguém na tela do MV. Antes isso derrubava
        # o pedido inteiro e a pessoa recomeçava do zero.
        #
        # Em agenda por ordem de chegada a vaga é só a posição na fila, então o
        # sistema pega a seguinte e segue — o paciente continua com o dia e o
        # turno que foram combinados com ele, que é o que lhe foi prometido.
        # Em hora marcada não: ali a hora É a combinação, e trocar sozinho
        # mandaria a pessoa para um horário que ninguém falou com ela.
        import oracledb
        for n in agendar_agora:
            item = itens[n]
            tentativas = [int(item["slot_id"])]
            if _por_ordem_de_chegada(cur, item["agenda_central"]):
                tentativas += _vagas_seguintes(
                    cur, item["agenda_central"], item["slot_id"],
                    set(marcadas) | {int(i["slot_id"]) for i in itens if i.get("slot_id")},
                    TENTATIVAS_VAGA)

            codigo, usada, trocou = None, None, 0
            for tentativa, slot in enumerate(tentativas):
                retorno = cur.var(oracledb.NUMBER)
                cur.callproc("DBAMV.PKG_AGENDAMENTO_WEB.PRC_CONCLUI_AGENDAMENTO_WEB", [
                    int(cd_paciente), int(item["cd_item_agendamento"]), item["tp_item"],
                    int(item["agenda_central"]), int(slot), int(slot),
                    None, retorno,
                ])
                codigo = retorno.getvalue()
                codigo = int(codigo) if codigo is not None else None
                if codigo == RET_OK:
                    usada, trocou = int(slot), tentativa
                    break
                if codigo != RET_VAGA_OCUPADA:
                    break          # recusa por outro motivo: trocar de vaga não resolve

            if codigo != RET_OK or usada is None:
                motivo = RET_MENSAGEM.get(codigo,
                                          f"O MV recusou o agendamento (retorno {codigo}).")
                if codigo == RET_VAGA_OCUPADA and len(tentativas) > 1:
                    motivo = (f"As {len(tentativas)} próximas vagas deste turno foram "
                              f"ocupadas enquanto o pedido era agendado. "
                              f"Recarregue os horários.")
                desfeitos = _desfazer_todas(cur, con, marcadas)
                saida = falhar(f"\"{item.get('nome') or item.get('codigo')}\": {motivo} "
                               f"Nenhum exame do pedido ficou agendado.", n, motivo)
                saida["desfeitos"] = desfeitos
                return saida

            # A vaga usada pode não ser a pedida. Quem grava a referência depois
            # (VagaMV) tem de receber a de verdade, senão o SGA ficaria apontando
            # para uma vaga de outra pessoa e devolveria o exame sozinho.
            item["slot_id"] = usada
            resultados[n]["slot_id"] = usada
            if trocou:
                resultados[n]["trocou_vaga"] = True

            # A vaga existe mesmo? O retorno 1 diz que a procedure concluiu; quem
            # manda é o que ficou gravado.
            cur.execute("""SELECT CD_PACIENTE FROM DBAMV.IT_AGENDA_CENTRAL
                            WHERE CD_IT_AGENDA_CENTRAL = :slot""",
                        {"slot": int(usada)})
            linha = cur.fetchone()
            if not linha or linha[0] is None or int(linha[0]) != int(cd_paciente):
                desfeitos = _desfazer_todas(cur, con, marcadas)
                saida = falhar(
                    f"\"{item.get('nome') or item.get('codigo')}\": o MV respondeu que "
                    f"agendou, mas a vaga continua sem este paciente. Nenhum exame do "
                    f"pedido ficou agendado.", n,
                    "O MV não confirmou a vaga.")
                saida["desfeitos"] = desfeitos
                return saida

            marcadas.append(int(usada))
            resultados[n].update(
                ok=True,
                msg=("A vaga escolhida foi ocupada por outra pessoa; o exame ficou na "
                     "vaga seguinte do mesmo turno." if trocou else "Exame agendado no MV."))

        # ---- médico solicitante nas vagas que entraram ----------------------
        if cd_prestador_solicitante and marcadas:
            try:
                for slot in marcadas:
                    cur.execute("""
                        UPDATE DBAMV.IT_AGENDA_CENTRAL
                           SET CD_PRESTADOR_SOLICITANTE = :med
                         WHERE CD_IT_AGENDA_CENTRAL = :slot
                           AND CD_PACIENTE = :pac
                           AND CD_PRESTADOR_SOLICITANTE IS NULL
                    """, {"med": int(cd_prestador_solicitante), "slot": slot,
                          "pac": int(cd_paciente)})
                con.commit()
            except Exception as e:
                print(f"[MV_AGENDA_EXAME] agendou, mas não gravou o solicitante: {e}")

        return {"ok": True, "erro": None, "resultados": resultados, "desfeitos": []}
    except Exception as e:
        desfeitos = []
        try:
            desfeitos = _desfazer_todas(cur, con, marcadas)
        except Exception as e2:
            print(f"[MV_AGENDA_EXAME] falhou ao desfazer: {e2}")
        saida = falhar(f"Falha ao agendar no MV: {str(e).splitlines()[0]}")
        saida["desfeitos"] = desfeitos
        return saida
    finally:
        try:
            cur.close(); con.close()
        except Exception:
            pass


def _desfazer_todas(cur, con, slots):
    """Cancela as vagas já marcadas nesta tentativa. Devolve o que saiu.

    O que não puder ser cancelado é registrado no log: é vaga ocupada no MV que
    ninguém pediu, e alguém tem de saber para tirar à mão.
    """
    desfeitos = []
    for slot in slots:
        try:
            ok, codigo = _desfazer_vaga(cur, slot)
        except Exception as e:
            ok, codigo = False, str(e).splitlines()[0]
        if ok:
            desfeitos.append(slot)
        else:
            print(f"[MV_AGENDA_EXAME] ATENÇÃO: vaga {slot} ficou agendada e não "
                  f"pôde ser desfeita (retorno {codigo}). Cancelar no MV à mão.")
    try:
        con.commit()
    except Exception as e:
        print(f"[MV_AGENDA_EXAME] falhou ao confirmar o desfazer: {e}")
    return desfeitos


# ==========================================================================
# O QUE O PACIENTE JÁ TEM MARCADO
# ==========================================================================
# Quem agenda exame não vê a agenda do resto do hospital, e é aí que nasce a
# viagem desnecessária: o paciente tem consulta no dia 3, e os exames vão para o
# dia 7 porque ninguém sabia da consulta. Medi: há pacientes com vaga marcada em
# três dias diferentes na mesma janela.
#
# Traz TODO tipo de agenda, não só exame. A consulta ('A') é justamente a que
# mais importa — é a vinda que já está garantida, e encaixar os exames nela
# economiza a viagem inteira. Hoje são 756 vagas de consulta contra 245 de exame
# no futuro, então olhar só para exame deixaria de fora o caso comum.
#
# Vagas gravadas no mesmo instante são UMA marcação, mesmo ocupando horários
# seguidos (é como o MV reserva exame longo — ver scripts/cancelar_vagas_
# duplicadas.py). Contadas separadas, a tela diria "3 agendamentos" onde há um.
SQL_AGENDA_DO_PACIENTE = """
SELECT TO_CHAR(ac.DT_AGENDA, 'YYYY-MM-DD')      AS DATA_ISO,
       TO_CHAR(ac.DT_AGENDA, 'DD/MM/YYYY')      AS DATA_FMT,
       MIN(TO_CHAR(it.HR_AGENDA, 'HH24:MI'))    AS HR,
       TO_CHAR(MIN(ac.HR_INICIO), 'HH24:MI')    AS HR_INICIO,
       ac.TP_AGENDA,
       MIN(ia.DS_ITEM_AGENDAMENTO)              AS DESCRICAO,
       MIN(pr.NM_PRESTADOR)                     AS PRESTADOR,
       COUNT(*)                                 AS VAGAS
  FROM DBAMV.IT_AGENDA_CENTRAL it
  JOIN DBAMV.AGENDA_CENTRAL ac ON ac.CD_AGENDA_CENTRAL = it.CD_AGENDA_CENTRAL
  LEFT JOIN DBAMV.ITEM_AGENDAMENTO ia
         ON ia.CD_ITEM_AGENDAMENTO = it.CD_ITEM_AGENDAMENTO
  LEFT JOIN DBAMV.PRESTADOR pr ON pr.CD_PRESTADOR = ac.CD_PRESTADOR
 WHERE it.CD_PACIENTE = :pac
   AND ac.DT_AGENDA >= TRUNC(SYSDATE)
   AND ac.DT_AGENDA < TRUNC(SYSDATE) + :dias
   AND NVL(it.SN_ATENDIDO, 'N') <> 'S'
 GROUP BY ac.DT_AGENDA, ac.TP_AGENDA, it.CD_ITEM_AGENDAMENTO, it.DT_GRAVACAO
 ORDER BY 1, 3
"""

# Como cada tipo de agenda se chama para quem lê a tela.
_TIPO_AGENDA = {"A": "consulta", "I": "exame", "C": "cirurgia", "P": "procedimento"}


def agendamentos_do_paciente(cd_paciente, dias=45):
    """O que o paciente já tem marcado na janela, por dia.

    Devolve {"<iso>": {"data_fmt", "itens": [{hora, turno, tipo, descricao,
    prestador, vagas}]}} — agrupado por dia porque a pergunta que a tela faz é
    "ele já vem neste dia?", não "quantas vagas ele tem".
    """
    if not cd_paciente:
        return {}
    linhas = _fetch(SQL_AGENDA_DO_PACIENTE,
                    {"pac": int(cd_paciente), "dias": int(dias)})
    por_dia = {}
    for r in linhas:
        iso = r["DATA_ISO"]
        dia = por_dia.setdefault(iso, {"data_fmt": r["DATA_FMT"], "itens": []})
        dia["itens"].append({
            "hora": r["HR"],
            "turno": _turno(r["HR_INICIO"] or r["HR"]),
            "tipo": _TIPO_AGENDA.get((r["TP_AGENDA"] or "").upper(), "agendamento"),
            "descricao": r["DESCRICAO"] or "",
            "prestador": r["PRESTADOR"] or "",
            "vagas": int(r["VAGAS"] or 1),
        })
    return por_dia
