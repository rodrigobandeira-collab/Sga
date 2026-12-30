"""Cadastro de secretária pelo link (sem login) e aprovação pela equipe.

A secretária abre o link (/cadastro/secretaria/<token>), informa nome completo,
telefone, e-mail, cria a senha e marca o(s) médico(s) de quem é responsável.
O pedido cai em Configurações › Cadastros de secretárias; quem aprova cria o
usuário (perfil 12 Secretária, login = e-mail, a senha que ela criou), as
marcas e o vínculo com os médicos (usuario_medico). A senha só existe como hash.

O link tem um token: trocar o token (Gerar novo link) invalida o anterior.
"""
import re
import secrets
from datetime import datetime, timedelta

from app.utils.database import get_mysql_connection

PERFIL_SECRETARIA = 12
MARCAS = ("MAX DAY HOSPITAL", "MAX DAY OFTALMO")
LIMITE_POR_IP_DIA = 5

_PRONTO = False


def garantir(cur):
    global _PRONTO
    if _PRONTO:
        return
    cur.execute("""
        CREATE TABLE IF NOT EXISTS cadastro_secretaria (
            CadastroID     INT AUTO_INCREMENT PRIMARY KEY,
            Nome           VARCHAR(255) NOT NULL,
            Telefone       VARCHAR(20)  NOT NULL,
            Email          VARCHAR(200) NOT NULL,
            SenhaHash      VARCHAR(255) NOT NULL,
            Medicos        TEXT         NOT NULL COMMENT 'JSON [{MedicoCod, MedicoNome}]',
            Status         CHAR(1)      NOT NULL DEFAULT 'P' COMMENT 'P pendente, A aprovado, R recusado',
            CriadoEm       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
            IP             VARCHAR(64)  NULL,
            AnalisadoPor   VARCHAR(150) NULL,
            AnalisadoEm    DATETIME     NULL,
            Motivo         VARCHAR(500) NULL,
            UsuarioID      INT          NULL,
            KEY idx_cad_sec_status (Status, CriadoEm),
            KEY idx_cad_sec_email (Email)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS cadastro_secretaria_link (
            Token      VARCHAR(64)  PRIMARY KEY,
            Ativo      TINYINT(1)   NOT NULL DEFAULT 1,
            CriadoEm   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CriadoPor  VARCHAR(150) NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    # Quem aprova além de quem tem o módulo Configurações (escolhido na própria tela).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS cadastro_secretaria_aprovador (
            UsuarioID  INT          PRIMARY KEY,
            CriadoEm   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CriadoPor  VARCHAR(150) NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    # CPF (busca do cadastro) e Tipo: N = cadastro novo, M = secretária já cadastrada pedindo mais médico(s).
    cur.execute("ALTER TABLE cadastro_secretaria ADD COLUMN IF NOT EXISTS CPF VARCHAR(11) NULL AFTER Nome")
    cur.execute("ALTER TABLE cadastro_secretaria ADD COLUMN IF NOT EXISTS Tipo CHAR(1) NOT NULL DEFAULT 'N' AFTER CadastroID")
    cur.execute("ALTER TABLE cadastro_secretaria ADD INDEX IF NOT EXISTS idx_cad_sec_cpf (CPF)")
    _PRONTO = True


def so_digitos(v):
    return re.sub(r"\D", "", str(v or ""))


# ------------------------------------------------------------------ link
def token_atual(cur, criar=True, usuario=None):
    garantir(cur)
    cur.execute("SELECT Token FROM cadastro_secretaria_link WHERE Ativo = 1 ORDER BY CriadoEm DESC LIMIT 1")
    r = cur.fetchone()
    if r:
        return r["Token"] if isinstance(r, dict) else r[0]
    return novo_token(cur, usuario) if criar else None


def novo_token(cur, usuario=None):
    garantir(cur)
    # Curto para caber numa mensagem: 8 letras/números (o link só abre o formulário,
    # que passa por aprovação; limite de envios por conexão).
    alfabeto = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    tok = "".join(secrets.choice(alfabeto) for _ in range(8))
    cur.execute("UPDATE cadastro_secretaria_link SET Ativo = 0 WHERE Ativo = 1")
    cur.execute("INSERT INTO cadastro_secretaria_link (Token, CriadoPor) VALUES (%s, %s)",
                (tok, (usuario or "")[:150] or None))
    return tok


def token_valido(cur, token):
    garantir(cur)
    if not token or len(token) > 64:
        return False
    cur.execute("SELECT 1 FROM cadastro_secretaria_link WHERE Token = %s AND Ativo = 1", (token,))
    return cur.fetchone() is not None


# ------------------------------------------------------------------ médicos
_MV_CACHE = {"em": 0.0, "lista": [], "crm": {}}


def _medicos_mv():
    """Médicos ativos do MV (prestador com CRM), guardados por 1 hora. Falha: lista vazia."""
    import time
    if time.time() - _MV_CACHE["em"] < 3600 and _MV_CACHE["lista"]:
        return _MV_CACHE["lista"]
    try:
        from conexao_mv import fetch_all
        linhas = fetch_all("""SELECT CD_PRESTADOR, NM_PRESTADOR, DS_CODIGO_CONSELHO, TP_SITUACAO FROM DBAMV.PRESTADOR
                               WHERE CD_CONSELHO = 1 AND NM_PRESTADOR IS NOT NULL""") or []
        _MV_CACHE["crm"] = {str(r["CD_PRESTADOR"]): re.sub(r"\D", "", str(r["DS_CODIGO_CONSELHO"] or "")) for r in linhas}
        _MV_CACHE["lista"] = [{"MedicoCod": str(r["CD_PRESTADOR"]), "MedicoNome": " ".join(str(r["NM_PRESTADOR"]).split()).upper()}
                              for r in linhas if r["TP_SITUACAO"] == "A"]
        _MV_CACHE["em"] = time.time()
    except Exception as e:
        print(f"[CADASTRO_SECRETARIA] médicos do MV: {type(e).__name__}: {str(e)[:120]}")
        _MV_CACHE["em"] = time.time() - 3300   # tenta de novo em 5 min
    return _MV_CACHE["lista"]


def medicos(cur):
    """Médicos que podem ser vínculo (código do MV, numérico): o cadastro do SGI, os
    médicos das guias e os médicos ativos do MV (CRM). O nome do SGI tem preferência."""
    saida = {}
    cur.execute("""SELECT MedicoCod, MedicoNome FROM medicos
                    WHERE MedicoCod REGEXP '^[0-9]+$' AND TRIM(COALESCE(MedicoNome, '')) <> ''""")
    for r in cur.fetchall():
        saida[str(r["MedicoCod"])] = r["MedicoNome"].strip()
    cur.execute("""SELECT MedicoCod, MAX(MedicoNome) AS MedicoNome FROM solicitacoes
                    WHERE MedicoCod REGEXP '^[0-9]+$' AND TRIM(COALESCE(MedicoNome, '')) <> ''
                    GROUP BY MedicoCod""")
    for r in cur.fetchall():
        saida.setdefault(str(r["MedicoCod"]), r["MedicoNome"].strip())
    for m in _medicos_mv():
        saida.setdefault(m["MedicoCod"], m["MedicoNome"])
    crm = _MV_CACHE.get("crm") or {}
    return sorted(({"MedicoCod": c, "MedicoNome": n, "CRM": crm.get(c, "")} for c, n in saida.items()),
                  key=lambda m: m["MedicoNome"])


def _sem_acento(t):
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFD", t or "") if unicodedata.category(ch) != "Mn").upper()


def buscar_medicos(cur, q, limite=10):
    """Até `limite` médicos pelo nome (partes, sem acento, 3+ letras) ou pelo CRM (números)."""
    q = _sem_acento(" ".join(str(q or "").split()))
    termos = q.split()
    numeros = [t for t in termos if t.isdigit()]
    letras = [t for t in termos if not t.isdigit()]
    if numeros:
        if len("".join(numeros)) < 3:
            return []
    elif len("".join(letras)) < 3:
        return []
    saida = []
    for m in medicos(cur):
        crm = m.get("CRM") or ""
        if numeros and not all(crm.startswith(n) or crm == n.lstrip("0") for n in numeros):
            continue
        if letras and not all(t in _sem_acento(m["MedicoNome"]) for t in letras):
            continue
        saida.append(m)
        if len(saida) >= limite:
            break
    return saida


def nomes_medicos(cur):
    return {m["MedicoCod"]: m["MedicoNome"] for m in medicos(cur)}


def _garantir_medico_local(cur, cod, nome):
    """O vínculo aprovado também entra no cadastro de médicos do SGI (Configurações ›
    Usuários só deixa marcar médico de lá)."""
    cur.execute("INSERT IGNORE INTO medicos (MedicoCod, MedicoNome) VALUES (%s, %s)", (cod, nome))


# ------------------------------------------------------------------ CPF
def cpf_valido(cpf):
    cpf = so_digitos(cpf)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for n in (9, 10):
        soma = sum(int(cpf[i]) * (n + 1 - i) for i in range(n))
        if (soma * 10 % 11) % 10 != int(cpf[n]):
            return False
    return True


def situacao_cpf(cur, cpf):
    """("novo" | "existe" | "pendente", usuario ou None). "existe": secretária ativa
    aprovada por este cadastro (o CPF fica no cadastro aprovado)."""
    garantir(cur)
    cpf = so_digitos(cpf)
    cur.execute("SELECT 1 FROM cadastro_secretaria WHERE CPF = %s AND Status = 'P' LIMIT 1", (cpf,))
    if cur.fetchone():
        return "pendente", None
    cur.execute("""SELECT u.UsuarioID, u.Nome, u.Email, u.Telefone, u.SenhaHash
                     FROM cadastro_secretaria c JOIN usuarios u ON u.UsuarioID = c.UsuarioID
                    WHERE c.CPF = %s AND c.Status = 'A' AND c.Tipo = 'N' AND u.Ativo = 1
                    ORDER BY c.AnalisadoEm DESC LIMIT 1""", (cpf,))
    u = cur.fetchone()
    return ("existe", u) if u else ("novo", None)


def medicos_do_usuario(cur, usuario_id):
    cur.execute("SELECT MedicoCod, MedicoNome FROM usuario_medico WHERE UsuarioID = %s ORDER BY MedicoNome", (usuario_id,))
    return [{"MedicoCod": str(r["MedicoCod"] or ""), "MedicoNome": (r["MedicoNome"] or "").strip()} for r in cur.fetchall()]


def _cods(form):
    cods = []
    for c in form.getlist("Medicos") if hasattr(form, "getlist") else (form.get("Medicos") or []):
        c = str(c or "").strip()
        if c and c not in cods:
            cods.append(c)
    return cods


def validar_mais_medicos(cur, form):
    """Secretária já cadastrada (achada pelo CPF) pede mais médico(s): confirma com a
    senha dela. → (dados, erros)."""
    from werkzeug.security import check_password_hash
    cpf = so_digitos(form.get("CPF"))
    estado, u = situacao_cpf(cur, cpf)
    if estado != "existe":
        return None, ["Não encontramos cadastro aprovado com este CPF."]
    erros = []
    if not u.get("SenhaHash") or not check_password_hash(u["SenhaHash"], str(form.get("SenhaAtual") or "")):
        erros.append("Senha não confere. Use a mesma senha com que você entra no SGI.")
    ja = {m["MedicoCod"] for m in medicos_do_usuario(cur, u["UsuarioID"])}
    lista = {m["MedicoCod"]: m["MedicoNome"] for m in medicos(cur)}
    novos = [{"MedicoCod": c, "MedicoNome": lista[c]} for c in _cods(form) if c in lista and c not in ja]
    if not novos:
        erros.append("Selecione o(s) médico(s) que você quer acrescentar (os que você já tem não contam).")
    return {"CPF": cpf, "Usuario": u, "Medicos": novos}, erros


def registrar_mais_medicos(cur, d, ip=None):
    import json
    u = d["Usuario"]
    cur.execute("""INSERT INTO cadastro_secretaria (Tipo, Nome, CPF, Telefone, Email, SenhaHash, Medicos, IP, UsuarioID)
                   VALUES ('M', %s, %s, %s, %s, '', %s, %s, %s)""",
                (u["Nome"], d["CPF"], so_digitos(u.get("Telefone"))[:20], (u.get("Email") or "")[:200],
                 json.dumps(d["Medicos"], ensure_ascii=False), (ip or "")[:64] or None, u["UsuarioID"]))
    return cur.lastrowid


# ------------------------------------------------------------------ pedido
def validar(cur, form):
    """form → (dados, erros)."""
    g = lambda k: " ".join(str(form.get(k) or "").split())
    cpf = so_digitos(form.get("CPF"))
    nome = g("Nome").upper()
    fone = so_digitos(form.get("Telefone"))
    if fone.startswith("55") and len(fone) > 11:
        fone = fone[2:]
    email = g("Email").lower()
    senha = str(form.get("Senha") or "")
    senha2 = str(form.get("Senha2") or "")
    cods = []
    for c in form.getlist("Medicos") if hasattr(form, "getlist") else (form.get("Medicos") or []):
        c = str(c or "").strip()
        if c and c not in cods:
            cods.append(c)
    erros = []
    if not cpf_valido(cpf):
        erros.append("Informe um CPF válido.")
    elif situacao_cpf(cur, cpf)[0] != "novo":
        erros.append("Este CPF já tem cadastro. Volte e informe o CPF de novo para acrescentar médicos.")
    partes = nome.split()
    if (len(partes) < 2 or any(ch.isdigit() for ch in nome) or len(partes[0]) < 2
            or not re.fullmatch(r"[A-ZÀ-ÖØ-Ý' .-]+", nome)):
        erros.append("Informe o nome completo (nome e sobrenome, sem abreviar).")
    if len(fone) not in (10, 11):
        erros.append("Informe o telefone com DDD.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 100:
        erros.append("Informe um e-mail válido.")
    if len(senha) < 8 or not re.search(r"[A-Za-z]", senha) or not re.search(r"\d", senha):
        erros.append("A senha precisa de pelo menos 8 caracteres, com letras e números.")
    elif senha != senha2:
        erros.append("A confirmação da senha não confere.")
    lista = {m["MedicoCod"]: m["MedicoNome"] for m in medicos(cur)}
    escolhidos = [{"MedicoCod": c, "MedicoNome": lista[c]} for c in cods if c in lista]
    if not escolhidos:
        erros.append("Selecione o(s) médico(s) de quem você é secretária.")
    if not erros:
        cur.execute("""SELECT 1 FROM usuarios WHERE Login = %s OR (Email = %s AND Ativo = 1) LIMIT 1""",
                    (email, email))
        if cur.fetchone():
            erros.append("Já existe um usuário com este e-mail. Fale com a equipe do Max Day Hospital.")
        else:
            cur.execute("SELECT 1 FROM cadastro_secretaria WHERE Email = %s AND Status = 'P' LIMIT 1", (email,))
            if cur.fetchone():
                erros.append("Já existe um cadastro com este e-mail aguardando aprovação.")
    return {"Nome": nome, "CPF": cpf, "Telefone": fone, "Email": email, "Senha": senha, "Medicos": escolhidos}, erros


def excedeu_limite(cur, ip):
    garantir(cur)
    if not ip:
        return False
    cur.execute("SELECT COUNT(*) AS n FROM cadastro_secretaria WHERE IP = %s AND CriadoEm >= %s",
                (ip, datetime.now() - timedelta(days=1)))
    r = cur.fetchone()
    return (r["n"] if isinstance(r, dict) else r[0]) >= LIMITE_POR_IP_DIA


def registrar(cur, d, ip=None):
    import json
    from werkzeug.security import generate_password_hash
    garantir(cur)
    cur.execute("""INSERT INTO cadastro_secretaria (Nome, CPF, Telefone, Email, SenhaHash, Medicos, IP)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (d["Nome"][:255], d["CPF"], d["Telefone"], d["Email"][:200],
                 generate_password_hash(d["Senha"], method="pbkdf2:sha256"),
                 json.dumps(d["Medicos"], ensure_ascii=False), (ip or "")[:64] or None))
    return cur.lastrowid


