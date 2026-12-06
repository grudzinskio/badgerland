"""Test fixtures: a throwaway `parcel_test` database on the same PostGIS server.

The schema comes from db/init/*.sql (mounted at /app/db-init by docker compose),
so tests run against the same tables, generated columns and indexes as the real
database. The real data is never touched.
"""

import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

TEST_DB = "parcel_test"
INIT_DIR = Path(os.environ.get("DB_INIT_DIR", "/app/db-init"))


def square(lon: float, lat: float, size: float = 0.001) -> str:
    """WKT MultiPolygon: a small square with its south-west corner at lon/lat."""
    e, n = lon + size, lat + size
    return f"MULTIPOLYGON((({lon} {lat},{e} {lat},{e} {n},{lon} {n},{lon} {lat})))"


# (owner_name_1, owner_name_2, site_address, parcel_id, county_name, south-west corner)
PARCELS = [
    ("SMITH JOHN", "SMITH MARY", "123 MAIN ST", "001-100", "VILAS", (-89.50, 45.90)),
    ("JOHNSON SMITHY LLC", None, "9 LAKE RD", "002-200", "ONEIDA", (-89.40, 45.60)),
    ("STATE OF WISCONSIN", "DEPT OF NATURAL RESOURCES", None, "003-300", "VILAS", (-89.60, 46.00)),
    ("USA IN TRUST LAC DU FLAMBEAU BAND", None, None, "004-400", "VILAS", (-89.90, 45.95)),
    ("PURE_LAND LLC", None, None, "005-500", "ONEIDA", (-89.30, 45.70)),
    ("PURE LAND CO", None, None, "006-600", "ONEIDA", (-89.20, 45.70)),
    (None, None, "88 PURE LAKE RD", "007-700", "ONEIDA", (-89.10, 45.70)),  # no owner listed
]


@pytest.fixture(scope="session")
def parcel_ids():
    """Creates parcel_test, loads PARCELS, and returns {parcel_id: id}. Dropped at the end."""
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
            ids = {}
            for owner1, owner2, address, pid, county, (lon, lat) in PARCELS:
                row = conn.execute(
                    """INSERT INTO parcels (owner_name_1, owner_name_2, site_address, parcel_id,
                                            county_name, gis_acres, geom)
                       VALUES (%s, %s, %s, %s, %s, 10, ST_GeomFromText(%s, 4326))
                       RETURNING id""",
                    (owner1, owner2, address, pid, county, square(lon, lat)),
                ).fetchone()
                ids[pid] = row[0]

        os.environ["DATABASE_URL"] = test_url
        yield ids
    finally:
        os.environ["DATABASE_URL"] = admin_url
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


@pytest.fixture(scope="session")
def client(parcel_ids):
    from app.main import app

    with TestClient(app) as c:  # runs the lifespan, so the pool opens against parcel_test
        yield c
