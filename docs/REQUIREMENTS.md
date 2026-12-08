# Final project requirements and status

The course's requirements for the microservices final project, mapped to how BadgerLand Map meets
them. Update the **Status** column as work lands.

Legend: ✅ done · 🚧 in progress · ⬜ not started

## Minimum requirements (85%)

| # | Requirement | How BadgerLand meets it | Status |
|---|-------------|-------------------------|--------|
| M1 | One or more services with multiple endpoints, and an application that consumes them through REST APIs and/or event streaming (Kafka, websockets). | REST services behind a [gateway](../services/gateway/README.md): [auth](../services/auth/README.md) (register, login, me, users), [parcel](../services/parcel/README.md) (search, lookup by point, details), [public-land](../services/public-land/README.md) (property search, nearby, access at a point), [wildlife](../services/wildlife/README.md) (trail cameras, photos, animals in them), Martin vector tiles. The [web map](../frontend/) consumes them over REST. Kafka arrives with the camera/ML pipeline. | ✅ REST · ⬜ Kafka |
| M2 | Deployed in containerized form on a cloud computing platform. | Every component runs as a container. Deployed on AWS: one EC2 t3.small running the Docker Compose stack, Caddy for HTTPS (Let's Encrypt), only ports 80/443 open. See [DEPLOY.md](DEPLOY.md). | ✅ |
| M3 | Service APIs have access controls (at least one endpoint). | JWT access control: the auth service issues RS256-signed tokens; the gateway requires a valid token for the APIs and tiles, and the `admin` role for `/admin/*` (auth's user management is admin-only too). The web app has a sign-in screen. Rate limits per user, IP and account protect the server and the cloud bill. | ✅ |
| M4 | Usage statistics recorded for each endpoint, available via an administrative endpoint. | The gateway records requests, status classes, denied requests rate-limited requests and latency per endpoint (shared across replicas in PostGIS) and serves them at `GET /admin/stats` (admin only); admins also see them in the web app. | ✅ |

## Additional requirements (15% + extra credit; one or more)

| # | Requirement | Plan | Status |
|---|-------------|------|--------|
| A1 | Container orchestration over multiple containers (Kubernetes). | Manifests in `infra/k8s/`; gateway and services scaled with replicas for the load test. | ⬜ |
| A2 | Storage system in containerized form or from a cloud provider. | PostGIS in a container: 3.57M parcels, DNR land, counties, accounts, usage stats, and trail cameras with their photos. Photos could move to S3 as they grow. | ✅ |
| A3 | Event streaming (Kafka). | Photo uploads publish events; the ML worker consumes them. | ⬜ |
| A4 | Machine learning service. | [Wildlife service](../services/wildlife/README.md): trail cameras placed on the map; each uploaded photo goes to Amazon Rekognition (a cloud ML service), and the animals are saved with the photo and shown outlined on it. Later: a self-hosted MegaDetector/SpeciesNet worker behind Kafka. | ✅ |
| A5 | Agent-based microservices. | Not planned. | — |
| A6 | Microservices testing and monitoring frameworks. | pytest suites per service (run in their containers against throwaway databases); Locust load tests ([loadtest/](../loadtest/README.md)); per-endpoint usage statistics and CloudWatch metrics as monitoring. | ✅ |
| A7 | Novel design, usefulness, entertainment value. | Free, Wisconsin-focused alternative to paid hunting map apps: every parcel and owner, DNR land with hunting/fishing/trapping access, public land near you, trail-cam photo sorting that works with any camera. | 🚧 |

## Submission requirements

| Item | Where | Status |
|------|-------|--------|
| GitHub repository with the code | this repo | ✅ |
| README: description of the application | [README.md](../README.md) | ✅ |
| README: installation instructions | [README.md](../README.md#installation), details in [DATA.md](DATA.md) | ✅ |
| README: API documentation with simple use cases | [README.md](../README.md) "API" (endpoint table + curl use cases), service READMEs, each service's `/docs` (OpenAPI) | ✅ |
| Report: snapshots and short descriptions of the app in use | [REPORT.md](REPORT.md#snapshots) | ✅ |
| Report: performance report with response latency under load, showing some scalability | [loadtest/README.md](../loadtest/README.md): Locust, 10–150 users against AWS, 1 vs 2 workers (+32% throughput); summary in [REPORT.md](REPORT.md#performance) | ✅ |
| Short in-class presentation (demo appreciated) | | ⬜ |
| Project post mortem | [REPORT.md](REPORT.md#post-mortem) | ✅ |
| Feedback on the assignment | [REPORT.md](REPORT.md#feedback-on-the-assignment) (to write) | 🚧 |

## Assignment text (for reference)

> **Proposal (0%)**: Paragraph describing the application you would like to develop. -10% off of the final grade if
> not submitted on time. Changes are allowed.
>
> **Design and implement a microservices application with the following minimum requirements (85%):**
> - The application consists of one or more services consisting of multiple endpoints and an application that
>   consumes these services through REST APIs and/or event streaming (Kafka, websockets).
> - The application is deployed in containerized form on a cloud computing platform.
> - Service APIs have access controls. I.e., at least one endpoint has access controls.
> - The application records usage statistics for each end point, and these statistics are available via an
>   administrative end point.
>
> The minimum requirements are intended to provide you with a high degree of flexibility.
>
> **One or more of the following additional requirements (15% + extra credit):**
> - Container orchestration over multiple containers (Kubernetes).
> - Use of a storage system in containerized form or from a cloud computing provider.
> - Event streaming (Kafka).
> - Machine learning service (this includes use of machine learning services from cloud computing providers).
> - Agent based microservices. I.e., integrate an agent as part of the service.
> - Use of microservices testing and monitoring frameworks.
> - Novel design, usefulness, and entertainment value.
>
> Students are rewarded for taking chances.
>
> **Submission requirements:**
> - A github repository with your code and a README file providing a description of your application,
>   instructions for installation, and documentation of your api with simple use case(s).
> - A report and short in-class presentation with:
>   - Snapshots and short descriptions demonstrating the use of your app.
>   - A performance report with response latency measurements under load to demonstrate some form of
>     scalability. Note: You can do this by writing a test program that is able to scale up requests and record
>     response latency. You can also use an off-the-shelf tool.
>   - Demos are always appreciated.
>   - Project post mortem.
>   - Feedback on the assignment.
