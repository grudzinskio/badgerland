"""Cameras on the map and the photos uploaded to them."""

from tests.fakes import DEER_PHOTO, JPEG, PNG, FakeRekognition, use


def place(client, who, name="Ridge stand", lon=-89.6, lat=46.04):
    r = client.post("/cameras", json={"name": name, "lon": lon, "lat": lat}, headers=who)
    assert r.status_code == 201, r.text
    return r.json()


def test_cameras_need_the_gateways_user(client):
    assert client.get("/cameras").status_code == 401


def test_place_list_rename_move_delete(client, alice):
    cam = place(client, alice)
    assert (cam["name"], cam["lon"], cam["lat"], cam["photo_count"], cam["last_animal"]) == (
        "Ridge stand", -89.6, 46.04, 0, None)

    r = client.patch(f"/cameras/{cam['id']}", json={"name": "Creek crossing", "lon": -89.5, "lat": 46.1}, headers=alice)
    assert (r.json()["name"], r.json()["lon"], r.json()["lat"]) == ("Creek crossing", -89.5, 46.1)
    assert client.patch(f"/cameras/{cam['id']}", json={"lon": -89.5}, headers=alice).status_code == 422

    assert [c["name"] for c in client.get("/cameras", headers=alice).json()] == ["Creek crossing"]
    assert client.delete(f"/cameras/{cam['id']}", headers=alice).status_code == 204
    assert client.get("/cameras", headers=alice).json() == []


def test_bad_camera_input(client, alice):
    assert client.post("/cameras", json={"name": "", "lon": 0, "lat": 0}, headers=alice).status_code == 422
    assert client.post("/cameras", json={"name": "x", "lon": 200, "lat": 0}, headers=alice).status_code == 422


def test_users_only_see_their_own_cameras_and_photos(client, alice, bob):
    use(FakeRekognition(DEER_PHOTO))
    cam = place(client, alice)
    photo = client.post(f"/cameras/{cam['id']}/photos", content=JPEG, headers=alice).json()

    assert client.get("/cameras", headers=bob).json() == []
    for method, path in [
        ("get", f"/cameras/{cam['id']}/photos"),
        ("patch", f"/cameras/{cam['id']}"),
        ("delete", f"/cameras/{cam['id']}"),
        ("get", f"/photos/{photo['id']}/image"),
        ("delete", f"/photos/{photo['id']}"),
    ]:
        kwargs = {"json": {"name": "mine now"}} if method == "patch" else {}
        assert getattr(client, method)(path, headers=bob, **kwargs).status_code == 404, path
    assert client.post(f"/cameras/{cam['id']}/photos", content=JPEG, headers=bob).status_code == 404


def test_upload_identifies_and_saves_the_photo(client, alice):
    fake = use(FakeRekognition(DEER_PHOTO))
    cam = place(client, alice)

    r = client.post(f"/cameras/{cam['id']}/photos", content=JPEG, headers=alice)
    assert r.status_code == 201
    photo = r.json()
    assert [a["name"] for a in photo["animals"]] == ["Deer"]
    assert photo["photos_left_today"] == 4
    assert len(fake.calls) == 1

    listed = client.get(f"/cameras/{cam['id']}/photos", headers=alice).json()
    assert [(p["id"], p["animals"][0]["name"]) for p in listed] == [(photo["id"], "Deer")]

    image = client.get(f"/photos/{photo['id']}/image", headers=alice)
    assert (image.status_code, image.headers["content-type"], image.content) == (200, "image/jpeg", JPEG)

    cam = client.get("/cameras", headers=alice).json()[0]
    assert (cam["photo_count"], cam["last_animal"]) == (1, "Deer")


def test_photo_without_animals_and_png(client, alice):
    use(FakeRekognition({"Labels": [{"Name": "Snow", "Confidence": 90.0, "Instances": [], "Parents": []}]}))
    cam = place(client, alice)
    photo = client.post(f"/cameras/{cam['id']}/photos", content=PNG, headers=alice).json()
    assert photo["animals"] == []
    assert client.get(f"/photos/{photo['id']}/image", headers=alice).headers["content-type"] == "image/png"
    assert client.get("/cameras", headers=alice).json()[0]["last_animal"] is None


def test_bad_photo_is_not_saved_or_sent(client, alice):
    fake = use(FakeRekognition(DEER_PHOTO))
    cam = place(client, alice)
    assert client.post(f"/cameras/{cam['id']}/photos", content=b"GIF89a", headers=alice).status_code == 415
    assert fake.calls == []
    assert client.get(f"/cameras/{cam['id']}/photos", headers=alice).json() == []


def test_failed_identification_saves_nothing(client, alice):
    from botocore.exceptions import NoCredentialsError

    use(FakeRekognition(error=NoCredentialsError()))
    cam = place(client, alice)
    assert client.post(f"/cameras/{cam['id']}/photos", content=JPEG, headers=alice).status_code == 503
    assert client.get(f"/cameras/{cam['id']}/photos", headers=alice).json() == []


def test_deleting_a_photo_or_camera(client, alice):
    use(FakeRekognition(DEER_PHOTO))
    cam = place(client, alice)
    ids = [client.post(f"/cameras/{cam['id']}/photos", content=JPEG, headers=alice).json()["id"] for _ in range(2)]
    assert client.delete(f"/photos/{ids[0]}", headers=alice).status_code == 204
    assert [p["id"] for p in client.get(f"/cameras/{cam['id']}/photos", headers=alice).json()] == [ids[1]]
    client.delete(f"/cameras/{cam['id']}", headers=alice)
    assert client.get(f"/photos/{ids[1]}/image", headers=alice).status_code == 404  # went with the camera
