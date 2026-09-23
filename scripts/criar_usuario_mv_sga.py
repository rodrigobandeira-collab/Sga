"""Cria no MV o usuário SGA, copiando o perfil de RODRIGO BANDEIRA (RB000269).

Para que serve: a geração de agenda grava AGENDA_CENTRAL.CD_USUARIO, que tem
chave estrangeira para DBASGU.USUARIOS. O rótulo "INTEGRACAO" que o SGC usa em
outras gravações não existe lá, então a geração falha. Este usuário é o autor
das agendas criadas pela integração.

O que copia do molde: privilégios, flags de comportamento, setores
(USUARIO_SETOR), unidade de atendimento, processos (PROCESSOS_USUARIOS) e as
configurações de setor por sistema.

O que NÃO copia, de propósito:
  senha e senha de integração — o SGA nasce sem login válido (CD_SENHA
      '*SEM-LOGIN*'); se alguém precisar entrar com ele, defina a senha pela
      tela do MV. Copiar o hash do Rodrigo daria a quem sabe a senha dele uma
      segunda conta, com outro nome nos registros de auditoria;
  CPF, matrícula, crachá, identificador, telefone, e-mail e prestador — são
      dados de uma pessoa, e o SGA não é uma pessoa.

Uso:
    export LD_LIBRARY_PATH=".../instantclient_23_26"
    .venv/bin/python scripts/criar_usuario_mv_sga.py
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from dotenv import load_dotenv

load_dotenv(BASE / ".env")

from conexao_mv import get_mv_connection  # noqa: E402

MOLDE = "RB000269"
NOVO = "SGA"
NOME = "SGA"   # nome exibido; o cadastro é de integração, não de pessoa
SEM_LOGIN = "*SEM-LOGIN*"

# Os nomes são os reais da tabela: CPF (não NR_CPF) tem chave única, então
# copiá-lo faz o INSERT falhar — e, pior, criaria duas contas com o mesmo CPF.
NAO_COPIAR = {
    "CD_USUARIO", "NM_USUARIO", "CD_SENHA", "CD_SENHA_INTEGRA",
    "CPF", "CD_MATRICULA", "NR_MATRICULA", "CD_CRACHA", "CD_IDENTIFICADOR_PESSOA",
    "DT_NASCIMENTO", "NR_CELULAR", "NR_DDD", "NR_DDI", "DS_EMAIL", "RAMAL",
    "DS_ENDERECO", "NR_ENDERECO", "DS_COMPLEMENTO", "DS_BAIRRO", "DS_CIDADE",
    "DS_ESTADO", "DS_PAIS", "NR_CEP", "CD_PRESTADOR", "CD_CBO", "CD_PROFISSAO",
    "NR_ID_USUARIO", "USER_ID_ORA_APP",
    "DH_GRAVACAO_USUARIO", "CD_USUARIO_GRAVACAO",
    "DH_ALTERACAO_USUARIO", "CD_USUARIO_ALTERACAO", "NR_TENTATIVA_LOGIN",
    "SN_TERMO_USO_PROFISSIONAL", "TS_TERMO_USO_PROFISSIONAL",
}


def main():
    con = get_mv_connection()
    cur = con.cursor()

    cur.execute("SELECT COUNT(*) FROM DBASGU.USUARIOS WHERE CD_USUARIO = :u", u=NOVO)
    if cur.fetchone()[0]:
        print(f"usuário {NOVO} já existe — nada a fazer")
        return

    cur.execute("""SELECT column_name FROM all_tab_columns
                    WHERE owner='DBASGU' AND table_name='USUARIOS' ORDER BY column_id""")
    colunas = [c[0] for c in cur.fetchall()]
    copiar = [c for c in colunas if c not in NAO_COPIAR]
    lista = ", ".join(copiar)

    cur.execute(f"""INSERT INTO DBASGU.USUARIOS (CD_USUARIO, NM_USUARIO, CD_SENHA, {lista})
                    SELECT :novo, :nome, :senha, {lista}
                      FROM DBASGU.USUARIOS WHERE CD_USUARIO = :molde""",
                novo=NOVO, nome=NOME, senha=SEM_LOGIN, molde=MOLDE)
    print(f"usuário {NOVO} criado ({len(copiar)} colunas copiadas de {MOLDE})")

    cur.execute("""INSERT INTO DBAMV.USUARIO_SETOR (CD_SETOR, NM_USUARIO)
                   SELECT CD_SETOR, :novo FROM DBAMV.USUARIO_SETOR
                    WHERE NM_USUARIO = :molde
                      AND CD_SETOR NOT IN (SELECT CD_SETOR FROM DBAMV.USUARIO_SETOR
                                            WHERE NM_USUARIO = :novo)""", novo=NOVO, molde=MOLDE)
    print("setores:", cur.rowcount)

    cur.execute("""INSERT INTO DBAMV.USUARIO_UNID_ATENDIMENTO (CD_USUARIO, CD_UNIDADE_ATENDIMENTO)
                   SELECT :novo, CD_UNIDADE_ATENDIMENTO FROM DBAMV.USUARIO_UNID_ATENDIMENTO
                    WHERE CD_USUARIO = :molde""", novo=NOVO, molde=MOLDE)
    print("unidades:", cur.rowcount)

    cur.execute("""INSERT INTO DBASGU.PROCESSOS_USUARIOS (CD_PROCESSO, CD_USUARIO)
                   SELECT CD_PROCESSO, :novo FROM DBASGU.PROCESSOS_USUARIOS
                    WHERE CD_USUARIO = :molde""", novo=NOVO, molde=MOLDE)
    print("processos:", cur.rowcount)

    cur.execute("""INSERT INTO DBAMV.CONFIGURACAO_USUARIO_SETOR
                     (CD_CONFIGURACAO_USUARIO_SETOR, CD_USUARIO, TP_LISTA, CD_SISTEMA,
                      SN_ADICIONA_SETOR_MAQUINA, NM_MODULO_ENTRADA)
                   SELECT DBAMV.SEQ_CONFIGURACAO_USUARIO_SETOR.NEXTVAL, :novo, TP_LISTA, CD_SISTEMA,
                          SN_ADICIONA_SETOR_MAQUINA, NM_MODULO_ENTRADA
                     FROM DBAMV.CONFIGURACAO_USUARIO_SETOR WHERE CD_USUARIO = :molde""",
                novo=NOVO, molde=MOLDE)
    print("configurações de setor:", cur.rowcount)

    con.commit()
    cur.execute("""SELECT CD_USUARIO, NM_USUARIO, SN_ATIVO, TP_PRIVILEGIO
                     FROM DBASGU.USUARIOS WHERE CD_USUARIO = :u""", u=NOVO)
    print("conferência:", cur.fetchone())
    cur.close()
    con.close()


if __name__ == "__main__":
    main()
