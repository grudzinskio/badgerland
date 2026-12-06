"""Test fixtures: a throwaway `public_land_test` database on the same PostGIS server.

The schema comes from db/init/*.sql (mounted at /app/db-init by docker compose),
and api.dnr_properties is built by the same api.refresh_dnr_properties() the
loader uses. The real data is never touched.
"""

import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

TEST_DB = "public_land_test"
INIT_DIR = Path(os.environ.get("DB_INIT_DIR", "/app/db-init"))


def square(lon: float, lat: float, size: float) -> str:
    """WKT MultiPolygon: a square with its south-west corner at lon/lat."""
    e, n = lon + size, lat + size
    return f"MULTIPOLYGON((({lon} {lat},{e} {lat},{e} {n},{lon} {n},{lon} {lat})))"


# Made-up DNR parcels:
# (prop_name, prop_name_code, trans_type, ease_use_code, admin_code, gis_acres, south-west corner, size in degrees)
LAND = [
    ("Northern Highland State Forest", 69650000, 1, 1111, "NF", 100, (-89.60, 46.00), 0.01),
    ("Northern Highland State Forest", 69650000, 2, 1122, "NF", 50, (-89.58, 46.00), 0.01),
    ("Willow Flowage Scenic Waters Area", 10, 1, 1111, "NF", 70, (-89.85, 45.70), 0.01),
    ("Rhinelander Fishery Area", 20, 1, 1122, "FM", 5, (-89.40, 45.64), 0.005),
    ("Pine Lake Public Hunting Ground", 30, 5, 2212, "WM", 40, (-89.42, 45.66), 0.005),
    ("Kettle Moraine State Forest", 40, 1, 1111, "SF", 80, (-88.20, 43.60), 0.01),
]


@pytest.fixture(scope="session")
def database():
    admin_url = os.environ["DATABASE_URL"]
    if conninfo_to_dict(admin_url).get("dbname") == TEST_DB:
        raise RuntimeError("DATABASE_URL should point at the main database, not the test one")
    test_url = make_conninfo(admin_url, dbname=TEST_DB)

    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {TEST_DB}")

    try:
        with psycopg.connect(test_url, autocommit=True) as conn:
            sql_files = sorted(INIT_DIR.glob("*.sql"))
            assert sql_files, f"no init SQL found in {INIT_DIR}"
            for f in sql_files:
                conn.execute(f.read_text(encoding="utf-8"))
            for name, code, trans_type, ease, admin_code, acres, (lon, lat), size in LAND:
                conn.execute(
                    """INSERT INTO dnr_public_land (prop_name, prop_code, prop_name_code, trans_type,
                                                    ease_use_code, admin_code, gis_acres, geom)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, ST_GeomFromText(%s, 4326))""",
                    (name, code // 10000 or code, code, trans_type, ease, admin_code, acres, square(lon, lat, size)),
                )
            conn.execute("SELECT api.refresh_dnr_properties()")

        os.environ["DATABASE_URL"] = test_url
        yield test_url
    finally:
        os.environ["DATABASE_URL"] = admin_url
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


@pytest.fixture(scope="session")
def client(database):
    from app.main import app

    with TestClient(app) as c:
        yield c
