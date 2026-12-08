# Wildlife service

The machine-learning service: which animals are in a trail-camera photo. It sends the photo to
[Amazon Rekognition](https://aws.amazon.com/rekognition/), a pretrained image-recognition model run
by AWS (`DetectLabels`). It then picks out the animals, with their confidence and where each one is
in the photo. The web map shows them outlined on the photo ("Trail cam photo" in the side panel).
Python 3.13, FastAPI, boto3.

```bash
docker compose up -d wildlife               # from the repo root; http://localhost:8004
docker compose up -d --build wildlife       # after code changes
docker compose run --rm wildlife pytest     # tests (a fake Rekognition; no AWS calls, no cost)
```

Interactive API docs: <http://localhost:8004/docs>.

## Endpoints

| Method and path | What it does |
|-----------------|--------------|
| `GET /health` | `{"status":"ok"}` |
| `POST /identify` | The request body is the photo itself (JPEG or PNG, at most 5 MB). Returns `animals` (most confident first: `name`, `confidence` in %, `count` outlined, and `boxes` as fractions of the photo's width and height), all `labels` Rekognition saw (scene and objects too), and `photos_left_today`. |

Through the gateway it is `POST /api/wildlife/identify`, for signed-in users only.

```bash
curl -s -X POST http://localhost:8080/api/wildlife/identify -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: image/jpeg' --data-binary @IMG_0042.JPG
```

```json
{
  "animals": [
    {"name": "Deer", "confidence": 98.6, "count": 1,
     "boxes": [{"left": 0.21, "top": 0.03, "width": 0.56, "height": 0.89}]}
  ],
  "labels": [{"name": "Deer", "confidence": 98.6}, {"name": "Grass", "confidence": 97.1}, "..."],
  "photos_left_today": 299
}
```

| Status | When |
|--------|------|
| 400 | Empty body |
| 413 | Photo over 5 MB. The web map scales big photos down before sending them. |
| 415 | Not a JPEG or PNG |
| 422 | Rekognition couldn't read the photo |
| 429 | Today's photo limit is used up (`PHOTO_DAILY_LIMIT`), or the gateway's per-user photo rate limit was hit |
| 503 | No AWS credentials, or not allowed to call Rekognition |
| 502 | Rekognition failed or couldn't be reached |

An animal is a label in Rekognition's "Animals and Pets" category, or one whose parent label is
Animal, Mammal, Bird and so on. Generic labels ("Animal", "Mammal") are left out when a specific one
("Deer") is there.

## AWS credentials and cost

The service uses boto3's usual credential chain. On the AWS deployment that is the EC2 instance's
IAM role, which may call Rekognition and nothing else, so no keys are stored anywhere (see
[docs/DEPLOY.md](../../docs/DEPLOY.md)). Run locally without credentials, it answers 503.

Each photo costs about $0.001. Three limits keep the bill small:

- The service accepts at most `PHOTO_DAILY_LIMIT` photos a day (default 300, so at most $0.30 a
  day). The count is kept per process, and production runs one.
- The gateway allows each user 10 photos at once, then 6 a minute, and all users together 30 a
  minute.
- A failed call doesn't use up the day's quota.

## Configuration (environment)

| Variable | Default | |
|----------|---------|---|
| `AWS_REGION` | `us-east-1` | Rekognition region |
| `PHOTO_DAILY_LIMIT` | `300` | Photos per UTC day |
| `MIN_CONFIDENCE` | `60` | Labels below this confidence (%) are dropped |
