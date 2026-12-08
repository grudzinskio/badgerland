"""BadgerLand wildlife service: trail cameras on the map, and the animals in their photos.

- Users place cameras on the map and upload photos to them. Each photo goes to Amazon
  Rekognition (see recognize.py); the photo and the animals found are saved with the camera.
- POST /identify does the same for a single photo without saving anything.
- Every camera belongs to one user (the gateway's X-User-Id), and users see only their own.

Run locally with `docker compose up -d wildlife`; API docs at http://localhost:8004/docs.
"""

import os
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Request, Response, status
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from . import recognize
from .recognize import Animal, DailyQuota, Identification, Label

SCHEMA_SQL = Path(os.environ.get("DB_INIT_DIR", "/app/db-init")) / "09_wildlife.sql"
MAX_CAMERAS = int(os.environ.get("MAX_CAMERAS_PER_USER", "50"))
MAX_PHOTOS = int(os.environ.get("MAX_PHOTOS_PER_USER", "300"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = None
    if url := os.environ.get("DATABASE_URL"):
        pool = AsyncConnectionPool(
            conninfo=url,
            min_size=1,
            max_size=int(os.environ.get("DB_POOL_MAX", "4")),
            kwargs={"row_factory": dict_row, "autocommit": True},
            open=False,
        )
        await pool.open(wait=True, timeout=30)
        if SCHEMA_SQL.exists():  # creates the tables in a database made before this service
            async with pool.connection() as conn, conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock(hashtext('badgerland-wildlife-schema'))")
                await conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
        app.state.pool = pool
    try:
        yield
    finally:
        if app.state.pool is not None:
            await app.state.pool.close()


app = FastAPI(
    title="BadgerLand wildlife service",
    version="0.2.0",
    description="Trail cameras on the map; animals in their photos identified by Amazon Rekognition.",
    lifespan=lifespan,
)
app.state.rekognition = None  # created on first use; tests put a fake here
app.state.quota = DailyQuota(recognize.DAILY_LIMIT)

PHOTO_BODY = {
    "requestBody": {
        "required": True,
        "content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                    "image/png": {"schema": {"type": "string", "format": "binary"}}},
    }
}

UserId = Annotated[int | None, Header(alias="x-user-id", include_in_schema=False)]


def user_id(value: int | None) -> int:
    """The signed-in user, as set by the gateway. Requests that skip the gateway have none."""
    if value is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in through the gateway")
    return value


def pool(request: Request) -> AsyncConnectionPool:
    if request.app.state.pool is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Cameras need a database (DATABASE_URL)")
    return request.app.state.pool


# ---- models ---------------------------------------------------------------------------

class CameraIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-90, le=90)


class CameraPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    lon: float | None = Field(default=None, ge=-180, le=180)
    lat: float | None = Field(default=None, ge=-90, le=90)


class Camera(BaseModel):
    id: int
    name: str
    lon: float
    lat: float
    created_at: datetime
    photo_count: int
    last_photo_at: datetime | None
    last_animal: str | None      # most likely animal in the newest photo that had one


class Photo(BaseModel):
    id: int
    camera_id: int
    uploaded_at: datetime
    animals: list[Animal]
    labels: list[Label]


class PhotoUploaded(Photo):
    photos_left_today: int


CAMERA_COLUMNS = """
    c.id, c.name, ST_X(c.geom) AS lon, ST_Y(c.geom) AS lat, c.created_at,
    (SELECT count(*) FROM wildlife.photos p WHERE p.camera_id = c.id) AS photo_count,
    (SELECT max(p.uploaded_at) FROM wildlife.photos p WHERE p.camera_id = c.id) AS last_photo_at,
    (SELECT p.result -> 'animals' -> 0 ->> 'name' FROM wildlife.photos p
      WHERE p.camera_id = c.id AND jsonb_array_length(p.result -> 'animals') > 0
      ORDER BY p.uploaded_at DESC LIMIT 1) AS last_animal
"""


def photo_from(row: dict) -> Photo:
    return Photo(
        id=row["id"], camera_id=row["camera_id"], uploaded_at=row["uploaded_at"],
        animals=row["result"]["animals"], labels=row["result"]["labels"],
    )


async def own_camera(request: Request, uid: int, camera_id: int) -> Camera:
    async with pool(request).connection() as conn:
        cur = await conn.execute(
            f"SELECT {CAMERA_COLUMNS} FROM wildlife.cameras c WHERE c.id = %s AND c.user_id = %s", (camera_id, uid)
        )
        row = await cur.fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such camera")
    return Camera(**row)


# ---- endpoints ------------------------------------------------------------------------

@app.get("/health", tags=["ops"])
async def health(request: Request):
    if request.app.state.pool is not None:
        try:
            async with request.app.state.pool.connection(timeout=2) as conn:
                await conn.execute("SELECT 1")
        except Exception:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable")
    return {"status": "ok"}


@app.post("/identify", response_model=Identification, tags=["photos"], openapi_extra=PHOTO_BODY)
async def identify(request: Request) -> Identification:
    """The animals in one photo, without saving it. The body is the photo itself
    (JPEG or PNG, at most 5 MB)."""
    image = await request.body()
    recognize.check_photo(image)
    return await recognize.identify(request.app.state, image)


@app.get("/cameras", response_model=list[Camera], tags=["cameras"])
async def list_cameras(request: Request, x_user_id: UserId = None):
    """Your cameras, oldest first, with their photo count and the last animal seen."""
    uid = user_id(x_user_id)
    async with pool(request).connection() as conn:
        cur = await conn.execute(
            f"SELECT {CAMERA_COLUMNS} FROM wildlife.cameras c WHERE c.user_id = %s ORDER BY c.id", (uid,)
        )
        return [Camera(**r) for r in await cur.fetchall()]


@app.post("/cameras", response_model=Camera, status_code=status.HTTP_201_CREATED, tags=["cameras"])
async def create_camera(request: Request, body: CameraIn, x_user_id: UserId = None):
    """Place a camera on the map."""
    uid = user_id(x_user_id)
    async with pool(request).connection() as conn:
        cur = await conn.execute("SELECT count(*) AS n FROM wildlife.cameras WHERE user_id = %s", (uid,))
        if (await cur.fetchone())["n"] >= MAX_CAMERAS:
            raise HTTPException(status.HTTP_409_CONFLICT, f"You can have at most {MAX_CAMERAS} cameras")
        cur = await conn.execute(
            """INSERT INTO wildlife.cameras (user_id, name, geom)
               VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)) RETURNING id""",
            (uid, body.name.strip(), body.lon, body.lat),
        )
        camera_id = (await cur.fetchone())["id"]
    return await own_camera(request, uid, camera_id)


@app.patch("/cameras/{camera_id}", response_model=Camera, tags=["cameras"])
async def update_camera(request: Request, camera_id: int, body: CameraPatch, x_user_id: UserId = None):
    """Rename or move a camera (send lon and lat together)."""
    uid = user_id(x_user_id)
    if (body.lon is None) != (body.lat is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Send lon and lat together")
    await own_camera(request, uid, camera_id)
    async with pool(request).connection() as conn:
        if body.name is not None:
            await conn.execute("UPDATE wildlife.cameras SET name = %s WHERE id = %s", (body.name.strip(), camera_id))
        if body.lon is not None:
            await conn.execute(
                "UPDATE wildlife.cameras SET geom = ST_SetSRID(ST_MakePoint(%s, %s), 4326) WHERE id = %s",
                (body.lon, body.lat, camera_id),
            )
    return await own_camera(request, uid, camera_id)


@app.delete("/cameras/{camera_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["cameras"])
async def delete_camera(request: Request, camera_id: int, x_user_id: UserId = None):
    """Remove a camera and all its photos."""
    uid = user_id(x_user_id)
    async with pool(request).connection() as conn:
        cur = await conn.execute(
            "DELETE FROM wildlife.cameras WHERE id = %s AND user_id = %s", (camera_id, uid)
        )
        if cur.rowcount == 0:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such camera")


@app.get("/cameras/{camera_id}/photos", response_model=list[Photo], tags=["photos"])
async def list_photos(request: Request, camera_id: int, x_user_id: UserId = None):
    """A camera's photos, newest first, with the animals in each (no image data;
    get that from /photos/{id}/image)."""
    uid = user_id(x_user_id)
    await own_camera(request, uid, camera_id)
    async with pool(request).connection() as conn:
        cur = await conn.execute(
            """SELECT id, camera_id, uploaded_at, result FROM wildlife.photos
               WHERE camera_id = %s ORDER BY uploaded_at DESC, id DESC""",
            (camera_id,),
        )
        return [photo_from(r) for r in await cur.fetchall()]


@app.post(
    "/cameras/{camera_id}/photos",
    response_model=PhotoUploaded,
    status_code=status.HTTP_201_CREATED,
    tags=["photos"],
    openapi_extra=PHOTO_BODY,
)
async def upload_photo(request: Request, camera_id: int, x_user_id: UserId = None):
    """Upload a photo to a camera: Rekognition identifies the animals, and the photo
    and its results are saved with the camera. The body is the photo itself."""
    uid = user_id(x_user_id)
    image = await request.body()
    content_type = recognize.check_photo(image)
    await own_camera(request, uid, camera_id)
    async with pool(request).connection() as conn:
        cur = await conn.execute("SELECT count(*) AS n FROM wildlife.photos WHERE user_id = %s", (uid,))
        if (await cur.fetchone())["n"] >= MAX_PHOTOS:
            raise HTTPException(status.HTTP_409_CONFLICT, f"You can keep at most {MAX_PHOTOS} photos; delete some first")

    found = await recognize.identify(request.app.state, image)
    result = {"animals": [a.model_dump() for a in found.animals], "labels": [l.model_dump() for l in found.labels]}
    async with pool(request).connection() as conn:
        cur = await conn.execute(
            """INSERT INTO wildlife.photos (camera_id, user_id, content_type, image, result)
               VALUES (%s, %s, %s, %s, %s) RETURNING id, camera_id, uploaded_at, result""",
            (camera_id, uid, content_type, image, Jsonb(result)),
        )
        row = await cur.fetchone()
    return PhotoUploaded(**photo_from(row).model_dump(), photos_left_today=found.photos_left_today)


@app.get("/photos/{photo_id}/image", tags=["photos"], response_class=Response,
         responses={200: {"content": {"image/jpeg": {}, "image/png": {}}}})
async def photo_image(request: Request, photo_id: int, x_user_id: UserId = None):
    """The photo itself."""
    uid = user_id(x_user_id)
    async with pool(request).connection() as conn:
        cur = await conn.execute(
            "SELECT content_type, image FROM wildlife.photos WHERE id = %s AND user_id = %s", (photo_id, uid)
        )
        row = await cur.fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such photo")
    return Response(bytes(row["image"]), media_type=row["content_type"],
                    headers={"Cache-Control": "private, max-age=86400"})


@app.delete("/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["photos"])
async def delete_photo(request: Request, photo_id: int, x_user_id: UserId = None):
    uid = user_id(x_user_id)
    async with pool(request).connection() as conn:
        cur = await conn.execute("DELETE FROM wildlife.photos WHERE id = %s AND user_id = %s", (photo_id, uid))
        if cur.rowcount == 0:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such photo")
