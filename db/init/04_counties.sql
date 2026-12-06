-- Wisconsin county boundaries (DNR County Boundaries 24K) and a mask that
-- covers everything outside Wisconsin, so the map shows only the state.
-- Filled by scripts/load-counties.sh.
SET client_min_messages = warning;

CREATE TABLE IF NOT EXISTS public.counties (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  county_name  text,      -- COUNTY_NAM  e.g. "Fond du Lac"
  county_fips  text,      -- COUNTY_FIP  3-digit county FIPS, e.g. "059"
  dnr_code     smallint,  -- DNR_CNTY_C  DNR county number
  dnr_region   text,      -- DNR_REGION  e.g. "Northern Region"
  geom         geometry(MultiPolygon, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS counties_geom_gist ON public.counties USING gist (geom);

-- One polygon: a box around the Great Lakes region with Wisconsin cut out.
CREATE TABLE IF NOT EXISTS public.wisconsin_mask (
  id    integer PRIMARY KEY,
  geom  geometry(MultiPolygon, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS wisconsin_mask_geom_gist ON public.wisconsin_mask USING gist (geom);
