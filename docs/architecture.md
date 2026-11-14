# FinTech Trading Platform - Architecture

## System Overview

Northstar is an institutional-grade, event-driven Central Limit Order Book (CLOB) electronic trading exchange and portfolio system built on Python microservices, Next.js, PostgreSQL, Redis, Kong, and Nginx.

```
[Trader / Frontend UI (Next.js)]
               │
               ▼
[Nginx Edge Reverse Proxy (TLS :8443, plaintext :8080 redirects)]
   │                     │                       │
   ▼                     ▼                       ▼
(/api/*)              (/graphql)              (/ws/*)
[Kong API Gateway]  [Dashboard Service]     [Ticker Service]
   │                                             ▲
   ├──► [Auth Service]                           │ (Redis Streams)
   ├──► [User Service]                           │
   ├──► [Wallet Service]                         │
   ├──► [Market Service] ────────────────────────┘
   ├──► [Order Service]
   │         │
   │         ├──► [Risk Service (gRPC)]
   │         ├──► [Wallet Service (REST)]
   │         └──► [Matching Engine (gRPC)]
   │                   │
   │                   └──► Emits Executions / Fills
   │                             ├──► [Portfolio Service (gRPC)]
   │                             └──► [Ledger Service (REST)]
   └──► [Ledger Service]
```

## Microservices Catalog

1. **Edge & Gateway**:
   - `gateway/nginx`: Handles SSL termination, edge rate limiting, security headers, request ID injection, and routing.
   - `gateway/kong`: Routes `/api/*` microservices, manages CORS, token headers, and rate limiting.
2. **Execution & Matching**:
   - `services/matching-engine`: High-performance FIFO Central Limit Order Book with order sequence replay and cancel idempotency.
   - `services/order-service`: Orchestrates order lifecycle, pre-trade risk checks, balance reservations, and fills.
3. **Financial Accounting & Risk**:
   - `services/risk-service`: Real-time gRPC policy evaluation, position sizing, margin, and notional limit checks.
   - `services/wallet-service`: Multi-asset account balances, atomic reservations/locks to prevent double-spending.
   - `services/ledger-service`: Double-entry accounting ensuring $\sum \text{debits} == \sum \text{credits}$ across all transactions.
   - `services/settlement-service`: Background consumer of `matching_execution_events`. Turns a recorded fill into moved money (wallet reservation consumption) and an updated position (portfolio `ApplyExecution`), in that order, with per-execution idempotency and exponential-backoff retries.
4. **Market Data & Portfolio**:
   - `services/market-service`: REST and gRPC catalog of instruments, ticks, and aggregated candles (1m, 5m, 1h, 1d).
   - `services/ticker-service`: WebSocket push layer streaming order book depth and live ticks over Redis Streams.
   - `simulator`: Stochastic price generation engine modeling realistic order book dynamics.
   - `services/portfolio-service`: Position tracking, mark-to-market calculations, and realized/unrealized PnL.
   - `services/dashboard-service`: Unified GraphQL analytics aggregator querying portfolio, metrics, and market stats.
5. **Client Presentation**:
   - `frontend/`: Next.js App Router trading portal with order ticket submission, live candlestick charts, order books, and balance monitoring.

## Service Contracts

Transport is chosen per service and is contractual:

- **gRPC** (`proto/`): `matching-engine`, `risk-service`, `portfolio-service`, and `market-service`.
- **REST/JSON**: `wallet-service`, `ledger-service`, `order-service`, `user-service`, `auth-service`, `ticker-service` (WebSocket), and `dashboard-service` (GraphQL).

`wallet-service` was previously described by an unimplemented `proto/wallet.proto`. No service ever imported the generated stubs, and `order-service` has always reached the wallet over HTTP at `/api/wallet/order-reservations`. The dead proto was removed so the contract matches the implementation; adding gRPC to the wallet later means implementing the service first and then reintroducing the definition.

## Position and Leverage Model

The platform is **spot-first**, and shorting is opt-in per instrument. Two separate mechanisms are involved and they are not interchangeable:

