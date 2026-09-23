"""
Configurações da aplicação Flask
"""
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

# Carrega o .env da raiz do projeto para que a app rode igual pelo systemd ou pelo terminal.
RAIZ = Path(__file__).resolve().parents[1]
load_dotenv(RAIZ / ".env")


def _chave_secreta():
    """Chave de sessão estável entre reinícios.

    Antes era `os.environ.get('SECRET_KEY') or os.urandom(24)`, e o .env não
    define SECRET_KEY — ou seja, cada `systemctl restart` gerava uma chave nova
    e DERRUBAVA A SESSÃO DE TODOS os usuários. Quem estava com uma tela aberta
    voltava para o login ao clicar em qualquer coisa, e as chamadas em segundo
    plano (o fetch de um modal, por exemplo) recebiam a página de login no
    lugar do conteúdo — sem erro nenhum no servidor.

    A chave fica em instance/secret_key, fora do git: o .env é versionado, e
    guardar segredo lá o exporia no próximo commit. SECRET_KEY no ambiente,
    quando existir, continua tendo prioridade.
    """
    do_ambiente = os.environ.get("SECRET_KEY")
    if do_ambiente:
        return do_ambiente

    arquivo = RAIZ / "instance" / "secret_key"
    try:
        if arquivo.exists():
            chave = arquivo.read_text().strip()
            if chave:
                return chave
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        chave = os.urandom(32).hex()
        arquivo.write_text(chave)
        arquivo.chmod(0o600)
        return chave
    except OSError as e:
        # Sem permissão de escrita: volta ao comportamento antigo, mas avisa —
        # é isso que faz todo mundo ser deslogado a cada reinício.
        print(f"[AVISO] Não foi possível persistir a SECRET_KEY ({e}). "
              f"As sessões serão invalidadas a cada reinício do serviço.")
        return os.urandom(24)


class Config:
    """Configuração base da aplicação"""
    
    # Segurança
    SECRET_KEY = _chave_secreta()
    SESSION_TYPE = "filesystem"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=1)
    
    # Templates e Static
    TEMPLATES_AUTO_RELOAD = True
    SEND_FILE_MAX_AGE_DEFAULT = 0
    
    # Database MySQL/MariaDB — credenciais vêm do .env, nunca do código.
    MYSQL_HOST = os.environ.get('MYSQL_HOST', '127.0.0.1')
    MYSQL_PORT = int(os.environ.get('MYSQL_PORT', '3306'))
    MYSQL_USER = os.environ.get('MYSQL_USER', '')
    MYSQL_PASSWORD = os.environ.get('MYSQL_PASSWORD', '')
    MYSQL_DATABASE = os.environ.get('MYSQL_DATABASE') or os.environ.get('MYSQL_DB') or "gestaocirurgias"
    MYSQL_CONNECTION_TIMEOUT = 10

    # Rodapé da tela de login. Ficam em variável de ambiente porque são dados da
    # operação, não do código — e para não haver número de versão inventado
    # dentro do template. Vazio some da tela.
    SGC_VERSAO = os.environ.get('SGC_VERSAO', '')
    SGC_SUPORTE = os.environ.get('SGC_SUPORTE', '')

    # (O banco SQL Server do NAJA foi removido — o sistema opera sobre o MV.)

    # Debug
    DEBUG = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'
    TESTING = False


class DevelopmentConfig(Config):
    """Configuração para desenvolvimento"""
    DEBUG = True


class ProductionConfig(Config):
    """Configuração para produção"""
    DEBUG = False
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True


class TestingConfig(Config):
    """Configuração para testes"""
    TESTING = True
    DEBUG = True


# Mapeamento de configurações
config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'testing': TestingConfig,
    'default': DevelopmentConfig
}
