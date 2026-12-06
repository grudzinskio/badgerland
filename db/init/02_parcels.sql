-- Parcels from the Wisconsin Statewide Parcel database (V12).
-- Filled by scripts/load-parcels.sh; see README "Parcel field mapping".
-- Idempotent, so it can also be applied by hand to an existing database.
SET client_min_messages = warning;

CREATE TABLE IF NOT EXISTS public.parcels (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  state_id       text,             -- STATEID     statewide unique ID
  parcel_id      text,             -- PARCELID    county's parcel ID
  owner_name_1   text,             -- OWNERNME1
  owner_name_2   text,             -- OWNERNME2
  site_address   text,             -- SITEADRESS
  place_name     text,             -- PLACENAME   municipality
  prop_class     text,             -- PROPCLASS   e.g. 1 residential, 5 undeveloped, 6 ag forest
  aux_class      text,             -- AUXCLASS    e.g. X1 federal, X2 state, X3 county, W* MFL/CFL
  gis_acres      double precision, -- GISACRES
  county_name    text,             -- CONAME
  tax_roll_year  text,             -- TAXROLLYEAR

  -- Placeholder public/private flag from simple owner-name rules.
  -- An ML owner-name classifier replaces this later.
  -- Tribal trust land ("USA IN TRUST ...") is excluded: it is federally held
  -- but not open to the public.
  likely_public  boolean GENERATED ALWAYS AS (
    (coalesce(owner_name_1, '') || ' ' || coalesce(owner_name_2, ''))
      ~* '(STATE OF WISCONSIN|WISCONSIN STATE OF|\mWISCONSIN DNR\M|\mCOUNTY\M|UNITED STATES|\mU ?S GOVERNMENT\M|\mUSA\M|\mU S A\M|\mTOWN OF\M|\mCITY OF\M|\mVILLAGE OF\M)'
    AND NOT
    (coalesce(owner_name_1, '') || ' ' || coalesce(owner_name_2, ''))
      ~* '(\mIN TRUST\M|\mINDIAN\M|\mTRIBE\M|\mTRIBAL\M|\mBAND OF\M)'
  ) STORED,

  geom           geometry(MultiPolygon, 4326) NOT NULL
);

-- Keep these in sync with scripts/sql/parcels_from_staging.sql, which drops and
-- rebuilds them around the bulk insert.
CREATE INDEX IF NOT EXISTS parcels_geom_gist  ON public.parcels USING gist (geom);
CREATE INDEX IF NOT EXISTS parcels_owner_idx  ON public.parcels (owner_name_1);
CREATE INDEX IF NOT EXISTS parcels_county_idx ON public.parcels (county_name);
