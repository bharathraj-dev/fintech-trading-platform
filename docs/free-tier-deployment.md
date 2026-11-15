# Zero-cost deployment: website and mobile app

How to run Northstar on the public internet for **$0/month** and ship it as a website people
can install, plus a mobile app.

Read `docs/deployment.md` first: this document changes *where* the platform runs and *who*
terminates TLS, not how the services fit together. Everything about the money path, migrations
and health checks is unchanged.

---

## 1. What $0 actually buys

| Piece | Free tier | Ceiling | Cash cost |
|---|---|---|---|
| Compute | Oracle Cloud Always Free, `VM.Standard.A1.Flex` 4 OCPU / 24 GB | 1 instance per account, 200 GB block storage total | $0 |
| Ingress, TLS, WAF, DDoS | Cloudflare Free + Cloudflare Tunnel | Unmetered bandwidth, no inbound ports | $0 |
| Transactional email | Resend Free | 100 emails/day, 3,000/month | $0 |
| Offsite backups | Cloudflare R2 or Backblaze B2 | 10 GB stored | $0 |
| Web app as an installable app | This repository (web manifest + service worker) | — | $0 |
| Mobile app builds | Expo EAS Free | 30 builds/month, queue may be slow | $0 |
| Error tracking | Sentry Developer | 5k errors/month, 1 user | $0 |

Two costs do not go to zero, and no architecture avoids them:

| Item | Cost | Why |
|---|---|---|
| A domain name | ~$10–15/year | A hostname is required for a browser-trusted certificate and for a store listing URL. Cloudflare Tunnel needs the hostname to live in a Cloudflare zone. |
| Apple Developer Program | $99/year | Required to submit to the App Store. Google Play is a one-time $25. |

Everything else in this document is genuinely free. "Free" also means *you* are the on-call:
one small VM, no failover, no point-in-time recovery (§8).

---

## 2. Shape

```
   browser / installed PWA / mobile app
                 │  HTTPS
        ┌────────▼─────────┐
        │  Cloudflare edge │  DNS, TLS, WAF, DDoS, cache
        └────────┬─────────┘
                 │  outbound tunnel (no inbound ports)
        ┌────────▼─────────┐
        │   cloudflared    │  docker-compose.cloudflare.yml
        └────────┬─────────┘
                 │  https://nginx:8443, no TLS verify (local CA leg)
        ┌────────▼─────────┐
        │      nginx       │  published on 127.0.0.1 only
        └────────┬─────────┘
                 │
    14 backend services ─── postgres, redis (unpublished)
```

The tunnel is the load-bearing decision. It is an outbound connection, so the host needs **no
open inbound ports at all** — which removes the security-group work, the firewall work, and
the window where a scanner reaches the host before the application is ready. Cloudflare also
terminates TLS with a real certificate, which `docs/deployment.md` otherwise solves with Caddy
and an ACME challenge that needs port 80 reachable from the internet.

---

## 3. Create the host

1. Oracle Cloud console → **Instances** → **Create instance**.
2. Image: **Canonical Ubuntu 24.04**. Shape: **VM.Standard.A1.Flex**, 4 OCPU / 24 GB, marked
   *Always Free*. (The 1 OCPU / 1 GB `E2.1.Micro` will not hold 20 services and Postgres; it
   is not a substitute.)
3. Attach your SSH public key, then **Advanced → Cloud-init** and paste
   [`deploy/oracle-cloud-init.yaml`](../deploy/oracle-cloud-init.yaml).
4. Create. The bootstrap installs Docker with log rotation, unattended security upgrades, a
   `docker` group for `ubuntu`, and a `ufw` that allows SSH only.

The instance's public IP is not needed for anything below, and that is the point: with a
tunnel the host has no reachable service to point DNS at.

> Oracle may reclaim an idle Always Free compute instance. Keep the instance doing something
> (the backup timer is a heartbeat) and keep offsite backups, because a reclaimed instance
> takes its boot volume with it.

---

## 4. Cloudflare: DNS and the tunnel

1. Add your domain to Cloudflare (free plan) and switch the registrar's nameservers to the
   two Cloudflare assigns. Wait for the zone to report *Active*.
