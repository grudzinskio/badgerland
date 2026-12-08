"""Test fixtures for the gateway.

The upstream services (auth, parcel, public-land, Martin) are replaced by an
httpx MockTransport, and tokens are signed with a test RSA key whose public half
the fake auth service publishes. Usage stats go to a throwaway `gateway_test`
database built from db/init/*.sql.
"""

import gzip
import json
import os
import time
from pathlib import Path

import httpx
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

TEST_DB = "gateway_test"
INIT_DIR = Path(os.environ.get("DB_INIT_DIR", "/app/db-init"))
TILE_BYTES = b"\x1a\x05fake-vector-tile"


class FakeAuth:
    """Signing keys the fake auth service publishes; tests can rotate them."""

    def __init__(self) -> None:
        self.keys: dict[str, rsa.RSAPrivateKey] = {}
        self.published: set[str] = set()
        self.jwks_requests = 0
        self.add_key("key-1")

    def add_key(self, kid: str) -> None:
        self.keys[kid] = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.published.add(kid)

    def jwks(self) -> dict:
        keys = []
        for kid in sorted(self.published):
            jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.keys[kid].public_key()))
            keys.append({**jwk, "kid": kid, "alg": "RS256", "use": "sig"})
        return {"keys": keys}

    def token(self, role: str = "user", kid: str = "key-1", expires_in: int = 3600, **overrides) -> str:
        now = int(time.time())
        claims = {
            "iss": "badgerland-auth", "aud": "badgerland", "sub": "42", "email": "hunter@example.com",
            "role": role, "iat": now, "exp": now + expires_in, **overrides,
        }
        return jwt.encode(claims, self.keys[kid], algorithm="RS256", headers={"kid": kid})


class _Stream(httpx.AsyncByteStream):
    def __init__(self, data: bytes) -> None:
        self.data = data

    async def __aiter__(self):
        yield self.data


def streamed(status: int, data: bytes, headers: dict[str, str]) -> httpx.Response:
    """A response whose body is streamed, like a real upstream's. (httpx pre-reads
    responses built from plain bytes, which a raw pass-through can't stream.)"""
    return httpx.Response(status, headers={**headers, "content-length": str(len(data))}, stream=_Stream(data))


def json_response(status: int, payload, headers: dict[str, str] | None = None) -> httpx.Response:
    return streamed(status, json.dumps(payload).encode(), {"content-type": "application/json", **(headers or {})})


def echo(request: httpx.Request, upstream: str) -> httpx.Response:
    return json_response(
        200,
        {
            "upstream": upstream,
            "method": request.method,
            "path": request.url.path,
            "query": request.url.query.decode(),
            "headers": dict(request.headers),
            "body": request.content.decode(),
        },
        {"access-control-allow-origin": "*", "x-upstream": upstream},
    )


def make_handler(fake_auth: FakeAuth):
    def handler(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if path == "/boom":
            raise httpx.ConnectError("connection refused", request=request)
        if host == "auth" and path == "/auth/jwks.json":
            fake_auth.jwks_requests += 1
            return json_response(200, fake_auth.jwks())
        if host == "martin":
            if path == "/parcels/14/4089/5850":
                return streamed(
                    200,
                    gzip.compress(TILE_BYTES),
                    {"content-type": "application/x-protobuf", "content-encoding": "gzip"},
                )
            if path == "/parcels":
                return json_response(200, {"tilejson": "3.0.0", "bounds": [-92, 42, -86, 47]})
            return streamed(404, b"not found", {"content-type": "text/plain"})
        return echo(request, host)

    return handler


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
def fake_auth():
    return FakeAuth()


@pytest.fixture(scope="session")
def client(database, fake_auth):
    os.environ.update(
        AUTH_URL="http://auth:8000", PARCEL_URL="http://parcel:8000",
        PUBLIC_LAND_URL="http://public-land:8000", TILES_URL="http://martin:3000",
        WILDLIFE_URL="http://wildlife:8000",
        STATS_FLUSH_SECONDS="3600",  # tests flush explicitly via /admin/stats
        RATE_LIMIT_SCALE="1000",  # effectively off; test_ratelimit.py swaps in real limits
    )
    from app.main import create_app

    app = create_app(transport=httpx.MockTransport(make_handler(fake_auth)))
    with TestClient(app) as c:
        yield c


@pytest.fixture
def user_headers(fake_auth):
    return {"Authorization": f"Bearer {fake_auth.token('user')}"}


@pytest.fixture
def admin_headers(fake_auth):
    return {"Authorization": f"Bearer {fake_auth.token('admin', sub='1')}"}
