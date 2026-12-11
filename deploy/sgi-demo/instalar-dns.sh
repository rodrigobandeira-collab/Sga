#!/bin/bash
# Publica a SGI Demo em https://demo.maxdayhospital.com (rodar com sudo, no servidor).
# Antes: criar no DNS (GoDaddy) o registro A  demo -> 187.1.171.122  (mesmo IP do agendamento).
set -euo pipefail
DOM=${1:-demo.maxdayhospital.com}
AQUI=$(cd "$(dirname "$0")" && pwd)
if ! getent hosts "$DOM" >/dev/null; then
    echo "O DNS de $DOM ainda não resolve. Crie o registro A e espere propagar."; exit 1
fi
sed "s/demo.maxdayhospital.com/$DOM/g" "$AQUI/demo.maxdayhospital.com.nginx" > "/etc/nginx/sites-available/$DOM"
ln -sf "/etc/nginx/sites-available/$DOM" "/etc/nginx/sites-enabled/$DOM"
nginx -t
systemctl reload nginx
certbot --nginx -d "$DOM" --redirect --non-interactive --agree-tos --keep-until-expiring
nginx -t && systemctl reload nginx
curl -s -o /dev/null -w "https://$DOM/login -> %{http_code}\n" "https://$DOM/login"
