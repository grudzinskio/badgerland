# Parcel service

A small read-only API over `public.parcels` (V12 statewide parcels in PostGIS): search by owner,
address or parcel ID, find the parcel at a point, and fetch one parcel's details.
Python 3.13, FastAPI, psycopg 3 with an async connection pool.

```bash
docker compose up -d parcel             # from the repo root; http://localhost:8001
docker compose up -d --build parcel     # after code changes
docker compose run --rm parcel pytest   # tests
docker compose logs -f parcel
```

Interactive API docs: <http://localhost:8001/docs>.

## Endpoints

| Method and path | What it does |
|-----------------|--------------|
| `GET /health` | `{"status":"ok","database":"ok"}`, or 503 if the database is unreachable. |
| `GET /parcels/search?q=&county=&limit=` | Parcels whose owner names, site address or parcel ID contain **every** word of `q`, in any order. `q` needs a word of 3+ characters. `county` (optional, any case) limits to one county. `limit` 1–100, default 20; `has_more` says whether more matched. Owners that start with the first word sort first. |
| `GET /parcels/at?lon=&lat=` | Parcels containing the point (usually one). |
| `GET /parcels/{id}?geometry=true` | One parcel with municipality, property class, aux class and tax roll year; `geometry=true` adds the outline as GeoJSON. 404 if missing. |

Every parcel in a response has `center` (`[lon, lat]`, a point inside the parcel) and `bbox`
(`[west, south, east, north]`), so a client can zoom to it. `id` is the same `id` as in the
Martin vector tiles, so the map can highlight a result.

## How search stays fast

`db/init/02_parcels.sql` defines `parcel_search_text(owner_name_1, owner_name_2, site_address,
parcel_id)`, an upper-cased concatenation of those columns, and a `pg_trgm` GIN index on it
(`parcels_search_trgm`). Each search word becomes `parcel_search_text(...) LIKE '%WORD%'`, which
that index answers. On the 3.57M statewide parcels a two-word search takes about 10 ms in the
database. Very common words (`county`) match hundreds of thousands of rows and take a couple of
seconds; queries are capped by a statement timeout.

It is a function rather than a stored column because Martin publishes every column of a table in
its tiles. The index is rebuilt by `scripts/load-parcels.sh` (about 2.5 minutes statewide).
**A database loaded before this service existed** needs the function and index once: rerun
`scripts/load-parcels.sh`, or apply `db/init/01_extensions.sql` and `db/init/02_parcels.sql` with psql.

## Configuration (environment)

| Variable | Default | Set in compose |
|----------|---------|----------------|
| `DATABASE_URL` | required | built from `.env` |
| `CORS_ORIGINS` | `http://localhost:5173` | `PARCEL_CORS_ORIGINS` in `.env` (comma-separated) |
| `DB_POOL_MAX` | `10` | |
| `DB_STATEMENT_TIMEOUT_MS` | `5000` | |

The host port is `PARCEL_PORT` in `.env` (default 8001, bound to 127.0.0.1).

## Tests

`tests/conftest.py` creates a throwaway `parcel_test` database on the same PostGIS server,
applies `db/init/*.sql` (mounted at `/app/db-init`), inserts a handful of made-up parcels, runs
the API against it, and drops it afterwards. The real data is never read or changed.
