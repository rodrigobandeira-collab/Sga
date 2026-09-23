"""
Entry point da aplicação Flask
"""
import os
from app import create_app
from app.config import config

# Determina o ambiente (development, production, testing)
env = os.environ.get('FLASK_ENV', 'development')
config_class = config.get(env, config['default'])

# Cria a aplicação
app = create_app(config_class)

if __name__ == '__main__':
    # Para desenvolvimento local
    app.run(
        host='0.0.0.0',
        port=5050,
        debug=config_class.DEBUG
    )
