# ==============================================================
# 🔧 configuracoes.py — Módulo de Configurações de Usuários, Marcas e Orientadores
# ==============================================================

from flask import Blueprint, render_template, request, jsonify, session, make_response
from flask_login import current_user
from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required, bloquear_perfil_sus
from datetime import datetime
import random
import re
import time
import traceback

bp = Blueprint("configuracoes", __name__, url_prefix="/configuracoes")


# ==============================================================
# 🔹 Função auxiliar genérica
# ==============================================================
def executar_query(sql, params=None, fetch=False, many=False):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        if many:
            cur.executemany(sql, params)
        else:
            cur.execute(sql, params or ())
        data = cur.fetchall() if fetch else None
        conn.commit()
        return data if data is not None else ([] if fetch else None)
    except Exception as e:
        conn.rollback()
        print(f"[ERRO] Erro SQL na query: {sql[:100]}...")
        print(f"[ERRO] Parâmetros: {params}")
        print(f"[ERRO] Erro SQL:", e)
        import traceback
        traceback.print_exc()
        return [] if fetch else None
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🧩 Identificação do usuário logado (modelo auditoria)
# ==============================================================
def identificar_usuario(cursor):
    usuario_id = None
    usuario_nome = "Usuário Desconhecido"
    try:
        if hasattr(current_user, "is_authenticated") and current_user.is_authenticated:
            usuario_id = getattr(current_user, "UsuarioID", None) or getattr(current_user, "id", None)
            usuario_nome = (
                getattr(current_user, "Nome", None)
                or getattr(current_user, "nome", None)
                or getattr(current_user, "username", None)
                or "Usuário Desconhecido"
            )

        if not usuario_id:
            usuario_id = (
                session.get("UsuarioID")
                or session.get("usuario_id")
                or (session.get("user", {}) or {}).get("UsuarioID")
            )

        if not usuario_nome or usuario_nome == "Usuário Desconhecido":
            usuario_nome = (
                session.get("UsuarioNome")
                or session.get("Nome")
                or session.get("nome_usuario")
                or session.get("nome")
                or (session.get("user", {}) or {}).get("Nome")
                or "Usuário Desconhecido"
            )

        if usuario_id:
            cursor.execute("SET @usuario_id = %s", (usuario_id,))
        else:
            print("[AVISO] Nenhum UsuarioID encontrado — auditoria será registrada como NULL")

    except Exception as e:
        print(f"[AVISO] Falha ao identificar usuário: {e}")

    return usuario_id, usuario_nome


# ==============================================================
# 🔹 Bootstrap de esquema — helpers
# ==============================================================
# As funções _ensure_* criam tabelas e populam valores padrão. Elas rodam no
# caminho de request, e sem os dois helpers abaixo custavam caro:
#
#   * o commit era `if hasattr(cur, 'connection')`, que é sempre False no
#     mysql-connector (o atributo é _connection). Com autocommit=False, todo o
#     seed era descartado ao fechar a conexão — e refeito no request seguinte,
#     para sempre. O AUTO_INCREMENT de menu_etapa tinha passado de 1800 com a
#     tabela vazia: ~1800 inserts jogados fora.
#
#   * o DDL e a checagem de "está vazia?" repetiam a cada chamada, várias vezes
#     por request.
#
# O guard abaixo faz o bootstrap valer uma vez por processo. Reiniciar o serviço
# reexecuta, que é quando de fato pode haver esquema novo para criar.

_BOOTSTRAP_FEITO = set()


def _commit_do_cursor(cur):
    """Commita pela conexão do cursor, seja qual for o atributo que o driver usa."""
    conexao = getattr(cur, "_connection", None) or getattr(cur, "connection", None)
    if conexao is not None:
        conexao.commit()
        return True
    return False


def _ja_verificado(chave):
    """True se este bootstrap já rodou nesta vida do processo."""
    if chave in _BOOTSTRAP_FEITO:
        return True
    _BOOTSTRAP_FEITO.add(chave)
    return False


def _forcar_rebootstrap():
    """Esquece o que já foi verificado. Para as telas de configuração, que mudam
    o esquema e precisam que a próxima chamada reveja de verdade."""
    _BOOTSTRAP_FEITO.clear()


def _ensure_usuario_login_columns(cur):
    """Garante que Login e SenhaHash existam e que SSO_Identificador aceite NULL (login local)."""
    try:
        cur.execute("SHOW COLUMNS FROM usuarios LIKE 'Login'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE usuarios ADD COLUMN Login VARCHAR(100) NULL")
            print("[CONFIGURACOES] Coluna Login adicionada à tabela usuarios")
        cur.execute("SHOW COLUMNS FROM usuarios LIKE 'SenhaHash'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE usuarios ADD COLUMN SenhaHash VARCHAR(255) NULL")
            print("[CONFIGURACOES] Coluna SenhaHash adicionada à tabela usuarios")
        cur.execute("""SELECT IS_NULLABLE FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'usuarios' AND COLUMN_NAME = 'SSO_Identificador'""")
        row = cur.fetchone()
        is_nullable = str((row or {}).get("IS_NULLABLE", (row or {}).get("is_nullable", "")) or "").upper()
        if row and is_nullable != "YES":
            cur.execute("ALTER TABLE usuarios MODIFY COLUMN SSO_Identificador VARCHAR(100) NULL")
            print("[CONFIGURACOES] SSO_Identificador alterada para aceitar NULL (login local)")
    except Exception as e:
        print(f"[AVISO] Erro ao verificar colunas Login/SenhaHash/SSO: {e}")


