"""
Extensões Flask (LoginManager, etc)
"""
from flask_login import LoginManager
from app.utils.database import get_mysql_connection


# ======================================================
# 🔹 Configuração do Flask-Login
# ======================================================
login_manager = LoginManager()
login_manager.login_view = 'auth.login'
login_manager.login_message = None  # a tela de login não mostra avisos: eles se acumulavam e apareciam depois de entrar
login_manager.login_message_category = "info"


# Classe básica para o Flask-Login entender o usuário logado
class UsuarioLogin:
    """Classe de usuário para Flask-Login"""
    
    def __init__(self, id, nome, email):
        self.id = id
        self.nome = nome
        self.email = email
        self.is_authenticated = True
        self.is_active = True
        self.is_anonymous = False
    
    def get_id(self):
        return str(self.id)


# Função que o Flask-Login usa para recarregar o usuário via sessão
@login_manager.user_loader
def load_user(user_id):
    """Recarrega o usuário ativo a partir do banco MySQL"""
    conn = None
    cur = None
    try:
        conn = get_mysql_connection()
        cur = conn.cursor(dictionary=True, buffered=True)
        cur.execute(
            "SELECT UsuarioID, Nome, Email FROM usuarios WHERE UsuarioID = %s LIMIT 1",
            (user_id,)
        )
        u = cur.fetchone()
        if u:
            return UsuarioLogin(u["UsuarioID"], u["Nome"], u["Email"])
        return None
    except Exception as e:
        print(f"[AVISO] Erro ao carregar usuário {user_id}: {e}")
        return None
    finally:
        if cur:
            try:
                cur.close()
            except:
                pass
        if conn:
            try:
                conn.close()
            except:
                pass
