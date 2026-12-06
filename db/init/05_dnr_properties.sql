-- One row per DNR property, for the public-land service (search by name,
-- property summaries). Derived from public.dnr_public_land by
-- api.refresh_dnr_properties(), which scripts/load-dnr-land.sh calls.
-- Idempotent, so it can also be applied by hand to an existing database.
SET client_min_messages = warning;

-- Tables that backend services read but that shouldn't become map tiles.
-- Martin only publishes the public schema.
CREATE SCHEMA IF NOT EXISTS api;

-- A property is one PROP_NAME_CODE. Each code has exactly one name; a few
-- generic names ("Extensive WL Habitat") are shared by several codes.
CREATE TABLE IF NOT EXISTS api.dnr_properties (
  prop_name_code        integer PRIMARY KEY,
  prop_name             text NOT NULL,
  prop_code             integer,
  admin_code            text,             -- most common ADMIN_CODE among its parcels
  parcels               integer NOT NULL,
  gis_acres             double precision,
  -- Acres by interest type (trans_type 1, 2, 5, and 7 + 9).
  owned_acres           double precision,
  easement_acres        double precision,
  leased_hunting_acres  double precision,
  other_lease_acres     double precision,
  -- Acres open to each activity.
  hunting_acres         double precision,
  fishing_acres         double precision,
  trapping_acres        double precision,
  passive_use_acres     double precision,
  center_lon            double precision NOT NULL,  -- a point inside the property
  center_lat            double precision NOT NULL,
  west                  double precision NOT NULL,
  south                 double precision NOT NULL,
  east                  double precision NOT NULL,
  north                 double precision NOT NULL,
  -- Merged outline, simplified to about 10 m.
  geom                  geometry(MultiPolygon, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS dnr_properties_geom_gist ON api.dnr_properties USING gist (geom);
CREATE INDEX IF NOT EXISTS dnr_public_land_prop_name_code_idx ON public.dnr_public_land (prop_name_code);

CREATE OR REPLACE FUNCTION api.refresh_dnr_properties() RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE
  n integer;
BEGIN
  TRUNCATE api.dnr_properties;

  INSERT INTO api.dnr_properties
  SELECT
    prop_name_code, prop_name, prop_code, admin_code, parcels, gis_acres,
    owned_acres, easement_acres, leased_hunting_acres, other_lease_acres,
    hunting_acres, fishing_acres, trapping_acres, passive_use_acres,
    ST_X(ST_PointOnSurface(u)), ST_Y(ST_PointOnSurface(u)),
    ST_XMin(u), ST_YMin(u), ST_XMax(u), ST_YMax(u),
    -- Fall back to the full outline if simplifying leaves nothing.
    CASE WHEN ST_IsEmpty(simple) THEN ST_Multi(ST_CollectionExtract(u, 3)) ELSE simple END
  FROM (
    SELECT
      prop_name_code,
      min(prop_name)                                           AS prop_name,
      min(prop_code)                                           AS prop_code,
      mode() WITHIN GROUP (ORDER BY admin_code)                AS admin_code,
      count(*)::integer                                        AS parcels,
      sum(gis_acres)                                           AS gis_acres,
      coalesce(sum(gis_acres) FILTER (WHERE trans_type = 1), 0)      AS owned_acres,
      coalesce(sum(gis_acres) FILTER (WHERE trans_type = 2), 0)      AS easement_acres,
      coalesce(sum(gis_acres) FILTER (WHERE trans_type = 5), 0)      AS leased_hunting_acres,
      coalesce(sum(gis_acres) FILTER (WHERE trans_type IN (7, 9)), 0) AS other_lease_acres,
      coalesce(sum(gis_acres) FILTER (WHERE hunting_allowed), 0)     AS hunting_acres,
      coalesce(sum(gis_acres) FILTER (WHERE fishing_allowed), 0)     AS fishing_acres,
      coalesce(sum(gis_acres) FILTER (WHERE trapping_allowed), 0)    AS trapping_acres,
      coalesce(sum(gis_acres) FILTER (WHERE passive_use_allowed), 0) AS passive_use_acres,
      ST_Union(geom)                                           AS u
    FROM public.dnr_public_land
    WHERE prop_name_code IS NOT NULL
    GROUP BY prop_name_code
  ) g
  CROSS JOIN LATERAL (
    SELECT ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SimplifyPreserveTopology(u, 0.0001)), 3)) AS simple
  ) s
  WHERE NOT ST_IsEmpty(u);

  GET DIAGNOSTICS n = ROW_COUNT;
  ANALYZE api.dnr_properties;
  RETURN n;
END
$$;
