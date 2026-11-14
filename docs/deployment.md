# Deployment

How this platform gets from a green CI run to a URL real people can use.

The short version: **one host, Docker Compose, images pulled from GHCR.** There is no
Kubernetes manifest, no Terraform and no Helm chart, and that is a deliberate choice for the
current stage rather than an omission - a paper-trading simulator with a handful of users does
not need an orchestrator, and an orchestrator nobody has practised with is a liability on the
day something breaks.

If the budget is zero rather than small, [`docs/free-tier-deployment.md`](free-tier-deployment.md)
covers the same topology on Oracle Cloud's Always Free tier with a Cloudflare Tunnel in front
of it, including the installable web app and the mobile client.

For the failure modes rather than the topology - point-in-time recovery, log aggregation,
health-gated deploys and what is still missing - see [`docs/hardening.md`](hardening.md).

---

## 1. Shape of the deployment

```
                    ┌──────────────┐
   :443  ──────────▶│ tls-proxy    │  Caddy, real Let's Encrypt certificate
                    │ (prod only)  │  (docker-compose.prod.yml)
                    └──────┬───────┘
                           │ edge_public, TLS with the local CA
                    ┌──────▼───────┐
   :8443 (:8080 rd) │ nginx        │  published on 127.0.0.1 only
                    └──────┬───────┘
             ┌─────────────┼──────────────┐
        /api/*        /graphql         /ws/*
             │             │              │
          [kong]     [dashboard]     [ticker]
             │
   14 backend services ─── postgres, redis (data_private, unpublished)
```

Two things about this diagram decide the rest of the document:

1. **nginx publishes only on `127.0.0.1`.** Nothing off-host can reach it, which is safe by
   default and useless as a public entry point.
2. **nginx's certificate comes from a local development CA.** Browsers warn, and a warning
   page in a store-review screenshot is a rejection.

Both are solved by `tls-proxy`: a Caddy container that owns ports 80/443, obtains a real
certificate, and forwards to `nginx:8443` over the private `edge_public` network.

`docker-compose.cloudflare.yml` solves both differently: a `cloudflared` sidecar makes an
outbound connection to Cloudflare, which terminates TLS at its edge and forwards to
`nginx:8443`. There are then no inbound ports at all, no ACME challenge, and no certificate to
renew. Use one front door or the other, not both.

---

## 2. Host requirements

- Docker Engine 24+ with the Compose v2 plugin
- 2 vCPU / 4 GB RAM minimum; 4 vCPU / 8 GB comfortable (the 20 long-running services have
  memory limits totalling well under that, but Postgres and the frontend build need headroom)
- Inbound 80 and 443 open to the internet for the ACME challenge
- A DNS A/AAAA record for the hostname you intend to serve
- Outbound HTTPS, for GHCR pulls and mail delivery

With the hardening overlay add roughly 1 GB of RAM and a few GB of disk for Loki, Promtail and
the WAL archive, plus an S3-compatible bucket for point-in-time recovery.

The first two disappear with the Cloudflare Tunnel overlay: it needs outbound only, and the
public hostname points at Cloudflare rather than at the host.

Database-backed test suites must run **inside** a container: Postgres is not published. On the
host you get the migrations, the image, and `docker compose exec -T <service> python -m pytest`.

---

## 3. First deployment

```bash
git clone <repo> /srv/northstar && cd /srv/northstar
cp .env.example .env
$EDITOR .env                 # every value marked required below
docker compose -f docker-compose.yml -f docker-compose.prod.yml pull
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --no-build
```

`--no-build` is the point: the host runs the images CI published and tested, not something it
rebuilt from whatever the checkout happened to contain.

### Required values

The prod overlay uses `${VAR:?message}` so a missing value stops the command instead of
silently falling back to a development default. This is the list it enforces, plus the ones
that merely matter:

| Variable | Why it is required |
|---|---|
| `POSTGRES_PASSWORD` | The base file's default is `local_dev_only_password` |
| `PUBLIC_HOSTNAME`, `ACME_EMAIL` | The TLS front door cannot obtain a certificate without them |
| `APP_PUBLIC_URL` | Verification and reset links are built from it; wrong here means links point at localhost |
| `MAIL_PROVIDER`, `RESEND_API_KEY` | Without mail, nobody can verify an address or recover a password |
| `MAIL_FROM_ADDRESS` | Must be on a domain you have verified with the provider |
| `GRAFANA_ADMIN_PASSWORD` | The base file defaults it to `admin` |
| `JWT_*_KEY*` | Signing keys; ephemeral keys are refused outside development |
| `ERROR_REPORT_URL`, `NEXT_PUBLIC_ERROR_REPORT_URL` | Optional, but without them a failure is invisible |

`AUTH_EXPOSE_ACTION_TOKENS` is forced to `false` by the overlay. Leaving it true in production
puts a live reset token into the browser's network log.

---

## 4. TLS

`tls-init` is **disabled in the prod overlay** on purpose. It reissues a certificate whenever
the current one looks invalid, so left alone on a host with real certificates it would overwrite
them on the next `docker compose up`. The overlay replaces its entrypoint with a no-op that
still exits 0, because nginx waits for that step to report success.

Certificates live in the `caddy_data` volume. Back that volume up, or a rebuild re-requests
every certificate - which is how a deployment hits Let's Encrypt's rate limit.

If you would rather terminate TLS at a cloud load balancer, delete the `tls-proxy` service from
the overlay, point the load balancer at the host's 8080/8443, and put real certificates in
`gateway/tls/certs/` as `server.crt`/`server.key`. Do not run both front doors.

---

## 5. Backups

Two scripts, both run from the repository root:

