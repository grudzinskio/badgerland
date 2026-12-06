#!/usr/bin/env bash
# Load a Wisconsin Statewide Parcel dataset (V12 schema; statewide or one county)
# into public.parcels. Re-runnable: replaces all existing parcel rows.
#
# Usage: scripts/load-parcels.sh data/raw/<file or .gdb> [layer]
#   [layer] is only needed if the file has more than one layer
#   (see scripts/inspect.sh).
#
# Optional: load a subset of a statewide file with an OGR SQL filter, e.g.
#   PARCEL_WHERE="CONAME='VILAS'" scripts/load-parcels.sh data/raw/<statewide>.gdb
source "$(dirname "$0")/lib.sh"

[[ $# -ge 1 ]] || die "usage: $0 data/raw/<file or .gdb> [layer]"
src="$(to_container_path "$1")"
layer=()
[[ $# -ge 2 ]] && layer=("$2")
where=()
[[ -n "${PARCEL_WHERE:-}" ]] && where=(-where "$PARCEL_WHERE")

# Raw columns we keep. The mapping to table columns is in scripts/sql/parcels_from_staging.sql.
fields="STATEID,PARCELID,OWNERNME1,OWNERNME2,SITEADRESS,PLACENAME,PROPCLASS,AUXCLASS,GISACRES,CONAME,TAXROLLYEAR"

require_db
psql_db -q -f /dev/stdin < db/init/01_extensions.sql
psql_db -q -f /dev/stdin < db/init/02_parcels.sql
psql_db -q -f /dev/stdin < db/init/08_parcel_labels.sql

start=$SECONDS
echo "== Importing $src into staging.parcels_raw (statewide data takes a while)"
import_to_staging "$src" parcels_raw "$fields" "${layer[@]}" "${where[@]}"

echo "== Mapping staging.parcels_raw -> public.parcels"
psql_db -f /dev/stdin < scripts/sql/parcels_from_staging.sql

echo "== Building owner-name label points"
psql_db -Atc "SELECT api.refresh_parcel_labels() || ' labels'"

echo "== Dropping staging table to free disk space"
psql_db -q -c "DROP TABLE IF EXISTS staging.parcels_raw"

echo "== Writing county index for the map"
"$REPO_ROOT/scripts/export-county-index.sh"

echo "== Restarting Martin so it picks up new data and bounds"
docker compose restart martin >/dev/null

echo "Done in $(( (SECONDS - start) / 60 )) min $(( (SECONDS - start) % 60 )) s."
