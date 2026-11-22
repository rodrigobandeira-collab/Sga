#!/usr/bin/env bash
# Publica o SGA na RAIZ de https://agendamento.maxdayhospital.com/
# (o antigo /sga continua funcionando: o vhost redireciona 301 para a raiz)
#
#   sudo bash deploy/publicar-sga.sh
#
# Faz três coisas, nesta ordem, e para no primeiro erro:
#   1. guarda uma cópia datada do vhost atual;
#   2. instala o vhost com o SGA na raiz e valida com `nginx -t`;
#   3. recarrega o Nginx e reinicia o serviço do SGA.
#
# Se o `nginx -t` reprovar, o arquivo antigo é restaurado e nada é recarregado.
set -euo pipefail

VHOST=/etc/nginx/sites-available/agendamento.maxdayhospital.com
NOVO="$(dirname "$0")/agendamento.maxdayhospital.com"
BACKUP="${VHOST}.bak-$(date +%Y%m%d-%H%M%S)"

[[ $EUID -eq 0 ]] || { echo "Rode com sudo."; exit 1; }
[[ -f $NOVO ]] || { echo "Arquivo não encontrado: $NOVO"; exit 1; }

echo "1/3 cópia de segurança -> $BACKUP"
cp -a "$VHOST" "$BACKUP"

echo "2/3 instalando e validando"
cp "$NOVO" "$VHOST"
if ! nginx -t; then
    echo "nginx -t reprovou; restaurando o arquivo anterior."
    cp -a "$BACKUP" "$VHOST"
    exit 1
fi

echo "3/3 recarregando"
systemctl reload nginx
systemctl restart sgc.service

echo
echo "Pronto. Confira:  https://agendamento.maxdayhospital.com/"
echo "Link antigo:      https://agendamento.maxdayhospital.com/sga/  (301 -> raiz)"
echo "Para desfazer:    sudo cp -a $BACKUP $VHOST && sudo systemctl reload nginx"