```bash
make backup                                      # writes backups/northstar-<utc>.dump
PRODUCTION=1 make backup                         # same, with the prod overlay
make restore FILE=backups/northstar-20261103T024500Z.dump
```

`backup_database.sh` pipes `pg_dump -Fc` out of the container, then verifies the archive's
`PGDMP` magic before keeping it - a truncated dump that looks like a dump is worse than no dump.
It prunes archives older than `RETENTION_DAYS` (default 14).

`restore_database.sh` has to stop the application services first. Restoring underneath running
services leaves them holding connections to dropped tables, and the matching engine's in-memory
book would describe a database that no longer exists. It also refuses to run without typing
`restore`, unless `FORCE=1`.

### Schedule it

```cron
# 02:30 UTC nightly, keep 14 days
30 2 * * * cd /srv/northstar && PRODUCTION=1 ./scripts/backup_database.sh >> /var/log/northstar-backup.log 2>&1
```

### What this is not

A logical dump restores to the moment it was taken. **There is no point-in-time recovery.**
"Restore to 03:41:12 yesterday" needs WAL archiving, which this stack does not configure. If
that matters, move the database to a managed Postgres that offers PITR and point `DATABASE_URL`
at it; nothing else in the stack cares.

### Practise the restore

An untested backup is a rumour. Once a quarter, restore last night's dump into a scratch
database and check that `users`, `orders` and `ledger_journal_entries` have plausible row counts.
The `scripts/restore_database.sh` path stops and restarts real services, so do it on a staging
host, not production.

---

## 6. Continuous deployment

`.github/workflows/ci.yml` builds and publishes every image, runs the contract suites against
the published artifacts, and only then deploys - to the revision that passed.

Required repository configuration:

| Kind | Name | Value |
|---|---|---|
| Variable | `DEPLOY_HOST` | public hostname of the target |
| Variable | `DEPLOY_USER` | ssh user that can run docker compose |
| Variable | `DEPLOY_PATH` | checkout directory on that host |
| Secret | `DEPLOY_SSH_KEY` | private key for that user |

The job is skipped, not failed, when `DEPLOY_HOST` is unset - a fork should stay green. It runs
only on a push to `main`/`master`, never on a pull request.

The last step asks the edge whether it is serving (`/health` returning `"tls":true`) rather than
trusting that `up -d` succeeded. A container that was created is not a container that works.

### Rolling back

`scripts/deploy.sh` does this for you: it refuses to deploy a mutable tag, records the tag that
was live, gates on the edge's `/health`, and redeploys that previous tag if anything fails.

```bash
IMAGE_TAG=sha-abc1234 ./scripts/deploy.sh
```

By hand, a rollback is the same command with the previous tag:

```bash
ssh <host> "cd <path> && IMAGE_REGISTRY=ghcr.io/<owner>/<repo> IMAGE_TAG=<previous-sha> \
  docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --no-build"
```

A rollback also rolls back the code, not the schema. If the deploy included a migration, read
its `downgrade()` before assuming the previous image will work against the current database.

---

## 7. Verify a deployment

```bash
curl -fsS https://$PUBLIC_HOSTNAME/health                       # edge: {"tls":true,...}
curl -fsS https://$PUBLIC_HOSTNAME/api/market/instruments | head
curl -fsS -o /dev/null -w '%{http_code}\n' http://$PUBLIC_HOSTNAME/api/market/instruments   # 308
```

Then, as a person rather than a script:

1. Register. **The verification mail must arrive.** If it does not, check `MAIL_PROVIDER` and
   the auth-service logs for `mail.delivery_failed`.
2. Sign out, request a password reset, and use the link.
3. Open Account → Delete account on a throwaway account and confirm it signs you out.
4. Open `/privacy` signed out - a store reviewer will.
5. Check Grafana (`127.0.0.1:3001`, tunnel over ssh) for request-rate and error-rate movement.

---

## 8. Growing beyond one host

Not needed until the single host is the bottleneck, and worth knowing before then:

- **Scope the database per service.** Every service shares one database today. That is fine at
  this size and is the first thing to split, because it is also the thing that stops you scaling
  a service independently.
- **Move Redis Streams off a single instance.** The ticker feeds every WebSocket client from one
  Redis; it is the first component to become a single point of failure under load.
- **Managed Postgres, for PITR** (see §5) and for failover you do not have to write yourself.
- **Then** an orchestrator, once there is more than one host to schedule across.

---

## 9. Known limitations

| Limitation | Consequence |
|---|---|
| Single host, single replica per service | A host failure is an outage; the restart policy covers a process crash, not a machine |
| No PITR unless the hardening overlay is on | Without WAL archiving, worst-case data loss equals time since the last dump; with it, seconds |
| `tls-proxy` uses Let's Encrypt and requires a reachable public DNS name | A LAN-only or DNS-unavailable deployment cannot obtain a browser-trusted certificate |
| No WAF or DDoS protection | Rate limits at the edge are the only shield |
| No log aggregation unless the hardening overlay is on | Container logs are local and lost when a container is replaced |
| No blue/green | A deploy has a few seconds of 502 while containers restart |
| `docker-compose.cloudflare.yml` adds WAF, DDoS and a real certificate at no cost, but makes Cloudflare a dependency | A Cloudflare outage or a tunnel credential problem is a platform outage; there is no second ingress |
| No TLS to Postgres or Redis | Datastore traffic is unencrypted on the Docker bridge; the ports are unpublished and the networks are internal |

The local Compose topology, database migrations, service health checks, five cross-service
contract suites, and the HTTPS edge have been exercised with Docker. A cloud deployment must
still be validated on its target host because DNS, managed TLS, secrets, and network policy are
environment-specific.
