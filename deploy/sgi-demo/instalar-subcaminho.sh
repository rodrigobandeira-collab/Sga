#!/bin/bash
# Publica a SGI Demo em https://agendamento.maxdayhospital.com/demo (rodar com sudo).
# Insere o bloco de demo-subcaminho.nginx antes do "location /" do bloco HTTPS do site,
# com cópia de segurança; se o nginx -t falhar, volta a cópia e não recarrega.
set -euo pipefail
SITE=/etc/nginx/sites-available/agendamento.maxdayhospital.com
AQUI=$(cd "$(dirname "$0")" && pwd)
if grep -q "SGI Demo em /demo" "$SITE"; then echo "Já instalado."; exit 0; fi
BAK="$SITE.bak-$(date +%Y%m%d%H%M%S)"
cp -p "$SITE" "$BAK"
python3 - "$SITE" "$AQUI/demo-subcaminho.nginx" <<'PY'
import re, sys
site, bloco = sys.argv[1], open(sys.argv[2]).read()
s = open(site).read()
# o "location / {" que faz proxy para a 5051 (bloco do SGI, servidor 443)
m = re.search(r'\n([ \t]*)location / \{\s*\n\s*proxy_pass http://127\.0\.0\.1:5051;', s)
if not m:
    sys.exit("não achei o 'location /' do SGI (5051) no site")
s = s[:m.start()] + "\n" + bloco.rstrip() + "\n" + s[m.start():]
open(site, "w").write(s)
PY
if nginx -t; then
    systemctl reload nginx
    echo "Instalado (cópia: $BAK)."
    curl -s -o /dev/null -w "https://agendamento.maxdayhospital.com/demo/login -> %{http_code}\n" https://agendamento.maxdayhospital.com/demo/login
else
    cp -p "$BAK" "$SITE"; echo "nginx -t falhou: configuração restaurada, nada mudou."; exit 1
fi
