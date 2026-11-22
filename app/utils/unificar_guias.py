"""Unificação de guias lançadas em duplicidade.

O orientador não achava a guia que veio do MV e lançava outra por dentro
(I00012, E00021…). As duas seguiam em paralelo: uma com o trabalho feito
(etapas, anexos, agendamento), a outra com o vínculo ao MV. Unificar junta
tudo numa só — a PRINCIPAL, que é a do MV quando houver — e tira a outra
(a SECUNDÁRIA) do fluxo.

O que acontece com a secundária, peça por peça:

  itens           o mesmo procedimento que a principal já tem é FUNDIDO
                  (completa só o que estiver vazio na principal: olho,
                  observação, indicação, aviso no MV); procedimento que a
                  principal não tem é LEVADO para ela; o que a tela mandar
                  descartar sai. Item que sai entra em
                  solicitacoes_itens_excluidos, para o sincronizador do MV
                  não trazê-lo de volta.
  etapas          o histórico das duas vira um só, em ordem de data. A etapa
                  atual é a da guia escolhida na tela ("etapa de"); se ela não
                  for a última pela data, entra um registro novo com ela.
  anexos          o ARQUIVO é copiado para a pasta da principal (a tela de
                  anexos monta o caminho por paciente + guia) e o registro passa
                  a apontar para a cópia. O original fica no disco.
  o resto         agendamentos, pendências, lembretes, contatos da agenda,
                  orçamentos, número da operadora, vínculo de orientador e
                  autorizador, réguas e auditoria passam para a principal.

Antes de mexer, tudo o que pendura na secundária é fotografado em
`solicitacoes_unificacoes` (Dados, em JSON) — o mesmo cuidado da exclusão de
guias (app/utils/exclusao_guias.py), de onde vem a lista de dependentes.

Nada aqui faz commit: quem chama decide (ver configuracoes.guias_unificar).
"""
import json
import os
import shutil
from datetime import datetime

from app.utils import exclusao_guias as eg

