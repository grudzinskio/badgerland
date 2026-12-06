-- Per-endpoint usage statistics recorded by the API gateway (services/gateway)
-- and served at GET /admin/stats. Each gateway replica counts in memory and adds
-- its counts here every few seconds, so the totals cover all replicas.
-- Idempotent, so it can also be applied by hand to an existing database.
SET client_min_messages = warning;

CREATE SCHEMA IF NOT EXISTS gateway;

CREATE TABLE IF NOT EXISTS gateway.endpoint_stats (
  method       text NOT NULL,
  endpoint     text NOT NULL,            -- route template, e.g. /api/parcels/{id}
  requests     bigint NOT NULL DEFAULT 0,
  status_2xx   bigint NOT NULL DEFAULT 0,
  status_3xx   bigint NOT NULL DEFAULT 0,
  status_4xx   bigint NOT NULL DEFAULT 0,
  status_5xx   bigint NOT NULL DEFAULT 0,
  unauthorized bigint NOT NULL DEFAULT 0,  -- 401 + 403: requests stopped by access control
  rate_limited bigint NOT NULL DEFAULT 0,  -- 429: requests stopped by rate limiting
  total_ms     double precision NOT NULL DEFAULT 0,
  max_ms       double precision NOT NULL DEFAULT 0,
  first_seen   timestamptz NOT NULL,
  last_seen    timestamptz NOT NULL,
  PRIMARY KEY (method, endpoint)
);

-- Added after the first version; brings older databases up to date.
ALTER TABLE gateway.endpoint_stats ADD COLUMN IF NOT EXISTS rate_limited bigint NOT NULL DEFAULT 0;
