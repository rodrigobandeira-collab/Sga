"""Credenciais dos portais dos convênios (usuário e senha), configuradas na tela Configurações › Integrações.

Antes ficavam só no .env (SAUDERECIFE_LOGIN/SENHA, SASSEPE_LOGIN/SENHA) e trocar a senha exigia mexer no
servidor. Agora cada convênio tem a sua linha em integracao_credencial; o .env continua valendo enquanto a
tela não tiver a credencial daquele convênio.

Também guarda as CHAVES de cada automação (o que ela faz ou não): integracao_opcao. Valem as da tela; sem
linha na tabela, vale o .env (SR_PORTAL_AUTOMACAO, SASSEPE_MOVER…), como antes.

A senha é gravada cifrada (Fernet) com a chave de instance/credenciais_key (fora do git, 0600, criada na
primeira vez). Sem essa chave a senha gravada não se lê: perder o arquivo obriga a digitar as senhas de novo.
A tela nunca devolve a senha — só se há uma gravada.
"""
import os
import time
from pathlib import Path

from app.utils.database import get_mysql_connection

RAIZ = Path(__file__).resolve().parents[2]
_ARQ_CHAVE = RAIZ / "instance" / "credenciais_key"

# Convênios que têm automação lendo a credencial: rótulo do portal e variáveis do .env usadas como reserva.
# opcoes: (variável, rótulo, explicação) — os botões de liga/desliga da tela.
INTEGRACOES = {
    53: {"chave": "sauderecife", "portal": "Portal do prestador do Saúde Recife",
         "env": ("SAUDERECIFE_LOGIN", "SAUDERECIFE_SENHA"), "url": "https://www.recife.pe.gov.br/sauderecife",
         "opcoes": [
             ("SR_PORTAL_AUTOMACAO", "Automação ligada",
              "Roda sozinha a cada 30 minutos (6h às 22h) e confere na hora cada guia que entra em Pré Autorização."),
             ("SR_PORTAL_SOLICITAR", "Pedir a autorização no portal",
              "Grava a guia no portal do Saúde Recife. Desligada, só confere os dados até a tela de conferência, sem gravar."),
             ("SR_PORTAL_MOVER", "Atualizar o SGI",
              "Move as etapas (Pendente, Em Análise, Autorizada, Negada…), grava pendências e números. Desligada, só escreve no card o que faria."),
         ]},
    39: {"chave": "sassepe", "portal": "IRH Sassepe (Maida)",
         "env": ("SASSEPE_LOGIN", "SASSEPE_SENHA"), "url": "",
         "opcoes": [
             ("SASSEPE_AUTOMACAO", "Automação ligada",
              "Lê o portal a cada 30 minutos (6h às 22h). O portal do Sassepe só é lido; nada é enviado a ele."),
             ("SASSEPE_MOVER", "Atualizar o SGI",
              "Move as etapas conforme a situação no portal, grava números, comentários e trava de OPME. Desligada, só registra o que faria."),
             ("SASSEPE_GERAL", "Acompanhar o Geral (internação)",
              "Acompanha também as cirurgias do Geral: liga a guia sem Nº do pedido à internação do portal (mesmo CPF e procedimento, uma só candidata), lê a internação com as guias de OPME e de medicamento ligadas a ela e move NA OPERADORA para AUTORIZADO ou NEGADO."),
         ]},
    61: {"chave": "medsenior", "portal": "Portal do credenciado MedSênior (TopSaúde)",
         "env": ("MEDSENIOR_LOGIN", "MEDSENIOR_SENHA"), "url": "https://ptlmedsenior.topsaude.com.br/PortalCredenciado",
         "opcoes": [
             ("MEDSENIOR_AUTOMACAO", "Automação ligada",
              "Lê o portal a cada 30 minutos (6h às 22h) e confere cada guia em Em Análise, Pendente ou Exigência pelo Nº do pedido. O portal só é lido; nada é enviado a ele."),
             ("MEDSENIOR_MOVER", "Atualizar o SGI",
              "Move as etapas conforme o portal (Autorizado - Falta Guia, Autorizada com senha, Parcial, Negada com o motivo da carta negativa, Pendente, Exigência) e comenta. Desligada, só registra o que faria."),
         ]},
}
OPCOES = {v: cod for cod, i in INTEGRACOES.items() for v, _r, _d in i["opcoes"]}
# Chaves que não são de convênio, guardadas na mesma tabela (integracao_opcao).
# Aprovação de desconto do orçamento: ver orcamento_credito.aprovacao_desconto_ativa.
OPCOES["ORCAMENTO_APROVACAO_DESCONTO"] = None

