-- Map DNR County Boundaries 24K (staging.counties_raw) into public.counties and
-- rebuild public.wisconsin_mask. Replaces all rows.
\set ON_ERROR_STOP on

SET client_min_messages = warning;

BEGIN;

TRUNCATE public.counties RESTART IDENTITY;

INSERT INTO public.counties (county_name, county_fips, dnr_code, dnr_region, geom)
SELECT
  nullif(trim(county_nam), ''),
  lpad(nullif(trim(county_fip), ''), 3, '0'),
  dnr_cnty_c,
  nullif(trim(dnr_region), ''),
  CASE WHEN ST_IsValid(geom) THEN geom
       ELSE ST_Multi(ST_CollectionExtract(ST_MakeValid(geom), 3))
  END
FROM staging.counties_raw
WHERE geom IS NOT NULL;

-- Everything in a box well past the map's max bounds, minus the state.
-- The tiny buffer (~1 m) closes slivers between adjacent county edges, and
-- zero-area leftover pieces of the difference are dropped.
TRUNCATE public.wisconsin_mask;

INSERT INTO public.wisconsin_mask (id, geom)
SELECT 1, ST_Multi(ST_Collect(part))
FROM (
  SELECT (ST_Dump(ST_CollectionExtract(ST_Difference(
    ST_MakeEnvelope(-100, 38, -80, 52, 4326),
    (SELECT ST_Buffer(ST_Union(geom), 0.00001) FROM public.counties)
  ), 3))).geom AS part
) d
WHERE ST_Area(part) > 1e-6;

COMMIT;

ANALYZE public.counties;

\echo
\echo '== Row counts'
SELECT
  (SELECT count(*) FROM staging.counties_raw)                 AS raw_rows,
  count(*)                                                    AS loaded_rows,
  count(DISTINCT county_fips)                                 AS distinct_fips,
  (SELECT ST_NumInteriorRings(ST_GeometryN(geom, 1)) FROM public.wisconsin_mask) AS mask_holes,
  (SELECT ST_NumGeometries(geom) FROM public.wisconsin_mask)  AS mask_parts
FROM public.counties;
