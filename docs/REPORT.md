# BadgerLand Map: project report

BadgerLand Map is a free Wisconsin land-ownership map for hunters. It shows every parcel in the state
(3.57 million) with its owner's name, highlights DNR and other public land along with what the
public may do there, and finds public land near any spot. A machine-learning service identifies
the animals in trail-camera photos. It is built as microservices behind one API gateway and
deployed on AWS. The [README](../README.md) covers installation and the API.

Contents: [Snapshots](#snapshots) · [Requirements](#how-it-meets-the-requirements) ·
[Performance](#performance) · [Post mortem](#post-mortem) · [Feedback](#feedback-on-the-assignment)

## Snapshots

All taken on the live AWS deployment.

### 1. Sign in

![Sign-in screen](images/01-sign-in.png)

Everything except signing in requires an account. The auth service hashes passwords with argon2 and
issues RS256-signed JSON Web Tokens. The gateway checks the token on every API and tile request. The
parcel count comes from the loaded data.

### 2. The whole state

![Statewide map with public land in green](images/02-statewide.png)

After signing in, the map opens on Wisconsin with DNR, county-forest and federal land in green and
county lines. Parcels appear from zoom 13, because 3.57 million outlines at state scale would be
both unreadable and slow. The side panel holds search, public land nearby, a jump-to-county menu,
the legend and the basemap choice.

### 3. Owner names on parcels

![Parcels labelled with owner names](images/03-owner-names.png)

From zoom 14 each parcel shows its owner's name, the main thing hunters need to ask for permission.
Each label sits at the visual center of its parcel. For irregular shapes (L-shapes, lake lots) that
is the center of the largest circle that fits inside the parcel, computed in PostGIS when the data
is loaded, so names stay inside their own parcel. Bigger parcels win when labels collide. Names can
be turned off.

### 4. Parcel details

![Popup with a parcel's owner, acres, ID and county](images/04-parcel-popup.png)

Clicking a parcel outlines it and shows its owner, acreage, parcel ID, county, address and whether
it looks publicly owned, through `GET /api/parcels/at`.

### 5. Search

![Search results for "northern highland"](images/05-search.png)

One search box covers public land by property name and parcels by owner, address or parcel ID.
Owners whose names start with the query come first. Choosing a result flies the map there.

### 6. Public land nearby

![List of hunting land within 25 miles of Rhinelander](images/06-public-land-nearby.png)

"Search around map center" lists public properties near the middle of the map, nearest first,
filtered by activity (hunting, fishing, trapping) and distance. It uses `GET
/api/public-land/properties/nearby`, a PostGIS distance query over the DNR's managed-lands layer.

### 7. Satellite basemap

![Parcel lines over aerial imagery](images/07-satellite.png)

Streets, topo and USGS satellite basemaps sit under the same parcel and public-land layers, so
property lines can be checked against tree lines, fields and water.

### 8. Trail cameras: the machine-learning service

![A trail camera on the map with its photo, the deer outlined and identified](images/10-trail-cam-photo.png)

"Place a camera on the map" puts a camera icon where a trail camera hangs; drag it to move it. Click
it to upload that camera's photos. Each photo goes to the wildlife service, which asks Amazon
Rekognition, a pretrained image-recognition model, what is in it. The photo and the animals found
are saved with the camera in PostGIS. The most likely animal is outlined on the photo with its
confidence, with Rekognition's other guesses and the rest of the scene below it and older photos as
thumbnails. The side panel lists your cameras with the last animal seen. Cameras are private to
their owner. The server calls Rekognition through an IAM role, so no AWS keys are stored on it, and
daily and per-user limits keep the cost under $0.30 a day. (Test photo: USDA, public domain.)

### 9. Usage statistics (admin)

![Usage by endpoint dialog](images/08-usage-stats.png)

Admins see the gateway's per-endpoint statistics: request count, status classes, denied (401/403)
and rate-limited requests, and average and maximum response time. The same data is at `GET
/admin/stats`. This screenshot was taken right after the 2-worker load test; it counts all 47,605
requests and none failed.

## How it meets the requirements

| Requirement | How |
|---|---|
| Services with multiple endpoints, consumed over REST | Five FastAPI services (gateway, auth, parcel, public-land, wildlife) and the Martin tile server. The web map uses them only through the gateway's REST API. |
| Containerized, deployed on a cloud platform | Every component is a Docker container. On AWS, one EC2 instance runs the Compose stack behind Caddy with HTTPS. See [DEPLOY.md](DEPLOY.md). |
| Access control | JWT sign-in. The gateway requires a valid token for all APIs and tiles, and the admin role for `/admin/*`. It also rate-limits per user, IP and account. |
| Usage statistics via an admin endpoint | The gateway records every request per endpoint in Postgres, shared across replicas, and serves them at `GET /admin/stats` (admin only). |
| Machine learning service (additional) | Trail cameras on the map: the wildlife service sends each uploaded photo to Amazon Rekognition, a cloud ML service, and saves the animals found, with their confidence and position, alongside the photo. The server calls it through an IAM role, so no keys are stored, and daily and per-user limits cap the cost. |
| Storage (additional) | PostGIS in a container: 3.57M parcels, DNR land and counties, about 2.5 GB. |
| Testing and monitoring (additional) | pytest suites for every service, run in containers against throwaway databases. Locust load tests. The usage statistics serve as monitoring. |
| Novel design and usefulness (additional) | A free, Wisconsin-specific alternative to paid hunting-map apps, built from public data. |

Full status: [REQUIREMENTS.md](REQUIREMENTS.md).

## Performance

Full report: [loadtest/README.md](../loadtest/README.md).

![Throughput and p95 response time by number of simulated users, 1 worker vs 2 workers](images/09-load-test.png)

Locust simulated 10 to 150 users browsing the map: mostly loading vector tiles, plus owner searches,
parcel clicks and public-land lookups. It ran from a laptop against the AWS deployment, a t3.small
with 2 vCPU and 2 GB RAM.

| Users | 1 worker: req/s | p95 | 2 workers: req/s | p95 |
|------:|---:|---:|---:|---:|
| 10 | 37.9 | 97 ms | 39.8 | 96 ms |
| 25 | 81.9 | 170 ms | 90.6 | 110 ms |
| 50 | 106.2 | 460 ms | 140.2 | 270 ms |
| 100 | 94.9 | 1.8 s | 123.5 | 1.2 s |
| 150 | 83.6 | 3.6 s | 121.8 | 2.4 s |

- No request failed in either run (85,000 requests).
- Running each service with **2 worker processes instead of 1** raised peak throughput by **32%** and
  cut p95 latency at 50 users from 460 to 270 ms.
- Past 50 users the instance is at 99% CPU, so latency grows while throughput stays flat. Next
  steps would be caching tiles, a larger instance, or more replicas.
- The first load test failed 1.5% of its requests and crashed Postgres. It found three bottlenecks,
  all fixed: parallel queries exhausting shared memory, an owner search that sorted every match, and
  concurrent password hashing exhausting memory.

## Post mortem

### What went well

- **Standard tools did the hard parts.** PostGIS, Martin and MapLibre handle 3.57 million parcel
  outlines as vector tiles, and the code stays small. Each service is a few hundred lines of
  FastAPI and SQL.
- **The gateway kept the services simple.** Token checks, rate limits and usage statistics live in
  one place, so the parcel and public-land services contain only their own logic. A new service
  gets all three by adding one gateway route.
- **The same Compose stack runs locally and in the cloud.** The production overlay changes only
  settings (ports, memory, Caddy). Deploying is one script that ships the git tree and restarts
  the stack.
- **The load test was worth it.** It found problems that never showed up on a fast development
  machine with one user, and the numbers afterwards showed the fixes worked.
- **Cost stayed low.** The deployment is about $21 a month while running and $2.40 while stopped,
  with a budget alert in place. The load tests cost nothing extra.

### What went wrong, and what it taught

- **Data size shaped everything.** The statewide parcel file takes 10–15 minutes to load, and the
  database dump is about 1 GB, which takes 15 minutes to restore on the small cloud instance. Every
  schema change had to be planned around a reload. Precomputing work at load time, such as the
  label positions and the public-ownership flag, kept the map fast.
- **Label placement was harder than expected.** Putting a name at a parcel's centroid fails for
  L-shaped and lakefront parcels, whose centroid can fall in a neighbor's parcel. The fix uses the
  centroid only for near-convex shapes and otherwise the center of the largest circle that fits
  inside, with a check that the point is inside the parcel.
- **Windows line endings broke the shell scripts inside Linux containers.** Fixed for good with
  `.gitattributes`.
- **A small cloud server behaves differently from a laptop.** On 2 GB of RAM and 2 burstable vCPUs:
  - Postgres crashed when parallel queries ran out of Docker's default 64 MB of shared memory.
  - Concurrent argon2 password hashes (64 MB each) pushed the server into swap.
  - The instance ran out of CPU credits after the database restore and slowed to its 20% baseline.

  None of these could happen locally. Lesson: test on the target hardware early.
- **Remote scripts can fail silently.** In the database-restore script, piping the script to the
  server over SSH let a `docker exec` consume the rest of the script as its input. The last steps
  never ran and no error was reported. The fix is `</dev/null` on every docker command in remote
  scripts.
- **A query that is fast for "nelson" can be slow for "county".** The owner search sorted every
  match before taking the top 20, so common words timed out. Testing with the worst inputs, not
  typical ones, would have caught it sooner.

### Not done (future work)

- **The full trail-camera pipeline:** today photos are uploaded to a camera and identified one at
  a time by Amazon Rekognition, and stored in PostGIS. The plan is photos in S3 and a Kafka topic of
  new photos, with an ML worker that drops empty frames and tags species with MegaDetector and
  SpeciesNet, models trained for camera-trap photos, plus a per-camera timeline of what came by.
- **Kubernetes:** the services are stateless and already run as several workers, so they could move
  to Kubernetes, but a single small VM was the cheapest way to meet the cloud requirement.
- **Scaling further:** a tile cache, a shared store for rate-limit counters so several gateways enforce
  one limit, and a larger or second instance.

### What I would do differently

- Deploy to the cloud and run a small load test in the first week, not the last.
- Write down the data's size and worst-case queries before designing the API.
- Keep the README to what a grader needs from the start, with details in `docs/`.

## Feedback on the assignment

> _To fill in: your own feedback on the assignment. Some prompts: Was the freedom in the minimum
> requirements helpful? Were the additional requirements clear? Did the timeline work? What would
> you change for next semester?_
