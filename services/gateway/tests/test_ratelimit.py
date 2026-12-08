import json

import pytest

from app.ratelimit import RateLimiter


@pytest.fixture
def real_limits(client):
    """Default limits for one test, then back to the effectively-off test setting."""
    previous = client.app.state.limiter
    client.app.state.limiter = RateLimiter()
    yield client.app.state.limiter
    client.app.state.limiter = previous


# --- the limiter ---------------------------------------------------------------

def test_bucket_allows_burst_then_waits(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.ratelimit.time.monotonic", lambda: now[0])
    limiter = RateLimiter()
    rule = limiter.rules["login-account"]  # 5 per minute, burst 5
    assert all(limiter.hit("login-account", "a") == 0 for _ in range(int(rule.burst)))
    wait = limiter.hit("login-account", "a")
    assert wait == pytest.approx(12, abs=0.01)  # one token every 60/5 s
    assert limiter.hit("login-account", "b") == 0  # other keys are separate
    now[0] += 12
    assert limiter.hit("login-account", "a") == 0  # refilled


def test_scale_and_disable():
    assert RateLimiter(scale=2).rules["api"].burst == 2 * RateLimiter().rules["api"].burst
    off = RateLimiter(enabled=False)
    assert all(off.hit("login-account", "x") == 0 for _ in range(100))


# --- through the gateway ---------------------------------------------------------

def login(client, email, **headers):
    return client.post("/auth/login", json={"email": email, "password": "pw"}, headers=headers)


def test_password_guessing_on_one_account_is_limited(client, real_limits):
    for _ in range(5):
        assert login(client, "victim@example.com").status_code == 200
    r = login(client, "VICTIM@example.com")  # same account, any case
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1
    assert r.json()["detail"].startswith("Too many requests")
    assert login(client, "someone-else@example.com").status_code == 200


def test_forwarded_for_header_cannot_dodge_ip_limit(client, real_limits):
    # Without a trusted proxy configured, X-Forwarded-For is ignored.
    codes = [login(client, f"user{i}@example.com", **{"X-Forwarded-For": f"10.0.0.{i}"}).status_code for i in range(31)]
    assert codes[:30] == [200] * 30
    assert codes[30] == 429


def test_api_is_limited_per_user(client, real_limits, fake_auth):
    alice = {"Authorization": f"Bearer {fake_auth.token(sub='alice')}"}
    bob = {"Authorization": f"Bearer {fake_auth.token(sub='bob')}"}
    burst = int(real_limits.rules["api"].burst)
    assert all(client.get("/api/parcels/1", headers=alice).status_code == 200 for _ in range(burst))
    assert client.get("/api/parcels/1", headers=alice).status_code == 429
    assert client.get("/api/public-land/properties/1", headers=alice).status_code == 429  # same budget
    assert client.get("/api/parcels/1", headers=bob).status_code == 200
    # Tiles have their own, larger budget.
    assert client.get("/tiles/parcels/14/4089/5850", headers=alice).status_code == 200


def test_rate_limited_requests_are_counted(client, real_limits, fake_auth, admin_headers):
    client.delete("/admin/stats", headers=admin_headers)
    for _ in range(7):
        login(client, "counted@example.com")
    rows = {e["endpoint"]: e for e in client.get("/admin/stats", headers=admin_headers).json()["endpoints"]}
    assert rows["/auth/login"]["requests"] == 7
    assert rows["/auth/login"]["rate_limited"] == 2


def test_oversized_body_is_refused(client):
    r = client.post("/auth/register", content=json.dumps({"email": "x" * 70_000}), headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_only_photo_uploads_use_the_photo_limit(client, real_limits, fake_auth):
    carol = {"Authorization": f"Bearer {fake_auth.token(sub='carol')}"}
    burst = int(real_limits.rules["photos"].burst)
    for _ in range(burst):
        assert client.post("/api/wildlife/cameras/1/photos", content=b"j", headers=carol).status_code == 200
    assert client.post("/api/wildlife/cameras/1/photos", content=b"j", headers=carol).status_code == 429
    assert client.post("/api/wildlife/identify", content=b"j", headers=carol).status_code == 429  # same budget
    # Browsing cameras and saved photos is an ordinary API call.
    assert client.get("/api/wildlife/cameras", headers=carol).status_code == 200
    assert client.get("/api/wildlife/photos/3/image", headers=carol).status_code == 200
