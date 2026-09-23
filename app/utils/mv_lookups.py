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
    """Pacientes por NOME ou CPF. Só os ativos (TP_SITUACAO='N').

    Se o termo for 11 dígitos, busca por CPF (exato) — o caminho da checagem de
    duplicidade. Caso contrário, por nome (contém).
    """
    termo = (termo or "").strip()
    if not termo:
        return []

    params = {"lim": limite}
    digitos = so_digitos(termo)
    if len(digitos) == 11:
        where = "p.NR_CPF = :q"
        params["q"] = digitos
    else:
        where = _clausula_palavras("p.NM_PACIENTE", termo, params)

    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT p.CD_PACIENTE, p.NM_PACIENTE, p.NR_CPF, p.DT_NASCIMENTO,
                   p.NR_DDD_CELULAR, p.NR_CELULAR, p.NR_FONE
              FROM DBAMV.PACIENTE p
             WHERE p.TP_SITUACAO = 'N' AND {where}
             ORDER BY p.NM_PACIENTE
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
    return buscar_paciente(cpf)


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
               p.NR_DDD_CELULAR, p.NR_CELULAR, p.NR_DDD_FONE, p.NR_FONE,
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
        "Endereco": endereco,
        "Bairro": r["NM_BAIRRO"] or "",
        "CEP": r["NR_CEP"] or "",
    }


def buscar_medico(termo, limite=10):
    """Médicos ativos (PRESTADOR)."""
    termo = (termo or "").strip()
    if not termo:
        return []
    params = {"lim": limite}
    digitos = so_digitos(termo)
    if digitos and digitos == termo:
        where = "TO_CHAR(CD_PRESTADOR) LIKE :q"
        params["q"] = f"%{termo}%"
    else:
        where = _clausula_palavras("NM_PRESTADOR", termo, params)

    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT CD_PRESTADOR, NM_PRESTADOR, DS_CODIGO_CONSELHO
              FROM DBAMV.PRESTADOR
             WHERE TP_SITUACAO = 'A' AND {where}
             ORDER BY NM_PRESTADOR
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


def buscar_procedimento(termo, limite=12):
    """Procedimentos cirúrgicos/oftalmo do MV (PRO_FAT), por código ou nome."""
    termo = (termo or "").strip()
    if not termo:
        return []
    grupos = ",".join(str(g) for g in GRUPOS_PROCEDIMENTO)
    params = {"lim": limite, "cod": f"%{termo}%"}
    nome = _clausula_palavras("DS_PRO_FAT", termo, params)
    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT CD_PRO_FAT, DS_PRO_FAT
              FROM DBAMV.PRO_FAT
             WHERE CD_GRU_PRO IN ({grupos})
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
GRUPOS_INSUMO = (6, 7, 8, 69, 76, 77, 88)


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
    if tipo in ("procedimento", "honorario", "honorário"):
        # Honorário é o mesmo universo de procedimentos — o que muda é o valor
        # que a tela usa (VL_HONORARIO em vez do total). Fora ficam pacote,
        # OPME e insumo, que não têm honorário médico.
        fora = GRUPOS_OPME + GRUPOS_INSUMO + GRUPOS_PACOTE
        return ("p.CD_GRU_PRO NOT IN (%s) AND NVL(p.SN_PACOTE,'N') <> 'S'"
                % ",".join(str(g) for g in fora))
    return "1 = 1"


def buscar_procedimento_orcamento(termo, cd_convenio=None, limite=20, tipo=None):
    """Itens do orçamento no catálogo do MV (PRO_FAT), por código ou nome.

    Com `cd_convenio`, traz SÓ o que tem valor para aquele convênio (mesma
    precificação de orcamento.preco_convenio: TAB_CONVENIO ou a tabela da regra
    do convênio) e já devolve o Valor. Sem convênio, traz todos, sem valor.

    Com `tipo` ('pacote', 'procedimento', 'honorario', 'opme'), a lista já vem
    recortada — escolher PCT no item não pode oferecer material descartável.

    Em 'honorario' o Valor é o HONORÁRIO médico (VAL_PRO.VL_HONORARIO), que é o
    que alimenta a coluna Porte / Honorário. TAB_CONVENIO fica de fora nesse
    caso: lá está o valor cheio do item, que não é honorário de ninguém.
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

    params = {"lim": limite, "cod": f"%{termo}%"}
    onde_tipo = _onde_tipo(tipo)
    honorario = (tipo or "").strip().lower() in ("honorario", "honorário")

    if conv is not None:
        params["conv"] = conv
        nome = _clausula_palavras("p.DS_PRO_FAT", termo, params)
        coluna_valor = "VL_HONORARIO" if honorario else "VL_TOTAL"
        tab_convenio = "NULL" if honorario else """
                      (SELECT VL_TAB_CONVENIO FROM (
                          SELECT VL_TAB_CONVENIO FROM DBAMV.TAB_CONVENIO
                           WHERE CD_CONVENIO = :conv AND CD_PRO_FAT = p.CD_PRO_FAT
                             AND SN_ATIVO = 'S'
                           ORDER BY DT_VIGENCIA DESC NULLS LAST) WHERE ROWNUM = 1)"""
        linhas = _fetch(f"""
            SELECT * FROM (
                SELECT p.CD_PRO_FAT, p.DS_PRO_FAT,
                    COALESCE(
                      {tab_convenio},
                      (SELECT VALOR FROM (
                          SELECT v.{coluna_valor} VALOR FROM DBAMV.VAL_PRO v
                            JOIN DBAMV.ITREGRA i ON i.CD_TAB_FAT = v.CD_TAB_FAT
                                                AND i.CD_GRU_PRO = p.CD_GRU_PRO
                            JOIN DBAMV.CON_PLA cp ON cp.CD_REGRA = i.CD_REGRA
                           WHERE cp.CD_CONVENIO = :conv AND v.CD_PRO_FAT = p.CD_PRO_FAT
                             AND v.SN_ATIVO = 'S'
                           ORDER BY v.DT_VIGENCIA DESC NULLS LAST) WHERE ROWNUM = 1)
                    ) VALOR
                  FROM DBAMV.PRO_FAT p
                 WHERE {onde_tipo} AND (p.CD_PRO_FAT LIKE :cod OR {nome})
            ) WHERE VALOR IS NOT NULL AND ROWNUM <= :lim
        """, params)
        return [{"ProcedimentoID": str(r["CD_PRO_FAT"]).strip(),
                 "ProcedimentoNome": r["DS_PRO_FAT"],
                 "Valor": float(r["VALOR"]) if r["VALOR"] is not None else None}
                for r in linhas]

    nome = _clausula_palavras("p.DS_PRO_FAT", termo, params)
    linhas = _fetch(f"""
        SELECT * FROM (
            SELECT p.CD_PRO_FAT, p.DS_PRO_FAT
              FROM DBAMV.PRO_FAT p
             WHERE {onde_tipo} AND (p.CD_PRO_FAT LIKE :cod OR {nome})
             ORDER BY p.DS_PRO_FAT
        ) WHERE ROWNUM <= :lim
    """, params)
    return [{"ProcedimentoID": str(r["CD_PRO_FAT"]).strip(),
             "ProcedimentoNome": r["DS_PRO_FAT"]} for r in linhas]