| Mechanism | Where it lives | What it does |
|---|---|---|
| `instruments.allow_short` | `database/models.py`, default `false` | Grants permission to hold a negative position in that instrument |
| `risk_policies.maximum_leverage` | risk-service | Caps projected exposure relative to account equity for the margin check |

Rules the code enforces today:

1. Every instrument defaults to `allow_short = false` (spot-only). A sell order that would drive the position below zero is rejected by `evaluate_order` with `RISK_FAILURE_CODE_POSITION_LIMIT` and the message "Instrument is spot-only and does not permit short positions".
2. Selling an existing position, including closing it entirely, is always allowed.
3. `maximum_leverage` governs margin sizing; it never makes a spot-only instrument shortable. Setting leverage above 1 does not create a borrow.
4. Wallet reservations only lock assets the trader already owns, so there is no borrow/settlement path for a leveraged short. `allow_short = true` should therefore only be enabled once a borrow ledger and forced-liquidation flow exist.

In short: **the risk policy is leverage-aware, but the settlement model is spot.** The `allow_short` flag is the single switch that separates the two, and it defaults to the safe value.

### Risk decision trail

`CheckOrder` evaluates the order against the caller's policy and records the outcome in
`risk_decisions`, returning a `decision_id` with the verdict. The order row only exists after the
wallet reservation succeeds, so `order-service` then calls `LinkOrderDecision` to attach that
approval to the order it authorised. Linking is idempotent for the same order and refuses a
decision that belongs to another account, another order, or is not `approved`. If the link fails,
order-service releases the reservation and rejects the order with `503 RISK_LINK_FAILED`: an
approval that cannot be traced to an order is not a valid audit trail.

`projected_drawdown` is recomputed from the order rather than copied from the current figure. The
evaluator derives peak equity from the account's current drawdown and equity, then marks it down by
the new order's potential loss. An order that would push the account past its drawdown limit is
rejected even when the current drawdown is still inside it.

Instrument tick and quantity alignment is enforced in order-service whether or not the risk gate is
enabled, because alignment is a property of the venue, not of a user's policy.

## Web Console Delivery

The Next.js console is built as a standalone server bundle (`output: "standalone"` in `frontend/next.config.mjs`) and runs as the `frontend` Compose service on port 3000. Nginx proxies `location /` to it, so the browser reaches the UI and the API on the same origin and no cross-origin preflight is involved. `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_GRAPHQL_URL` are inlined at image build time and both default to empty, which makes the client resolve `/api` and `/graphql` against whatever origin served the page; the same bundle therefore works over TLS and over a plaintext dev port without a rebuild.

## Edge TLS

Nginx terminates TLS on `:8443`. Plain HTTP on `:8080` answers `/health` for the container probe and returns `308` for everything else, so the API is not reachable in clear text.

Key material is not baked into an image and not committed. The `tls-init` Compose service runs `gateway/tls/generate-certs.sh` before nginx starts and writes into `gateway/tls/certs/` (bind mount, read-only inside nginx, ignored by git). It is idempotent — a valid leaf covering the configured hosts is left alone — and it rotates when the leaf is inside `TLS_RENEW_BEFORE_DAYS` of expiry, when `TLS_HOSTS` changes the subjectAltName set, or when asked: `make tls-rotate` reissues the leaf and reloads nginx. The development CA is issued once and reused, so a browser or curl only trusts it once (`make tls-ca`).

Protocol policy lives in the `http` block of `gateway/nginx/nginx.conf`: TLS 1.2 floor, ECDHE + AEAD ciphers only, session tickets disabled, HSTS with a one-year max-age on every TLS response.

### Production TLS

The development CA is the right answer for a laptop and the wrong one for a URL people visit: every browser warns, and `nginx` publishes only on `127.0.0.1`, so nothing off-host can reach it. `docker-compose.prod.yml` therefore adds a `tls-proxy` service (Caddy) that owns 80/443, obtains a real certificate, and forwards to `nginx:8443` over the private `edge_public` network. The locally-issued certificate is used for that internal hop only, which is why its verification is skipped there. The overlay also no-ops `tls-init`: left running, it would reissue a local certificate over real ones on the next `up`. See `docs/deployment.md`.

## Account Recovery Mail

