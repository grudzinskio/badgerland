import time

import jwt
import pytest

from app.manage import create_admin, set_role

PASSWORD = "correct horse battery"


def register(client, email, password=PASSWORD):
    return client.post("/auth/register", json={"email": email, "password": password})


def login(client, email, password=PASSWORD):
    return client.post("/auth/login", json={"email": email, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def token_for(client, email):
    r = login(client, email)
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


# --- registration ------------------------------------------------------------

def test_register(client):
    r = register(client, "hunter@example.com")
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "hunter@example.com"
    assert body["role"] == "user"
    assert "password" not in str(body)


def test_register_duplicate_email_any_case(client):
    register(client, "dupe@example.com")
    assert register(client, "DUPE@Example.com").status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email", "password": PASSWORD},
        {"email": "short@example.com", "password": "1234567"},
        {"email": "missing@example.com"},
    ],
)
def test_register_validation(client, payload):
    assert client.post("/auth/register", json=payload).status_code == 422


def test_password_is_hashed(client, db):
    register(client, "hashed@example.com")
    stored = db.execute("SELECT password_hash FROM auth.users WHERE email = 'hashed@example.com'").fetchone()[0]
    assert stored.startswith("$argon2id$")
    assert PASSWORD not in stored


# --- login and tokens --------------------------------------------------------

def test_login_returns_verifiable_token(client):
    register(client, "login@example.com")
    r = login(client, "LOGIN@example.com")  # email is case-insensitive
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] > 0
    assert body["user"]["last_login_at"] is not None

    # Anyone can verify the token with the published public key.
    token = body["access_token"]
    header = jwt.get_unverified_header(token)
    assert header["alg"] == "RS256"
    jwks = client.get("/auth/jwks.json").json()["keys"]
    jwk = next(k for k in jwks if k["kid"] == header["kid"])
    assert "d" not in jwk  # no private key material
    claims = jwt.decode(token, jwt.PyJWK(jwk).key, algorithms=["RS256"], audience="badgerland", issuer="badgerland-auth")
    assert claims["email"] == "login@example.com"
    assert claims["role"] == "user"
    assert claims["exp"] > time.time()


def test_login_wrong_password_and_unknown_email_look_the_same(client):
    register(client, "wrongpw@example.com")
    a = login(client, "wrongpw@example.com", "not the password")
    b = login(client, "nobody@example.com")
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json() == {"detail": "Invalid email or password"}


def test_me(client):
    register(client, "me@example.com")
    r = client.get("/auth/me", headers=bearer(token_for(client, "me@example.com")))
    assert r.status_code == 200
    assert r.json()["email"] == "me@example.com"


@pytest.mark.parametrize(
    "headers,detail",
    [
        ({}, "Missing bearer token"),
        ({"Authorization": "Bearer not.a.jwt"}, "Invalid token"),
        ({"Authorization": "Basic dXNlcjpwYXNz"}, "Missing bearer token"),
    ],
)
def test_me_rejects_bad_tokens(client, headers, detail):
    r = client.get("/auth/me", headers=headers)
    assert r.status_code == 401
    assert r.json()["detail"] == detail
    assert r.headers["www-authenticate"] == "Bearer"


def test_me_rejects_tampered_token(client):
    register(client, "tamper@example.com")
    token = token_for(client, "tamper@example.com")
    header, payload, signature = token.split(".")
    # Re-sign nothing: swap in a payload claiming admin. The signature no longer matches.
    forged = jwt.encode({"sub": "1", "role": "admin"}, "x" * 32, algorithm="HS256").split(".")[1]
    r = client.get("/auth/me", headers=bearer(f"{header}.{forged}.{signature}"))
    assert r.status_code == 401


