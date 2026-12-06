# services/

Custom backend services go here, one folder per service. The map draws its layers from Martin's
vector tiles; services add search, lookups and (later) uploads and auth.

| Service | Status |
|---------|--------|
| [`gateway`](gateway/README.md) | Built: single entry point; JWT access control; per-endpoint usage stats at `/admin/stats`. |
| [`auth`](auth/README.md) | Built: accounts, sign-in, RS256 JWTs, admin role. |
| [`parcel`](parcel/README.md) | Built: owner/address/parcel ID search, point lookup, parcel details. |
| [`public-land`](public-land/README.md) | Built (DNR land): property search and summaries, public land nearby by activity, access rules at a point. County forest and federal land still to come. |
| others  | Planned (below). |

Planned services:

| Service       | Purpose |
|---------------|---------|
| `camera`      | Trail-camera pins on parcels and bulk photo upload; publishes upload events to Kafka. |
| `ml-worker`   | Kafka consumer: MegaDetector (empty-photo filter) + SpeciesNet tagging, and the owner-name classifier that replaces the rule-based `likely_public` flag. |

Kubernetes manifests for these will live in `infra/k8s/`.
