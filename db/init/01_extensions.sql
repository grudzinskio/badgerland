-- Runs once, on the first start of an empty database volume.
CREATE EXTENSION IF NOT EXISTS postgis;
-- Trigram indexes: fast substring search on owner names / addresses (parcel service).
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Raw ogr2ogr imports land here. Martin only publishes the public schema,
-- so staging tables never show up as tile sources.
CREATE SCHEMA IF NOT EXISTS staging;
