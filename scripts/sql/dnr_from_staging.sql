-- Map raw DNR Managed Land Parcels columns (staging.dnr_raw, lower-cased by
-- ogr2ogr) into public.dnr_public_land. Replaces all rows.
\set ON_ERROR_STOP on

SET client_min_messages = warning;

BEGIN;

TRUNCATE public.dnr_public_land RESTART IDENTITY;

INSERT INTO public.dnr_public_land (
  prop_name, prop_code, prop_name_code, trans_cont, trans_type, ease_use_code,
  function_code, admin_code, gis_acres, deed_acres, geom
)
SELECT
  nullif(trim(prop_name), ''),
  prop_code,
  prop_name_,
  trans_cont,
  trans_type,
  ease_use_c,
  nullif(trim(function_m), ''),
  nullif(trim(admin_code), ''),
  gis_acres,
  deed_acres,
  CASE WHEN ST_IsValid(geom) THEN geom
       ELSE ST_Multi(ST_CollectionExtract(ST_MakeValid(geom), 3))
  END
FROM staging.dnr_raw
WHERE geom IS NOT NULL AND NOT ST_IsEmpty(geom);

DELETE FROM public.dnr_public_land WHERE ST_IsEmpty(geom);

-- Rebuild the low-zoom overview. Simplify tolerance 0.0005 deg is about 40-55 m,
-- below a pixel at zoom 9.
TRUNCATE public.dnr_public_land_overview RESTART IDENTITY;

INSERT INTO public.dnr_public_land_overview
  (prop_name, prop_code, trans_type, interest_type, hunting_allowed, gis_acres, geom)
SELECT prop_name, prop_code, trans_type, interest_type, hunting_allowed, gis_acres, geom
FROM (
  SELECT
    min(prop_name) AS prop_name,
    prop_code,
    trans_type,
    min(interest_type) AS interest_type,
    hunting_allowed,
    sum(gis_acres) AS gis_acres,
    ST_Multi(ST_CollectionExtract(
      ST_MakeValid(ST_SimplifyPreserveTopology(ST_Union(geom), 0.0005)), 3)) AS geom
  FROM public.dnr_public_land
  GROUP BY prop_code, trans_type, hunting_allowed
) s
WHERE NOT ST_IsEmpty(geom);

COMMIT;

ANALYZE public.dnr_public_land;
ANALYZE public.dnr_public_land_overview;

\echo
\echo '== Row counts'
SELECT
  (SELECT count(*) FROM staging.dnr_raw)                    AS raw_rows,
  (SELECT count(*) FROM staging.dnr_raw WHERE geom IS NULL) AS raw_without_geometry,
  count(*)                                                  AS loaded_rows,
  count(DISTINCT prop_code)                                 AS properties,
  round(sum(gis_acres))                                     AS gis_acres,
  (SELECT count(*) FROM public.dnr_public_land_overview)    AS overview_rows
FROM public.dnr_public_land;

\echo '== Rows by interest type and hunting access'
SELECT trans_type, interest_type, hunting_allowed, count(*) AS rows, round(sum(gis_acres)) AS gis_acres
FROM public.dnr_public_land GROUP BY 1, 2, 3 ORDER BY 1, 3 DESC;

\echo '== Unknown codes (should be empty)'
SELECT trans_type, ease_use_code, count(*) AS rows
FROM public.dnr_public_land
WHERE interest_type IS NULL OR ease_use_code IS NULL OR ease_use_code::text !~ '^[12]{4}$'
GROUP BY 1, 2;