def _ensure_perfil_modulo_table():
    """Garante que a tabela perfil_modulo exista (PerfilID, Modulo)."""
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS perfil_modulo (
                PerfilID INT NOT NULL,
                Modulo VARCHAR(50) NOT NULL,
                PRIMARY KEY (PerfilID, Modulo),
                FOREIGN KEY (PerfilID) REFERENCES perfis(PerfilID) ON DELETE CASCADE,
                INDEX idx_perfil (PerfilID)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        conn.commit()
    except Exception as e:
        conn.rollback()
        print("[AVISO] perfil_modulo pode já existir ou perfis não existe:", e)
    finally:
        cur.close()
        conn.close()


def _ensure_medicos_table():
    """Cria tabela medicos se não existir (para cadastro local na aba Vínculos)."""
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS medicos (
                MedicoCod VARCHAR(50) PRIMARY KEY,
                MedicoNome VARCHAR(255) NOT NULL
            )
        """)
        conn.commit()
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao garantir tabela medicos:", e)
    finally:
        cur.close()
        conn.close()


def _coletar_marcas_disponiveis(cur):
    """Marcas que os seletores de usuário/orientador oferecem.

    União das marcas realmente em uso no sistema (vínculos existentes +
    solicitações), para não depender de uma lista fixa. Ordena alfabeticamente e
    garante que 'SUS' apareça (fluxo SUS não vem de solicitacoes.Marca)."""
    marcas = set()
    fontes = [
        "SELECT DISTINCT Marca FROM usuario_marcas",
        "SELECT DISTINCT Marca FROM orientador_marcas",
        "SELECT DISTINCT Marca FROM perfil_marcas",
        "SELECT DISTINCT Marca FROM solicitacoes WHERE Marca IS NOT NULL AND Marca <> ''",
    ]
    for sql in fontes:
        try:
            cur.execute(sql)
            for row in cur.fetchall():
                # cursor(dictionary=True) → row é dict; pega o único valor
                valor = list(row.values())[0] if isinstance(row, dict) else row[0]
                if valor and str(valor).strip():
                    marcas.add(str(valor).strip())
        except Exception as e:
            print(f"[CONFIGURACOES] fonte de marcas indisponível ({sql.split('FROM')[-1].strip()}): {e}")

    marcas.add("SUS")
    return sorted(marcas)


def _ensure_vinculos_tables():
    """Cria tabelas de vínculos se não existirem."""
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        # Tabela usuario_orientador
        try:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS usuario_orientador (
                    UsuarioID INT NOT NULL PRIMARY KEY,
                    OrientadorID INT NOT NULL,
                    FOREIGN KEY (UsuarioID) REFERENCES usuarios(UsuarioID) ON DELETE CASCADE,
                    FOREIGN KEY (OrientadorID) REFERENCES orientadores(OrientadorID) ON DELETE CASCADE
                ) ENGINE=InnoDB
            """)
        except Exception as e:
            print(f"[AVISO] Erro ao criar usuario_orientador (pode já existir): {e}")
            # Tenta criar sem foreign keys se falhar
            try:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS usuario_orientador (
                        UsuarioID INT NOT NULL PRIMARY KEY,
                        OrientadorID INT NOT NULL
                    ) ENGINE=InnoDB
                """)
            except:
                pass
        
        # Tabela usuario_autorizador (usa orientadores como autorizadores)
        try:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS usuario_autorizador (
                    UsuarioID INT NOT NULL PRIMARY KEY,
                    AutorizadorID INT NOT NULL,
                    FOREIGN KEY (UsuarioID) REFERENCES usuarios(UsuarioID) ON DELETE CASCADE,
                    FOREIGN KEY (AutorizadorID) REFERENCES orientadores(OrientadorID) ON DELETE CASCADE
                ) ENGINE=InnoDB
            """)
        except Exception as e:
            print(f"[AVISO] Erro ao criar usuario_autorizador (pode já existir): {e}")
            try:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS usuario_autorizador (
                        UsuarioID INT NOT NULL PRIMARY KEY,
                        AutorizadorID INT NOT NULL
                    ) ENGINE=InnoDB
                """)
            except:
                pass
        
        # Tabela usuario_medico
        try:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS usuario_medico (
                    UsuarioID INT NOT NULL PRIMARY KEY,
                    MedicoCod VARCHAR(50) NOT NULL,
                    FOREIGN KEY (UsuarioID) REFERENCES usuarios(UsuarioID) ON DELETE CASCADE,
                    FOREIGN KEY (MedicoCod) REFERENCES medicos(MedicoCod) ON DELETE CASCADE
                ) ENGINE=InnoDB
            """)
        except Exception as e:
            print(f"[AVISO] Erro ao criar usuario_medico (pode já existir): {e}")
            try:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS usuario_medico (
                        UsuarioID INT NOT NULL PRIMARY KEY,
                        MedicoCod VARCHAR(50) NOT NULL
                    ) ENGINE=InnoDB
                """)
            except:
                pass
        
        conn.commit()
        print("[CONFIGURACOES] Tabelas de vínculos verificadas/criadas com sucesso")
    except Exception as e:
        conn.rollback()
        print(f"[ERRO] Erro ao garantir tabelas de vínculos: {e}")
        import traceback
        traceback.print_exc()
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 Página principal
# ==============================================================
@bp.route("/")
@login_required
@bloquear_perfil_sus
def pagina_configuracoes():
    try:
        print("[CONFIGURACOES] Iniciando carregamento da página...")
        # A tela de configuração é o lugar onde o esquema muda; revalida tudo em
        # vez de confiar no que já foi verificado nesta vida do processo. É uma
        # tela rara e de administrador — o custo extra aqui não pesa.
        _forcar_rebootstrap()
        _ensure_medicos_table()
        _ensure_vinculos_tables()
        _ensure_perfil_modulo_table()

        # Query única com LEFT JOINs - mais eficiente e garante que todos os usuários apareçam
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True)
        
        try:
            _ensure_usuario_login_columns(cur)
            _ensure_status_transicao_table(cur)
            _ensure_status_etapas_tela_table(cur)
            _ensure_tela_table(cur)
            _ensure_menu_etapa_tables(cur)
            # Verifica se existe tabela autorizadores
            cur.execute("SHOW TABLES LIKE 'autorizadores'")
            tem_tabela_autorizadores = cur.fetchone() is not None
            
            cur.execute("SHOW TABLES LIKE 'usuario_medico'")
            tem_tabela_medico = cur.fetchone() is not None
            
            print(f"[CONFIGURACOES] Tabela autorizadores existe: {tem_tabela_autorizadores}")
            print(f"[CONFIGURACOES] Tabela usuario_medico existe: {tem_tabela_medico}")
            
            # Verifica se existe tabela perfil_marcas
            cur.execute("SHOW TABLES LIKE 'perfil_marcas'")
            tem_tabela_perfil_marcas = cur.fetchone() is not None
            
            # Query usando as colunas diretas da tabela usuarios (OrientadorID e AutorizadorID)
            usuarios_query = """
                SELECT 
                    u.UsuarioID, 
                    u.Nome, 
                    u.Email, 
                    u.Telefone,
                    p.PerfilNome,
                    GROUP_CONCAT(DISTINCT um.Marca SEPARATOR ', ') AS MarcasUsuario,
                    u.OrientadorID,
                    o_orientador.OrientadorNome,
                    u.AutorizadorID
            """
            
            if tem_tabela_perfil_marcas:
                usuarios_query += ", GROUP_CONCAT(DISTINCT pm.Marca SEPARATOR ', ') AS MarcasPerfil"
            
            if tem_tabela_autorizadores:
                usuarios_query += ", autorizador.AutorizadorNome"
            else:
                usuarios_query += ", NULL AS AutorizadorNome"
            
            usuarios_query += """
                FROM usuarios u
                LEFT JOIN perfis p ON p.PerfilID = u.PerfilID
                LEFT JOIN usuario_marcas um ON um.UsuarioID = u.UsuarioID
            """
            
            if tem_tabela_perfil_marcas:
                usuarios_query += "LEFT JOIN perfil_marcas pm ON pm.PerfilID = u.PerfilID"
            
            usuarios_query += """
                LEFT JOIN orientadores o_orientador ON o_orientador.OrientadorID = u.OrientadorID
            """
            
            if tem_tabela_autorizadores:
                usuarios_query += "LEFT JOIN autorizadores autorizador ON autorizador.AutorizadorID = u.AutorizadorID"
            
            usuarios_query += """
                WHERE u.Ativo = 1
                GROUP BY u.UsuarioID, u.Nome, u.Email, u.Telefone, p.PerfilNome, u.OrientadorID, o_orientador.OrientadorNome, u.AutorizadorID
            """
            
            if tem_tabela_autorizadores:
                usuarios_query += ", autorizador.AutorizadorNome"
            
            usuarios_query += " ORDER BY u.Nome"
            
            print(f"[CONFIGURACOES] Executando query de usuários...")
            print(f"[CONFIGURACOES] Query: {usuarios_query[:500]}...")
            cur.execute(usuarios_query)
            usuarios_raw = cur.fetchall() or []
            
            print(f"[CONFIGURACOES] Usuários raw encontrados: {len(usuarios_raw)}")
            
            # Busca vínculo com médico separadamente (pode ser tabela separada)
            usuarios = []
            for u in usuarios_raw:
                usuario_id = u.get("UsuarioID")
                if not usuario_id:
                    continue
                
                # Combina marcas do usuário + marcas do perfil
                marcas_usuario = u.get("MarcasUsuario") or ""
                marcas_perfil = u.get("MarcasPerfil") or "" if tem_tabela_perfil_marcas else ""
                marcas_combinadas = []
                if marcas_usuario:
                    marcas_combinadas.extend([m.strip() for m in marcas_usuario.split(",") if m.strip()])
                if marcas_perfil:
                    marcas_combinadas.extend([m.strip() for m in marcas_perfil.split(",") if m.strip()])
                marcas_finais = ", ".join(sorted(set(marcas_combinadas))) if marcas_combinadas else None
                    
                usuario = {
                    "UsuarioID": usuario_id,
                    "Nome": u.get("Nome"),
                    "Email": u.get("Email"),
                    "Telefone": u.get("Telefone"),
                    "PerfilNome": u.get("PerfilNome"),
                    "Marcas": marcas_finais,
                    "OrientadorID": u.get("OrientadorID"),
                    "OrientadorNome": u.get("OrientadorNome"),
                    "AutorizadorID": u.get("AutorizadorID"),
                    "AutorizadorNome": u.get("AutorizadorNome"),
                    "MedicoCod": None,
                    "MedicoNome": None
                }
                
                # Garante que MedicoCod seja incluído se existir
                if usuario.get("MedicoCod") is None and usuario.get("MedicoNome"):
                    # Tenta buscar o código do médico pelo nome
                    try:
                        cur.execute("SELECT MedicoCod FROM medicos WHERE MedicoNome = %s LIMIT 1", (usuario.get("MedicoNome"),))
                        medico_cod_row = cur.fetchone()
                        if medico_cod_row:
                            usuario["MedicoCod"] = medico_cod_row.get("MedicoCod")
                    except:
                        pass
                
                # Busca vínculo com médico (pode ser tabela separada)
                if tem_tabela_medico:
                    try:
                        cur.execute("""
                            SELECT umed.MedicoCod, m.MedicoNome
                            FROM usuario_medico umed
                            LEFT JOIN medicos m ON m.MedicoCod = umed.MedicoCod
                            WHERE umed.UsuarioID = %s
                            LIMIT 1
                        """, (usuario_id,))
                        medico = cur.fetchone()
                        if medico and medico.get("MedicoCod"):
                            usuario["MedicoCod"] = medico.get("MedicoCod")
                            usuario["MedicoNome"] = medico.get("MedicoNome")
                    except Exception as e:
                        print(f"[AVISO] Erro ao buscar vínculo médico para usuário {usuario_id}: {e}")
                
                usuarios.append(usuario)
            
            print(f"[CONFIGURACOES] Usuários encontrados: {len(usuarios)}")
            if len(usuarios) > 0:
                print(f"[CONFIGURACOES] Primeiro usuário processado: {usuarios[0]}")
            
            # Busca orientadores
            cur.execute("""
                SELECT 
                    o.OrientadorID, o.OrientadorNome, 
                    GROUP_CONCAT(om.Marca SEPARATOR ', ') AS Marcas
                FROM orientadores o
                LEFT JOIN orientador_marcas om ON o.OrientadorID = om.OrientadorID
                WHERE o.Ativo = 1
                GROUP BY o.OrientadorID
                ORDER BY o.OrientadorNome
            """)
            orientadores = cur.fetchall() or []
            
            # Busca autorizadores (se a tabela existir, senão usa orientadores)
            autorizadores = []
            if tem_tabela_autorizadores:
                try:
                    cur.execute("SELECT AutorizadorID, AutorizadorNome FROM autorizadores WHERE Ativo = 1 ORDER BY AutorizadorNome")
                    autorizadores = cur.fetchall() or []
                except Exception as e:
                    print(f"[AVISO] Erro ao buscar autorizadores: {e}")
                    autorizadores = orientadores  # Fallback para orientadores
            else:
                # Se não há tabela autorizadores, usa orientadores como autorizadores
                autorizadores = orientadores
            
            # Busca médicos
            cur.execute("SELECT MedicoCod, MedicoNome FROM medicos ORDER BY MedicoNome")
            medicos = cur.fetchall() or []
            
            # Busca perfis (apenas para o select de usuários)
            # Busca perfis com suas marcas associadas
            cur.execute("SHOW TABLES LIKE 'perfil_marcas'")
            tem_tabela_perfil_marcas = cur.fetchone() is not None
            
            if tem_tabela_perfil_marcas:
                cur.execute("""
                    SELECT 
                        p.PerfilID, 
                        p.PerfilNome,
                        GROUP_CONCAT(DISTINCT pm.Marca ORDER BY pm.Marca SEPARATOR ', ') AS Marcas,
                        (SELECT GROUP_CONCAT(Modulo ORDER BY Modulo SEPARATOR ', ') FROM perfil_modulo WHERE PerfilID = p.PerfilID) AS Modulos
                    FROM perfis p
                    LEFT JOIN perfil_marcas pm ON pm.PerfilID = p.PerfilID
                    WHERE p.Ativo = 1
                    GROUP BY p.PerfilID, p.PerfilNome
                    ORDER BY p.PerfilNome
                """)
            else:
                cur.execute("""
                    SELECT 
                        p.PerfilID, 
                        p.PerfilNome,
                        NULL AS Marcas,
                        (SELECT GROUP_CONCAT(Modulo ORDER BY Modulo SEPARATOR ', ') FROM perfil_modulo WHERE PerfilID = p.PerfilID) AS Modulos
                    FROM perfis p
                    WHERE p.Ativo = 1
                    ORDER BY p.PerfilNome
                """)
            perfis = cur.fetchall() or []
            
            print(f"[CONFIGURACOES] Orientadores encontrados: {len(orientadores)}")
            print(f"[CONFIGURACOES] Médicos encontrados: {len(medicos)}")
            print(f"[CONFIGURACOES] Perfis encontrados: {len(perfis)}")

            # Marcas disponíveis para os seletores (usuário/orientador). Antes era
            # uma lista fixa e antiga do NAJA ('OFTA','VC',...) que não batia com a
            # marca real do sistema no MV ('MAX DAY OFTALMO'), então não dava para
            # vincular. Agora sai da união das marcas realmente usadas.
            marcas_disponiveis = _coletar_marcas_disponiveis(cur)

        finally:
            cur.close()
            conn.close()

        resp = make_response(render_template(
            "config_usuarios.html",
            usuarios=usuarios,
            orientadores=orientadores,
            autorizadores=autorizadores,
            medicos=medicos,
            perfis=perfis,
            marcas_disponiveis=marcas_disponiveis
        ))
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp
    except Exception as e:
        print(f"[ERRO] Erro ao carregar página de configurações: {e}")
        import traceback
        traceback.print_exc()
        return f"<h1>Erro ao carregar configurações</h1><p>{str(e)}</p><pre>{traceback.format_exc()}</pre>", 500


# ==============================================================
# 🔹 API — Obter usuário por ID (para modal de edição)
# ==============================================================
@bp.route("/usuario/<int:usuario_id>", methods=["GET"])
@login_required
def obter_usuario(usuario_id):
    try:
        usuario = executar_query("SELECT UsuarioID, Nome, Email, Telefone, PerfilID, SSO_Identificador, Login FROM usuarios WHERE UsuarioID=%s", (usuario_id,), fetch=True)
        marcas = executar_query("SELECT Marca FROM usuario_marcas WHERE UsuarioID=%s", (usuario_id,), fetch=True)
        tem_senha_row = executar_query("SELECT 1 FROM usuarios WHERE UsuarioID=%s AND SenhaHash IS NOT NULL AND SenhaHash != ''", (usuario_id,), fetch=True)
        u = usuario[0] if usuario else None
        if u:
            sso = (u.get("SSO_Identificador") or "").strip()
            login = (u.get("Login") or "").strip() or sso
            u["TemAD"] = bool(sso)
            u["TemLocal"] = bool(login and tem_senha_row)
            u["Login"] = login
        return jsonify(success=True, usuario=u, marcas=[m["Marca"] for m in marcas])
    except Exception as e:
        print("[ERRO] Erro ao obter usuário:", e)
        return jsonify(success=False, error=str(e)), 500


# ==============================================================
# 🔹 API — Criar usuário (com auditoria)
# ==============================================================
@bp.route("/usuario", methods=["POST"])
@login_required
def criar_usuario():
    from werkzeug.security import generate_password_hash

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao

    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json

        nome = data.get("Nome")
        email = data.get("Email")
        telefone = data.get("Telefone")
        perfil_id = data.get("PerfilID")
        marcas = data.get("Marcas", [])
        tem_ad = data.get("TemAD", False)
        tem_local = data.get("TemLocal", False)
        login = (data.get("Login") or "").strip()
        senha = data.get("Senha") or ""

        if not tem_ad and not tem_local:
            return jsonify(success=False, error="Marque ao menos uma opção: Acesso por domínio ou Senha local."), 400
        if not login:
            return jsonify(success=False, error="Login é obrigatório."), 400
        if tem_local and not senha:
            return jsonify(success=False, error="Senha é obrigatória quando marcar senha local."), 400

        sso_id = login if tem_ad else ""
        login_col = login if tem_local else None
        senha_hash = generate_password_hash(senha, method="pbkdf2:sha256") if tem_local and senha else None

        cur.execute("SELECT UsuarioID FROM usuarios WHERE Login=%s OR SSO_Identificador=%s", (login, login))
        existente = cur.fetchone()
        if existente:
            return jsonify(success=False, error="Já existe usuário com este login."), 400

        cur.execute("""
            INSERT INTO usuarios (Nome, Email, Telefone, PerfilID, Ativo, SSO_Identificador, Login, SenhaHash)
            VALUES (%s, %s, %s, %s, 1, %s, %s, %s)
        """, (nome, email, telefone, perfil_id, sso_id, login_col, senha_hash))
        novo_id = cur.lastrowid

        if marcas:
            cur.executemany("INSERT INTO usuario_marcas (UsuarioID, Marca) VALUES (%s, %s)", [(novo_id, m) for m in marcas])

        auditar_acao(
            modulo="Configurações",
            acao="INSERIR",
            descricao=f"Usuário '{nome}' criado por {usuario_nome}.",
            solicitacao_id=None,
            campos={
                "Nome": ["", nome],
                "Email": ["", email],
                "Perfil": ["", perfil_id],
                "Marcas": ["", ", ".join(marcas)],
                "Usuário": ["", usuario_nome],
            },
            origem="SGC"
        )

        conn.commit()
        return jsonify(success=True, usuario_id=novo_id)

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao criar usuário:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Atualizar usuário (com auditoria)
# ==============================================================
@bp.route("/usuario/<int:usuario_id>", methods=["PUT"])
@login_required
def atualizar_usuario(usuario_id):
    from werkzeug.security import generate_password_hash

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao

    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        nome = data.get("Nome")
        email = data.get("Email")
        telefone = data.get("Telefone")
        perfil_id = data.get("PerfilID")
        marcas = data.get("Marcas", [])
        tem_ad = data.get("TemAD", False)
        tem_local = data.get("TemLocal", False)
        login = (data.get("Login") or "").strip()
        senha = data.get("Senha") or ""

        if not tem_ad and not tem_local:
            return jsonify(success=False, error="Marque ao menos uma opção: Acesso por domínio ou Senha local."), 400
        if not login:
            return jsonify(success=False, error="Login é obrigatório."), 400

        sso_id = login if tem_ad else ""
        login_col = login if tem_local else None
        if tem_local:
            if senha:
                senha_hash = generate_password_hash(senha, method="pbkdf2:sha256")
            else:
                cur.execute("SELECT SenhaHash FROM usuarios WHERE UsuarioID=%s", (usuario_id,))
                row = cur.fetchone()
                senha_hash = row.get("SenhaHash") if row else None
                if not senha_hash:
                    return jsonify(success=False, error="Senha é obrigatória ao marcar senha local pela primeira vez."), 400
        else:
            senha_hash = None

        cur.execute("SELECT UsuarioID FROM usuarios WHERE (Login=%s OR SSO_Identificador=%s) AND UsuarioID!=%s", (login, login, usuario_id))
        if cur.fetchone():
            return jsonify(success=False, error="Já existe outro usuário com este login."), 400

        cur.execute("""
            UPDATE usuarios 
            SET Nome=%s, Email=%s, Telefone=%s, PerfilID=%s, SSO_Identificador=%s, Login=%s, SenhaHash=%s
            WHERE UsuarioID=%s
        """, (nome, email, telefone, perfil_id, sso_id, login_col, senha_hash, usuario_id))

        cur.execute("DELETE FROM usuario_marcas WHERE UsuarioID=%s", (usuario_id,))
        if marcas:
            cur.executemany("INSERT INTO usuario_marcas (UsuarioID, Marca) VALUES (%s, %s)", [(usuario_id, m) for m in marcas])

        auditar_acao(
            modulo="Configurações",
            acao="EDITAR",
            descricao=f"Usuário '{nome}' atualizado por {usuario_nome}.",
            solicitacao_id=None,
            campos={
                "Nome": ["", nome],
                "Email": ["", email],
                "Perfil": ["", perfil_id],
                "Marcas": ["", ", ".join(marcas)],
                "Usuário": ["", usuario_nome],
            },
            origem="SGC"
        )

        conn.commit()
        return jsonify(success=True)

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao atualizar usuário:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Desativar usuário (com auditoria)
# ==============================================================
@bp.route("/usuario/<int:usuario_id>/desativar", methods=["POST"])
@login_required
def desativar_usuario(usuario_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao

    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        cur.execute("SELECT Nome FROM usuarios WHERE UsuarioID=%s", (usuario_id,))
        row = cur.fetchone()
        nome = row["Nome"] if row else "Desconhecido"

        cur.execute("UPDATE usuarios SET Ativo = 0 WHERE UsuarioID = %s", (usuario_id,))

        auditar_acao(
            modulo="Configurações",
            acao="DESATIVAR",
            descricao=f"Usuário '{nome}' desativado por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Nome": ["", nome], "Usuário": ["", usuario_nome]},
            origem="SGC"
        )

        conn.commit()
        return jsonify(success=True)

    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao desativar usuário:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Orientador (CRUD)
# ==============================================================
@bp.route("/orientador/<int:orientador_id>", methods=["GET"])
@login_required
def obter_orientador(orientador_id):
    try:
        orientador = executar_query(
            "SELECT OrientadorID, OrientadorNome FROM orientadores WHERE OrientadorID=%s",
            (orientador_id,), fetch=True
        )
        marcas = executar_query(
            "SELECT Marca FROM orientador_marcas WHERE OrientadorID=%s",
            (orientador_id,), fetch=True
        )
        return jsonify(
            success=True,
            orientador=orientador[0] if orientador else None,
            marcas=[m["Marca"] for m in marcas]
        )
    except Exception as e:
        print("[ERRO] Erro ao obter orientador:", e)
        return jsonify(success=False, error=str(e)), 500


@bp.route("/orientador", methods=["POST"])
@login_required
def criar_orientador():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao

    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        nome = (data.get("OrientadorNome") or "").strip()
        marcas = data.get("Marcas") or []

        if not nome:
            return jsonify(success=False, error="Nome do orientador é obrigatório."), 400

        cur.execute(
            "INSERT INTO orientadores (OrientadorNome, Ativo) VALUES (%s, 1)",
            (nome,)
        )
        novo_id = cur.lastrowid

        if marcas:
            cur.executemany(
                "INSERT INTO orientador_marcas (OrientadorID, Marca) VALUES (%s, %s)",
                [(novo_id, m) for m in marcas]
            )

        auditar_acao(
            modulo="Configurações",
            acao="INSERIR",
            descricao=f"Orientador '{nome}' criado por {usuario_nome}.",
            solicitacao_id=None,
            campos={"OrientadorNome": ["", nome], "Marcas": ["", ", ".join(marcas)], "Usuário": ["", usuario_nome]},
            origem="SGC"
        )
        conn.commit()
        return jsonify(success=True, orientador_id=novo_id)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao criar orientador:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/orientador/<int:orientador_id>", methods=["PUT"])
@login_required
def atualizar_orientador(orientador_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao

    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        nome = (data.get("OrientadorNome") or "").strip()
        marcas = data.get("Marcas") or []

        if not nome:
            return jsonify(success=False, error="Nome do orientador é obrigatório."), 400

        cur.execute(
            "UPDATE orientadores SET OrientadorNome=%s WHERE OrientadorID=%s",
            (nome, orientador_id)
        )
        cur.execute("DELETE FROM orientador_marcas WHERE OrientadorID=%s", (orientador_id,))
        if marcas:
            cur.executemany(
                "INSERT INTO orientador_marcas (OrientadorID, Marca) VALUES (%s, %s)",
                [(orientador_id, m) for m in marcas]
            )

        auditar_acao(
            modulo="Configurações",
            acao="EDITAR",
            descricao=f"Orientador '{nome}' atualizado por {usuario_nome}.",
            solicitacao_id=None,
            campos={"OrientadorNome": ["", nome], "Marcas": ["", ", ".join(marcas)], "Usuário": ["", usuario_nome]},
            origem="SGC"
        )
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao atualizar orientador:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Desativar orientador (com auditoria)
# ==============================================================
@bp.route("/orientador/<int:orientador_id>/desativar", methods=["POST"])
@login_required
def desativar_orientador(orientador_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao

    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        cur.execute("SELECT OrientadorNome FROM orientadores WHERE OrientadorID=%s", (orientador_id,))
        row = cur.fetchone()
        nome = row["OrientadorNome"] if row else "Desconhecido"

        cur.execute("UPDATE orientadores SET Ativo = 0 WHERE OrientadorID = %s", (orientador_id,))

        auditar_acao(
            modulo="Configurações",
            acao="DESATIVAR",
            descricao=f"Orientador '{nome}' desativado por {usuario_nome}.",
            solicitacao_id=None,
            campos={"OrientadorNome": ["", nome], "Usuário": ["", usuario_nome]},
            origem="SGC"
        )
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao desativar orientador:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Vínculos
# ==============================================================
@bp.route("/vinculo_orientador", methods=["POST"])
@login_required
def vincular_orientador():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        usuario_id = data.get("UsuarioID")
        orientador_id = data.get("DestinoID")

        print(f"[VINCULO_ORIENTADOR] Dados recebidos: UsuarioID={usuario_id}, DestinoID={orientador_id}")

        if not usuario_id or not orientador_id:
            return jsonify(success=False, error="Campos obrigatórios."), 400

        # Busca nome do usuário e orientador para auditoria
        cur.execute("SELECT Nome FROM usuarios WHERE UsuarioID = %s", (usuario_id,))
        usuario_row = cur.fetchone()
        usuario_nome_vinculado = usuario_row["Nome"] if usuario_row else "Desconhecido"
        
        cur.execute("SELECT OrientadorNome FROM orientadores WHERE OrientadorID = %s", (orientador_id,))
        orientador_row = cur.fetchone()
        orientador_nome = orientador_row["OrientadorNome"] if orientador_row else "Desconhecido"

        print(f"[VINCULO_ORIENTADOR] Vinculando usuário '{usuario_nome_vinculado}' ao orientador '{orientador_nome}'")

        # Atualiza diretamente na tabela usuarios (coluna OrientadorID)
        cur.execute("""
            UPDATE usuarios 
            SET OrientadorID = %s
            WHERE UsuarioID = %s
        """, (orientador_id, usuario_id))
        
        print(f"[VINCULO_ORIENTADOR] Vínculo atualizado com sucesso")

        auditar_acao(
            modulo="Configurações",
            acao="VINCULAR",
            descricao=f"Usuário '{usuario_nome_vinculado}' vinculado ao orientador '{orientador_nome}' por {usuario_nome}.",
            solicitacao_id=None,
            campos={
                "Usuário": ["", usuario_nome_vinculado],
                "Orientador": ["", orientador_nome],
                "Ação": ["", "Vincular"]
            },
            origem="SGC"
        )

        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao vincular orientador:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/vinculo_autorizador", methods=["POST"])
@login_required
def vincular_autorizador():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        usuario_id = data.get("UsuarioID")
        autorizador_id = data.get("DestinoID")

        print(f"[VINCULO_AUTORIZADOR] Dados recebidos: UsuarioID={usuario_id}, DestinoID={autorizador_id}")

        if not usuario_id or not autorizador_id:
            return jsonify(success=False, error="Campos obrigatórios."), 400

        # Busca nome do usuário e autorizador para auditoria
        cur.execute("SELECT Nome FROM usuarios WHERE UsuarioID = %s", (usuario_id,))
        usuario_row = cur.fetchone()
        usuario_nome_vinculado = usuario_row["Nome"] if usuario_row else "Desconhecido"
        
        # Verifica se existe tabela autorizadores ou usa orientadores
        cur.execute("SHOW TABLES LIKE 'autorizadores'")
        tem_autorizadores = cur.fetchone() is not None
        
        if tem_autorizadores:
            cur.execute("SELECT AutorizadorNome FROM autorizadores WHERE AutorizadorID = %s", (autorizador_id,))
            autorizador_row = cur.fetchone()
            autorizador_nome = autorizador_row["AutorizadorNome"] if autorizador_row else "Desconhecido"
        else:
            cur.execute("SELECT OrientadorNome FROM orientadores WHERE OrientadorID = %s", (autorizador_id,))
            autorizador_row = cur.fetchone()
            autorizador_nome = autorizador_row["OrientadorNome"] if autorizador_row else "Desconhecido"

        print(f"[VINCULO_AUTORIZADOR] Vinculando usuário '{usuario_nome_vinculado}' ao autorizador '{autorizador_nome}'")

        # Atualiza diretamente na tabela usuarios (coluna AutorizadorID)
        cur.execute("""
            UPDATE usuarios 
            SET AutorizadorID = %s
            WHERE UsuarioID = %s
        """, (autorizador_id, usuario_id))
        
        print(f"[VINCULO_AUTORIZADOR] Vínculo atualizado com sucesso")

        auditar_acao(
            modulo="Configurações",
            acao="VINCULAR",
            descricao=f"Usuário '{usuario_nome_vinculado}' vinculado ao autorizador '{autorizador_nome}' por {usuario_nome}.",
            solicitacao_id=None,
            campos={
                "Usuário": ["", usuario_nome_vinculado],
                "Autorizador": ["", autorizador_nome],
                "Ação": ["", "Vincular"]
            },
            origem="SGC"
        )

        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao vincular autorizador:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/vinculo_medico", methods=["POST"])
@login_required
def vincular_medico():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        usuario_id = data.get("UsuarioID")
        medico_cod = data.get("MedicoCod")

        print(f"[VINCULO_MEDICO] Dados recebidos: UsuarioID={usuario_id}, MedicoCod={medico_cod}")

        if not usuario_id or not medico_cod:
            return jsonify(success=False, error="Usuário e médico são obrigatórios."), 400

        # Busca nome do usuário e médico para auditoria
        cur.execute("SELECT Nome FROM usuarios WHERE UsuarioID = %s", (usuario_id,))
        usuario_row = cur.fetchone()
        usuario_nome_vinculado = usuario_row["Nome"] if usuario_row else "Desconhecido"
        
        cur.execute("SELECT MedicoNome FROM medicos WHERE MedicoCod = %s", (medico_cod,))
        medico_row = cur.fetchone()
        medico_nome = medico_row["MedicoNome"] if medico_row else "Desconhecido"

        print(f"[VINCULO_MEDICO] Vinculando usuário '{usuario_nome_vinculado}' ao médico '{medico_nome}'")

        # Remove vínculo existente e cria novo
        cur.execute("DELETE FROM usuario_medico WHERE UsuarioID = %s", (usuario_id,))
        cur.execute(
            "INSERT INTO usuario_medico (UsuarioID, MedicoCod) VALUES (%s, %s)",
            (usuario_id, medico_cod)
        )
        
        print(f"[VINCULO_MEDICO] Vínculo criado com sucesso")

        auditar_acao(
            modulo="Configurações",
            acao="VINCULAR",
            descricao=f"Usuário '{usuario_nome_vinculado}' vinculado ao médico '{medico_nome}' por {usuario_nome}.",
            solicitacao_id=None,
            campos={
                "Usuário": ["", usuario_nome_vinculado],
                "Médico": ["", medico_nome],
                "Ação": ["", "Vincular"]
            },
            origem="SGC"
        )

        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao vincular médico:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Médico (cadastro local para vínculos)
# ==============================================================
@bp.route("/vinculo_orientador/remover", methods=["POST"])
@login_required
def remover_vinculo_orientador():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        usuario_id = data.get("UsuarioID")

        if not usuario_id:
            return jsonify(success=False, error="Usuário é obrigatório."), 400

        cur.execute("SELECT Nome FROM usuarios WHERE UsuarioID = %s", (usuario_id,))
        usuario_row = cur.fetchone()
        usuario_nome_vinculado = usuario_row["Nome"] if usuario_row else "Desconhecido"

        # Remove vínculo atualizando a coluna OrientadorID para NULL na tabela usuarios
        cur.execute("UPDATE usuarios SET OrientadorID = NULL WHERE UsuarioID = %s", (usuario_id,))

        auditar_acao(
            modulo="Configurações",
            acao="REMOVER_VINCULO",
            descricao=f"Vínculo de orientador removido do usuário '{usuario_nome_vinculado}' por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Usuário": ["", usuario_nome_vinculado], "Ação": ["", "Remover vínculo orientador"]},
            origem="SGC"
        )

        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao remover vínculo orientador:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/vinculo_autorizador/remover", methods=["POST"])
@login_required
def remover_vinculo_autorizador():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        usuario_id = data.get("UsuarioID")

        if not usuario_id:
            return jsonify(success=False, error="Usuário é obrigatório."), 400

        cur.execute("SELECT Nome FROM usuarios WHERE UsuarioID = %s", (usuario_id,))
        usuario_row = cur.fetchone()
        usuario_nome_vinculado = usuario_row["Nome"] if usuario_row else "Desconhecido"

        # Remove vínculo atualizando a coluna AutorizadorID para NULL na tabela usuarios
        cur.execute("UPDATE usuarios SET AutorizadorID = NULL WHERE UsuarioID = %s", (usuario_id,))

        auditar_acao(
            modulo="Configurações",
            acao="REMOVER_VINCULO",
            descricao=f"Vínculo de autorizador removido do usuário '{usuario_nome_vinculado}' por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Usuário": ["", usuario_nome_vinculado], "Ação": ["", "Remover vínculo autorizador"]},
            origem="SGC"
        )

        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao remover vínculo autorizador:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/vinculo_medico/remover", methods=["POST"])
@login_required
def remover_vinculo_medico():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        usuario_id = data.get("UsuarioID")

        if not usuario_id:
            return jsonify(success=False, error="Usuário é obrigatório."), 400

        cur.execute("SELECT Nome FROM usuarios WHERE UsuarioID = %s", (usuario_id,))
        usuario_row = cur.fetchone()
        usuario_nome_vinculado = usuario_row["Nome"] if usuario_row else "Desconhecido"

        cur.execute("DELETE FROM usuario_medico WHERE UsuarioID = %s", (usuario_id,))

        auditar_acao(
            modulo="Configurações",
            acao="REMOVER_VINCULO",
            descricao=f"Vínculo de médico removido do usuário '{usuario_nome_vinculado}' por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Usuário": ["", usuario_nome_vinculado], "Ação": ["", "Remover vínculo médico"]},
            origem="SGC"
        )

        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao remover vínculo médico:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/medico", methods=["POST"])
@login_required
def criar_medico():
    data = request.json
    nome = (data.get("MedicoNome") or "").strip()

    if not nome:
        return jsonify(success=False, error="Nome do médico é obrigatório."), 400

    _ensure_medicos_table()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cod = "MED" + str(int(time.time() * 1000)) + str(random.randint(100, 999))
        cur.execute(
            "INSERT INTO medicos (MedicoCod, MedicoNome) VALUES (%s, %s)",
            (cod, nome)
        )
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        err = str(e).lower()
        if "duplicate" in err or "1062" in err:
            return jsonify(success=False, error="Já existe um médico com este código."), 400
        print("[ERRO] Erro ao criar médico:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Médico (GET, PUT, DELETE)
# ==============================================================
@bp.route("/medico/<medico_cod>", methods=["GET"])
@login_required
def obter_medico(medico_cod):
    try:
        medico = executar_query("SELECT * FROM medicos WHERE MedicoCod=%s", (medico_cod,), fetch=True)
        return jsonify(success=True, medico=medico[0] if medico else None)
    except Exception as e:
        print("[ERRO] Erro ao obter médico:", e)
        return jsonify(success=False, error=str(e)), 500


@bp.route("/medico/<medico_cod>", methods=["PUT"])
@login_required
def atualizar_medico(medico_cod):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        novo_cod = data.get("MedicoCod", "").strip()
        nome = data.get("MedicoNome", "").strip()
        
        if not novo_cod or not nome:
            return jsonify(success=False, error="Código e nome são obrigatórios."), 400
        
        cur.execute("UPDATE medicos SET MedicoCod=%s, MedicoNome=%s WHERE MedicoCod=%s", 
                   (novo_cod, nome, medico_cod))
        
        auditar_acao(
            modulo="Configurações",
            acao="EDITAR",
            descricao=f"Médico '{medico_cod}' atualizado para '{novo_cod}' por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Médico": [medico_cod, novo_cod], "Nome": ["", nome]},
            origem="SGC"
        )
        
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao atualizar médico:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/medico/<medico_cod>", methods=["DELETE"])
@login_required
def excluir_medico(medico_cod):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        
        cur.execute("SELECT MedicoNome FROM medicos WHERE MedicoCod=%s", (medico_cod,))
        medico = cur.fetchone()
        medico_nome = medico["MedicoNome"] if medico else "Desconhecido"
        
        cur.execute("DELETE FROM medicos WHERE MedicoCod=%s", (medico_cod,))
        
        auditar_acao(
            modulo="Configurações",
            acao="EXCLUIR",
            descricao=f"Médico '{medico_nome}' ({medico_cod}) excluído por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Médico": [medico_cod, ""]},
            origem="SGC"
        )
        
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao excluir médico:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Perfil (CRUD)
# ==============================================================
@bp.route("/perfil/<int:perfil_id>", methods=["GET"])
@login_required
def obter_perfil(perfil_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM perfis WHERE PerfilID=%s", (perfil_id,))
        perfil = cur.fetchone()
        
        # Busca marcas do perfil se a tabela existir
        if perfil:
            cur.execute("SHOW TABLES LIKE 'perfil_marcas'")
            tem_tabela_perfil_marcas = cur.fetchone() is not None
            
            if tem_tabela_perfil_marcas:
                cur.execute("SELECT Marca FROM perfil_marcas WHERE PerfilID=%s", (perfil_id,))
                marcas_rows = cur.fetchall()
                perfil["Marcas"] = [row["Marca"] for row in marcas_rows]
            else:
                perfil["Marcas"] = []
            
            # Busca módulos do perfil (menus de acesso)
            cur.execute("SELECT Modulo FROM perfil_modulo WHERE PerfilID=%s", (perfil_id,))
            modulos_rows = cur.fetchall()
            perfil["Modulos"] = [row["Modulo"] for row in modulos_rows]
        
        return jsonify(success=True, perfil=perfil)
    except Exception as e:
        print("[ERRO] Erro ao obter perfil:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/perfil", methods=["POST"])
@login_required
def criar_perfil():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        nome = (data.get("PerfilNome") or "").strip()
        
        if not nome:
            return jsonify(success=False, error="Nome do perfil é obrigatório."), 400
        
        cur.execute("INSERT INTO perfis (PerfilNome) VALUES (%s)", (nome,))
        perfil_id = cur.lastrowid
        
        # Adiciona módulos ao perfil (menus de acesso)
        modulos = data.get("Modulos", [])
        if modulos:
            cur.executemany("INSERT INTO perfil_modulo (PerfilID, Modulo) VALUES (%s, %s)", [(perfil_id, m) for m in modulos])
        
        # Adiciona marcas ao perfil se fornecidas
        marcas = data.get("Marcas", [])
        if marcas:
            cur.execute("SHOW TABLES LIKE 'perfil_marcas'")
            tem_tabela_perfil_marcas = cur.fetchone() is not None
            
            if tem_tabela_perfil_marcas:
                cur.executemany("INSERT INTO perfil_marcas (PerfilID, Marca) VALUES (%s, %s)", [(perfil_id, m) for m in marcas])
        
        campos_auditoria = {"Perfil": ["", nome]}
        if modulos:
            campos_auditoria["Módulos"] = ["", ", ".join(sorted(modulos))]
        if marcas:
            campos_auditoria["Marcas"] = ["", ", ".join(sorted(marcas))]
        
        auditar_acao(
            modulo="Configurações",
            acao="CRIAR",
            descricao=f"Perfil '{nome}' criado por {usuario_nome}.",
            solicitacao_id=None,
            campos=campos_auditoria,
            origem="SGC"
        )
        
        conn.commit()
        return jsonify(success=True, perfil_id=perfil_id)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao criar perfil:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/perfil/<int:perfil_id>", methods=["PUT"])
@login_required
def atualizar_perfil(perfil_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        nome = (data.get("PerfilNome") or "").strip()
        marcas = data.get("Marcas", [])
        
        if not nome:
            return jsonify(success=False, error="Nome do perfil é obrigatório."), 400
        
        cur.execute("SELECT PerfilNome FROM perfis WHERE PerfilID=%s", (perfil_id,))
        perfil_antigo = cur.fetchone()
        nome_antigo = perfil_antigo["PerfilNome"] if perfil_antigo else ""
        
        # Busca marcas antigas para auditoria antes de deletar
        cur.execute("SHOW TABLES LIKE 'perfil_marcas'")
        tem_tabela_perfil_marcas = cur.fetchone() is not None
        
        marcas_antigas = ""
        if tem_tabela_perfil_marcas:
            cur.execute("SELECT GROUP_CONCAT(Marca ORDER BY Marca SEPARATOR ', ') AS Marcas FROM perfil_marcas WHERE PerfilID=%s", (perfil_id,))
            marcas_antigas_row = cur.fetchone()
            marcas_antigas = marcas_antigas_row["Marcas"] if marcas_antigas_row and marcas_antigas_row["Marcas"] else ""
        
        cur.execute("UPDATE perfis SET PerfilNome=%s WHERE PerfilID=%s", (nome, perfil_id))
        
        # Atualiza módulos do perfil (menus de acesso)
        modulos = data.get("Modulos", [])
        cur.execute("SELECT GROUP_CONCAT(Modulo ORDER BY Modulo SEPARATOR ', ') AS Modulos FROM perfil_modulo WHERE PerfilID=%s", (perfil_id,))
        mod_row = cur.fetchone()
        modulos_antigos = mod_row["Modulos"] if mod_row and mod_row.get("Modulos") else ""
        cur.execute("DELETE FROM perfil_modulo WHERE PerfilID=%s", (perfil_id,))
        if modulos:
            cur.executemany("INSERT INTO perfil_modulo (PerfilID, Modulo) VALUES (%s, %s)", [(perfil_id, m) for m in modulos])
        
        # Atualiza marcas do perfil (se a tabela existir)
        if tem_tabela_perfil_marcas:
            # Remove marcas antigas
            cur.execute("DELETE FROM perfil_marcas WHERE PerfilID=%s", (perfil_id,))
            # Adiciona novas marcas
            if marcas:
                cur.executemany("INSERT INTO perfil_marcas (PerfilID, Marca) VALUES (%s, %s)", [(perfil_id, m) for m in marcas])
        
        modulos_novos = ", ".join(sorted(modulos)) if modulos else ""
        campos_auditoria = {"Perfil": [nome_antigo, nome], "Módulos": [modulos_antigos, modulos_novos]}
        if tem_tabela_perfil_marcas:
            marcas_novas = ", ".join(sorted(marcas)) if marcas else ""
            campos_auditoria["Marcas"] = [marcas_antigas, marcas_novas]
        
        auditar_acao(
            modulo="Configurações",
            acao="EDITAR",
            descricao=f"Perfil '{nome_antigo}' atualizado para '{nome}' por {usuario_nome}.",
            solicitacao_id=None,
            campos=campos_auditoria,
            origem="SGC"
        )
        
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao atualizar perfil:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/perfil/<int:perfil_id>/desativar", methods=["POST"])
@login_required
def desativar_perfil(perfil_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        
        cur.execute("SELECT PerfilNome FROM perfis WHERE PerfilID=%s", (perfil_id,))
        perfil = cur.fetchone()
        perfil_nome = perfil["PerfilNome"] if perfil else "Desconhecido"
        
        cur.execute("UPDATE perfis SET Ativo=0 WHERE PerfilID=%s", (perfil_id,))
        
        auditar_acao(
            modulo="Configurações",
            acao="DESATIVAR",
            descricao=f"Perfil '{perfil_nome}' desativado por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Perfil": [perfil_nome, "Desativado"]},
            origem="SGC"
        )
        
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao desativar perfil:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Autorizador (CRUD)
# ==============================================================
@bp.route("/autorizador/<int:autorizador_id>", methods=["GET"])
@login_required
def obter_autorizador(autorizador_id):
    try:
        autorizador = executar_query("SELECT * FROM autorizadores WHERE AutorizadorID=%s", (autorizador_id,), fetch=True)
        return jsonify(success=True, autorizador=autorizador[0] if autorizador else None)
    except Exception as e:
        print("[ERRO] Erro ao obter autorizador:", e)
        return jsonify(success=False, error=str(e)), 500


@bp.route("/autorizador", methods=["POST"])
@login_required
def criar_autorizador():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        nome = (data.get("AutorizadorNome") or "").strip()
        
        if not nome:
            return jsonify(success=False, error="Nome do autorizador é obrigatório."), 400
        
        cur.execute("INSERT INTO autorizadores (AutorizadorNome) VALUES (%s)", (nome,))
        autorizador_id = cur.lastrowid
        
        auditar_acao(
            modulo="Configurações",
            acao="CRIAR",
            descricao=f"Autorizador '{nome}' criado por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Autorizador": ["", nome]},
            origem="SGC"
        )
        
        conn.commit()
        return jsonify(success=True, autorizador_id=autorizador_id)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao criar autorizador:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/autorizador/<int:autorizador_id>", methods=["PUT"])
@login_required
def atualizar_autorizador(autorizador_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        nome = (data.get("AutorizadorNome") or "").strip()
        
        if not nome:
            return jsonify(success=False, error="Nome do autorizador é obrigatório."), 400
        
        cur.execute("SELECT AutorizadorNome FROM autorizadores WHERE AutorizadorID=%s", (autorizador_id,))
        autorizador_antigo = cur.fetchone()
        nome_antigo = autorizador_antigo["AutorizadorNome"] if autorizador_antigo else ""
        
        cur.execute("UPDATE autorizadores SET AutorizadorNome=%s WHERE AutorizadorID=%s", (nome, autorizador_id))
        
        auditar_acao(
            modulo="Configurações",
            acao="EDITAR",
            descricao=f"Autorizador '{nome_antigo}' atualizado para '{nome}' por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Autorizador": [nome_antigo, nome]},
            origem="SGC"
        )
        
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao atualizar autorizador:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/autorizador/<int:autorizador_id>/desativar", methods=["POST"])
@login_required
def desativar_autorizador(autorizador_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        
        cur.execute("SELECT AutorizadorNome FROM autorizadores WHERE AutorizadorID=%s", (autorizador_id,))
        autorizador = cur.fetchone()
        autorizador_nome = autorizador["AutorizadorNome"] if autorizador else "Desconhecido"
        
        cur.execute("UPDATE autorizadores SET Ativo=0 WHERE AutorizadorID=%s", (autorizador_id,))
        
        auditar_acao(
            modulo="Configurações",
            acao="DESATIVAR",
            descricao=f"Autorizador '{autorizador_nome}' desativado por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Autorizador": [autorizador_nome, "Desativado"]},
            origem="SGC"
        )
        
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao desativar autorizador:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 Tabela de transições de status
# ==============================================================
def _ensure_status_transicao_table(cur):
    """Cria tabela status_transicao e popula com regras padrão se vazia."""
    if _ja_verificado("status_transicao"):
        return
    cur.execute("""
        CREATE TABLE IF NOT EXISTS status_transicao (
            StatusOrigemID INT NOT NULL,
            StatusDestinoID INT NOT NULL,
            PRIMARY KEY (StatusOrigemID, StatusDestinoID),
            INDEX idx_origem (StatusOrigemID)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cur.execute("SELECT COUNT(*) AS c FROM status_transicao")
    row = cur.fetchone()
    if isinstance(row, dict):
        count = row.get("c", 0) or 0
    elif isinstance(row, (tuple, list)) and row:
        count = row[0]
    else:
        count = 0
    if count == 0:
        # Regras padrão (extraídas do autorizacao.py)
        regras_padrao = [
            (2, 17), (2, 18), (3, 17), (3, 18),
            (4, 5), (4, 12), (4, 22), (4, 23),
            (5, 6), (5, 7), (6, 8), (6, 9), (6, 10), (6, 11), (6, 13), (6, 19),
            (7, 5), (8, 7), (9, 10), (9, 12), (10, 12), (10, 13),
            (11, 5), (11, 24), (12, 13), (12, 14), (12, 24),
            (13, 6), (13, 19), (16, 12), (16, 5), (16, 13),
            (18, 2), (17, 4), (19, 12), (21, 4),
            (22, 5), (22, 12), (22, 24), (23, 12), (23, 24), (24, 4)
        ]
        try:
            cur.executemany(
                "INSERT IGNORE INTO status_transicao (StatusOrigemID, StatusDestinoID) VALUES (%s, %s)",
                regras_padrao
            )
            _commit_do_cursor(cur)
        except Exception as e:
            print(f"[CONFIGURACOES] Aviso ao popular status_transicao: {e}")


# ==============================================================
# 🔹 Tabela status_etapas_tela (lista e ordem de etapas por tela)
# ==============================================================
def _ensure_status_etapas_tela_table(cur):
    """Cria tabela status_etapas_tela e popula com valores padrão se vazia."""
    if _ja_verificado("status_etapas_tela"):
        return
    cur.execute("""
        CREATE TABLE IF NOT EXISTS status_etapas_tela (
            Tela VARCHAR(50) NOT NULL,
            StatusID INT NOT NULL,
            Ordem INT NOT NULL DEFAULT 1,
            PRIMARY KEY (Tela, StatusID),
            INDEX idx_tela (Tela)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cur.execute("SELECT COUNT(*) as c FROM status_etapas_tela")
    row = cur.fetchone()
    count = (row.get("c", row.get("COUNT(*)", 0)) if isinstance(row, dict) else (row[0] if row else 0)) if row else 0
    if count == 0:
        etapas_padrao = [
            ("autorizacao", 5, 1), ("autorizacao", 6, 2), ("autorizacao", 8, 3), ("autorizacao", 21, 4),
            ("autorizacao", 22, 5), ("autorizacao", 9, 6), ("autorizacao", 10, 7), ("autorizacao", 12, 8),
            ("autorizacao", 11, 9), ("autorizacao", 13, 10),
            ("autorizacao_orientador", 4, 1), ("autorizacao_orientador", 22, 2), ("autorizacao_orientador", 23, 3),
            ("autorizacao_orientador", 7, 4), ("autorizacao_orientador", 10, 5), ("autorizacao_orientador", 11, 6),
            ("autorizacao_orientador", 12, 7), ("autorizacao_orientador", 19, 8), ("autorizacao_orientador", 24, 9),
            ("autorizacao_orientador", 17, 10), ("autorizacao_orientador", 14, 11), ("autorizacao_orientador", 20, 12),
            ("autorizacao_orientador", 15, 13), ("autorizacao_orientador", 16, 14),
            ("autorizacao_sus_orientador", 1, 1), ("autorizacao_sus_orientador", 4, 2), ("autorizacao_sus_orientador", 6, 3),
            ("autorizacao_sus_orientador", 9, 4), ("autorizacao_sus_orientador", 11, 5), ("autorizacao_sus_orientador", 12, 6),
            ("autorizacao_sus_orientador", 25, 7), ("autorizacao_sus_orientador", 26, 8), ("autorizacao_sus_orientador", 14, 9),
            ("autorizacao_sus_orientador", 16, 10), ("autorizacao_sus_orientador", 20, 11), ("autorizacao_sus_orientador", 15, 12),
            ("autorizacao_sus", 4, 1), ("autorizacao_sus", 5, 2), ("autorizacao_sus", 9, 3), ("autorizacao_sus", 12, 4),
            ("autorizacao_sus", 25, 5), ("autorizacao_sus", 26, 6), ("autorizacao_sus", 14, 7), ("autorizacao_sus", 16, 8),
            ("autorizacao_sus", 20, 9), ("autorizacao_sus", 15, 10),
        ]
        try:
            cur.executemany(
                "INSERT IGNORE INTO status_etapas_tela (Tela, StatusID, Ordem) VALUES (%s, %s, %s)",
                etapas_padrao
            )
            _commit_do_cursor(cur)
        except Exception as e:
            print(f"[CONFIGURACOES] Aviso ao popular status_etapas_tela: {e}")


# ==============================================================
# 🔹 Tabela tela (telas/screens - Autorização, Autorização SUS, etc.)
# ==============================================================
def _ensure_tela_table(cur):
    """Cria tabela tela e popula com as 4 telas padrão."""
    if _ja_verificado("tela"):
        return
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tela (
            TelaID INT AUTO_INCREMENT PRIMARY KEY,
            TelaNome VARCHAR(100) NOT NULL,
            TelaSlug VARCHAR(80) NOT NULL UNIQUE,
            Ordem INT NOT NULL DEFAULT 1,
            Ativo TINYINT(1) NOT NULL DEFAULT 1,
            INDEX idx_slug (TelaSlug),
            INDEX idx_ativo (Ativo)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cur.execute("SELECT COUNT(*) as c FROM tela")
    row = cur.fetchone()
    count = (row.get("c", 0) if isinstance(row, dict) else (row[0] if row else 0)) if row else 0
    if count == 0:
        telas_padrao = [
            ("Autorização", "autorizacao", 1),
            ("Autorização Orientador", "autorizacao_orientador", 2),
            ("Autorização SUS", "autorizacao_sus", 3),
            ("Autorização SUS Orientador", "autorizacao_sus_orientador", 4),
        ]
        try:
            cur.executemany(
                "INSERT IGNORE INTO tela (TelaNome, TelaSlug, Ordem) VALUES (%s, %s, %s)",
                telas_padrao
            )
            _commit_do_cursor(cur)
        except Exception as e:
            print(f"[CONFIGURACOES] Aviso ao popular tela: {e}")


# ==============================================================
# 🔹 Tabelas menu_etapa (menus de etapa com etapas e perfis)
# ==============================================================
def _ensure_menu_etapa_tables(cur):
    """Cria tabelas menu_etapa, menu_etapa_status e menu_etapa_perfil."""
    if _ja_verificado("menu_etapa"):
        return
    cur.execute("""
        CREATE TABLE IF NOT EXISTS menu_etapa (
            MenuID INT AUTO_INCREMENT PRIMARY KEY,
            MenuNome VARCHAR(100) NOT NULL,
            Tela VARCHAR(50) NULL,
            Ordem INT NOT NULL DEFAULT 1,
            Ativo TINYINT(1) NOT NULL DEFAULT 1,
            INDEX idx_tela (Tela),
            INDEX idx_ativo (Ativo)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS menu_etapa_status (
            MenuID INT NOT NULL,
            StatusID INT NOT NULL,
            Ordem INT NOT NULL DEFAULT 1,
            PRIMARY KEY (MenuID, StatusID),
            FOREIGN KEY (MenuID) REFERENCES menu_etapa(MenuID) ON DELETE CASCADE,
            INDEX idx_menu (MenuID)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS menu_etapa_perfil (
            MenuID INT NOT NULL,
            PerfilID INT NOT NULL,
            PRIMARY KEY (MenuID, PerfilID),
            FOREIGN KEY (MenuID) REFERENCES menu_etapa(MenuID) ON DELETE CASCADE,
            INDEX idx_menu (MenuID)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    # Seed com os 4 menus padrão (autorizacao, autorizacao_orientador, autorizacao_sus, autorizacao_sus_orientador)
    cur.execute("SELECT COUNT(*) as c FROM menu_etapa")
    row = cur.fetchone()
    count = (row.get("c", 0) if isinstance(row, dict) else (row[0] if row else 0)) if row else 0
    if count == 0:
        _ensure_status_etapas_tela_table(cur)
        telas_padrao = [
            ("Autorização", "autorizacao", 1),
            ("Autorização Orientador", "autorizacao_orientador", 2),
            ("Autorização SUS", "autorizacao_sus", 3),
            ("Autorização SUS Orientador", "autorizacao_sus_orientador", 4),
        ]
        try:
            for nome, tela, ordem in telas_padrao:
                cur.execute("INSERT INTO menu_etapa (MenuNome, Tela, Ordem) VALUES (%s, %s, %s)", (nome, tela, ordem))
                menu_id = cur.lastrowid
                cur.execute("""
                    SELECT StatusID, Ordem FROM status_etapas_tela WHERE Tela = %s ORDER BY Ordem
                """, (tela,))
                for r in cur.fetchall() or []:
                    sid = r.get("StatusID") if isinstance(r, dict) else r[0]
                    o = r.get("Ordem", 1) if isinstance(r, dict) else (r[1] if len(r) > 1 else 1)
                    cur.execute("INSERT INTO menu_etapa_status (MenuID, StatusID, Ordem) VALUES (%s, %s, %s)", (menu_id, sid, o))
                try:
                    cur.execute("SELECT PerfilID FROM perfis WHERE Ativo = 1")
                    for p in cur.fetchall() or []:
                        pid = p.get("PerfilID") if isinstance(p, dict) else p[0]
                        cur.execute("INSERT INTO menu_etapa_perfil (MenuID, PerfilID) VALUES (%s, %s)", (menu_id, pid))
                except Exception:
                    pass
            _commit_do_cursor(cur)
        except Exception as e:
            print(f"[CONFIGURACOES] Aviso ao popular menu_etapa: {e}")


def get_status_etapas_menu(cursor, tela, perfil_id=None):
    """
    Retorna lista de status (StatusID, StatusNome) do menu_etapa para a tela e perfil.
    Se perfil_id informado, usa o menu que tenha esse perfil em menu_etapa_perfil.
    Senão, usa o primeiro menu da tela.
    Se não houver menu, retorna None (caller deve usar fallback get_status_etapas_tela).
    """
    try:
        _ensure_menu_etapa_tables(cursor)
        if perfil_id is not None:
            cursor.execute("""
                SELECT mes.StatusID, s.StatusNome
                FROM menu_etapa m
                JOIN menu_etapa_status mes ON mes.MenuID = m.MenuID
                JOIN statusautorizacao s ON s.StatusID = mes.StatusID
                JOIN menu_etapa_perfil mep ON mep.MenuID = m.MenuID AND mep.PerfilID = %s
                WHERE m.Tela = %s AND m.Ativo = 1
                ORDER BY m.Ordem, mes.Ordem
            """, (perfil_id, tela))
        else:
            cursor.execute("""
                SELECT mes.StatusID, s.StatusNome
                FROM menu_etapa m
                JOIN menu_etapa_status mes ON mes.MenuID = m.MenuID
                JOIN statusautorizacao s ON s.StatusID = mes.StatusID
                WHERE m.Tela = %s AND m.Ativo = 1
                ORDER BY m.Ordem, mes.Ordem
            """, (tela,))
        rows = cursor.fetchall()
        if not rows:
            return None
        is_dict = isinstance(rows[0], dict) if rows else False
        if is_dict:
            return [{"StatusID": r["StatusID"], "StatusNome": r["StatusNome"]} for r in rows]
        return [{"StatusID": r[0], "StatusNome": r[1]} for r in rows]
    except Exception as e:
        print(f"[CONFIGURACOES] Aviso get_status_etapas_menu: {e}")
        return None


def get_status_etapas_tela(cursor, tela):
    """
    Retorna lista de status (StatusID, StatusNome) na ordem configurada para a tela.
    Usado por autorizacao.py nas telas: autorizacao, autorizacao_orientador, autorizacao_sus, autorizacao_sus_orientador.
    Se vazio, retorna fallback hardcoded.
    """
    try:
        _ensure_status_etapas_tela_table(cursor)
    except Exception:
        pass
    cursor.execute("""
        SELECT s.StatusID, s.StatusNome
        FROM statusautorizacao s
        INNER JOIN status_etapas_tela e ON e.StatusID = s.StatusID AND e.Tela = %s
        ORDER BY e.Ordem
    """, (tela,))
    rows = cursor.fetchall()
    if rows:
        return rows
    # Fallback hardcoded
    fallbacks = {
        "autorizacao": ([4, 5, 6, 8, 21, 22, 9, 10, 12, 11, 13], "4,5,6,8,21,22,9,10,12,11,13"),
        "autorizacao_orientador": ([4, 22, 23, 7, 10, 11, 12, 19, 24, 17, 14, 20, 15, 16], "4,22,23,7,10,11,12,19,24,17,14,20,15,16"),
        "autorizacao_sus_orientador": ([1, 4, 6, 9, 11, 12, 25, 26, 14, 16, 20, 15], "1,4,6,9,11,12,25,26,14,16,20,15"),
        "autorizacao_sus": ([4, 5, 9, 12, 25, 26, 14, 16, 20, 15], "4,5,9,12,25,26,14,16,20,15"),
    }
    ids, field_order = fallbacks.get(tela, ([], ""))
    if not ids:
        return []
    ph = ",".join(["%s"] * len(ids))
    cursor.execute(
        f"SELECT StatusID, StatusNome FROM statusautorizacao WHERE StatusID IN ({ph}) ORDER BY FIELD(StatusID, {field_order})",
        tuple(ids)
    )
    return cursor.fetchall()


# ==============================================================
# 🔹 API — Status de Autorização (CRUD)
# ==============================================================
@bp.route("/status", methods=["GET"])
@login_required
def listar_status():
    try:
        status = executar_query("SELECT * FROM statusautorizacao ORDER BY StatusID", fetch=True)
        return jsonify(success=True, status=status)
    except Exception as e:
        print("[ERRO] Erro ao listar status:", e)
        return jsonify(success=False, error=str(e)), 500


@bp.route("/status/<int:status_id>", methods=["GET"])
@login_required
def obter_status(status_id):
    try:
        status = executar_query("SELECT * FROM statusautorizacao WHERE StatusID=%s", (status_id,), fetch=True)
        return jsonify(success=True, status=status[0] if status else None)
    except Exception as e:
        print("[ERRO] Erro ao obter status:", e)
        return jsonify(success=False, error=str(e)), 500


@bp.route("/status", methods=["POST"])
@login_required
def criar_status():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        nome = (data.get("StatusNome") or "").strip()
        categoria = (data.get("StatusCategoria") or "").strip() or None
        ativo = data.get("Ativo", True)
        
        if not nome:
            return jsonify(success=False, error="Nome é obrigatório."), 400
        
        cur.execute("SELECT COALESCE(MAX(StatusID), 0) + 1 AS prox FROM statusautorizacao")
        row = cur.fetchone()
        status_id = row["prox"] if row else 1
        
        cur.execute("""
            INSERT INTO statusautorizacao (StatusID, StatusNome, StatusCategoria, Ativo)
            VALUES (%s, %s, %s, %s)
        """, (status_id, nome, categoria, ativo))
        
        auditar_acao(
            modulo="Configurações",
            acao="CRIAR",
            descricao=f"Status '{nome}' (ID: {status_id}) criado por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Status": ["", nome], "ID": ["", str(status_id)]},
            origem="SGC"
        )
        
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        err = str(e).lower()
        if "duplicate" in err or "1062" in err:
            return jsonify(success=False, error="Já existe um status com este ID."), 400
        print("[ERRO] Erro ao criar status:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/status/<int:status_id>", methods=["PUT"])
@login_required
def atualizar_status(status_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    
    try:
        usuario_id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json
        nome = (data.get("StatusNome") or "").strip()
        categoria = (data.get("StatusCategoria") or "").strip() or None
        ativo = data.get("Ativo", True)
        
        if not nome:
            return jsonify(success=False, error="Nome é obrigatório."), 400
        
        cur.execute("SELECT StatusNome FROM statusautorizacao WHERE StatusID=%s", (status_id,))
        status_antigo = cur.fetchone()
        nome_antigo = status_antigo["StatusNome"] if status_antigo else ""
        
        cur.execute("""
            UPDATE statusautorizacao 
            SET StatusNome=%s, StatusCategoria=%s, Ativo=%s
            WHERE StatusID=%s
        """, (nome, categoria, ativo, status_id))
        
        auditar_acao(
            modulo="Configurações",
            acao="EDITAR",
            descricao=f"Status '{nome_antigo}' atualizado para '{nome}' por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Status": [nome_antigo, nome], "Categoria": ["", categoria or ""]},
            origem="SGC"
        )
        
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao atualizar status:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Fluxo de Status (transições configuráveis)
# ==============================================================
@bp.route("/fluxo_status", methods=["GET"])
@login_required
def listar_fluxo_status():
    """Retorna lista de status e transições (StatusOrigemID -> [StatusDestinoID, ...])"""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _ensure_status_transicao_table(cur)
        cur.execute("SELECT StatusID, StatusNome FROM statusautorizacao ORDER BY StatusID")
        status_list = cur.fetchall() or []
        cur.execute("SELECT StatusOrigemID, StatusDestinoID FROM status_transicao ORDER BY StatusOrigemID, StatusDestinoID")
        rows = cur.fetchall() or []
        transicoes = {}
        for r in rows:
            o = r.get("StatusOrigemID")
            d = r.get("StatusDestinoID")
            if o is not None and d is not None:
                if o not in transicoes:
                    transicoes[o] = []
                transicoes[o].append(d)
        return jsonify(success=True, status=status_list, transicoes=transicoes)
    except Exception as e:
        print("[ERRO] Erro ao listar fluxo status:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/fluxo_status/transicao", methods=["POST"])
@login_required
def adicionar_transicao():
    """Adiciona transição permitida: StatusOrigemID -> StatusDestinoID"""
    data = request.json or {}
    origem = data.get("StatusOrigemID")
    destino = data.get("StatusDestinoID")
    if origem is None or destino is None:
        return jsonify(success=False, error="StatusOrigemID e StatusDestinoID são obrigatórios."), 400
    try:
        origem, destino = int(origem), int(destino)
    except (ValueError, TypeError):
        return jsonify(success=False, error="IDs inválidos."), 400
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        _ensure_status_transicao_table(cur)
        cur.execute(
            "INSERT IGNORE INTO status_transicao (StatusOrigemID, StatusDestinoID) VALUES (%s, %s)",
            (origem, destino)
        )
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao adicionar transição:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/fluxo_status/transicao", methods=["DELETE"])
@login_required
def remover_transicao():
    """Remove transição permitida"""
    origem = request.args.get("StatusOrigemID")
    destino = request.args.get("StatusDestinoID")
    if not origem or not destino:
        return jsonify(success=False, error="StatusOrigemID e StatusDestinoID são obrigatórios."), 400
    try:
        origem, destino = int(origem), int(destino)
    except (ValueError, TypeError):
        return jsonify(success=False, error="IDs inválidos."), 400
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "DELETE FROM status_transicao WHERE StatusOrigemID=%s AND StatusDestinoID=%s",
            (origem, destino)
        )
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao remover transição:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/fluxo_status/regras", methods=["GET"])
@login_required
def obter_regras_transicao():
    """Retorna regras e lista de status para uso nos modais"""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _ensure_status_transicao_table(cur)
        cur.execute("SELECT StatusOrigemID, StatusDestinoID FROM status_transicao ORDER BY StatusOrigemID, StatusDestinoID")
        rows = cur.fetchall() or []
        transicoes = {}
        for r in rows:
            o = r.get("StatusOrigemID")
            d = r.get("StatusDestinoID")
            if o is not None and d is not None:
                if o not in transicoes:
                    transicoes[o] = []
                transicoes[o].append(d)
        cur.execute("SELECT StatusID, StatusNome FROM statusautorizacao ORDER BY StatusID")
        status_list = [{"id": r["StatusID"], "nome": r["StatusNome"]} for r in (cur.fetchall() or [])]
        return jsonify(success=True, regras=transicoes, status=status_list)
    except Exception as e:
        print("[ERRO] Erro ao obter regras:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Etapas por tela (lista de status/abas em cada tela de autorização)
# ==============================================================
TELAS_ETAPAS = [
    ("autorizacao", "Autorização"),
    ("autorizacao_orientador", "Autorização Orientador"),
    ("autorizacao_sus", "Autorização SUS"),
    ("autorizacao_sus_orientador", "Autorização SUS Orientador"),
]


@bp.route("/etapas_tela", methods=["GET"])
@login_required
def listar_etapas_tela():
    """Retorna etapas configuradas por tela. Query: ?tela=X ou sem tela = todas."""
    tela = (request.args.get("tela") or "").strip()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _ensure_status_etapas_tela_table(cur)
        if tela:
            cur.execute("""
                SELECT e.Tela, e.StatusID, e.Ordem, s.StatusNome
                FROM status_etapas_tela e
                JOIN statusautorizacao s ON s.StatusID = e.StatusID
                WHERE e.Tela = %s
                ORDER BY e.Ordem
            """, (tela,))
        else:
            cur.execute("""
                SELECT e.Tela, e.StatusID, e.Ordem, s.StatusNome
                FROM status_etapas_tela e
                JOIN statusautorizacao s ON s.StatusID = e.StatusID
                ORDER BY e.Tela, e.Ordem
            """, ())
        rows = cur.fetchall() or []
        telas_info = [{"id": tid, "nome": tnome} for tid, tnome in TELAS_ETAPAS]
        cur.execute("SELECT StatusID, StatusNome FROM statusautorizacao ORDER BY StatusID")
        todos_status = cur.fetchall() or []
        return jsonify(success=True, etapas=rows, telas=telas_info, todos_status=todos_status)
    except Exception as e:
        print("[ERRO] Erro ao listar etapas:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/etapas_tela", methods=["PUT"])
@login_required
def salvar_etapas_tela():
    """Salva etapas de uma tela. Body: { tela, etapas: [{ StatusID, Ordem }, ...] }"""
    data = request.json or {}
    tela = (data.get("tela") or "").strip()
    etapas = data.get("etapas") or []
    if not tela or tela not in [t[0] for t in TELAS_ETAPAS]:
        return jsonify(success=False, error="Tela inválida."), 400
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        _ensure_status_etapas_tela_table(cur)
        cur.execute("DELETE FROM status_etapas_tela WHERE Tela = %s", (tela,))
        for i, item in enumerate(etapas):
            sid = item.get("StatusID") if isinstance(item, dict) else (item[0] if isinstance(item, (list, tuple)) else None)
            if sid is not None:
                ordem = item.get("Ordem", i + 1) if isinstance(item, dict) else (item[1] if len(item) > 1 else i + 1)
                cur.execute("INSERT INTO status_etapas_tela (Tela, StatusID, Ordem) VALUES (%s, %s, %s)", (tela, int(sid), ordem))
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao salvar etapas:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Tela (CRUD: criar, editar, renomear, excluir, desativar)
# ==============================================================
@bp.route("/tela", methods=["GET"])
@login_required
def listar_tela():
    """Lista telas. ?ativos=1 = somente ativas (para dropdowns)."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _ensure_tela_table(cur)
        only_ativos = request.args.get("ativos") == "1"
        if only_ativos:
            cur.execute("SELECT TelaID, TelaNome, TelaSlug, Ordem FROM tela WHERE Ativo = 1 ORDER BY Ordem, TelaNome")
        else:
            cur.execute("SELECT TelaID, TelaNome, TelaSlug, Ordem, Ativo FROM tela ORDER BY Ativo DESC, Ordem, TelaNome")
        telas = cur.fetchall() or []
        return jsonify(success=True, telas=telas)
    except Exception as e:
        print("[ERRO] Erro ao listar tela:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/tela", methods=["POST"])
@login_required
def criar_tela():
    """Cria nova tela. Body: { TelaNome, TelaSlug }"""
    data = request.json or {}
    nome = (data.get("TelaNome") or "").strip()
    slug = (data.get("TelaSlug") or "").strip().lower().replace(" ", "_")
    if not nome:
        return jsonify(success=False, error="Nome é obrigatório."), 400
    if not slug:
        slug = nome.lower().replace(" ", "_").replace("-", "_")[:80]
    import re
    slug = re.sub(r"[^a-z0-9_]", "", slug) or "tela"
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        _ensure_tela_table(cur)
        cur.execute("SELECT 1 FROM tela WHERE TelaSlug = %s", (slug,))
        if cur.fetchone():
            return jsonify(success=False, error=f"Slug '{slug}' já existe."), 400
        cur.execute("SELECT COALESCE(MAX(Ordem), 0) + 1 FROM tela")
        row = cur.fetchone()
        ordem = row[0] if row else 1
        cur.execute("INSERT INTO tela (TelaNome, TelaSlug, Ordem) VALUES (%s, %s, %s)", (nome, slug, ordem))
        conn.commit()
        return jsonify(success=True, TelaID=cur.lastrowid)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao criar tela:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/tela/<int:tela_id>", methods=["PUT"])
@login_required
def atualizar_tela(tela_id):
    """Atualiza tela (renomear). Body: { TelaNome?, TelaSlug? }"""
    data = request.json or {}
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT TelaID FROM tela WHERE TelaID = %s", (tela_id,))
        if not cur.fetchone():
            return jsonify(success=False, error="Tela não encontrada."), 404
        if "TelaNome" in data:
            nome = (data.get("TelaNome") or "").strip()
            if nome:
                cur.execute("UPDATE tela SET TelaNome = %s WHERE TelaID = %s", (nome, tela_id))
        if "TelaSlug" in data:
            slug = (data.get("TelaSlug") or "").strip().lower().replace(" ", "_")[:80]
            import re
            slug = re.sub(r"[^a-z0-9_]", "", slug)
            if slug:
                cur.execute("SELECT 1 FROM tela WHERE TelaSlug = %s AND TelaID != %s", (slug, tela_id))
                if cur.fetchone():
                    return jsonify(success=False, error=f"Slug '{slug}' já existe."), 400
                cur.execute("UPDATE tela SET TelaSlug = %s WHERE TelaID = %s", (slug, tela_id))
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao atualizar tela:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/tela/<int:tela_id>/desativar", methods=["POST"])
@login_required
def desativar_tela(tela_id):
    """Desativa tela e menus vinculados."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT TelaSlug FROM tela WHERE TelaID = %s", (tela_id,))
        row = cur.fetchone()
        if not row:
            return jsonify(success=False, error="Tela não encontrada."), 404
        slug = row.get("TelaSlug") if isinstance(row, dict) else row[0]
        cur.execute("UPDATE tela SET Ativo = 0 WHERE TelaID = %s", (tela_id,))
        cur.execute("UPDATE menu_etapa SET Ativo = 0 WHERE Tela = %s", (slug,))
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao desativar tela:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/tela/<int:tela_id>/reativar", methods=["POST"])
@login_required
def reativar_tela(tela_id):
    """Reativa tela."""
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT TelaID FROM tela WHERE TelaID = %s", (tela_id,))
        if not cur.fetchone():
            return jsonify(success=False, error="Tela não encontrada."), 404
        cur.execute("UPDATE tela SET Ativo = 1 WHERE TelaID = %s", (tela_id,))
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao reativar tela:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/tela/<int:tela_id>", methods=["DELETE"])
@login_required
def deletar_tela(tela_id):
    """Remove tela (só se não tiver menus vinculados)."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT TelaSlug FROM tela WHERE TelaID = %s", (tela_id,))
        row = cur.fetchone()
        if not row:
            return jsonify(success=False, error="Tela não encontrada."), 404
        slug = row.get("TelaSlug") if isinstance(row, dict) else row[0]
        cur.execute("SELECT COUNT(*) as c FROM menu_etapa WHERE Tela = %s", (slug,))
        cnt = cur.fetchone()
        n = (cnt.get("c", 0) if isinstance(cnt, dict) else (cnt[0] if cnt else 0)) if cnt else 0
        if n > 0:
            return jsonify(success=False, error=f"Existem {n} menu(s) vinculado(s). Remova-os antes de excluir a tela."), 400
        cur.execute("DELETE FROM tela WHERE TelaID = %s", (tela_id,))
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao deletar tela:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 API — Menu de Etapa (CRUD: criar, renomear, deletar + etapas + perfis)
# ==============================================================
@bp.route("/menu_etapa", methods=["GET"])
@login_required
def listar_menu_etapa():
    """Lista todos os menus de etapa com etapas e perfis associados."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _ensure_tela_table(cur)
        _ensure_menu_etapa_tables(cur)
        cur.execute("""
            SELECT m.MenuID, m.MenuNome, m.Tela, m.Ordem, m.Ativo
            FROM menu_etapa m
            ORDER BY m.Ativo DESC, m.Ordem, m.MenuNome
        """)
        menus = cur.fetchall() or []
        for m in menus:
            cur.execute("""
                SELECT mes.StatusID, mes.Ordem, s.StatusNome
                FROM menu_etapa_status mes
                JOIN statusautorizacao s ON s.StatusID = mes.StatusID
                WHERE mes.MenuID = %s
                ORDER BY mes.Ordem
            """, (m["MenuID"],))
            m["etapas"] = cur.fetchall() or []
            cur.execute("""
                SELECT mep.PerfilID, p.PerfilNome
                FROM menu_etapa_perfil mep
                LEFT JOIN perfis p ON p.PerfilID = mep.PerfilID
                WHERE mep.MenuID = %s
            """, (m["MenuID"],))
            m["perfis"] = cur.fetchall() or []
        cur.execute("SELECT StatusID, StatusNome FROM statusautorizacao ORDER BY StatusID")
        todos_status = cur.fetchall() or []
        cur.execute("SELECT PerfilID, PerfilNome FROM perfis WHERE Ativo = 1 ORDER BY PerfilNome")
        todos_perfis = cur.fetchall() or []
        _ensure_tela_table(cur)
        cur.execute("SELECT TelaID, TelaNome, TelaSlug FROM tela WHERE Ativo = 1 ORDER BY Ordem, TelaNome")
        todos_telas = cur.fetchall() or []
        return jsonify(success=True, menus=menus, todos_status=todos_status, todos_perfis=todos_perfis, todos_telas=todos_telas)
    except Exception as e:
        print("[ERRO] Erro ao listar menu_etapa:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/menu_etapa", methods=["POST"])
@login_required
def criar_menu_etapa():
    """Cria menu de etapa. Body: { MenuNome, Tela?, etapas: [{StatusID, Ordem}], perfis: [PerfilID] }"""
    data = request.json or {}
    nome = (data.get("MenuNome") or "").strip()
    tela = (data.get("Tela") or "").strip() or None
    if not nome:
        return jsonify(success=False, error="Nome do menu é obrigatório."), 400
    if not tela:
        return jsonify(success=False, error="Tela é obrigatória para novo menu."), 400
    etapas = data.get("etapas") or []
    perfis = data.get("perfis") or []
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        _ensure_menu_etapa_tables(cur)
        cur.execute("SELECT COALESCE(MAX(Ordem), 0) + 1 FROM menu_etapa")
        row = cur.fetchone()
        ordem = row[0] if row and row[0] else 1
        cur.execute("INSERT INTO menu_etapa (MenuNome, Tela, Ordem) VALUES (%s, %s, %s)", (nome, tela, ordem))
        menu_id = cur.lastrowid
        for i, item in enumerate(etapas):
            sid = item.get("StatusID") if isinstance(item, dict) else item
            if sid is not None:
                o = item.get("Ordem", i + 1) if isinstance(item, dict) else (i + 1)
                cur.execute("INSERT INTO menu_etapa_status (MenuID, StatusID, Ordem) VALUES (%s, %s, %s)", (menu_id, int(sid), o))
        for pid in perfis:
            pid = int(pid) if pid is not None else pid
            if pid is not None:
                cur.execute("INSERT INTO menu_etapa_perfil (MenuID, PerfilID) VALUES (%s, %s)", (menu_id, pid))
        conn.commit()
        return jsonify(success=True, MenuID=menu_id)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao criar menu_etapa:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/menu_etapa/<int:menu_id>", methods=["GET"])
@login_required
def obter_menu_etapa(menu_id):
    """Retorna um menu com etapas e perfis."""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM menu_etapa WHERE MenuID = %s", (menu_id,))
        menu = cur.fetchone()
        if not menu:
            return jsonify(success=False, error="Menu não encontrado."), 404
        cur.execute("""
            SELECT mes.StatusID, mes.Ordem, s.StatusNome
            FROM menu_etapa_status mes
            JOIN statusautorizacao s ON s.StatusID = mes.StatusID
            WHERE mes.MenuID = %s
            ORDER BY mes.Ordem
        """, (menu_id,))
        menu["etapas"] = cur.fetchall() or []
        cur.execute("""
            SELECT mep.PerfilID, p.PerfilNome
            FROM menu_etapa_perfil mep
            LEFT JOIN perfis p ON p.PerfilID = mep.PerfilID
            WHERE mep.MenuID = %s
        """, (menu_id,))
        menu["perfis"] = cur.fetchall() or []
        return jsonify(success=True, menu=menu)
    except Exception as e:
        print("[ERRO] Erro ao obter menu_etapa:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/menu_etapa/<int:menu_id>", methods=["PUT"])
@login_required
def atualizar_menu_etapa(menu_id):
    """Atualiza menu (renomear, etapas, perfis). Body: { MenuNome?, Tela?, etapas?, perfis? }"""
    data = request.json or {}
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT MenuID FROM menu_etapa WHERE MenuID = %s", (menu_id,))
        if not cur.fetchone():
            return jsonify(success=False, error="Menu não encontrado."), 404
        if "MenuNome" in data:
            nome = (data.get("MenuNome") or "").strip()
            if nome:
                cur.execute("UPDATE menu_etapa SET MenuNome = %s WHERE MenuID = %s", (nome, menu_id))
        if "Tela" in data:
            tela = (data.get("Tela") or "").strip() or None
            cur.execute("UPDATE menu_etapa SET Tela = %s WHERE MenuID = %s", (tela, menu_id))
        if "etapas" in data:
            etapas = data.get("etapas") or []
            cur.execute("DELETE FROM menu_etapa_status WHERE MenuID = %s", (menu_id,))
            for i, item in enumerate(etapas):
                sid = item.get("StatusID") if isinstance(item, dict) else item
                if sid is not None:
                    o = item.get("Ordem", i + 1) if isinstance(item, dict) else (i + 1)
                    cur.execute("INSERT INTO menu_etapa_status (MenuID, StatusID, Ordem) VALUES (%s, %s, %s)", (menu_id, int(sid), o))
        if "perfis" in data:
            perfis = data.get("perfis") or []
            cur.execute("DELETE FROM menu_etapa_perfil WHERE MenuID = %s", (menu_id,))
            for pid in perfis:
                pid = int(pid) if pid is not None else pid
                if pid is not None:
                    cur.execute("INSERT INTO menu_etapa_perfil (MenuID, PerfilID) VALUES (%s, %s)", (menu_id, pid))
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao atualizar menu_etapa:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/menu_etapa/<int:menu_id>/desativar", methods=["POST"])
@login_required
def desativar_menu_etapa(menu_id):
    """Desativa menu. Quando desativado, não aparece para ninguém."""
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT MenuID FROM menu_etapa WHERE MenuID = %s", (menu_id,))
        if not cur.fetchone():
            return jsonify(success=False, error="Menu não encontrado."), 404
        cur.execute("UPDATE menu_etapa SET Ativo = 0 WHERE MenuID = %s", (menu_id,))
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao desativar menu_etapa:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/menu_etapa/<int:menu_id>/reativar", methods=["POST"])
@login_required
def reativar_menu_etapa(menu_id):
    """Reativa menu desativado."""
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT MenuID FROM menu_etapa WHERE MenuID = %s", (menu_id,))
        if not cur.fetchone():
            return jsonify(success=False, error="Menu não encontrado."), 404
        cur.execute("UPDATE menu_etapa SET Ativo = 1 WHERE MenuID = %s", (menu_id,))
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao reativar menu_etapa:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/menu_etapa/<int:menu_id>", methods=["DELETE"])
@login_required
def deletar_menu_etapa(menu_id):
    """Remove menu de etapa (exclusão definitiva)."""
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT MenuID FROM menu_etapa WHERE MenuID = %s", (menu_id,))
        if not cur.fetchone():
            return jsonify(success=False, error="Menu não encontrado."), 404
        cur.execute("DELETE FROM menu_etapa WHERE MenuID = %s", (menu_id,))
        conn.commit()
        return jsonify(success=True)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao deletar menu_etapa:", e)
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 Convênios que trazem solicitações
# ==============================================================
# A escolha grava em convenios.TrazerSolicitacoes; quem desmarcar some das
# filas de exames e de cirurgias. Ver app/utils/convenios.py.

@bp.route("/convenios")
@login_required
@bloquear_perfil_sus
def convenios():
    """Tela de escolha dos convênios cujas solicitações aparecem no sistema."""
    busca = (request.args.get("q") or "").strip()
    mostrar = request.args.get("ver") or "todos"   # todos | ativos | ocultos

    where = ["1=1"]
    params = []
    if busca:
        where.append("(c.ConvenioNome LIKE %s OR c.ConvenioCod = %s)")
        params += [f"%{busca}%", busca if busca.isdigit() else -1]
    if mostrar == "ativos":
        where.append("c.TrazerSolicitacoes = 1")
    elif mostrar == "ocultos":
        where.append("c.TrazerSolicitacoes = 0")

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        # O volume de cada convênio ao lado da chave é o que torna a decisão
        # possível: desligar um convênio com 800 pedidos não é o mesmo que
        # desligar um com zero.
        cur.execute(f"""
            SELECT c.ConvenioCod, c.ConvenioNome, c.Ativo, c.TrazerSolicitacoes,
                   (SELECT COUNT(*) FROM solicitacoes s
                     WHERE s.ConvenioCod = c.ConvenioCod) AS Cirurgias,
                   (SELECT COUNT(*) FROM solicitacoes_exames se
                     WHERE se.ConvenioCod = c.ConvenioCod) AS Exames
              FROM convenios c
             WHERE {' AND '.join(where)}
             ORDER BY c.TrazerSolicitacoes DESC, c.ConvenioNome
        """, params)
        itens = cur.fetchall()

        cur.execute("""SELECT SUM(TrazerSolicitacoes = 1) AS Ligados,
                              SUM(TrazerSolicitacoes = 0) AS Ocultos,
                              COUNT(*) AS Total
                         FROM convenios""")
        resumo = cur.fetchone() or {}
    finally:
        cur.close()
        conn.close()

    return render_template("configuracoes/convenios.html",
                           itens=itens, resumo=resumo,
                           filtros={"q": busca, "ver": mostrar})


@bp.route("/convenios/alternar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def convenios_alternar():
    """Liga/desliga um convênio. Devolve o estado gravado, não o pedido: se a
    escrita não pegar, a tela não fica mostrando uma chave que não vale."""
    dados = request.get_json(silent=True) or {}
    try:
        cod = int(dados.get("cod"))
    except (TypeError, ValueError):
        return jsonify(success=False, error="Convênio inválido"), 400
    trazer = 1 if dados.get("trazer") else 0

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT ConvenioNome, TrazerSolicitacoes FROM convenios WHERE ConvenioCod = %s",
                    (cod,))
        antes = cur.fetchone()
        if not antes:
            return jsonify(success=False, error="Convênio não encontrado"), 404

        cur.execute("UPDATE convenios SET TrazerSolicitacoes = %s WHERE ConvenioCod = %s",
                    (trazer, cod))
        conn.commit()

        cur.execute("SELECT TrazerSolicitacoes FROM convenios WHERE ConvenioCod = %s", (cod,))
        agora = int(cur.fetchone()["TrazerSolicitacoes"])
    finally:
        cur.close()
        conn.close()

    if int(antes["TrazerSolicitacoes"]) != agora:
        _auditar_convenios(
            f'Convênio "{antes["ConvenioNome"]}" '
            f'{"passou a trazer" if agora else "deixou de trazer"} solicitações',
            {"ConvenioCod": cod, "ConvenioNome": antes["ConvenioNome"],
             "TrazerSolicitacoes": agora})

    return jsonify(success=True, cod=cod, trazer=agora)


@bp.route("/convenios/todos", methods=["POST"])
@login_required
@bloquear_perfil_sus
def convenios_todos():
    """Liga ou desliga de uma vez os convênios da busca atual.

    Aplica sobre o mesmo recorte que está na tela, e não sobre a tabela
    inteira: quem filtrou por "SASSEPE" e clicou em desmarcar espera atingir o
    que está vendo.
    """
    dados = request.get_json(silent=True) or {}
    trazer = 1 if dados.get("trazer") else 0
    busca = (dados.get("q") or "").strip()

    where = ["1=1"]
    params = [trazer]
    if busca:
        where.append("(ConvenioNome LIKE %s OR ConvenioCod = %s)")
        params += [f"%{busca}%", busca if busca.isdigit() else -1]

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute(f"UPDATE convenios SET TrazerSolicitacoes = %s WHERE {' AND '.join(where)}",
                    params)
        total = cur.rowcount
        conn.commit()
    finally:
        cur.close()
        conn.close()

    if total:
        _auditar_convenios(
            f'{total} convênios {"passaram a trazer" if trazer else "deixaram de trazer"} '
            f'solicitações{f" (busca: {busca})" if busca else ""}',
            {"Acao": "massa", "TrazerSolicitacoes": trazer, "Convenios": total, "Busca": busca})

    return jsonify(success=True, total=total)


def _auditar_convenios(descricao, campos):
    try:
        from app.routes.auditoria import registrar_auditoria

        registrar_auditoria(usuario_id=session.get("usuario_id"),
                            modulo="Convenio", acao="CONFIG",
                            descricao=descricao, campos=campos)
    except Exception as e:
        print(f"[CONVENIOS] Falha ao auditar: {e}")


# ==============================================================
# 🔹 Tipos de anexo (documentos)
# ==============================================================
# Espelha a tela de Tipos de Anexo do MV. A equipe cria/edita tipos e marca
# quais são obrigatórios; o gate de Documentação → Pré-autorização usa isso.

@bp.route("/tipos_anexo")
@login_required
@bloquear_perfil_sus
def tipos_anexo():
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("""
            SELECT t.*,
                   (SELECT COUNT(*) FROM anexossolicitacao a
                     WHERE a.TipoAnexoID = t.TipoAnexoID) AS Usos
              FROM tipos_anexo t
             ORDER BY t.Ordem, t.Nome
        """)
        itens = cur.fetchall()

        # convênios obrigatórios de cada tipo
        cur.execute("SELECT TipoAnexoID, ConvenioCod FROM tipos_anexo_convenio")
        por_tipo = {}
        for r in cur.fetchall():
            por_tipo.setdefault(r["TipoAnexoID"], []).append(r["ConvenioCod"])
        for t in itens:
            t["Convenios"] = por_tipo.get(t["TipoAnexoID"], [])

        # todos os convênios ativos, para o seletor
        cur.execute("SELECT ConvenioCod, ConvenioNome FROM convenios WHERE Ativo=1 AND TrazerSolicitacoes=1 ORDER BY ConvenioNome")
        convenios = cur.fetchall()
    finally:
        cur.close()
        conn.close()
    return render_template("configuracoes/tipos_anexo.html", itens=itens, convenios=convenios)


@bp.route("/tipos_anexo/salvar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def tipos_anexo_salvar():
    """Cria (sem id) ou edita (com id) um tipo de anexo."""
    d = request.get_json(silent=True) or {}
    nome = (d.get("nome") or "").strip()
    if not nome:
        return jsonify(success=False, error="Informe o nome do tipo."), 400

    campos = {
        "Nome": nome.upper(),
        "Descricao": (d.get("descricao") or "").strip() or None,
        "CodigoIntegracao": (d.get("codigo_integracao") or "").strip() or None,
        "Carater": (d.get("carater") or "").strip() or None,
        "Obrigatorio": 1 if d.get("obrigatorio") else 0,
        "ObrigatorioMedico": 1 if d.get("obrigatorio_medico") else 0,
        "GeraPendencia": 1 if d.get("gera_pendencia") else 0,
        "Ativo": 1 if d.get("ativo", True) else 0,
    }
    tipo_id = d.get("id")

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        # nome é único; barra duplicado com mensagem clara em vez de erro cru.
        cur.execute("SELECT TipoAnexoID FROM tipos_anexo WHERE Nome = %s AND TipoAnexoID <> %s",
                    (campos["Nome"], tipo_id or 0))
        if cur.fetchone():
            return jsonify(success=False, error="Já existe um tipo com esse nome."), 409

        if tipo_id:
            cur.execute("""UPDATE tipos_anexo SET Nome=%s, Descricao=%s, CodigoIntegracao=%s,
                             Carater=%s, Obrigatorio=%s, ObrigatorioMedico=%s,
                             GeraPendencia=%s, Ativo=%s WHERE TipoAnexoID=%s""",
                        (*campos.values(), tipo_id))
            acao = "editado"
        else:
            cur.execute("""SELECT COALESCE(MAX(Ordem),0)+1 AS N FROM tipos_anexo""")
            ordem = cur.fetchone()["N"]
            cur.execute("""INSERT INTO tipos_anexo (Nome, Descricao, CodigoIntegracao, Carater,
                             Obrigatorio, ObrigatorioMedico, GeraPendencia, Ativo, Ordem)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (*campos.values(), ordem))
            tipo_id = cur.lastrowid
            acao = "criado"
        # convênios para os quais este tipo é obrigatório
        convenios = d.get("convenios") or []
        convenios = [int(x) for x in convenios if str(x).isdigit()]
        cur.execute("DELETE FROM tipos_anexo_convenio WHERE TipoAnexoID=%s", (tipo_id,))
        if convenios:
            cur.executemany("INSERT INTO tipos_anexo_convenio (TipoAnexoID, ConvenioCod) VALUES (%s,%s)",
                            [(tipo_id, c) for c in convenios])
        conn.commit()
    finally:
        cur.close()
        conn.close()

    _auditar_tipo_anexo(f'Tipo de anexo "{campos["Nome"]}" {acao}',
                        {**campos, "id": tipo_id, "Convenios": len(convenios)})
    return jsonify(success=True, id=tipo_id)


@bp.route("/tipos_anexo/<int:tipo_id>/alternar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def tipos_anexo_alternar(tipo_id):
    """Liga/desliga o Ativo direto na lista."""
    ativo = 1 if (request.get_json(silent=True) or {}).get("ativo") else 0
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("UPDATE tipos_anexo SET Ativo=%s WHERE TipoAnexoID=%s", (ativo, tipo_id))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return jsonify(success=True, ativo=ativo)


def _auditar_tipo_anexo(descricao, campos):
    try:
        from app.routes.auditoria import registrar_auditoria
        registrar_auditoria(usuario_id=session.get("usuario_id"), modulo="TipoAnexo",
                            acao="CONFIG", descricao=descricao, campos=campos)
    except Exception as e:
        print(f"[TIPOS_ANEXO] Falha ao auditar: {e}")
