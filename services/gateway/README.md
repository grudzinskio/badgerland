# API gateway

The web app's single entry point (http://localhost:8080). It:

1. **routes** requests to the services and the tile server,
2. **enforces access control**: a valid JWT from the [auth service](../auth/README.md) for the APIs and
   tiles, and the `admin` role for admin endpoints,
3. **rate-limits** callers so one user, one IP, or everyone together can't overload the server
   (or run up the cloud bill),
4. **records usage statistics for every endpoint**, which admins read at `GET /admin/stats`.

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
| `/api/wildlife/*` | wildlife service `/*` (photo uploads up to `PHOTO_MAX_BYTES`) | signed in |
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

## Rate limits

Token buckets in memory (`app/ratelimit.py`). A request over a limit gets **429** with a
`Retry-After` header and isn't forwarded. Defaults:

| Limit | Applies to | Keyed by | Sustained | Burst |
|-------|-----------|----------|-----------|-------|
| `tiles` | `/tiles/*` | user | 1200/min | 400 |
| `api` | `/api/*` (except photo uploads), `/admin/*` | user | 120/min | 40 |
| `global` | `/api/*` (except photo uploads) and `/tiles/*` together | everyone | 6000/min | 2000 |
| `login-ip` | `POST /auth/login` | client IP | 30/min | 30 |
| `login-account` | `POST /auth/login` | the email/username tried | 5/min | 5 |
| `register-ip` | `POST /auth/register` | client IP | 20/hour | 20 |
| `auth-other` | other `/auth/*` | client IP | 120/min | 60 |
| `photos` | photo uploads: `POST /api/wildlife/identify` and `/api/wildlife/cameras/{id}/photos` (each a paid Rekognition call) | user | 6/min | 10 |
| `photos-global` | photo uploads | everyone | 30/min | 30 |

The per-user limits are well above what the map needs (a screen of map is about 60 tiles), and
the per-account login limit stops password guessing. Request bodies over `MAX_BODY_BYTES`
(64 KB) get **413**.

Each gateway worker has its own buckets, so with N workers a client can get up to N times a
limit. The client IP is the TCP peer, unless `TRUSTED_PROXY_HOPS` is set: behind one reverse
proxy (Caddy in production) set it to 1, and the gateway takes the address that proxy added to
`X-Forwarded-For`, which the client can't forge.

## Usage statistics

Every request except CORS preflights is counted under its **endpoint template**, so
`/api/parcels/123` and `/api/parcels/456` are both `GET /api/parcels/{id}`, and tiles are
`/tiles/<source>/{z}/{x}/{y}`. Unknown paths fall into buckets (`/api/parcels/*`, `/tiles/*`,
`/*`) so random requests can't create unlimited rows.

Per method and endpoint: requests, counts by status class (2xx–5xx), `unauthorized` (401 + 403,
requests stopped by access control), `rate_limited` (429), and average and maximum latency in milliseconds, measured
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
     "status_3xx": 0, "status_4xx": 0, "status_5xx": 0, "unauthorized": 0, "rate_limited": 0,
     "avg_ms": 53.9, "max_ms": 125.9, "first_seen": "…", "last_seen": "…"}
  ]
}
```

Admins also see these in the web app: panel → **Usage stats**.

## Configuration (environment)

| Variable | Default |
|----------|---------|
| `DATABASE_URL` | required (statistics) |
| `AUTH_URL`, `PARCEL_URL`, `PUBLIC_LAND_URL`, `WILDLIFE_URL`, `TILES_URL` | `http://auth:8000`, `http://parcel:8000`, `http://public-land:8000`, `http://wildlife:8000`, `http://martin:3000` |
| `CORS_ORIGINS` | `http://localhost:5173` (`GATEWAY_CORS_ORIGINS` in `.env`) |
| `STATS_FLUSH_SECONDS` | `5` |
| `RATE_LIMIT_ENABLED` | `true` |
| `RATE_LIMIT_SCALE` | `1` (multiplies every limit; e.g. `10` for a load test) |
| `TRUSTED_PROXY_HOPS` | `0` (`1` behind Caddy) |
| `MAX_BODY_BYTES` | `65536` |
| `PHOTO_MAX_BYTES` | `5242880` (5 MB, Rekognition's limit) |

## Tests

The upstream services are replaced by an httpx `MockTransport`, and tokens are signed with a test
RSA key that the fake auth service publishes. Tests cover missing/invalid/expired/wrong-audience/
wrong-issuer tokens, unknown and rotated signing keys, path rewriting, identity headers (and that
spoofed ones are dropped), CORS, compressed tile pass-through, 502 on a dead upstream, admin-only
stats, per-endpoint counting, the endpoint templates, and the rate limits (bursts and refill,
per-account login limits, `X-Forwarded-For` spoofing, 413 on large bodies). Rate limits are
scaled up 1000x for the other tests; `tests/test_ratelimit.py` uses the real ones. Statistics go to a throwaway
`gateway_test` database.
