"""Gera as agendas dos equipamentos de oftalmologia no MV, pela rotina oficial.

Chama DBAMV.PKG_SCMA_M_GERA_AGENDA.FNC_GERA_AGENDA — a mesma função que a tela
do MV usa — uma vez por escala, registrando o processo em GERACAO_AGENDA /
IT_GERACAO_AGENDA como a tela faz.

Três detalhes que só aparecem lendo o código da função, e sem os quais ela
devolve "não será gerada nenhuma agenda":

1. É preciso PKG_MV2000.ATRIBUI_EMPRESA antes: a checagem de permissão do
   usuário no setor compara SETOR.CD_MULTI_EMPRESA com a empresa da sessão.
2. O usuário informado precisa ter o setor em USUARIO_SETOR.
3. Os parâmetros P_CHK_<dia> NÃO são 'S'/'N': a consulta compara
   TO_CHAR(data,'D') com eles, então recebem o NÚMERO do dia (1=domingo a
   7=sábado) no dia habilitado.

Uso (período e recursos no topo do arquivo):
    export LD_LIBRARY_PATH=".../instantclient_23_26"
    .venv/bin/python scripts/gerar_agendas_equipamentos.py [--piloto]
"""
import datetime
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from dotenv import load_dotenv

load_dotenv(BASE / ".env")

import oracledb  # noqa: E402

from conexao_mv import get_mv_connection  # noqa: E402

DT_INICIO = datetime.date(2026, 10, 1)
DT_FIM = datetime.date(2026, 10, 31)
SETOR, EMPRESA, PRESTADOR = 77, 1, None   # sem prestador: a agenda é do aparelho
USUARIO = "SGA"   # usuário de integração criado no MV (copiado de RB000269)
RECURSO_INI, RECURSO_FIM = 18, 27
# 'S' refaz agendas já geradas destes mesmos recursos (só as sem paciente).
# Vale porque a agenda dinâmica montava posições de 5 min, ignorando a grade da
# escala; com ela desligada o MV usa ESCALA_CENTRAL_HORARIO, que é a capacidade real.
SOBREPOR = "S"
# TP_DIA_SEMANA do MV é o mesmo TO_CHAR(data,'D'): 1=domingo ... 7=sábado.
POSICAO_DIA = {1: 6, 2: 0, 3: 1, 4: 2, 5: 3, 6: 4, 7: 5}   # dia -> índice em p_chk_*


def gerar(cur, escala, recurso, dia):
    cur.execute("SELECT DBAMV.SEQ_GERACAO_AGENDA.NEXTVAL FROM DUAL")
    ger = cur.fetchone()[0]
    cur.execute("SELECT DBAMV.SEQ_IT_GERACAO_AGENDA.NEXTVAL FROM DUAL")
    itg = cur.fetchone()[0]
    flags_tela = ["N"] * 7                      # domingo..sábado, no registro do processo
    flags_tela[dia - 1] = "S"
    cur.execute("""INSERT INTO DBAMV.GERACAO_AGENDA
        (CD_GERACAO_AGENDA, CD_ESCALA, TP_AGENDA, TP_PERIODO, DT_LIBERACAO, DT_INICIO, DT_FIM,
         SN_OPERA_DOMINGO, SN_OPERA_SEGUNDA, SN_OPERA_TERCA, SN_OPERA_QUARTA, SN_OPERA_QUINTA,
         SN_OPERA_SEXTA, SN_OPERA_SABADO, CD_PRESTADOR, CD_RECURSO_CENTRAL, CD_SETOR,
         SN_SOBREPOR_AGENDAS, CD_USUARIO, DT_GERACAO_AGENDA, CD_MULTI_EMPRESA)
        VALUES (:g, :e, 'I', 'S', TRUNC(SYSDATE), :di, :df,
                :d0, :d1, :d2, :d3, :d4, :d5, :d6, :p, :r, :s, :sob, :u, SYSDATE, :m)""",
        g=ger, e=escala, di=DT_INICIO, df=DT_FIM, p=PRESTADOR, r=recurso, s=SETOR,
        sob=SOBREPOR, u=USUARIO, m=EMPRESA, **{f"d{i}": v for i, v in enumerate(flags_tela)})
    cur.execute("""INSERT INTO DBAMV.IT_GERACAO_AGENDA
        (CD_GERACAO_AGENDA, CD_IT_GERACAO_AGENDA, DT_INICIO, DT_FIM, TP_STATUS, DT_INI_PROC_GERACAO)
        VALUES (:g, :i, :di, :df, 'I', SYSDATE)""", g=ger, i=itg, di=DT_INICIO, df=DT_FIM)

    # p_chk_segunda..sabado + domingo, com o NÚMERO do dia no habilitado
    chk = ["N"] * 7
    chk[POSICAO_DIA[dia]] = str(dia)
    msg = cur.var(oracledb.STRING, 4000)
    ret = cur.callfunc("DBAMV.PKG_SCMA_M_GERA_AGENDA.FNC_GERA_AGENDA", oracledb.NUMBER,
        ["I", escala, PRESTADOR, 1, recurso, SETOR, None, None,
         chk[0], chk[1], chk[2], chk[3], chk[4], chk[5], chk[6],
         EMPRESA, DT_INICIO, DT_FIM, datetime.date.today(), SOBREPOR, USUARIO, msg, itg, ger, "S"])
    texto = (msg.getvalue() or "").encode("latin1", "ignore").decode("utf-8", "ignore")
    return ret, texto


