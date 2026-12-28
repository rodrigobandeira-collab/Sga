"""Consultas ao MV (Oracle DBAMV) para o formulário de solicitação externa.

O sistema migrou do NAJA (SQL Server) para o MV. Paciente, médico e procedimento
vêm do Oracle DBAMV, ao vivo; convênio vem da tabela local `convenios`, que já é
espelhada do MV pela sincronização e ainda carrega a escolha de "trazer
solicitações".

Tudo aqui é SOMENTE LEITURA. O cadastro de paciente (escrita) mora em
app/utils/mv_cadastro.py e está desligado até validação.

Falha de conexão devolve lista vazia, nunca exceção: o formulário continua
utilizável e o campo apenas não sugere nada, como já era o comportamento antigo.
"""
import re

from app.utils.database import get_mysql_connection


def _fetch(sql, params):
    """fetch_all do MV, importado tarde para não exigir Oracle no import do app."""
    try:
        from conexao_mv import fetch_all
        return fetch_all(sql, params)
    except Exception as e:
        print(f"[MV_LOOKUP] {str(e).splitlines()[0]}")
        return []


def so_digitos(texto):
    return re.sub(r"\D", "", texto or "")


def _clausula_palavras(coluna, termo, params, prefixo="w"):
    """Busca por NOME onde cada palavra digitada pode aparecer em qualquer ordem
    e posição (inclusive no meio). Ex.: "bloqueio canula" acha "KIT CANULA
    BLOQUEIO". Cada palavra vira um LIKE %palavra% e todas precisam casar (AND).

    Devolve o trecho SQL (bind Oracle :nome) e preenche `params`. Se não houver
    palavra, devolve "1=1" (não filtra por nome)."""
    palavras = [p for p in re.split(r"\s+", (termo or "").strip()) if p]
    if not palavras:
        return "1=1"
    partes = []
    for i, w in enumerate(palavras):
        nome = f"{prefixo}{i}"
        params[nome] = f"%{w}%"
        partes.append(f"UPPER({coluna}) LIKE UPPER(:{nome})")
    return "(" + " AND ".join(partes) + ")"


def _telefone(ddd_cel, cel, fone):
    """Monta um telefone legível a partir do que o cadastro tiver."""
    if ddd_cel and cel:
        return f"({ddd_cel}) {cel}"
    if cel:
        return str(cel)
    return str(fone or "")


