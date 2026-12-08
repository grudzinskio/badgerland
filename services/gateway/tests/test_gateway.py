import gzip

import pytest

from app.stats import endpoint_for

from .conftest import TILE_BYTES


# --- access control ----------------------------------------------------------

@pytest.mark.parametrize("path", ["/api/parcels/search?q=smith", "/api/public-land/properties/1", "/tiles/parcels/14/4089/5850"])
def test_protected_routes_need_a_token(client, path):
    r = client.get(path)
    assert r.status_code == 401
    assert r.json()["detail"] == "Missing bearer token"
    assert r.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "make_token,detail",
    [
        (lambda a: "garbage", "Invalid token"),
        (lambda a: a.token(expires_in=-10), "Token expired"),
        (lambda a: a.token(aud="someone-else"), "Invalid token"),
        (lambda a: a.token(iss="evil"), "Invalid token"),
    ],
)
def test_bad_tokens_are_rejected(client, fake_auth, make_token, detail):
    r = client.get("/api/parcels/search?q=smith", headers={"Authorization": f"Bearer {make_token(fake_auth)}"})
    assert r.status_code == 401
    assert r.json()["detail"] == detail


def test_token_signed_by_unknown_key_is_rejected(client, fake_auth):
    fake_auth.add_key("rogue")
    fake_auth.published.discard("rogue")  # signed with a key the auth service doesn't publish
    r = client.get("/api/parcels/search?q=x", headers={"Authorization": f"Bearer {fake_auth.token(kid='rogue')}"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Unknown signing key"


def test_rotated_key_is_picked_up(client, fake_auth):
    fake_auth.add_key("key-2")  # auth service rotated; gateway hasn't seen key-2 yet
    client.app.state.verifier._fetched_at = float("-inf")  # don't wait out the refetch interval
    r = client.get("/api/parcels/search?q=x", headers={"Authorization": f"Bearer {fake_auth.token(kid='key-2')}"})
    assert r.status_code == 200


def test_auth_routes_are_public(client):
    r = client.post("/auth/login", json={"email": "a@example.com", "password": "pw"})
    assert r.status_code == 200
    body = r.json()
    assert (body["upstream"], body["path"], body["method"]) == ("auth", "/auth/login", "POST")
    assert '"email": "a@example.com"' in body["body"] or '"email":"a@example.com"' in body["body"]


def test_auth_routes_forward_the_token(client, user_headers):
    body = client.get("/auth/me", headers=user_headers).json()
    assert body["headers"]["authorization"] == user_headers["Authorization"]


# --- proxying ----------------------------------------------------------------

def test_parcel_route_rewrites_path_and_passes_identity(client, user_headers):
    r = client.get("/api/parcels/search?q=smith%20john&limit=5", headers={**user_headers, "X-User-Role": "admin"})
    assert r.status_code == 200
    body = r.json()
    assert body["upstream"] == "parcel"
    assert body["path"] == "/parcels/search"
    assert body["query"] == "q=smith%20john&limit=5"
    h = body["headers"]
    assert (h["x-user-id"], h["x-user-role"], h["x-user-email"]) == ("42", "user", "hunter@example.com")  # spoofed header replaced
    assert "authorization" not in h  # services behind the gateway never see the token


def test_public_land_route(client, user_headers):
    body = client.get("/api/public-land/properties/nearby?lon=-89.4&lat=45.6", headers=user_headers).json()
    assert (body["upstream"], body["path"]) == ("public-land", "/properties/nearby")


def test_upstream_cors_headers_are_dropped(client, user_headers):
    r = client.get("/api/parcels/1", headers=user_headers)
    assert r.headers["x-upstream"] == "parcel"
    assert "access-control-allow-origin" not in r.headers  # only the gateway's CORS policy applies


def test_gateway_cors_allows_the_frontend(client):
    r = client.options(
        "/api/parcels/search",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET",
                 "Access-Control-Request-Headers": "authorization"},
    )
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_tiles_pass_through_compressed(client, user_headers):
    r = client.get("/tiles/parcels/14/4089/5850", headers={**user_headers, "Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["content-type"] == "application/x-protobuf"
    assert r.content == TILE_BYTES  # httpx un-gzips; the bytes survived the trip intact
    assert int(r.headers["content-length"]) == len(gzip.compress(TILE_BYTES))


def test_upstream_down_is_502(client, user_headers):
    r = client.get("/api/public-land/boom", headers=user_headers)
    assert r.status_code == 502
    assert r.json()["detail"] == "public-land service unavailable"


# --- usage statistics --------------------------------------------------------

def test_admin_stats_needs_admin(client, user_headers):
    assert client.get("/admin/stats").status_code == 401
    assert client.get("/admin/stats", headers=user_headers).status_code == 403


def test_admin_stats_counts_requests_per_endpoint(client, user_headers, admin_headers):
    assert client.delete("/admin/stats", headers=admin_headers).status_code == 204
    for parcel_id in (1, 2, 3):
        client.get(f"/api/parcels/{parcel_id}", headers=user_headers)
    client.get("/api/parcels/4")  # no token: 401
    client.get("/tiles/parcels/14/4089/5850", headers=user_headers)
    client.get("/tiles/nope/1/2/3", headers=user_headers)  # Martin 404

    r = client.get("/admin/stats", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    rows = {(e["method"], e["endpoint"]): e for e in body["endpoints"]}

    parcels = rows[("GET", "/api/parcels/{id}")]
    assert parcels["requests"] == 4
    assert parcels["status_2xx"] == 3
    assert parcels["status_4xx"] == 1 and parcels["unauthorized"] == 1
    assert parcels["avg_ms"] >= 0 and parcels["max_ms"] >= parcels["avg_ms"]

    assert rows[("GET", "/tiles/parcels/{z}/{x}/{y}")]["status_2xx"] == 1
    assert rows[("GET", "/tiles/*")]["status_4xx"] == 1  # unknown source isn't its own row
    assert rows[("DELETE", "/admin/stats")]["requests"] == 1
    assert body["total_requests"] == sum(e["requests"] for e in body["endpoints"])


def test_stats_accumulate_across_flushes(client, user_headers, admin_headers):
    client.delete("/admin/stats", headers=admin_headers)
    client.get("/api/parcels/search?q=a", headers=user_headers)
    client.get("/admin/stats", headers=admin_headers)  # flushes
    client.get("/api/parcels/search?q=b", headers=user_headers)
    rows = {e["endpoint"]: e for e in client.get("/admin/stats", headers=admin_headers).json()["endpoints"]}
    assert rows["/api/parcels/search"]["requests"] == 2


@pytest.mark.parametrize(
    "path,status,expected",
    [
        ("/api/parcels/123", 200, "/api/parcels/{id}"),
        ("/api/parcels/search", 200, "/api/parcels/search"),
        ("/api/parcels/../etc/passwd", 404, "/api/parcels/*"),
        ("/api/public-land/properties/69650000", 200, "/api/public-land/properties/{id}"),
        ("/api/public-land/land/at", 200, "/api/public-land/land/at"),
        ("/api/other/x", 404, "/api/*"),
        ("/tiles/dnr_public_land/10/250/370", 200, "/tiles/dnr_public_land/{z}/{x}/{y}"),
        ("/tiles/dnr_public_land/10/250/370", 401, "/tiles/dnr_public_land/{z}/{x}/{y}"),
        ("/tiles/made_up_source/1/2/3", 404, "/tiles/*"),
        ("/tiles/parcels", 200, "/tiles/parcels"),
        ("/auth/users/7", 200, "/auth/users/{id}"),
        ("/api/wildlife/cameras", 200, "/api/wildlife/cameras"),
        ("/api/wildlife/cameras/12/photos", 201, "/api/wildlife/cameras/{id}/photos"),
        ("/api/wildlife/photos/99/image", 200, "/api/wildlife/photos/{id}/image"),
        ("/auth/login", 200, "/auth/login"),
        ("/wp-admin.php", 404, "/*"),
    ],
)
def test_endpoint_templates(path, status, expected):
    assert endpoint_for(path, status) == expected


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "database": "ok"}


# --- wildlife photos -----------------------------------------------------------

def test_wildlife_route_takes_photos_up_to_5_mb(client, user_headers):
    photo = b"j" * (1024 * 1024)  # echo() decodes the body, so ASCII stands in for a JPEG
    r = client.post("/api/wildlife/identify", content=photo, headers={**user_headers, "Content-Type": "image/jpeg"})
    assert r.status_code == 200
    body = r.json()
    assert (body["upstream"], body["path"], len(body["body"])) == ("wildlife", "/identify", len(photo))
    assert body["headers"]["x-user-id"] == "42"


def test_wildlife_route_refuses_bigger_photos_and_needs_a_token(client, user_headers):
    big = b"j" * (5 * 1024 * 1024 + 1)
    assert client.post("/api/wildlife/identify", content=big, headers=user_headers).status_code == 413
    assert client.post("/api/wildlife/identify", content=b"j").status_code == 401
