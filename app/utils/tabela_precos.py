"""Tabela de preços do orçamento — a lista fechada de procedimentos da casa.

Antes, o item do orçamento buscava no catálogo inteiro do MV (PRO_FAT, 379 mil
linhas). Isso oferecia procedimento que a casa não vende e preço que não é o
praticado. A regra passou a ser: PACOTE, PROCEDIMENTO e HONORÁRIO saem DESTA
tabela; só OPME continua vindo do MV, por nome, porque material especial é um
catálogo vivo de 256 mil itens que ninguém mantém à mão.

A tabela é carregada da planilha da diretoria (scripts/importar_tabela_precos.py).
Cada linha traz os DOIS lados do pacote, como a planilha organiza:

    CodigoMV / ValorHospital            o pacote hospitalar no MV
    CodigoHonorarioMV / ValorHonorario  o pacote de honorário médico

Por isso escolher um PCT preenche o valor unitário E o porte/honorário de uma
vez: é assim que o preço é composto. Dez linhas ainda estão com o honorário
marcado "criar" na planilha — elas entram com o valor e sem código, e a busca
avisa, em vez de sumirem da lista.

Há mais de uma tabela na mesma lista, separadas pela coluna Tabela: a GERAL
(planilha da diretoria) e as tabelas particulares de médico, como a do
DR. RUBEM LIMA (scripts/importar_tabela_medico.py). Recarregar uma não mexe nas
outras — antes a carga apagava a lista inteira.
"""
from datetime import datetime

from app.utils.database import get_mysql_connection

_TABELA_PRONTA = False
TABELA_GERAL = "GERAL"
# Taxas de sala para médico/paciente externo (particular): tipo de item próprio
# no orçamento ("Taxa de sala"), fora da busca de pacote/procedimento.
TABELA_TAXA_SALA = "TAXA DE SALA - MÉDICO EXTERNO"


