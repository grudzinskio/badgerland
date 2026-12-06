import pytest

from app.queries import like_pattern, search_terms


def owners(response):
    return [p["owner_name_1"] for p in response.json()["results"]]


# --- helpers -----------------------------------------------------------------

def test_search_terms_split_and_upper():
    assert search_terms("Smith, john  ") == ["SMITH", "JOHN"]


def test_like_pattern_escapes_wildcards():
    assert like_pattern("100%_A\\B") == "%100\\%\\_A\\\\B%"


# --- /health -----------------------------------------------------------------

def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}


# --- /parcels/search ---------------------------------------------------------

def test_search_matches_all_words_in_any_order(client):
    r = client.get("/parcels/search", params={"q": "john smith"})
    assert r.status_code == 200
    # Owner starting with the first word sorts first: "JOHNSON..." before "SMITH JOHN".
    assert owners(r) == ["JOHNSON SMITHY LLC", "SMITH JOHN"]


def test_search_prefers_owner_prefix(client):
    r = client.get("/parcels/search", params={"q": "smith john"})
    assert owners(r) == ["SMITH JOHN", "JOHNSON SMITHY LLC"]


def test_search_second_owner_and_address(client):
    assert owners(client.get("/parcels/search", params={"q": "mary"})) == ["SMITH JOHN"]
    assert owners(client.get("/parcels/search", params={"q": "123 main"})) == ["SMITH JOHN"]


def test_search_parcel_id(client):
    assert owners(client.get("/parcels/search", params={"q": "003-300"})) == ["STATE OF WISCONSIN"]


def test_search_county_filter_is_case_insensitive(client):
    r = client.get("/parcels/search", params={"q": "smith", "county": "oneida"})
    assert owners(r) == ["JOHNSON SMITHY LLC"]


def test_search_underscore_is_literal(client):
    # Unescaped, "_" would match any character and also find "PURE LAND CO".
    assert owners(client.get("/parcels/search", params={"q": "pure_land"})) == ["PURE_LAND LLC"]


def test_search_parcels_without_owner_sort_last(client):
    # All three contain PURE; the one with no owner matched on its address.
    assert owners(client.get("/parcels/search", params={"q": "pure"})) == ["PURE LAND CO", "PURE_LAND LLC", None]


def test_search_has_more(client):
    r = client.get("/parcels/search", params={"q": "smith", "limit": 1})
    body = r.json()
    assert len(body["results"]) == 1
    assert body["has_more"] is True

    body = client.get("/parcels/search", params={"q": "smith", "limit": 2}).json()
    assert len(body["results"]) == 2
    assert body["has_more"] is False


def test_search_no_results(client):
    body = client.get("/parcels/search", params={"q": "nobody here"}).json()
    assert body["results"] == [] and body["has_more"] is False


def test_search_result_shape(client, parcel_ids):
    p = client.get("/parcels/search", params={"q": "001-100"}).json()["results"][0]
    assert p["id"] == parcel_ids["001-100"]
    assert p["county_name"] == "VILAS"
    west, south, east, north = p["bbox"]
    assert (west, south) == pytest.approx((-89.5, 45.9), abs=1e-6)
    assert east > west and north > south
    lon, lat = p["center"]
    assert west <= lon <= east and south <= lat <= north


def test_search_rejects_short_queries(client):
    assert client.get("/parcels/search", params={"q": "ab"}).status_code == 422
    # Long enough overall, but no word is 3+ characters, so the index can't help.
    assert client.get("/parcels/search", params={"q": "a b c"}).status_code == 422


def test_likely_public_flag(client):
    def flag(pid):
        return client.get("/parcels/search", params={"q": pid}).json()["results"][0]["likely_public"]

    assert flag("003-300") is True    # STATE OF WISCONSIN
    assert flag("004-400") is False   # tribal trust land, not open to the public
    assert flag("001-100") is False   # private owner


# --- /parcels/at -------------------------------------------------------------

def test_at_point_inside_parcel(client, parcel_ids):
    r = client.get("/parcels/at", params={"lon": -89.4995, "lat": 45.9005})
    assert r.status_code == 200
    assert [p["id"] for p in r.json()["parcels"]] == [parcel_ids["001-100"]]


def test_at_point_outside_parcels(client):
    assert client.get("/parcels/at", params={"lon": -88.0, "lat": 44.0}).json()["parcels"] == []


def test_at_point_validates_range(client):
    assert client.get("/parcels/at", params={"lon": -200, "lat": 45}).status_code == 422


# --- /parcels/{id} -----------------------------------------------------------

def test_get_parcel(client, parcel_ids):
    r = client.get(f"/parcels/{parcel_ids['001-100']}")
    assert r.status_code == 200
    body = r.json()
    assert body["owner_name_2"] == "SMITH MARY"
    assert body["geometry"] is None


def test_get_parcel_with_geometry(client, parcel_ids):
    body = client.get(f"/parcels/{parcel_ids['001-100']}", params={"geometry": "true"}).json()
    assert body["geometry"]["type"] == "MultiPolygon"


def test_get_parcel_missing(client):
    assert client.get("/parcels/999999999").status_code == 404
