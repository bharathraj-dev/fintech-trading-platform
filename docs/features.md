# Northstar Feature Catalog

This document catalogs the capabilities built into the Northstar paper-trading platform,
grouped by domain. It is the single source of truth for "what the system does" and is
intended to keep docs, roadmap, and release notes aligned.

---

## 1. Auth & User Management

- **RS256 JWT access tokens** — signed access tokens with asymmetric key pairs.
- **Rotating single-use refresh tokens** — each refresh mints a new access + refresh pair and invalidates the previous refresh token (rotation + reuse detection).
- **Email verification** — confirm ownership of an email address before granting full account use.
- **Password reset** — token-based password recovery flow.
- **KYC** — know-your-customer identity verification step.
- **Account deletion** — full account closure path (cancels resting orders via `POST /api/orders/internal/cancel-open`, closes account, revokes sessions/tokens, and records audit logs).
- **Admin roles** — role-based access control for platform administrators.

## 2. Order Path

Order lifecycle flows through the following services:

1. **Order Service** — validates the order and orchestrates the lifecycle (persistence, status transitions).
2. **Risk Service (gRPC)** — pre-trade risk checks (leverage, drawdown, etc.) before the order is admitted.
3. **Wallet Service** — atomic reservation of cash or base asset to prevent double-spending.
4. **Matching Engine (gRPC)** — the order is admitted to the Central Limit Order Book.

## 3. Matching Engine

- **Price/time priority** — FIFO Central Limit Order Book; best price first, then earliest timestamp.
- **Partial fills** — orders can fill partially and remain open for the remainder.
- **Amend / Cancel** — modify or cancel live orders.
- **Time-in-force**: FOK (Fill-or-Kill), IOC (Immediate-or-Cancel), DAY, GTC (Good-Til-Cancelled).
- **Self-trade prevention** — an order does not match against its own contra orders.
- **Execution replay** — fills can be replayed for audit/recovery.

## 4. Settlement

- A background worker consumes recorded fills.
- **Idempotent per execution** — releasing locked cash/base asset and applying the execution to the portfolio is safe to retry.
- **Retried with backoff** — transient failures are retried with exponential backoff.
- Releases the order's locked cash or base asset and applies the execution to **Portfolio Service**.
- `/health` reports queue depth.

## 5. Ledger

- **Double-entry bookkeeping** — every transaction satisfies `sum(debits) == sum(credits)`.
- **Append-only audit events** — immutable, tamper-evident ledger history.

## 6. Market Data

- **Deterministic price simulator** — reproducible simulated price movement.
- **History seeder** — multi-year daily bars from Yahoo, then Stooq, then a deterministic synthetic series; plus five sessions of 5-minute bars for intraday windows.
- **Candles at 1m / 5m / 1h / 1D** — OHLCV aggregation across multiple timeframes.
- **Redis Streams → WebSocket ticker** — real-time tick/order-book depth streaming to clients.

## 7. Frontend Portal (Next.js)

- Dashboard
- Markets
- History
- Orders
- Portfolio
- Funding
- Account
- Admin
- Assistant (platform assistant)
- Learn (curriculum page)
- Legal pages

## 8. Ops

- **Prometheus / Grafana** — metrics collection and dashboards.
- **Health checks** — per-service `/health` endpoints.
- **CI** — lint, Alembic migrations, test suites, Docker image builds, stack contract tests.
- **TLS cert rotation** — certificate issuance and rotation (handled by the `tls-init` service).

---

*Maintained in `docs/features.md`. Cross-reference: `README.md` (Key Components), `docs/api.md`, `docs/architecture.md`, `docs/store-release.md`.*