def test_me_rejects_expired_token(client):
    from app.main import app

    register(client, "expired@example.com")
    me = client.get("/auth/me", headers=bearer(token_for(client, "expired@example.com"))).json()
    keyset = app.state.keys
    claims = {
        "iss": "badgerland-auth", "aud": "badgerland", "sub": str(me["id"]), "email": me["email"],
        "role": "user", "iat": int(time.time()) - 7200, "exp": int(time.time()) - 3600,
    }
    expired = jwt.encode(claims, keyset.signing.private_key, algorithm="RS256", headers={"kid": keyset.signing.kid})
    r = client.get("/auth/me", headers=bearer(expired))
    assert r.status_code == 401 and r.json()["detail"] == "Token expired"


def test_signing_key_is_stored_and_reused(client, database):
    import asyncio

    from psycopg import AsyncConnection
    from psycopg.rows import dict_row

    from app.keys import load_or_create_keys
    from app.main import app

    kid = app.state.keys.signing.kid

    async def reload():
        async with await AsyncConnection.connect(database, autocommit=True, row_factory=dict_row) as conn:
            return await load_or_create_keys(conn)

    # What a restarted (or second) auth replica would load: the same key, not a new one.
    assert asyncio.run(reload()).signing.kid == kid
    kids = [r[0] for r in psycopg_rows(database, "SELECT kid FROM auth.signing_keys")]
    assert kids == [kid]


def psycopg_rows(url, query):
    import psycopg

    with psycopg.connect(url) as conn:
        return conn.execute(query).fetchall()


# --- admin -------------------------------------------------------------------

def test_admin_endpoints_need_admin_role(client, db):
    register(client, "plain@example.com")
    register(client, "boss@example.com")
    plain = token_for(client, "plain@example.com")
    assert client.get("/auth/users", headers=bearer(plain)).status_code == 403
    assert client.get("/auth/users").status_code == 401

    assert set_role(db, "boss@example.com", "admin")
    boss = token_for(client, "boss@example.com")  # role is in tokens from the next login
    r = client.get("/auth/users", headers=bearer(boss))
    assert r.status_code == 200
    assert {"plain@example.com", "boss@example.com"} <= {u["email"] for u in r.json()}


def test_admin_can_change_roles_but_not_their_own(client, db):
    register(client, "chief@example.com")
    register(client, "deputy@example.com")
    set_role(db, "chief@example.com", "admin")
    chief = token_for(client, "chief@example.com")
    users = {u["email"]: u["id"] for u in client.get("/auth/users", headers=bearer(chief)).json()}

    r = client.patch(f"/auth/users/{users['deputy@example.com']}", json={"role": "admin"}, headers=bearer(chief))
    assert r.status_code == 200 and r.json()["role"] == "admin"
    r = client.patch(f"/auth/users/{users['chief@example.com']}", json={"role": "user"}, headers=bearer(chief))
    assert r.status_code == 400
    r = client.patch("/auth/users/999999", json={"role": "user"}, headers=bearer(chief))
    assert r.status_code == 404
    r = client.patch(f"/auth/users/{users['deputy@example.com']}", json={"role": "root"}, headers=bearer(chief))
    assert r.status_code == 422


# --- username admin and closed sign-ups ---------------------------------------------

def test_create_admin_with_username(client, db):
    assert create_admin(db, "admin", "admin-password-1") == "created"
    r = login(client, "admin", "admin-password-1")
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "admin"
    assert client.get("/auth/users", headers=bearer(r.json()["access_token"])).status_code == 200
    # Running it again resets the password.
    assert create_admin(db, "ADMIN", "another-password-2") == "updated"
    assert login(client, "admin", "admin-password-1").status_code == 401
    assert login(client, "admin", "another-password-2").status_code == 200


def test_registration_still_needs_an_email(client):
    assert register(client, "justausername").status_code == 422


def test_registration_can_be_closed(client, monkeypatch):
    import app.main

    monkeypatch.setattr(app.main, "ALLOW_REGISTRATION", False)
    r = register(client, "late@example.com")
    assert r.status_code == 403 and r.json()["detail"] == "Sign-ups are closed"
