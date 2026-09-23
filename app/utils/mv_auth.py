"""Login com o usuário e a senha do MV.

Quem já entra no MV entra no SGA com as mesmas credenciais, sem segunda senha
para lembrar e sem cadastro paralelo para manter.

COMO FUNCIONA
    O cadastro de gente do MV é DBASGU.USUARIOS: CD_USUARIO é o login
    ("RB000269"), CPF é a outra forma de achar a mesma pessoa. A senha NÃO é
    lida daqui — quem confere é a própria rotina do MV:

        DBASGU.FNC_MV_SENHA_VALIDA(usuario, senha)   -> VARCHAR2
        DBASGU.FNC_VALIDA_PWD_USER(usuario, senha)   -> BOOLEAN

    Passamos o que foi digitado e aceitamos o veredito. Nenhuma coluna de senha
    é lida, nenhum hash é reproduzido, e quando o MV mudar o algoritmo isto
    continua valendo.

O QUE ISTO NÃO FAZ
    Não dá permissão nenhuma. O MV responde QUEM é a pessoa; o perfil e os
    módulos continuam sendo do SGA. Um usuário novo entra sem perfil e cai na
    tela "sem perfil" até um administrador atribuir um — autenticar e autorizar
    são decisões diferentes, e misturá-las daria acesso a todo o hospital.

MODO DE FALHA
    Oracle fora do ar, Instant Client ausente, rede caída: `validar` devolve
    None (indeterminado), nunca True. O login local segue funcionando, então
    uma queda do MV não tranca ninguém para fora do SGA.

DESLIGAR
    SGC_LOGIN_MV=0 no .env.

ESTADO ATUAL (2026-09): DESLIGADO de propósito.
    `validar()` usa FNC_VALIDA_PWD_USER, que compara a senha com a coluna
    CD_SENHA (login antigo do SGU). Isso NÃO valida as contas MVOnePass
    (SN_INTEGRA_ONEPASS='S', ~923 das 2009) — a senha do OnePass é gerida por
    um servidor de identidade externo, fora do Oracle. `buscar_usuario` já está
    certo; o que falta é trocar `validar` por uma chamada ao MVOnePass
    (REST/OIDC), com a URL e o client_id/secret que a TI/MV precisa fornecer.
"""
import os
import re
import sys
from pathlib import Path

# conexao_mv.py mora na raiz do projeto (fora de app/) para que os
# sincronizadores rodem sem carregar o Flask.
_RAIZ = Path(__file__).resolve().parents[2]
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))

TEMPO_LIMITE_SEGUNDOS = 10


def habilitado() -> bool:
    return (os.getenv("SGC_LOGIN_MV", "1").strip().lower()
            not in ("0", "false", "nao", "não", "off"))


def _so_digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto or "")


def buscar_usuario(identificador: str):
    """Acha a pessoa no cadastro do MV por CPF ou por CD_USUARIO.

    Devolve dict com cd_usuario, nome, cpf, email e ativo, ou None.
    Aceita o CPF com ou sem pontuação — quem digita no dia a dia usa os dois.
    """
    identificador = (identificador or "").strip()
    if not identificador:
        return None

    try:
        from conexao_mv import fetch_all
    except Exception as e:
        print(f"[LOGIN_MV] Módulo de conexão indisponível: {e}")
        return None

    digitos = _so_digitos(identificador)
    tentativas = []
    if len(digitos) == 11:
        tentativas.append(("CPF = :v", digitos))
    tentativas.append(("UPPER(CD_USUARIO) = UPPER(:v)", identificador))

    for condicao, valor in tentativas:
        try:
            linhas = fetch_all(f"""
                SELECT CD_USUARIO, NM_USUARIO, CPF, DS_EMAIL, SN_ATIVO, TP_STATUS
                  FROM DBASGU.USUARIOS
                 WHERE {condicao}
                   AND ROWNUM = 1
            """, {"v": valor})
        except Exception as e:
            print(f"[LOGIN_MV] Falha ao consultar o cadastro do MV: {e}")
            return None
        if linhas:
            l = linhas[0]
            return {
                "cd_usuario": (l["CD_USUARIO"] or "").strip(),
                "nome": (l["NM_USUARIO"] or "").strip(),
                "cpf": (l["CPF"] or "").strip(),
                "email": (l["DS_EMAIL"] or "").strip() or None,
                "ativo": (l["SN_ATIVO"] or "").upper() != "N",
            }
    return None


