"""SQL for the public-land service. All user input goes in as bound parameters."""

import math
import re
from typing import Any

from psycopg import AsyncConnection, sql

from .models import Activity

# DNR program codes (ADMIN_CODE / FUNCTION_MAIN), per DNR's data dictionary.
ADMIN_PROGRAMS = {
    "WM": "Wildlife management",
    "FM": "Fisheries management",
    "WR": "Rivers",
    "NA": "Natural areas",
    "NF": "Northern forests",
    "SF": "Southern forests",
    "PR": "Parks and recreation",
    "ZZ": "Administrative",
}

ACTIVITY_COLUMNS = {
    Activity.hunting: "hunting_allowed",
    Activity.fishing: "fishing_allowed",
    Activity.trapping: "trapping_allowed",
    Activity.passive_use: "passive_use_allowed",
}

SUMMARY_COLUMNS = sql.SQL("""
    p.prop_name_code, p.prop_name, p.prop_code, p.admin_code, p.parcels, p.gis_acres,
    p.hunting_acres, p.fishing_acres, p.trapping_acres, p.passive_use_acres,
    p.center_lon, p.center_lat, p.west, p.south, p.east, p.north
""")

MAX_TERMS = 6


def search_terms(query: str) -> list[str]:
    return [w for w in re.split(r"[\s,]+", query) if w][:MAX_TERMS]


def like_pattern(term: str) -> str:
    """Substring ILIKE pattern with %, _ and \\ in the term matched literally."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def row_to_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["prop_name_code"],
        "name": row["prop_name"],
        "prop_code": row["prop_code"],
        "admin_code": row["admin_code"],
        "admin_program": ADMIN_PROGRAMS.get(row["admin_code"] or ""),
        "parcels": row["parcels"],
        "gis_acres": row["gis_acres"],
        "hunting_acres": row["hunting_acres"],
        "fishing_acres": row["fishing_acres"],
        "trapping_acres": row["trapping_acres"],
        "passive_use_acres": row["passive_use_acres"],
        "center": (row["center_lon"], row["center_lat"]),
        "bbox": (row["west"], row["south"], row["east"], row["north"]),
    }


async def search(conn: AsyncConnection, terms: list[str], limit: int) -> tuple[list[dict[str, Any]], bool]:
    """Properties whose name contains every term. Names starting with the first term, then larger ones, first."""
    conditions = sql.SQL(" AND ").join(
        sql.SQL("p.prop_name ILIKE {}").format(sql.Literal(like_pattern(t))) for t in terms
    )
    query = sql.SQL("""
        SELECT {cols}
        FROM api.dnr_properties p
        WHERE {conditions}
        ORDER BY (p.prop_name ILIKE {starts_with}) DESC, p.gis_acres DESC NULLS LAST, p.prop_name
        LIMIT {limit}
    """).format(
        cols=SUMMARY_COLUMNS,
        conditions=conditions,
        starts_with=sql.Literal(like_pattern(terms[0])[1:]),
        limit=sql.Literal(limit + 1),
    )
    rows = await (await conn.execute(query)).fetchall()
    return [row_to_summary(r) for r in rows[:limit]], len(rows) > limit


async def nearby(
    conn: AsyncConnection, lon: float, lat: float, radius_km: float, activity: Activity | None, limit: int
) -> tuple[list[dict[str, Any]], bool]:
    """Properties with land (open to `activity`, if given) within radius_km, nearest first.

    Distance is measured to the nearest qualifying DNR parcel, not the property's center,
    so a big forest whose edge is 1 km away counts as 1 km away.
    """
    # Degrees that cover radius_km, for the index-backed bounding-box prefilter.
    dy = radius_km / 110.57
    dx = radius_km / (111.32 * max(math.cos(math.radians(lat)), 0.01))
    activity_filter = (
        sql.SQL("AND l.{}").format(sql.Identifier(ACTIVITY_COLUMNS[activity])) if activity else sql.SQL("")
    )
    query = sql.SQL("""
        WITH pt AS (SELECT ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326) AS g),
        near AS (
          SELECT l.prop_name_code, min(ST_Distance(l.geom::geography, pt.g::geography)) AS meters
          FROM public.dnr_public_land l, pt
          WHERE l.geom && ST_Expand(pt.g, %(dx)s, %(dy)s)
            AND ST_DWithin(l.geom::geography, pt.g::geography, %(radius_m)s)
            {activity_filter}
          GROUP BY l.prop_name_code
        )
        SELECT {cols}, near.meters
        FROM near JOIN api.dnr_properties p USING (prop_name_code)
        ORDER BY near.meters, p.prop_name
        LIMIT %(limit)s
    """).format(cols=SUMMARY_COLUMNS, activity_filter=activity_filter)
    rows = await (
        await conn.execute(
            query,
            {"lon": lon, "lat": lat, "dx": dx, "dy": dy, "radius_m": radius_km * 1000, "limit": limit + 1},
        )
    ).fetchall()
    results = []
    for r in rows[:limit]:
        item = row_to_summary(r)
        item["distance_km"] = round(r["meters"] / 1000, 3)
        results.append(item)
    return results, len(rows) > limit


async def get_property(conn: AsyncConnection, prop_id: int, with_geometry: bool) -> dict[str, Any] | None:
    geometry = sql.SQL(", ST_AsGeoJSON(p.geom, 6)::json AS geometry") if with_geometry else sql.SQL("")
    row = await (
        await conn.execute(
            sql.SQL("""
                SELECT {cols}, p.owned_acres, p.easement_acres, p.leased_hunting_acres, p.other_lease_acres
                       {geometry}
                FROM api.dnr_properties p
                WHERE p.prop_name_code = %(id)s
            """).format(cols=SUMMARY_COLUMNS, geometry=geometry),
            {"id": prop_id},
        )
    ).fetchone()
    if row is None:
        return None
    out = row_to_summary(row)
    out.update({k: row[k] for k in ("owned_acres", "easement_acres", "leased_hunting_acres", "other_lease_acres")})
    out["geometry"] = row.get("geometry")
    return out


async def land_at(conn: AsyncConnection, lon: float, lat: float) -> list[dict[str, Any]]:
    rows = await (
        await conn.execute(
            """
            SELECT id, prop_name_code, prop_name, interest_type, passive_use_allowed, fishing_allowed,
                   hunting_allowed, trapping_allowed, gis_acres, admin_code
            FROM public.dnr_public_land
            WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326))
            ORDER BY trans_type, id
            LIMIT 20
            """,
            {"lon": lon, "lat": lat},
        )
    ).fetchall()
    return [
        {
            "id": r["id"],
            "property_id": r["prop_name_code"],
            "property_name": r["prop_name"],
            "interest_type": r["interest_type"],
            "passive_use_allowed": r["passive_use_allowed"],
            "fishing_allowed": r["fishing_allowed"],
            "hunting_allowed": r["hunting_allowed"],
            "trapping_allowed": r["trapping_allowed"],
            "gis_acres": r["gis_acres"],
            "admin_program": ADMIN_PROGRAMS.get(r["admin_code"] or ""),
        }
        for r in rows
    ]
