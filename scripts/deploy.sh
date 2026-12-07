#!/usr/bin/env bash
# Ships the committed code to the server and (re)starts the production stack.
#
#   scripts/deploy.sh ubuntu@<server ip>
#
# Copies `git archive HEAD` (so uncommitted changes are NOT deployed) plus the
# generated county index, then runs docker-compose.yml + docker-compose.prod.yml.
# The first run writes the server's .env: a random database password made on the
# server (never printed or copied off it) and the defaults below. Every run sets
# SITE_ADDRESS to <public ip>.sslip.io, since the IP changes when the instance is
# stopped and started; Caddy then gets a certificate for the new name by itself.
# See docs/DEPLOY.md.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

host="${1:?usage: scripts/deploy.sh ubuntu@<server ip>}"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/badgerland_ed25519}"
ssh_opts=(-i "$SSH_KEY" -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$HOME/.ssh/badgerland_known_hosts" -o ConnectTimeout=15)

[[ -f frontend/public/counties.json ]] || die "frontend/public/counties.json is missing: run scripts/export-county-index.sh"
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "note: you have uncommitted changes; only the last commit is deployed"
fi

echo "== Copying $(git rev-parse --short HEAD) to $host"
git archive --format=tar HEAD | ssh "${ssh_opts[@]}" "$host" '
  set -e
  rm -rf ~/badgerland.new && mkdir ~/badgerland.new && tar -x -C ~/badgerland.new
  mkdir -p ~/badgerland.new/frontend/public   # holds the generated counties.json (not in git)
  [ -f ~/badgerland/.env ] && cp -p ~/badgerland/.env ~/badgerland.new/.env
  rm -rf ~/badgerland.old
  [ -d ~/badgerland ] && mv ~/badgerland ~/badgerland.old
  mv ~/badgerland.new ~/badgerland && rm -rf ~/badgerland.old'
scp -q "${ssh_opts[@]}" frontend/public/counties.json "$host:badgerland/frontend/public/counties.json"

echo "== Starting the stack (the first build takes a few minutes)"
ssh "${ssh_opts[@]}" "$host" bash -s <<'REMOTE'
set -euo pipefail
cd ~/badgerland
if [ ! -f .env ]; then
  umask 077
  cat > .env <<ENV
POSTGRES_DB=badgerland
POSTGRES_USER=badgerland
POSTGRES_PASSWORD=$(openssl rand -hex 24)
ALLOW_REGISTRATION=true
WEB_CONCURRENCY=1
ENV
  echo "Wrote a new .env with a random database password."
fi
ip="$(curl -fsS https://checkip.amazonaws.com)"
site="$(echo "$ip" | tr . -).sslip.io"
sed -i '/^SITE_ADDRESS=/d' .env
echo "SITE_ADDRESS=$site" >> .env
# </dev/null: this script arrives on stdin; don't let docker read the rest of it.
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build --remove-orphans --wait </dev/null
docker image prune -f >/dev/null </dev/null
echo
echo "Deployed: https://$site"
REMOTE
