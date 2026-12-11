"""Importa para o SGI os usuários ativos do NEOH (área Geral).

Lê o que foi exportado do NEOH só lendo (pasta --dados):
  u_xhr.json          resposta de HospUsuario/ObterDadosUsuarios
  sec_medicos.json    médicos de cada secretária/médico (EditarUsuarioHospital)
  med_mv.json         "NOME|CRM" -> [CD_PRESTADOR, NM_PRESTADOR, situação] no MV
  neoh_mv_users.json  ID_USUARIO do NEOH -> usuários do MV com o mesmo CPF

O que faz (sem --aplicar só mostra):
  - quem já existe no SGI (mesma matrícula do MV) ganha a marca MAX DAY HOSPITAL;
    quem estava sem marca (e via Oftalmo pelo padrão) fica com as duas;
  - quem não existe é criado com a marca MAX DAY HOSPITAL e o perfil equivalente:
      com usuário no MV -> entra com CPF/matrícula e a senha do MV (sem senha local);
      sem usuário no MV -> senha inicial aleatória e troca obrigatória no 1º acesso;
  - médicos dos vínculos entram no cadastro de médicos (código e nome do MV) e
    as secretárias/médicos ficam vinculados a eles (usuario_medico);
  - contas de sistema/teste do NEOH ficam de fora.
As senhas iniciais vão para --senhas (arquivo 600), nunca para a tela.
"""
import argparse, html, json, os, re, secrets, string, sys, unicodedata

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
from app.utils.database import get_mysql_connection

GERAL, OFTALMO = "MAX DAY HOSPITAL", "MAX DAY OFTALMO"
PERFIL = {  # papel do NEOH -> PerfilID do SGI
    "HOSPITAL_ADM": 2,              # administrador do hospital no NEOH -> Gestor
    "HOSPITAL_AGD": 2,              # agendamento -> Gestor (como as agendadoras de hoje)
    "HOSPITAL_GES_AGD": 2,
    "HOSPITAL_AGD|HOSPITAL_GES_AGD": 2,
    "HOSPITAL_AGD_AUTORIZADOR": 9,  # Autorizador Cirurgias
    "HOSPITAL_RECEPCAO": 10,        # Recepcionista
    "MEDICO_ADM": 7,                # Médico
    "MEDICO_SEC": 12,               # Secretária
}
FORA = {"MAX DAY TI", "MAXPAINEL", "TESTE", "TESTE DE SISTEMA"}
PARTICULAS = {"DA", "DE", "DO", "DAS", "DOS", "E"}


def norm(s):
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().upper()
    return " ".join(re.sub(r"[^A-Z ]", " ", s).split())


def nome_bonito(s):
    s = " ".join(html.unescape(s or "").replace(".", " ").split())
    return s.upper()


def gerar_login(nome, usados):
    p = [w.lower() for w in norm(nome).split() if w not in PARTICULAS]
    if not p:
        return None
    cands = [f"{p[0]}.{p[-1]}"] + [f"{p[0]}.{w}" for w in p[1:-1]] + [f"{p[0]}.{p[-1]}{i}" for i in range(2, 9)]
    for c in cands:
        if c not in usados:
            usados.add(c)
            return c


