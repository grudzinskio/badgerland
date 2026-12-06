import pytest

NHSF = 69650000  # Northern Highland State Forest in the fixtures


def names(response):
    return [p["name"] for p in response.json()["results"]]


# --- /health -----------------------------------------------------------------

def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}


# --- /properties/search ------------------------------------------------------

def test_search_by_name(client):
    assert names(client.get("/properties/search", params={"q": "northern"})) == ["Northern Highland State Forest"]


def test_search_words_any_order_larger_first(client):
    # Neither name starts with "state", so the larger property (150 acres) comes first.
    r = client.get("/properties/search", params={"q": "state forest"})
    assert names(r) == ["Northern Highland State Forest", "Kettle Moraine State Forest"]


def test_search_prefers_name_prefix(client):
    r = client.get("/properties/search", params={"q": "kettle forest"})
    assert names(r) == ["Kettle Moraine State Forest"]
    r = client.get("/properties/search", params={"q": "area"})
    # Both contain "area"; neither starts with it, so larger first.
    assert names(r) == ["Willow Flowage Scenic Waters Area", "Rhinelander Fishery Area"]


def test_search_wildcards_are_literal(client):
    assert client.get("/properties/search", params={"q": "%%%"}).json()["results"] == []


def test_search_has_more(client):
    body = client.get("/properties/search", params={"q": "forest", "limit": 1}).json()
    assert len(body["results"]) == 1 and body["has_more"] is True


def test_search_rejects_short_queries(client):
    assert client.get("/properties/search", params={"q": "ab"}).status_code == 422
    assert client.get("/properties/search", params={"q": "a b c"}).status_code == 422


# --- /properties/{id} --------------------------------------------------------

def test_property_detail(client):
    r = client.get(f"/properties/{NHSF}")
    assert r.status_code == 200
    p = r.json()
    assert p["name"] == "Northern Highland State Forest"
    assert p["admin_program"] == "Northern forests"
    assert p["parcels"] == 2
    assert p["gis_acres"] == pytest.approx(150)
    assert p["owned_acres"] == pytest.approx(100)
    assert p["easement_acres"] == pytest.approx(50)
    assert p["hunting_acres"] == pytest.approx(100)   # the easement (1122) is closed to hunting
    assert p["fishing_acres"] == pytest.approx(150)
    assert p["bbox"] == pytest.approx([-89.60, 46.00, -89.57, 46.01], abs=1e-6)
    assert p["geometry"] is None


def test_property_geometry(client):
    p = client.get(f"/properties/{NHSF}", params={"geometry": "true"}).json()
    assert p["geometry"]["type"] == "MultiPolygon"
    assert len(p["geometry"]["coordinates"]) == 2  # two separate pieces


def test_property_missing(client):
    assert client.get("/properties/123456789").status_code == 404


# --- /properties/nearby ------------------------------------------------------

NEAR_RHINELANDER = {"lon": -89.41, "lat": 45.645}


def test_nearby_sorted_by_distance(client):
    body = client.get("/properties/nearby", params=NEAR_RHINELANDER).json()
    assert [p["name"] for p in body["results"]] == ["Rhinelander Fishery Area", "Pine Lake Public Hunting Ground"]
    # 0.01 degrees of longitude at 45.6 N is about 0.78 km.
    assert body["results"][0]["distance_km"] == pytest.approx(0.78, abs=0.05)
    assert body["has_more"] is False


def test_nearby_activity_filter(client):
    body = client.get("/properties/nearby", params={**NEAR_RHINELANDER, "activity": "hunting"}).json()
    assert [p["name"] for p in body["results"]] == ["Pine Lake Public Hunting Ground"]
    assert body["activity"] == "hunting"


def test_nearby_radius(client):
    body = client.get("/properties/nearby", params={**NEAR_RHINELANDER, "radius_km": 60}).json()
    found = [p["name"] for p in body["results"]]
    assert "Northern Highland State Forest" in found
    assert "Kettle Moraine State Forest" not in found


def test_nearby_inside_property_is_zero(client):
    body = client.get("/properties/nearby", params={"lon": -89.595, "lat": 46.005}).json()
    assert body["results"][0]["name"] == "Northern Highland State Forest"
    assert body["results"][0]["distance_km"] == 0


def test_nearby_distance_uses_qualifying_land_only(client):
    # Inside the NHSF easement, which is closed to hunting: the hunting-open part starts 0.015 deg west.
    body = client.get("/properties/nearby", params={"lon": -89.575, "lat": 46.005, "activity": "hunting"}).json()
    nhsf = next(p for p in body["results"] if p["id"] == NHSF)
    assert nhsf["distance_km"] == pytest.approx(1.16, abs=0.05)


def test_nearby_validation(client):
    assert client.get("/properties/nearby", params={**NEAR_RHINELANDER, "activity": "golf"}).status_code == 422
    assert client.get("/properties/nearby", params={**NEAR_RHINELANDER, "radius_km": 500}).status_code == 422


# --- /land/at ----------------------------------------------------------------

def test_land_at_easement(client):
    body = client.get("/land/at", params={"lon": -89.575, "lat": 46.005}).json()
    assert body["on_dnr_land"] is True
    [parcel] = body["parcels"]
    assert parcel["property_id"] == NHSF
    assert parcel["interest_type"] == "DNR easement on private land"
    assert (parcel["fishing_allowed"], parcel["hunting_allowed"]) == (True, False)


def test_land_at_leased_hunting_ground(client):
    [parcel] = client.get("/land/at", params={"lon": -89.418, "lat": 45.662}).json()["parcels"]
    assert parcel["interest_type"] == "Leased public hunting ground"
    assert parcel["hunting_allowed"] is True and parcel["fishing_allowed"] is False


def test_land_at_off_dnr_land(client):
    body = client.get("/land/at", params={"lon": -89.0, "lat": 45.0}).json()
    assert body == {"lon": -89.0, "lat": 45.0, "on_dnr_land": False, "parcels": []}