def garantir_tabela():
    global _TABELA_PRONTA
    if _TABELA_PRONTA:
        return
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS orcamento_precos (
                PrecoID           INT AUTO_INCREMENT PRIMARY KEY,
                CodigoMV          VARCHAR(20) NOT NULL,
                Tuss              VARCHAR(20) NULL,
                Descricao         VARCHAR(255) NOT NULL,
                DescricaoTuss     VARCHAR(255) NULL,
                ValorHospital     DECIMAL(12,2) NOT NULL DEFAULT 0,
                CodigoHonorarioMV VARCHAR(20) NULL,
                ValorHonorario    DECIMAL(12,2) NOT NULL DEFAULT 0,
                ValorTotal        DECIMAL(12,2) NOT NULL DEFAULT 0,
                Observacao        VARCHAR(120) NULL,
                Ativo             TINYINT(1) NOT NULL DEFAULT 1,
                Origem            VARCHAR(120) NULL,
                Tabela            VARCHAR(60) NOT NULL DEFAULT 'GERAL',
                AtualizadoEm      DATETIME NOT NULL,
                UNIQUE KEY uq_codigo_mv (CodigoMV),
                INDEX idx_descricao (Descricao),
                INDEX idx_honorario (CodigoHonorarioMV)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("SHOW COLUMNS FROM orcamento_precos LIKE 'Tabela'")
        if not cur.fetchall():
            cur.execute("ALTER TABLE orcamento_precos "
                        "ADD COLUMN Tabela VARCHAR(60) NOT NULL DEFAULT 'GERAL' AFTER Origem, "
                        "ADD INDEX idx_tabela (Tabela)")
        conn.commit()
        _TABELA_PRONTA = True
    except Exception as e:
        conn.rollback()
        print(f"[TABELA_PRECOS] {e}")
    finally:
        cur.close()
        conn.close()


def substituir(linhas, origem=None, tabela=TABELA_GERAL):
    """Recarrega UMA tabela (GERAL ou a de um médico) a partir da planilha.
    (gravadas, erro).

    Substitui em vez de acrescentar: a planilha é a versão vigente, e preço
    antigo que sobrasse voltaria a ser oferecido no orçamento. O que sai de
    circulação some da busca; o que já foi orçado continua gravado no MV.
    As outras tabelas ficam como estão.
    """
    garantir_tabela()
    conn = get_mysql_connection()
    cur = conn.cursor()
    agora = datetime.now()
    try:
        cur.execute("DELETE FROM orcamento_precos WHERE Tabela = %s", (tabela,))
        # O código do MV é único na lista toda: se ele já está em OUTRA tabela,
        # gravar daria erro no meio — melhor recusar dizendo qual.
        codigos = [l["codigo"] for l in linhas]
        if codigos:
            cur.execute(f"""SELECT CodigoMV, Tabela FROM orcamento_precos
                             WHERE CodigoMV IN ({', '.join(['%s'] * len(codigos))})""", codigos)
            repetidos = cur.fetchall()
            if repetidos:
                conn.rollback()
                return 0, ("Código já está em outra tabela: "
                           + ", ".join(f"{c} ({t})" for c, t in repetidos))
        cur.executemany("""
            INSERT INTO orcamento_precos
                (CodigoMV, Tuss, Descricao, DescricaoTuss, ValorHospital,
                 CodigoHonorarioMV, ValorHonorario, ValorTotal, Observacao,
                 Ativo, Origem, Tabela, AtualizadoEm)
            VALUES (%(codigo)s, %(tuss)s, %(descricao)s, %(descricao_tuss)s,
                    %(valor_hospital)s, %(codigo_honorario)s, %(valor_honorario)s,
                    %(valor_total)s, %(observacao)s, 1, %(origem)s, %(tabela)s, %(quando)s)
        """, [dict(l, origem=origem, tabela=tabela, quando=agora) for l in linhas])
        conn.commit()
        return cur.rowcount, None
    except Exception as e:
        conn.rollback()
        return 0, f"Falha ao gravar a tabela de preços: {str(e).splitlines()[0]}"
    finally:
        cur.close()
        conn.close()


def _como_item(r, tipo):
    """Uma linha da tabela no formato que o autocomplete do orçamento espera.

    Em PACOTE/PROCEDIMENTO o código gravado é o do pacote hospitalar e o valor
    é o dele, com o honorário indo junto para a coluna de porte. Em HONORÁRIO
    o código é o do pacote de honorário — é ele que o MV precisa receber.
    """
    if tipo == "honorario":
        return {"ProcedimentoID": r["CodigoHonorarioMV"],
                "ProcedimentoNome": r["Descricao"],
                "Valor": float(r["ValorHonorario"] or 0),
                "Porte": None,
                "Aviso": None}
    return {"ProcedimentoID": r["CodigoMV"],
            "ProcedimentoNome": r["Descricao"],
            "Valor": float(r["ValorHospital"] or 0),
            # O porte já vem junto: o pacote da casa é hospital + honorário.
            "Porte": float(r["ValorHonorario"] or 0) or None,
            "Aviso": r["Observacao"] or None}


def buscar(termo, tipo="pacote", limite=20):
    """Itens da tabela de preços por código ou nome (palavras em qualquer ordem).

    `tipo` 'honorario' devolve só as linhas que já têm código de honorário no
    MV — sem código, o item não teria como ser gravado no orçamento.
    """
    garantir_tabela()
    termo = (termo or "").strip()
    if not termo:
        return []
    tipo = (tipo or "pacote").strip().lower()

    onde = ["Ativo = 1"]
    params = []
    if tipo == "taxa":
        onde.append("Tabela = %s")
        params.append(TABELA_TAXA_SALA)
    else:
        onde.append("Tabela <> %s")
        params.append(TABELA_TAXA_SALA)
    if tipo == "honorario":
        onde.append("CodigoHonorarioMV IS NOT NULL AND CodigoHonorarioMV <> ''")

    # Cada palavra digitada pode aparecer em qualquer ordem, como na busca do MV:
    # "catarata faco" acha "PCT FACO + CATARATA".
    palavras = [p for p in termo.split() if p]
    for p in palavras:
        onde.append("(Descricao LIKE %s OR DescricaoTuss LIKE %s "
                    "OR CodigoMV LIKE %s OR CodigoHonorarioMV LIKE %s)")
        params += [f"%{p}%"] * 4

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(f"""SELECT * FROM orcamento_precos
                         WHERE {' AND '.join(onde)}
                         ORDER BY Descricao LIMIT %s""", params + [int(limite)])
        return [_como_item(r, tipo) for r in cur.fetchall()]
    finally:
        cur.close()
        conn.close()


def listar(limite=500):
    garantir_tabela()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""SELECT * FROM orcamento_precos WHERE Ativo = 1
                        ORDER BY Descricao LIMIT %s""", (int(limite),))
        return cur.fetchall()
    finally:
        cur.close()
        conn.close()


def quantos():
    garantir_tabela()
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM orcamento_precos WHERE Ativo = 1")
        return cur.fetchone()[0]
    finally:
        cur.close()
        conn.close()