def _carregar(r):
    import json
    try:
        r["MedicosLista"] = json.loads(r.get("Medicos") or "[]")
    except ValueError:
        r["MedicosLista"] = []
    return r


def listar(cur, status="P", limite=200):
    garantir(cur)
    cur.execute(f"""SELECT CadastroID, Tipo, Nome, CPF, Telefone, Email, Medicos, Status, CriadoEm, AnalisadoPor,
                           AnalisadoEm, Motivo, UsuarioID
                      FROM cadastro_secretaria WHERE Status {'=' if status == 'P' else '<>'} 'P'
                     ORDER BY {'CriadoEm' if status == 'P' else 'AnalisadoEm DESC'} LIMIT {int(limite)}""")
    return [_carregar(r) for r in cur.fetchall()]


def pendentes(cur):
    garantir(cur)
    cur.execute("SELECT COUNT(*) AS n FROM cadastro_secretaria WHERE Status = 'P'")
    r = cur.fetchone()
    return r["n"] if isinstance(r, dict) else r[0]


def marcas_sugeridas(cur, medicos_lista):
    """Marcas das guias dos médicos escolhidos (nenhuma guia: Geral)."""
    from app.utils.modo_medico import filtro_sql
    trecho, params = filtro_sql({"medicos": medicos_lista}, "s")
    try:
        cur.execute(f"SELECT DISTINCT s.Marca FROM solicitacoes s WHERE {trecho}", params)
        achadas = [r["Marca"] for r in cur.fetchall() if r.get("Marca") in MARCAS]
    except Exception as e:
        print(f"[CADASTRO_SECRETARIA] marcas sugeridas: {e}")
        achadas = []
    return achadas or ["MAX DAY HOSPITAL"]


