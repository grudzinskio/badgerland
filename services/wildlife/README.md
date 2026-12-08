# Wildlife service

The machine-learning service: trail cameras on the map, and the animals in their photos. Users place
cameras on the map and upload photos to them. Each photo goes to
[Amazon Rekognition](https://aws.amazon.com/rekognition/), a pretrained image-recognition model run
by AWS (`DetectLabels`). The service picks out the animals, with their confidence and where each one
is in the photo, and saves the photo and results with the camera in PostGIS. In the web map, camera
icons sit on the map; clicking one shows its photos with the animals outlined. Each user sees only
their own cameras. Python 3.13, FastAPI, boto3, psycopg 3.

```bash
docker compose up -d wildlife               # from the repo root; http://localhost:8004
docker compose up -d --build wildlife       # after code changes
docker compose run --rm wildlife pytest     # tests (a fake Rekognition; no AWS calls, no cost)
```

Interactive API docs: <http://localhost:8004/docs>.

## Endpoints

| Method and path | What it does |
|-----------------|--------------|
| `GET /health` | `{"status":"ok"}`, or 503 if the database is unreachable. |
| `GET /cameras` | Your cameras, oldest first: `id`, `name`, `lon`, `lat`, `photo_count`, `last_photo_at`, and `last_animal` (the most likely animal in the newest photo that had one). |
| `POST /cameras` | Place a camera: `{"name": "Ridge stand", "lon": -89.61, "lat": 46.04}`. 201 with the camera; 409 past 50 cameras. |
| `PATCH /cameras/{id}` | Rename (`name`) and/or move (`lon` and `lat` together). |
| `DELETE /cameras/{id}` | Remove a camera and all its photos. |
| `POST /cameras/{id}/photos` | Upload a photo to a camera. The body is the photo itself (JPEG or PNG, at most 5 MB). Rekognition identifies the animals, the photo and results are saved, and 201 returns the photo (below) plus `photos_left_today`. 409 past 300 saved photos. |
| `GET /cameras/{id}/photos` | The camera's photos, newest first: `id`, `uploaded_at`, `animals`, `labels` (no image data). |
| `GET /photos/{id}/image` | The photo itself. |
| `DELETE /photos/{id}` | Delete a photo. |
| `POST /identify` | The same identification for one photo, without saving anything. |

`animals` are most confident first: `name`, `confidence` in %, `count` outlined, and `boxes` as
fractions of the photo's width and height. `labels` is everything Rekognition saw, scene and
objects included.

Through the gateway these are `/api/wildlife/...`, for signed-in users only. The gateway passes the
user as `X-User-Id`, and every camera and photo belongs to that user: another user's camera or
photo is a 404.

```bash
API=http://localhost:8080/api/wildlife; AUTH="Authorization: Bearer $TOKEN"
curl -s -X POST $API/cameras -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"name": "Ridge stand", "lon": -89.61, "lat": 46.04}'                     # -> {"id": 1, ...}
curl -s -X POST $API/cameras/1/photos -H "$AUTH" -H 'Content-Type: image/jpeg' --data-binary @IMG_0042.JPG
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

## How animals are picked out

An animal is a label in Rekognition's "Animals and Pets" category, or one whose parent label is
Animal, Mammal, Bird and so on. Generic labels ("Animal", "Mammal") are left out when a specific one
("Deer") is there. Rekognition often outlines an animal under a less likely label ("Antelope")
while its best guess ("Deer") has no outline; the outline is then moved to the best guess.

## Storage

Cameras and photos are in the `wildlife` schema (`db/init/09_wildlife.sql`), which the service
creates at startup, so a database made before it gets the tables too. It is not in `public`, so
Martin never publishes camera locations as tiles. Photos are stored in the database (`bytea`); the
web app scales them to at most 1600 px first (about 0.3 MB each). Limits per user: 50 cameras, 300
photos.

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
| `DATABASE_URL` | required for cameras | built from `.env` in compose |
| `AWS_REGION` | `us-east-1` | Rekognition region |
| `MAX_CAMERAS_PER_USER`, `MAX_PHOTOS_PER_USER` | `50`, `300` | |
| `PHOTO_DAILY_LIMIT` | `300` | Photos per UTC day |
| `MIN_CONFIDENCE` | `60` | Labels below this confidence (%) are dropped |