def buscar_paciente(termo, limite=10):
    """Pacientes por NOME, CPF ou CÓDIGO DO MV (prontuário), no mesmo campo. Só ativos.

    O campo é um só porque quem atende tem na mão o que tiver: o cartão com o
    CPF, o nome que o paciente falou, ou o código do MV anotado na guia. Obrigar
    a escolher o tipo antes de digitar é trabalho que o sistema pode fazer sozinho.

    Como decide, do mais específico para o mais amplo:
      11 dígitos      CPF exato, OU o código igual — também é o caminho da
                      checagem de duplicidade
      4+ dígitos      CPF começando por eles, OU o código igual. Antes isto
                      caía na busca por NOME e não achava nada: quem digitasse
                      meio CPF via "Nada encontrado" sem entender por quê.
      1–3 dígitos     código igual (códigos baixos não têm CPF a completar)
      resto           nome (contém), como sempre

    Aceita o código com zeros à esquerda ("026129", como o SGC guarda) e com
    pontuação de CPF. Quando o código casa, esse paciente vem primeiro: com um
    número na mão, ele é o que a pessoa procura, não um CPF parecido.
    """
    termo = (termo or "").strip()
    if not termo:
        return []

    params = {"lim": limite}
    digitos = so_digitos(termo)
    so_numeros = bool(digitos) and not any(c.isalpha() for c in termo)
    primeiro = ""

    if so_numeros and len(digitos) == 11:
        where = "(p.NR_CPF = :q OR p.CD_PACIENTE = :qnum)"
        params["q"] = digitos
        params["qnum"] = int(digitos)
        primeiro = "CASE WHEN p.CD_PACIENTE = :qnum THEN 0 ELSE 1 END, "
    elif so_numeros and len(digitos) >= 4:
        # REGEXP_REPLACE no CPF do banco: há cadastro com pontuação, e sem isso
        # o prefixo nunca casaria nesses.
        where = ("(REGEXP_REPLACE(p.NR_CPF, '[^0-9]', '') LIKE :q || '%' "
                 "OR p.CD_PACIENTE = :qnum)")
        params["q"] = digitos
        params["qnum"] = int(digitos)
        primeiro = "CASE WHEN p.CD_PACIENTE = :qnum THEN 0 ELSE 1 END, "
    elif so_numeros:
        where = "p.CD_PACIENTE = :qnum"
        params["qnum"] = int(digitos)
    else:
        where = _clausula_palavras("p.NM_PACIENTE", termo, params)

    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT p.CD_PACIENTE, p.NM_PACIENTE, p.NR_CPF, p.DT_NASCIMENTO,
                   p.NR_DDD_CELULAR, p.NR_CELULAR, p.NR_FONE
              FROM DBAMV.PACIENTE p
             WHERE p.TP_SITUACAO = 'N' AND {where}
             ORDER BY {primeiro}p.NM_PACIENTE
        ) WHERE ROWNUM <= :lim
    """, params)

    return [{
        "PacienteID": r["CD_PACIENTE"],
        "PacienteNome": r["NM_PACIENTE"],
        "PacienteCPF": r["NR_CPF"] or "",
        "PacienteNascimento": r["DT_NASCIMENTO"].strftime("%d/%m/%Y") if r["DT_NASCIMENTO"] else "",
        "PacienteTelefone": _telefone(r["NR_DDD_CELULAR"], r["NR_CELULAR"], r["NR_FONE"]),
    } for r in linhas]


def paciente_por_cpf(cpf):
    """Todos os pacientes com aquele CPF — o MV não impede CPF repetido, então
    a checagem de duplicidade precisa ver todos e não só o primeiro."""
    cpf = so_digitos(cpf)
    if len(cpf) != 11:
        return []
    # buscar_paciente também casa o código do MV; aqui só vale o CPF.
    return [p for p in buscar_paciente(cpf) if so_digitos(p["PacienteCPF"]) == cpf]


def paciente_detalhe(cd_paciente):
    """Cadastro completo de um paciente do MV, para conferência antes de usá-lo.

    Só leitura. Traz identificação, contato e endereço principal; o endereço vem
    por subconsulta porque um paciente pode ter mais de um e aqui basta o
    primeiro. Sexo e situação chegam como código e são traduzidos.
    """
    try:
        cd = int(cd_paciente)
    except (TypeError, ValueError):
        return None

    linhas = _fetch("""
        SELECT p.CD_PACIENTE, p.NM_PACIENTE, p.NR_CPF, p.DT_NASCIMENTO, p.TP_SEXO,
               p.NM_MAE, p.DT_CADASTRO, p.TP_SITUACAO,
               p.NR_DDD_CELULAR, p.NR_CELULAR, p.NR_DDD_FONE, p.NR_FONE, p.EMAIL, p.NR_IDENTIDADE,
               (SELECT e.DS_ENDERECO FROM DBAMV.ENDERECO_PACIENTE e
                 WHERE e.CD_PACIENTE = p.CD_PACIENTE AND ROWNUM = 1) DS_ENDERECO,
               (SELECT e.NR_ENDERECO FROM DBAMV.ENDERECO_PACIENTE e
                 WHERE e.CD_PACIENTE = p.CD_PACIENTE AND ROWNUM = 1) NR_ENDERECO,
               (SELECT e.NM_BAIRRO FROM DBAMV.ENDERECO_PACIENTE e
                 WHERE e.CD_PACIENTE = p.CD_PACIENTE AND ROWNUM = 1) NM_BAIRRO,
               (SELECT e.NR_CEP FROM DBAMV.ENDERECO_PACIENTE e
                 WHERE e.CD_PACIENTE = p.CD_PACIENTE AND ROWNUM = 1) NR_CEP
          FROM DBAMV.PACIENTE p
         WHERE p.CD_PACIENTE = :cd
    """, {"cd": cd})
    if not linhas:
        return None
    r = linhas[0]

    def dt(v):
        return v.strftime("%d/%m/%Y") if v else ""

    sexo = {"M": "Masculino", "F": "Feminino"}.get((r["TP_SEXO"] or "").upper(), "")
    endereco = " ".join(str(x) for x in (r["DS_ENDERECO"], r["NR_ENDERECO"]) if x).strip()

    return {
        "PacienteID": r["CD_PACIENTE"],
        "Nome": r["NM_PACIENTE"],
        "CPF": r["NR_CPF"] or "",
        "Nascimento": dt(r["DT_NASCIMENTO"]),
        "Sexo": sexo,
        "Mae": r["NM_MAE"] or "",
        "Cadastro": dt(r["DT_CADASTRO"]),
        "Ativo": (r["TP_SITUACAO"] or "").upper() != "I",
        "Telefone": _telefone(r["NR_DDD_CELULAR"], r["NR_CELULAR"], r["NR_FONE"]),
        "TelefoneFixo": _telefone(r["NR_DDD_FONE"], None, r["NR_FONE"]),
        "Email": (r["EMAIL"] or "").strip(),
        "RG": str(r["NR_IDENTIDADE"] or "").strip(),
        "Endereco": endereco,
        # Separados, para formulário que pede rua e número em campos próprios.
        "Logradouro": (r["DS_ENDERECO"] or "").strip(),
        "Numero": str(r["NR_ENDERECO"] or "").strip(),
        "Bairro": r["NM_BAIRRO"] or "",
        "CEP": r["NR_CEP"] or "",
    }


def buscar_medico(termo, limite=10):
    """Médicos ativos (PRESTADOR)."""
    termo = (termo or "").strip()
    if not termo:
        return []
    params = {"lim": limite}
    # "CRM 12345", "crm-12345/PE": busca pelo número do conselho.
    m_crm = re.fullmatch(r"(?i)\s*crm\s*[-:.]?\s*(\d+)\s*(?:[-/]?\s*[a-z]{2})?\s*", termo)
    if m_crm:
        termo = m_crm.group(1)
    digitos = so_digitos(termo)
    ordem = "NM_PRESTADOR"
    if digitos and digitos == termo:
        # Número: o código do prestador OU o CRM (DS_CODIGO_CONSELHO, que no MV
        # vem com zeros à esquerda e às vezes com pontos). CRM exato primeiro.
        crm = "LTRIM(REGEXP_REPLACE(DS_CODIGO_CONSELHO, '[^0-9]', ''), '0')"
        where = f"(TO_CHAR(CD_PRESTADOR) LIKE :q OR {crm} = :crm)"
        params["q"] = f"%{termo}%"
        params["crm"] = termo.lstrip("0") or "0"
        ordem = f"CASE WHEN {crm} = :crm THEN 0 WHEN TO_CHAR(CD_PRESTADOR) = :cod THEN 1 ELSE 2 END, TRIM(NM_PRESTADOR)"
        params["cod"] = termo
    else:
        # Cada palavra casa com o COMEÇO de uma palavra do nome, sem acento:
        # "josé s" acha "JOSE SILVA…", não "ADRIZAIAS JOSE" (que só tinha um S
        # no meio). Antes era %palavra% em qualquer posição, em ordem
        # alfabética — e o primeiro da lista era um nome que nem começava assim.
        # Primeiro vêm os nomes que começam pelo que foi digitado.
        import unicodedata
        tira = lambda t: unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().upper()
        col = ("TRANSLATE(' ' || UPPER(TRIM(NM_PRESTADOR)), "
               "'ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ', 'AAAAAEEEEIIIIOOOOOUUUUC')")
        palavras = [tira(p) for p in re.split(r"\s+", termo) if tira(p)]
        partes = []
        for i, w in enumerate(palavras):
            params[f"w{i}"] = f"% {w}%"
            partes.append(f"{col} LIKE :w{i}")
        where = "(" + " AND ".join(partes) + ")" if partes else "1=1"
        params["ini"] = " " + " ".join(palavras) + "%"
        ordem = f"CASE WHEN {col} LIKE :ini THEN 0 ELSE 1 END, TRIM(NM_PRESTADOR)"

    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT CD_PRESTADOR, TRIM(NM_PRESTADOR) NM_PRESTADOR, DS_CODIGO_CONSELHO
              FROM DBAMV.PRESTADOR
             WHERE TP_SITUACAO = 'A' AND {where}
             ORDER BY {ordem}
        ) WHERE ROWNUM <= :lim
    """, params)

    return [{
        "MedicoCod": r["CD_PRESTADOR"],
        "MedicoNome": r["NM_PRESTADOR"],
        "MedicoConselho": r["DS_CODIGO_CONSELHO"] or "",
    } for r in linhas]