Before this existed, the only route a verification or reset token had to its owner was the HTTP response that requested it - `AUTH_EXPOSE_ACTION_TOKENS` was the whole mechanism, and it is a credential leak anywhere but a laptop.

`common/mail.py` is the transport: one provider (`resend`), one JSON POST, no templating service, no retry. Mail is queued through FastAPI's background tasks and sent **after** the response, for two reasons. A provider round-trip inside `/password-reset/request` would make the branch where the address has an account measurably slower than the branch where it does not, which is a timing oracle in a handler whose entire job is to answer identically either way. And a mail outage must not turn a committed reset request into a `500`: the token is already durable, and the caller can re-request. A failure is logged as `mail.delivery_failed` with a status code, never with the link.

The body always states that the platform is a paper-trading simulator and that no real money is involved.

## Error Reporting

A boundary that only calls `console.error` is invisible in production. `frontend/lib/errors.ts` posts a small JSON record to `ERROR_REPORT_URL` (server) or `NEXT_PUBLIC_ERROR_REPORT_URL` (browser) and is silent when neither is set, so a build without a collector behaves exactly as before. `frontend/instrumentation.ts` implements Next's `onRequestError` hook so a server-side throw is reported without a vendor SDK; swapping in Sentry later is a change to one file.

Reports are redacted before they leave: reset and verification links carry a live token in the query string, so the token, access token, refresh token and email parameters are replaced in the route **and** in the message and stack.

## Observability

Every FastAPI service exposes `GET /metrics` in Prometheus text format. The exporter is `services/common/metrics.py` — a dependency-free, process-local registry, so no service gains a new requirement.

| Metric | Type | Labels |
| --- | --- | --- |
| `service_up` | gauge | `service` |
| `service_uptime_seconds` | counter | `service` |
| `http_requests_in_flight` | gauge | `service` |
| `http_requests_total` | counter | `service`, `method`, `path`, `status` (2xx/4xx/5xx) |
| `http_request_duration_seconds` | histogram | `service`, `method`, `path` |

Two deliberate choices worth keeping:

1. **Route templates, not raw URLs, are the `path` label.** FastAPI records the matched route (for example `/api/orders/{order_id}`) in `request.scope["route"]`. Using the raw path would create one series per order ID and melt Prometheus.
2. **`/metrics` is excluded from its own counters**, so scrape traffic never shows up as user load.

The gRPC-only services (`risk-service`, `matching-engine`, `portfolio-service`) serve no FastAPI surface, so they publish the same counters from a stdlib HTTP listener on `METRICS_PORT` (9100) and count RPCs through a server interceptor (`services/common/grpc_metrics.py`). That listener is reachable only over the `metrics_private` network, which contains Prometheus and those three services — the monitoring stack is deliberately not a member of `data_private` just to read counters. Health-probe RPCs are excluded from the counters so a 10s probe cannot masquerade as traffic, and `GrpcErrorRateHigh` alerts on the non-OK share per method.

`infrastructure/monitoring/` holds the Prometheus scrape config, four alert rules (`ServiceDown`, `HighErrorRate`, `SlowRequests`, `GrpcErrorRateHigh`), and Grafana provisioning with a `Northstar Overview` dashboard. Grafana is published on `127.0.0.1:3001`; Prometheus on `127.0.0.1:9090`.

## Self-Trade Prevention

The book never matches an order against another order from the same account. Without this, a trader could post a bid and an ask that cross, and the engine would fill them against each other: a wash trade that produces volume and a settlement round trip while moving no net money.

The policy is **cancel aggressor** — the incoming order is refused, not the resting one:

| Situation | Result |
|---|---|
| Incoming order would reach the caller's own order before it is filled | `state = rejected`, `rejection_code = SELF_TRADE_PREVENTED`, no fills, resting order untouched |
| Incoming order is fully filled before reaching the caller's own order | Fills normally |
| Resting order belongs to another account | Fills normally |
| Stop-limit order triggers and would reach the caller's own order | Refused during the tick pass, same code |

Three details make this safe rather than merely restrictive:

