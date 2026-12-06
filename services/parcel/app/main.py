"""BadgerLand parcel service: search and look up Wisconsin parcels in PostGIS.

Run locally with `docker compose up -d parcel`; API docs at http://localhost:8001/docs.
"""

import os
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from . import queries
from .models import Health, ParcelDetail, ParcelsAtPoint, SearchResponse


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = AsyncConnectionPool(
        conninfo=os.environ["DATABASE_URL"],
        min_size=1,
        max_size=int(os.environ.get("DB_POOL_MAX", "10")),
        kwargs={
            "row_factory": dict_row,
            "autocommit": True,
            # Very common words ("county") match hundreds of thousands of rows; cap the cost.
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
    title="BadgerLand parcel service",
    version="0.1.0",
    description="Search and look up Wisconsin parcels (V12 statewide parcel data).",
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


@app.get("/parcels/search", response_model=SearchResponse, tags=["parcels"])
async def search_parcels(
    request: Request,
    q: Annotated[str, Query(min_length=3, max_length=100, description="Owner name, address or parcel ID; words in any order")],
    county: Annotated[str | None, Query(max_length=30, description="Limit to one county, e.g. Vilas")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    terms = queries.search_terms(q)
    # Trigram search needs at least one 3+ character word to use its index.
    if not any(len(t) >= 3 for t in terms):
        raise HTTPException(status_code=422, detail="Query needs at least one word of 3 or more characters")
    async with pool(request).connection() as conn:
        results, has_more = await queries.search(conn, terms, county, limit)
    return SearchResponse(query=q, results=results, has_more=has_more)


@app.get("/parcels/at", response_model=ParcelsAtPoint, tags=["parcels"])
async def parcels_at(
    request: Request,
    lon: Annotated[float, Query(ge=-180, le=180)],
    lat: Annotated[float, Query(ge=-90, le=90)],
):
    async with pool(request).connection() as conn:
        parcels = await queries.at_point(conn, lon, lat)
    return ParcelsAtPoint(lon=lon, lat=lat, parcels=parcels)


@app.get("/parcels/{parcel_id}", response_model=ParcelDetail, tags=["parcels"])
async def get_parcel(
    request: Request,
    parcel_id: int,
    geometry: Annotated[bool, Query(description="Include the parcel outline as GeoJSON")] = False,
):
    async with pool(request).connection() as conn:
        parcel = await queries.get_parcel(conn, parcel_id, geometry)
    if parcel is None:
        raise HTTPException(status_code=404, detail="Parcel not found")
    return parcel
