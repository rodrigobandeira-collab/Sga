"""
Helpers e utilitários para serviços
"""
from datetime import datetime
from app.utils.database import get_mysql_connection


def formatar_duracao(segundos):
    """Formata segundos em formato legível (dias, horas, minutos)"""
    if not segundos or segundos < 0:
        return "-"
    segundos = int(segundos)
    dias = segundos // 86400
    segundos %= 86400
    horas = segundos // 3600
    segundos %= 3600
    minutos = segundos // 60
    if dias > 0:
        return f"{dias}d {horas}h"
    if horas > 0:
        return f"{horas}h {minutos}min"
    if minutos > 0:
        return f"{minutos}min"
    return f"{segundos}s"


def formatar_espera(segundos):
    """Tempo de espera em escala legível, para o chip dos cards.

    Segundos, minutos, horas e dias — nada acima disso. O formato anterior era
    sempre em horas, e uma solicitação parada há três semanas aparecia como
    "espera 547h", um número que ninguém converte de cabeça. Semanas e meses
    também não entram: a fila é falada em dias ("está parado há 22 dias"), e
    "3sem 1d" obriga a refazer a conta.

        45s · 12min · 5h 20min · 1 dia · 22 dias

    Os minutos só aparecem junto da hora quando existem, para o chip não
    crescer à toa ("5h", e não "5h 0min").
    """
    if segundos is None:
        return "—"
    try:
        segundos = int(segundos)
    except (TypeError, ValueError):
        return "—"
    if segundos < 0:
        return "—"

    MIN, HORA, DIA = 60, 3600, 86400

    if segundos < MIN:
        return f"{segundos}s"
    if segundos < HORA:
        return f"{segundos // MIN}min"
    if segundos < DIA:
        horas, resto = divmod(segundos, HORA)
        minutos = resto // MIN
        return f"{horas}h {minutos}min" if minutos else f"{horas}h"

    dias = segundos // DIA
    return "1 dia" if dias == 1 else f"{dias} dias"


def calcular_duracao_etapas(solicitacao_id, cursor=None):
    """
    Calcula duração atual e total com base no histórico da solicitação.
    Usa cursor já aberto para otimizar desempenho.
    Retorna (duracao_atual, tempo_total).
    """
    should_close = False
    if cursor is None:
        conn = get_mysql_connection()
        cursor = conn.cursor(dictionary=True)
        should_close = True

    cursor.execute("""
        SELECT 
            ash.DataRegistro
        FROM autorizacaostatushistorico ash
        WHERE ash.SolicitacaoID = %s
        ORDER BY ash.Posicao ASC;
    """, (solicitacao_id,))
    etapas = cursor.fetchall()

    duracao_atual = "-"
    tempo_total = "-"

    if etapas:
        data_ultima = etapas[-1]["DataRegistro"]
        if data_ultima:
            duracao_atual = formatar_duracao((datetime.now() - data_ultima).total_seconds())

        data_primeira = etapas[0]["DataRegistro"]
        if data_primeira:
            tempo_total = formatar_duracao((datetime.now() - data_primeira).total_seconds())

    if should_close:
        cursor.close()
        conn.close()

    return duracao_atual, tempo_total