2. **Zero Trust → Networks → Tunnels → Create a tunnel** → *Cloudflared* → name it
   `northstar`. Copy the **token**.
3. **Public Hostname** → *Subdomain* `northstar` (or `@`), *Domain* your zone, *Service* →
   `HTTPS`, URL `nginx:8443`. Enable **No TLS Verify** — the leg from Cloudflare to nginx uses
   the local development CA, so verification would fail by design.
4. **Access → Applications** is optional. Do not put Cloudflare Access in front of the whole
   app: the mobile client and the store reviewer both need a normal login page.

---

## 5. Deploy

On the host:

```bash
sudo mkdir -p /opt/northstar && sudo chown "$USER" /opt/northstar
git clone <your-fork-url> /opt/northstar/app
cd /opt/northstar/app

cp .env.example .env
$EDITOR .env          # see the required list below
```

Required in `.env` for this topology:

| Variable | Value |
|---|---|
| `POSTGRES_PASSWORD` | Long random string |
| `PUBLIC_HOSTNAME` | `northstar.yourdomain.com` (no scheme) |
| `TUNNEL_TOKEN` | From step 4.2 |
| `APP_PUBLIC_URL` | `https://northstar.yourdomain.com` |
| `MAIL_PROVIDER` | `resend` |
| `RESEND_API_KEY` | Resend key; verify your sending domain there first |
| `MAIL_FROM_ADDRESS` | `no-reply@yourdomain.com` |
| `GRAFANA_ADMIN_PASSWORD` | Long random string |
| `BACKUP_REMOTE` | Optional: `r2:northstar-backups` (§6) |

Then start it and hand it to systemd:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
               -f docker-compose.cloudflare.yml pull
sudo systemctl enable --now northstar
```

`northstar.service` runs the three-file Compose command above, so a reboot brings the platform
back without anyone remembering the overlay list.

Verify:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
               -f docker-compose.cloudflare.yml ps
curl -s https://northstar.yourdomain.com/health
# {"status":"ok","service":"edge","tls":true}
```

A WebSocket check matters more than the health endpoint, because the origin allowlist is the
one setting a tunnel silently breaks:

```bash
curl -s -o /dev/null -w '%{http_code}\n' \
  -H 'Origin: https://northstar.yourdomain.com' \
  -H 'Connection: Upgrade' -H 'Upgrade: websocket' \
  -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' \
  https://northstar.yourdomain.com/ws/market
# 101
```

---

## 6. Offsite backups

`scripts/backup_database.sh` writes a local archive and, when `BACKUP_REMOTE` is set, pushes
it to an rclone remote. A dump that only exists on the disk it protects is not a backup.

```bash
# once, on the host
sudo apt install -y rclone
rclone config     # new remote `r2`: Cloudflare R2 (S3-compatible) or Backblaze B2

# in .env
BACKUP_REMOTE=r2:northstar-backups

# the timer installed by cloud-init
sudo systemctl enable --now northstar-backup.timer
systemctl list-timers northstar-backup.timer
```

The timer runs at 02:30 UTC with `Persistent=true`, so a host that was powered off at 02:30
still takes the dump at the next boot. The script refuses to exit 0 if the offsite copy could
not happen: a cron job that silently stops copying offsite is indistinguishable from a healthy
one until the host is gone.

This is a logical dump. It restores to the moment it was taken, not to an arbitrary second.

---

## 7. The website as an installable app

The dashboard is already a PWA: `frontend/public/manifest.webmanifest`, a service worker, and
generated icons. No store, no review, no $99.

- **Android**: Chrome → ⋮ → *Add to Home screen* / *Install app*.
- **iOS**: Safari → Share → *Add to Home Screen*.
- **Desktop**: Chrome/Edge address bar → install icon.

What the service worker does, deliberately narrowly:

| Request | Behaviour |
|---|---|
| `/_next/static/*` (hashed build assets) | Cache-first — immutable by content hash |
| Navigation (HTML) | Network-first, cache as offline fallback |
| Navigation with no cached copy | Serves `/offline`, which says the data is unreachable |
| `/api/*`, `/graphql`, `/ws` | **Never cached** — a cached balance or order book is worse than an error, because it looks live |
| Cross-origin | Ignored |

