"""
Modo médico: o usuário vinculado a um médico só enxerga as solicitações dele.

O vínculo mora em usuario_medico (UsuarioID → MedicoCod + MedicoNome). O
MedicoCod é o código do cadastro de Profissionais › Médicos; o MedicoNome é
gravado junto no momento do vínculo porque é o que casa com solicitacoes e
solicitacoes_exames — o cadastro local gera códigos próprios ("MED…"), que não
são o CD_PRESTADOR do MV gravado em s.MedicoCod. Quando o código do vínculo É
numérico (cadastro feito com o código do MV), ele manda; o nome fica de reserva.

Tudo aqui falha FECHADO: um usuário que o sistema considera médico mas cujo
vínculo não se resolve vê uma lista vazia, nunca a lista de todo mundo.
"""
import unicodedata

from flask import g, session

from app.utils.database import get_mysql_connection


def _sem_acento(texto):
    texto = unicodedata.normalize("NFKD", texto or "")
    return texto.encode("ascii", "ignore").decode().strip().lower()


def vinculos_do_usuario(cursor, usuario_id):
    """[{MedicoCod, MedicoNome}, ...] de todos os vínculos do usuário.

    Médico tem um; secretária de médico pode ter vários. O nome vem do cadastro
    de médicos quando o código ainda existe lá (pega uma correção de grafia
    feita depois do vínculo); senão, o nome gravado no próprio vínculo — que é o
    único que as linhas antigas, sem MedicoCod, têm. Mais recente primeiro.
    `cursor` precisa ser dictionary=True.
    """
    cursor.execute("""
        SELECT um.MedicoCod,
               COALESCE(NULLIF(TRIM(m.MedicoNome), ''), um.MedicoNome) AS MedicoNome
          FROM usuario_medico um
          LEFT JOIN medicos m ON m.MedicoCod = um.MedicoCod
         WHERE um.UsuarioID = %s
         ORDER BY um.UsuarioMedicoID DESC
    """, (usuario_id,))
    saida, vistos = [], set()
    for linha in cursor.fetchall() or []:
        v = {"MedicoCod": (str(linha.get("MedicoCod") or "").strip() or None),
             "MedicoNome": (linha.get("MedicoNome") or "").strip() or None}
        chave = (v["MedicoCod"], (v["MedicoNome"] or "").lower())
        if (v["MedicoCod"] or v["MedicoNome"]) and chave not in vistos:
            vistos.add(chave)
            saida.append(v)
    return saida


def vinculo_do_usuario(cursor, usuario_id):
    """O vínculo mais recente do usuário, ou None (compatibilidade)."""
    vinculos = vinculos_do_usuario(cursor, usuario_id)
    return vinculos[0] if vinculos else None


def perfil_eh(nome_perfil, alvo):
    return _sem_acento(nome_perfil) == alvo


def _montar_ctx(vinculos, secretaria):
    """Contexto do modo médico. MedicoCod/MedicoNome são o primeiro vínculo,
    para o código antigo que só conhecia um médico; `medicos` traz todos."""
    primeiro = vinculos[0] if vinculos else {"MedicoCod": None, "MedicoNome": None}
    return {"MedicoCod": primeiro["MedicoCod"], "MedicoNome": primeiro["MedicoNome"],
            "medicos": list(vinculos), "secretaria": bool(secretaria)}