def main():
    piloto = "--piloto" in sys.argv
    con = get_mv_connection()
    cur = con.cursor()
    cur.callproc("DBAMV.PKG_MV2000.ATRIBUI_EMPRESA", [EMPRESA])

    cur.execute("""SELECT CD_ESCALA_CENTRAL, CD_RECURSO_CENTRAL, TP_DIA_SEMANA,
                          TO_CHAR(HR_INICIO,'HH24:MI')
                     FROM DBAMV.ESCALA_CENTRAL
                    WHERE CD_RECURSO_CENTRAL BETWEEN :a AND :b AND SN_ATIVO = 'S'
                    ORDER BY CD_RECURSO_CENTRAL, TP_DIA_SEMANA, HR_INICIO""",
                a=RECURSO_INI, b=RECURSO_FIM)
    escalas = cur.fetchall()

    # Retomada: cada escala leva ~35 s, e as 120 não cabem numa execução só. O
    # que já foi gerado hoje por este usuário fica de fora, para a próxima
    # rodada continuar de onde parou em vez de refazer tudo.
    cur.execute("""SELECT DISTINCT CD_ESCALA FROM DBAMV.GERACAO_AGENDA
                    WHERE CD_USUARIO = :u AND DT_GERACAO_AGENDA >= TRUNC(SYSDATE)""", u=USUARIO)
    feitas = {r[0] for r in cur.fetchall()}
    if "--refazer" not in sys.argv and feitas:
        antes = len(escalas)
        escalas = [e for e in escalas if e[0] not in feitas]
        print(f"escalas já geradas hoje: {antes - len(escalas)}")
    if piloto:
        escalas = escalas[:1]
    print(f"escalas a gerar: {len(escalas)} | período {DT_INICIO:%d/%m/%Y} a {DT_FIM:%d/%m/%Y}")

    ok = falha = 0
    for esc, rec, dia, hi in escalas:
        ret, texto = gerar(cur, esc, rec, dia)
        if ret == 1:          # 1 = concluído com sucesso; 3 = nada gerado; 2 = erro
            ok += 1
        else:
            falha += 1
            print(f"  escala {esc} (recurso {rec}, dia {dia}, {hi}): ret={ret} {texto[:90]}")
        con.commit()
    print(f"geradas: {ok} | com aviso: {falha}")

    cur.execute("""SELECT a.CD_RECURSO_CENTRAL, COUNT(DISTINCT a.CD_AGENDA_CENTRAL),
                          COUNT(i.CD_IT_AGENDA_CENTRAL),
                          MIN(TO_CHAR(a.DT_AGENDA,'DD/MM')), MAX(TO_CHAR(a.DT_AGENDA,'DD/MM'))
                     FROM DBAMV.AGENDA_CENTRAL a
                     LEFT JOIN DBAMV.IT_AGENDA_CENTRAL i ON i.CD_AGENDA_CENTRAL = a.CD_AGENDA_CENTRAL
                    WHERE a.CD_RECURSO_CENTRAL BETWEEN :a AND :b
                    GROUP BY a.CD_RECURSO_CENTRAL ORDER BY 1""", a=RECURSO_INI, b=RECURSO_FIM)
    for r in cur.fetchall():
        print(f"  recurso {r[0]:>2}: {r[1]:>3} dias · {r[2]:>5} horários · {r[3]} a {r[4]}")
    cur.close()
    con.close()


if __name__ == "__main__":
    main()