def aprovar(cur, cadastro_id, nome, marcas, medicos_cods, autor):
    """Cria o usuário. Devolve (usuario_id, erro)."""
    cur.execute("SELECT * FROM cadastro_secretaria WHERE CadastroID = %s FOR UPDATE", (cadastro_id,))
    r = cur.fetchone()
    if not r:
        return None, "Cadastro não encontrado."
    if r["Status"] != "P":
        return None, "Este cadastro já foi analisado."
    _carregar(r)
    if r.get("Tipo") == "M":
        return _aprovar_mais_medicos(cur, r, marcas, medicos_cods, autor)
    nome = " ".join(str(nome or r["Nome"]).split()).upper()[:255]
    if len(nome.split()) < 2:
        return None, "Informe o nome completo."
    marcas = [m for m in (marcas or []) if m in MARCAS]
    if not marcas:
        return None, "Escolha ao menos uma marca."
    pedidos = {str(m["MedicoCod"]): m["MedicoNome"] for m in r["MedicosLista"]}
    pedidos.update({c: n for c, n in nomes_medicos(cur).items() if c not in pedidos})
    cods = list(dict.fromkeys(str(c) for c in (medicos_cods or []) if str(c) in pedidos))
    if not cods:
        return None, "Deixe ao menos um médico."
    cur.execute("SELECT UsuarioID FROM usuarios WHERE Login = %s OR SSO_Identificador = %s", (r["Email"], r["Email"]))
    if cur.fetchone():
        return None, f"Já existe usuário com o login {r['Email']}."
    cur.execute("""INSERT INTO usuarios (Nome, Email, Telefone, PerfilID, Ativo, Login, SenhaHash)
                   VALUES (%s, %s, %s, %s, 1, %s, %s)""",
                (nome, r["Email"], r["Telefone"], PERFIL_SECRETARIA, r["Email"], r["SenhaHash"]))
    uid = cur.lastrowid
    for m in marcas:
        cur.execute("INSERT INTO usuario_marcas (UsuarioID, Marca) VALUES (%s, %s)", (uid, m))
    for c in cods:
        _garantir_medico_local(cur, c, pedidos[c])
        cur.execute("INSERT INTO usuario_medico (UsuarioID, MedicoCod, MedicoNome) VALUES (%s, %s, %s)",
                    (uid, c, pedidos[c]))
    cur.execute("""UPDATE cadastro_secretaria SET Status = 'A', Nome = %s, Medicos = %s, AnalisadoPor = %s, AnalisadoEm = NOW(),
                          UsuarioID = %s WHERE CadastroID = %s""",
                (nome, __import__("json").dumps([{"MedicoCod": c, "MedicoNome": pedidos[c]} for c in cods], ensure_ascii=False),
                 (autor or "")[:150], uid, cadastro_id))
    return uid, None


