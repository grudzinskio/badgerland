#!/usr/bin/env bash
# Write frontend/public/counties.json: each loaded county's name and bounding box,
# used by the map's "Jump to county" menu. load-parcels.sh runs this automatically.
#
# Usage: scripts/export-county-index.sh
source "$(dirname "$0")/lib.sh"

out=frontend/public/counties.json
mkdir -p "$(dirname "$out")"

psql_db -Atq -c "
  SELECT coalesce(json_agg(json_build_object(
           'name', initcap(county_name),
           'bbox', json_build_array(
             round(ST_XMin(e)::numeric, 5), round(ST_YMin(e)::numeric, 5),
             round(ST_XMax(e)::numeric, 5), round(ST_YMax(e)::numeric, 5)),
           'parcels', n
         ) ORDER BY county_name), '[]')
  FROM (
    SELECT county_name, ST_Extent(geom) AS e, count(*) AS n
    FROM public.parcels
    WHERE county_name IS NOT NULL
    GROUP BY county_name
    -- Skip stray mislabeled values in the source (V12 has one parcel with
    -- CONAME = 'MENOMONIE', a city in Dunn County). Real counties have thousands.
    HAVING count(*) >= 100
  ) s;" > "$out"

echo "Wrote $out ($(grep -o '"name"' "$out" | wc -l | tr -d ' ') counties)"