DDL = """CREATE TABLE IF NOT EXISTS integracao_credencial (
           ConvenioCod   INT          NOT NULL PRIMARY KEY,
           Portal        VARCHAR(120) NULL,
           Url           VARCHAR(250) NULL,
           Login         VARCHAR(120) NULL,
           SenhaCifrada  TEXT         NULL,
           Observacao    VARCHAR(250) NULL,
           AtualizadoEm  DATETIME     NULL,
           AtualizadoPor VARCHAR(120) NULL
       ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""
DDL_OPCAO = """CREATE TABLE IF NOT EXISTS integracao_opcao (
           Nome          VARCHAR(60)  NOT NULL PRIMARY KEY,
           Ligada        TINYINT(1)   NOT NULL,
           AtualizadoEm  DATETIME     NULL,
           AtualizadoPor VARCHAR(120) NULL
       ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""
_tabela_ok = False


def _garantir(cur):
    global _tabela_ok
    if not _tabela_ok:
        cur.execute(DDL)
        cur.execute(DDL_OPCAO)
        _tabela_ok = True


# --------------------------------------------------------------------------- chaves (liga/desliga)

_cache = {"em": 0.0, "valores": {}}
_CACHE_S = 20  # a automação consulta a chave muitas vezes por rodada; a tela vale em até 20 s


def _opcoes_gravadas():
    agora = time.monotonic()
    if agora - _cache["em"] < _CACHE_S:
        return _cache["valores"]
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True, buffered=True)
        try:
            _garantir(cur)
            cur.execute("SELECT Nome, Ligada FROM integracao_opcao")
            _cache["valores"] = {r["Nome"]: bool(r["Ligada"]) for r in cur.fetchall()}
            conn.commit()
        finally:
            cur.close()
            conn.close()
    except Exception as e:
        print(f"[INTEGRACOES] leitura das chaves: {e}")  # sem banco, fica o último valor lido (ou o .env)
    _cache["em"] = agora
    return _cache["valores"]


def opcao(nome, padrao="0"):
    """Chave ligada? A da tela; sem ela, a do .env (=1); sem .env, o padrão."""
    gravadas = _opcoes_gravadas()
    if nome in gravadas:
        return gravadas[nome]
    return os.getenv(nome, padrao).strip() == "1"


def salvar_opcao(cur, nome, ligada, usuario):
    if nome not in OPCOES:
        return "Chave desconhecida."
    _garantir(cur)
    cur.execute("""INSERT INTO integracao_opcao (Nome, Ligada, AtualizadoEm, AtualizadoPor) VALUES (%s, %s, NOW(), %s)
                   ON DUPLICATE KEY UPDATE Ligada = VALUES(Ligada), AtualizadoEm = NOW(), AtualizadoPor = VALUES(AtualizadoPor)""",
                (nome, 1 if ligada else 0, (usuario or "")[:120]))
    _cache["em"] = 0.0
    return None


def _fernet():
    from cryptography.fernet import Fernet
    if _ARQ_CHAVE.exists():
        chave = _ARQ_CHAVE.read_bytes().strip()
    else:
        _ARQ_CHAVE.parent.mkdir(parents=True, exist_ok=True)
        chave = Fernet.generate_key()
        _ARQ_CHAVE.write_bytes(chave)
        _ARQ_CHAVE.chmod(0o600)
    return Fernet(chave)


def _cifrar(senha):
    return _fernet().encrypt(senha.encode()).decode()


def _decifrar(txt):
    try:
        return _fernet().decrypt(txt.encode()).decode()
    except Exception:
        return None


def _linha(cur, convenio):
    _garantir(cur)
    cur.execute("SELECT * FROM integracao_credencial WHERE ConvenioCod = %s", (int(convenio),))
    return cur.fetchone()


