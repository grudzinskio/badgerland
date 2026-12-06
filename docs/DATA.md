# Data: sources, loading and the data model

How the datasets are downloaded and loaded, and what ends up in the database. The short version
of the install steps is in the [README](../README.md#installation).

## Downloading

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

## Inspecting and loading

Always inspect a new download first to see its layers, fields, feature count and coordinate system:

```bash
scripts/inspect.sh data/raw/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed.gdb
```

Statewide parcels (3.57 million) take about 9 minutes on a 14-core laptop. To load one county from
the statewide file instead (about 3 minutes, handy for testing):

```bash
PARCEL_WHERE="CONAME='VILAS'" scripts/load-parcels.sh data/raw/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed/V12.0.0_Wisconsin_Parcels_2026_10.3_Uncompressed.gdb
```

DNR managed land (82,492 parcels) loads in about 30 seconds, county boundaries in about 10.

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

### Owner-name labels

The loader also builds `public.parcel_labels`, one point per parcel with the owner's name, which the
map uses for owner labels (about 2 minutes statewide). Each name goes at the point farthest from the
parcel's edges, so odd-shaped parcels get it in their roomiest part. For a database loaded before that existed, build
it without reloading:

```bash
docker compose exec -T postgis sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < db/init/08_parcel_labels.sql
docker compose exec postgis sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT api.refresh_parcel_labels()"'
docker compose restart martin
```

## Data model

All geometry is stored as `MultiPolygon` in EPSG:4326 with a GiST index. The source parcel data is in
EPSG:3071 (NAD83(HARN) / Wisconsin Transverse Mercator) and is reprojected on load.

### Parcel field mapping (`public.parcels`)

Source: V12 Statewide Parcel database, layer `V1200_WisconsinParcels_2026`. Mapping is in
[scripts/sql/parcels_from_staging.sql](../scripts/sql/parcels_from_staging.sql).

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
Mapping is in [scripts/sql/dnr_from_staging.sql](../scripts/sql/dnr_from_staging.sql). Code meanings come from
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
[services/public-land/README.md](../services/public-land/README.md).

### Counties and the Wisconsin mask

`public.counties` comes from DNR County Boundaries 24K: `county_name` (`COUNTY_NAM`), `county_fips`
(`COUNTY_FIP`, zero-padded to 3 digits), `dnr_code` (`DNR_CNTY_C`) and `dnr_region` (`DNR_REGION`), with 72 rows.
`public.wisconsin_mask` is a single polygon: a box around the region with the state cut out, islands included.
The map fills it opaque so only Wisconsin shows, and draws its edge as the state border. The mask sits below
the parcel and DNR layers, so the few shoreline parcels that extend a few metres past the 24K county lines
(about 0.1%) stay visible.
