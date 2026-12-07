"""SQL for the parcel service. All user input goes in as bound parameters."""

import re
from typing import Any

from psycopg import AsyncConnection, sql

# Columns returned for every parcel. center/bbox let a client zoom to a result.
SUMMARY_COLUMNS = sql.SQL("""
    id, parcel_id, state_id, owner_name_1, owner_name_2, site_address,
    county_name, gis_acres, likely_public,
    ST_X(ST_PointOnSurface(geom)) AS center_lon,
    ST_Y(ST_PointOnSurface(geom)) AS center_lat,
    ST_XMin(geom) AS west, ST_YMin(geom) AS south,
    ST_XMax(geom) AS east, ST_YMax(geom) AS north
""")

DETAIL_COLUMNS = sql.SQL("place_name, prop_class, aux_class, tax_roll_year")

# Must match the expression of the parcels_search_trgm index (db/init/02_parcels.sql).
SEARCH_TEXT = sql.SQL("parcel_search_text(owner_name_1, owner_name_2, site_address, parcel_id)")

MAX_TERMS = 6

# Most matches per group looked at before sorting; see search().
CANDIDATES = 200


def search_terms(query: str) -> list[str]:
    """Split a query into upper-cased words: 'Smith, John' -> ['SMITH', 'JOHN']."""
    words = [w for w in re.split(r"[\s,]+", query.upper()) if w]
    return words[:MAX_TERMS]


def like_pattern(term: str) -> str:
    """Substring LIKE pattern with %, _ and \\ in the term matched literally."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def row_to_summary(row: dict[str, Any]) -> dict[str, Any]:
    out = {k: row[k] for k in (
        "id", "parcel_id", "state_id", "owner_name_1", "owner_name_2",
        "site_address", "county_name", "gis_acres", "likely_public",
    )}
    out["center"] = (row["center_lon"], row["center_lat"])
    out["bbox"] = (row["west"], row["south"], row["east"], row["north"])
    return out


async def search(
    conn: AsyncConnection, terms: list[str], county: str | None, limit: int
) -> tuple[list[dict[str, Any]], bool]:
    """Parcels whose owners/address/parcel ID contain every term, in any order."""
    conditions = [
        sql.SQL("{} LIKE {}").format(SEARCH_TEXT, sql.Literal(like_pattern(t))) for t in terms
    ]
    if county:
        conditions.append(sql.SQL("county_name = {}").format(sql.Literal(county.upper())))
    # Owners that start with the first term (usually a last name) come first. coalesce:
    # a parcel with no owner gives NULL here, which would otherwise sort first.
    #
    # A common word ("county", "trust") matches hundreds of thousands of parcels, and
    # sorting all of them to show 20 took seconds. So each group (owner starts with
    # the term / everything else) takes at most CANDIDATES matches before sorting:
    # with a LIMIT, Postgres stops reading the table early. Results stay correct for
    # specific searches; for broad ones they're 20 of the matches, starts-with first,
    # and has_more tells the client to narrow the search.
    starts_with = sql.Literal(like_pattern(terms[0])[1:])  # drop the leading %
    where = sql.SQL(" AND ").join(conditions)
    query = sql.SQL("""
        WITH prefix AS (
          SELECT * FROM public.parcels
          WHERE {where} AND owner_name_1 LIKE {starts_with}
          LIMIT {candidates}
        ), other AS (
          SELECT * FROM public.parcels
          WHERE {where} AND NOT coalesce(owner_name_1 LIKE {starts_with}, false)
          LIMIT {candidates}
        )
        SELECT {cols}
        FROM (SELECT *, true AS starts FROM prefix UNION ALL SELECT *, false FROM other) AS p
        ORDER BY starts DESC, owner_name_1, county_name, id
        LIMIT {limit}
    """).format(
        cols=SUMMARY_COLUMNS,
        where=where,
        starts_with=starts_with,
        candidates=sql.Literal(CANDIDATES),
        limit=sql.Literal(limit + 1),
    )
    cur = await conn.execute(query)
    rows = await cur.fetchall()
    return [row_to_summary(r) for r in rows[:limit]], len(rows) > limit


async def at_point(conn: AsyncConnection, lon: float, lat: float) -> list[dict[str, Any]]:
    """Parcels containing the point (usually one; condos and overlaps can give more)."""
    cur = await conn.execute(
        sql.SQL("""
            SELECT {cols}
            FROM public.parcels
            WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326))
            ORDER BY gis_acres NULLS LAST, id
            LIMIT 10
        """).format(cols=SUMMARY_COLUMNS),
        {"lon": lon, "lat": lat},
    )
    return [row_to_summary(r) for r in await cur.fetchall()]


async def get_parcel(
    conn: AsyncConnection, parcel_id: int, with_geometry: bool
) -> dict[str, Any] | None:
    geometry = sql.SQL(", ST_AsGeoJSON(geom, 6)::json AS geometry") if with_geometry else sql.SQL("")
    cur = await conn.execute(
        sql.SQL("SELECT {cols}, {detail}{geometry} FROM public.parcels WHERE id = %(id)s").format(
            cols=SUMMARY_COLUMNS, detail=DETAIL_COLUMNS, geometry=geometry
        ),
        {"id": parcel_id},
    )
    row = await cur.fetchone()
    if row is None:
        return None
    out = row_to_summary(row)
    out.update({k: row[k] for k in ("place_name", "prop_class", "aux_class", "tax_roll_year")})
    out["geometry"] = row.get("geometry")
    return out
