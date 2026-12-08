# services/

The backend services, one folder per service. Each is a small FastAPI app with its own Dockerfile,
tests and README. The web map reaches them only through the gateway.

| Service | What it does |
|---------|--------------|
| [`gateway`](gateway/README.md) | Single entry point: JWT access control, rate limits, per-endpoint usage stats at `/admin/stats`, routing. |
| [`auth`](auth/README.md) | Accounts, sign-in, RS256 JWTs, admin role. |
| [`parcel`](parcel/README.md) | Owner, address and parcel ID search; the parcel at a point; parcel details. |
| [`public-land`](public-land/README.md) | DNR property search and summaries, public land nearby by activity, access rules at a point. |
| [`wildlife`](wildlife/README.md) | Trail cameras and their photos; identifies the animals with Amazon Rekognition. |

Map tiles come from [Martin](https://maplibre.org/martin/), configured in `martin/`.
