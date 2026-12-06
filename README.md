# BadgerLand Map

A Wisconsin land-ownership map for hunters: every parcel and owner in the state on one map, with
DNR, county forest and federal public land highlighted. Later phases add trail-camera photo
upload with ML species tagging (MegaDetector + SpeciesNet over Kafka), an owner-name classifier,
and Kubernetes deployment in the cloud. The course requirements and where each one stands are in
[docs/REQUIREMENTS.md](docs/REQUIREMENTS.md).

**Current state:** everything runs locally in Docker. A PostGIS database holds the statewide parcel
data (3.57M parcels), DNR managed lands and county boundaries. [Martin](https://maplibre.org/martin/)
serves them as vector tiles. FastAPI services handle accounts, owner search and public land, and a
MapLibre web map uses all of it through one API gateway that enforces JWT access control and records
per-endpoint usage statistics.

```text
                 ┌──────────────────────── docker compose ────────────────────────┐
 web map ──────► │ gateway :8080 ──► auth          accounts, JWTs (RS256)          │
 (Vite :5173)    │  JWT check   ──► parcel        owner/address search            │
                 │  usage stats ──► public-land   DNR properties, land nearby     │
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
| Tile server | `martin/` (config) | [Martin](https://maplibre.org/martin/) |
| Web map | `frontend/` | below |

```text
docker-compose.yml   postgis, martin, gateway and services (+ gdal tools for loading)
db/init/             SQL run on the first start of an empty database
scripts/             data inspection and loading (bash; use Git Bash on Windows)
data/raw/            downloaded datasets (gitignored)
frontend/            Vite + TypeScript + MapLibre GL JS web map
martin/              Martin tile server config
services/            gateway, auth, parcel, public-land (camera and ml-worker planned)
docs/                project requirements and status
infra/k8s/           Kubernetes manifests (later)
```

## Prerequisites

- Docker Desktop (running), with about 15 GB of free disk for the statewide data
- Node.js 20.19+ (for the frontend)
- A bash shell. On Windows, use Git Bash.

Everything runs locally. Nothing here uses cloud services.

## From a fresh clone to a working map

### 1. Configure and start the database, tile server and services

```bash
cp .env.example .env        # then change POSTGRES_PASSWORD
docker compose up -d
```

Check:

```bash
docker compose ps                      # every service "healthy" (martin "Up")
curl http://localhost:8080/health      # the gateway, the web app's only entry point
curl http://localhost:3000/catalog     # Martin's list of tile sources
```

On the first start, `db/init/*.sql` enables PostGIS and creates the tables. Martin publishes every
table with a geometry column in the `public` schema automatically.

The services also listen on debug ports bound to localhost (parcel 8001, public-land 8002, auth
8003, Martin 3000), each with interactive API docs at `/docs`. The web app only uses the gateway, and
in a deployment only the gateway would be exposed.

**Database created before a newer `db/init` file existed?** Init files only run on an empty volume.
Apply new ones by hand, e.g. `source scripts/lib.sh && psql_db -f /dev/stdin < db/init/06_auth.sql`
(all of them are safe to re-run).

### 2. Download the data into `data/raw/`

1. **Statewide parcels (V12):** <https://www.sco.wisc.edu/parcels/data>.
   Under "V12 Statewide Parcel Data", click **V12 Parcels (v10.3.gdb uncompressed)** (about 1.6 GB).
   Do not use the "compressed" one: GDAL can't read Esri-compressed geodatabases.
   Extract it into `data/raw/`, so you end up with
   `data/raw/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed.gdb`.
   (A single county from "Download V12 Parcel Data by County" also works and loads in about a minute.)
2. **DNR Managed Land Parcels:** go to <https://data-wi-dnr.opendata.arcgis.com>, search "DNR Managed Land Parcels"
   (not "DNR Managed Properties", which is a merged, less detailed version), then **Download → Shapefile**.
   Put the files in `data/raw/DNR_Managed_Land_Parcels/`. On the same page, the **Data Dictionary** link
   explains the codes (summarized under "DNR field mapping" below).
3. **County Boundaries 24K:** on the same portal, search "County Boundaries 24K", then **Download → Shapefile**.
   Put the files in `data/raw/County_Boundaries_24k/`. These draw county lines and hide everything outside
   Wisconsin. Avoid "generalized" or 1:500K versions: they're too coarse to line up with parcels.

Downloads can also stay zipped: the scripts read `.zip` files directly.

### 3. Inspect, then load

Always inspect a new download first to see its layers, fields, feature count and coordinate system:

```bash
scripts/inspect.sh data/raw/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed.gdb
```

Load parcels. Statewide (3.57 million parcels) took about 9 minutes on a 14-core laptop:

```bash
scripts/load-parcels.sh data/raw/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed.gdb
```

The loader also builds `public.parcel_labels`, one point per parcel with the owner's name, which the
map uses for owner labels (about 2 minutes statewide). Each name goes at the point farthest from the
parcel's edges, so odd-shaped parcels get it in their roomiest part. For a database loaded before that existed, build
it without reloading:

```bash
docker compose exec -T postgis sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < db/init/08_parcel_labels.sql
docker compose exec postgis sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT api.refresh_parcel_labels()"'
docker compose restart martin
```

To load one county from the statewide file (about 3 minutes, handy for testing):

```bash
PARCEL_WHERE="CONAME='VILAS'" scripts/load-parcels.sh data/raw/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed.gdb
```

Load DNR managed land (82,492 parcels, about 30 seconds):

```bash
scripts/load-dnr-land.sh data/raw/DNR_Managed_Land_Parcels/DNR_Managed_Land_Parcels.shp
```

Load county boundaries and build the outside-Wisconsin mask (about 10 seconds):

```bash
scripts/load-counties.sh data/raw/County_Boundaries_24k/County_Boundaries_24K.shp
```

Each loader:

1. imports the file into a `staging` table with `ogr2ogr` (run from the GDAL Docker image, so you
   don't need GDAL installed), reprojecting to EPSG:4326 and converting curved edges to straight segments,
2. maps the columns into the real table, repairing invalid geometries and replacing all existing rows,
3. prints row counts, drops the staging table, and restarts Martin so it serves the new data.

The parcel loader also writes `frontend/public/counties.json` (county bounding boxes for the map's
"Jump to county" menu). To regenerate it on its own, run `scripts/export-county-index.sh`.

Loaders are safe to re-run.

Expected result for V12 statewide: 3,574,646 source rows, 3,574,644 loaded (2 have no geometry),
about 173,500 flagged likely public, and 72 counties. The database ends up at about 2.2 GB.

### 4. Run the web map

The frontend runs outside Docker (a plain Vite dev server):

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173> and **create an account** on the sign-in screen (the map and every API
need a signed-in user). To make yourself an admin, which adds a **Usage stats** button to the panel:

```bash
docker compose exec auth python -m app.manage promote you@example.com   # then sign out and back in
```

Or create an admin that signs in with a username instead of an email (local use; pick a strong
password on a public server):

```bash
echo 'admin123' | docker compose exec -T auth python -m app.manage create-admin admin --password-stdin
```

The map fits to the loaded parcels and is locked to Wisconsin: you can't pan or zoom out past the state. Parcel outlines appear at zoom 13
and above, and owner names are written on the parcels from zoom 14 (turn them off under **Basemap**). Click a parcel for owner, acreage, parcel ID, county and the public/private flag.

Getting around:

- **Search** (on Enter, never per keystroke) finds three kinds of results side by side:
  - **Public land**: DNR properties by name (`northern highland`), from the public-land service.
    Picking one zooms to it and outlines the whole property in orange.
  - **Parcels** by owner name, site address or parcel ID, in any word order (`smith john`,
    `123 main st`), from the parcel service. Picking one zooms to it, outlines it and opens its popup.
  - **Places**: towns, lakes and roads in Wisconsin, via OpenStreetMap's free Nominatim geocoder.

  Or paste coordinates such as `45.95, -89.52`, `45.95N 89.52W` or `-89.52 45.95` to drop a pin.
- **Public land nearby**: DNR properties around the map center, nearest first, within 5–50 miles,
  optionally only land open to hunting, fishing or trapping. Each result shows the distance and the
  acres open to that activity; click one to zoom to and outline it.
- **Jump to county** menu.
- **View buttons** (top right, under zoom): **reset** (house icon; back to all of Wisconsin, flat and
  north-up, and clears the popup and search pin), **rotate** left/right 15°, **3D/2D** tilt toggle, and a
  **compass** that shows north and straightens the map when clicked. Mouse and touch gestures no longer
  rotate or tilt the map, so it can't end up at an odd angle by accident.
- **My location** and **fullscreen** buttons (top right).
- The URL keeps the current view (`#zoom/lat/lon`), so reloads stay put and links can be shared.
- Bottom right shows the cursor's lat/lon. Click it to copy the last clicked point.
- At low zoom, click the "Parcels show at zoom 13+" hint to zoom in.
- **Account**: shows who's signed in; **Sign out**; for admins, **Usage stats** (requests, errors,
  denied requests and latency for every endpoint).

If the gateway isn't on `localhost:8080`, copy `frontend/.env.example` to `frontend/.env.local` and set
`VITE_API_URL`.

## API

Everything goes through the gateway at `http://localhost:8080`. Sign in once, then send the token as
`Authorization: Bearer <token>`. Full reference: each service's README (linked above) and its
interactive docs at `/docs` on its debug port.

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

### Use case: usage statistics (admin)

```bash
docker compose exec auth python -m app.manage promote hunter@example.com
TOKEN=...   # sign in again: the new role is in tokens issued from now on
curl -s $API/admin/stats -H "Authorization: Bearer $TOKEN"
#    -> per endpoint: requests, 2xx/3xx/4xx/5xx, unauthorized (401/403), avg_ms, max_ms
curl -s -X DELETE $API/admin/stats -H "Authorization: Bearer $TOKEN"   # reset, e.g. before a load test
```

## Data model

All geometry is stored as `MultiPolygon` in EPSG:4326 with a GiST index. The source parcel data is in
EPSG:3071 (NAD83(HARN) / Wisconsin Transverse Mercator) and is reprojected on load.

### Parcel field mapping (`public.parcels`)

Source: V12 Statewide Parcel database, layer `V1200_WisconsinParcels_2026`. Mapping is in
[scripts/sql/parcels_from_staging.sql](scripts/sql/parcels_from_staging.sql).

| Column          | V12 field     | Notes |
|-----------------|---------------|-------|
| `id`            | (generated)   | Primary key |
| `state_id`      | `STATEID`     | Statewide unique parcel ID |
| `parcel_id`     | `PARCELID`    | County's parcel ID |
| `owner_name_1`  | `OWNERNME1`   | Primary owner (indexed) |
| `owner_name_2`  | `OWNERNME2`   | Secondary owner |
| `site_address`  | `SITEADRESS`  | Physical address |
| `place_name`    | `PLACENAME`   | Municipality |
| `prop_class`    | `PROPCLASS`   | Property class (1 residential … 7 other) |
| `aux_class`     | `AUXCLASS`    | Auxiliary class: X1 federal, X2 state, X3 county, X4 other exempt, W* forest crop/MFL |
| `gis_acres`     | `GISACRES`    | Acres computed from geometry |
| `county_name`   | `CONAME`      | County, upper case (indexed) |
| `tax_roll_year` | `TAXROLLYEAR` | |
| `likely_public` | (generated)   | Rule-based flag, see below |
| `geom`          | `Shape`       | Reprojected 3071 → 4326 |

Source data quirks handled by the loader:

- Some parcels have true curves (Esri arcs). They are converted to straight segments (`-nlt CONVERT_TO_LINEAR`).
- Self-intersecting or otherwise invalid polygons are repaired with `ST_MakeValid`.
- One parcel has `CONAME = 'MENOMONIE'` (a city, not a county). It is kept, but it is left out of the county menu.

Not loaded (available in the source if needed later): tax-parcel ID, mailing address, address parts,
ZIP, school district, assessed/fair-market values, taxes, assessed/deeded acres, load date, source FIPS.

### `likely_public` (placeholder)

A stored generated column. It is `true` when either owner name matches `STATE OF WISCONSIN`,
`WISCONSIN STATE OF`, `WISCONSIN DNR`, `COUNTY`, `UNITED STATES`, `US GOVERNMENT`/`U S GOVERNMENT`,
`USA`/`U S A`, `TOWN OF`, `CITY OF` or `VILLAGE OF`, **unless** the name contains `IN TRUST`,
`INDIAN`, `TRIBE`, `TRIBAL` or `BAND OF`. Tribal trust land is federally held but not open to the public.
A trained owner-name classifier (public / private / corporate / tribal) will replace this.

Checked against the official exempt codes on Vilas County, the rules flag about 94% of federal (X1)
and 98% of state (X2) parcels. Most of the misses are tribal trust land, which is correctly excluded.

### DNR field mapping (`public.dnr_public_land`)

Source: DNR Managed Land Parcels shapefile, in EPSG:3071. Shapefile field names are cut to 10 characters.
Mapping is in [scripts/sql/dnr_from_staging.sql](scripts/sql/dnr_from_staging.sql). Code meanings come from
DNR's data dictionary ("DNR Managed Lands Parcels—With Property Names", updated 1/25/2022). The source
excludes closed easements.

| Column           | Source field | Notes |
|------------------|--------------|-------|
| `id`             | (generated)  | Primary key |
| `prop_name`      | `PROP_NAME`  | Local property name, e.g. "Northern Highland State Forest" (indexed) |
| `prop_code`      | `PROP_CODE`  | Acquisition project code (801 distinct) |
| `prop_name_code` | `PROP_NAME_` | `PROP_NAME_CODE`: property code with a local-name suffix |
| `trans_cont`     | `TRANS_CONT` | Transaction control number; 999999 = private inholding |
| `trans_type`     | `TRANS_TYPE` | 1 fee simple (DNR owned), 2 easement on private land, 5 lease (public hunting ground), 7 lease (other), 9 lease (aids payment) |
| `ease_use_code`  | `EASE_USE_C` | Public-use code, decoded into the four `*_allowed` columns |
| `function_code`  | `FUNCTION_M` | Program that funded it: WM wildlife, FM fisheries, WR rivers, NA natural areas, NF/SF northern/southern forests, PR parks, ZZ admin |
| `admin_code`     | `ADMIN_CODE` | Program that administers it (same codes) |
| `gis_acres`      | `GIS_ACRES`  | Computed from geometry |
| `deed_acres`     | `DEED_ACRES` | Acres per the deed (the legal figure) |
| `interest_type`  | (generated)  | Text label for `trans_type` |
| `passive_use_allowed`, `fishing_allowed`, `hunting_allowed`, `trapping_allowed` | (generated) | Decoded from `ease_use_code` |
| `geom`           | (shape)      | Reprojected 3071 → 4326 |

`PROP_NAM_1` is not loaded because it is identical to `PROP_NAME` in every row.

**Decoding `EASE_USE_CODE`.** The four digits are, in order: passive use, fishing, hunting, trapping, where
1 = open and 2 = closed. That reading matches all 10 codes the dictionary lists. For example, 1111 = open to
all, 1122 = passive use and fishing only, 2212 = hunting only. The data also contains `2112` (122 parcels),
which the dictionary doesn't list. By the same rule it means hunting and fishing only. The loader prints any
code that doesn't fit the pattern; currently there are none.

On the map, DNR land is **green where hunting is allowed and blue where it isn't**. About 5,500 parcels
(≈38,000 acres, mostly easements) are closed to hunting. Seasons and property-specific rules still apply.

`public.dnr_public_land_overview` is rebuilt on every DNR load. It merges DNR land per property, interest
type and hunting access, with outlines simplified to about 50 m (about 1,200 shapes). The map draws it below zoom 10 instead of the
82k individual parcels, which keeps state-wide tiles around 25 KB instead of 500 KB.

`api.dnr_properties` is also rebuilt on every DNR load: one row per property (1,395) with acres by
interest type and by activity, a bounding box and a merged outline. The public-land service reads it.
It is in the `api` schema so Martin doesn't publish it as tiles. See
[services/public-land/README.md](services/public-land/README.md).

### Counties and the Wisconsin mask

`public.counties` comes from DNR County Boundaries 24K: `county_name` (`COUNTY_NAM`), `county_fips`
(`COUNTY_FIP`, zero-padded to 3 digits), `dnr_code` (`DNR_CNTY_C`) and `dnr_region` (`DNR_REGION`), with 72 rows.
`public.wisconsin_mask` is a single polygon: a box around the region with the state cut out, islands included.
The map fills it opaque so only Wisconsin shows, and draws its edge as the state border. The mask sits below
the parcel and DNR layers, so the few shoreline parcels that extend a few metres past the 24K county lines
(about 0.1%) stay visible.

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
