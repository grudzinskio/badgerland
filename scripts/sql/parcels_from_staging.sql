-- Map raw V12 parcel columns (staging.parcels_raw, loaded by ogr2ogr with
-- lower-cased names) into public.parcels. Replaces all rows.
\set ON_ERROR_STOP on
\timing on

SET maintenance_work_mem = '1GB';
-- ST_IsValid prints a NOTICE for every invalid polygon; thousands statewide.
SET client_min_messages = warning;

BEGIN;

TRUNCATE public.parcels RESTART IDENTITY;

-- Building indexes once after the insert is much faster than updating them
-- row by row for millions of parcels.
DROP INDEX IF EXISTS public.parcels_geom_gist;
DROP INDEX IF EXISTS public.parcels_owner_idx;
DROP INDEX IF EXISTS public.parcels_owner_prefix;
DROP INDEX IF EXISTS public.parcels_county_idx;
DROP INDEX IF EXISTS public.parcels_search_trgm;

INSERT INTO public.parcels (
  state_id, parcel_id, owner_name_1, owner_name_2, site_address, place_name,
  prop_class, aux_class, gis_acres, county_name, tax_roll_year, geom
)
SELECT
  nullif(trim(stateid), ''),
  nullif(trim(parcelid), ''),
  nullif(trim(ownernme1), ''),
  nullif(trim(ownernme2), ''),
  nullif(trim(siteadress), ''),
  nullif(trim(placename), ''),
  nullif(trim(propclass), ''),
  nullif(trim(auxclass), ''),
  gisacres,
  nullif(trim(coname), ''),
  nullif(trim(taxrollyear), ''),
  CASE WHEN ST_IsValid(geom) THEN geom
       ELSE ST_Multi(ST_CollectionExtract(ST_MakeValid(geom), 3))
  END
FROM staging.parcels_raw
WHERE geom IS NOT NULL AND NOT ST_IsEmpty(geom);

-- ST_MakeValid can occasionally collapse a sliver to nothing.
DELETE FROM public.parcels WHERE ST_IsEmpty(geom);

CREATE INDEX parcels_geom_gist  ON public.parcels USING gist (geom);
CREATE INDEX parcels_owner_idx  ON public.parcels (owner_name_1);
CREATE INDEX parcels_owner_prefix ON public.parcels (owner_name_1 text_pattern_ops);
CREATE INDEX parcels_county_idx ON public.parcels (county_name);
CREATE INDEX parcels_search_trgm ON public.parcels
  USING gin (public.parcel_search_text(owner_name_1, owner_name_2, site_address, parcel_id) gin_trgm_ops);

COMMIT;

ANALYZE public.parcels;

\timing off
\echo
\echo '== Row counts'
SELECT
  (SELECT count(*) FROM staging.parcels_raw)                          AS raw_rows,
  (SELECT count(*) FROM staging.parcels_raw WHERE geom IS NULL)       AS raw_without_geometry,
  count(*)                                                            AS loaded_rows,
  count(*) FILTER (WHERE likely_public)                               AS likely_public,
  count(DISTINCT county_name)                                         AS counties
FROM public.parcels;
