#!/usr/bin/env bash
# Dumps the local database for loading onto the server (scripts/db-restore-remote.sh).
#
#   scripts/db-dump.sh            # writes data/dump/badgerland.dump (gitignored)
#
# Map data only: accounts, signing keys and usage stats are left out (their tables
# come along empty), and so are raw imports in the staging schema. The server
# starts with no accounts and makes its own signing key.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

out=data/dump/badgerland.dump
mkdir -p data/dump
require_db

start=$SECONDS
echo "== Dumping the database (a few minutes statewide)"
docker compose exec -T postgis sh -c '
  pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner \
    --exclude-schema=staging \
    --exclude-table-data="auth.*" --exclude-table-data="gateway.*" \
    -f /tmp/badgerland.dump'
docker compose cp postgis:/tmp/badgerland.dump "$out" >/dev/null
docker compose exec -T postgis rm -f /tmp/badgerland.dump

echo "Wrote $out ($(du -h "$out" | cut -f1)) in $(( SECONDS - start )) s."
