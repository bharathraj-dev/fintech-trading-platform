# Production hardening

What this platform can now survive, how to turn each piece on, and what is still missing.

`docs/deployment.md` describes the topology. This document describes the failure modes: what
happens when the host dies, when a deploy is bad, when a log matters, and when a password
leaks. Everything here is opt-in, because every item needs a credential or a host path that a
developer machine does not have.

Enable the whole set:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
               -f docker-compose.cloudflare.yml -f docker-compose.hardening.yml up -d
```

---

## 1. What is in place

| Capability | Where | State |
|---|---|---|
| Point-in-time recovery (WAL archiving) | `docker-compose.hardening.yml`, `infrastructure/postgres/` | Implemented — needs a bucket and credentials |
| Log aggregation and search | `docker-compose.hardening.yml`, `infrastructure/monitoring/` | Implemented — verified end to end |
| Health-gated deploy with automatic rollback | `scripts/deploy.sh` | Implemented |
| Configuration validation before deploy | `scripts/check_env.sh` | Implemented |
| WAF / DDoS / TLS / unlimited bandwidth | `docker-compose.cloudflare.yml` | Implemented (Cloudflare Free) |
| Managed database with an SLA and failover | — | **Not implemented** — needs a provider |
| Blue/green deploys (two live stacks) | — | **Not implemented** — see §4 |
| TLS to Postgres and Redis | — | **Not implemented** — see §5 |
| Alerting on log patterns | — | **Not implemented** — see §3 |

---

## 2. Point-in-time recovery

### Why this matters

The nightly dump is a snapshot: a bad migration at 02:00 costs every write since the previous
night. With WAL archiving, Postgres ships every WAL segment as it is recycled, so recovery is
to **any second** inside the retention window.

| Measure | Before | After |
|---|---|---|
| Recovery point objective | up to 24h of writes | seconds (one WAL segment) |
| Recovery time objective | dump + replay | restore + replay, typically minutes for this data size |
| Storage | one dump per night | full backups + compressed WAL |

### One-time setup

1. Create an S3-compatible bucket. Cloudflare R2 and Backblaze B2 both have a 10 GB free tier,
   which is enough for this database at this size; check the bucket's usage before adding
   retention.
2. Create an access key with write access to that bucket only.
3. Put the values in `.env`:

   ```bash
   PITR_BUCKET=northstar-pitr
   PITR_ENDPOINT=https://<account>.r2.cloudflarestorage.com
   PITR_REGION=auto
   PITR_ACCESS_KEY=<key>
   PITR_SECRET_KEY=<secret>
   ```

4. Start the stack, then create the stanza once. The stanza is the unit of backup; without it
   the first archive push fails and Postgres logs the failure rather than dropping the WAL.

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.prod.yml \
                  -f docker-compose.hardening.yml exec postgres \
                  pgbackrest --stanza=northstar stanza-create
   ```

5. Verify the archive is actually flowing:

   ```bash
   docker compose ... exec postgres pgbackrest --stanza=northstar info
   ```

   `status: ok` with a non-zero `wal archive min` is the proof. A backup tool that is installed
   and configured but silently not archiving is the most common way this feature fails, which
   is why `archive_command` failures are logged rather than ignored.

### Restoring to a point in time

Restore into a stopped cluster, then start it. Postgres refuses to start a data directory that
is already running, and overwriting a live database in place is how a recovery becomes a second
incident.

```bash
# 1. stop the database
docker compose ... stop postgres

# 2. restore to a timestamp (UTC, with an explicit offset)
docker compose ... run --rm --entrypoint sh postgres -c '
  rm -rf /var/lib/postgresql/data/* &&
  pgbackrest --stanza=northstar --type=time \
             "--target=2026-11-14T02:41:12Z" --delta restore'

# 3. start it; pgBackRest wrote recovery.signal and the restore_command, so Postgres replays
#    WAL from the repository up to the target and then promotes itself.
docker compose ... start postgres
```

Check `docker compose ... logs postgres | grep -i 'recovery\|promoted'` before letting traffic
back in. A recovery that ends in a read-only standby is a recovery that looks complete and is
not.

### What this is not

Recovery, not failover. The host still has to be alive to restore onto it. If the VM itself is
gone, provision a replacement, restore into it, and accept the DNS change — the tunnel overlay
means that change is a Cloudflare setting rather than an IP address.

---

## 3. Log aggregation

