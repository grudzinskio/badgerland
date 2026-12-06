# Shared helpers for the data scripts. Source this file; don't run it.
set -euo pipefail

# Git Bash on Windows rewrites args that look like POSIX paths (/data/raw/x)
# into Windows paths before passing them to docker. Turn that off.
export MSYS_NO_PATHCONV=1

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ ! -f .env ]]; then
  echo "error: .env not found. Run: cp .env.example .env" >&2
  exit 1
fi

die() { echo "error: $*" >&2; exit 1; }

# to_container_path <host path>
# The gdal service mounts ./data at /data, so input files must live under data/.
# Prints the path as GDAL sees it, using /vsizip/ for .zip files.
to_container_path() {
  local input="$1"
  [[ -e "$input" ]] || die "file not found: $input"
  local abs
  abs="$(cd "$(dirname "$input")" && pwd)/$(basename "$input")"
  case "$abs" in
    "$REPO_ROOT"/data/*) ;;
    *) die "file must be inside $REPO_ROOT/data/ (put downloads in data/raw/): $input" ;;
  esac
  local rel="${abs#"$REPO_ROOT"/}"
  local path="/$rel"
  # A zipped .gdb or shapefile can be read in place without unzipping.
  if [[ "$path" == *.zip ]]; then
    path="/vsizip/$path"
  fi
  echo "$path"
}

# Run a GDAL command (ogrinfo, ogr2ogr, ...) in the gdal tools container.
gdal() {
  docker compose run --rm --quiet-pull gdal "$@"
}

# Run SQL against the database via psql inside the postgis container.
# Usage: psql_db -c "select 1"   or   psql_db -f /dev/stdin < file.sql
psql_db() {
  docker compose exec -T postgis sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"' psql "$@"
}

# import_to_staging <container src path> <staging table> <comma-separated fields> [extra ogr2ogr args...]
# Replaces staging.<table> with the selected fields of the source, reprojected to
# EPSG:4326, curves converted to straight segments, and polygons promoted to multi.
import_to_staging() {
  local src="$1" table="$2" fields="$3"
  shift 3
  gdal ogr2ogr -f PostgreSQL PG: "$src" "$@" \
    -overwrite \
    -lco SCHEMA=staging -nln "$table" \
    -lco GEOMETRY_NAME=geom -lco FID=ogc_fid -lco SPATIAL_INDEX=NONE -lco UNLOGGED=ON \
    -select "$fields" \
    -t_srs EPSG:4326 -dim XY \
    -nlt CONVERT_TO_LINEAR -nlt PROMOTE_TO_MULTI \
    -gt 100000 -progress
}

require_db() {
  docker compose up -d --wait postgis >/dev/null || die "could not start postgis (is Docker Desktop running?)"
}