DDL = """
    CREATE TABLE IF NOT EXISTS solicitacoes_unificacoes (
        UnificacaoID   INT AUTO_INCREMENT PRIMARY KEY,
        Principal      VARCHAR(20)  NOT NULL,
        Secundaria     VARCHAR(20)  NOT NULL,
        PacienteNome   VARCHAR(255) NULL,
        Resumo         VARCHAR(1000) NULL,
        Dados          LONGTEXT     NOT NULL,
        UnificadoEm    DATETIME     NOT NULL,
        UnificadoPor   VARCHAR(100) NULL,
        INDEX idx_principal (Principal),
        INDEX idx_secundaria (Secundaria)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

# Guias de fluxo próprio: unificar quebraria a referência delas.
BLOQUEIOS = [
    ("solicitacoes_quimio", "SolicitacaoID", "é uma guia de Quimio ocular"),
    ("aplicacao_ocular", "SolicitacaoID", "tem aplicação de Quimio ocular"),
]

# Dependentes que só trocam de dono (UPDATE coluna = principal).
MOVER = [
    ("pendenciaautorizacao", "PendenciaSolicitacaoID"),
    ("pendencias_autorizacao", "SolicitacaoID"),
    ("agendamentos", "SolicitacaoID"),
    ("agenda_contatos", "SolicitacaoID"),
    ("lembretes_autorizacao", "SolicitacaoID"),
    ("regua_disparos", "SolicitacaoID"),
    ("orcamentos_gerados", "SolicitacaoID"),
    ("solicitacao_requisicao", "SolicitacaoID"),
    ("solicitacao_requisicao_produto", "SolicitacaoID"),
    ("auditoria", "SolicitacaoID"),
]

# Campos da guia que a secundária completa quando estão vazios na principal.
CAMPOS_GUIA = ("PacienteTelefone", "MedicoCod", "MedicoNome", "ConvenioCod", "ConvenioNome",
               "EmpresaCod", "EmpresaNome")
# Campos do item que a secundária completa no item equivalente da principal.
CAMPOS_ITEM = ("Lateralidade", "ObservacaoSolicitacao", "IndicacaoClinica", "CirurgiaISN",
               "Atendimento", "CIR_HoraIni", "CIR_HoraFim")

STATUS_INICIAL = 1

_PRONTA = False


def garantir(cur):
    """Cria as tabelas uma vez por processo (DDL faz commit implícito)."""
    global _PRONTA
    if _PRONTA:
        return
    eg.garantir(cur)
    cur.execute(DDL)
    _PRONTA = True


def _d(cur, r):
    return eg._d(cur, r)


def _vazio(v):
    return v is None or (isinstance(v, str) and not v.strip())


def _pac(v):
    """Código do paciente sem os zeros à esquerda: o MV grava '026129', o
    lançamento interno '26129'."""
    return (str(v or "").strip().lstrip("0")) or "0"


def _etapa(cur, solicitacao_id):
    cur.execute("""SELECT h.StatusHistoricoID, h.StatusID, s.StatusNome, h.DataRegistro
                     FROM autorizacaostatushistorico h
                     LEFT JOIN statusautorizacao s ON s.StatusID = h.StatusID
                    WHERE h.SolicitacaoID = %s
                    ORDER BY h.Posicao DESC, h.StatusHistoricoID DESC LIMIT 1""",
                (solicitacao_id,))
    r = cur.fetchone()
    return _d(cur, r) if r else {}


def _contar(cur, sql, arg):
    cur.execute(sql, (arg,))
    return eg._coluna(cur)[0]


def bloqueio(cur, solicitacao_id):
    for tabela, coluna, motivo in BLOQUEIOS:
        if not eg._tabela_existe(cur, tabela):
            continue
        cur.execute(f"SELECT 1 FROM `{tabela}` WHERE `{coluna}` = %s LIMIT 1", (solicitacao_id,))
        if cur.fetchall():
            return f"A guia {solicitacao_id} {motivo}."
    return None


# ------------------------------------------------------------------ consulta

def resumo(cur, solicitacao_id):
    """Itens, etapa e o que pendura na guia — o que a tela compara lado a lado."""
    solicitacao_id = (solicitacao_id or "").strip().upper()
    if not solicitacao_id:
        return None
    cur.execute("""SELECT * FROM solicitacoes WHERE SolicitacaoID = %s
                    ORDER BY SolicitacaoProcedID""", (solicitacao_id,))
    itens = [_d(cur, r) for r in cur.fetchall()]
    if not itens:
        return None
    etapa = _etapa(cur, solicitacao_id)
    contagem = {
        "etapas": _contar(cur, "SELECT COUNT(*) FROM autorizacaostatushistorico WHERE SolicitacaoID = %s",
                          solicitacao_id),
        "anexos": _contar(cur, "SELECT COUNT(*) FROM anexossolicitacao WHERE AnexoSolicitacaoID LIKE %s",
                          solicitacao_id + "-%"),
        "agendamentos": _contar(cur, "SELECT COUNT(*) FROM agendamentos WHERE SolicitacaoID = %s",
                                solicitacao_id),
        "comentários": _contar(cur, """SELECT COUNT(*) FROM statuscomentario c
                                          JOIN autorizacaostatushistorico h
                                            ON h.StatusHistoricoID = c.StatusHistoricoID
                                         WHERE h.SolicitacaoID = %s""", solicitacao_id),
    }
    cur.execute("""SELECT v.Tipo, COALESCE(o.OrientadorNome, a.AutorizadorNome) AS Nome
                     FROM solicitacao_vinculos v
                     LEFT JOIN orientadores o ON o.OrientadorID = v.OrientadorID
                     LEFT JOIN autorizadores a ON a.AutorizadorID = v.AutorizadorID
                    WHERE v.SolicitacaoID = %s AND v.Ativo = 1""", (solicitacao_id,))
    vinculos = [_d(cur, r) for r in cur.fetchall()]
    return {
        "id": solicitacao_id,
        "itens": itens,
        "origem": itens[0].get("Origem") or "",
        "paciente_id": itens[0].get("PacienteID") or "",
        "paciente_nome": itens[0].get("PacienteNome") or "",
        "data": itens[0].get("DataSolicitacao"),
        "etapa": etapa.get("StatusNome") or "",
        "etapa_id": etapa.get("StatusID"),
        "contagem": contagem,
        "vinculos": vinculos,
        "bloqueio": bloqueio(cur, solicitacao_id),
        "unificada_em": incorporada_em(cur, solicitacao_id),
    }


def incorporada_em(cur, solicitacao_id):
    """Se a guia já foi incorporada a outra, a principal; senão None."""
    garantir(cur)
    cur.execute("""SELECT Principal FROM solicitacoes_unificacoes
                    WHERE Secundaria = %s ORDER BY UnificacaoID DESC LIMIT 1""", (solicitacao_id,))
    r = cur.fetchone()
    return _d(cur, r)["Principal"] if r else None


def sugerir_papeis(a, b):
    """(principal, secundaria) sugeridos: a do MV fica; sem MV, a mais antiga."""
    a_mv, b_mv = a["origem"] == "MV", b["origem"] == "MV"
    if a_mv != b_mv:
        return (a, b) if a_mv else (b, a)
    return (a, b) if (a["data"] or datetime.max) <= (b["data"] or datetime.max) else (b, a)


def sugerir_etapa(principal, secundaria):
    """De qual guia a etapa atual deve ficar: a que andou mais no fluxo.

    A que ainda está na etapa inicial não andou; entre as duas que andaram,
    vale a que tem mais registros de etapa. Empate fica com a principal.
    """
    def andou(g):
        return (g["etapa_id"] not in (None, STATUS_INICIAL), g["contagem"]["etapas"])
    return secundaria["id"] if andou(secundaria) > andou(principal) else principal["id"]


def _guias_vivas_sql(finais):
    marcas = ", ".join(str(int(x)) for x in finais)
    return f"""
        SELECT s.SolicitacaoID, MIN(s.Origem) AS Origem, MIN(s.PacienteID) AS PacienteID,
               MIN(s.PacienteNome) AS PacienteNome, MIN(s.DataSolicitacao) AS DataSolicitacao,
               GROUP_CONCAT(DISTINCT s.ProcedimentoNome ORDER BY s.ProcedimentoNome
                            SEPARATOR ' + ') AS Procedimentos,
               GROUP_CONCAT(DISTINCT s.ProcedimentoID) AS ProcedimentoIDs,
               GROUP_CONCAT(DISTINCT NULLIF(TRIM(s.Lateralidade), '')) AS Lados,
               COALESCE((SELECT h.StatusID FROM autorizacaostatushistorico h
                          WHERE h.SolicitacaoID = s.SolicitacaoID
                          ORDER BY h.Posicao DESC, h.StatusHistoricoID DESC LIMIT 1), 1) AS StatusID
          FROM solicitacoes s
         WHERE {{filtro}}
         GROUP BY s.SolicitacaoID
        HAVING StatusID NOT IN ({marcas})
    """


def _com_etapa(cur, linhas):
    if not linhas:
        return linhas
    ids = sorted({r["StatusID"] for r in linhas})
    marcas = ", ".join(["%s"] * len(ids))
    cur.execute(f"SELECT StatusID, StatusNome FROM statusautorizacao WHERE StatusID IN ({marcas})", ids)
    nomes = {(_d(cur, r))["StatusID"]: _d(cur, r)["StatusNome"] for r in cur.fetchall()}
    for r in linhas:
        r["Etapa"] = nomes.get(r["StatusID"], "")
    return linhas


def guias_vivas_do_paciente(cur, paciente_id, finais):
    """Guias ainda em andamento do paciente (sem as de Quimio)."""
    sql = _guias_vivas_sql(finais).replace(
        "{filtro}", "TRIM(LEADING '0' FROM s.PacienteID) = %s AND s.Origem <> 'QUIMIO'")
    cur.execute(sql + " ORDER BY DataSolicitacao DESC", (_pac(paciente_id),))
    linhas = [_d(cur, r) for r in cur.fetchall()]
    _com_etapa(cur, linhas)
    return [{"id": r["SolicitacaoID"], "origem": r["Origem"] or "",
             "data": r["DataSolicitacao"].strftime("%d/%m/%Y") if r["DataSolicitacao"] else "",
             "procedimentos": r["Procedimentos"] or "", "etapa": r["Etapa"]} for r in linhas]


def _par_desmembrado(a, b):
    """I00012 e I00012B são o mesmo pedido partido de propósito (um card por
    olho), não duplicidade."""
    return a.startswith(b) or b.startswith(a)


def candidatos(cur, finais, limite=60):
    """Pacientes com uma guia viva do MV e outra lançada por dentro.

    Só o par MV × interna/externa: duas guias do MV para o mesmo paciente são,
    quase sempre, uma por olho (o MV abre uma solicitação para cada), e duas
    internas seguidas idem. Esses pares continuam unificáveis pela comparação
    manual, mas não entram na lista para não afogar os casos de verdade.
    """
    sql = _guias_vivas_sql(finais).replace(
        "{filtro}", "s.Origem <> 'QUIMIO' AND s.PacienteID IS NOT NULL AND s.PacienteID <> ''")
    cur.execute(sql)
    linhas = [_d(cur, r) for r in cur.fetchall()]
    _com_etapa(cur, linhas)
    por_paciente = {}
    for r in linhas:
        por_paciente.setdefault(_pac(r["PacienteID"]), []).append(r)

    grupos = []
    for pac, guias in por_paciente.items():
        if len(guias) < 2:
            continue
        guias.sort(key=lambda g: g["DataSolicitacao"] or datetime.min)
        pares = []
        for i, g1 in enumerate(guias):
            for g2 in guias[i + 1:]:
                a, b = g1, g2
                if _par_desmembrado(a["SolicitacaoID"], b["SolicitacaoID"]):
                    continue
                if (a["Origem"] == "MV") == (b["Origem"] == "MV"):
                    continue
                if b["Origem"] == "MV":
                    a, b = b, a
                # Olhos informados nas duas e nenhum em comum: é o outro olho,
                # não a mesma cirurgia lançada duas vezes.
                lados_a = set(filter(None, (a["Lados"] or "").split(",")))
                lados_b = set(filter(None, (b["Lados"] or "").split(",")))
                if lados_a and lados_b and not (lados_a & lados_b):
                    continue
                procs_a = set((a["ProcedimentoIDs"] or "").split(","))
                procs_b = set((b["ProcedimentoIDs"] or "").split(","))
                pares.append({"a": a["SolicitacaoID"], "b": b["SolicitacaoID"],
                              "mesmo_proc": bool(procs_a & procs_b)})
        if not pares:
            continue
        grupos.append({
            "paciente_id": guias[0]["PacienteID"], "paciente_nome": guias[0]["PacienteNome"],
            "guias": guias, "pares": pares,
            "mesmo_proc": any(p["mesmo_proc"] for p in pares),
        })
    grupos.sort(key=lambda g: (not g["mesmo_proc"], g["paciente_nome"] or ""))
    return grupos[:limite]


def recentes(cur, limite=30):
    garantir(cur)
    cur.execute("""SELECT UnificacaoID, Principal, Secundaria, PacienteNome, Resumo,
                          UnificadoEm, UnificadoPor
                     FROM solicitacoes_unificacoes ORDER BY UnificacaoID DESC LIMIT %s""", (limite,))
    return [_d(cur, r) for r in cur.fetchall()]


def _lado_compativel(a, b):
    return (_vazio(a.get("Lateralidade")) or _vazio(b.get("Lateralidade"))
            or a["Lateralidade"] == b["Lateralidade"])


def plano_itens(principal, secundaria):
    """O que a tela sugere para cada item da secundária.

    'fundir' num item da principal quando é o mesmo procedimento (no mesmo
    olho, ou sem olho informado). Quando cada guia tem um item só, funde mesmo
    com o código diferente: o lançamento interno costuma usar outro código do
    MESMO procedimento (o MV pede "FACECTOMIA COM LENTE…", a equipe lança
    "FACECTOMIA C IMPLANTE…"), e levar viraria dois procedimentos na guia.
    Fora isso, 'levar' como item novo. A tela deixa trocar item a item.
    """
    plano = []
    usados = set()
    for i in secundaria["itens"]:
        alvo = next((p for p in principal["itens"]
                     if str(p["ProcedimentoID"]) == str(i["ProcedimentoID"])
                     and _lado_compativel(p, i) and p["SolicitacaoProcedID"] not in usados), None)
        if not alvo and len(principal["itens"]) == 1 and len(secundaria["itens"]) == 1 \
                and _lado_compativel(principal["itens"][0], i):
            alvo = principal["itens"][0]
        if alvo:
            usados.add(alvo["SolicitacaoProcedID"])
        plano.append({"item": i, "acao": "fundir" if alvo else "levar",
                      "alvo": alvo["SolicitacaoProcedID"] if alvo else None,
                      "mesmo_codigo": bool(alvo) and str(alvo["ProcedimentoID"]) == str(i["ProcedimentoID"])})
    return plano


def ler_acoes(form_get, secundaria, principal):
    """Converte o que veio da tela ('fundir:<item>', 'levar', 'descartar') no
    dicionário {item da secundária: (acao, alvo)}. Item sem escolha = plano."""
    validos = {i["SolicitacaoProcedID"] for i in principal["itens"]}
    acoes = {}
    for passo in plano_itens(principal, secundaria):
        pid = passo["item"]["SolicitacaoProcedID"]
        valor = (form_get(f"acao_{pid}") or "").strip()
        if valor == "levar" or valor == "descartar":
            acoes[pid] = (valor, None)
        elif valor.startswith("fundir:") and valor[7:] in validos:
            acoes[pid] = ("fundir", valor[7:])
        else:
            acoes[pid] = (passo["acao"], passo["alvo"])
    return acoes


# ------------------------------------------------------------------ anexos

def _copiar_anexos(cur, principal, secundaria, pac_principal, copiados):
    """Copia os arquivos da secundária para a pasta da principal e repõe os
    registros apontando para a cópia. `copiados` recebe os arquivos novos, para
    quem chama apagar se a transação não for adiante."""
    from app.routes.anexos import (build_unc_dest, caminho_local, ensure_unique_path,
                                   makedirs_safe, resolve_storage_path)
    cur.execute("SELECT * FROM anexossolicitacao WHERE AnexoSolicitacaoID LIKE %s",
                (secundaria + "-%",))
    anexos = [_d(cur, r) for r in cur.fetchall()]
    if not anexos:
        return 0, 0
    pasta = build_unc_dest(pac_principal, principal)
    makedirs_safe(pasta)
    faltando = 0
    for a in anexos:
        antigo_id = a["AnexoSolicitacaoID"]
        novo_id = principal + antigo_id[len(secundaria):]
        cur.execute("SELECT 1 FROM anexossolicitacao WHERE AnexoSolicitacaoID = %s", (novo_id,))
        if cur.fetchall():
            novo_id = f"{novo_id}-u"
        novo_caminho = a["CaminhoAnexo"]
        origem = resolve_storage_path(a["CaminhoAnexo"])
        if os.path.exists(caminho_local(origem)):
            destino = ensure_unique_path(pasta / origem.name)
            shutil.copy2(caminho_local(origem), caminho_local(destino))
            copiados.append(caminho_local(destino))
            novo_caminho = str(destino)
        else:
            # Arquivo já sumido do disco: o registro vem assim mesmo, e a tela
            # de anexos o mostra como indisponível — melhor que sumir calado.
            faltando += 1
        cur.execute("""UPDATE anexossolicitacao SET AnexoSolicitacaoID = %s, CaminhoAnexo = %s
                        WHERE AnexoSolicitacaoID = %s""", (novo_id, novo_caminho, antigo_id))
        # O autor do anexo é achado pela auditoria, casando o caminho: sem
        # este registro a cópia apareceria sem autor.
        cur.execute("""SELECT MIN(UsuarioID) FROM auditoria
                        WHERE Modulo = 'Anexo' AND Acao = 'INSERT' AND UsuarioID IS NOT NULL
                          AND JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.CaminhoAnexo')) = %s""",
                    (a["CaminhoAnexo"],))
        autor = eg._coluna(cur)[0]
        if novo_caminho != a["CaminhoAnexo"]:
            cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao,
                                                  CamposAlterados, Origem)
                           VALUES (%s, %s, 'Anexo', 'INSERT', %s, %s, 'SGC')""",
                        (principal, autor,
                         f"Anexo trazido da guia {secundaria} na unificação: {a['AnexoNome']}",
                         json.dumps({"CaminhoAnexo": novo_caminho, "CaminhoOriginal": a["CaminhoAnexo"]},
                                    ensure_ascii=False)))
    return len(anexos), faltando


# ------------------------------------------------------------------ unificação

def _foto(cur, secundaria):
    """Tudo o que pendura na secundária, antes de mexer (mesma lista da exclusão)."""
    cur.execute("SELECT StatusHistoricoID FROM autorizacaostatushistorico WHERE SolicitacaoID = %s",
                (secundaria,))
    hist = eg._coluna(cur)
    cur.execute("SELECT PendenciaID FROM pendenciaautorizacao WHERE PendenciaSolicitacaoID = %s",
                (secundaria,))
    pend = eg._coluna(cur)
    cur.execute("SELECT AutorizacaoID FROM autorizacao WHERE SolicitacaoID = %s", (secundaria,))
    aut = eg._coluna(cur)
    chaves = {"sid": [secundaria], "hist": hist, "aut": aut, "pend": pend,
              "anexo": [secundaria + "-%"]}
    foto = {}
    for tabela, coluna, como in eg.DEPENDENTES:
        if eg._tabela_existe(cur, tabela):
            foto[tabela] = eg._linhas(cur, tabela, coluna, chaves[como], like=(como == "anexo"))
    return foto, aut


def _renumerar(cur, solicitacao_id):
    """Posição em ordem de data e a duração de cada etapa recalculada."""
    cur.execute("SET @pos := 0")
    cur.execute("""UPDATE autorizacaostatushistorico SET Posicao = (@pos := @pos + 1)
                    WHERE SolicitacaoID = %s ORDER BY DataRegistro, StatusHistoricoID""",
                (solicitacao_id,))
    cur.execute("""UPDATE autorizacaostatushistorico h
                     JOIN autorizacaostatushistorico ant
                       ON ant.SolicitacaoID = h.SolicitacaoID AND ant.Posicao = h.Posicao - 1
                      SET h.DuracaoAnteriorSegundos = TIMESTAMPDIFF(SECOND, ant.DataRegistro, h.DataRegistro)
                    WHERE h.SolicitacaoID = %s""", (solicitacao_id,))
    cur.execute("""UPDATE autorizacaostatushistorico SET DuracaoAnteriorSegundos = NULL
                    WHERE SolicitacaoID = %s AND Posicao = 1""", (solicitacao_id,))


def _vinculos(cur, principal, secundaria, etapa_de):
    """Orientador/autorizador: sem conflito, o da secundária passa; com os dois
    ativos, fica o da guia de onde vem a etapa (é quem estava trabalhando)."""
    cur.execute("SELECT * FROM solicitacao_vinculos WHERE SolicitacaoID = %s", (secundaria,))
    for v in [_d(cur, r) for r in cur.fetchall()]:
        cur.execute("""SELECT VinculoID FROM solicitacao_vinculos
                        WHERE SolicitacaoID = %s AND Tipo = %s AND Ativo = %s""",
                    (principal, v["Tipo"], v["Ativo"]))
        conflito = eg._coluna(cur)
        if not conflito:
            cur.execute("UPDATE solicitacao_vinculos SET SolicitacaoID = %s WHERE VinculoID = %s",
                        (principal, v["VinculoID"]))
        elif v["Ativo"] and etapa_de == secundaria:
            # A chave única é (guia, tipo, ativo): o inativo antigo da principal
            # sai para dar lugar ao que deixa de valer agora.
            cur.execute("""DELETE FROM solicitacao_vinculos
                            WHERE SolicitacaoID = %s AND Tipo = %s AND Ativo = 0""",
                        (principal, v["Tipo"]))
            cur.execute("""UPDATE solicitacao_vinculos SET Ativo = 0, DataHoraFim = NOW()
                            WHERE VinculoID = %s""", (conflito[0],))
            cur.execute("UPDATE solicitacao_vinculos SET SolicitacaoID = %s WHERE VinculoID = %s",
                        (principal, v["VinculoID"]))
        else:
            cur.execute("DELETE FROM solicitacao_vinculos WHERE VinculoID = %s", (v["VinculoID"],))


def _operadora(cur, principal, secundaria):
    cur.execute("SELECT * FROM solicitacao_operadora WHERE SolicitacaoID IN (%s, %s)",
                (principal, secundaria))
    linhas = {_d(cur, r)["SolicitacaoID"]: _d(cur, r) for r in cur.fetchall()}
    sec = linhas.get(secundaria)
    if not sec:
        return
    pri = linhas.get(principal)
    if not pri:
        cur.execute("UPDATE solicitacao_operadora SET SolicitacaoID = %s WHERE SolicitacaoID = %s",
                    (principal, secundaria))
        return
    for campo in ("NumeroPedido", "NumeroAutorizacao"):
        if _vazio(pri.get(campo)) and not _vazio(sec.get(campo)):
            cur.execute(f"UPDATE solicitacao_operadora SET `{campo}` = %s WHERE SolicitacaoID = %s",
                        (sec[campo], principal))
    cur.execute("DELETE FROM solicitacao_operadora WHERE SolicitacaoID = %s", (secundaria,))


def unificar(cur, principal_id, secundaria_id, etapa_de, acoes, usuario, usuario_id=None,
             permitir_paciente_diferente=False, copiados=None):
    """Incorpora a secundária à principal. (ok, mensagem). Não commita.

    acoes: {item da secundária: ('fundir', item da principal) | ('levar', None)
    | ('descartar', None)}, como ler_acoes() monta. Item que não estiver no
    dicionário segue plano_itens().
    copiados: lista que recebe os arquivos de anexo criados, para quem chama
    apagá-los se der rollback.
    """
    garantir(cur)
    copiados = copiados if copiados is not None else []
    principal_id = (principal_id or "").strip().upper()
    secundaria_id = (secundaria_id or "").strip().upper()
    if not principal_id or not secundaria_id:
        return False, "Informe as duas guias."
    if principal_id == secundaria_id:
        return False, "A guia principal e a secundária são a mesma."

    pri = resumo(cur, principal_id)
    sec = resumo(cur, secundaria_id)
    if not pri:
        return False, f"Guia {principal_id} não encontrada."
    if not sec:
        return False, f"Guia {secundaria_id} não encontrada."
    for g in (pri, sec):
        if g["bloqueio"]:
            return False, g["bloqueio"] + " Não dá para unificar por aqui."
    if _pac(pri["paciente_id"]) != _pac(sec["paciente_id"]) and not permitir_paciente_diferente:
        return False, (f"As guias são de pacientes com códigos diferentes "
                       f"({pri['paciente_id']} e {sec['paciente_id']}). Confira e marque "
                       "a confirmação se forem mesmo a mesma pessoa.")
    avisos_mv = {i.get("CirurgiaISN") for i in pri["itens"] if i.get("CirurgiaISN")}
    avisos_sec = {i.get("CirurgiaISN") for i in sec["itens"] if i.get("CirurgiaISN")}
    if avisos_mv and avisos_sec and avisos_mv != avisos_sec:
        return False, ("As duas guias já têm aviso de cirurgia no MV "
                       f"({', '.join(map(str, sorted(avisos_mv | avisos_sec)))}). "
                       "Cancele o aviso que sobra no MV antes de unificar.")
    etapa_de = etapa_de if etapa_de in (principal_id, secundaria_id) else sugerir_etapa(pri, sec)
    acoes = dict(acoes or {})
    itens_pri = {i["SolicitacaoProcedID"]: i for i in pri["itens"]}

    foto, aut_sec = _foto(cur, secundaria_id)
    if aut_sec and eg._tabela_existe(cur, "tratamentoautorizacoes"):
        marcas = ", ".join(["%s"] * len(aut_sec))
        cur.execute(f"SELECT 1 FROM tratamentoautorizacoes WHERE AutorizacaoID IN ({marcas}) LIMIT 1",
                    aut_sec)
        if cur.fetchall():
            return False, f"A guia {secundaria_id} tem tratamento vinculado à autorização."

    if usuario_id:
        cur.execute("SET @usuario_id = %s", (usuario_id,))

    # 1) Etapas: o histórico das duas vira um só, em ordem de data.
    etapa_final = (pri if etapa_de == principal_id else sec)["etapa_id"] or STATUS_INICIAL
    cur.execute("""UPDATE autorizacaostatushistorico SET SolicitacaoID = %s
                    WHERE SolicitacaoID = %s""", (principal_id, secundaria_id))
    _renumerar(cur, principal_id)
    ultima = _etapa(cur, principal_id)
    texto = (f"Guias unificadas: {secundaria_id} incorporada a {principal_id} "
             f"(etapa mantida da {etapa_de}) por {usuario or 'Sistema'}")[:1000]
    if ultima.get("StatusID") != etapa_final:
        cur.execute("""INSERT INTO autorizacaostatushistorico
                          (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                       VALUES (%s, %s, %s, NOW(), 0)""", (principal_id, etapa_final, texto))
        ultima = _etapa(cur, principal_id)
    cur.execute("DELETE FROM autorizacao WHERE SolicitacaoID = %s", (secundaria_id,))
    cur.execute("SELECT 1 FROM autorizacao WHERE SolicitacaoID = %s", (principal_id,))
    if cur.fetchall():
        cur.execute("""UPDATE autorizacao SET StatusHistoricoID = %s, StatusID = %s
                        WHERE SolicitacaoID = %s""",
                    (ultima["StatusHistoricoID"], etapa_final, principal_id))
    else:
        cur.execute("""INSERT INTO autorizacao (SolicitacaoID, StatusHistoricoID, StatusID,
                                                DataRegistro, Comentario)
                       VALUES (%s, %s, %s, NOW(), %s)""",
                    (principal_id, ultima["StatusHistoricoID"], etapa_final, texto[:1000]))

    # 2) O que só troca de dono.
    for tabela, coluna in MOVER:
        if eg._tabela_existe(cur, tabela):
            cur.execute(f"UPDATE `{tabela}` SET `{coluna}` = %s WHERE `{coluna}` = %s",
                        (principal_id, secundaria_id))
    _vinculos(cur, principal_id, secundaria_id, etapa_de)
    _operadora(cur, principal_id, secundaria_id)

    # 3) Anexos: arquivo copiado para a pasta da principal.
    n_anexos, anexos_sem_arquivo = _copiar_anexos(cur, principal_id, secundaria_id,
                                                  pri["paciente_id"], copiados)

    # 4) Itens. Os filhos já saíram da secundária; desliga a checagem de FK
    #    porque agendamentos/autorização apontam para SolicitacaoID, que se
    #    repete em cada item (mesmo cuidado de exclusao_guias.excluir_item) —
    #    e, com ela ligada, o ON UPDATE CASCADE levaria junto o que não deve.
    fundidos, levados, descartados = [], [], []
    plano = plano_itens(pri, sec)
    cur.execute("SET FOREIGN_KEY_CHECKS = 0")
    try:
        # Dados da guia que só a secundária tinha (telefone, médico, convênio).
        p0 = pri["itens"][0]
        s0 = sec["itens"][0]
        for campo in CAMPOS_GUIA:
            if _vazio(p0.get(campo)) and not _vazio(s0.get(campo)):
                cur.execute(f"UPDATE solicitacoes SET `{campo}` = %s WHERE SolicitacaoID = %s",
                            (s0[campo], principal_id))
        for passo in plano:
            item = passo["item"]
            pid = item["SolicitacaoProcedID"]
            acao, alvo_id = acoes.get(pid, (passo["acao"], passo["alvo"]))
            if acao == "fundir" and alvo_id not in itens_pri:
                acao = "levar"
            if acao == "descartar":
                cur.execute("DELETE FROM solicitacoes WHERE SolicitacaoProcedID = %s", (pid,))
                descartados.append(pid)
            elif acao == "fundir":
                alvo = itens_pri[alvo_id]
                for campo in CAMPOS_ITEM:
                    if _vazio(alvo.get(campo)) and not _vazio(item.get(campo)):
                        cur.execute(f"UPDATE solicitacoes SET `{campo}` = %s "
                                    "WHERE SolicitacaoProcedID = %s", (item[campo], alvo_id))
                        alvo[campo] = item[campo]
                cur.execute("DELETE FROM solicitacoes WHERE SolicitacaoProcedID = %s", (pid,))
                fundidos.append(pid)
            else:
                cur.execute("UPDATE solicitacoes SET SolicitacaoID = %s WHERE SolicitacaoProcedID = %s",
                            (principal_id, pid))
                levados.append(pid)
    finally:
        cur.execute("SET FOREIGN_KEY_CHECKS = 1")

    # Item que saiu não pode voltar pelo sincronizador do MV.
    for pid in fundidos + descartados:
        cur.execute("""INSERT INTO solicitacoes_itens_excluidos
                          (SolicitacaoProcedID, SolicitacaoID, Motivo, ExcluidoEm, ExcluidoPor)
                       VALUES (%s, %s, %s, NOW(), %s)
                       ON DUPLICATE KEY UPDATE SolicitacaoID = VALUES(SolicitacaoID),
                           Motivo = VALUES(Motivo), ExcluidoEm = NOW(), ExcluidoPor = VALUES(ExcluidoPor)""",
                    (pid, secundaria_id, f"Unificada em {principal_id}"[:255], (usuario or "")[:100] or None))

    partes = [f"{len(fundidos)} item(ns) fundido(s)" if fundidos else "",
              f"{len(levados)} item(ns) levado(s)" if levados else "",
              f"{len(descartados)} descartado(s)" if descartados else "",
              f"{n_anexos} anexo(s)" if n_anexos else "",
              f"{sec['contagem']['agendamentos']} agendamento(s)" if sec["contagem"]["agendamentos"] else "",
              f"{sec['contagem']['etapas']} registro(s) de etapa"]
    resumo_txt = (f"{secundaria_id} → {principal_id}: " + ", ".join(p for p in partes if p)
                  + f"; etapa atual: {ultima.get('StatusNome') or etapa_final}.")
    cur.execute("""INSERT INTO solicitacoes_unificacoes
                      (Principal, Secundaria, PacienteNome, Resumo, Dados, UnificadoEm, UnificadoPor)
                   VALUES (%s, %s, %s, %s, %s, NOW(), %s)""",
                (principal_id, secundaria_id, (pri["paciente_nome"] or "")[:255], resumo_txt[:1000],
                 json.dumps({"foto": foto, "fundidos": fundidos, "levados": levados,
                             "descartados": descartados, "etapa_de": etapa_de},
                            ensure_ascii=False, default=str),
                 (usuario or "")[:100] or None))
    cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                   VALUES (%s, %s, 'Solicitacao', 'UNIFICAR', %s, 'SGC')""",
                (principal_id, usuario_id, resumo_txt[:65000]))

    msg = f"Guia {secundaria_id} unificada na {principal_id}. " + resumo_txt.split(": ", 1)[-1]
    if anexos_sem_arquivo:
        msg += f" Atenção: {anexos_sem_arquivo} anexo(s) já estavam sem arquivo no disco."
    return True, msg
