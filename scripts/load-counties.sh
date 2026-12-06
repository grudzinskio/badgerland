#!/usr/bin/env bash
# Load DNR County Boundaries 24K into public.counties and rebuild
# public.wisconsin_mask (everything outside Wisconsin, used to grey out
# neighbouring states on the map). Re-runnable.
#
# Usage: scripts/load-counties.sh data/raw/County_Boundaries_24k/County_Boundaries_24K.shp [layer]
source "$(dirname "$0")/lib.sh"

[[ $# -ge 1 ]] || die "usage: $0 data/raw/<County Boundaries 24K file> [layer]"
src="$(to_container_path "$1")"
layer=()
[[ $# -ge 2 ]] && layer=("$2")

fields="COUNTY_NAM,COUNTY_FIP,DNR_CNTY_C,DNR_REGION"

require_db
psql_db -q -f /dev/stdin < db/init/04_counties.sql

start=$SECONDS
echo "== Importing $src into staging.counties_raw"
import_to_staging "$src" counties_raw "$fields" "${layer[@]}"

echo "== Mapping staging.counties_raw -> public.counties, building wisconsin_mask"
psql_db -f /dev/stdin < scripts/sql/counties_from_staging.sql

echo "== Dropping staging table"
psql_db -q -c "DROP TABLE IF EXISTS staging.counties_raw"

echo "== Restarting Martin so it picks up new data"
docker compose restart martin >/dev/null

echo "Done in $(( SECONDS - start )) s."