Registration is production-only. In `npm run dev` the dev server serves unhashed chunks under
the same paths, so a cache-first worker would serve yesterday's module after an edit.

The PWA is the zero-cost "app" for both platforms. The native app in §9 is a separate, optional
distribution with a better trading UX (SafeArea, tab bar, secure-store refresh tokens) — not a
requirement for a public launch.

---

## 8. What $0 does not include

| Missing | Consequence | Cheapest fix |
|---|---|---|
| High availability | A host failure is an outage; `restart: unless-stopped` covers a crash, not a machine | Second host + managed Postgres (~$25–60/mo) |
| Point-in-time recovery | Worst-case data loss is time since the last dump (24h) | WAL archiving to R2, or managed Postgres |
| Log aggregation | Container logs are local and rotated away | R2 + a log shipper, or Cloudflare Logpush on a paid plan |
| Blue/green deploys | A few seconds of 502 while containers restart | Two hosts behind the tunnel's load balancer |
| Load testing at scale | Free egress is unmetered but the VM is small | A bigger shape, billed hourly |
| Store distribution | No push notifications, no App Store presence | Apple $99/yr, Google $25 one-time |

Also true of the free tier specifically: Oracle's Always Free A1 capacity is frequently
"out of capacity" in popular regions, and an idle instance may be reclaimed. If availability
matters more than cost, a $6/month VPS removes both problems.

---

## 9. The mobile app

`mobile/` is an Expo (React Native) client. It targets the same edge: it appends `/api`,
`/graphql` and `/ws` to `EXPO_PUBLIC_API_URL`, stores refresh tokens in the OS keychain
(`expo-secure-store`), and renders the published `/privacy` and `/terms` from the server rather
than a copy.

```bash
cd mobile
npm ci
cp .env.example .env      # EXPO_PUBLIC_API_URL=https://northstar.yourdomain.com
npm run typecheck
npx expo start            # dev client; scan the QR with Expo Go or a dev build
```

A build without `EXPO_PUBLIC_API_URL` still runs: the sign-in screen exposes the server address
and says so, because a phone pointed at an invented host fails in a way that looks like a bug
in the app.

Store builds come from `mobile/eas.json`, which has one profile per purpose. Run `eas init`
once against your Expo account; it writes the project id into `app.json` and nothing else.

| Profile | Command | Produces | Cost |
|---|---|---|---|
| `development` | `eas build -p all --profile development` | iOS Simulator `.app`, Android APK with the dev client | $0 |
| `preview` | `eas build -p android --profile preview` | Internal-distribution APK | $0 |
| `production` | `eas build -p all --profile production` | Android `.aab` for Play, iOS `.ipa` for the App Store | $0 build, store fees below |

Two things are not in the free tier and cannot be worked around: a **Play Console** account is
$25 once, and an **Apple Developer Program** account is $99/year. Everything up to the upload
— the build, the signing, the store assets — is free.

`ios.simulator: true` on the development profile is the only way to run this app on an iPhone
without an Apple account, which is why it is there rather than a device build.

Over-the-air updates are deliberately not configured. `runtimeVersion` is set from
`appVersion` so an update can never be delivered to a binary that cannot run it, but shipping
`expo-updates` is a native change and wants a real device test first.

Before any submission, work through [`docs/store-release.md`](store-release.md): it is the
checklist of what both stores reject apps for, and the framing that keeps a simulator out of
the financial-services review path.

---

## 10. When to stop paying $0

Move off the free tier when any of these is true, and not before:

- A host reclaim or a 02:00 outage is unacceptable → managed Postgres + a second host.
- You need "restore to 03:41:12 yesterday" → it is available now, via WAL archiving in
  `docker-compose.hardening.yml` (see `docs/hardening.md`).
- You need to know a release broke something before a user tells you → log aggregation is in
  `docker-compose.hardening.yml`; add a crash reporter next.
- You are submitting to the App Store → the $99 is unavoidable and buys the only real
  distribution channel a phone app has.