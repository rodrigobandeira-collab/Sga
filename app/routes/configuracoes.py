# ==============================================================
# 🔧 configuracoes.py — Módulo de Configurações de Usuários, Marcas e Orientadores
# ==============================================================

from flask import Blueprint, render_template, request, jsonify, session, make_response
from flask_login import current_user
from app.utils.database import get_mysql_connection
from app.utils.decorators import login_required, bloquear_perfil_sus, perfil_required
from datetime import datetime
import os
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
        # Usuários de senha local gravados antes da correção ficaram com "" —
        # e é o "" repetido que o índice único recusa. Normaliza os antigos,
        # senão o primeiro deles continua ocupando o lugar sozinho e o próximo
        # a ser criado esbarra nele de novo.
        cur.execute("SELECT COUNT(*) AS n FROM usuarios WHERE SSO_Identificador = ''")
        linha = cur.fetchone()
        quantos = (linha.get("n") if isinstance(linha, dict) else linha[0]) or 0
        if quantos:
            cur.execute("UPDATE usuarios SET SSO_Identificador = NULL WHERE SSO_Identificador = ''")
            # Commit explícito: as linhas acima são DDL (auto-commit no MySQL),
            # esta é DML e a rota que chama esta função só lê — sem isto a
            # normalização se perderia ao fechar a conexão.
            _commit_do_cursor(cur)
            print(f"[CONFIGURACOES] {quantos} usuário(s) com SSO vazio normalizado(s) para NULL")
    except Exception as e:
        print(f"[AVISO] Erro ao verificar colunas Login/SenhaHash/SSO: {e}")


def _ensure_usuario_mv(cur):
    """Garante usuarios.UsuarioMV — a matrícula do MV de cada usuário do SGC."""
    try:
        cur.execute("SHOW COLUMNS FROM usuarios LIKE 'UsuarioMV'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE usuarios ADD COLUMN UsuarioMV VARCHAR(20) NULL")
            print("[CONFIGURACOES] Coluna UsuarioMV adicionada à tabela usuarios")
    except Exception as e:
        print(f"[AVISO] Erro ao verificar UsuarioMV: {e}")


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
    # Cirurgia geral (Nova solicitação › Área): precisa estar na lista antes da
    # primeira guia existir, para liberar a marca aos usuários.
    marcas.add("MAX DAY HOSPITAL")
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
        # O desenho real em produção é (UsuarioMedicoID, UsuarioID, MedicoNome):
        # o CREATE antigo, só com MedicoCod, nunca rodou lá (a tabela já
        # existia), e o código que gravava MedicoCod quebrava. MedicoNome segue
        # obrigatório porque é ele que casa com solicitacoes quando o código do
        # cadastro local ("MED…") não é o do MV — ver app/utils/modo_medico.py.
        try:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS usuario_medico (
                    UsuarioMedicoID INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                    UsuarioID INT NOT NULL,
                    MedicoCod VARCHAR(50) NULL,
                    MedicoNome VARCHAR(255) NOT NULL,
                    KEY idx_usuario_medico (UsuarioID, MedicoNome),
                    FOREIGN KEY (UsuarioID) REFERENCES usuarios(UsuarioID) ON DELETE CASCADE
                ) ENGINE=InnoDB
            """)
            # Bancos criados antes da coluna: acrescenta, sem mexer no que há.
            cur.execute("SHOW COLUMNS FROM usuario_medico LIKE 'MedicoCod'")
            if not cur.fetchall():
                cur.execute("ALTER TABLE usuario_medico ADD COLUMN MedicoCod VARCHAR(50) NULL AFTER UsuarioID")
        except Exception as e:
            print(f"[AVISO] Erro ao verificar usuario_medico: {e}")
        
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
            _ensure_usuario_mv(cur)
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
                    u.AutorizadorID,
                    u.UsuarioMV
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
                GROUP BY u.UsuarioID, u.Nome, u.Email, u.Telefone, p.PerfilNome, u.OrientadorID, o_orientador.OrientadorNome, u.AutorizadorID, u.UsuarioMV
            """
            
            if tem_tabela_autorizadores:
                usuarios_query += ", autorizador.AutorizadorNome"
            
            usuarios_query += " ORDER BY u.Nome"
            
            print(f"[CONFIGURACOES] Executando query de usuários...")
            print(f"[CONFIGURACOES] Query: {usuarios_query[:500]}...")
            cur.execute(usuarios_query)
            usuarios_raw = cur.fetchall() or []
            
            print(f"[CONFIGURACOES] Usuários raw encontrados: {len(usuarios_raw)}")
            
            # Vínculo com médico de TODOS de uma vez, e não um por usuário.
            # Era uma consulta por linha da lista — com 11 usuários, 11 idas ao
            # banco; com 100, cem. A pergunta é a mesma para todos, e a
            # resposta cabe num dicionário.
            vinculos = {}
            vinculos_todos = {}
            if tem_tabela_medico and usuarios_raw:
                ids = [u.get("UsuarioID") for u in usuarios_raw if u.get("UsuarioID")]
                if ids:
                    marcas = ", ".join(["%s"] * len(ids))
                    try:
                        cur.execute(f"""
                            SELECT umed.UsuarioID,
                                   COALESCE(umed.MedicoCod, m.MedicoCod) AS MedicoCod,
                                   COALESCE(m.MedicoNome, umed.MedicoNome) AS MedicoNome
                              FROM usuario_medico umed
                              -- vínculos antigos só têm o nome: acha o código pelo cadastro
                              LEFT JOIN medicos m ON m.MedicoCod = umed.MedicoCod
                                   OR (umed.MedicoCod IS NULL AND m.MedicoNome = umed.MedicoNome)
                             WHERE umed.UsuarioID IN ({marcas})
                             -- o mais recente de cada usuário vence, como no LIMIT 1 de antes
                             ORDER BY umed.UsuarioMedicoID ASC
                        """, ids)
                        # Em ordem crescente e sobrescrevendo: o último a
                        # ficar é o de maior UsuarioMedicoID, que é o mesmo que
                        # o "ORDER BY ... DESC LIMIT 1" escolhia por usuário.
                        for linha in (cur.fetchall() or []):
                            vinculos[linha["UsuarioID"]] = linha
                            # Secretária: todos os médicos do usuário.
                            if linha.get("MedicoCod") or linha.get("MedicoNome"):
                                vinculos_todos.setdefault(linha["UsuarioID"], []).append(linha)
                    except Exception as e:
                        print(f"[AVISO] Erro ao buscar vínculos de médico: {e}")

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
                    "UsuarioMV": u.get("UsuarioMV"),
                    "MedicoCod": None,
                    "MedicoNome": None
                }
                
                # (o bloco que buscava MedicoCod pelo nome saiu: as duas
                #  chaves acabam de ser postas como None logo acima, então ele
                #  nunca chegava a rodar)
                medico = vinculos.get(usuario_id)
                if medico and (medico.get("MedicoCod") or medico.get("MedicoNome")):
                    usuario["MedicoCod"] = medico.get("MedicoCod")
                    usuario["MedicoNome"] = medico.get("MedicoNome")
                todos = vinculos_todos.get(usuario_id) or []
                usuario["MedicosCods"] = [str(m.get("MedicoCod")) for m in todos if m.get("MedicoCod")]
                if len(todos) > 1:
                    # Secretária de vários médicos: a lista mostra todos.
                    usuario["MedicoNome"] = ", ".join(
                        sorted({(m.get("MedicoNome") or "").strip() for m in todos if m.get("MedicoNome")}))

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

        # Perfis: módulos como lista e quantos usuários ativos cada um tem —
        # a grade de perfis × módulos e o alerta de "perfil sem módulo" leem daqui.
        from app.utils.modulos import MODULOS
        for p in perfis:
            p["ModulosLista"] = [m.strip() for m in (p.get("Modulos") or "").split(",") if m.strip()]
            p["Usuarios"] = sum(1 for u in usuarios if u.get("PerfilNome") == p.get("PerfilNome"))

        # O que a tela nova mostra além do cadastro: login e última atividade
        # de cada usuário, agendamentos recentes de cada orientador e o tamanho
        # de Convênios / Tipos de anexo no menu da seção. Tudo opcional — se
        # uma consulta falhar, a tela abre sem aquele número.
        extras = _extras_configuracoes()
        for u in usuarios:
            u["Login"] = extras["login"].get(u.get("UsuarioID"))
            u["UltimaAtividade"] = _quando(extras["atividade"].get(u.get("UsuarioID")))
        for o in orientadores:
            o["Agendamentos30"] = extras["agend30"].get(o.get("OrientadorID"), 0)

        # Tela nova (Configurações por seções). A antiga segue em
        # /configuracoes/?antiga=1 enquanto a nova se firma.
        template = "config_usuarios.html" if request.args.get("antiga") else "configuracoes_v2.html"
        resp = make_response(render_template(
            template,
            usuarios=usuarios,
            orientadores=orientadores,
            autorizadores=autorizadores,
            medicos=medicos,
            perfis=perfis,
            marcas_disponiveis=marcas_disponiveis,
            modulos_sistema=MODULOS,
            cf_qt=extras["qt"],
        ))
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp
    except Exception as e:
        print(f"[ERRO] Erro ao carregar página de configurações: {e}")
        import traceback
        traceback.print_exc()
        return f"<h1>Erro ao carregar configurações</h1><p>{str(e)}</p><pre>{traceback.format_exc()}</pre>", 500


def _quando(dt):
    """'hoje, 09:12' / 'ontem' / '19/09' — como a lista de usuários mostra."""
    if not dt:
        return "sem registro"
    from datetime import date, timedelta
    d = dt.date() if hasattr(dt, "date") else dt
    if d == date.today():
        return "hoje, " + dt.strftime("%H:%M") if hasattr(dt, "hour") else "hoje"
    if d == date.today() - timedelta(days=1):
        return "ontem"
    return d.strftime("%d/%m") if d.year == date.today().year else d.strftime("%d/%m/%y")


def _extras_configuracoes():
    """Números da tela de Configurações que não vêm do cadastro em si."""
    extras = {"login": {}, "atividade": {}, "agend30": {}, "qt": {}}
    consultas = [
        ("login", "SELECT UsuarioID, Login FROM usuarios"),
        # Não há registro de login; a última ação auditada é o que temos.
        ("atividade", "SELECT UsuarioID, MAX(DataHora) FROM auditoria WHERE UsuarioID IS NOT NULL GROUP BY UsuarioID"),
        ("agend30", "SELECT OrientadorID, COUNT(*) FROM agendamentos "
                    "WHERE DataAgendamento >= CURDATE() - INTERVAL 30 DAY GROUP BY OrientadorID"),
    ]
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        for chave, sql in consultas:
            try:
                cur.execute(sql)
                extras[chave] = {r[0]: r[1] for r in cur.fetchall()}
            except Exception as e:
                print(f"[CONFIGURACOES] extras {chave}: {e}")
        for chave, sql in (("convenios", "SELECT COUNT(*) FROM convenios"),
                           ("usuarios_inativos", "SELECT COUNT(*) FROM usuarios WHERE Ativo = 0"),
                           ("tipos_anexo", "SELECT COUNT(*) FROM tipos_anexo")):
            try:
                cur.execute(sql)
                extras["qt"][chave] = cur.fetchone()[0]
            except Exception as e:
                print(f"[CONFIGURACOES] extras {chave}: {e}")
    finally:
        cur.close()
        conn.close()
    return extras


