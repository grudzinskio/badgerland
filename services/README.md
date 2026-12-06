# services/

Custom backend services go here, one folder per service. None are built yet; today the map
reads vector tiles straight from Martin.

Planned services:

| Service       | Purpose |
|---------------|---------|
| `auth`        | User accounts and JWT issuing/validation for the other services. |
| `parcel`      | Parcel lookup API: search by owner/ID/address, parcel details by click point. |
| `public-land` | DNR, county forest and federal public land queries and access info. |
| `camera`      | Trail-camera pins on parcels and bulk photo upload; publishes upload events to Kafka. |
| `ml-worker`   | Kafka consumer: MegaDetector (empty-photo filter) + SpeciesNet tagging, and the owner-name classifier that replaces the rule-based `likely_public` flag. |

Kubernetes manifests for these will live in `infra/k8s/`.