def marcas_do_usuario(cur, usuario_id):
    cur.execute("SELECT Marca FROM usuario_marcas WHERE UsuarioID = %s", (usuario_id,))
    return [x["Marca"] for x in cur.fetchall()]


def _aprovar_mais_medicos(cur, r, marcas, medicos_cods, autor):
    """Acrescenta os médicos (e marcas que faltarem) à secretária; não tira nada."""
    uid = r["UsuarioID"]
    cur.execute("SELECT Ativo FROM usuarios WHERE UsuarioID = %s", (uid,))
    u = cur.fetchone()
    if not u or not u["Ativo"]:
        return None, "O usuário da secretária não está ativo."
    pedidos = {str(m["MedicoCod"]): m["MedicoNome"] for m in r["MedicosLista"]}
    pedidos.update({c: n for c, n in nomes_medicos(cur).items() if c not in pedidos})
    cods = list(dict.fromkeys(str(c) for c in (medicos_cods or []) if str(c) in pedidos))
    if not cods:
        return None, "Deixe ao menos um médico (ou recuse o pedido)."
    ja = {m["MedicoCod"] for m in medicos_do_usuario(cur, uid)}
    for c in cods:
        if c not in ja:
            _garantir_medico_local(cur, c, pedidos[c])
            cur.execute("INSERT INTO usuario_medico (UsuarioID, MedicoCod, MedicoNome) VALUES (%s, %s, %s)",
                        (uid, c, pedidos[c]))
    tem = set(marcas_do_usuario(cur, uid))
    for m in marcas or []:
        if m in MARCAS and m not in tem:
            cur.execute("INSERT INTO usuario_marcas (UsuarioID, Marca) VALUES (%s, %s)", (uid, m))
    cur.execute("""UPDATE cadastro_secretaria SET Status = 'A', Medicos = %s, AnalisadoPor = %s, AnalisadoEm = NOW()
                    WHERE CadastroID = %s""",
                (__import__("json").dumps([{"MedicoCod": c, "MedicoNome": pedidos[c]} for c in cods], ensure_ascii=False),
                 (autor or "")[:150], r["CadastroID"]))
    return uid, None


