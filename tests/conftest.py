import os
import sys

# Raiz do projeto no sys.path: os testes importam `app` e `scripts`.
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)