1. **The check runs before the FOK check and before `_execute`.** A partial fill followed by a refusal would leave one order holding both executions and a rejection. `MatchingEngine._self_trade_blocked` walks the opposite book in the same price-time order `_execute` would and stops at the first self order.
2. **The resting order is deliberately left alive.** It was placed first, its funds are still locked, and every other account can still trade against it. Cancelling it would silently retire an order the user never asked to cancel. The remedy is on the caller: cancel your own order, then retry.
3. **Order-service unwinds the reservation.** A rejected engine response means the reservation was never touched, so `POST /api/orders` releases it and records `order.rejected` with `result = denied` and `metadata.reason = SELF_TRADE_PREVENTED`. The caller gets `409` with the same code. `release_order_reservation` refunds `remaining_amount` - the part settlement has not consumed - so the same call is also correct on a partly filled order.

The same unwinding applies to any outright engine rejection, which is how `FOK_NOT_FILLED` orders now stop holding a reservation they can never use.

This is a fixed rule, not a per-instrument setting. An instrument-level policy (decrement-and-cancel, or self-trade allowed for a designated market maker) would need an order-flag and a column on `instruments`; nothing in the current model asks for that.

## Order State Reconciliation

The matching engine owns `matching_orders.state`, and order-service owns `orders.state`. Fills need no reply path - order-service reads `executions` and derives `filled`/`partially_filled` from them - but three transitions happen with nobody listening: a DAY order expires at its deadline, a stop-limit order is refused during a tick pass, and an order the engine cancelled leaves the book. Each one is two bugs if left alone: the order reads as live in `/api/orders` and in the order history, and its wallet reservation keeps funds locked against an order that can never fill.

`services/order-service/app/reconcile.py` closes both. Every `RECONCILIATION_INTERVAL_SECONDS` (default 60, `RECONCILIATION_ENABLED=false` disables it) it selects orders that are still live on our side but terminal in the book, then:

1. Releases the wallet reservation **first**. If the wallet call fails, the order stays live and the next pass retries; committing the terminal state first would leave the funds locked with nothing left looking at them.
2. Copies the engine's state and writes `order.expired` (result `success`), `order.cancelled` (`success`) or `order.rejected` (`denied`), with `metadata.reason = engine_state_reconciled`, `engine_state`, and `reason_code`.
3. Recovers the engine's own rejection code from its last `status` event, because a refusal that happens mid-tick never reaches a client response - `SELF_TRADE_PREVENTED` or `FOK_NOT_FILLED` would otherwise be invisible.

Two guards keep it from doing harm:

- **Orders with a pending `settlement_records` row are skipped.** The wallet debits before the portfolio is credited, and the release would otherwise race the settler for the same remainder.
- **Only remaining funds are released.** `release_order_reservation` refunds `remaining_amount`, which consumption already reduced by every settled fill, so a partly filled order gives back exactly its unfilled part.

This pass is why `orders.state` can change without a request: an order the trader never cancelled can become `expired` or `rejected` while the tab sits open.

## What a Fill Does

The trade lifecycle runs from order submission to settled money. Verified against a running
stack with one seller and one buyer crossing at a maker price:

| Step | Status | Where |
| --- | --- | --- |
| Order accepted, funds locked | works | `order-service` → `wallet-service /order-reservations` |
| Resting order, price/time priority | works | `matching-engine` |
| Cross, `executions` rows written for both sides | works | `matching-engine._match` |
| Order reads back as `filled` with fills and average price | works | `order-service._effective_state` |
| Cancel releases the lock | works | `order-service` → `wallet-service /release` |
| Locked funds settle on a fill | works | `settlement-service` → `wallet-service /order-reservations/{id}/executions` |
| Position updated on a fill | works | `settlement-service` → `portfolio-service ApplyExecution` |
| Position kept equal to wallet holdings | works | `portfolio-service` reconciliation pass |

`matching-engine` appends one `fill` event per side to `matching_execution_events`. The settlement
worker copies each event into `settlement_records` once per `execution_id`, leases a batch with
`FOR UPDATE SKIP LOCKED`, and calls the wallet and the portfolio. Both downstream calls key their own
idempotency on `execution_id`, so a claim that is retried after a crash replays instead of
re-settling: the wallet returns `replayed: true` and the portfolio returns `applied: false`.