def calcular_duracao_etapas_em_lote(solicitacao_ids, cursor):
    """Mesmo resultado de calcular_duracao_etapas, para várias solicitações de uma vez.

    Chamada por solicitação, aquela função fazia uma query por linha da tela: com
    38 solicitações eram 38 idas ao banco só para descobrir duas datas por
    solicitação. Aqui é uma query só.

    Só a primeira e a última etapa importam (por Posicao), então FIRST_VALUE
    resolve os dois extremos sem trazer o histórico inteiro. Ordenar por Posicao,
    e não por DataRegistro, preserva o comportamento original — as duas podem
    divergir quando um registro é lançado fora de ordem.

    Devolve {solicitacao_id: (duracao_atual, tempo_total)}.
    """
    if not solicitacao_ids:
        return {}

    ids = list(solicitacao_ids)
    ph = ",".join(["%s"] * len(ids))
    cursor.execute(f"""
        SELECT SolicitacaoID, PrimeiraData, UltimaData
          FROM (
            SELECT ash.SolicitacaoID,
                   FIRST_VALUE(ash.DataRegistro)
                       OVER (PARTITION BY ash.SolicitacaoID ORDER BY ash.Posicao ASC)  AS PrimeiraData,
                   FIRST_VALUE(ash.DataRegistro)
                       OVER (PARTITION BY ash.SolicitacaoID ORDER BY ash.Posicao DESC) AS UltimaData,
                   ROW_NUMBER()
                       OVER (PARTITION BY ash.SolicitacaoID ORDER BY ash.Posicao ASC)  AS rn
              FROM autorizacaostatushistorico ash
             WHERE ash.SolicitacaoID IN ({ph})
          ) t
         WHERE t.rn = 1
    """, ids)

    agora = datetime.now()
    resultado = {}
    for linha in cursor.fetchall():
        sid = linha["SolicitacaoID"] if isinstance(linha, dict) else linha[0]
        primeira = linha["PrimeiraData"] if isinstance(linha, dict) else linha[1]
        ultima = linha["UltimaData"] if isinstance(linha, dict) else linha[2]
        seg_espera = (agora - ultima).total_seconds() if ultima else None
        duracao_atual = formatar_duracao(seg_espera) if ultima else "-"
        tempo_total = formatar_duracao((agora - primeira).total_seconds()) if primeira else "-"
        # O terceiro item é a espera em horas. O handoff pede o cálculo de
        # urgência no servidor (PADROES.md §6), e para isso o Jinja precisa de
        # número, não do texto "1h 10min".
        horas = round(seg_espera / 3600, 1) if seg_espera is not None else None
        resultado[sid] = (duracao_atual, tempo_total, horas)

    # Sem histórico devolve os mesmos "-" da função original.
    for sid in ids:
        resultado.setdefault(sid, ("-", "-", None))
    return resultado


def contar_comentarios_em_lote(status_historico_ids, cursor):
    """Quantos comentários cada StatusHistoricoID tem, numa query só.

    Substitui o COUNT(*) por linha que a tela de solicitações fazia em laço.
    Devolve {status_historico_id: qtd}, com 0 para quem não tem comentário.
    """
    ids = [i for i in status_historico_ids if i is not None]
    if not ids:
        return {}

    ph = ",".join(["%s"] * len(ids))
    cursor.execute(f"""
        SELECT StatusHistoricoID, COUNT(*) AS qtd
          FROM statuscomentario
         WHERE StatusHistoricoID IN ({ph})
         GROUP BY StatusHistoricoID
    """, ids)

    contagem = {}
    for linha in cursor.fetchall():
        chave = linha["StatusHistoricoID"] if isinstance(linha, dict) else linha[0]
        contagem[chave] = linha["qtd"] if isinstance(linha, dict) else linha[1]
    for i in ids:
        contagem.setdefault(i, 0)
    return contagem


def formatar_segundos(segundos):
    """Formata segundos em formato legível otimizado"""
    if segundos is None or (isinstance(segundos, (int, float)) and segundos < 0):
        return "-"
    segundos = int(segundos)
    if segundos == 0:
        return "0s"
    dias = segundos // 86400
    segundos %= 86400
    horas = segundos // 3600
    segundos %= 3600
    minutos = segundos // 60
    segundos %= 60

    partes = []
    if dias > 0:
        partes.append(f"{dias}d")
    if horas > 0:
        partes.append(f"{horas}h")
    if minutos > 0:
        partes.append(f"{minutos}m")
    if not partes and segundos > 0:
        return f"{segundos}s"
    if not partes:
        return "0s"
    if dias == 0 and horas == 0 and minutos > 0:
        partes.append(f"{segundos}s" if segundos > 0 else "0s")
    return " ".join(partes[:2])


def formatar_telefone(valor):
    """Telefone no formato usado no Brasil, a partir do que estiver gravado.

        81992264980   ->  (81) 99226-4980
        8199226498    ->  (81) 9226-4980
        vazio         ->  "—"

    Só formata 10 ou 11 dígitos. Qualquer outra quantidade volta como veio: há
    registros com 12 dígitos na base (erro de digitação ou DDI), e enfiá-los à
    força num molde de DDD esconderia o defeito em vez de mostrá-lo.
    """
    if not valor:
        return "—"
    digitos = "".join(ch for ch in str(valor) if ch.isdigit())
    if len(digitos) == 11:
        return f"({digitos[:2]}) {digitos[2:7]}-{digitos[7:]}"
    if len(digitos) == 10:
        return f"({digitos[:2]}) {digitos[2:6]}-{digitos[6:]}"
    return str(valor)