def obter(convenio):
    """(login, senha) do portal do convênio: a da tela; sem ela, a do .env. ('', '') se não houver."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        r = _linha(cur, convenio)
        conn.commit()
    except Exception as e:
        print(f"[CREDENCIAIS] leitura do convênio {convenio}: {e}")
        r = None
    finally:
        cur.close()
        conn.close()
    if r and (r.get("Login") or "").strip() and r.get("SenhaCifrada"):
        senha = _decifrar(r["SenhaCifrada"])
        if senha:
            return r["Login"].strip(), senha
        print(f"[CREDENCIAIS] senha do convênio {convenio} não decifrou (chave de instance/ trocada?); usando o .env")
    env = (INTEGRACOES.get(int(convenio)) or {}).get("env")
    if env:
        return os.getenv(env[0], "").strip(), os.getenv(env[1], "").strip()
    return "", ""


def listar(cur):
    """Para a tela: os convênios com automação e os que já têm credencial, sem senha."""
    _garantir(cur)
    cur.execute("""SELECT c.*, v.ConvenioNome FROM integracao_credencial c
                     LEFT JOIN convenios v ON v.ConvenioCod = c.ConvenioCod""")
    gravadas = {int(r["ConvenioCod"]): r for r in cur.fetchall()}
    cur.execute("SELECT * FROM integracao_opcao")
    ops = {r["Nome"]: r for r in cur.fetchall()}
    cods = list(INTEGRACOES) + [c for c in gravadas if c not in INTEGRACOES]
    nomes = {}
    if cods:
        ph = ",".join(["%s"] * len(cods))
        cur.execute(f"SELECT ConvenioCod, ConvenioNome FROM convenios WHERE ConvenioCod IN ({ph})", cods)
        nomes = {int(r["ConvenioCod"]): r["ConvenioNome"] for r in cur.fetchall()}
    out = []
    for cod in cods:
        g = gravadas.get(cod) or {}
        integ = INTEGRACOES.get(cod) or {}
        env = integ.get("env")
        env_ok = bool(env and os.getenv(env[0], "").strip() and os.getenv(env[1], "").strip())
        na_tela = bool((g.get("Login") or "").strip() and g.get("SenhaCifrada"))
        out.append({
            "convenio": cod, "nome": nomes.get(cod) or g.get("ConvenioNome") or f"Convênio {cod}",
            "portal": g.get("Portal") or integ.get("portal") or "", "url": g.get("Url") or integ.get("url") or "",
            "login": g.get("Login") or "", "tem_senha": bool(g.get("SenhaCifrada")),
            "observacao": g.get("Observacao") or "",
            "origem": "tela" if na_tela else (".env" if env_ok else ""),
            "automacao": bool(integ), "atualizado_em": g.get("AtualizadoEm"), "atualizado_por": g.get("AtualizadoPor") or "",
            "opcoes": [{"nome": v, "rotulo": rot, "desc": d,
                        "ligada": bool(ops[v]["Ligada"]) if v in ops else os.getenv(v, "0").strip() == "1",
                        "origem": "tela" if v in ops else ".env",
                        "quando": ops[v]["AtualizadoEm"] if v in ops else None,
                        "por": ops[v]["AtualizadoPor"] if v in ops else ""}
                       for v, rot, d in integ.get("opcoes", [])],
        })
    return out


def salvar(cur, convenio, login, senha, usuario, portal=None, url=None, observacao=None):
    """Grava login (e a senha, se veio — vazia mantém a atual). Devolve erro ou None."""
    try:
        convenio = int(convenio)
    except (TypeError, ValueError):
        return "Convênio inválido."
    login = (login or "").strip()
    if not login:
        return "Informe o usuário."
    _garantir(cur)
    atual = _linha(cur, convenio)
    if not senha and not (atual and atual.get("SenhaCifrada")):
        return "Informe a senha."
    cifrada = _cifrar(senha) if senha else atual["SenhaCifrada"]
    integ = INTEGRACOES.get(convenio) or {}
    cur.execute("""INSERT INTO integracao_credencial
                     (ConvenioCod, Portal, Url, Login, SenhaCifrada, Observacao, AtualizadoEm, AtualizadoPor)
                   VALUES (%s, %s, %s, %s, %s, %s, NOW(), %s)
                   ON DUPLICATE KEY UPDATE Portal = VALUES(Portal), Url = VALUES(Url), Login = VALUES(Login),
                     SenhaCifrada = VALUES(SenhaCifrada), Observacao = VALUES(Observacao),
                     AtualizadoEm = NOW(), AtualizadoPor = VALUES(AtualizadoPor)""",
                (convenio, ((portal or "").strip() or integ.get("portal") or None),
                 ((url or "").strip() or integ.get("url") or None), login[:120], cifrada,
                 (observacao or "").strip()[:250] or None, (usuario or "")[:120]))
    return None


def remover(cur, convenio):
    _garantir(cur)
    cur.execute("DELETE FROM integracao_credencial WHERE ConvenioCod = %s", (int(convenio),))


def testar(convenio):
    """Entra no portal com a credencial em vigor e sai. Devolve (ok, mensagem). Só login: nada é lido nem gravado."""
    convenio = int(convenio)
    if convenio == 53:
        from app.utils import sauderecife_auto
        from app.utils.sauderecife_portal import sessao
        if not sauderecife_auto._CICLO.acquire(timeout=120):
            return False, "A automação do Saúde Recife está usando o portal agora; tente em alguns minutos."
        try:
            with sessao():
                return True, "Login aceito pelo portal do Saúde Recife."
        except Exception as e:
            return False, str(e).splitlines()[0][:250]
        finally:
            sauderecife_auto._CICLO.release()
    if convenio == 39:
        from app.utils.sassepe_portal import sessao
        try:
            with sessao():
                return True, "Login aceito pelo IRH Sassepe."
        except Exception as e:
            return False, str(e).splitlines()[0][:250]
    if convenio == 61:
        from app.utils.medsenior_portal import sessao
        try:
            with sessao():
                return True, "Login aceito pelo portal da MedSênior."
        except Exception as e:
            return False, str(e).splitlines()[0][:250]
    return False, "Este convênio ainda não tem automação para testar o login."
