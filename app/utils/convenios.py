"""Quais convênios trazem solicitações para o sistema.

A equipe escolhe, em Configurações › Convênios, de quais convênios as
solicitações devem aparecer. Quem fica de fora some das filas — de exames e de
cirurgias — sem que nada seja apagado: é filtro de exibição, não exclusão.
Religar o convênio faz tudo voltar na hora.

A escolha vive em convenios.TrazerSolicitacoes, e NÃO em convenios.Ativo:
Ativo espelha SN_ATIVO do MV e é reescrito a cada sincronização.

O filtro sai como SQL pronto, com os códigos embutidos como números, para poder
ser concatenado em qualquer WHERE sem mexer na lista de parâmetros daquela
consulta — são dezenas de pontos de chamada, cada um com params montados de um
jeito. Os códigos vêm da nossa própria tabela e passam por int(): não há texto
de usuário no caminho.

Com todos os convênios marcados (o estado inicial) o filtro é string vazia —
nenhuma consulta muda enquanto ninguém desmarcar nada.
"""
from flask import g

from app.utils.database import get_mysql_connection


def convenios_ocultos():
    """Códigos dos convênios desmarcados. Uma consulta por request."""
    if "convenios_ocultos" in g:
        return g.convenios_ocultos

    codigos = []
    conn = cur = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor()
        cur.execute("SELECT ConvenioCod FROM convenios WHERE TrazerSolicitacoes = 0")
        codigos = [int(r[0]) for r in cur.fetchall() if r[0] is not None]
    except Exception as e:
        # Sem a coluna (script ainda não aplicado) ou banco fora: não esconde
        # nada. Falhar para "mostra tudo" é o lado seguro — o outro lado
        # esvaziaria as telas.
        print(f"[CONVENIOS] Não foi possível ler a configuração: {e}")
        codigos = []
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

    g.convenios_ocultos = codigos
    return codigos


def filtro_sql(alias="s", coluna="ConvenioCod"):
    """Trecho ` AND (...)` para colar no WHERE, ou '' se não há o que esconder.

    O ramo IS NULL é proposital: `ConvenioCod NOT IN (...)` é NULL — e portanto
    falso — quando o convênio não está preenchido, e a solicitação sumiria da
    tela sem ninguém ter pedido isso.
    """
    ocultos = convenios_ocultos()
    # Fluxo SUS do Geral (app/utils/fluxo_sus.py): os convênios SUS ficam ocultos
    # nas outras filas, mas são a razão de ser desta tela.
    if g.get("aut_sus"):
        ocultos = [c for c in ocultos if c not in (1, 2, 37)]
    if not ocultos:
        return ""
    lista = ", ".join(str(c) for c in ocultos)
    campo = f"{alias}.{coluna}" if alias else coluna
    return f" AND ({campo} IS NULL OR {campo} NOT IN ({lista}))"