def recusar(cur, cadastro_id, motivo, autor):
    motivo = " ".join(str(motivo or "").split())[:500]
    if len(motivo) < 3:
        return "Informe o motivo da recusa (vai para a secretária por e-mail)."
    cur.execute("""UPDATE cadastro_secretaria SET Status = 'R', Motivo = %s, AnalisadoPor = %s, AnalisadoEm = NOW()
                    WHERE CadastroID = %s AND Status = 'P'""", (motivo, (autor or "")[:150], cadastro_id))
    return None if cur.rowcount == 1 else "Este cadastro já foi analisado."


def ler(cur, cadastro_id):
    garantir(cur)
    cur.execute("SELECT * FROM cadastro_secretaria WHERE CadastroID = %s", (cadastro_id,))
    r = cur.fetchone()
    return _carregar(r) if r else None


def avisar_por_email(r, aprovado, url_login=None):
    """E-mail para a secretária com o resultado. Falha não desfaz a análise."""
    try:
        from html import escape
        from app.utils import regua
        cfg = regua.smtp_config()
        if not cfg:
            return False
        primeiro = (r.get("Nome") or "").split(" ")[0].title()
        if not r.get("Email"):
            return False
        if r.get("Tipo") == "M":
            meds = ", ".join(m["MedicoNome"] for m in r.get("MedicosLista") or [])
            if aprovado:
                assunto = "Médico(s) acrescentado(s) · SGI Max Day Hospital"
                texto = f"Olá, {primeiro}! Seu pedido foi aprovado: agora você também é secretária de {meds} no SGI."
            else:
                assunto = "Pedido de médico não aprovado · SGI Max Day Hospital"
                texto = (f"Olá, {primeiro}. Seu pedido para acrescentar {meds} não foi aprovado.\n\n"
                         f"Motivo: {r.get('Motivo') or '-'}")
            regua._enviar_email(cfg, r["Email"], assunto, "<p>" + escape(texto).replace("\n", "<br>") + "</p>", texto)
            return True
        if aprovado:
            assunto = "Cadastro aprovado · SGI Max Day Hospital"
            texto = (f"Olá, {primeiro}! Seu cadastro no SGI do Max Day Hospital foi aprovado.\n\n"
                     f"Entre em {url_login} com o usuário {r['Email']} e a senha que você criou no cadastro.")
            html = (f"<p>Olá, {escape(primeiro)}!</p><p>Seu cadastro no SGI do Max Day Hospital foi <b>aprovado</b>.</p>"
                    f"<p>Entre em <a href=\"{escape(url_login)}\">{escape(url_login)}</a> com o usuário "
                    f"<b>{escape(r['Email'])}</b> e a senha que você criou no cadastro.</p>")
        else:
            assunto = "Cadastro não aprovado · SGI Max Day Hospital"
            texto = (f"Olá, {primeiro}. Seu cadastro no SGI do Max Day Hospital não foi aprovado.\n\n"
                     f"Motivo: {r.get('Motivo') or '-'}\n\nCorrija e faça um novo cadastro pelo mesmo link, "
                     f"ou fale com a equipe do Max Day Hospital.")
            html = (f"<p>Olá, {escape(primeiro)}.</p><p>Seu cadastro no SGI do Max Day Hospital <b>não foi aprovado</b>.</p>"
                    f"<p>Motivo: {escape(r.get('Motivo') or '-')}</p><p>Corrija e faça um novo cadastro pelo mesmo link, "
                    f"ou fale com a equipe do Max Day Hospital.</p>")
        regua._enviar_email(cfg, r["Email"], assunto, html, texto)
        return True
    except Exception as e:
        print(f"[CADASTRO_SECRETARIA] e-mail para o cadastro {r.get('CadastroID')}: {type(e).__name__}: {str(e)[:150]}")
        return False


