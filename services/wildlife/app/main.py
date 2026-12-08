"""Wildlife service: what animals are in a trail-camera photo.

POST a JPEG or PNG to /identify; the service asks Amazon Rekognition (a pretrained
image-recognition model run by AWS) for the labels it sees, picks out the animals,
and returns them with their confidence and where they are in the photo.

AWS credentials come from the usual boto3 chain. On the EC2 deployment that is the
instance's IAM role, which only allows rekognition:DetectLabels; no keys are stored.
Each photo costs about $0.001, so PHOTO_DAILY_LIMIT caps the photos per day.
"""

import asyncio
import os
from datetime import date
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, NoRegionError
from fastapi import FastAPI, HTTPException, Request, status
from pydantic import BaseModel

MAX_BYTES = 5 * 1024 * 1024  # Rekognition's limit for an image sent in the request
MIN_CONFIDENCE = float(os.environ.get("MIN_CONFIDENCE", "60"))
DAILY_LIMIT = int(os.environ.get("PHOTO_DAILY_LIMIT", "300"))

# Rekognition tags each label with categories and parent labels; these mark animals.
ANIMAL_CATEGORIES = {"Animals and Pets"}
ANIMAL_PARENTS = {"Animal", "Mammal", "Bird", "Wildlife", "Reptile", "Amphibian", "Fish", "Insect"}
# Labels too generic to be worth listing as "the animal".
GENERIC = {"Animal", "Mammal", "Wildlife", "Vertebrate"}
# Parts of an animal: kept as labels, not listed as animals.
PARTS = {"Antler", "Horn", "Fur", "Feather", "Beak", "Paw", "Claw", "Tusk", "Wing", "Tail", "Hoof"}


class Box(BaseModel):
    left: float    # fractions of the photo's width/height, from the top-left corner
    top: float
    width: float
    height: float


class Animal(BaseModel):
    name: str
    confidence: float
    count: int           # how many were outlined (0 when Rekognition only knows it's there)
    boxes: list[Box]


class Label(BaseModel):
    name: str
    confidence: float


class Identification(BaseModel):
    animals: list[Animal]       # most confident first; empty if no animal was seen
    labels: list[Label]         # everything Rekognition saw: scene, objects, animals
    photos_left_today: int


def sniff(image: bytes) -> str | None:
    if image.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    return None


def is_animal(label: dict[str, Any]) -> bool:
    categories = {c.get("Name") for c in label.get("Categories", [])}
    parents = {p.get("Name") for p in label.get("Parents", [])}
    return bool(categories & ANIMAL_CATEGORIES or parents & ANIMAL_PARENTS or label.get("Name") in ANIMAL_PARENTS)


def overlap(a: Box, b: Box) -> float:
    """Intersection over union of two boxes: 1 for the same box, 0 for disjoint ones."""
    w = max(0.0, min(a.left + a.width, b.left + b.width) - max(a.left, b.left))
    h = max(0.0, min(a.top + a.height, b.top + b.height) - max(a.top, b.top))
    inter = w * h
    union = a.width * a.height + b.width * b.height - inter
    return inter / union if union > 0 else 0.0


def summarize(response: dict[str, Any], photos_left: int) -> Identification:
    labels = sorted(response.get("Labels", []), key=lambda l: -l.get("Confidence", 0))
    animals = []
    for label in labels:
        if not is_animal(label) or label["Name"] in GENERIC or label["Name"] in PARTS:
            continue
        boxes = [
            Box(
                left=i["BoundingBox"]["Left"], top=i["BoundingBox"]["Top"],
                width=i["BoundingBox"]["Width"], height=i["BoundingBox"]["Height"],
            )
            for i in label.get("Instances", [])
            if "BoundingBox" in i
        ]
        animals.append(Animal(name=label["Name"], confidence=round(label["Confidence"], 1), count=len(boxes), boxes=boxes))
    # Rekognition often outlines an animal under a less likely label ("Antelope") and gives
    # the most likely one ("Deer") no outline. Move those outlines to the most likely animal,
    # so the photo is labelled with the best guess.
    if animals and not animals[0].boxes:
        moved: list[Box] = []
        for other in animals[1:]:
            for box in other.boxes:
                if all(overlap(box, m) < 0.5 for m in moved):
                    moved.append(box)
        animals[0].boxes, animals[0].count = moved, len(moved)
    if animals:
        for other in animals[1:]:
            other.boxes = [b for b in other.boxes if all(overlap(b, t) < 0.5 for t in animals[0].boxes)]
            other.count = len(other.boxes)
    # A photo with only generic labels ("Animal", "Mammal") still has an animal in it.
    if not animals:
        for label in labels:
            if label["Name"] in GENERIC:
                animals.append(Animal(name=label["Name"], confidence=round(label["Confidence"], 1), count=0, boxes=[]))
                break
    return Identification(
        animals=animals,
        labels=[Label(name=l["Name"], confidence=round(l["Confidence"], 1)) for l in labels],
        photos_left_today=photos_left,
    )


class DailyQuota:
    """Photos per UTC day, counted in this process (one worker in production)."""

    def __init__(self, limit: int) -> None:
        self.limit, self.day, self.used = limit, date.today(), 0

    def take(self) -> int:
        """Use one photo; returns how many are left today. Raises 429 when none are."""
        today = date.today()
        if today != self.day:
            self.day, self.used = today, 0
        if self.used >= self.limit:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Today's photo limit is used up; try again tomorrow",
            )
        self.used += 1
        return self.limit - self.used

    def give_back(self) -> None:
        self.used = max(0, self.used - 1)


def rekognition_client():
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
    return boto3.client("rekognition", region_name=region)


app = FastAPI(
    title="BadgerLand wildlife service",
    version="0.1.0",
    description="Identifies animals in trail-camera photos with Amazon Rekognition.",
)
app.state.rekognition = None  # created on first use; tests put a fake here
app.state.quota = DailyQuota(DAILY_LIMIT)


@app.get("/health", tags=["ops"])
async def health():
    return {"status": "ok"}


@app.post(
    "/identify",
    response_model=Identification,
    tags=["photos"],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                        "image/png": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def identify(request: Request) -> Identification:
    """Send the photo itself as the request body (JPEG or PNG, at most 5 MB)."""
    image = await request.body()
    if not image:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Send a JPEG or PNG photo as the request body")
    if len(image) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Photo is larger than 5 MB")
    if sniff(image) is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Only JPEG and PNG photos are supported")

    quota: DailyQuota = request.app.state.quota
    left = quota.take()
    if request.app.state.rekognition is None:
        request.app.state.rekognition = rekognition_client()
    client = request.app.state.rekognition
    try:
        response = await asyncio.to_thread(
            client.detect_labels, Image={"Bytes": image}, MaxLabels=25, MinConfidence=MIN_CONFIDENCE
        )
    except (NoCredentialsError, NoRegionError):
        quota.give_back()
        request.app.state.rekognition = None  # look for credentials again next time (e.g. a role attached later)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Photo identification isn't set up on this server (no AWS credentials)",
        )
    except ClientError as exc:
        quota.give_back()
        code = exc.response.get("Error", {}).get("Code", "")
        if code in ("InvalidImageFormatException", "ImageTooLargeException", "InvalidParameterException"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Rekognition couldn't read this photo")
        if code in ("AccessDeniedException", "UnrecognizedClientException"):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "This server isn't allowed to use Rekognition")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Rekognition failed; try again")
    except BotoCoreError:
        quota.give_back()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Couldn't reach Rekognition; try again")
    return summarize(response, left)
