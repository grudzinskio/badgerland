# Development notes

## Repository layout

```text
docker-compose.yml   postgis, martin, gateway and services (+ gdal tools for loading)
docker-compose.prod.yml  production overlay: Caddy web server + HTTPS, ports closed (docs/DEPLOY.md)
db/init/             SQL run on the first start of an empty database
scripts/             data loading, plus deploy/dump/restore and AWS instance control (bash; Git Bash on Windows)
loadtest/            Locust load test and performance report
data/raw/            downloaded datasets (gitignored)
frontend/            Vite + TypeScript + MapLibre GL JS web map
martin/              Martin tile server config
services/            gateway, auth, parcel, public-land (camera and ml-worker planned)
docs/                project requirements and status, AWS deployment
infra/k8s/           Kubernetes manifests (later)
```

## Services and debug ports

The services also listen on debug ports bound to localhost (parcel 8001, public-land 8002, auth
8003, Martin 3000), each with interactive API docs at `/docs`. The web app only uses the gateway
(8080), and in the [AWS deployment](DEPLOY.md) only the web server's ports 80 and 443 are open.

On the first start, `db/init/*.sql` enables PostGIS and creates the tables. Martin publishes every
table with a geometry column in the `public` schema automatically.

**Database created before a newer `db/init` file existed?** Init files only run on an empty volume.
Apply new ones by hand, e.g. `source scripts/lib.sh && psql_db -f /dev/stdin < db/init/06_auth.sql`
(all of them are safe to re-run).

## Useful commands

```bash
docker compose up -d                 # start everything
docker compose up -d --build gateway # rebuild a service after code changes (auth, parcel, public-land, gateway)
# Tests: each runs in its service's container against a throwaway database
docker compose run --rm gateway pytest
docker compose run --rm auth pytest
docker compose run --rm parcel pytest
docker compose run --rm public-land pytest
docker compose exec auth python -m app.manage promote you@example.com   # make an admin
docker compose down                  # stop (data is kept in the pgdata volume)
docker compose down -v               # stop AND delete the database volume
docker compose logs -f martin
docker compose exec postgis sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'   # SQL shell
```