# ==============================================================
# 🔹 API — Obter usuário por ID (para modal de edição)
# ==============================================================
@bp.route("/usuario/<int:usuario_id>", methods=["GET"])
@login_required
def obter_usuario(usuario_id):
    try:
        usuario = executar_query("SELECT UsuarioID, Nome, Email, Telefone, PerfilID, SSO_Identificador, Login, UsuarioMV FROM usuarios WHERE UsuarioID=%s", (usuario_id,), fetch=True)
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


def _validar_usuario_mv(valor):
    """Normaliza a matrícula do MV. None = sem vínculo, False = não existe lá.

    Validar aqui importa porque a coluna do aviso de cirurgia NÃO tem FK: um
    código inventado entraria calado e o registro ficaria assinado por alguém
    que não existe no MV.
    """
    codigo = (valor or "").strip().upper()
    if not codigo:
        return None
    from app.utils import mv_usuario
    return codigo if mv_usuario.existe_no_mv(codigo) else False


@bp.route("/usuarios_mv")
@login_required
def buscar_usuarios_mv():
    """Autocomplete das matrículas do MV, para o cadastro de usuário."""
    from app.utils import mv_usuario
    return jsonify(mv_usuario.buscar_no_mv(request.args.get("q") or ""))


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
        usuario_mv = _validar_usuario_mv(data.get("UsuarioMV"))
        if usuario_mv is False:
            return jsonify(success=False, error="Matrícula do MV não encontrada em DBASGU.USUARIOS."), 400

        if not tem_ad and not tem_local:
            return jsonify(success=False, error="Marque ao menos uma opção: Acesso por domínio ou Senha local."), 400
        if not login:
            return jsonify(success=False, error="Login é obrigatório."), 400
        if tem_local and not senha:
            return jsonify(success=False, error="Senha é obrigatória quando marcar senha local."), 400

        # NULL, e não "": SSO_Identificador tem índice ÚNICO. O MySQL aceita
        # vários NULL mas só uma string vazia — com "" o primeiro usuário
        # de senha local gravava e o segundo batia em
        # "Duplicate entry '' for key 'UQ_Usuarios_SSO'". A coluna já foi
        # tornada anulável em _ensure_usuario_login_columns exatamente para isto.
        sso_id = login if tem_ad else None
        login_col = login if tem_local else None
        senha_hash = generate_password_hash(senha, method="pbkdf2:sha256") if tem_local and senha else None

        cur.execute("SELECT UsuarioID FROM usuarios WHERE Login=%s OR SSO_Identificador=%s", (login, login))
        existente = cur.fetchone()
        if existente:
            return jsonify(success=False, error="Já existe usuário com este login."), 400

        cur.execute("""
            INSERT INTO usuarios (Nome, Email, Telefone, PerfilID, Ativo, SSO_Identificador, Login, SenhaHash, UsuarioMV)
            VALUES (%s, %s, %s, %s, 1, %s, %s, %s, %s)
        """, (nome, email, telefone, perfil_id, sso_id, login_col, senha_hash, usuario_mv))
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
        usuario_mv = _validar_usuario_mv(data.get("UsuarioMV"))
        if usuario_mv is False:
            return jsonify(success=False, error="Matrícula do MV não encontrada em DBASGU.USUARIOS."), 400

        if not tem_ad and not tem_local:
            return jsonify(success=False, error="Marque ao menos uma opção: Acesso por domínio ou Senha local."), 400
        if not login:
            return jsonify(success=False, error="Login é obrigatório."), 400

        # NULL, e não "": SSO_Identificador tem índice ÚNICO. O MySQL aceita
        # vários NULL mas só uma string vazia — com "" o primeiro usuário
        # de senha local gravava e o segundo batia em
        # "Duplicate entry '' for key 'UQ_Usuarios_SSO'". A coluna já foi
        # tornada anulável em _ensure_usuario_login_columns exatamente para isto.
        sso_id = login if tem_ad else None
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
            SET Nome=%s, Email=%s, Telefone=%s, PerfilID=%s, SSO_Identificador=%s, Login=%s, SenhaHash=%s,
                UsuarioMV=%s
            WHERE UsuarioID=%s
        """, (nome, email, telefone, perfil_id, sso_id, login_col, senha_hash, usuario_mv, usuario_id))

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
        # Sem médico no cadastro não há nome para casar com as solicitações: o
        # vínculo gravado com "Desconhecido" deixaria o médico vendo lista vazia
        # sem ninguém entender por quê.
        if not medico_row or not (medico_row.get("MedicoNome") or "").strip():
            return jsonify(success=False, error="Médico não encontrado no cadastro."), 400
        medico_nome = medico_row["MedicoNome"].strip()

        print(f"[VINCULO_MEDICO] Vinculando usuário '{usuario_nome_vinculado}' ao médico '{medico_nome}'")

        # Remove vínculo existente e cria novo. Grava código E nome: o código
        # liga ao cadastro (é o que a tela de Configurações mostra selecionado);
        # o nome é o que casa com solicitacoes/solicitacoes_exames no modo médico.
        cur.execute("DELETE FROM usuario_medico WHERE UsuarioID = %s", (usuario_id,))
        cur.execute(
            "INSERT INTO usuario_medico (UsuarioID, MedicoCod, MedicoNome) VALUES (%s, %s, %s)",
            (usuario_id, str(medico_cod), medico_nome)
        )

        # Aviso, não erro: o nome do cadastro precisa ser igual ao do MV nas
        # solicitações. Se nada casar, quem vinculou fica sabendo agora, e não o
        # médico ao abrir um Histórico vazio.
        from app.utils.modo_medico import filtro_sql
        trecho_s, params_s = filtro_sql({"MedicoCod": medico_cod, "MedicoNome": medico_nome}, "s")
        trecho_e, params_e = filtro_sql({"MedicoCod": medico_cod, "MedicoNome": medico_nome}, "se")
        cur.execute(f"""
            SELECT (SELECT COUNT(*) FROM solicitacoes s WHERE {trecho_s})
                 + (SELECT COUNT(*) FROM solicitacoes_exames se WHERE {trecho_e}) AS n
        """, params_s + params_e)
        aviso_medico = None
        if not (cur.fetchone() or {}).get("n"):
            aviso_medico = (f"Nenhuma solicitação com o médico '{medico_nome}'. Confira se o nome "
                            "no cadastro está igual ao do MV.")
        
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
        return jsonify(success=True, aviso=aviso_medico)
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


@bp.route("/vinculo_secretaria", methods=["POST"])
@login_required
@perfil_required("Configuracoes")
def vincular_secretaria():
    """Secretária de médico: grava TODOS os médicos do usuário de uma vez.

    Recebe {UsuarioID, MedicoCods: [...]} e substitui os vínculos que ele tinha
    (lista vazia remove todos). Cada linha de usuario_medico é um médico; o
    modo médico (app/utils/modo_medico.py) junta todas.
    """
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    from app.routes.auditoria import auditar_acao
    try:
        _id_logado, usuario_nome = identificar_usuario(cur)
        data = request.json or {}
        usuario_id = data.get("UsuarioID")
        cods = []
        for c in data.get("MedicoCods") or []:
            c = str(c or "").strip()
            if c and c not in cods:
                cods.append(c)
        if not usuario_id:
            return jsonify(success=False, error="Usuário é obrigatório."), 400

        cur.execute("""SELECT u.Nome, p.PerfilNome FROM usuarios u
                         LEFT JOIN perfis p ON p.PerfilID = u.PerfilID
                        WHERE u.UsuarioID = %s""", (usuario_id,))
        u = cur.fetchone()
        if not u:
            return jsonify(success=False, error="Usuário não encontrado."), 404

        medicos = []
        if cods:
            ph = ",".join(["%s"] * len(cods))
            cur.execute(f"SELECT MedicoCod, MedicoNome FROM medicos WHERE MedicoCod IN ({ph})", cods)
            achados = {str(r["MedicoCod"]): (r.get("MedicoNome") or "").strip() for r in cur.fetchall()}
            faltando = [c for c in cods if not achados.get(c)]
            if faltando:
                return jsonify(success=False,
                               error="Médico não encontrado no cadastro: " + ", ".join(faltando)), 400
            medicos = [(c, achados[c]) for c in cods]

        cur.execute("SELECT MedicoNome FROM usuario_medico WHERE UsuarioID = %s", (usuario_id,))
        antes = sorted({(r.get("MedicoNome") or "").strip() for r in cur.fetchall()})
        cur.execute("DELETE FROM usuario_medico WHERE UsuarioID = %s", (usuario_id,))
        for cod, nome in medicos:
            cur.execute("INSERT INTO usuario_medico (UsuarioID, MedicoCod, MedicoNome) VALUES (%s, %s, %s)",
                        (usuario_id, cod, nome))
        depois = sorted({n for _c, n in medicos})

        # Mesmo aviso do vínculo de médico: nome que não casa com as
        # solicitações deixa a secretária com a lista vazia.
        from app.utils.modo_medico import filtro_sql
        sem_guia = []
        for cod, nome in medicos:
            trecho, params = filtro_sql({"MedicoCod": cod, "MedicoNome": nome}, "s")
            cur.execute(f"SELECT COUNT(*) AS n FROM solicitacoes s WHERE {trecho}", params)
            if not (cur.fetchone() or {}).get("n"):
                sem_guia.append(nome)
        avisos = []
        if sem_guia:
            avisos.append("Nenhuma solicitação com: " + ", ".join(sem_guia)
                          + ". Confira se o nome no cadastro está igual ao do MV.")
        from app.utils.modo_medico import perfil_eh
        if medicos and not perfil_eh(u.get("PerfilNome"), "secretaria"):
            avisos.append("O usuário não está no perfil Secretária: sem ele, não aparece o menu Solicitações.")

        auditar_acao(
            modulo="Configurações",
            acao="VINCULAR",
            descricao=(f"Médicos da secretária '{u['Nome']}' definidos por {usuario_nome}: "
                       + (", ".join(depois) or "nenhum") + "."),
            solicitacao_id=None,
            campos={"Usuário": ["", u["Nome"]],
                    "Médicos": [", ".join(antes), ", ".join(depois)],
                    "Ação": ["", "Vincular médicos à secretária"]},
            origem="SGC"
        )
        conn.commit()
        return jsonify(success=True, aviso=" ".join(avisos) or None, total=len(medicos))
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao vincular médicos da secretária:", e)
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
    # Código do prestador no MV (CD_PRESTADOR), escolhido na busca do modal.
    # É o mesmo que vem em solicitacoes.MedicoCod, e é por ele que o modo médico
    # filtra o Histórico. Sem ele (cadastro antigo, só nome) o sistema ainda
    # gera um código interno MED…, e o filtro cai para o nome.
    cod_mv = str(data.get("MedicoCod") or "").strip()

    if not nome:
        return jsonify(success=False, error="Nome do médico é obrigatório."), 400
    if cod_mv and not cod_mv.isdigit():
        return jsonify(success=False, error="Código do MV inválido."), 400

    _ensure_medicos_table()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cod = cod_mv or ("MED" + str(int(time.time() * 1000)) + str(random.randint(100, 999)))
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
            return jsonify(success=False, error="Este médico do MV já está cadastrado."), 400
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
        # Os usuários ligados a este médico seguem ligados quando o cadastro
        # troca o código interno MED… pelo código do MV.
        cur.execute("UPDATE usuario_medico SET MedicoCod=%s, MedicoNome=%s WHERE MedicoCod=%s",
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
            from app.utils.menus import ligar_menus_ganhos
            ligar_menus_ganhos(cur, perfil_id, modulos)
        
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
            from app.utils.menus import ligar_menus_ganhos
            ligar_menus_ganhos(cur, perfil_id,
                               set(modulos) - {m.strip() for m in modulos_antigos.split(",") if m.strip()})
        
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

    # Separação do fluxo por modo (Cirurgias / Exames). Roda depois do povoamento
    # para que a base nova também nasça separada. Ver app/utils/fluxo.py.
    try:
        from app.utils import fluxo
        if fluxo.garantir_esquema(cur):
            _commit_do_cursor(cur)
        # Conserta o excesso da primeira separação (etapa sem saída). Só
        # acrescenta, e não faz nada quando já está tudo no lugar.
        if fluxo.reparar_saidas(cur):
            _commit_do_cursor(cur)
    except Exception as e:
        print(f"[CONFIGURACOES] Aviso ao separar o fluxo por modo: {e}")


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

    O menu diz QUAIS etapas o perfil vê; a ORDEM é a de Configurações › Etapas
    por tela. Antes a ordem vinha do menu, e mudar a posição em "Etapas por
    tela" gravava mas não aparecia: a tela do Orientador, que tem menu, seguia
    na ordem antiga. Etapa do menu que não está na tela vai para o fim, na
    ordem do menu.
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
                LEFT JOIN status_etapas_tela et ON et.Tela = m.Tela AND et.StatusID = mes.StatusID
                WHERE m.Tela = %s AND m.Ativo = 1 AND (s.Ativo = 1 OR s.Ativo IS NULL)
                ORDER BY m.Ordem, (et.Ordem IS NULL), et.Ordem, mes.Ordem
            """, (perfil_id, tela))
        else:
            cursor.execute("""
                SELECT mes.StatusID, s.StatusNome
                FROM menu_etapa m
                JOIN menu_etapa_status mes ON mes.MenuID = m.MenuID
                JOIN statusautorizacao s ON s.StatusID = mes.StatusID
                LEFT JOIN status_etapas_tela et ON et.Tela = m.Tela AND et.StatusID = mes.StatusID
                WHERE m.Tela = %s AND m.Ativo = 1 AND (s.Ativo = 1 OR s.Ativo IS NULL)
                ORDER BY m.Ordem, (et.Ordem IS NULL), et.Ordem, mes.Ordem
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
        WHERE (s.Ativo = 1 OR s.Ativo IS NULL)
        ORDER BY e.Ordem
    """, (tela,))
    rows = cursor.fetchall()
    if rows:
        return rows
    # Fallback hardcoded
    fallbacks = {
        "autorizacao": ([4, 5, 6, 8, 21, 22, 9, 10, 12, 11, 13], "4,5,6,8,21,22,9,10,12,11,13"),
        "autorizacao_orientador": ([4, 22, 23, 7, 10, 11, 12, 19, 24, 17, 14, 15, 16], "4,22,23,7,10,11,12,19,24,17,14,15,16"),
        "autorizacao_sus_orientador": ([1, 4, 6, 9, 11, 12, 25, 26, 14, 16, 15], "1,4,6,9,11,12,25,26,14,16,15"),
        "autorizacao_sus": ([4, 5, 9, 12, 25, 26, 14, 16, 15], "4,5,9,12,25,26,14,16,15"),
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
        
        cur.execute("SELECT StatusNome, Ativo FROM statusautorizacao WHERE StatusID=%s", (status_id,))
        status_antigo = cur.fetchone()
        nome_antigo = status_antigo["StatusNome"] if status_antigo else ""
        # Renomear não mexe em ativo/desativado: sem o campo, fica como está
        # (o "Desativar" da tela do Fluxo é quem muda, e confere as guias).
        if "Ativo" not in data:
            ativo = status_antigo["Ativo"] if status_antigo and status_antigo.get("Ativo") is not None else 1
        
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


@bp.route("/status/<int:status_id>/ativo", methods=["POST"])
@login_required
@perfil_required("Configuracoes")
def status_ativo(status_id):
    """Ativa ou desativa um status (Configurações › Fluxo).

    Desativado, o status some das abas das telas e dos destinos de "Enviar
    para", e as rotas que movem guia recusam mandá-la para ele (fluxo.
    status_inativo). Só desativa sem guia parada nele: senão a guia ficaria
    numa aba que ninguém vê mais.
    """
    from app.routes.auditoria import auditar_acao
    ativo = bool((request.get_json(silent=True) or {}).get("ativo"))
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _id, usuario_nome = identificar_usuario(cur)
        cur.execute("SELECT StatusNome, Ativo FROM statusautorizacao WHERE StatusID=%s", (status_id,))
        st = cur.fetchone()
        if not st:
            return jsonify(success=False, error="Status não encontrado."), 404
        if not ativo:
            cur.execute("""
                SELECT COUNT(*) AS n FROM autorizacaostatushistorico h
                  JOIN (SELECT SolicitacaoID, MAX(StatusHistoricoID) AS m
                          FROM autorizacaostatushistorico GROUP BY SolicitacaoID) u
                    ON u.m = h.StatusHistoricoID
                 WHERE h.StatusID = %s""", (status_id,))
            n_cir = (cur.fetchone() or {}).get("n") or 0
            n_exa = 0
            try:
                cur.execute("SELECT COUNT(DISTINCT CONCAT(TipoExame, PedidoID)) AS n "
                            "FROM solicitacoes_exames WHERE StatusID = %s", (status_id,))
                n_exa = (cur.fetchone() or {}).get("n") or 0
            except Exception as e:
                print(f"[STATUS_ATIVO] contagem de exames: {e}")
            if n_cir or n_exa:
                partes = []
                if n_cir:
                    partes.append(f"{n_cir} guia{'s' if n_cir != 1 else ''} de cirurgia")
                if n_exa:
                    partes.append(f"{n_exa} pedido{'s' if n_exa != 1 else ''} de exame")
                return jsonify(success=False, error=(
                    f"Não dá para desativar '{st['StatusNome']}': há " + " e ".join(partes)
                    + " nesta etapa agora. Mova-os para outra etapa antes.")), 400
        cur.execute("UPDATE statusautorizacao SET Ativo=%s WHERE StatusID=%s", (1 if ativo else 0, status_id))
        auditar_acao(
            modulo="Configurações", acao="EDITAR",
            descricao=f"Status '{st['StatusNome']}' {'ativado' if ativo else 'desativado'} por {usuario_nome}.",
            solicitacao_id=None,
            campos={"Status": ["", st["StatusNome"]],
                    "Ativo": ["Sim" if st.get("Ativo") else "Não", "Sim" if ativo else "Não"]},
            origem="SGC")
        conn.commit()
        return jsonify(success=True, ativo=ativo)
    except Exception as e:
        conn.rollback()
        print("[ERRO] Erro ao ativar/desativar status:", e)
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
    """Status e transições do modo pedido (?modo=cirurgia|exames; vazio = todos).

    O fluxo é separado por modo desde app/utils/fluxo.py: sem o filtro, quem
    configura Exames mexeria — e veria — o fluxo cirúrgico inteiro.
    """
    from app.utils import fluxo
    modo = fluxo.normalizar(request.args.get("modo"))
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _ensure_status_transicao_table(cur)
        # status_do_modo já devolve StatusCategoria: é ela que diz se a etapa
        # é de um módulo ou dos dois, e a tela deixa trocar isso.
        status_list = fluxo.status_do_modo(cur, modo) or []
        transicoes = fluxo.transicoes(cur, modo)
        return jsonify(success=True, status=status_list, transicoes=transicoes,
                       modo=modo or "", modos=[{"slug": m, "label": fluxo.ROTULO[m]}
                                               for m in fluxo.MODOS])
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
    from app.utils import fluxo
    data = request.json or {}
    origem = data.get("StatusOrigemID")
    destino = data.get("StatusDestinoID")
    modo = fluxo.normalizar(data.get("modo"))
    if origem is None or destino is None:
        return jsonify(success=False, error="StatusOrigemID e StatusDestinoID são obrigatórios."), 400
    if not modo:
        # Sem modo a regra valeria nos dois — e era justamente a mistura que se
        # foi desfazer. Melhor recusar do que gravar a coisa errada em silêncio.
        return jsonify(success=False, error="Escolha Cirurgias ou Exames antes de criar a regra."), 400
    try:
        origem, destino = int(origem), int(destino)
    except (ValueError, TypeError):
        return jsonify(success=False, error="IDs inválidos."), 400
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        _ensure_status_transicao_table(cur)
        cur.execute(
            "INSERT IGNORE INTO status_transicao (StatusOrigemID, StatusDestinoID, Modo) "
            "VALUES (%s, %s, %s)",
            (origem, destino, modo)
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
    from app.utils import fluxo
    origem = request.args.get("StatusOrigemID")
    destino = request.args.get("StatusDestinoID")
    modo = fluxo.normalizar(request.args.get("modo"))
    if not origem or not destino:
        return jsonify(success=False, error="StatusOrigemID e StatusDestinoID são obrigatórios."), 400
    if not modo:
        return jsonify(success=False, error="Escolha Cirurgias ou Exames antes de remover a regra."), 400
    try:
        origem, destino = int(origem), int(destino)
    except (ValueError, TypeError):
        return jsonify(success=False, error="IDs inválidos."), 400
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        # Só o modo pedido: a mesma passagem pode ser legítima do outro lado.
        cur.execute(
            "DELETE FROM status_transicao "
            "WHERE StatusOrigemID=%s AND StatusDestinoID=%s AND Modo=%s",
            (origem, destino, modo)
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
    """Regras e status para os modais que movem etapa.

    O modo vem da query ou, na falta dela, do modo de trabalho da sessão — que
    é o certo para os modais das telas, onde ninguém escolhe modo nenhum.
    """
    from app.utils import fluxo
    modo = fluxo.normalizar(request.args.get("modo")) or fluxo.modo_da_sessao(session)
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        if request.args.get("fluxo") in ("geral", "particular"):
            # Fluxo Geral: passagens do NEOH e os nomes das fases de lá. Fluxo
            # Particular: por cima, as passagens e os nomes dele (fluxo_particular).
            from app.utils import fluxo_geral, fluxo_particular
            part = request.args.get("fluxo") == "particular"
            nomes = {**fluxo_geral.NOME, **(fluxo_particular.NOME if part else {})}
            cur.execute("SELECT StatusID, StatusNome FROM statusautorizacao WHERE Ativo = 1 OR Ativo IS NULL")
            status_list = [{"id": r["StatusID"], "nome": nomes.get(r["StatusID"], r["StatusNome"])}
                           for r in cur.fetchall()]
            regras = fluxo.transicoes(cur, fluxo.CIRURGIA, so_ativos=True)
            regras.update(fluxo_geral.transicoes(cur))   # fases do NEOH: as passagens de lá
            if part:
                regras.update(fluxo_particular.passagens_da_sessao())
            return jsonify(success=True, regras=regras, status=status_list)
        _ensure_status_transicao_table(cur)
        # Os modais de "Enviar para" não oferecem etapa desativada.
        transicoes = fluxo.transicoes(cur, modo, so_ativos=True)
        status_list = [{"id": r["StatusID"],
                        "nome": fluxo.nome_no_modo(r["StatusID"], r["StatusNome"], modo) if modo else r["StatusNome"]}
                       for r in (fluxo.status_do_modo(cur, modo, so_ativos=True) or [])]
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
# (id, nome, modo). As telas de exames faltavam: as etapas delas existem no
# banco desde sempre (status_etapas_tela), mas não apareciam aqui — não havia
# como editá-las por tela nenhuma.
#
# O modo vem junto porque as etapas são separadas entre Cirurgias e Exames
# (ver app/utils/fluxo.py): oferecer "Validação OPME" para a fila de exames é
# o mesmo vazamento que já foi corrigido no fluxo de status.
TELAS_ETAPAS = [
    ("autorizacao", "Autorização", "cirurgia"),
    ("autorizacao_orientador", "Autorização Orientador", "cirurgia"),
    ("autorizacao_sus", "Autorização SUS", "cirurgia"),
    ("autorizacao_sus_orientador", "Autorização SUS Orientador", "cirurgia"),
    ("exames", "Fila de Exames", "exames"),
    ("exames_agendamento", "Agendar exames", "exames"),
    # A aplicação de quimio ocular É uma solicitação de cirurgia, então as
    # etapas dela vêm do fluxo de cirurgia. A tela é própria porque começa em
    # Solicitação Recebida, que a de Autorização não tem (ver app/utils/quimio.py).
    ("quimio", "Tratamento Quimio Ocular", "cirurgia"),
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
        telas_info = [{"id": tid, "nome": tnome, "modo": tmodo}
                      for tid, tnome, tmodo in TELAS_ETAPAS]
        # StatusCategoria vai junto para a tela só oferecer as etapas do modo
        # dela (NULL = etapa dos dois, como Documentação e Liberada).
        cur.execute("""SELECT StatusID, StatusNome, StatusCategoria
                         FROM statusautorizacao ORDER BY StatusID""")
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
    from app.utils.anexos_regras import garantir_coluna_geral
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        garantir_coluna_geral(cur)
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
        "ObrigatorioGeral": 1 if d.get("obrigatorio_geral") else 0,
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
                             Carater=%s, Obrigatorio=%s, ObrigatorioGeral=%s, ObrigatorioMedico=%s,
                             GeraPendencia=%s, Ativo=%s WHERE TipoAnexoID=%s""",
                        (*campos.values(), tipo_id))
            acao = "editado"
        else:
            cur.execute("""SELECT COALESCE(MAX(Ordem),0)+1 AS N FROM tipos_anexo""")
            ordem = cur.fetchone()["N"]
            cur.execute("""INSERT INTO tipos_anexo (Nome, Descricao, CodigoIntegracao, Carater,
                             Obrigatorio, ObrigatorioGeral, ObrigatorioMedico, GeraPendencia, Ativo, Ordem)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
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


# ==============================================================
# 🔹 Tempos e alertas
# ==============================================================
# Dois números que a operação precisa mexer sem pedir deploy: a partir de
# quantas horas parado um card entra em alerta (padrão e por etapa) e quantas
# horas depois do horário marcado um agendamento sem baixa volta para a fila.
# Ver app/utils/tempos.py e app/utils/retorno_agenda.py.

@bp.route("/tempos")
@login_required
@bloquear_perfil_sus
def tempos_alertas():
    from app.utils import tempos as _t

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        alertas = _t.carregar(cur)
        retorno = _t.retorno_horas(cur)
        destinos = _t.destinos(cur)
        # Só as etapas que alguma tela exibe: a lista inteira de statusautorizacao
        # traz etapas que ninguém vê, e um formulário com trinta campos mortos é
        # um convite a configurar a coisa errada.
        cur.execute("""
            SELECT sa.StatusID, sa.StatusNome,
                   GROUP_CONCAT(DISTINCT e.Tela ORDER BY e.Tela SEPARATOR ', ') AS Telas
              FROM statusautorizacao sa
              LEFT JOIN status_etapas_tela e ON e.StatusID = sa.StatusID
             GROUP BY sa.StatusID, sa.StatusNome
             ORDER BY sa.StatusID
        """)
        etapas = cur.fetchall()
        # Convênios que trazem solicitações: são os que têm guia andando.
        cur.execute("""SELECT ConvenioCod, ConvenioNome FROM convenios
                        WHERE Ativo = 1 AND TrazerSolicitacoes = 1 ORDER BY ConvenioNome""")
        convenios_lista = cur.fetchall()
        # Régua de escalonamento (app/utils/regua.py).
        from app.utils import regua as _regua
        regras_regua = _regua.regras(cur)
        hora_email = _regua.hora_email(cur)
        cur.execute("SELECT PerfilID, PerfilNome FROM perfis WHERE Ativo = 1 ORDER BY PerfilNome")
        perfis_lista = cur.fetchall()
        # Em Análise por convênio: o prazo vigente e a média que o alimenta.
        medias = _t.medias_por_convenio(cur, 6)
        cur.execute("""SELECT t.ConvenioCod, t.Horas, t.AtualizadoPor, c.ConvenioNome
                         FROM tempos_convenio t LEFT JOIN convenios c ON c.ConvenioCod = t.ConvenioCod
                        WHERE t.StatusID = 6 ORDER BY c.ConvenioNome""")
        em_analise = [{"cod": r["ConvenioCod"], "nome": r["ConvenioNome"] or str(r["ConvenioCod"]),
                       "horas": r["Horas"], "auto": r["AtualizadoPor"] == _t.AUTOMATICO,
                       "media": (medias.get(int(r["ConvenioCod"])) or (None, 0))[0],
                       "n": (medias.get(int(r["ConvenioCod"])) or (None, 0))[1]} for r in cur.fetchall()]
        conn.commit()
    finally:
        cur.close()
        conn.close()

    for e in etapas:
        e["Horas"] = alertas.por_etapa.get(int(e["StatusID"]))
    # {ConvenioCod: {StatusID: horas}} — StatusID 0 = todas as etapas.
    por_conv = {}
    for (conv, sid), h in alertas.por_convenio.items():
        por_conv.setdefault(str(conv), {})[str(sid)] = h
    return render_template("configuracoes/tempos.html",
                           aba_ativa="tempos",
                           padrao=alertas.padrao, retorno=retorno, faixas=alertas.faixas,
                           destinos=destinos, etapas=etapas, limites=_t.LIMITES,
                           convenios_lista=convenios_lista, por_convenio=por_conv,
                           regras_regua=regras_regua, perfis_lista=perfis_lista,
                           hora_email=hora_email, smtp_ok=bool(_regua.smtp_config()),
                           em_analise=em_analise, dias_media=_t.DIAS_MEDIA, minimo_media=_t.MINIMO_PASSAGENS)


@bp.route("/tempos/media", methods=["POST"])
@login_required
@bloquear_perfil_sus
def tempos_media_recalcular():
    """Recalcula agora o prazo automático de Em Análise (média por convênio)."""
    from app.utils import tempos as _t
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        n = _t.atualizar_automatico(cur, forcar=True)
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return jsonify(ok=True, gravados=n)


@bp.route("/regua", methods=["POST"])
@login_required
@bloquear_perfil_sus
def regua_salvar():
    """Grava a régua inteira. Corpo: {regras: [...], hora_email}."""
    from app.utils import regua as _regua
    d = request.get_json(silent=True) or {}
    usuario = (session.get("user", {}) or {}).get("Nome") or session.get("nome") or ""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        antes = _regua.regras(cur)
        n = _regua.salvar_regras(cur, d.get("regras") or [], usuario)
        if str(d.get("hora_email", "")).strip().isdigit():
            _regua.salvar_hora_email(cur, int(d["hora_email"]), usuario)
        conn.commit()
        depois = _regua.regras(cur)
    except Exception as e:
        conn.rollback()
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()
    try:
        from app.routes.auditoria import auditar_acao
        limpa = lambda lista: [{k: r[k] for k in ("StatusID", "ConvenioCod", "Nivel", "HorasAposPrazo",
                                                   "AvisoSistema", "Email", "Perfis")} for r in lista]
        auditar_acao(modulo="Configurações", acao="REGUA_ESCALONAMENTO",
                     descricao=f"Régua de escalonamento salva por {usuario or 'usuário'} ({n} regra(s)).",
                     campos={"Regras": [limpa(antes), limpa(depois)]}, origem="SGC")
    except Exception as e:
        print(f"[CONFIG] auditoria régua: {e}")
    return jsonify(success=True, regras=len(depois),
                   ids=[r["RegraID"] for r in depois])


@bp.route("/regua/teste_email", methods=["POST"])
@login_required
@bloquear_perfil_sus
def regua_teste_email():
    """Manda um e-mail de teste para o próprio usuário (confere o SMTP)."""
    from app.utils import regua as _regua
    cfg = _regua.smtp_config()
    if not cfg:
        return jsonify(success=False, error="Servidor de e-mail não configurado. Preencha em "
                                            "Configurações › E-mail (SMTP)."), 400
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT Nome, Email FROM usuarios WHERE UsuarioID = %s", (session.get("usuario_id"),))
        u = cur.fetchone() or {}
    finally:
        cur.close()
        conn.close()
    if not (u.get("Email") or "").strip():
        return jsonify(success=False, error="Seu usuário não tem e-mail no cadastro."), 400
    # Com guias vencidas, o teste já é o e-mail diário de verdade (marcado como
    # simulação); sem nenhuma, uma mensagem curta só para conferir o servidor.
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True, buffered=True)
        try:
            n = _regua.enviar_simulacao(cur, u["Email"].strip(), u.get("Nome") or "")
        finally:
            cur.close()
            conn.close()
        return jsonify(success=True, email=u["Email"].strip(), guias=n)
    except RuntimeError:
        pass
    except Exception as e:
        return jsonify(success=False, error=f"Falha ao enviar: {e}"), 500
    try:
        _regua._enviar_email(cfg, u["Email"].strip(), "SGI · teste do aviso de atrasos",
                             f"<p>Olá, {u.get('Nome') or ''}. Este é um teste do e-mail diário de atrasos do SGI.</p>",
                             "Teste do e-mail diário de atrasos do SGI.")
    except Exception as e:
        return jsonify(success=False, error=f"Falha ao enviar: {e}"), 500
    return jsonify(success=True, email=u["Email"].strip())


@bp.route("/tempos/convenio", methods=["POST"])
@login_required
@bloquear_perfil_sus
def tempos_convenio_salvar():
    """Ajustes de tempo de UM convênio. Corpo: {convenio, geral, etapas: {StatusID: horas}}."""
    from app.utils import tempos as _t
    d = request.get_json(silent=True) or {}
    try:
        conv = int(d.get("convenio"))
    except (TypeError, ValueError):
        return jsonify(success=False, error="Escolha o convênio."), 400
    usuario = (session.get("user", {}) or {}).get("Nome") or session.get("nome") or ""
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        antes = {k: v for k, v in _t.por_convenio(cur).items() if k[0] == conv}
        n = _t.salvar_convenio(cur, conv, d.get("geral"), d.get("etapas") or {}, usuario)
        conn.commit()
    except Exception as e:
        conn.rollback()
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()
    try:
        from app.routes.auditoria import auditar_acao
        auditar_acao(modulo="Configurações", acao="TEMPOS_CONVENIO",
                     descricao=f"Tempos de alerta do convênio {conv} ajustados por {usuario or 'usuário'} "
                               f"({n} ajuste(s)).",
                     campos={"Convenio": conv,
                             "Antes": {str(k[1]): v for k, v in antes.items()}},
                     origem="SGC")
    except Exception as e:
        print(f"[CONFIG] auditoria tempos convênio: {e}")
    return jsonify(success=True, ajustes=n)


@bp.route("/tempos/salvar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def tempos_salvar():
    from app.utils import tempos as _t

    por_etapa = {}
    for chave, valor in request.form.items():
        if chave.startswith("etapa_"):
            por_etapa[chave[len("etapa_"):]] = valor.strip()

    usuario = (session.get("user", {}) or {}).get("Nome") or session.get("nome") or ""

    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        _t.salvar(cur,
                  padrao=request.form.get("padrao"),
                  retorno=request.form.get("retorno"),
                  por_etapa=por_etapa,
                  destino_falta=request.form.get("destino_falta"),
                  destino_sem_baixa=request.form.get("destino_sem_baixa"),
                  destino_concluido=request.form.get("destino_concluido"),
                  faixa1=request.form.get("faixa1"),
                  faixa2=request.form.get("faixa2"),
                  usuario=usuario)
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"[CONFIG] tempos: {e}")
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()

    try:
        _auditar_tempos(usuario)
    except Exception as e:
        print(f"[CONFIG] auditoria de tempos: {e}")
    return jsonify(success=True)


def _auditar_tempos(usuario):
    from app.routes.auditoria import auditar_acao
    auditar_acao(modulo="Configurações", acao="TEMPOS_ALERTA",
                 descricao=f"Tempos de alerta e devolução atualizados por {usuario or 'usuário'}.",
                 origem="SGC")


# ==============================================================
# 🔹 Sugestão de login a partir do nome
# ==============================================================
# Regra combinada: primeiro nome + último sobrenome, sem acento e em
# minúsculas — "WALDIR NASCIMENTO SILVA PEREIRA" vira "waldir.pereira".
#
# Fica no servidor, e não só no JavaScript da tela, porque a parte difícil não
# é montar o texto: é garantir que ele ainda não exista. Só o banco sabe disso,
# e sugerir um login já ocupado seria empurrar o usuário para o erro
# "Já existe usuário com este login" no fim do cadastro.

# Partículas não entram no login: "MARIA DAS DORES DE SOUZA" tem de virar
# "maria.souza", não "maria.souza" com um "de" no meio nem "maria.de".
_PARTICULAS = {"de", "da", "do", "das", "dos", "e", "di", "du", "del",
               "della", "van", "von", "la", "le", "d"}

# Sufixos de geração não são sobrenome. Sem isto, "JOSÉ SÉRGIO ALBUQUERQUE DE
# ALMEIDA FILHO" viraria "jose.filho", que não identifica ninguém — e todo
# "FILHO" da casa disputaria o mesmo login.
_SUFIXOS = {"filho", "filha", "junior", "jr", "neto", "neta", "sobrinho",
            "sobrinha", "segundo", "terceiro"}


def _sem_acento(texto):
    import unicodedata
    normalizado = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in normalizado if not unicodedata.combining(c))


def _partes_do_nome(nome):
    """Tokens aproveitáveis do nome, já sem acento, minúsculos e sem partícula."""
    import re as _re
    limpo = _sem_acento(nome or "").lower()
    # Só letras e números: hífen, apóstrofo e ponto viram separador, senão
    # "D'ÁVILA" sairia como "d'avila" e quebraria o login.
    brutos = [p for p in _re.split(r"[^a-z0-9]+", limpo) if p]
    uteis = [p for p in brutos if p not in _PARTICULAS]
    return uteis or brutos


def _candidatos_de_login(nome):
    """Logins possíveis para o nome, do preferido ao menos preferido."""
    partes = _partes_do_nome(nome)
    if not partes:
        return []

    # O sobrenome é o último que não seja sufixo de geração; se sobrar só o
    # sufixo, ele volta a valer — melhor "jose.filho" do que login nenhum.
    sobrenomes = [p for p in partes[1:] if p not in _SUFIXOS] or partes[1:]
    if not sobrenomes:
        base = partes[0]
    else:
        base = f"{partes[0]}.{sobrenomes[-1]}"

    candidatos = [base]
    # Antes de numerar, tenta o sobrenome anterior: "waldir.silva.pereira" diz
    # mais sobre quem é a pessoa do que "waldir.pereira2".
    if len(sobrenomes) >= 2:
        candidatos.append(f"{partes[0]}.{sobrenomes[-2]}.{sobrenomes[-1]}")
    for n in range(2, 60):
        candidatos.append(f"{base}{n}")
    return candidatos


def _login_livre(cur, candidatos):
    """Primeiro candidato que ninguém usa, comparando login E identificador SSO."""
    if not candidatos:
        return ""
    ph = ",".join(["%s"] * len(candidatos))
    cur.execute(f"""SELECT LOWER(Login) AS L FROM usuarios WHERE LOWER(Login) IN ({ph})
                    UNION
                    SELECT LOWER(SSO_Identificador) FROM usuarios
                     WHERE LOWER(SSO_Identificador) IN ({ph})""",
                candidatos + candidatos)
    ocupados = {r["L"] for r in cur.fetchall() if r.get("L")}
    for c in candidatos:
        if c not in ocupados:
            return c
    return candidatos[-1]


@bp.route("/usuario/login-sugerido")
@login_required
def usuario_login_sugerido():
    """Login livre para o nome digitado. Consumido enquanto se digita."""
    nome = (request.args.get("nome") or "").strip()
    if not nome:
        return jsonify(success=True, login="", base="")

    candidatos = _candidatos_de_login(nome)
    if not candidatos:
        return jsonify(success=True, login="", base="")

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        escolhido = _login_livre(cur, candidatos)
    except Exception as e:
        print(f"[CONFIG] sugestão de login: {e}")
        escolhido = candidatos[0]
    finally:
        cur.close()
        conn.close()

    return jsonify(success=True, login=escolhido, base=candidatos[0],
                   alternativo=escolhido != candidatos[0])


# ==============================================================
# 🔹 Acesso a Cirurgias / Exames (do PERFIL, visto da tela de usuário)
# ==============================================================
# São as duas categorias do menu lateral. Quem decide qual delas a pessoa vê é
# o módulo do perfil — "Solicitacao" liga Cirurgias, "Exames" liga Exames (ver
# app/utils/modo.py). Isso vivia só na aba Perfis, onde há treze caixinhas; na
# hora de cadastrar alguém, a pergunta prática é apenas "essa pessoa trabalha
# com cirurgias, com exames, ou com os dois?".
#
# O ajuste é do PERFIL, não do usuário: mexer aqui vale para todos que usam o
# mesmo perfil. Por isso a rota devolve quantos são, e a tela avisa antes.

ACESSOS = {"cirurgias": "Solicitacao", "exames": "Exames"}


def _acessos_do_perfil(cur, perfil_id):
    cur.execute("SELECT Modulo FROM perfil_modulo WHERE PerfilID=%s", (perfil_id,))
    mods = {r["Modulo"] for r in cur.fetchall()}
    cur.execute("SELECT COUNT(*) AS n FROM usuarios WHERE PerfilID=%s AND Ativo=1",
                (perfil_id,))
    linha = cur.fetchone() or {}
    cur.execute("SELECT PerfilNome FROM perfis WHERE PerfilID=%s", (perfil_id,))
    perfil = cur.fetchone() or {}
    return {
        "cirurgias": ACESSOS["cirurgias"] in mods,
        "exames": ACESSOS["exames"] in mods,
        "usuarios": int(linha.get("n") or 0),
        "perfil_nome": perfil.get("PerfilNome") or "",
    }


@bp.route("/perfil/<int:perfil_id>/acessos", methods=["GET"])
@login_required
def perfil_acessos(perfil_id):
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _ensure_perfil_modulo_table()
        return jsonify(success=True, **_acessos_do_perfil(cur, perfil_id))
    except Exception as e:
        print(f"[CONFIG] acessos do perfil {perfil_id}: {e}")
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


@bp.route("/perfil/<int:perfil_id>/acessos", methods=["POST"])
@login_required
def perfil_acessos_salvar(perfil_id):
    dados = request.get_json(silent=True) or {}
    from app.routes.auditoria import auditar_acao

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        _ensure_perfil_modulo_table()
        # Secretária de médico não ganha Cirurgias/Exames por aqui: o módulo
        # Solicitacao abriria a tela Solicitações inteira. O acesso dela é o
        # menu próprio (SolicitacoesMedico), dado pela grade de Perfis.
        cur.execute("SELECT PerfilNome FROM perfis WHERE PerfilID = %s", (perfil_id,))
        from app.utils.modo_medico import perfil_eh
        if perfil_eh((cur.fetchone() or {}).get("PerfilNome"), "secretaria") and any(
                dados.get(k) for k in ACESSOS):
            return jsonify(success=False, error="O perfil Secretária não usa Cirurgias/Exames: "
                                                "ela vê as solicitações pelo menu próprio."), 400
        antes = _acessos_do_perfil(cur, perfil_id)

        mudou = {}
        for chave, modulo in ACESSOS.items():
            if chave not in dados:
                continue
            quer = bool(dados[chave])
            if quer == antes[chave]:
                continue
            if quer:
                # INSERT IGNORE: a chave primária é (PerfilID, Modulo), então
                # dois cliques seguidos não viram erro na cara do usuário.
                cur.execute("INSERT IGNORE INTO perfil_modulo (PerfilID, Modulo) VALUES (%s,%s)",
                            (perfil_id, modulo))
            else:
                cur.execute("DELETE FROM perfil_modulo WHERE PerfilID=%s AND Modulo=%s",
                            (perfil_id, modulo))
            mudou[chave] = quer

        if mudou:
            conn.commit()
            # O menu e o decorator guardam os módulos do perfil na SESSÃO de
            # quem está logado. Sem limpar, quem acabou de mexer continuaria
            # vendo o menu antigo e juraria que não salvou.
            try:
                session.pop("modulos_permitidos_cache", None)
                session.modified = True
            except Exception:
                pass
            texto = ", ".join(f"{k}: {'liberado' if v else 'bloqueado'}"
                              for k, v in mudou.items())
            try:
                auditar_acao(modulo="Configurações", acao="ACESSO_PERFIL",
                             descricao=f"Acesso do perfil '{antes['perfil_nome']}' alterado ({texto}).",
                             campos={k: [str(antes[k]), str(v)] for k, v in mudou.items()},
                             origem="SGC")
            except Exception as e:
                print(f"[CONFIG] auditoria de acesso: {e}")

        return jsonify(success=True, **_acessos_do_perfil(cur, perfil_id))
    except Exception as e:
        conn.rollback()
        print(f"[CONFIG] salvar acessos do perfil {perfil_id}: {e}")
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 Módulo de uma etapa (Cirurgias / Exames / os dois)
# ==============================================================
# statusautorizacao.StatusCategoria: 'cirurgia', 'exames' ou NULL.
#
# NULL não é "não classificado": é "serve aos DOIS". Documentação, Liberada e
# Autorizada são a mesma etapa nos dois fluxos, e forçá-las para um lado seria
# mentir. A classificação inicial saiu das telas em que cada etapa aparece
# (ver app/utils/fluxo.py) e acerta a maioria; esta rota existe para corrigir
# o resto sem precisar de deploy.

@bp.route("/status/<int:status_id>/modo", methods=["POST"])
@login_required
def status_modo(status_id):
    from app.utils import fluxo as _f
    from app.routes.auditoria import auditar_acao

    dados = request.get_json(silent=True) or {}
    pedido = (dados.get("modo") or "").strip().lower()
    # "ambos" e vazio viram NULL, que é como o banco guarda "dos dois".
    if pedido in ("", "ambos", "os dois", "null"):
        novo = None
    else:
        novo = _f.normalizar(pedido)
        if not novo:
            return jsonify(success=False, error="Módulo inválido."), 400

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT StatusNome, StatusCategoria FROM statusautorizacao WHERE StatusID=%s",
                    (status_id,))
        linha = cur.fetchone()
        if not linha:
            return jsonify(success=False, error="Etapa não encontrada."), 404
        antes = linha.get("StatusCategoria")

        cur.execute("UPDATE statusautorizacao SET StatusCategoria=%s WHERE StatusID=%s",
                    (novo, status_id))

        # Virou exclusiva de um módulo: some como DESTINO no outro. É o que a
        # escolha quer dizer — "esta etapa não é de lá" — e sem isso ela
        # continuaria no menu "mover para" do outro fluxo. Como origem ela
        # permanece: quem já está nela precisa ter para onde ir.
        if novo:
            cur.execute("""DELETE FROM status_transicao
                            WHERE StatusDestinoID=%s AND Modo <> %s""", (status_id, novo))
        conn.commit()

        # Mudar o módulo da etapa pode deixar outra sem saída no fluxo — é o
        # mesmo risco da separação original. O reparo roda aqui e devolve o que
        # faltar, para ninguém ficar travado por causa desta troca.
        try:
            _f.reparar_saidas(cur)
            conn.commit()
        except Exception as e:
            print(f"[CONFIG] reparo após trocar módulo da etapa: {e}")

        try:
            auditar_acao(modulo="Configurações", acao="MODULO_ETAPA",
                         descricao=f"Etapa '{linha['StatusNome']}' passou a valer para "
                                   f"{novo or 'os dois módulos'}.",
                         campos={"StatusCategoria": [antes or "ambos", novo or "ambos"]},
                         origem="SGC")
        except Exception as e:
            print(f"[CONFIG] auditoria de módulo da etapa: {e}")

        return jsonify(success=True, modo=novo or "")
    except Exception as e:
        conn.rollback()
        print(f"[CONFIG] módulo da etapa {status_id}: {e}")
        return jsonify(success=False, error=str(e)), 500
    finally:
        cur.close()
        conn.close()


# ==============================================================
# 🔹 Modo treinamento (MV de homologação)
# ==============================================================
@bp.route("/treinamento", methods=["GET", "POST"])
@login_required
def treinamento():
    """Liga/desliga o modo treinamento para o usuário atual.

    Vale só para quem pediu: o modo mora na sessão. Fosse global, uma pessoa
    treinando levaria o hospital inteiro para a base de teste.
    """
    from app.utils import mv_modo
    import conexao_mv
    from app.routes.auditoria import auditar_acao

    if request.method == "GET":
        return jsonify(success=True, disponivel=mv_modo.permitido(),
                       ativo=mv_modo.ativo(), base=conexao_mv.descricao())

    if not mv_modo.permitido():
        return jsonify(success=False,
                       error="Modo treinamento não está configurado neste servidor."), 400

    dados = request.get_json(silent=True) or {}
    ligar = bool(dados.get("ligar"))

    # Entrar num modo que não conversa com nada é o pior dos dois mundos: a
    # pessoa acha que está treinando e tudo falha. Testa antes de ligar.
    if ligar:
        ok, detalhe = conexao_mv.testar(conexao_mv.TESTE)
        if not ok:
            return jsonify(success=False,
                           error=f"O MV de treinamento não respondeu: {detalhe}"), 502

    final = mv_modo.definir(ligar)
    try:
        auditar_acao(modulo="Configurações", acao="MODO_TREINAMENTO",
                     descricao=("Entrou no modo treinamento (MV de homologação)."
                                if final else "Saiu do modo treinamento."),
                     origem="SGC")
    except Exception as e:
        print(f"[CONFIG] auditoria de treinamento: {e}")
    return jsonify(success=True, ativo=final, base=conexao_mv.descricao())


# ==============================================================
# 🔹 Tratamento ocular — procedimentos que vão para a Quimio
# ==============================================================
# O catálogo `quimio_procedimentos` decide o que é injeção intravítrea: a
# solicitação com um destes códigos sai de Solicitações e vira sessão de um
# tratamento na tela de Quimio. Cada linha tem os DOIS códigos do procedimento —
# o da cirurgia (guia do MV) e o TUSS (Nova solicitação externa). Ver
# app/utils/quimio.py (codigos_catalogo).

def _auditar_quimio_catalogo(descricao, campos):
    try:
        from app.routes.auditoria import registrar_auditoria
        registrar_auditoria(usuario_id=session.get("usuario_id"),
                            modulo="QuimioOcular", acao="CONFIG",
                            descricao=descricao, campos=campos)
    except Exception as e:
        print(f"[TRATAMENTO_OCULAR] Falha ao auditar: {e}")


@bp.route("/tratamento_ocular")
@login_required
@bloquear_perfil_sus
def tratamento_ocular():
    from app.utils import quimio
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        quimio.garantir_esquema(cur)
        conn.commit()
        cur.execute("""
            SELECT q.*,
                   (SELECT COUNT(*) FROM solicitacoes s
                     WHERE s.ProcedimentoID IN (q.ProcedimentoID, q.CodigoTUSS)) AS Solicitacoes
              FROM quimio_procedimentos q
             ORDER BY q.Ativo DESC, q.Rotulo
        """)
        itens = cur.fetchall()
    finally:
        cur.close()
        conn.close()
    return render_template("configuracoes/tratamento_ocular.html", itens=itens)


@bp.route("/tratamento_ocular/salvar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def tratamento_ocular_salvar():
    """Inclui ou altera um procedimento (chave: código da cirurgia no MV)."""
    d = request.get_json(silent=True) or {}
    pid = str(d.get("procedimento_id") or "").strip()
    tuss = re.sub(r"\D", "", str(d.get("tuss") or "")) or None
    rotulo = (str(d.get("rotulo") or "").strip() or None)
    medicamento = (str(d.get("medicamento") or "").strip() or None)
    if not pid.isdigit():
        return jsonify(success=False, error="Escolha o procedimento na lista do MV."), 400
    if not rotulo:
        return jsonify(success=False, error="Informe o nome do procedimento."), 400

    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        # O mesmo TUSS em dois procedimentos deixaria a solicitação sem dono.
        if tuss:
            cur.execute("""SELECT ProcedimentoID FROM quimio_procedimentos
                            WHERE (CodigoTUSS = %s OR ProcedimentoID = %s)
                              AND ProcedimentoID <> %s""", (tuss, tuss, pid))
            if cur.fetchone():
                return jsonify(success=False,
                               error=f"O código {tuss} já está em outro procedimento."), 400
        cur.execute("SELECT * FROM quimio_procedimentos WHERE ProcedimentoID = %s", (pid,))
        antes = cur.fetchone()
        cur.execute("""
            INSERT INTO quimio_procedimentos
                (ProcedimentoID, CodigoTUSS, Rotulo, MedicamentoPadrao, Ativo)
            VALUES (%s, %s, %s, %s, 1)
            ON DUPLICATE KEY UPDATE CodigoTUSS = VALUES(CodigoTUSS),
                Rotulo = VALUES(Rotulo), MedicamentoPadrao = VALUES(MedicamentoPadrao)
        """, (pid, tuss, rotulo[:160], (medicamento or "")[:80] or None))
        conn.commit()
    finally:
        cur.close()
        conn.close()

    _auditar_quimio_catalogo(
        f'Tratamento ocular: procedimento {pid} ({rotulo}) '
        f'{"alterado" if antes else "incluído"}',
        {"ProcedimentoID": pid, "CodigoTUSS": tuss, "Rotulo": rotulo,
         "MedicamentoPadrao": medicamento,
         "Antes": {k: antes[k] for k in ("CodigoTUSS", "Rotulo", "MedicamentoPadrao")} if antes else None})
    return jsonify(success=True)


@bp.route("/tratamento_ocular/alternar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def tratamento_ocular_alternar():
    """Liga/desliga. Desligado, o código volta a aparecer em Solicitações e
    deixa de abrir tratamento; o que já virou tratamento continua lá."""
    d = request.get_json(silent=True) or {}
    pid = str(d.get("procedimento_id") or "").strip()
    ativo = 1 if d.get("ativo") else 0
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("UPDATE quimio_procedimentos SET Ativo = %s WHERE ProcedimentoID = %s",
                    (ativo, pid))
        conn.commit()
        cur.execute("SELECT Rotulo, Ativo FROM quimio_procedimentos WHERE ProcedimentoID = %s",
                    (pid,))
        r = cur.fetchone()
    finally:
        cur.close()
        conn.close()
    if not r:
        return jsonify(success=False, error="Procedimento não encontrado"), 404
    _auditar_quimio_catalogo(
        f'Tratamento ocular: procedimento {pid} ({r["Rotulo"]}) '
        f'{"ativado" if r["Ativo"] else "desativado"}',
        {"ProcedimentoID": pid, "Ativo": int(r["Ativo"])})
    return jsonify(success=True, ativo=int(r["Ativo"]))


# ==============================================================
# 🔹 Salas do mapa cirúrgico
# ==============================================================
# Quais salas do MV aparecem no Mapa cirúrgico. Ver app/utils/mapa_salas.py.

@bp.route("/salas_mapa")
@login_required
@bloquear_perfil_sus
def salas_mapa():
    from app.utils import mapa_salas, mv_cirurgia_mapa
    erro = None
    try:
        salas = mv_cirurgia_mapa.salas()
    except Exception as e:
        salas, erro = [], f"Não foi possível ler as salas do MV: {e}"
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        ocultas = mapa_salas.ocultas(cur)
        conn.commit()
    finally:
        cur.close()
        conn.close()
    for s in salas:
        s["Visivel"] = int(s["COD"]) not in ocultas
    return render_template("configuracoes/salas_mapa.html", salas=salas, erro=erro,
                           visiveis=sum(1 for s in salas if s["Visivel"]))


@bp.route("/salas_mapa/alternar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def salas_mapa_alternar():
    from app.utils import mapa_salas
    d = request.get_json(silent=True) or {}
    try:
        cod = int(d.get("cod"))
    except (TypeError, ValueError):
        return jsonify(success=False, error="Sala inválida"), 400
    visivel = bool(d.get("visivel"))
    nome = str(d.get("nome") or "")
    usuario = session.get("UsuarioNome") or session.get("nome_usuario") or ""
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        mapa_salas.definir(cur, cod, visivel, nome, usuario)
        conn.commit()
        agora = cod not in mapa_salas.ocultas(cur)
    finally:
        cur.close()
        conn.close()
    try:
        from app.routes.auditoria import registrar_auditoria
        registrar_auditoria(usuario_id=session.get("usuario_id"), modulo="MapaCirurgico",
                            acao="CONFIG",
                            descricao=f'Sala {cod} ({nome}) {"voltou a aparecer" if agora else "escondida"} no mapa cirúrgico',
                            campos={"SalaCod": cod, "Visivel": int(agora)})
    except Exception as e:
        print(f"[SALAS_MAPA] Falha ao auditar: {e}")
    return jsonify(success=True, cod=cod, visivel=agora)


# ==============================================================
# 🔹 Nº da operadora — quais etapas exigem nº do pedido / da autorização
# ==============================================================
# Ver app/utils/operadora.py. Nada vem ligado: há solicitações antigas que só
# estão passando pelas etapas e não têm número.

@bp.route("/numeros_operadora", methods=["GET", "POST"])
@login_required
@bloquear_perfil_sus
def numeros_operadora():
    from app.utils import operadora
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        if request.method == "POST":
            d = request.get_json(silent=True) or {}
            antes = operadora.config(cur)
            usuario = session.get("UsuarioNome") or session.get("nome_usuario") or ""
            operadora.salvar_config(cur, d.get("pedido") or {}, d.get("autorizacao") or {}, usuario)
            conn.commit()
            depois = operadora.config(cur)
            try:
                from app.routes.auditoria import registrar_auditoria
                registrar_auditoria(usuario_id=session.get("usuario_id"), modulo="Configuracoes",
                                    acao="CONFIG",
                                    descricao="Nº da operadora por etapa alterado",
                                    campos={"Pedido": [antes["pedido"], depois["pedido"]],
                                            "Autorizacao": [antes["autorizacao"], depois["autorizacao"]]})
            except Exception as e:
                print(f"[NUMEROS_OPERADORA] auditoria: {e}")
            return jsonify(success=True, pedido=depois["pedido"], autorizacao=depois["autorizacao"])

        # Etapas do fluxo de cirurgia (e as dos dois fluxos), na ordem do ID.
        cur.execute("""SELECT StatusID, StatusNome FROM statusautorizacao
                        WHERE StatusCategoria IS NULL OR StatusCategoria = '' OR StatusCategoria = 'cirurgia'
                        ORDER BY StatusID""")
        etapas = cur.fetchall()
        cfg = operadora.config(cur)
    finally:
        cur.close()
        conn.close()
    return render_template("configuracoes/numeros_operadora.html", etapas=etapas,
                           cfg_pedido=cfg["pedido"], cfg_autorizacao=cfg["autorizacao"],
                           sugestao_pedido=operadora.SUGESTAO_PEDIDO,
                           sugestao_autorizacao=operadora.SUGESTAO_AUTORIZACAO)


# ==============================================================
# 🔹 Servidor de e-mail (SMTP) — app/utils/smtp.py
# ==============================================================
@bp.route("/email", methods=["GET", "POST"])
@login_required
@bloquear_perfil_sus
def email_smtp():
    from app.utils import smtp
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        if request.method == "POST":
            d = request.get_json(silent=True) or {}
            host = (d.get("host") or "").strip()
            try:
                porta = int(d.get("porta") or 587)
            except (TypeError, ValueError):
                return jsonify(success=False, error="Porta inválida."), 400
            if not host:
                return jsonify(success=False, error="Informe o servidor (host)."), 400
            if not ((d.get("remetente") or "").strip() or (d.get("usuario") or "").strip()):
                return jsonify(success=False, error="Informe o remetente ou o usuário."), 400
            # Senha: None = manter a gravada; o campo só vai quando foi digitado.
            senha = d.get("senha") if d.get("trocar_senha") else None
            usuario_sis = (session.get("user", {}) or {}).get("Nome") or session.get("nome") or ""
            smtp.salvar(cur, host, porta, d.get("usuario"), senha, d.get("remetente"),
                        bool(d.get("tls")), usuario_sis)
            conn.commit()
            try:
                from app.routes.auditoria import auditar_acao
                auditar_acao(modulo="Configurações", acao="SMTP",
                             descricao=f"Servidor de e-mail configurado por {usuario_sis or 'usuário'}"
                                       + (" (senha alterada)" if senha is not None else "") + ".",
                             campos={"Host": host, "Porta": porta, "Usuario": d.get("usuario") or "",
                                     "Remetente": d.get("remetente") or "", "TLS": bool(d.get("tls"))},
                             origem="SGC")
            except Exception as e:
                print(f"[CONFIG] auditoria smtp: {e}")
            return jsonify(success=True)
        atual = smtp.ler(cur) or {}
        conn.commit()
    finally:
        cur.close()
        conn.close()
    atual.pop("_senha", None)
    return render_template("configuracoes/email.html", smtp=atual,
                           usa_env=not atual.get("host") and bool(os.getenv("SGC_SMTP_HOST")))


# ==============================================================
# 🔹 Exclusão de guias e inclusão de itens excluídos
# ==============================================================
# Só quem tem o módulo ManutencaoGuias (nasce no Administrador). A regra e a
# "foto" de cada exclusão ficam em app/utils/exclusao_guias.py.

def _usuario_nome():
    u = session.get("user")
    if isinstance(u, dict) and (u.get("Nome") or u.get("Login")):
        return str(u.get("Nome") or u.get("Login"))
    return session.get("UsuarioNome") or "Administrador"


@bp.route("/guias")
@login_required
@perfil_required("ManutencaoGuias")
def guias_exclusao():
    from app.utils import exclusao_guias as eg
    busca = (request.args.get("guia") or "").strip().upper()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        eg.garantir(cur)
        conn.commit()
        achada = eg.guia(cur, busca) if busca else None
        pendentes = eg.exclusoes(cur, pendentes=True)
        incluidos = eg.exclusoes(cur, pendentes=False, limite=30)
    finally:
        cur.close()
        conn.close()
    return render_template("configuracoes/guias_exclusao.html", busca=busca, guia=achada,
                           pendentes=pendentes, incluidos=incluidos)


def _guias_acao(funcao, *args, solicitacao_id=None, acao=None):
    """Roda uma operação de exclusao_guias numa transação e volta para a tela."""
    from flask import flash, redirect
    from app.routes.auditoria import auditar_acao
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        ok, msg = funcao(cur, *args)
        if ok:
            conn.commit()
        else:
            conn.rollback()
    except Exception as e:
        conn.rollback()
        traceback.print_exc()
        ok, msg = False, f"Falha: {str(e).splitlines()[0]}"
    finally:
        cur.close()
        conn.close()
    flash(msg, "success" if ok else "error")
    if ok and solicitacao_id:
        try:
            auditar_acao(modulo="Solicitacao", acao=acao, descricao=msg,
                         solicitacao_id=solicitacao_id)
        except Exception:
            pass
    volta = request.form.get("voltar_guia") or ""
    return redirect(url_for_guias(volta))


def url_for_guias(guia=""):
    from flask import url_for
    return url_for("configuracoes.guias_exclusao", guia=guia) if guia else \
        url_for("configuracoes.guias_exclusao")


@bp.route("/guias/excluir-item", methods=["POST"])
@login_required
@perfil_required("ManutencaoGuias")
def guias_excluir_item():
    from app.utils import exclusao_guias as eg
    sid = (request.form.get("solicitacao_id") or "").strip()
    pid = (request.form.get("proced_id") or "").strip()
    motivo = (request.form.get("motivo") or "").strip()
    if not motivo:
        from flask import flash, redirect
        flash("Informe o motivo da exclusão.", "error")
        return redirect(url_for_guias(sid))
    return _guias_acao(eg.excluir_item, sid, pid, motivo, _usuario_nome(),
                       solicitacao_id=sid, acao="EXCLUIR_ITEM")


@bp.route("/guias/excluir-guia", methods=["POST"])
@login_required
@perfil_required("ManutencaoGuias")
def guias_excluir_guia():
    from app.utils import exclusao_guias as eg
    sid = (request.form.get("solicitacao_id") or "").strip()
    motivo = (request.form.get("motivo") or "").strip()
    if not motivo:
        from flask import flash, redirect
        flash("Informe o motivo da exclusão.", "error")
        return redirect(url_for_guias(sid))
    return _guias_acao(eg.excluir_guia, sid, motivo, _usuario_nome(),
                       solicitacao_id=sid, acao="EXCLUIR_GUIA")


@bp.route("/guias/incluir/<int:exclusao_id>", methods=["POST"])
@login_required
@perfil_required("ManutencaoGuias")
def guias_incluir(exclusao_id):
    from app.utils import exclusao_guias as eg
    sid = (request.form.get("solicitacao_id") or "").strip()
    return _guias_acao(eg.incluir, exclusao_id, _usuario_nome(),
                       solicitacao_id=sid or None, acao="INCLUIR_EXCLUIDO")


# ==============================================================
# 🔹 Unificação de guias lançadas em duplicidade
# ==============================================================
# Mesmo módulo da exclusão (ManutencaoGuias). A regra mora em
# app/utils/unificar_guias.py; aqui só a tela e a transação.

@bp.route("/guias/unificar")
@login_required
@perfil_required("ManutencaoGuias")
def guias_unificar():
    from app.routes.historico import STATUS_FINAIS
    from app.utils import unificar_guias as ug
    a = (request.args.get("a") or "").strip().upper()
    b = (request.args.get("b") or "").strip().upper()
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        ug.garantir(cur)
        conn.commit()
        principal = secundaria = None
        erro = None
        plano = []
        etapa_sugerida = None
        if a and b:
            ga, gb = ug.resumo(cur, a), ug.resumo(cur, b)
            if not ga or not gb:
                erro = f"Guia {a if not ga else b} não encontrada."
            elif a == b:
                erro = "Informe duas guias diferentes."
            else:
                # Papéis: o que veio na URL vale quando pedido ("trocar");
                # senão, a sugestão (a do MV fica como principal).
                if request.args.get("fixo"):
                    principal, secundaria = ga, gb
                else:
                    principal, secundaria = ug.sugerir_papeis(ga, gb)
                plano = ug.plano_itens(principal, secundaria)
                etapa_sugerida = ug.sugerir_etapa(principal, secundaria)
        candidatos = ug.candidatos(cur, STATUS_FINAIS)
        recentes = ug.recentes(cur)
    finally:
        cur.close()
        conn.close()
    return render_template("configuracoes/guias_unificar.html", a=a, b=b, erro=erro,
                           principal=principal, secundaria=secundaria, plano=plano,
                           etapa_sugerida=etapa_sugerida, candidatos=candidatos,
                           recentes=recentes)


@bp.route("/guias/unificar", methods=["POST"])
@login_required
@perfil_required("ManutencaoGuias")
def guias_unificar_post():
    from flask import flash, redirect, url_for
    from app.utils import unificar_guias as ug
    principal = (request.form.get("principal") or "").strip().upper()
    secundaria = (request.form.get("secundaria") or "").strip().upper()
    etapa_de = (request.form.get("etapa_de") or "").strip().upper()
    mesmo_paciente = request.form.get("confirma_paciente") == "1"
    copiados = []
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        usuario_id, _ = identificar_usuario(cur)
        ug.garantir(cur)
        conn.commit()
        gp, gs = ug.resumo(cur, principal), ug.resumo(cur, secundaria)
        acoes = ug.ler_acoes(request.form.get, gs, gp) if gp and gs else {}
        ok, msg = ug.unificar(cur, principal, secundaria, etapa_de, acoes, _usuario_nome(),
                              usuario_id=usuario_id, permitir_paciente_diferente=mesmo_paciente,
                              copiados=copiados)
        if ok:
            conn.commit()
        else:
            conn.rollback()
    except Exception as e:
        conn.rollback()
        traceback.print_exc()
        ok, msg = False, f"Falha ao unificar: {str(e).splitlines()[0]}"
    finally:
        cur.close()
        conn.close()
    if not ok:
        # Transação desfeita: as cópias de anexo feitas no caminho não valem.
        for caminho in copiados:
            try:
                os.remove(caminho)
            except OSError:
                pass
        for pasta in {os.path.dirname(c) for c in copiados}:
            try:
                os.rmdir(pasta)     # só sai se ficou vazia
            except OSError:
                pass
    flash(msg, "success" if ok else "error")
    if ok:
        return redirect(url_for("configuracoes.guias_unificar"))
    return redirect(url_for("configuracoes.guias_unificar", a=principal, b=secundaria, fixo=1))


# ==============================================================
# 🔹 Recepcionistas — usuário do SGA ↔ usuário do MV
# ==============================================================
# Só recepcionista cadastrado grava pela tela Centro cirúrgico do dia, e o MV
# registra a matrícula dele como autor (app/utils/recepcionistas.py).
@bp.route("/recepcionistas", methods=["GET", "POST"])
@login_required
@perfil_required("Configuracoes")
def recepcionistas_pagina():
    from flask import flash, redirect
    from app.routes.auditoria import auditar_acao
    from app.utils import recepcionistas as rc
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True)
    try:
        if request.method == "POST":
            autor = (session.get("UsuarioNome") or (session.get("user") or {}).get("Nome") or "Usuário")
            uid = request.form.get("UsuarioID")
            erro = rc.salvar(cur, uid, request.form.get("UsuarioMV"),
                             request.form.get("Ativo") == "1", autor)
            if erro:
                conn.rollback()
                flash(erro, "error")
            else:
                conn.commit()
                flash("Recepcionista salvo.")
                try:
                    auditar_acao(modulo="Configuracoes", acao="RECEPCIONISTA",
                                 descricao=f"Recepcionista (usuário {uid}) vinculado ao usuário do MV "
                                           f"{(request.form.get('UsuarioMV') or '').strip().upper()} por {autor}.",
                                 origem="SGC")
                except Exception as e:
                    print(f"[CONFIGURACOES] auditoria recepcionista: {e}")
            return redirect("/configuracoes/recepcionistas")
        lista = rc.listar(cur)
        cur.execute("SELECT UsuarioID, Nome, Login, UsuarioMV FROM usuarios WHERE Ativo = 1 ORDER BY Nome")
        usuarios = cur.fetchall()
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return render_template("configuracoes/recepcionistas.html", lista=lista, usuarios=usuarios)


# ==============================================================
# 🔹 Integrações: credenciais dos portais e chaves das automações
# ==============================================================
# Usuário e senha de cada portal de convênio (cifrada, nunca volta para a tela) e os botões de liga/desliga
# de cada automação. Só o Administrador (perfil 1): quem troca a senha troca o acesso do hospital ao portal.
def _so_admin():
    return session.get("perfil_id") == 1


def _quem():
    return (session.get("UsuarioNome") or (session.get("user") or {}).get("Nome") or session.get("nome") or "Usuário")


@bp.route("/integracoes")
@login_required
@bloquear_perfil_sus
def integracoes():
    if not _so_admin():
        return "Só o administrador configura as integrações.", 403
    from app.utils import credenciais
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        itens = credenciais.listar(cur)
        cur.execute("""SELECT ConvenioCod, ConvenioNome FROM convenios WHERE Ativo = 1 ORDER BY ConvenioNome""")
        convenios = [c for c in cur.fetchall() if int(c["ConvenioCod"]) not in {i["convenio"] for i in itens}]
        novo = next((c for c in convenios if str(c["ConvenioCod"]) == (request.args.get("novo") or "")), None)
        if novo:  # cartão em branco para cadastrar o acesso de um convênio sem automação
            convenios.remove(novo)
            itens.insert(0, {"convenio": int(novo["ConvenioCod"]), "nome": novo["ConvenioNome"], "portal": "", "url": "",
                             "login": "", "tem_senha": False, "observacao": "", "origem": "", "automacao": False,
                             "atualizado_em": None, "atualizado_por": "", "opcoes": []})
        conn.commit()
    finally:
        cur.close()
        conn.close()
    from app.utils import orcamento_credito
    from app.utils import medsenior_portal
    return render_template("configuracoes/integracoes.html", itens=itens, convenios=convenios,
                           aprovacao_desconto=orcamento_credito.estado_aprovacao_desconto(),
                           medsenior_sessao_em=medsenior_portal.sessao_guardada_em())


@bp.route("/integracoes/aprovacao_desconto", methods=["POST"])
@login_required
@bloquear_perfil_sus
def integracoes_aprovacao_desconto():
    """Liga/desliga o fluxo de aprovação de desconto do orçamento (só o Administrador)."""
    if not _so_admin():
        return jsonify(ok=False, erro="Só o administrador."), 403
    from app.utils import orcamento_credito
    d = request.get_json(silent=True) or {}
    erro = orcamento_credito.definir_aprovacao_desconto(bool(d.get("ligada")), usuario=_quem(),
                                                        usuario_id=getattr(current_user, "UsuarioID", None))
    if erro:
        return jsonify(ok=False, erro=erro), 400
    return jsonify(ok=True)


@bp.route("/integracoes/credencial", methods=["POST"])
@login_required
@bloquear_perfil_sus
def integracoes_credencial():
    if not _so_admin():
        return jsonify(ok=False, erro="Só o administrador."), 403
    from app.utils import credenciais
    from app.routes.auditoria import auditar_acao
    d = request.get_json(silent=True) or {}
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        erro = credenciais.salvar(cur, d.get("convenio"), d.get("login"), d.get("senha") or "", _quem(),
                                  d.get("portal"), d.get("url"), d.get("observacao"))
        if erro:
            return jsonify(ok=False, erro=erro), 400
        conn.commit()
    finally:
        cur.close()
        conn.close()
    try:  # a senha nunca entra na auditoria
        auditar_acao(modulo="Integracoes", acao="CREDENCIAL",
                     descricao=f"Credencial do convênio {d.get('convenio')}: usuário {str(d.get('login') or '').strip()}"
                               f"{', senha trocada' if d.get('senha') else ''} por {_quem()}")
    except Exception as e:
        print(f"[INTEGRACOES] auditoria: {e}")
    return jsonify(ok=True)


@bp.route("/integracoes/remover", methods=["POST"])
@login_required
@bloquear_perfil_sus
def integracoes_remover():
    if not _so_admin():
        return jsonify(ok=False, erro="Só o administrador."), 403
    from app.utils import credenciais
    from app.routes.auditoria import auditar_acao
    d = request.get_json(silent=True) or {}
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        credenciais.remover(cur, d.get("convenio"))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    try:
        auditar_acao(modulo="Integracoes", acao="CREDENCIAL_REMOVIDA",
                     descricao=f"Credencial do convênio {d.get('convenio')} apagada da tela por {_quem()}")
    except Exception as e:
        print(f"[INTEGRACOES] auditoria: {e}")
    return jsonify(ok=True)


@bp.route("/integracoes/opcao", methods=["POST"])
@login_required
@bloquear_perfil_sus
def integracoes_opcao():
    if not _so_admin():
        return jsonify(ok=False, erro="Só o administrador."), 403
    from app.utils import credenciais
    from app.routes.auditoria import auditar_acao
    d = request.get_json(silent=True) or {}
    ligada = bool(d.get("ligada"))
    conn = get_mysql_connection()
    cur = conn.cursor(dictionary=True, buffered=True)
    try:
        erro = credenciais.salvar_opcao(cur, d.get("nome"), ligada, _quem())
        if erro:
            return jsonify(ok=False, erro=erro), 400
        conn.commit()
    finally:
        cur.close()
        conn.close()
    try:
        auditar_acao(modulo="Integracoes", acao="LIGAR" if ligada else "DESLIGAR",
                     descricao=f"{d.get('nome')} {'ligada' if ligada else 'desligada'} por {_quem()}")
    except Exception as e:
        print(f"[INTEGRACOES] auditoria: {e}")
    return jsonify(ok=True)


@bp.route("/integracoes/testar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def integracoes_testar():
    if not _so_admin():
        return jsonify(ok=False, erro="Só o administrador."), 403
    from app.utils import credenciais
    d = request.get_json(silent=True) or {}
    try:
        ok, msg = credenciais.testar(d.get("convenio"))
    except Exception as e:
        ok, msg = False, str(e).splitlines()[0][:250]
    return jsonify(ok=ok, mensagem=msg)


# ---------------------------------------------------------------- MedSênior: login assistido (reCAPTCHA)
MS_MODULOS = ("Autorizacao", "AutorizacaoOrientador")
MS_PERFIS_FORA = (7, 11, 12)  # médico, anestesista, secretária de médico: só consultam


@bp.app_template_global("pode_atualizar_medsenior")
def _pode_medsenior():
    """Administrador e a equipe de autorização (perfil com Autorização ou Autorização Orientador)."""
    try:
        perfil = int(session.get("perfil_id") or 0)
    except (TypeError, ValueError):
        return False
    if perfil == 1:
        return True
    if not perfil or perfil in MS_PERFIS_FORA or session.get("tipo_usuario") == "medico":
        return False
    try:
        from app.utils.sus import usuario_tem_perfil_sus
        if usuario_tem_perfil_sus():
            return False
    except Exception:
        pass
    conn = get_mysql_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM perfil_modulo WHERE PerfilID = %s AND Modulo IN (%s, %s) LIMIT 1",
                    (perfil, *MS_MODULOS))
        return cur.fetchone() is not None
    finally:
        cur.close()
        conn.close()


@bp.route("/integracoes/medsenior/iniciar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def integracoes_medsenior_iniciar():
    """Abre o portal da MedSênior para a pessoa marcar o captcha; logado, o SGI lê as guias."""
    if not _pode_medsenior():
        return jsonify(ok=False, erro="Só o administrador e a equipe de autorização."), 403
    from app.utils import medsenior_auto, medsenior_portal
    from app.routes.auditoria import auditar_acao
    ok, msg = medsenior_portal.assistida_iniciar(_quem(), medsenior_auto.rodar_com_portal)
    if not ok:
        return jsonify(ok=False, erro=msg), 409
    try:
        auditar_acao(modulo="Integracoes", acao="MEDSENIOR_LOGIN_ASSISTIDO",
                     descricao=f"Atualizar MedSênior: login assistido aberto por {_quem()}")
    except Exception as e:
        print(f"[INTEGRACOES] auditoria: {e}")
    return jsonify(ok=True)


@bp.route("/integracoes/medsenior/estado")
@login_required
@bloquear_perfil_sus
def integracoes_medsenior_estado():
    if not _pode_medsenior():
        return jsonify(ok=False, erro="Só o administrador e a equipe de autorização."), 403
    from app.utils import medsenior_portal
    d = medsenior_portal.assistida_estado()
    d["ok"] = True
    return jsonify(d)


@bp.route("/integracoes/medsenior/clicar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def integracoes_medsenior_clicar():
    if not _pode_medsenior():
        return jsonify(ok=False, erro="Só o administrador e a equipe de autorização."), 403
    from app.utils import medsenior_portal
    d = request.get_json(silent=True) or {}
    return jsonify(ok=medsenior_portal.assistida_clicar(d.get("x"), d.get("y")))


@bp.route("/integracoes/medsenior/cancelar", methods=["POST"])
@login_required
@bloquear_perfil_sus
def integracoes_medsenior_cancelar():
    if not _pode_medsenior():
        return jsonify(ok=False, erro="Só o administrador e a equipe de autorização."), 403
    from app.utils import medsenior_portal
    return jsonify(ok=medsenior_portal.assistida_cancelar())
