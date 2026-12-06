"""Test fixtures: a throwaway `auth_test` database on the same PostGIS server.

The schema comes from db/init/*.sql (mounted at /app/db-init by docker compose).
The real accounts are never touched.
"""

import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

TEST_DB = "auth_test"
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
            for f in sorted(INIT_DIR.glob("*.sql")):
                conn.execute(f.read_text(encoding="utf-8"))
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


@pytest.fixture(scope="session")
def db(database):
    with psycopg.connect(database, autocommit=True) as conn:
        yield conn