Money moves before inventory is credited, because the wallet is the authoritative record of what a
user owns. A failure is retried with exponential backoff and retired as `failed` after
`SETTLEMENT_MAX_ATTEMPTS`; `/health` on the settlement service reports both queue depth and worker
counters.

That ordering also settles the question of inventory the book never recorded. The wallet's
consumption receipt reports the account's holding of the base asset *after* the fill, so the
settlement worker forwards it as `inventory_after`. When the portfolio's position is missing or too
small - the case where a base asset was funded straight into the wallet instead of bought on the
book - `portfolio-service` adopts the level the wallet just proved, prices those units at the fill
itself so no profit is invented, and then applies the execution. Without that hint the portfolio
keeps refusing to sell inventory it was never credited, which is the behaviour for any caller that
cannot vouch for the balance.

Funding has the mirror problem: a deposit credits a balance but no position row, so a holder would
see an empty portfolio until their first trade. `GetPortfolio` therefore reconciles once on read -
any active instrument whose base asset is held in the wallet but missing from the portfolio is
opened at the current mark price, a neutral basis because funding never records what the asset
cost. The sync is best-effort: if the wallet is unreachable the read still returns the positions it
already knows about.

Reading is not enough to keep the two in step, because the reverse movement has no reader to trigger
it: withdrawing a base asset debits the wallet and leaves the position overstating the holding.
`portfolio-service` therefore also reconciles on a timer (`RECONCILIATION_INTERVAL_SECONDS`, default
300s) against `wallet-service /api/wallet/internal/holdings`, which reports every non-zero balance.
Any account and instrument pair whose quantity disagrees is logged as drift and, unless
`RECONCILIATION_REPAIR=false`, corrected to the wallet's figure. Only the quantity moves: units added
are carried at the mark price and units removed leave the basis and realised PnL untouched, because
funding is not a trade and must not invent profit.

Two cases are deliberately left alone. An asset held in the wallet that maps to no single active
instrument is skipped rather than guessed at, and so is any account with a settlement record still
`pending` - the wallet debits before the portfolio is credited, so mid-settlement an account genuinely
looks short by the fill, and correcting that would fight the settlement worker.

## Audit Trail

The `audit_events` table was append-only but nearly empty on the money path: auth, user and risk
wrote to it, while wallet, order and ledger wrote nothing. A single writer now covers every service
that moves value or changes an entitlement: `services/common/audit.py::record_audit`. It adds the row
to the *caller's* session, so the entry commits or rolls back with the change it describes. The log
can therefore never claim a payout the wallet did not make, and never loses one it did.

| Event | Actor | Written when |
| --- | --- | --- |
| `wallet.deposit`, `wallet.admin_credit` | funding user or operator | Available balance credited |
| `wallet.withdrawal`, `wallet.withdrawal_held` | requesting user | Withdrawal paid or held for review |
| `wallet.withdrawal_approved` (`success`) / `wallet.withdrawal_rejected` (`denied`) | reviewer | Operator decision, with `subject_user_id` in the metadata |
| `wallet.fill_settled` | trading user | Reservation consumed for a fill, with the settled amount |
| `order.submitted`, `order.cancelled` | ordering user | Order accepted or cancelled (cancel records `state_before`) |
| `order.rejected` (`failure`) | ordering user | Order refused by risk, wallet or validation |
| `ledger.transaction_posted` | posting user or service | A balanced journal transaction was appended |

`result` is `success`, `failure` or `denied`. A rejection by an operator is `denied`, not `failure`:
the request was understood and refused on purpose, which is a different thing to a system error.
`correlation_id` is carried through from the request when present, so every row a single trade
produced can be followed end to end.

Reading is operator-only: `GET /api/users/admin/audit-events` filters by event-type prefix (`wallet.`,
`order.`) or actor, newest first. The gate reads `users.role` from the row rather than from the token,
so revoking an operator takes effect on their next request instead of when their token expires. The
migration added indexes on `(created_at)`, `(event_type)` and `(actor_user_id)`; the table was
write-only before that.

## Withdrawal Review

Withdrawals used to pay out on request. They now pass a state machine:

