# API gateway

The web app's single entry point (http://localhost:8080). It:

1. **routes** requests to the services and the tile server,
2. **enforces access control**: a valid JWT from the [auth service](../auth/README.md) for the APIs and
   tiles, and the `admin` role for admin endpoints,
3. **records usage statistics for every endpoint**, which admins read at `GET /admin/stats`.

Python 3.13, FastAPI, httpx (upstream calls), PyJWT, psycopg 3.

```bash
docker compose up -d gateway                 # from the repo root
docker compose run --rm gateway pytest       # tests
```

## Routes

| Gateway path | Goes to | Access |
|--------------|---------|--------|
| `/auth/*` | auth service `/auth/*` | public (the auth service checks tokens itself for `/auth/me` and its admin endpoints) |
| `/api/parcels/*` | parcel service `/parcels/*` | signed in |
| `/api/public-land/*` | public-land service `/*` | signed in |
| `/tiles/*` | Martin `/*` (vector tiles, TileJSON) | signed in |
| `GET /admin/stats` | the gateway | admin |
| `DELETE /admin/stats` | the gateway: clears the statistics (e.g. before a load test) | admin |
| `GET /health` | the gateway | public |

Behind the gateway, services get the caller as `X-User-Id`, `X-User-Email` and `X-User-Role`
headers. The gateway drops any `X-User-*` headers the client sent, and doesn't pass the token
itself on (except to the auth service). Upstream CORS headers are dropped too; only the
gateway's CORS policy (`CORS_ORIGINS`) applies. Responses are passed through byte for byte, so
gzip-compressed tiles stay compressed.

Tokens are verified with the auth service's public keys (`/auth/jwks.json`), cached. A token
signed by a key the gateway hasn't seen makes it refetch the keys, at most every 30 seconds,
so key rotation needs no restart. Errors: 401 (`Missing bearer token`, `Invalid token`,
`Token expired`, `Unknown signing key`), 403 (`Admin role required`), 502/504 if a service is down
or slow.

## Usage statistics

Every request except CORS preflights is counted under its **endpoint template**, so
`/api/parcels/123` and `/api/parcels/456` are both `GET /api/parcels/{id}`, and tiles are
`/tiles/<source>/{z}/{x}/{y}`. Unknown paths fall into buckets (`/api/parcels/*`, `/tiles/*`,
`/*`) so random requests can't create unlimited rows.

Per method and endpoint: requests, counts by status class (2xx–5xx), `unauthorized` (401 + 403,
requests stopped by access control), and average and maximum latency in milliseconds, measured
in the gateway from receiving the request to having the full upstream response.

Each replica counts in memory and adds its counts to `gateway.endpoint_stats`
(`db/init/07_gateway.sql`) every `STATS_FLUSH_SECONDS` (default 5) with an upsert, so with
several replicas the table holds the total. `GET /admin/stats` flushes the replica answering
first; other replicas' last few seconds show up on their next flush.

```json
{
  "generated_at": "2026-12-06T21:10:00Z",
  "since": "2026-12-06T21:03:46Z",
  "total_requests": 76,
  "endpoints": [
    {"method": "GET", "endpoint": "/tiles/parcels/{z}/{x}/{y}", "requests": 13, "status_2xx": 13,
     "status_3xx": 0, "status_4xx": 0, "status_5xx": 0, "unauthorized": 0,
     "avg_ms": 53.9, "max_ms": 125.9, "first_seen": "…", "last_seen": "…"}
  ]
}
```

Admins also see these in the web app: panel → **Usage stats**.

## Configuration (environment)

| Variable | Default |
|----------|---------|
| `DATABASE_URL` | required (statistics) |
| `AUTH_URL`, `PARCEL_URL`, `PUBLIC_LAND_URL`, `TILES_URL` | `http://auth:8000`, `http://parcel:8000`, `http://public-land:8000`, `http://martin:3000` |
| `CORS_ORIGINS` | `http://localhost:5173` (`GATEWAY_CORS_ORIGINS` in `.env`) |
| `STATS_FLUSH_SECONDS` | `5` |

## Tests

The upstream services are replaced by an httpx `MockTransport`, and tokens are signed with a test
RSA key that the fake auth service publishes. Tests cover missing/invalid/expired/wrong-audience/
wrong-issuer tokens, unknown and rotated signing keys, path rewriting, identity headers (and that
spoofed ones are dropped), CORS, compressed tile pass-through, 502 on a dead upstream, admin-only
stats, per-endpoint counting, and the endpoint templates. Statistics go to a throwaway
`gateway_test` database.
