# Deploying to AWS

BadgerLand runs in the cloud as the same Docker Compose stack as on a laptop, on a single
small EC2 instance. This is the cheapest setup that meets the project's "containerized on a
cloud platform" requirement; nothing here is tied to one account.

```
 browser ──HTTPS──▶ web (Caddy) ──▶ gateway ──▶ auth · parcel · public-land · wildlife ──▶ Amazon Rekognition
                    │  map app       │  JWT, rate limits, usage stats
                    │  Let's Encrypt └─▶ Martin (vector tiles)
                    └──────────────────────────────┬──────────────
                                                PostGIS
          one EC2 t3.small (2 vCPU, 2 GB) · Ubuntu 24.04 · Docker Compose
```

- `web` (`frontend/Dockerfile`, `frontend/Caddyfile`) builds the map app and serves it with
  Caddy, which proxies `/auth`, `/api`, `/tiles`, `/admin` and `/health` to the gateway. The app
  and API share one address, so no CORS is needed. Caddy gets a free HTTPS certificate for
  `<public-ip-with-dashes>.sslip.io`, a public DNS name that resolves to the IP inside it.
- `docker-compose.prod.yml` layers on `docker-compose.yml`. It adds `web`, publishes only
  ports 80 and 443 (the database, Martin and the services aren't reachable from outside),
  sizes PostGIS for 2 GB of RAM, and rate-limits by the real client IP behind Caddy
  (`TRUSTED_PROXY_HOPS=1`).

## What it costs

us-east-1 on-demand prices; check current pricing before launching.

| Item | Rate | Billed while running | Billed while stopped |
|------|------|:---:|:---:|
| EC2 t3.small | $0.0208/hour | ✓ | |
| Public IPv4 address | $0.005/hour | ✓ | |
| EBS gp3 disk, 30 GB | $0.08/GB-month = $2.40/month | ✓ | ✓ |
| Data out to the internet | first 100 GB/month free, then $0.09/GB | ✓ | |
| Amazon Rekognition (trail-cam photos) | $0.001 per photo; at most 300 a day (`PHOTO_DAILY_LIMIT`) | per photo | |
| IAM role for the instance | free | | |
| AWS Budgets alert | free | | |

- Running all month: about $21.
- Running 8 hours a day: about $9 a month.
- Stopped: $2.40 a month.
- After teardown: $0.

The instance uses **standard** CPU credits, so a long burst of load slows it down instead of
billing extra CPU. The gateway's rate limits cap how much one user, one IP or everyone together
can request, which bounds data transfer. A budget alert emails when spending heads past $25 a
month.

## 1. Create the AWS resources (once)

You need the AWS CLI signed in to your account. These are the resources and the settings that
matter:

| Resource | Settings |
|----------|----------|
| Key pair `badgerland` | Import your public key: `ssh-keygen -t ed25519 -f ~/.ssh/badgerland_ed25519`, then `aws ec2 import-key-pair --key-name badgerland --public-key-material fileb://~/.ssh/badgerland_ed25519.pub`. The private key never leaves your machine. |
| Security group `badgerland-web` (default VPC) | Inbound TCP 80 and 443 from anywhere (IPv4 and IPv6), UDP 443 (HTTP/3), and TCP 22 from your own IP only (`/32`). |
| EC2 instance, tag `Name=badgerland` | t3.small; Ubuntu 24.04 amd64 AMI from SSM parameter `/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id`; 30 GB gp3 root volume, deleted on termination; IMDSv2 required; CPU credits `standard`; public IP auto-assigned; user data `scripts/aws/user-data.sh` (installs Docker and adds 2 GB swap). |
| AWS Budgets cost budget | $25/month, email alerts at 80% of actual and 100% of forecast spend. |
| IAM role `badgerland-ec2` | Trusted entity: EC2. Permissions: `AmazonRekognitionReadOnlyAccess` (or an inline policy allowing only `rekognition:DetectLabels`). Attach it to the instance: EC2 → the instance → Actions → Security → Modify IAM role. The wildlife service gets temporary credentials from it, so no AWS keys are stored on the server. Containers reach the credentials because the instance's metadata hop limit is 2. |

Use x86 (t3), not Graviton (t4g): the `postgis/postgis` image is published for amd64 only.

The first boot takes 2–3 minutes. `/var/lib/badgerland-ready` exists once Docker is installed.

## 2. Deploy

From the repo root on your machine, with the stack's data loaded locally:

```bash
scripts/deploy.sh ubuntu@<public-ip>            # ships the last commit, builds, starts; prints the URL
scripts/db-dump.sh                              # local database -> data/dump/badgerland.dump (~1 GB)
scripts/db-restore-remote.sh ubuntu@<public-ip> # upload and restore (15-25 min on a t3.small)
```

- `deploy.sh` copies `git archive HEAD`, so commit before deploying.
- The first run writes the server's `~/badgerland/.env` with a random database password. The
  password is generated on the server and never printed.
- The dump holds map data only. Accounts, signing keys and usage stats stay on each machine.

Then create the admin account on the server, with a long random password (not `admin123`):

```bash
scripts/aws-instance.sh ssh
cd badgerland && docker compose -f docker-compose.yml -f docker-compose.prod.yml exec auth python -m app.manage create-admin admin
```

To redeploy after new commits, run `scripts/deploy.sh ubuntu@<public-ip>` again. Data and
accounts are kept.

## 3. Day to day

```bash
scripts/aws-instance.sh status        # state and URL
scripts/aws-instance.sh stop          # stop billing for compute (the disk still costs ~$2.40/month)
scripts/aws-instance.sh start         # start; the IP changes, so this redeploys to update the address
scripts/aws-instance.sh ssh           # shell on the server
scripts/aws-instance.sh allow-my-ip   # SSH from a new network (home, campus)
```

On the server, from `~/badgerland`, set `c="docker compose -f docker-compose.yml -f docker-compose.prod.yml"`:

- `$c ps` shows the containers.
- `$c logs -f gateway` follows the gateway's log.
- `docker stats` shows memory use.

To close sign-ups once accounts exist, set `ALLOW_REGISTRATION=false` in the server's `.env`
and redeploy.

You can also see and control the instance in the AWS console: region **US East (N. Virginia)**,
**EC2 → Instances**, the instance named `badgerland`.

## 4. Load test

See [loadtest/README.md](../loadtest/README.md).

## 5. Tear down

Terminate the instance (its disk goes with it), then delete the security group, the key pair,
the `badgerland-ec2` IAM role and the budget. Check that no instances, volumes, Elastic IPs or snapshots are left. Billing
then stops entirely.

## Adding services

New services are more containers in the same compose files; the wildlife service is an example:

1. Add the service to `docker-compose.yml` (and `ports: !reset []` in `docker-compose.prod.yml`).
2. Route it in the gateway (`/api/wildlife/*`). Access control, rate limits and usage stats then
   cover it.
3. If it calls other AWS services, add the permission to the instance's IAM role, not keys.
4. Next steps for the trail-camera pipeline: store photos in S3, uploaded with presigned URLs so
   large files don't pass through the gateway, and queue them for a worker (Kafka or SQS).
5. If model inference needs more memory, stop the instance and change its type (e.g. t3.large),
   then start it again.
