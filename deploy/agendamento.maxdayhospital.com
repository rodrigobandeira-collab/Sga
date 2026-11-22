# Publicação da API de integração atrás do Nginx, em um único host:
#
#   https://<HOST>/         -> SGA         (127.0.0.1:5051, Flask/waitress)
#   https://<HOST>/api      -> produção    (127.0.0.1:8100, MV PRD4692)
#   https://<HOST>/api-hml  -> homologação (127.0.0.1:8101, MV TST14692)
#
# Instalação:
#   sudo cp deploy/nginx-agendamento.conf /etc/nginx/sites-available/agendamento.maxdayhospital.com
#   sudo ln -s /etc/nginx/sites-available/agendamento.maxdayhospital.com /etc/nginx/sites-enabled/
#   sudo nginx -t && sudo systemctl reload nginx
#   sudo certbot --nginx -d agendamento.maxdayhospital.com
#
# O certbot acrescenta as diretivas de TLS e o redirecionamento 80->443, como já fez nos
# vhosts de medicos. e rh. — por isso este arquivo declara só a porta 80.
#
# Pré-requisito: o nome precisa resolver para o IP público que chega neste servidor.

server {
    server_name agendamento.maxdayhospital.com;

    # Os payloads do contrato são pequenos; o teto evita corpo grande chegar ao gunicorn.
    client_max_body_size 1m;

    # Cabeçalhos de segurança. always: valem também nas respostas de erro (401, 403, 429).
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;
    add_header Referrer-Policy "no-referrer" always;

    # ------------------------------------------------------------------ PRODUÇÃO
    # A barra final do proxy_pass é o que remove o prefixo: /api/v1/maxday/x chega na
    # aplicação como /v1/maxday/x. O prefixo volta nas URLs do /docs via API_ROOT_PATH.
    location = /api {
        return 301 /api/;
    }

    location = /api/oauth/token {
        # `location =` tem precedência sobre o prefixo /api/, então a allowlist precisa
        # ser repetida aqui — senão a emissão de token fica aberta enquanto o resto é
        # restrito, que é o pior dos dois mundos.
        include /etc/nginx/snippets/maxday-allowlist-producao.conf;
        limit_req zone=maxday_token burst=10 nodelay;
        limit_req_status 429;
        proxy_pass http://127.0.0.1:8100/oauth/token;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location /api/ {
        limit_req zone=maxday_api burst=400 nodelay;
        proxy_pass http://127.0.0.1:8100/;
        proxy_http_version 1.1;

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Prefix /api;

        proxy_read_timeout 180s;
        proxy_send_timeout 180s;

        # Restrição por IP de origem. O arquivo nasce vazio (nada muda); quando a Ktech
        # informar as faixas, ele passa a conter os `allow` e o `deny all`, e só então o
        # acesso fica restrito. Use deploy/aplicar_allowlist.sh, que valida antes de
        # recarregar — um CIDR errado aqui tira a produção do ar.
        include /etc/nginx/snippets/maxday-allowlist-producao.conf;
    }

    # --------------------------------------------------------------- HOMOLOGAÇÃO
    location = /api-hml {
        return 301 /api-hml/;
    }

    location = /api-hml/oauth/token {
        include /etc/nginx/snippets/maxday-allowlist-homologacao.conf;
        limit_req zone=maxday_token burst=10 nodelay;
        limit_req_status 429;
        proxy_pass http://127.0.0.1:8101/oauth/token;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location /api-hml/ {
        include /etc/nginx/snippets/maxday-allowlist-homologacao.conf;
        limit_req zone=maxday_api burst=400 nodelay;
        proxy_pass http://127.0.0.1:8101/;
        proxy_http_version 1.1;

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Prefix /api-hml;

        proxy_read_timeout 180s;
        proxy_send_timeout 180s;
    }

    # ------------------------------------------------------------------ SGA
    # Sistema de Gestão de Agendamentos (Flask/waitress em 127.0.0.1:5051),
    # servido na RAIZ do host: https://agendamento.maxdayhospital.com/
    #
    # Antes ficava em /sga, com X-Forwarded-Prefix e o ProxyFix montando o
    # SCRIPT_NAME. Na raiz nada disso é preciso: o caminho que o navegador pede
    # é o mesmo que o Flask recebe, url_for sai sem prefixo e o raiz.js entra
    # como função identidade (ver app/__init__.py:_injetar_raiz).
    #
    # /api e /api-hml continuam funcionando: no Nginx o prefixo mais específico
    # ganha do "location /", então a integração não é afetada.

    # Favoritos e links antigos em /sga seguem abrindo — 301 para o mesmo
    # caminho na raiz, preservando a query string.
    location = /sga {
        return 301 /$is_args$args;
    }

    location /sga/ {
        rewrite ^/sga/(.*)$ /$1 permanent;
    }

    # Estático antes do location geral: prefixo mais específico ganha. A URL já
    # carrega ?v=<data do arquivo>, então cache longo nunca serve versão velha.
    location /static/ {
        proxy_pass http://127.0.0.1:5051/static/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        expires 30d;
        add_header Cache-Control "public, immutable";
    }

    location / {
        proxy_pass http://127.0.0.1:5051;
        proxy_http_version 1.1;

        proxy_set_header Host               $host;
        proxy_set_header X-Real-IP          $remote_addr;
        proxy_set_header X-Forwarded-For    $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto  $scheme;

        # Anexos e laudos sobem por aqui; o teto de 1m do host é pequeno demais.
        client_max_body_size 32m;

        # Relatórios e o mapa do mês passam de 60s no primeiro acesso.
        proxy_read_timeout 180s;
        proxy_send_timeout 180s;

        # O X-Frame-Options DENY do host quebraria os modais que exibem anexos
        # em iframe; aqui vale SAMEORIGIN. Repetir os outros cabeçalhos é
        # necessário porque add_header num nível substitui o de cima inteiro.
        add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header X-Frame-Options "SAMEORIGIN" always;
        add_header Referrer-Policy "no-referrer" always;
    }

    listen [::]:443 ssl; # managed by Certbot
    listen 443 ssl; # managed by Certbot
    ssl_certificate /etc/letsencrypt/live/agendamento.maxdayhospital.com/fullchain.pem; # managed by Certbot
    ssl_certificate_key /etc/letsencrypt/live/agendamento.maxdayhospital.com/privkey.pem; # managed by Certbot
    include /etc/letsencrypt/options-ssl-nginx.conf; # managed by Certbot
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem; # managed by Certbot


}


server {
    if ($host = agendamento.maxdayhospital.com) {
        return 301 https://$host$request_uri;
    } # managed by Certbot


    listen 80;
    listen [::]:80;
    server_name agendamento.maxdayhospital.com;
    return 404; # managed by Certbot


}