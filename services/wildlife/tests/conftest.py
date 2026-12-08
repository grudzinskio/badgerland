"""Test fixtures: a throwaway `wildlife_test` database on the same PostGIS server, and a
fake Rekognition (tests/fakes.py). The real data is never touched and AWS is never called.

The service creates its own tables at startup from db/init/09_wildlife.sql (mounted at
/app/db-init by docker compose), so the test database starts with only the extensions.
"""

import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.recognize import DailyQuota

TEST_DB = "wildlife_test"
INIT_DIR = Path(os.environ.get("DB_INIT_DIR", "/app/db-init"))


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
            conn.execute((INIT_DIR / "01_extensions.sql").read_text(encoding="utf-8"))
        os.environ["DATABASE_URL"] = test_url
        yield test_url
    finally:
        os.environ["DATABASE_URL"] = admin_url
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


@pytest.fixture
def client(database):
    from app.main import app

    app.state.quota = DailyQuota(5)
    with TestClient(app) as c:
        yield c
    app.state.rekognition = None
    with psycopg.connect(database, autocommit=True) as conn:
        conn.execute("TRUNCATE wildlife.cameras, wildlife.photos")


@pytest.fixture
def alice():
    return {"X-User-Id": "1"}


@pytest.fixture
def bob():
    return {"X-User-Id": "2"}
