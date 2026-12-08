"""Tests with a fake Rekognition client: no AWS calls, no cost."""

import pytest
from botocore.exceptions import ClientError, NoCredentialsError
from fastapi.testclient import TestClient

from app.main import DailyQuota, app

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100

DEER_PHOTO = {
    "Labels": [
        {"Name": "Plant", "Confidence": 99.1, "Instances": [], "Parents": [], "Categories": [{"Name": "Plants and Flowers"}]},
        {
            "Name": "Deer", "Confidence": 97.43, "Parents": [{"Name": "Animal"}, {"Name": "Mammal"}, {"Name": "Wildlife"}],
            "Categories": [{"Name": "Animals and Pets"}],
            "Instances": [
                {"BoundingBox": {"Left": 0.1, "Top": 0.2, "Width": 0.3, "Height": 0.4}, "Confidence": 97},
                {"BoundingBox": {"Left": 0.6, "Top": 0.25, "Width": 0.2, "Height": 0.3}, "Confidence": 91},
            ],
        },
        {"Name": "Animal", "Confidence": 97.43, "Instances": [], "Parents": [], "Categories": [{"Name": "Animals and Pets"}]},
        {"Name": "Mammal", "Confidence": 97.43, "Instances": [], "Parents": [{"Name": "Animal"}], "Categories": [{"Name": "Animals and Pets"}]},
        {"Name": "Woodland", "Confidence": 80.0, "Instances": [], "Parents": [{"Name": "Outdoors"}], "Categories": [{"Name": "Nature and Outdoors"}]},
    ]
}


class FakeRekognition:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response or {"Labels": []}, error, []

    def detect_labels(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def client():
    app.state.quota = DailyQuota(5)
    with TestClient(app) as c:
        yield c
    app.state.rekognition = None


def use(fake: FakeRekognition) -> FakeRekognition:
    app.state.rekognition = fake
    return fake


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_identifies_animals_and_keeps_all_labels(client):
    fake = use(FakeRekognition(DEER_PHOTO))
    r = client.post("/identify", content=JPEG, headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 200
    body = r.json()
    assert [a["name"] for a in body["animals"]] == ["Deer"]  # generic Animal/Mammal left out
    deer = body["animals"][0]
    assert (deer["confidence"], deer["count"]) == (97.4, 2)
    assert deer["boxes"][0] == {"left": 0.1, "top": 0.2, "width": 0.3, "height": 0.4}
    assert [l["name"] for l in body["labels"]][:2] == ["Plant", "Deer"]
    assert body["photos_left_today"] == 4
    assert fake.calls[0]["Image"] == {"Bytes": JPEG}


def test_only_generic_animal_labels_still_count(client):
    use(FakeRekognition({"Labels": [{"Name": "Animal", "Confidence": 70.0, "Instances": [], "Parents": []}]}))
    animals = client.post("/identify", content=PNG).json()["animals"]
    assert [(a["name"], a["count"]) for a in animals] == [("Animal", 0)]


def test_photo_without_animals(client):
    use(FakeRekognition({"Labels": [{"Name": "Tree", "Confidence": 95.0, "Instances": [], "Parents": [{"Name": "Plant"}]}]}))
    body = client.post("/identify", content=JPEG).json()
    assert body["animals"] == []
    assert body["labels"] == [{"name": "Tree", "confidence": 95.0}]


@pytest.mark.parametrize(
    ("content", "status"),
    [(b"", 400), (b"GIF89a" + b"\x00" * 10, 415), (JPEG + b"\x00" * (5 * 1024 * 1024), 413)],
)
def test_bad_uploads_are_refused_before_calling_aws(client, content, status):
    fake = use(FakeRekognition(DEER_PHOTO))
    assert client.post("/identify", content=content).status_code == status
    assert fake.calls == []


def test_daily_limit(client):
    use(FakeRekognition(DEER_PHOTO))
    for left in (4, 3, 2, 1, 0):
        assert client.post("/identify", content=JPEG).json()["photos_left_today"] == left
    r = client.post("/identify", content=JPEG)
    assert r.status_code == 429


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (NoCredentialsError(), 503),
        (ClientError({"Error": {"Code": "AccessDeniedException"}}, "DetectLabels"), 503),
        (ClientError({"Error": {"Code": "InvalidImageFormatException"}}, "DetectLabels"), 422),
        (ClientError({"Error": {"Code": "ThrottlingException"}}, "DetectLabels"), 502),
    ],
)
def test_aws_errors(client, error, status):
    use(FakeRekognition(error=error))
    assert client.post("/identify", content=JPEG).status_code == status
    # A failed call doesn't use up the day's photos.
    assert app.state.quota.used == 0


def test_missing_credentials_are_looked_up_again(client, monkeypatch):
    use(FakeRekognition(error=NoCredentialsError()))
    assert client.post("/identify", content=JPEG).status_code == 503
    assert app.state.rekognition is None  # the next photo builds a new client
    monkeypatch.setattr("app.main.rekognition_client", lambda: FakeRekognition(DEER_PHOTO))
    assert client.post("/identify", content=JPEG).status_code == 200


def test_outline_goes_to_the_most_likely_animal_and_parts_are_not_animals(client):
    box = {"Left": 0.2, "Top": 0.1, "Width": 0.5, "Height": 0.8}
    use(FakeRekognition({"Labels": [
        {"Name": "Deer", "Confidence": 99.9, "Instances": [], "Parents": [{"Name": "Mammal"}], "Categories": [{"Name": "Animals and Pets"}]},
        {"Name": "Antelope", "Confidence": 99.7, "Parents": [{"Name": "Mammal"}], "Categories": [{"Name": "Animals and Pets"}],
         "Instances": [{"BoundingBox": box, "Confidence": 99}]},
        {"Name": "Elk", "Confidence": 99.4, "Parents": [{"Name": "Mammal"}], "Categories": [{"Name": "Animals and Pets"}],
         "Instances": [{"BoundingBox": {**box, "Left": 0.21}, "Confidence": 90}]},
        {"Name": "Antler", "Confidence": 95.6, "Instances": [], "Parents": [], "Categories": [{"Name": "Animals and Pets"}]},
    ]}))
    body = client.post("/identify", content=JPEG).json()
    assert [(a["name"], a["count"]) for a in body["animals"]] == [("Deer", 1), ("Antelope", 0), ("Elk", 0)]
    assert body["animals"][0]["boxes"][0]["left"] == 0.2
    assert "Antler" in [l["name"] for l in body["labels"]]
