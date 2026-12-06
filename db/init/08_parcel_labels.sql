-- One label point per parcel, for owner names on the map (Martin publishes it as
-- the "parcel_labels" tile source). Labelling the parcel polygons directly would
-- repeat a name in every tile a parcel crosses; a single point inside each parcel
-- doesn't. Filled from public.parcels by api.refresh_parcel_labels(), which
-- scripts/load-parcels.sh calls after each load.
-- Idempotent, so it can also be applied by hand to an existing database.
SET client_min_messages = warning;

CREATE SCHEMA IF NOT EXISTS api;

CREATE TABLE IF NOT EXISTS public.parcel_labels (
  id         bigint PRIMARY KEY,      -- public.parcels.id
  owner      text NOT NULL,           -- owner_name_1
  gis_acres  double precision,        -- bigger parcels win when labels collide
  geom       geometry(Point, 4326) NOT NULL  -- where the name goes; see api.parcel_label_point
);
CREATE INDEX IF NOT EXISTS parcel_labels_geom_gist ON public.parcel_labels USING gist (geom);

-- Where to put a parcel's name: the point inside it farthest from every edge (the
-- "pole of inaccessibility", the centre of the largest circle that fits inside), so
-- the name sits in the roomiest part of L-shaped, notched or odd parcels instead of
-- near an edge. Computed in meters (Wisconsin Transverse Mercator, EPSG:3071) so
-- east-west distances aren't stretched. Near-convex single parcels, most of them,
-- take the centroid instead: it's in the same place for those and much cheaper.
-- If the point still ends up outside (a few odd geometries), ST_PointOnSurface,
-- which is always inside.
CREATE OR REPLACE FUNCTION api.parcel_label_point(g geometry) RETURNS geometry
LANGUAGE sql IMMUTABLE PARALLEL SAFE
RETURN (
  SELECT CASE WHEN ST_Intersects(g, c) THEN c ELSE ST_PointOnSurface(g) END
  FROM (SELECT CASE
    WHEN ST_NumGeometries(g) = 1 AND ST_Area(g) >= 0.97 * ST_Area(ST_ConvexHull(g)) THEN ST_Centroid(g)
    ELSE ST_Transform((ST_MaximumInscribedCircle(ST_Transform(g, 3071))).center, ST_SRID(g))
  END AS c) candidate
);

-- Rebuilds the labels from public.parcels; returns the number of labels. Builds a
-- new table (in parallel; about 2 minutes statewide on a laptop) and swaps it in.
CREATE OR REPLACE FUNCTION api.refresh_parcel_labels() RETURNS bigint
LANGUAGE plpgsql SET client_min_messages = warning AS $$
DECLARE
  n bigint;
BEGIN
  PERFORM set_config('max_parallel_workers_per_gather', '8', true);
  DROP TABLE IF EXISTS api.parcel_labels_new;
  CREATE TABLE api.parcel_labels_new AS
    SELECT id,
           trim(owner_name_1) AS owner,
           gis_acres,
           api.parcel_label_point(geom)::geometry(Point, 4326) AS geom
    FROM public.parcels
    WHERE nullif(trim(owner_name_1), '') IS NOT NULL
      AND NOT ST_IsEmpty(geom);
  GET DIAGNOSTICS n = ROW_COUNT;
  DELETE FROM api.parcel_labels_new WHERE geom IS NULL OR ST_IsEmpty(geom);

  DROP TABLE public.parcel_labels;
  ALTER TABLE api.parcel_labels_new SET SCHEMA public;
  ALTER TABLE public.parcel_labels_new RENAME TO parcel_labels;
  ALTER TABLE public.parcel_labels
    ADD PRIMARY KEY (id),
    ALTER COLUMN owner SET NOT NULL,
    ALTER COLUMN geom SET NOT NULL;
  CREATE INDEX parcel_labels_geom_gist ON public.parcel_labels USING gist (geom);
  ANALYZE public.parcel_labels;
  RETURN n;
END;
$$;