# Grupos de procedimento do MV que contam como cirúrgicos/oftalmo. O centro é
# oftalmológico; 78 é a cirurgia, 79 o ambulatório (procedimentos que também
# entram como solicitação externa).
GRUPOS_PROCEDIMENTO = (78, 79)
# Cirurgia oftalmológica cadastrada fora dos grupos de oftalmo: o MV pôs a
# oculoplástica (RECONSTRUÇÃO DA CAVIDADE ORBITAL, 30302110/30302129) e parte do
# glaucoma (30310121, 30310156) em CABEÇA E PESCOÇO (41). Do grupo 41 só entra o
# capítulo TUSS de olho (303…) — o resto do grupo (352 itens) é otorrino/cabeça.
GRUPO_CABECA_PESCOCO = 41
PREFIXO_TUSS_OLHO = "303"


# Cirurgia GERAL (marca MAX DAY HOSPITAL): os grupos de procedimento cirúrgico
# do MV por sistema (TUSS 3…), fora a oftalmologia — digestivo, urinário,
# genital, mama, pele, músculo-esquelético, cabeça e pescoço, nervoso,
# respiratório, cardiovascular, seios paranasais, endoscopia intervencionista…
GRUPOS_CIRURGIA_GERAL = (13, 15, 24, 29, 39, 41, 42, 43, 45, 46, 47, 48, 51, 52, 55,
                         57, 58, 59, 60, 62, 68)