# ------------------------------------------------------------------ quem aprova
def tem_configuracoes(cur, perfil_id):
    if not perfil_id:
        return False
    cur.execute("SELECT 1 FROM perfil_modulo WHERE PerfilID = %s AND Modulo = 'Configuracoes' LIMIT 1", (perfil_id,))
    return cur.fetchone() is not None


def eh_aprovador(cur, usuario_id):
    garantir(cur)
    if not usuario_id:
        return False
    cur.execute("SELECT 1 FROM cadastro_secretaria_aprovador WHERE UsuarioID = %s", (usuario_id,))
    return cur.fetchone() is not None


def aprovadores(cur):
    garantir(cur)
    cur.execute("""SELECT a.UsuarioID, u.Nome, u.Login, a.CriadoEm, a.CriadoPor
                     FROM cadastro_secretaria_aprovador a JOIN usuarios u ON u.UsuarioID = a.UsuarioID
                    ORDER BY u.Nome""")
    return cur.fetchall()


def definir_aprovador(cur, usuario_id, ligar, autor=None):
    garantir(cur)
    if ligar:
        cur.execute("INSERT IGNORE INTO cadastro_secretaria_aprovador (UsuarioID, CriadoPor) VALUES (%s, %s)",
                    (usuario_id, (autor or "")[:150] or None))
    else:
        cur.execute("DELETE FROM cadastro_secretaria_aprovador WHERE UsuarioID = %s", (usuario_id,))
    return cur.rowcount
