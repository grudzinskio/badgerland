#!/usr/bin/env bash
# Runs the load test headless with the official Locust image, saving CSVs to
# loadtest/results/<name>_*.csv and printing a per-stage summary.
#
#   LOADTEST_EMAIL=... LOADTEST_PASSWORD=... loadtest/run.sh https://<site> <name>
#
# Optional: LOAD_STAGES=10,25,50,100  STAGE_SECONDS=120
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "${BASH_SOURCE[0]}")"

host="${1:?usage: loadtest/run.sh <https://site> <run name>}"
name="${2:?usage: loadtest/run.sh <https://site> <run name>}"
: "${LOADTEST_EMAIL:?set LOADTEST_EMAIL}" "${LOADTEST_PASSWORD:?set LOADTEST_PASSWORD}"
mkdir -p results

docker run --rm -v "$PWD:/mnt/locust" -w /mnt/locust \
  -e LOADTEST_EMAIL -e LOADTEST_PASSWORD -e LOAD_STAGES -e STAGE_SECONDS \
  locustio/locust:2.43.1 -f locustfile.py --headless --host "$host" \
  --csv "results/$name" --csv-full-history --only-summary \n  || echo "(Locust exits 1 when any request failed; the results are still saved)"

python summarize.py "results/${name}_stats_history.csv"