def buscar_procedimento(termo, limite=12, area=None):
    """Procedimentos cirúrgicos do MV (PRO_FAT), por código ou nome.

    area=None/'oftalmo': os de olho (grupos 78/79 e o capítulo 303 do grupo 41).
    area='geral': cirurgia geral (GRUPOS_CIRURGIA_GERAL), sem a oftalmologia."""
    termo = (termo or "").strip()
    if not termo:
        return []
    params = {"lim": limite, "cod": f"%{termo}%"}
    nome = _clausula_palavras("DS_PRO_FAT", termo, params)
    if area == "geral":
        onde = ("CD_GRU_PRO IN (%s) AND CD_PRO_FAT NOT LIKE '%s%%'"
                % (",".join(str(g) for g in GRUPOS_CIRURGIA_GERAL), PREFIXO_TUSS_OLHO))
    else:
        onde = (f"(CD_GRU_PRO IN ({','.join(str(g) for g in GRUPOS_PROCEDIMENTO)}) "
                f"OR (CD_GRU_PRO = {GRUPO_CABECA_PESCOCO} AND CD_PRO_FAT LIKE '{PREFIXO_TUSS_OLHO}%'))")
    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT CD_PRO_FAT, DS_PRO_FAT
              FROM DBAMV.PRO_FAT
             WHERE {onde} AND NVL(SN_ATIVO, 'S') = 'S'
               AND (CD_PRO_FAT LIKE :cod OR {nome})
             ORDER BY DS_PRO_FAT
        ) WHERE ROWNUM <= :lim
    """, params)

    return [{
        "ProcedimentoID": str(r["CD_PRO_FAT"]).strip(),
        "ProcedimentoNome": r["DS_PRO_FAT"],
    } for r in linhas]


def buscar_convenio(termo, limite=10):
    """Convênios da tabela local (espelho do MV). Ativos, por código ou nome."""
    termo = (termo or "").strip()
    if not termo:
        return []
    # Cada palavra do termo precisa aparecer no nome (qualquer ordem/posição);
    # ou o código, se o termo for numérico.
    palavras = [p for p in re.split(r"\s+", termo) if p]
    nome_clause = " AND ".join(["ConvenioNome LIKE %s"] * len(palavras)) or "1=1"
    valores = [f"%{p}%" for p in palavras]
    cod_clause = "OR ConvenioCod = %s" if termo.isdigit() else ""
    args = valores + ([termo] if termo.isdigit() else []) + [limite]
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(f"""
            SELECT ConvenioCod, ConvenioNome
              FROM convenios
             WHERE Ativo = 1 AND TrazerSolicitacoes = 1
               AND (({nome_clause}) {cod_clause})
             ORDER BY ConvenioNome
             LIMIT %s
        """, tuple(args))
        return [{"ConvenioCod": r["ConvenioCod"], "ConvenioNome": r["ConvenioNome"]}
                for r in cur.fetchall()]
    finally:
        cur.close()
        conn.close()


def cidade_por_ibge(ibge):
    """CD_CIDADE do MV a partir do código IBGE do ViaCEP (7 dígitos).

    O MV guarda o IBGE em 6 dígitos (CD_IBGE) + o dígito verificador à parte;
    o ViaCEP devolve os 7 juntos. Casar pelos 6 primeiros é suficiente e único.
    """
    dig = so_digitos(ibge)
    if len(dig) < 6:
        return None
    r = _fetch("SELECT CD_CIDADE FROM DBAMV.CIDADE WHERE CD_IBGE = :i",
               {"i": int(dig[:6])})
    return r[0]["CD_CIDADE"] if r else None


# Tipos de item do orçamento -> recorte no catálogo do MV (PRO_FAT.CD_GRU_PRO).
# Conferido nos grupos reais desta instalação:
#   10 PACOTES HOSPITALARES  ·  9 e 75 MATERIAIS ESPECIAIS (OPME)
#   7/69/77 medicamentos · 8/76/88 descartáveis · 6 gases  (não são orçáveis como
#   procedimento e ficam fora da lista de "Procedimento")
GRUPOS_OPME = (9, 75)
GRUPOS_PACOTE = (10,)
GRUPOS_TAXA = (2,)          # TAXAS DE SALAS
GRUPOS_INSUMO = (6, 7, 8, 69, 76, 77, 88)
# Grupos de EXAME, conferidos nos códigos de faturamento do catálogo de exames
# (exames_catalogo): 79 oftalmologia ambulatório (campimetria, OCT, retinografia,
# mapeamento…), 28 laboratório, 30 ultrassom, 32 imagem, 34 tomografia,
# 49 ressonância, 22 eletrofisiológicos, 21 anatomia patológica, 26 genética,
# 27 transfusional, 33 US intervencionista, 50 monitorizações. Fora o 78
# (oftalmologia CIRURGIA) — orçamento de exame não oferece cirurgia.
GRUPOS_EXAME = (79, 28, 30, 32, 34, 49, 22, 21, 26, 27, 33, 50)


def _onde_tipo(tipo):
    """Fragmento de WHERE para o tipo escolhido no item do orçamento.

    PACOTE usa SN_PACOTE OU o grupo 10: no cadastro real os dois não coincidem
    — há 202 pacotes marcados fora do grupo e 85 itens do grupo sem a marca.
    """
    tipo = (tipo or "").strip().lower()
    if tipo in ("pct", "pacote"):
        return ("(p.SN_PACOTE = 'S' OR p.CD_GRU_PRO IN (%s))"
                % ",".join(str(g) for g in GRUPOS_PACOTE))
    if tipo == "opme":
        return "p.CD_GRU_PRO IN (%s)" % ",".join(str(g) for g in GRUPOS_OPME)
    if tipo == "taxa":
        return "p.CD_GRU_PRO IN (%s)" % ",".join(str(g) for g in GRUPOS_TAXA)
    if tipo in ("procedimento", "honorario", "honorário"):
        # Honorário é o mesmo universo de procedimentos — o que muda é o valor
        # que a tela usa (VL_HONORARIO em vez do total). Fora ficam pacote,
        # OPME e insumo, que não têm honorário médico.
        fora = GRUPOS_OPME + GRUPOS_INSUMO + GRUPOS_PACOTE
        return ("p.CD_GRU_PRO NOT IN (%s) AND NVL(p.SN_PACOTE,'N') <> 'S'"
                % ",".join(str(g) for g in fora))
    return "1 = 1"


_ACENTOS_DE, _ACENTOS_PARA = "ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ", "AAAAAEEEEIIIIOOOOOUUUUC"
_PALAVRAS_VAZIAS = {"DE", "DA", "DO", "DAS", "DOS", "E", "EM", "NA", "NO", "NAS", "NOS", "COM", "POR", "PARA",
                    "A", "O", "AS", "OS", "P", "C", "S"}


def _sem_acento(t):
    import unicodedata
    return unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().upper()


def _raizes(termo):
    """Palavras do que foi digitado, sem acento, sem "de/da/com..." e pela raiz
    (BIOPSIA → BIOPS, PATOLOGIA → PATOLOG, LINFONODOS → LINFONO): assim
    "biópsia linfonodo" acha "PCT BIOPSIA DE LINFONODO CERVICAL" e "patologia"
    acha "ANATOMO PATOLÓGICO"."""
    out = []
    for w in re.split(r"[^A-Z0-9]+", _sem_acento(termo)):
        if not w or w in _PALAVRAS_VAZIAS:
            continue
        if len(w) >= 6 and not w.isdigit():
            w = w[:-2]
        out.append(w)
    return out


def _clausula_procedimento(coluna, termo, params, prefixo="w"):
    """Como _clausula_palavras, mas sem acento (dos dois lados) e pela raiz da palavra."""
    raizes = _raizes(termo)
    if not raizes:
        return "1=0"
    col = f"TRANSLATE(UPPER({coluna}), '{_ACENTOS_DE}', '{_ACENTOS_PARA}')"
    partes = []
    for i, w in enumerate(raizes):
        params[f"{prefixo}{i}"] = f"%{w}%"
        partes.append(f"{col} LIKE :{prefixo}{i}")
    return "(" + " AND ".join(partes) + ")"


def _tipo_do_item(gru, sn_pacote):
    """Tipo do item do orçamento pelo grupo do MV (o mesmo recorte de _onde_tipo)."""
    if sn_pacote == "S" or gru in GRUPOS_PACOTE:
        return "pacote"
    if gru in GRUPOS_OPME:
        return "opme"
    if gru in GRUPOS_TAXA:
        return "taxa"
    return "procedimento"


def buscar_procedimento_orcamento(termo, cd_convenio=None, limite=20, tipo=None, so_exames=False,
                                   so_com_valor=True):
    """Itens do orçamento no catálogo do MV (PRO_FAT), por código ou nome.

    Com `cd_convenio`, traz SÓ o que tem valor para aquele convênio (mesma
    precificação de orcamento.preco_convenio: TAB_CONVENIO ou a tabela da regra
    do convênio) e já devolve o Valor. Sem convênio, traz todos, sem valor.

    Com `tipo` ('pacote', 'procedimento', 'honorario', 'opme'), a lista já vem
    recortada — escolher PCT no item não pode oferecer material descartável.
    Nada no tipo escolhido: procura nos outros (menos OPME/insumo) e cada item
    vem com o tipo dele ("Tipo", "OutroTipo"), para a tela trocar o tipo da linha.

    Em 'honorario' o Valor é o HONORÁRIO médico (VAL_PRO.VL_HONORARIO), que é o
    que alimenta a coluna Porte / Honorário. TAB_CONVENIO fica de fora nesse
    caso: lá está o valor cheio do item, que não é honorário de ninguém.

    `so_com_valor=False` (campo "Buscar no MV" do orçamento) traz também o que
    não tem preço no convênio — pacote recém-cadastrado costuma vir assim, e o
    valor é digitado à mão. O Valor vem quando existe.

    Nome sem acento e pela raiz de cada palavra, em qualquer ordem
    (_clausula_procedimento); com preço primeiro, depois quem começa pela
    primeira palavra (23/12/2026).
    """
    termo = (termo or "").strip()
    if not termo:
        return []

    conv = None
    if cd_convenio not in (None, "", "0"):
        try:
            conv = int(cd_convenio)
        except (TypeError, ValueError):
            conv = None

    honorario = (tipo or "").strip().lower() in ("honorario", "honorário")
    if so_exames:
        # Orçamento de EXAME: só os grupos de exame, qualquer que seja o tipo.
        onde_tipo = "p.CD_GRU_PRO IN (%s)" % ",".join(str(g) for g in GRUPOS_EXAME)
    else:
        onde_tipo = _onde_tipo(tipo)
    itens = _buscar_orc(termo, conv, limite, onde_tipo, honorario, so_com_valor)
    if len(itens) < limite and not so_exames and (tipo or "").strip().lower() in ("pacote", "pct", "procedimento"):
        # Sobrou espaço na lista: o mesmo nome cadastrado no outro tipo (pacote ×
        # procedimento) vem depois, marcado, fora OPME e insumo.
        fora = GRUPOS_OPME + GRUPOS_INSUMO
        outros = "p.CD_GRU_PRO NOT IN (%s) AND NOT (%s)" % (",".join(str(g) for g in fora), onde_tipo)
        for i in _buscar_orc(termo, conv, limite - len(itens), outros, honorario, so_com_valor):
            i["OutroTipo"] = True
            itens.append(i)
    return itens


def _buscar_orc(termo, conv, limite, onde_tipo, honorario, so_com_valor):
    params = {"lim": limite, "cod": f"%{termo.strip()}%"}
    nome = _clausula_procedimento("p.DS_PRO_FAT", termo, params)
    raizes = _raizes(termo)
    params["ini"] = f"{raizes[0]}%" if raizes else "%"
    col_nome = f"TRANSLATE(UPPER(TRIM(p.DS_PRO_FAT)), '{_ACENTOS_DE}', '{_ACENTOS_PARA}')"
    # Quem começa pela primeira palavra (tirando PCT/PACOTE) vem antes.
    rank_nome = f"CASE WHEN REGEXP_REPLACE({col_nome}, '^(PCT|PACOTE)[ -]+', '') LIKE :ini THEN 0 ELSE 1 END"

    if conv is not None:
        params["conv"] = conv
        coluna_valor = "VL_HONORARIO" if honorario else "VL_TOTAL"
        tab_convenio = "NULL" if honorario else """
                      (SELECT VL_TAB_CONVENIO FROM (
                          SELECT VL_TAB_CONVENIO FROM DBAMV.TAB_CONVENIO
                           WHERE CD_CONVENIO = :conv AND CD_PRO_FAT = c.CD_PRO_FAT
                             AND SN_ATIVO = 'S'
                           ORDER BY DT_VIGENCIA DESC NULLS LAST) WHERE ROWNUM = 1)"""
        # Candidatos pelo nome (até 300) e só então o preço de cada um: o preço é
        # subconsulta por item, e uma palavra curta casa com milhares.
        linhas = _fetch(f"""
            SELECT * FROM (
              SELECT v.* FROM (
                SELECT c.CD_PRO_FAT, c.DS_PRO_FAT, c.CD_GRU_PRO, c.SN_PACOTE, c.rk,
                    COALESCE(
                      {tab_convenio},
                      (SELECT VALOR FROM (
                          SELECT v.{coluna_valor} VALOR FROM DBAMV.VAL_PRO v
                            JOIN DBAMV.ITREGRA i ON i.CD_TAB_FAT = v.CD_TAB_FAT
                                                AND i.CD_GRU_PRO = c.CD_GRU_PRO
                            JOIN DBAMV.CON_PLA cp ON cp.CD_REGRA = i.CD_REGRA
                           WHERE cp.CD_CONVENIO = :conv AND v.CD_PRO_FAT = c.CD_PRO_FAT
                             AND v.SN_ATIVO = 'S'
                           ORDER BY v.DT_VIGENCIA DESC NULLS LAST) WHERE ROWNUM = 1)
                    ) VALOR
                  FROM (SELECT * FROM (
                          SELECT p.CD_PRO_FAT, p.DS_PRO_FAT, p.CD_GRU_PRO, p.SN_PACOTE, {rank_nome} rk
                            FROM DBAMV.PRO_FAT p
                           WHERE {onde_tipo} AND NVL(p.SN_ATIVO, 'S') = 'S'
                             AND (p.CD_PRO_FAT LIKE :cod OR {nome})
                           ORDER BY rk, p.DS_PRO_FAT) WHERE ROWNUM <= 300) c
              ) v
              {"WHERE v.VALOR IS NOT NULL" if so_com_valor else ""}
              ORDER BY CASE WHEN v.VALOR IS NULL OR v.VALOR < 0.02 THEN 1 ELSE 0 END, v.rk, TRIM(v.DS_PRO_FAT)
            ) WHERE ROWNUM <= :lim
        """, params)
        return [{"ProcedimentoID": str(r["CD_PRO_FAT"]).strip(),
                 "ProcedimentoNome": r["DS_PRO_FAT"],
                 "Tipo": _tipo_do_item(r["CD_GRU_PRO"], r["SN_PACOTE"]),
                 "Valor": float(r["VALOR"]) if r["VALOR"] is not None else None}
                for r in linhas]

    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT p.CD_PRO_FAT, p.DS_PRO_FAT, p.CD_GRU_PRO, p.SN_PACOTE
              FROM DBAMV.PRO_FAT p
             WHERE {onde_tipo} AND (p.CD_PRO_FAT LIKE :cod OR {nome})
             ORDER BY {rank_nome}, TRIM(p.DS_PRO_FAT)
        ) WHERE ROWNUM <= :lim
    """, params)
    return [{"ProcedimentoID": str(r["CD_PRO_FAT"]).strip(),
             "ProcedimentoNome": r["DS_PRO_FAT"],
             "Tipo": _tipo_do_item(r["CD_GRU_PRO"], r["SN_PACOTE"])} for r in linhas]
