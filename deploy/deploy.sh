#!/usr/bin/env bash
# Publica o commit atual: compila a tela aqui, manda código + tela ao CT 119 e reconstrói os containers.
# Uso (da raiz do repo): bash deploy/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."
# destino fora do git (repo público): deploy/deploy.local define HOST (ssh do Proxmox), CT (id do LXC) e DEST (pasta no CT)
[ -f deploy/deploy.local ] && . deploy/deploy.local
: "${HOST:?defina HOST em deploy/deploy.local}" "${CT:?defina CT em deploy/deploy.local}" "${DEST:?defina DEST em deploy/deploy.local}"

(cd frontend && flutter build web --release --no-web-resources-cdn)
git archive HEAD | ssh "$HOST" "pct exec $CT -- tar -x -C $DEST"
# a tela vai inteira e substitui a anterior (sem sobra de arquivos de versões velhas)
ssh "$HOST" "pct exec $CT -- bash -c 'rm -rf $DEST/frontend/build/web && mkdir -p $DEST/frontend/build/web'"
tar -C frontend/build/web -c . | ssh "$HOST" "pct exec $CT -- tar -x --no-same-owner -C $DEST/frontend/build/web"
ssh "$HOST" "pct exec $CT -- bash -c 'cd $DEST && docker compose -f deploy/compose.yml --env-file deploy/.env up -d --build && conntrack -D -p udp --dport 514; docker compose -f deploy/compose.yml ps'"
# sobras de compilação e imagens velhas enchiam o disco do CT (9 GB em 3 semanas); guarda 3 dias para o build seguir rápido
ssh "$HOST" "pct exec $CT -- bash -c 'docker builder prune -f --filter until=72h >/dev/null; docker image prune -f >/dev/null; df -h / | tail -1'"
