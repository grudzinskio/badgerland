"""BadgerLand public-land service: DNR properties, access rules and public land near a point.

Run locally with `docker compose up -d public-land`; API docs at http://localhost:8002/docs.
"""

import os
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from . import queries
from .models import (
    Activity,
    Health,
    LandAtPoint,
    NearbyResponse,
    PropertyDetail,
    PropertySearchResponse,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = AsyncConnectionPool(
        conninfo=os.environ["DATABASE_URL"],
        min_size=1,
        max_size=int(os.environ.get("DB_POOL_MAX", "10")),
        kwargs={
            "row_factory": dict_row,
            "autocommit": True,
            "options": f"-c statement_timeout={int(os.environ.get('DB_STATEMENT_TIMEOUT_MS', '5000'))}",
        },
        open=False,
    )
    await pool.open(wait=True, timeout=30)
    app.state.pool = pool
    try:
        yield
    finally:
        await pool.close()


app = FastAPI(
    title="BadgerLand public-land service",
    version="0.1.0",
    description="Wisconsin DNR managed land: properties, public access rules, and public land near a point.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()],
    allow_methods=["GET"],
    allow_headers=["*"],
)


def pool(request: Request) -> AsyncConnectionPool:
    return request.app.state.pool


@app.get("/health", response_model=Health, tags=["ops"])
async def health(request: Request):
    try:
        async with pool(request).connection(timeout=2) as conn:
            await conn.execute("SELECT 1")
    except Exception:
        raise HTTPException(status_code=503, detail="database unavailable")
    return Health(status="ok", database="ok")


@app.get("/properties/search", response_model=PropertySearchResponse, tags=["properties"])
async def search_properties(
    request: Request,
    q: Annotated[str, Query(min_length=3, max_length=100, description="Words of a property name, any order")],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    terms = queries.search_terms(q)
    if not any(len(t) >= 3 for t in terms):
        raise HTTPException(status_code=422, detail="Query needs at least one word of 3 or more characters")
    async with pool(request).connection() as conn:
        results, has_more = await queries.search(conn, terms, limit)
    return PropertySearchResponse(query=q, results=results, has_more=has_more)


@app.get("/properties/nearby", response_model=NearbyResponse, tags=["properties"])
async def nearby_properties(
    request: Request,
    lon: Annotated[float, Query(ge=-180, le=180)],
    lat: Annotated[float, Query(ge=-90, le=90)],
    radius_km: Annotated[float, Query(gt=0, le=100)] = 25,
    activity: Annotated[Activity | None, Query(description="Only land open to this activity")] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
):
    async with pool(request).connection() as conn:
        results, has_more = await queries.nearby(conn, lon, lat, radius_km, activity, limit)
    return NearbyResponse(
        lon=lon, lat=lat, radius_km=radius_km, activity=activity, results=results, has_more=has_more
    )


@app.get("/properties/{property_id}", response_model=PropertyDetail, tags=["properties"])
async def get_property(
    request: Request,
    property_id: int,
    geometry: Annotated[bool, Query(description="Include the merged outline as GeoJSON")] = False,
):
    async with pool(request).connection() as conn:
        prop = await queries.get_property(conn, property_id, geometry)
    if prop is None:
        raise HTTPException(status_code=404, detail="Property not found")
    return prop


@app.get("/land/at", response_model=LandAtPoint, tags=["land"])
async def land_at(
    request: Request,
    lon: Annotated[float, Query(ge=-180, le=180)],
    lat: Annotated[float, Query(ge=-90, le=90)],
):
    """DNR land at a point and what the public may do there."""
    async with pool(request).connection() as conn:
        parcels = await queries.land_at(conn, lon, lat)
    return LandAtPoint(lon=lon, lat=lat, on_dnr_land=bool(parcels), parcels=parcels)