def contexto_medico():
    """None para usuário comum; dict em modo médico (ver _montar_ctx).

    Consulta o banco a cada requisição (com cache em `g`), e não só a sessão:
    um vínculo criado ou removido em Configurações vale no clique seguinte, sem
    exigir novo login. É médico quem tem vínculo, quem entrou marcado como
    médico, ou quem está no perfil "Médico" ou "Secretária" — sem vínculo
    resolvido recebem o contexto vazio e não veem nada.

    Secretária de médico é o mesmo modo, com vários médicos: vê as solicitações
    de todos eles e, como o médico, só consulta. É secretária quem está no
    perfil "Secretária" ou tem mais de um vínculo.
    """
    if "_contexto_medico" in g:
        return g._contexto_medico

    usuario_id = session.get("usuario_id")
    marcado_medico = (session.get("tipo_usuario") or "").lower() == "medico"
    ctx = None
    if usuario_id:
        conn = cur = None
        try:
            conn = get_mysql_connection()
            cur = conn.cursor(dictionary=True, buffered=True)
            vinculos = vinculos_do_usuario(cur, usuario_id)
            nome_perfil = ""
            if session.get("perfil_id"):
                cur.execute("SELECT PerfilNome FROM perfis WHERE PerfilID = %s",
                            (session.get("perfil_id"),))
                p = cur.fetchone()
                nome_perfil = (p or {}).get("PerfilNome") or ""
            perfil_secretaria = perfil_eh(nome_perfil, "secretaria")
            if vinculos or marcado_medico or perfil_secretaria or perfil_eh(nome_perfil, "medico"):
                ctx = _montar_ctx(vinculos, perfil_secretaria or len(vinculos) > 1)
        except Exception as e:
            print(f"[MODO_MEDICO] Erro ao ler vínculo do usuário {usuario_id}: {e}")
            # Sem banco, a sessão decide: quem entrou como médico continua preso
            # ao modo médico (sem vínculo = nada), os demais seguem como estavam.
            ctx = _montar_ctx([], False) if marcado_medico else None
        finally:
            for obj in (cur, conn):
                try:
                    if obj:
                        obj.close()
                except Exception:
                    pass
    g._contexto_medico = ctx
    return ctx


def medicos_do_ctx(ctx):
    """Lista de vínculos do contexto, aceitando o dict antigo de um médico só."""
    if not ctx:
        return []
    if "medicos" in ctx:
        return list(ctx["medicos"] or [])
    if ctx.get("MedicoCod") or ctx.get("MedicoNome"):
        return [{"MedicoCod": ctx.get("MedicoCod"), "MedicoNome": ctx.get("MedicoNome")}]
    return []


def nomes_do_ctx(ctx):
    """Nomes dos médicos do contexto, sem repetição, na ordem dos vínculos."""
    nomes = []
    for v in medicos_do_ctx(ctx):
        n = (v.get("MedicoNome") or "").strip()
        if n and n.lower() not in [x.lower() for x in nomes]:
            nomes.append(n)
    return nomes


def _filtro_um(v, alias):
    """Trecho para UM médico. Código numérico = CD_PRESTADOR do MV, que é o que
    s.MedicoCod guarda: casa por ele, e pelo nome só nas linhas que vieram sem
    código. Código do cadastro local ("MED…") não existe nas solicitações, então
    casa pelo nome (a coluna é utf8mb4_unicode_ci: maiúsculas e acentos não
    atrapalham)."""
    cod = str(v.get("MedicoCod") or "").strip()
    nome = (v.get("MedicoNome") or "").strip()
    if cod.isdigit() and nome:
        return (f"({alias}.MedicoCod = %s OR ({alias}.MedicoCod IS NULL AND {alias}.MedicoNome = %s))",
                [int(cod), nome])
    if cod.isdigit():
        return f"{alias}.MedicoCod = %s", [int(cod)]
    if nome:
        return f"{alias}.MedicoNome = %s", [nome]
    return None, []


def filtro_sql(ctx, alias="s"):
    """(trecho SQL, params) que restringe `alias` às linhas do(s) médico(s).

    Vários vínculos (secretária) viram um OR dos trechos de cada médico. Sem
    vínculo resolvido, "1 = 0": nunca a lista de todo mundo.
    """
    partes, params = [], []
    for v in medicos_do_ctx(ctx):
        trecho, p = _filtro_um(v, alias)
        if trecho:
            partes.append(trecho)
            params.extend(p)
    if not partes:
        return "1 = 0", []
    if len(partes) == 1:
        return partes[0], params
    return "(" + " OR ".join(partes) + ")", params


def medicos_para_inserir(ctx):
    """Médicos em nome de quem a secretária pode abrir solicitação: os do
    vínculo com código do MV (CD_PRESTADOR, numérico). Código do cadastro
    local ("MED…") não serve: a solicitação grava s.MedicoCod do MV."""
    saida = []
    for v in medicos_do_ctx(ctx):
        cod = str(v.get("MedicoCod") or "").strip()
        if cod.isdigit() and (v.get("MedicoNome") or "").strip():
            saida.append({"MedicoCod": int(cod), "MedicoNome": v["MedicoNome"].strip()})
    return saida


