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

# Régua de escalonamento: verificador em segundo plano, só no serviço (quem
# importa create_app em script/teste não dispara avisos). Ver app/utils/regua.py.
from app.utils import regua as _regua
_regua.iniciar_verificador()

# Saúde Recife: pede a autorização no portal e acompanha a resposta (só com SR_PORTAL_AUTOMACAO=1).
from app.utils import sauderecife_auto as _sr
_sr.iniciar()

if __name__ == '__main__':
    # Para desenvolvimento local
    app.run(
        host='0.0.0.0',
        port=5050,
        debug=config_class.DEBUG
    )
