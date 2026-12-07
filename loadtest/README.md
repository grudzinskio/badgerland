# Performance report: load test

How fast BadgerLand Map answers under load on its AWS deployment, what broke the first time, and
how throughput changes when the services get a second worker process.

![Throughput and p95 response time by number of simulated users, 1 worker vs 2 workers](../docs/images/09-load-test.png)

## Summary

- At up to **50 simultaneous active users**, the $15/month server answers with a median response time
  of about **100 ms** and a 95th percentile of about **270 ms** (2 workers). There were **no failed
  requests** in 85,000 requests across both final runs.
- Past 50 users the server is at 99% CPU: throughput levels off at about 120–140 requests/s and
  extra users only wait longer.
- **Scaling the services from 1 to 2 worker processes** raised peak throughput from 106 to 140
  requests/s (**+32%**) and cut the p95 response time at 50 users from 460 to 270 ms. At 150 users
  p99 dropped from 5.5 s to 3.6 s.
- The first run found three real bottlenecks: Postgres crashing, a slow owner search and a sign-in
  storm. All three were fixed before the runs above (see [What the first run found](#what-the-first-run-found)).

## Setup

| | |
|---|---|
| Server | One AWS EC2 **t3.small** (2 vCPU, 2 GB RAM) in us-east-1, running the whole Docker Compose stack: Caddy, gateway, auth, parcel, public-land, Martin and PostGIS with the statewide data (3.57M parcels). See [docs/DEPLOY.md](../docs/DEPLOY.md). |
| CPU credits | Switched to **unlimited** for the test, so the burstable instance ran at full speed instead of being throttled. Back to standard afterwards. Cost of the extra credits: $0.00. |
| Client | [Locust](https://locust.io) 2.43.1 in Docker on a laptop in Wisconsin, over home internet, through HTTPS and the gateway like a real browser. Every response time includes that round trip. |
| Rate limits | Raised 20× for the test (`RATE_LIMIT_SCALE=20`). All simulated users share one account, so the normal per-user limits would have answered most requests with 429. |
| Load | Steps of 10, 25, 50, 100 and 150 users, 90 seconds each. The first 20 seconds of each step (ramp-up) are left out of the numbers. |
| Runs | `WEB_CONCURRENCY=1`, then `WEB_CONCURRENCY=2`: the number of uvicorn worker processes in the gateway, auth, parcel and public-land services. Martin and Postgres are the same in both runs. |

### What a simulated user does

[`locustfile.py`](locustfile.py) behaves like a person using the map. Each user signs in once (real
tokens last 12 hours), picks one of 15 Wisconsin towns, then repeats the actions below with a 1–3
second pause between them.

| Action | Weight | Requests |
|---|---:|---|
| Look at the map at parcel zoom (14–16) | 10 | 18 vector tiles: a 3×2 block from each of `parcels`, `parcel_labels`, `dnr_public_land` |
| Search an owner name (`smith`, `county`, `farms llc`, …) | 3 | `GET /api/parcels/search` |
| Click a parcel | 3 | `GET /api/parcels/at` |
| Check public-land access at a point | 1 | `GET /api/public-land/land/at` |
| Find public land nearby | 1 | `GET /api/public-land/properties/nearby` |

About 93% of the requests are vector tiles, as in real use of the map.

## Results

### 1 worker per service

37,919 requests, 0 failures.

| Users | Requests/s | p50 | p95 | p99 |
|------:|-----------:|----:|----:|----:|
| 10 | 37.9 | 43 ms | 97 ms | 190 ms |
| 25 | 81.9 | 53 ms | 170 ms | 260 ms |
| 50 | 106.2 | 200 ms | 460 ms | 660 ms |
| 100 | 94.9 | 600 ms | 1.8 s | 2.6 s |
| 150 | 83.6 | 1.1 s | 3.6 s | 5.5 s |

### 2 workers per service

47,254 requests, 0 failures.

| Users | Requests/s | p50 | p95 | p99 |
|------:|-----------:|----:|----:|----:|
| 10 | 39.8 | 44 ms | 96 ms | 160 ms |
| 25 | 90.6 | 53 ms | 110 ms | 170 ms |
| 50 | 140.2 | 100 ms | 270 ms | 400 ms |
| 100 | 123.5 | 480 ms | 1.2 s | 1.9 s |
| 150 | 121.8 | 750 ms | 2.4 s | 3.6 s |

### Per endpoint, whole run

Median / p95 response time in ms.

| Endpoint | 1 worker | 2 workers |
|---|---:|---:|
| `/tiles/parcels/…` | 340 / 2,400 | 270 / 1,600 |
| `/tiles/parcel_labels/…` | 290 / 2,300 | 240 / 1,500 |
| `/tiles/dnr_public_land/…` | 270 / 2,100 | 210 / 1,400 |
| `/api/parcels/search` | 230 / 730 | 260 / 860 |
| `/api/parcels/at` | 190 / 560 | 230 / 770 |
| `/api/public-land/land/at` | 180 / 630 | 230 / 680 |
| `/api/public-land/properties/nearby` | 240 / 1,300 | 320 / 1,100 |

These figures cover the whole run, so the heavy 100- and 150-user steps dominate them. The API
endpoints look slightly slower with 2 workers because the server handled 25% more requests in the
same time, mostly tiles, on the same 2 CPUs.

### Server-side cross-check

`aws-run.sh` resets the gateway's usage statistics before each run and saves `GET /admin/stats`
afterwards (`results/*_gateway_stats.json`). The gateway counted the same requests as Locust,
within 0.5%: it also counts health checks and requests still in flight when Locust stopped. Every
request had a 2xx status, with **0 server errors and 0 rate-limited**.

## Reading the results

- **Where it saturates.** Throughput grows with users up to 50 and then stops growing. From there on,
  requests queue and latency climbs about in step with the user count, which is the usual sign of a
  saturated server. CloudWatch showed the instance at 99% CPU in the 100- and 150-user steps, with
  memory and network to spare. The work is CPU-bound: Martin cutting vector tiles and Postgres
  running the spatial queries behind them.
- **Why a second worker helps.** With one process per service, a Python service uses one CPU core
  at most, and the gateway handles every request. A second process lets the gateway and services
  use both cores and overlap their work with Martin's and Postgres's. That raised peak throughput by
  32% and cut latency at every level from 25 users up. It cannot go further on this machine: both
  cores are already busy.
- **What a simulated user means.** A simulated user loads a new screen of map every few seconds
  without stopping, which is busier than a person who reads the map between moves. So 50 simulated
  users stands for more than 50 real people using the site at once.

### Next steps to scale further

1. **Cache tiles.** Parcel tiles change only when the data is reloaded (twice a year), so Caddy or a
   CDN could serve repeat tiles without touching Martin or Postgres. Tiles are 93% of the traffic.
2. **Scale up.** A t3.large or c7i.large has the same layout with more CPU, and the Compose stack
   runs unchanged.
3. **Scale out.** The services keep no state of their own: usage statistics and the auth signing keys
   live in Postgres, so more replicas behind a load balancer work without code changes. The one
   exception is the gateway's rate-limit buckets, which are kept per process, so with N gateways a
   client gets up to N times the limit until those move to a shared store such as Redis. Postgres
   could take read replicas, since all map traffic is reads.

## What the first run found

The first run (`results/aws-before-fixes_*`) used the same steps against the first deployment, and
1.5% of its requests failed. Each simulated user also signed in, rather than sharing one sign-in.

| Endpoint | Requests | Failed | Median | p95 |
|---|---:|---:|---:|---:|
| `/api/parcels/search` | 436 | **365 (84%)** | 6.0 s | 18 s |
| `/auth/login` | 173 | 28 (16%) | 17 s | 32 s |
| `/api/parcels/at` | 412 | 2 | 1.4 s | 14 s |
| `/tiles/parcels/…` | 9,060 | 26 | 450 ms | 2.0 s |
| All requests | 28,015 | 434 (1.5%) | 350 ms | 2.1 s, p99 10 s |

Three problems, and what fixed them:

1. **Postgres crashed.** Parallel queries ran out of the container's shared memory (`/dev/shm`,
   64 MB by default in Docker) with "could not attach to dynamic shared area". Postgres restarted and
   every request in flight failed. *Fix:* production turns off parallel query
   (`max_parallel_workers_per_gather=0`; on 2 vCPUs it gains little) and gives the container a
   256 MB `/dev/shm` ([docker-compose.prod.yml](../docker-compose.prod.yml)).
2. **Owner search was slow for common names.** Search puts names that start with the query first.
   To do that it sorted every match, and "county" or "trust" match hundreds of thousands of parcels,
   so most searches hit the 5-second statement timeout. *Fix:* the query takes at most 200 candidates
   from each group (starts-with first, then contains) before sorting, and a new
   `text_pattern_ops` index makes the starts-with group an index range scan
   ([services/parcel/app/queries.py](../services/parcel/app/queries.py)). Search median:
   6.0 s → 230 ms. Locally, "county" went from 10.2 s to 0.14 s.
3. **Sign-ins piled up.** Each argon2 hash uses about 64 MB of memory and a full core by design. Dozens
   at once pushed the 2 GB server into swap. *Fix:* the auth service hashes at most two passwords at
   a time (`HASH_CONCURRENCY`) and queues the rest. The gateway's sign-in rate limit also caps them. The
   final runs use one sign-in per Locust process, the way the web app keeps its token.

## Running it yourself

You need Docker and Python 3. Locust runs from its official image, so nothing needs installing;
`chart.py` needs matplotlib.

### Against your local stack

Create an account to test with (sign up on the map, or `POST /auth/register`). Then set
`RATE_LIMIT_SCALE=20` in `.env` and run `docker compose up -d`, because all simulated users share
that one account.

```bash
LOADTEST_EMAIL=you@example.com LOADTEST_PASSWORD='...' \
LOAD_STAGES=5,10,25 STAGE_SECONDS=60 \
  loadtest/run.sh http://host.docker.internal:8080 local-test
```

`run.sh` saves Locust's CSVs to `loadtest/results/<name>_*.csv` and prints the per-step table
(`summarize.py`). Locust exits with code 1 if any request failed; the results are saved anyway.

### Against the AWS deployment

1. Put the site and credentials in `.env.aws` at the repo root. It is gitignored; never commit it.

   ```bash
   SITE=https://<ip-with-dashes>.sslip.io
   ADMIN_PASSWORD=...        # the server's admin account
   LOADTEST_EMAIL=loadtest@example.com
   LOADTEST_PASSWORD=...
   ```

2. On the server (`scripts/aws-instance.sh ssh`), set `RATE_LIMIT_SCALE=20` and the worker count
   (`WEB_CONCURRENCY=1` or `2`) in `~/badgerland/.env`. Then
   run `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d` from `~/badgerland`.
3. Optional: switch the instance to unlimited CPU credits for the test, so it isn't throttled. Any
   surplus is billed at $0.05 per vCPU-hour, which is cents for a test.
   Use `aws ec2 modify-instance-credit-specification --instance-credit-specifications
   "InstanceId=<id>,CpuCredits=unlimited"`.
4. Run it:

   ```bash
   LOAD_STAGES=10,25,50,100,150 STAGE_SECONDS=90 loadtest/aws-run.sh aws-2workers
   ```

5. **Afterwards, undo steps 2 and 3:** set `RATE_LIMIT_SCALE=1` and `WEB_CONCURRENCY=1`, and switch
   the instance back to `CpuCredits=standard`.

Draw the chart from any runs:

```bash
python loadtest/chart.py docs/images/09-load-test.png \
  "1 worker=loadtest/results/aws-1worker_stats_history.csv" \
  "2 workers=loadtest/results/aws-2workers_stats_history.csv"
```

## Files

| File | |
|---|---|
| [`locustfile.py`](locustfile.py) | The simulated user and the step-load shape |
| [`run.sh`](run.sh) | Runs Locust headless in Docker, then `summarize.py` |
| [`aws-run.sh`](aws-run.sh) | One run against the deployment: resets the gateway's stats, runs Locust, saves the stats |
| [`summarize.py`](summarize.py) | Per-step table from Locust's `*_stats_history.csv` |
| [`chart.py`](chart.py) | The chart above |
| [`results/`](results/) | Raw results of the three runs: Locust CSVs and the gateway's `/admin/stats` |