def validar(cd_usuario: str, senha: str):
    """True (senha confere), False (não confere) ou None (não deu para saber).

    None é diferente de False de propósito: o chamador não pode tratar "o
    Oracle caiu" como "a senha está errada" e mandar a pessoa trocar de senha.

    Tenta as duas rotinas do MV. FNC_MV_SENHA_VALIDA devolve VARCHAR2 e é
    chamável direto do SQL; FNC_VALIDA_PWD_USER devolve BOOLEAN de PL/SQL, que
    só existe dentro de um bloco — daí o wrapper. Instalações diferentes do MV
    têm uma ou outra.
    """
    if not cd_usuario or not senha:
        return False

    try:
        from conexao_mv import get_mv_connection
    except Exception as e:
        print(f"[LOGIN_MV] Módulo de conexão indisponível: {e}")
        return None

    try:
        conn = get_mv_connection()
    except Exception as e:
        print(f"[LOGIN_MV] Sem conexão com o MV: {e}")
        return None

    try:
        with conn.cursor() as cur:
            # FNC_VALIDA_PWD_USER primeiro: medido contra este MV, ela devolve
            # veredito definitivo. A FNC_MV_SENHA_VALIDA devolveu NULL para
            # usuário inexistente, ou seja, nem sempre decide — fica de reserva,
            # para instalações do MV que só tenham ela.
            try:
                saida = cur.var(str)
                cur.execute("""
                    BEGIN
                      :r := CASE WHEN DBASGU.FNC_VALIDA_PWD_USER(:u, :s)
                                 THEN 'S' ELSE 'N' END;
                    END;
                """, r=saida, u=cd_usuario, s=senha)
                decidido = _interpretar(saida.getvalue())
                if decidido is not None:
                    return decidido
            except Exception as e:
                print(f"[LOGIN_MV] FNC_VALIDA_PWD_USER indisponível: "
                      f"{str(e).splitlines()[0]}")

            try:
                cur.execute(
                    "SELECT DBASGU.FNC_MV_SENHA_VALIDA(:u, :s) AS R FROM dual",
                    {"u": cd_usuario, "s": senha})
                bruto = (cur.fetchone() or [None])[0]
                decidido = _interpretar(bruto)
                if decidido is None:
                    print(f"[LOGIN_MV] Nenhuma rotina do MV decidiu "
                          f"(último retorno: {bruto!r})")
                return decidido
            except Exception as e:
                print(f"[LOGIN_MV] FNC_MV_SENHA_VALIDA indisponível: "
                      f"{str(e).splitlines()[0]}")
                return None
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _interpretar(valor):
    """Traduz o retorno da rotina do MV. Desconhecido vira None, não False."""
    if valor is None:
        return None
    t = str(valor).strip().upper()
    if t in ("S", "SIM", "T", "TRUE", "1", "OK", "V", "Y", "YES"):
        return True
    if t in ("N", "NAO", "NÃO", "F", "FALSE", "0", "INVALID", "INVALIDA"):
        return False
    return None


def autenticar(identificador: str, senha: str):
    """Fluxo completo: acha a pessoa e confere a senha.

    Devolve (usuario_mv, motivo). Com usuario_mv preenchido, a senha conferiu.
    `motivo` diz por que não entrou, para o chamador decidir se mostra erro ou
    se apenas cai no login local.
    """
    if not habilitado():
        return None, "desligado"

    u = buscar_usuario(identificador)
    if not u:
        return None, "nao_encontrado"
    if not u["ativo"]:
        return None, "inativo_no_mv"

    ok = validar(u["cd_usuario"], senha)
    if ok is None:
        return None, "indisponivel"
    if not ok:
        return None, "senha_invalida"
    return u, None
