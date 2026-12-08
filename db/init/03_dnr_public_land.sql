-- DNR Managed Land Parcels (Wisconsin DNR open data).
-- Filled by scripts/load-dnr-land.sh; see README "DNR field mapping".
-- Codes are decoded per DNR's data dictionary ("DNR Managed Lands Parcels - With
-- Property Names", updated 1/25/2022). The source excludes closed easements.
SET client_min_messages = warning;

CREATE TABLE IF NOT EXISTS public.dnr_public_land (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  prop_name       text,             -- PROP_NAME   local property name, e.g. "Northern Highland State Forest"
  prop_code       integer,          -- PROP_CODE   acquisition project code
  prop_name_code  integer,          -- PROP_NAME_  PROP_NAME_CODE (shapefile cuts names to 10 chars)
  trans_cont      integer,          -- TRANS_CONT  transaction control number; 999999 = private inholding
  trans_type      smallint,         -- TRANS_TYPE  transaction (interest) type code
  ease_use_code   smallint,         -- EASE_USE_C  public-use code: 4 digits, see below
  function_code   text,             -- FUNCTION_M  program that funded the acquisition (WM, FM, WR, NA, NF, SF, PR, ZZ)
  admin_code      text,             -- ADMIN_CODE  program that administers the property (same codes)
  gis_acres       double precision, -- GIS_ACRES
  deed_acres      double precision, -- DEED_ACRES  acres per the deed (the legal figure)

  interest_type   text GENERATED ALWAYS AS (
    CASE trans_type
      WHEN 1 THEN 'DNR owned'
      WHEN 2 THEN 'DNR easement on private land'
      WHEN 5 THEN 'Leased public hunting ground'
      WHEN 7 THEN 'DNR lease (other)'
      WHEN 9 THEN 'DNR lease (aids payment)'
    END
  ) STORED,

  -- EASE_USE_CODE digits, in order: passive use, fishing, hunting, trapping;
  -- 1 = open, 2 = closed. This reading matches all 10 codes in the data
  -- dictionary (e.g. 1122 = passive use and fishing; 2212 = hunting only).
  -- 2112 appears in the data but not the dictionary; by the same rule it is
  -- hunting and fishing only.
  passive_use_allowed boolean GENERATED ALWAYS AS (substr(ease_use_code::text, 1, 1) = '1') STORED,
  fishing_allowed     boolean GENERATED ALWAYS AS (substr(ease_use_code::text, 2, 1) = '1') STORED,
  hunting_allowed     boolean GENERATED ALWAYS AS (substr(ease_use_code::text, 3, 1) = '1') STORED,
  trapping_allowed    boolean GENERATED ALWAYS AS (substr(ease_use_code::text, 4, 1) = '1') STORED,

  geom            geometry(MultiPolygon, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS dnr_public_land_geom_gist ON public.dnr_public_land USING gist (geom);
CREATE INDEX IF NOT EXISTS dnr_public_land_name_idx  ON public.dnr_public_land (prop_name);

-- Low-zoom overview: DNR land merged per property, interest type and hunting
-- access, with simplified outlines. The map uses it below zoom 10, where 82k
-- small parcels would make ~500 KB tiles. Rebuilt by scripts/sql/dnr_from_staging.sql.
CREATE TABLE IF NOT EXISTS public.dnr_public_land_overview (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  prop_name        text,
  prop_code        integer,
  trans_type       smallint,
  interest_type    text,
  hunting_allowed  boolean,
  gis_acres        double precision,
  geom             geometry(MultiPolygon, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS dnr_public_land_overview_geom_gist
  ON public.dnr_public_land_overview USING gist (geom);