```
requested --(amount >= WITHDRAWAL_APPROVAL_THRESHOLD)--> pending
   pending --approve--> completed     money leaves against system:external:<asset>
   pending --reject---> rejected      the hold is reversed, funds spendable again
   requested --(below threshold)---------------------> completed
```

A held withdrawal does not touch `system:external` at all: `available` decreases, `locked` increases,
and the ledger pair moves value between the user's own `:available` and `:locked` legs. Approval
consumes the hold and posts the money-out pair; rejection reverses the hold. The funding row keeps
`reviewed_by`, `reviewed_at` and an optional `reviewer_note`, so the decision has an owner.

`WITHDRAWAL_APPROVAL_THRESHOLD` defaults to `0`, which reviews every withdrawal; raising it
auto-settles smaller ones. `None` disables review and is only used by internal service paths that are
already operator-initiated. A second decision returns `409 WITHDRAWAL_NOT_PENDING` because the row is
locked `FOR UPDATE`, and the cached idempotent response is rewritten on decision so a client retrying
its original request sees the outcome rather than the pending snapshot it was first given.

The operator surface is `/admin` in the web console: the withdrawal queue and the compliance log.
Hiding the navigation link for non-operators is presentation only - every endpoint behind the page
re-checks the role.

## Identity Verification

A KYC submission is stored first and forwarded second. `POST /api/users/me/kyc` writes the pending
submission, the user's `kyc_status` and the audit row in one transaction, then hands the application
to the provider from a background task. A provider outage therefore delays verification; it does not
lose an application or fail the user's request.

`KYC_PROVIDER=manual` is the shipped setting: nothing leaves the platform and an operator decides
from the console. `KYC_PROVIDER=webhook` posts the application to `KYC_ENDPOINT` with
`KYC_API_KEY`, and the provider's decision arrives at `POST /api/users/kyc/webhook`. That callback is
the only unauthenticated path that can set `kyc_status = verified`, so it is authenticated by an
HMAC-SHA256 over the exact raw body with `KYC_WEBHOOK_SECRET` before any field is read. The payload
echoes our submission id, which avoids storing a second vendor identifier and keeps the callback
mapping one-to-one with our row.

Both the callback and an operator decision go through the same review path, so `kyc_review` audit
rows are identical apart from `actor_user_id` (`null` for the provider). A retried callback for a
submission that is no longer pending is acknowledged without a second write. The vendor adapter is
deliberately outside this repository: everything here speaks one vendor-neutral JSON shape.

## Notifications

The notification centre is a read model over `audit_events`, not a second delivery system. Every
user-facing action already writes an audit row in the same transaction as the change, with the
acting user on `actor_user_id`; withdrawal decisions name the subject in
`metadata.subject_user_id`. Deriving the feed from those rows means a notification cannot be
delivered for a change that did not commit, and there is no outbox to fall behind.

`GET /api/users/me/notifications` whitelists the user-facing event types and formats a title and
message from the stored metadata. Internal reconciliation and risk rows are deliberately excluded.
Read state is the browser's last-seen timestamp: storing it server-side would add a column and a
write path for a preference that is not worth a migration.

## Account Deletion

Closing an account is a sequence, not a flag flip. `user-service` verifies the password, then asks
`order-service` to cancel every resting order over the internal cancel route, and only then erases
the identity: the password is deleted, the address and username become reusable placeholders, and
every session, refresh token and pending action token is revoked in the same transaction. If the
cancellation fails the request is `503` and nothing changes, because a live order that fills after
closure settles against an account whose owner can no longer sign in. `order-service` is the only
writer of `orders.state`, so the deletion path never touches that table itself.

Balances and ledger rows are kept. Reversing settled double-entry journals to erase a paper account
would break the invariant that debits equal credits, and the surviving row is an opaque id that
`audit_events.actor_user_id` can still resolve.

## Operating Note: Kong and Recreated Containers

Kong DB-less resolves service hostnames once and caches the Docker DNS answer for the record TTL
(10 minutes). Recreating a service with `docker compose up -d --build <service>` therefore leaves the
gateway routing that hostname to a stale IP, which surfaces as a 404 from a *different* service.
`make rebuild SERVICE=<name>` rebuilds the service and bounces `kong` and `nginx` together.

