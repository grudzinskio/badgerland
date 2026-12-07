#!/usr/bin/env bash
# One load-test run against the deployment: reset the gateway's usage stats, run
# Locust, then save the gateway's own per-endpoint stats next to Locust's CSVs.
# Reads SITE, ADMIN_PASSWORD, LOADTEST_EMAIL and LOADTEST_PASSWORD from .env.aws
# (gitignored).
#
#   loadtest/aws-run.sh <run name>
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
set -a; source .env.aws; set +a
name="${1:?usage: loadtest/aws-run.sh <run name>}"

admin_token() {
  curl -fsS -X POST "$SITE/auth/login" -H 'Content-Type: application/json' \
    -d "{\"email\":\"admin\",\"password\":\"$ADMIN_PASSWORD\"}" | python -c "import sys, json; print(json.load(sys.stdin)['access_token'])"
}
curl -fsS -o /dev/null -X DELETE "$SITE/admin/stats" -H "Authorization: Bearer $(admin_token)"
loadtest/run.sh "$SITE" "$name"
sleep 6   # let the gateway flush its last counts
curl -fsS "$SITE/admin/stats" -H "Authorization: Bearer $(admin_token)" > "loadtest/results/${name}_gateway_stats.json"
echo "Saved loadtest/results/${name}_gateway_stats.json"
