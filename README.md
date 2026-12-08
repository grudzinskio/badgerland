# BadgerLand Map

A Wisconsin land-ownership map for hunters: every parcel and owner in the state on one map, with
DNR, county forest and federal public land highlighted, owner names on the parcels, search for
owners, addresses and public land near you, and trail cameras: place your cameras on the map, upload
their photos, and see which animals came by.

It is a set of microservices. A PostGIS database holds the statewide parcel data (3.57M parcels),
DNR managed lands and county boundaries. [Martin](https://maplibre.org/martin/) serves them as vector
tiles. FastAPI services handle accounts, owner search, public land and trail cameras (a
machine-learning service that identifies animals in their photos with Amazon Rekognition). A MapLibre web map uses all of
it through one API gateway that enforces JWT access control, rate-limits callers and records
per-endpoint usage statistics. Everything runs in Docker, locally or on AWS
([docs/DEPLOY.md](docs/DEPLOY.md)).

```text
                 ┌──────────────────────── docker compose ────────────────────────┐
 web map ──────► │ gateway :8080 ──► auth          accounts, JWTs (RS256)          │
 (Vite :5173)    │  JWT check   ──► parcel        owner/address search            │
                 │  usage stats ──► public-land   DNR properties, land nearby     │
                 │              ──► wildlife      trail cams, animals in photos ──┼──► Amazon Rekognition
                 │              ──► martin        vector tiles                    │
                 │                      └──────────► PostGIS ◄──────────┘          │
                 └─────────────────────────────────────────────────────────────────┘
```

| Component | Folder | Docs |
|-----------|--------|------|
| API gateway | `services/gateway` | [README](services/gateway/README.md) |
| Auth service | `services/auth` | [README](services/auth/README.md) |
| Parcel service | `services/parcel` | [README](services/parcel/README.md) |
| Public-land service | `services/public-land` | [README](services/public-land/README.md) |
| Wildlife (ML) service | `services/wildlife` | [README](services/wildlife/README.md) |
| Tile server | `martin/` (config) | [Martin](https://maplibre.org/martin/) |
| Web map | `frontend/` | [Using the map](docs/USING-THE-MAP.md) |

More: [using the map](docs/USING-THE-MAP.md) (with screenshots) · [data and loading](docs/DATA.md) ·
[development](docs/DEVELOPMENT.md) · [AWS deployment](docs/DEPLOY.md) ·
[load test and performance](loadtest/README.md)

![Owner names on parcels, with the side panel](docs/images/03-owner-names.png)

## Project requirements

| Requirement | How |
|-------------|-----|
| Services with multiple endpoints, used over REST | Four FastAPI services and Martin behind one gateway; the web map uses only the REST API ([API](#api)) |
| Containerized, on a cloud platform | Docker Compose on an AWS EC2 instance, behind Caddy with HTTPS ([docs/DEPLOY.md](docs/DEPLOY.md)) |
| Access control | JWT sign-in; the gateway checks every request and requires the admin role for `/admin/*` |
| Usage statistics on an admin endpoint | The gateway records every request per endpoint; `GET /admin/stats` |
| Storage system | PostGIS in a container ([docs/DATA.md](docs/DATA.md)) |
| Machine learning | The [wildlife service](services/wildlife/README.md) identifies animals in trail-camera photos with Amazon Rekognition |
| Testing and monitoring | pytest in every service, a [Locust load test](loadtest/README.md), the usage statistics and health checks |

## Installation

You need Docker Desktop (running) with about 15 GB of free disk, Node.js 20.19+, and a bash shell
(Git Bash on Windows).

### 1. Start the database, tile server and services

```bash
cp .env.example .env        # then change POSTGRES_PASSWORD
docker compose up -d
curl http://localhost:8080/health      # the gateway: {"status":"ok",...}
```

### 2. Download the data into `data/raw/`

- **Statewide parcels:** <https://www.sco.wisc.edu/parcels/data>, "V12 Parcels (v10.3.gdb **uncompressed**)".
- **DNR Managed Land Parcels** and **County Boundaries 24K:** <https://data-wi-dnr.opendata.arcgis.com>,
  Download → Shapefile.

Exact file choices and folder names: [docs/DATA.md](docs/DATA.md#downloading). Zipped downloads work too.

### 3. Load it

```bash
scripts/load-parcels.sh data/raw/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed.gdb
scripts/load-dnr-land.sh data/raw/DNR_Managed_Land_Parcels/DNR_Managed_Land_Parcels.shp
scripts/load-counties.sh data/raw/County_Boundaries_24k/County_Boundaries_24K.shp
```

Statewide parcels take about 10–15 minutes; DNR land and counties under a minute. The loaders are safe to re-run.

### 4. Run the web map

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173> and create an account on the sign-in screen. To get an admin account,
which can see usage statistics:

```bash
docker compose exec -it auth python -m app.manage create-admin admin   # asks for a password
```

## API

Everything goes through the gateway at `http://localhost:8080`. Sign in once, then send the token as
`Authorization: Bearer <token>`. Full reference: each service's README (linked above) and its
interactive docs at `/docs` on its debug port ([docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)).

| Endpoint (via the gateway) | Access | Purpose |
|----------------------------|--------|---------|
| `POST /auth/register`, `POST /auth/login` | public | Create an account; get a token |
| `GET /auth/me` | signed in | Who am I |
| `GET /api/parcels/search?q=&county=&limit=` | signed in | Parcels by owner, address or parcel ID |
| `GET /api/parcels/at?lon=&lat=` | signed in | Parcel at a point |
| `GET /api/parcels/{id}?geometry=true` | signed in | One parcel, optionally with its outline |
| `GET /api/public-land/properties/search?q=` | signed in | DNR properties by name |
| `GET /api/public-land/properties/nearby?lon=&lat=&radius_km=&activity=` | signed in | Public land near a point, nearest first |
| `GET /api/public-land/properties/{id}` | signed in | One property: acres by ownership type and activity |
| `GET /api/public-land/land/at?lon=&lat=` | signed in | DNR land at a point and what the public may do there |
| `GET /api/wildlife/cameras`, `POST /api/wildlife/cameras` | signed in | Your trail cameras; place one (`name`, `lon`, `lat`) |
| `PATCH /api/wildlife/cameras/{id}`, `DELETE …` | signed in | Rename or move a camera; remove it with its photos |
| `POST /api/wildlife/cameras/{id}/photos` (body: JPEG/PNG) | signed in | Upload a photo: animals identified by Amazon Rekognition, saved with the camera |
| `GET /api/wildlife/cameras/{id}/photos`, `GET /api/wildlife/photos/{id}/image` | signed in | A camera's photos and their animals; one photo's image |
| `POST /api/wildlife/identify` (body: JPEG/PNG) | signed in | Animals in one photo, without saving it |
| `GET /tiles/{source}/{z}/{x}/{y}` | signed in | Vector tiles (`parcels`, `dnr_public_land`, `counties`, …) |
| `GET /admin/stats`, `DELETE /admin/stats` | admin | Usage statistics per endpoint; reset them |
| `GET /auth/users`, `PATCH /auth/users/{id}` | admin | List accounts; change a role |

The gateway rate-limits every caller (per user for the APIs and tiles, per IP and per account for
sign-in) and answers **429** with `Retry-After` when a limit is hit; see
[gateway rate limits](services/gateway/README.md#rate-limits).

### Use case: "Who owns this land, and where can I hunt nearby?"

```bash
API=http://localhost:8080

# 1. Create an account and sign in
curl -s -X POST $API/auth/register -H 'Content-Type: application/json' \
  -d '{"email": "hunter@example.com", "password": "a long password"}'
TOKEN=$(curl -s -X POST $API/auth/login -H 'Content-Type: application/json' \
  -d '{"email": "hunter@example.com", "password": "a long password"}' | python -c "import sys, json; print(json.load(sys.stdin)['access_token'])")

# Without the token, the API refuses: 401 {"detail": "Missing bearer token"}
curl -s "$API/api/parcels/at?lon=-89.58&lat=46.054"

# 2. Who owns the land at this spot near Boulder Junction?
curl -s "$API/api/parcels/at?lon=-89.58&lat=46.054" -H "Authorization: Bearer $TOKEN"

# 3. Is it DNR land, and can I hunt it?
curl -s "$API/api/public-land/land/at?lon=-89.58&lat=46.054" -H "Authorization: Bearer $TOKEN"
#    -> Northern Highland State Forest, DNR owned, hunting/fishing/trapping allowed

# 4. Public hunting land within 25 km of Rhinelander, nearest first
curl -s "$API/api/public-land/properties/nearby?lon=-89.41&lat=45.64&radius_km=25&activity=hunting" \
  -H "Authorization: Bearer $TOKEN"

# 5. Find a landowner to ask permission: search by owner name in one county
curl -s "$API/api/parcels/search?q=smith&county=vilas&limit=5" -H "Authorization: Bearer $TOKEN"
```

### Use case: "What walked past my trail camera?"

```bash
# 1. Put the camera on the map where it hangs
curl -s -X POST "$API/api/wildlife/cameras" -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"name": "Ridge stand", "lon": -89.61, "lat": 46.04}'
#    -> {"id": 1, "name": "Ridge stand", "photo_count": 0, ...}

# 2. Upload a photo from its SD card: Rekognition finds the animals, and it's saved with the camera
curl -s -X POST "$API/api/wildlife/cameras/1/photos" -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: image/jpeg' --data-binary @IMG_0042.JPG
#    -> {"id": 7, "animals": [{"name": "Deer", "confidence": 98.6, "count": 1, "boxes": [...]}], ...}

# 3. Later: the camera's photos and what was in each
curl -s "$API/api/wildlife/cameras/1/photos" -H "Authorization: Bearer $TOKEN"
```

This needs AWS credentials where the service runs: on the AWS deployment, the instance's IAM role
([docs/DEPLOY.md](docs/DEPLOY.md)). Without them it answers 503.

### Use case: usage statistics (admin)

```bash
docker compose exec auth python -m app.manage promote hunter@example.com
TOKEN=...   # sign in again: the new role is in tokens issued from now on
curl -s $API/admin/stats -H "Authorization: Bearer $TOKEN"
#    -> per endpoint: requests, 2xx/3xx/4xx/5xx, unauthorized (401/403), avg_ms, max_ms
curl -s -X DELETE $API/admin/stats -H "Authorization: Bearer $TOKEN"   # reset, e.g. before a load test
```
