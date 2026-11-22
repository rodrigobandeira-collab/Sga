"""Espelho local do catálogo de OPME que tem preço no convênio do orçamento.

POR QUE
-------
Buscar OPME direto no MV custa uma VARREDURA da PRO_FAT inteira: 256.736 itens
nos grupos de material especial, filtrados por `DS_PRO_FAT LIKE '%termo%'`. Não
há índice em DS_PRO_FAT — e um LIKE que começa com % não usaria índice nenhum
de todo jeito. Medido em produção:

    "LENTE"          0,2s   (o Oracle para cedo: acha o limite e desiste)
    "LENTE CLAREON"  6,9s   (só 11 têm preço — varre os 256 mil até o fim)
    "LENTE HOYA"     6,8s   (3 resultados — idem)
    COUNT(*) do grupo 3,5s  (o piso de qualquer consulta nessa tabela)

O padrão é cruel ao contrário do que parece: quanto mais ESPECÍFICA a busca,
mais lenta ela fica. Digitar a marca da lente — exatamente o que alguém faz
quando sabe o que quer — é o caso pior.

E o Oracle está varrendo 256 mil linhas para devolver, no fim, um punhado:
o universo inteiro de OPME COM PREÇO no convênio particular é de 78 itens. A
varredura é 3.300 vezes maior que a resposta.

ENTÃO
-----
Os 78 vêm para cá uma vez (consulta de conjunto, ~3s) e a busca passa a ser
local, em milissegundos. O preço continua sendo o do MV — este arquivo não
calcula nada, só guarda o que o MV respondeu e quando.

O espelho NÃO é a verdade: se ele estiver vazio para o convênio pedido, quem
chama volta para o MV ao vivo (mv_lookups.buscar_procedimento_orcamento). Um
espelho que ainda não foi preenchido não pode fazer a tela dizer que o catálogo
está vazio.
"""

from datetime import datetime, timedelta

from app.utils.database import get_mysql_connection
from app.utils.esquema import uma_vez

# De quanto em quanto tempo vale a pena reperguntar ao MV. Preço de OPME muda
# por negociação, não por hora: um dia é folgado, e o botão "Atualizar agora"
# resolve o dia em que mudar.
VALIDADE_HORAS = 24