Loki stores the container logs; Promtail tails the Docker `json-file` files and ships them; the
Grafana datasource is provisioned alongside Prometheus, so Explore has metrics and logs in one
place.

| Setting | Value | Why |
|---|---|---|
| Retention | 168h (7 days) | What a single small VM can hold; longer needs an object store |
| Labels | `job`, `stream`, `container_id`, `filename` | `container_id` is the only thing that distinguishes services after a recreate |
| Ingestion limit | 8 MB/s, 16 MB burst | A runaway loop cannot fill the disk |
| Published on | `127.0.0.1:3100` | Never exposed |

Verify it is working:

```bash
curl -s http://127.0.0.1:3100/loki/api/v1/labels
# {"status":"success","data":["container_id","filename","job","service_name","stream"]}
```

Promtail reads the log files rather than mounting the Docker socket. The socket is root on the
host, and a monitoring agent that can be compromised should not be able to start a container.

### What is still missing

- **Alerting on log patterns.** `infrastructure/monitoring/prometheus/rules.yml` alerts on
  metrics only; a crash loop that still answers `/health` is invisible until a log query.
  Loki ruler rules are the next step.
- **Long retention.** Seven days is a decision, not a default. Archive anything you need to keep.

---

## 4. Deploys

`scripts/deploy.sh` replaces a bare `docker compose up -d`:

```bash
IMAGE_TAG=sha-abc1234 ./scripts/deploy.sh
IMAGE_TAG=sha-abc1234 ./scripts/deploy.sh wallet-service order-service
```

What it guarantees:

1. `.env` exists and the tag is immutable — a local build is refused unless `ALLOW_LOCAL_BUILD=1`.
2. The image is pulled before anything is replaced.
3. `up -d --no-deps --wait` blocks until containers report running.
4. The edge's `/health` must return 200 within 60 seconds (tune with `HEALTH_ATTEMPTS` and
   `HEALTH_INTERVAL`).
5. If any step fails, it redeploys the tag that was in `.env` before the run, and only then
   exits non-zero.
6. On success it writes the new tag into `.env`, so the next run's rollback target is correct.

```bash
COMPOSE_PROD_EXTRA="-f docker-compose.cloudflare.yml -f docker-compose.hardening.yml" \
  IMAGE_TAG=sha-abc1234 ./scripts/deploy.sh
```

**This is not blue/green.** Both versions share one database and one set of containers, so a
deploy still has a window where containers restart. Blue/green needs two stacks and a router,
which a single VM cannot host; that is §6.

---

## 5. What is deliberately not implemented here

| Item | Why not | What it takes |
|---|---|---|
| **TLS to Postgres and Redis** | Both are on an `internal: true` network with no published port. Enabling TLS needs a server certificate the clients trust, and a wrong setting stops every service at boot — the failure is total and the recovery is a rollback. That needs a live host to validate, which is exactly what this repository cannot do from a test run. | A datastore certificate issued into `gateway/tls/certs`, `ssl=on` with `sslmode=verify-ca` on every `DATABASE_URL`, and `--tls-port` with `rediss://` on both Redis clients. |
| **Managed Postgres** | Recovery is implemented; an SLA and automatic failover are not something a Compose file can provide. | A provider (RDS, Cloud SQL, Neon, R2-backed alternatives) plus a migration of `DATABASE_URL`. |
| **Blue/green** | One VM, one database, one set of containers. | A second host and a router that can shift traffic. |
| **Log-based alerts** | Loki ruler rules. | A rule file plus a notification channel. |
| **Error tracking** | The client already posts to `ERROR_REPORT_URL` and the server reads it at runtime; no collector is configured. | A Sentry project (free tier) and the DSN in `.env`. |

---

## 6. First run on a real host

Run these in order. Each one is a thing that has been verified in isolation but not on your
host, so the point of the list is to fail early and specifically.

```bash
./scripts/check_env.sh                     # 1. configuration
docker compose ... config --quiet          # 2. every overlay renders
docker compose ... up -d                   # 3. containers start
docker compose ... exec postgres pgbackrest --stanza=northstar stanza-create
docker compose ... exec postgres pgbackrest --stanza=northstar info   # 4. archiving flows
curl -s http://127.0.0.1:3100/loki/api/v1/labels                     # 5. logs arrive
curl -s http://127.0.0.1:9090/-/ready                                 # 6. metrics scrape
curl -s https://<host>/health                                         # 7. edge serves
```

Then and only then schedule the backup timer and the deploy script.