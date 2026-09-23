"""
Arquivo de compatibilidade - usa a nova estrutura profissional
Para executar: python run.py ou waitress-serve --threads=16 --port=5050 run:app
"""
import logging
from app import create_app
from app.config import Config

# Suprimir logs do Flask
log = logging.getLogger("werkzeug")
log.setLevel(logging.ERROR)

# Cria a aplicação usando factory pattern
app = create_app(Config)

# Para compatibilidade com código antigo que importa app diretamente
if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5050, debug=True)
