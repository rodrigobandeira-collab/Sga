#!/usr/bin/env bash
# Instala os serviços do SGC neste servidor. Precisa de sudo.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

for unit in sgc.service sgc-sync-mv.service sgc-sync-exames.service \
            sgc-catalogo-exames.service sgc-catalogo-exames.timer \
            sgc-demanda-exames.service sgc-demanda-exames.timer; do
  sudo cp "$ROOT/deploy/$unit" "/etc/systemd/system/$unit"
done

sudo systemctl daemon-reload
sudo systemctl enable --now sgc.service sgc-sync-mv.service sgc-sync-exames.service
sudo systemctl enable --now sgc-catalogo-exames.timer sgc-demanda-exames.timer

# `enable --now` só INICIA o que está parado; se o sgc já estiver rodando, ele
# segue com o código antigo em memória. Rotas em .py só passam a existir depois
# do restart, e templates são relidos do disco a cada requisição — a metade que
# recarrega sozinha chamando a metade que não recarregou é a origem das telas
# que "abrem e não fazem nada".
sudo systemctl restart sgc.service

sudo systemctl --no-pager status sgc.service sgc-sync-mv.service sgc-sync-exames.service
