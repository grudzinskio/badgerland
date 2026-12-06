# Public-land service

A read-only API over Wisconsin DNR managed land (`public.dnr_public_land`, 82k parcels in about 1,400
properties): search properties by name, summarize a property, find public land near a point (optionally
only land open to hunting, fishing or trapping), and say what the public may do at a point.
Python 3.13, FastAPI, psycopg 3 with an async connection pool. Same layout as the
[parcel service](../parcel/README.md).

```bash
docker compose up -d public-land             # from the repo root; http://localhost:8002
docker compose up -d --build public-land     # after code changes
docker compose run --rm public-land pytest   # tests
```

Interactive API docs: <http://localhost:8002/docs>.

## Endpoints

| Method and path | What it does |
|-----------------|--------------|
| `GET /health` | `{"status":"ok","database":"ok"}`, or 503 if the database is unreachable. |
| `GET /properties/search?q=&limit=` | Properties whose name contains every word of `q` (any order, any case). Names starting with the first word come first, then larger properties. |
| `GET /properties/nearby?lon=&lat=&radius_km=&activity=&limit=` | Properties with land within `radius_km` (default 25, max 100), nearest first. `activity` (`hunting`, `fishing`, `trapping`, `passive_use`) keeps only land open to it. `distance_km` is to the nearest qualifying parcel of the property, 0 if the point is inside it. |
| `GET /properties/{id}?geometry=true` | One property: acres by interest type (owned, easement, leased hunting ground, other lease) and by activity; `geometry=true` adds the merged outline (simplified to about 10 m) as GeoJSON. 404 if missing. |
| `GET /land/at?lon=&lat=` | DNR parcels at the point, each with its property, interest type and the four access flags. |

A property's `id` is DNR's `PROP_NAME_CODE` (the `prop_name_code` property in the `dnr_public_land`
vector tiles). Each code has exactly one name; a few generic names such as "Extensive WL Habitat" are
shared by several codes, so they appear as separate properties.

Access flags come from DNR's `EASE_USE_CODE` (see the root README, "DNR field mapping").
Seasons, closures and property-specific rules still apply; this is not legal advice on where you may hunt.

## Data: `api.dnr_properties`

Searching and summarizing would otherwise aggregate 82k parcels per request, so
`db/init/05_dnr_properties.sql` defines a per-property table, `api.dnr_properties`, and
`api.refresh_dnr_properties()` to rebuild it from `public.dnr_public_land` (about 30 s statewide).
`scripts/load-dnr-land.sh` calls it after every load. It lives in the `api` schema because Martin
publishes every geometry table in `public` as tiles; `api` is for tables only services read.

**A database loaded before this service existed** needs it once:

```bash
source scripts/lib.sh
psql_db -q -f /dev/stdin < db/init/05_dnr_properties.sql
psql_db -c "SELECT api.refresh_dnr_properties()"
```

Nearby search runs against the individual DNR parcels (GiST-indexed bounding-box prefilter, then
geography distance), so access rules are applied per parcel. It takes about 0.3 s at 25 km and
0.9 s at 100 km on the statewide data.

## Configuration (environment)

| Variable | Default | Set in compose |
|----------|---------|----------------|
| `DATABASE_URL` | required | built from `.env` |
| `CORS_ORIGINS` | `http://localhost:5173` | `PUBLIC_LAND_CORS_ORIGINS` in `.env` (comma-separated) |
| `DB_POOL_MAX` | `10` | |
| `DB_STATEMENT_TIMEOUT_MS` | `5000` | |

The host port is `PUBLIC_LAND_PORT` in `.env` (default 8002, bound to 127.0.0.1).

## Tests

`tests/conftest.py` creates a throwaway `public_land_test` database, applies `db/init/*.sql`, inserts
a few made-up DNR parcels, builds `api.dnr_properties` with the real refresh function, and drops the
database afterwards. The real data is never read or changed.
