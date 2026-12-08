"""Fake photos and a fake Rekognition client, so tests make no AWS calls and cost nothing."""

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


def use(fake: FakeRekognition) -> FakeRekognition:
    from app.main import app

    app.state.rekognition = fake
    return fake