def medico_da_insercao(ctx, med_cod):
    """(MedicoCod, MedicoNome, erro) da solicitação que a secretária insere.

    Com um médico só, é ele, seja o que for que a tela mande. Com vários, vale o
    que ela escolheu, desde que seja um dos dela. Nunca um médico de fora do
    vínculo.
    """
    medicos = medicos_para_inserir(ctx)
    if not medicos:
        return None, None, ("Seu usuário não tem médico vinculado com código do MV. "
                            "Peça o vínculo em Configurações.")
    if len(medicos) == 1:
        return medicos[0]["MedicoCod"], medicos[0]["MedicoNome"], None
    for m in medicos:
        if str(m["MedicoCod"]) == str(med_cod or "").strip():
            return m["MedicoCod"], m["MedicoNome"], None
    return None, None, "Escolha um dos seus médicos."


def _existe(sql, params):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        cur.execute(sql, params)
        return cur.fetchone() is not None
    finally:
        cur.close()
        conn.close()


def solicitacao_alheia(solicitacao_id):
    """True quando o usuário está em modo médico e a solicitação não é dele."""
    ctx = contexto_medico()
    if ctx is None:
        return False
    trecho, params = filtro_sql(ctx, "s")
    return not _existe(f"SELECT 1 FROM solicitacoes s WHERE s.SolicitacaoID = %s AND {trecho} LIMIT 1",
                       [solicitacao_id] + params)


def autor_do_anexo(cur, caminhos):
    """{CaminhoAnexo: UsuarioID de quem enviou}. O autor não fica em anexossolicitacao: vem da
    auditoria que o trigger trg_anexo_insert grava (o mesmo critério da lista de anexos)."""
    caminhos = [c for c in caminhos if c]
    if not caminhos:
        return {}
    ph = ",".join(["%s"] * len(caminhos))
    cur.execute(f"""SELECT JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.CaminhoAnexo')) AS Caminho,
                           MIN(UsuarioID) AS UsuarioID
                      FROM auditoria
                     WHERE Modulo = 'Anexo' AND Acao = 'INSERT' AND UsuarioID IS NOT NULL
                       AND JSON_UNQUOTE(JSON_EXTRACT(CamposAlterados, '$.CaminhoAnexo')) IN ({ph})
                     GROUP BY Caminho""", caminhos)
    out = {}
    for r in cur.fetchall():
        r = r if isinstance(r, dict) else dict(zip(("Caminho", "UsuarioID"), r))
        out[r["Caminho"]] = r["UsuarioID"]
    return out


def anexo_proprio(anexo_id):
    """Modo médico (médico/secretária): o anexo é de uma guia do vínculo E foi enviado por este
    usuário. É a única condição em que ele pode trocar o tipo ou remover um anexo."""
    from flask import session
    uid = session.get("usuario_id")
    sid = (anexo_id or "").split("-")[0]
    if not uid or not sid or solicitacao_alheia(sid):
        return False
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT CaminhoAnexo FROM anexossolicitacao WHERE AnexoSolicitacaoID = %s", (anexo_id,))
        r = cur.fetchone()
        if not r:
            return False
        return autor_do_anexo(cur, [r[0]]).get(r[0]) == uid
    finally:
        cur.close()
        conn.close()


def etapa_alheia(status_historico_id):
    """Mesmo que solicitacao_alheia, a partir de uma etapa (StatusHistoricoID)."""
    ctx = contexto_medico()
    if ctx is None:
        return False
    trecho, params = filtro_sql(ctx, "s")
    return not _existe(f"""
        SELECT 1 FROM autorizacaostatushistorico ash
          JOIN solicitacoes s ON s.SolicitacaoID = ash.SolicitacaoID
         WHERE ash.StatusHistoricoID = %s AND {trecho} LIMIT 1
    """, [status_historico_id] + params)


def pedido_exame_alheio(chave):
    """Mesmo que solicitacao_alheia, para a chave de pedido de exame (EXI3097)."""
    ctx = contexto_medico()
    if ctx is None:
        return False
    trecho, params = filtro_sql(ctx, "se")
    return not _existe(f"""
        SELECT 1 FROM solicitacoes_exames se
         WHERE CONCAT('EX', UPPER(LEFT(se.TipoExame, 1)), se.PedidoID) = %s AND {trecho} LIMIT 1
    """, [chave] + params)


def referencia_alheia(referencia):
    """Id de auditoria/comentário que pode ser solicitação de cirurgia ou pedido
    de exame: a auditoria grava os dois na mesma coluna SolicitacaoID."""
    ref = str(referencia or "").strip()
    if ref.upper().startswith("EX"):
        return pedido_exame_alheio(ref.upper())
    return solicitacao_alheia(ref)
