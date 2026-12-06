# services/

Custom backend services go here, one folder per service. The map draws its layers from Martin's
vector tiles; services add search, lookups and (later) uploads and auth.

| Service | Status |
|---------|--------|
| [`parcel`](parcel/README.md) | Built: owner/address/parcel ID search, point lookup, parcel details. |
| others  | Planned (below). |

Planned services:

| Service       | Purpose |
|---------------|---------|
| `auth`        | User accounts and JWT issuing/validation for the other services. |
| `public-land` | DNR, county forest and federal public land queries and access info. |
| `camera`      | Trail-camera pins on parcels and bulk photo upload; publishes upload events to Kafka. |
| `ml-worker`   | Kafka consumer: MegaDetector (empty-photo filter) + SpeciesNet tagging, and the owner-name classifier that replaces the rule-based `likely_public` flag. |

Kubernetes manifests for these will live in `infra/k8s/`.