def senha_inicial():
    alfa = string.ascii_letters + string.digits
    while True:
        s = "".join(secrets.choice(alfa) for _ in range(10))
        if any(c.isdigit() for c in s) and any(c.isupper() for c in s) and any(c.islower() for c in s):
            return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dados", required=True)
    ap.add_argument("--senhas", help="arquivo onde gravar as senhas iniciais (obrigatório com --aplicar)")
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args()
    if a.aplicar and not a.senhas:
        sys.exit("--senhas é obrigatório com --aplicar")
    D = a.dados
    xhr = json.load(open(os.path.join(D, "u_xhr.json")))
    bruto = [b for _m, u, _s, b in xhr if "ObterDadosUsuarios" in u][0]
    neoh = [u for u in json.loads(bruto) if not u.get("BitBloqueado")]
    vinc = json.load(open(os.path.join(D, "sec_medicos.json")))
    med_mv = json.load(open(os.path.join(D, "med_mv.json")))
    mvu = json.load(open(os.path.join(D, "neoh_mv_users.json")))

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    cur.execute("SHOW COLUMNS FROM usuarios LIKE 'TrocarSenha'")
    if not cur.fetchone():
        print("coluna usuarios.TrocarSenha será criada")
        if a.aplicar:
            cur.execute("ALTER TABLE usuarios ADD COLUMN TrocarSenha TINYINT(1) NOT NULL DEFAULT 0")
    cur.execute("SELECT UsuarioID, Nome, Login, SSO_Identificador, UsuarioMV, PerfilID FROM usuarios")
    sgi = cur.fetchall()
    por_mv = {}
    for r in sgi:
        for k in (r["UsuarioMV"], r["SSO_Identificador"]):
            if k:
                por_mv[k.strip().upper()] = r
    por_nome = {norm(r["Nome"]): r for r in sgi}
    usados = {(r["Login"] or "").lower() for r in sgi} | {(r["SSO_Identificador"] or "").lower() for r in sgi}
    cur.execute("SELECT UsuarioID, Marca FROM usuario_marcas")
    marcas = {}
    for r in cur.fetchall():
        marcas.setdefault(r["UsuarioID"], set()).add(r["Marca"].strip())
    cur.execute("SELECT MedicoCod FROM medicos")
    med_cad = {str(r["MedicoCod"]) for r in cur.fetchall()}
    cur.execute("SELECT UsuarioID, MedicoCod FROM usuario_medico")
    um = {}
    for r in cur.fetchall():
        um.setdefault(r["UsuarioID"], set()).add(str(r["MedicoCod"]))

    senhas, rel = [], {"existentes": [], "novos_mv": [], "novos_local": [], "fora": [], "medicos_novos": 0, "vinculos": 0}

    def audit(desc):
        if a.aplicar:
            cur.execute("""INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                           VALUES (NULL, NULL, 'Configurações', %s, %s, 'SGC')""", ("IMPORTAR_NEOH", desc[:1000]))

    def garantir_medico(cod, nome):
        if cod in med_cad:
            return
        med_cad.add(cod)
        rel["medicos_novos"] += 1
        if a.aplicar:
            cur.execute("INSERT INTO medicos (MedicoCod, MedicoNome) VALUES (%s, %s)", (cod, nome))

    def vincular(uid, lista, chave=None):
        chave = uid or chave
        feitos = []
        for _id, nome, crm in lista:
            m = med_mv.get(f"{nome}|{crm}")
            if not m:
                print(f"   ! médico sem CD_PRESTADOR: {nome} CRM {crm}")
                continue
            cod, nm = str(m[0]), m[1].strip()
            garantir_medico(cod, nm)
            if cod in um.get(chave, set()):
                continue
            um.setdefault(chave, set()).add(cod)
            rel["vinculos"] += 1
            feitos.append(nm)
            if a.aplicar and uid:
                cur.execute("INSERT INTO usuario_medico (UsuarioID, MedicoCod, MedicoNome) VALUES (%s, %s, %s)",
                            (uid, cod, nm))
        return feitos

    for u in sorted(neoh, key=lambda x: norm(x["NM_USUARIO"])):
        nome = nome_bonito(u["NM_USUARIO"])
        if norm(nome) in FORA:
            rel["fora"].append(nome)
            continue
        perfil = PERFIL.get(u["ROLES"])
        if not perfil:
            print(f"   ! papel sem equivalente: {u['ROLES']} — {nome}")
            continue
        cds = [x[0] for x in mvu.get(u["ID_USUARIO"], []) if x[2] == "S"]
        cd = cds[0] if cds else None
        existente = next((por_mv[c.upper()] for c in cds if c.upper() in por_mv), None)
        if not existente and not cd:
            # Sem MV, o mesmo nome completo é a única chave: rodar de novo não duplica.
            existente = por_nome.get(norm(nome))
        medicos_neoh = vinc.get(u["ID_USUARIO"]) or []

        if existente:
            uid = existente["UsuarioID"]
            atuais = marcas.get(uid, set())
            novas = {GERAL} if atuais else {GERAL, OFTALMO}
            novas -= atuais
            rel["existentes"].append((existente["Nome"], sorted(atuais) or ["(sem marca: via Oftalmo)"], sorted(novas)))
            if novas and a.aplicar:
                cur.executemany("INSERT INTO usuario_marcas (UsuarioID, Marca) VALUES (%s, %s)", [(uid, m) for m in novas])
                audit(f"Importação NEOH: {existente['Nome']} ganhou a marca {', '.join(sorted(novas))}.")
            if existente["PerfilID"] in (7, 12) and medicos_neoh:
                vincular(uid, medicos_neoh)
            continue

        login = gerar_login(nome, usados)
        email = (u.get("EMAIL") or "").strip() or None
        fone = re.sub(r"\D", "", u.get("PhoneNumber") or "") or None
        if cd:
            senha = None
            rel["novos_mv"].append((nome, login, perfil, cd))
        else:
            senha = senha_inicial()
            rel["novos_local"].append((nome, login, perfil))
        uid = None
        if a.aplicar:
            from werkzeug.security import generate_password_hash
            cur.execute("""INSERT INTO usuarios (Nome, Email, Telefone, PerfilID, Ativo, SSO_Identificador, Login,
                                                 SenhaHash, UsuarioMV, TrocarSenha)
                           VALUES (%s, %s, %s, %s, 1, %s, %s, %s, %s, %s)""",
                        (nome, email, fone, perfil, cd, login,
                         generate_password_hash(senha, method="pbkdf2:sha256") if senha else None,
                         cd, 1 if senha else 0))
            uid = cur.lastrowid
            cur.execute("INSERT INTO usuario_marcas (UsuarioID, Marca) VALUES (%s, %s)", (uid, GERAL))
        if perfil in (7, 12) and medicos_neoh:
            feitos = vincular(uid, medicos_neoh, chave=('novo', login))
        else:
            feitos = []
        audit(f"Importação NEOH: usuário '{nome}' criado (perfil {perfil}, login {login}, "
              f"{'senha do MV ' + cd if cd else 'senha inicial com troca obrigatória'}, marca {GERAL})"
              + (f"; médicos: {', '.join(feitos)}" if feitos else "") + ".")
        if senha:
            senhas.append((nome, login, senha))

    print(f"\nJá existiam no SGI ({len(rel['existentes'])}):")
    for n, antes, novas in rel["existentes"]:
        print(f"  {n}: {', '.join(antes)}  +{', '.join(novas) or ' nada'}")
    print(f"\nNovos com login do MV ({len(rel['novos_mv'])}):")
    for n, l, p, cd in rel["novos_mv"]:
        print(f"  {n} · {l} · perfil {p} · MV {cd}")
    print(f"\nNovos com senha local + troca no 1º acesso ({len(rel['novos_local'])}):")
    for n, l, p in rel["novos_local"]:
        print(f"  {n} · {l} · perfil {p}")
    print(f"\nFora (sistema/teste): {', '.join(rel['fora'])}")
    print(f"Médicos novos no cadastro: {rel['medicos_novos']} · vínculos médico novos: {rel['vinculos']}")

    if a.aplicar:
        conn.commit()
        fd = os.open(a.senhas, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("Nome;Login;Senha inicial (troca obrigatória no 1º acesso)\n")
            for n, l, s in senhas:
                f.write(f"{n};{l};{s}\n")
        print(f"\nAPLICADO. Senhas iniciais em {a.senhas}")
    else:
        conn.rollback()
        print("\n(simulação — nada gravado; rode com --aplicar --senhas ARQUIVO)")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
