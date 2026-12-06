#!/usr/bin/env bash
# Load DNR Managed Land Parcels into public.dnr_public_land.
# Re-runnable: replaces all existing rows.
#
# Usage: scripts/load-dnr-land.sh data/raw/DNR_Managed_Land_Parcels/DNR_Managed_Land_Parcels.shp [layer]
source "$(dirname "$0")/lib.sh"

[[ $# -ge 1 ]] || die "usage: $0 data/raw/<DNR Managed Land Parcels file> [layer]"
src="$(to_container_path "$1")"
layer=()
[[ $# -ge 2 ]] && layer=("$2")

# Raw columns we keep (shapefile names are cut to 10 characters). The mapping to
# table columns is in scripts/sql/dnr_from_staging.sql. PROP_NAM_1 is skipped:
# it is identical to PROP_NAME in every row.
fields="PROP_NAME,PROP_CODE,PROP_NAME_,TRANS_CONT,TRANS_TYPE,EASE_USE_C,FUNCTION_M,ADMIN_CODE,GIS_ACRES,DEED_ACRES"

require_db
psql_db -q -f /dev/stdin < db/init/03_dnr_public_land.sql
psql_db -q -f /dev/stdin < db/init/05_dnr_properties.sql

start=$SECONDS
echo "== Importing $src into staging.dnr_raw"
import_to_staging "$src" dnr_raw "$fields" "${layer[@]}"

echo "== Mapping staging.dnr_raw -> public.dnr_public_land"
psql_db -f /dev/stdin < scripts/sql/dnr_from_staging.sql

echo "== Rebuilding the per-property summary (api.dnr_properties) for the public-land service"
psql_db -Atc "SELECT api.refresh_dnr_properties() || ' properties'"

echo "== Dropping staging table"
psql_db -q -c "DROP TABLE IF EXISTS staging.dnr_raw"

echo "== Restarting Martin so it picks up new data"
docker compose restart martin >/dev/null

echo "Done in $(( SECONDS - start )) s."
