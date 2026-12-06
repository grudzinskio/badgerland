-- Runs once, on the first start of an empty database volume.
CREATE EXTENSION IF NOT EXISTS postgis;

-- Raw ogr2ogr imports land here. Martin only publishes the public schema,
-- so staging tables never show up as tile sources.
CREATE SCHEMA IF NOT EXISTS staging;