DDL = """
CREATE TABLE IF NOT EXISTS catalogo_opme (
    ConvenioCod   INT(11)       NOT NULL,
    CodigoMV      VARCHAR(20)   NOT NULL,
    Descricao     VARCHAR(255)  NULL,
    Valor         DECIMAL(14,2) NULL,
    AtualizadoEm  DATETIME      NOT NULL,
    PRIMARY KEY (ConvenioCod, CodigoMV),
    KEY idx_descricao (Descricao)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


def garantir_tabela(cur=None):
    # Uma vez por processo: a busca chama isto a cada tecla digitada.
    if not uma_vez("catalogo_opme"):
        return
    if cur is not None:
        cur.execute(DDL)
        return
    conn = get_mysql_connection()
    c = conn.cursor()
    try:
        c.execute(DDL)
        conn.commit()
    finally:
        c.close(); conn.close()


# ---------------------------------------------------------------- leitura

def buscar(termo, cd_convenio, limite=50):
    """Itens do espelho por código ou nome. [] quando o espelho não tem nada.

    Mesma regra de palavras da busca do MV: cada palavra digitada pode aparecer
    em qualquer ordem e posição. Aqui isso custa nada — são 78 linhas.
    """
    termo = (termo or "").strip()
    if not termo or cd_convenio in (None, "", "0"):
        return []
    try:
        conv = int(cd_convenio)
    except (TypeError, ValueError):
        return []

    onde = ["ConvenioCod = %s"]
    par = [conv]
    palavras = [p for p in termo.split() if p]
    ou = ["CodigoMV LIKE %s"]
    par_ou = [f"%{termo}%"]
    if palavras:
        ou.append("(" + " AND ".join(["Descricao LIKE %s"] * len(palavras)) + ")")
        par_ou += [f"%{p}%" for p in palavras]
    onde.append("(" + " OR ".join(ou) + ")")
    par += par_ou

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        garantir_tabela(cur)
        cur.execute(f"""SELECT CodigoMV, Descricao, Valor FROM catalogo_opme
                         WHERE {' AND '.join(onde)}
                         ORDER BY Descricao LIMIT %s""", par + [int(limite)])
        return [{"ProcedimentoID": r["CodigoMV"],
                 "ProcedimentoNome": r["Descricao"],
                 "Valor": float(r["Valor"]) if r["Valor"] is not None else None}
                for r in cur.fetchall()]
    except Exception as e:
        print(f"[CATALOGO_OPME] busca local falhou ({e}); segue pelo MV.")
        return []
    finally:
        cur.close(); conn.close()


def estado(cd_convenio):
    """(quantos, quando) do espelho deste convênio. (0, None) quando vazio."""
    try:
        conv = int(cd_convenio)
    except (TypeError, ValueError):
        return 0, None
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        garantir_tabela(cur)
        cur.execute("""SELECT COUNT(*), MAX(AtualizadoEm) FROM catalogo_opme
                        WHERE ConvenioCod = %s""", (conv,))
        n, quando = cur.fetchone()
        return int(n or 0), quando
    except Exception as e:
        print(f"[CATALOGO_OPME] estado: {e}")
        return 0, None
    finally:
        cur.close(); conn.close()


def vencido(cd_convenio):
    n, quando = estado(cd_convenio)
    if not n or not quando:
        return True
    return quando < datetime.now() - timedelta(hours=VALIDADE_HORAS)


# ---------------------------------------------------------------- escrita

def sincronizar(cd_convenio):
    """Relê do MV os OPME com preço neste convênio. Devolve (quantos, erro).

    Duas consultas, as duas de CONJUNTO: primeiro QUAIS itens têm preço (EXISTS,
    ~3s), depois QUANTO custam, pelos códigos achados (rápido, é a chave da
    tabela). A versão linha-a-linha da mesma pergunta — subconsulta de preço em
    cada uma das 256 mil — é o que levava minutos.
    """
    from app.utils.mv_lookups import _fetch, _onde_tipo

    try:
        conv = int(cd_convenio)
    except (TypeError, ValueError):
        return 0, "Convênio inválido."

    onde_opme = _onde_tipo("opme")
    try:
        linhas = _fetch(f"""
            SELECT p.CD_PRO_FAT, p.DS_PRO_FAT, p.CD_GRU_PRO
              FROM DBAMV.PRO_FAT p
             WHERE {onde_opme} AND (
               EXISTS (SELECT 1 FROM DBAMV.TAB_CONVENIO t
                        WHERE t.CD_CONVENIO = :conv AND t.SN_ATIVO = 'S'
                          AND t.CD_PRO_FAT = p.CD_PRO_FAT)
               OR EXISTS (SELECT 1 FROM DBAMV.VAL_PRO v
                            JOIN DBAMV.ITREGRA i ON i.CD_TAB_FAT = v.CD_TAB_FAT
                                                AND i.CD_GRU_PRO = p.CD_GRU_PRO
                            JOIN DBAMV.CON_PLA cp ON cp.CD_REGRA = i.CD_REGRA
                           WHERE cp.CD_CONVENIO = :conv AND v.SN_ATIVO = 'S'
                             AND v.CD_PRO_FAT = p.CD_PRO_FAT))
        """, {"conv": conv})
    except Exception as e:
        return 0, f"Falha ao ler o catálogo no MV: {str(e).splitlines()[0]}"

    if not linhas:
        return 0, None

    precos = {}
    # Em blocos: a lista de binds tem teto no Oracle (1000), e o bloco menor
    # ainda deixa a consulta rápida.
    codigos = [str(l["CD_PRO_FAT"]).strip() for l in linhas]
    for i in range(0, len(codigos), 200):
        lote = codigos[i:i + 200]
        marcas = ",".join(f":c{j}" for j in range(len(lote)))
        par = {f"c{j}": v for j, v in enumerate(lote)}
        par["conv"] = conv
        try:
            for r in _fetch(f"""
                SELECT p.CD_PRO_FAT, COALESCE(
                  (SELECT VL_TAB_CONVENIO FROM (
                      SELECT VL_TAB_CONVENIO FROM DBAMV.TAB_CONVENIO
                       WHERE CD_CONVENIO = :conv AND CD_PRO_FAT = p.CD_PRO_FAT
                         AND SN_ATIVO = 'S'
                       ORDER BY DT_VIGENCIA DESC NULLS LAST) WHERE ROWNUM = 1),
                  (SELECT VALOR FROM (
                      SELECT v.VL_TOTAL VALOR FROM DBAMV.VAL_PRO v
                        JOIN DBAMV.ITREGRA i ON i.CD_TAB_FAT = v.CD_TAB_FAT
                                            AND i.CD_GRU_PRO = p.CD_GRU_PRO
                        JOIN DBAMV.CON_PLA cp ON cp.CD_REGRA = i.CD_REGRA
                       WHERE cp.CD_CONVENIO = :conv AND v.CD_PRO_FAT = p.CD_PRO_FAT
                         AND v.SN_ATIVO = 'S'
                       ORDER BY v.DT_VIGENCIA DESC NULLS LAST) WHERE ROWNUM = 1)
                ) VALOR
                  FROM DBAMV.PRO_FAT p WHERE p.CD_PRO_FAT IN ({marcas})
            """, par):
                if r["VALOR"] is not None:
                    precos[str(r["CD_PRO_FAT"]).strip()] = float(r["VALOR"])
        except Exception as e:
            return 0, f"Falha ao ler os preços no MV: {str(e).splitlines()[0]}"

    agora = datetime.now()
    dados = [(conv, str(l["CD_PRO_FAT"]).strip(),
              (l["DS_PRO_FAT"] or "")[:255],
              precos.get(str(l["CD_PRO_FAT"]).strip()), agora)
             for l in linhas
             if str(l["CD_PRO_FAT"]).strip() in precos]

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        garantir_tabela(cur)
        # Troca o conjunto inteiro numa transação: o espelho nunca fica meio
        # velho e meio novo, e item que deixou de ter preço some de verdade.
        cur.execute("DELETE FROM catalogo_opme WHERE ConvenioCod = %s", (conv,))
        if dados:
            cur.executemany("""INSERT INTO catalogo_opme
                    (ConvenioCod, CodigoMV, Descricao, Valor, AtualizadoEm)
                    VALUES (%s, %s, %s, %s, %s)""", dados)
        conn.commit()
        return len(dados), None
    except Exception as e:
        conn.rollback()
        return 0, f"Falha ao gravar o espelho: {e}"
    finally:
        cur.close(); conn.close()
