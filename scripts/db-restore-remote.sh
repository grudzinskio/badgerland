#!/usr/bin/env bash
# Loads a dump from scripts/db-dump.sh into the server's database.
#
#   scripts/db-restore-remote.sh ubuntu@<server ip> [data/dump/badgerland.dump]
#
# REPLACES the server's database: map data comes from the dump, and accounts and
# usage stats on the server are lost (recreate the admin afterwards). Takes about
# 15-25 minutes on a t3.small, mostly rebuilding indexes.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

host="${1:?usage: scripts/db-restore-remote.sh ubuntu@<server ip> [dump file]}"
dump="${2:-data/dump/badgerland.dump}"
[[ -f "$dump" ]] || die "dump not found: $dump (run scripts/db-dump.sh)"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/badgerland_ed25519}"
ssh_opts=(-i "$SSH_KEY" -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$HOME/.ssh/badgerland_known_hosts" -o ConnectTimeout=15 -o ServerAliveInterval=30)

start=$SECONDS
echo "== Uploading $dump ($(du -h "$dump" | cut -f1))"
scp "${ssh_opts[@]}" "$dump" "$host:badgerland-restore.dump"

echo "== Restoring on the server"
ssh "${ssh_opts[@]}" "$host" bash -s <<'REMOTE'
set -euo pipefail
cd ~/badgerland
c() { docker compose -f docker-compose.yml -f docker-compose.prod.yml "$@"; }
# Every command gets </dev/null: this script arrives on stdin, and anything that
# reads stdin (docker compose exec) would swallow the rest of it.
c up -d --wait postgis </dev/null
c stop web gateway auth parcel public-land martin </dev/null
c cp ~/badgerland-restore.dump postgis:/tmp/restore.dump </dev/null
c exec -T postgis sh -c '
  set -e
  psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres \
    -c "DROP DATABASE IF EXISTS \"$POSTGRES_DB\" WITH (FORCE)" \
    -c "CREATE DATABASE \"$POSTGRES_DB\""
  pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error -j 2 /tmp/restore.dump
  psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "ANALYZE"
  rm -f /tmp/restore.dump' </dev/null
rm -f ~/badgerland-restore.dump
c up -d --wait </dev/null
REMOTE
echo "Restored in $(( (SECONDS - start) / 60 )) min. Create the admin account next (docs/DEPLOY.md)."
