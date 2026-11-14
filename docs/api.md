# Northstar Trading Platform — API Reference

All client traffic enters through the edge proxy at **`https://localhost:8443`** (Nginx → Kong for
`/api/*`, direct for `/graphql` and `/ws/*`). Service ports are internal and not published. Plain
HTTP on `:8080` answers only `/health` and redirects everything else to `:8443` with a `308`, so a
request made over `http` keeps its method and body across the hop.

The certificate is issued locally by `gateway/tls/generate-certs.sh` and signed by the development CA
at `gateway/tls/certs/ca.crt`. Point a client at it once:

```
curl --cacert gateway/tls/certs/ca.crt https://localhost:8443/api/market/instruments
```

```
https://localhost:8443/api/auth/...      -> auth-service
https://localhost:8443/api/users/...     -> user-service
https://localhost:8443/api/wallet/...    -> wallet-service
https://localhost:8443/api/market/...    -> market-service
https://localhost:8443/api/orders/...    -> order-service
https://localhost:8443/api/ledger/...    -> ledger-service
https://localhost:8443/graphql           -> dashboard-service
wss://localhost:8443/ws/market           -> ticker-service
```

gRPC-only services (`matching-engine`, `risk-service`, `portfolio-service`) are never exposed at the
edge. Contracts live in [`proto/`](../proto).

---

## Conventions

### Authentication

Every endpoint except health checks, the unauthenticated `/api/auth/*` entry points listed below and
`GET /api/market/*` requires a bearer token:

```
Authorization: Bearer <access_token>
```

Tokens are issued by `auth-service`, are bound to a database session row, and are revoked on logout.
A token stops working immediately if the session is revoked/expired or the user is suspended.

Access tokens are short-lived (15 minutes). The refresh token beside them is what keeps a closed
browser signed in: `POST /api/auth/refresh` exchanges it for a new pair without a bearer token.

### Internal service authentication

Endpoints marked **internal** require a shared service token instead of a user token:

```
X-Internal-Service-Token: <ORDER_SERVICE_TOKEN>
```

They are reachable only from inside the private network; Kong does not route them publicly.

### Error format

```json
{ "detail": "Human readable message" }
```

Structured failures from wallet and KYC flows return a code:

```json
{ "detail": { "code": "INSUFFICIENT_FUNDS", "message": "Insufficient available USD for withdrawal" } }
```

| Status | Meaning |
|---|---|
| 400 | Malformed or contradictory request |
| 401 | Missing, invalid, revoked, or expired token |
| 403 | Authenticated but not allowed (wrong user, missing internal token, KYC required) |
| 404 | Resource does not exist or is not visible to the caller |
| 409 | Conflict — duplicate key, insufficient funds, invalid state transition |
| 422 | Schema or business-value validation failure |
| 503 | Dependency (database/market data) unavailable |

### Idempotency

Money-moving and order endpoints accept an `idempotency_key` (`X-Idempotency-Key` header on orders,
body field elsewhere). Replaying the same key with the same payload returns the original response with
`"replayed": true`. Replaying the same key with a different payload returns **409**
`IDEMPOTENCY_CONFLICT`.

### Decimal precision

All monetary values are decimal strings, never floats. Money uses `NUMERIC(24,8)`; risk policy values
use `NUMERIC(24,4)`.

---

## Auth Service — `/api/auth`

### `POST /api/auth/register`

```json
{ "username": "trader_pro", "email": "trader@example.com", "password": "Str0ng-Passphrase" }
```

`201` → `{ "access_token": "...", "expires_at": "...", "refresh_token": "...", "refresh_expires_at": "...", "user": { ... } }`
`409` if the username or email is already taken. The account, its first session and its email
verification token are written in one transaction: an account with no session is an account whose
owner cannot tell whether registration worked.

### `POST /api/auth/login`

`{ "email": "...", "password": "..." }` → `200` with the same shape as register.
Failed logins are recorded as `login_failure` audit events; response is always a generic 401.

### `POST /api/auth/refresh`

`{ "refresh_token": "..." }` → `200` with a new access token and a new refresh token.

No bearer token is required, which is the point: the caller is using this because its access token
expired. Each refresh token is single-use. Presenting one that was already spent is treated as
theft — the whole session family is revoked, the revocation is committed before the 401 is sent, and
an `token_refresh_replay` audit event is written. A client therefore has to serialise its refreshes;
the console shares one in-flight refresh across every request that hits a 401 at the same time.

### `POST /api/auth/logout`

Revokes the current session. Accepts a bearer token, a `{ "refresh_token": "..." }` body, or both;
the body alone is enough for a browser that reopened after its access token expired. `204` on
success, and the session's refresh family is revoked with it.

### `GET /api/auth/me`

```json
{ "id": "…", "username": "trader_pro", "email": "…", "status": "active", "email_verified_at": null }
```

The auth service's own view of the caller. `/api/users/me` is the trading profile and does not carry
`email_verified_at`, so this is what the account screen reads to decide whether to offer verification.

### `GET /api/auth/sessions`

Live sessions for the caller, newest first. Each row carries the session `id`, `issued_at` and
`expires_at`, plus `current` — true for the session that authenticated this request, so the
account screen can label it instead of offering to sign the reader out of the page they are on.
Deleting one with `DELETE /api/auth/sessions/{id}` revokes that session and its refresh tokens.
Revoking another user's session is a `403`.

### `POST /api/auth/password-reset/request`

`{ "email": "..." }` → `202` with the same message whether or not the address belongs to an account.
A different answer for a known address would turn this into a list of who banks here. Without a mail
transport the token comes back in the body as `token` when `AUTH_EXPOSE_ACTION_TOKENS` is on; it is
`null` otherwise.

### `POST /api/auth/password-reset/confirm`

`{ "token": "...", "new_password": "..." }` → `204`. Single-use, valid for one hour, and replaced
by any newer request. Every session and refresh token for the account is revoked, because a reset is
also the recovery path for a compromised account.

### `POST /api/auth/password-change`

Authenticated. `{ "current_password": "...", "new_password": "..." }` → `200` with a fresh token
pair. Every other device is signed out; the caller keeps working, since being logged out of the
device you just secured is not a feature.

### `POST /api/auth/email-verification/request`

Authenticated. `202` with `{ "message", "token" }`, where `token` is populated only on a deployment
with `AUTH_EXPOSE_ACTION_TOKENS` and no mailer. An already-verified address returns `202` with no
token.

### `POST /api/auth/email-verification/confirm`

`{ "token": "..." }` → `204`, single-use, valid for 24 hours. Idempotent: clicking the same link
twice is not an error.

---

## User Service — `/api/users`

### `GET /api/users/me`

```json
{
  "id": "…", "username": "trader_pro", "email": "trader@example.com",
  "display_name": null, "status": "active", "kyc_status": "unverified",
  "role": "trader", "created_at": "2026-10-27T12:00:00Z"
}
```

`role` ∈ `trader | admin`. It gates the operator console; the endpoints behind it re-read the
role from the user row on every request, so demotion takes effect immediately.

### `PATCH /api/users/me`

Accepts `display_name` and/or `email`. `409` if the email is already used by another account.
Changing the address clears `email_verified_at`: verification is a statement about a mailbox, and
the new one has not been proven.

### `DELETE /api/users/me`

```json
{ "password": "…" }
```

`204`. Required by both app stores, and the erasure is a legal obligation in the markets they
sell in. The password is re-entered because a borrowed session must not be enough to erase an
account; a mismatch answers `400` with `INVALID_PASSWORD` and changes nothing.

The row survives — `audit_events.actor_user_id` references it and that table is append-only — so
deletion closes the account (`status = closed`), replaces the email and username with
`deleted_<uuid>` placeholders that free the originals for reuse, deletes the credential and
revokes every session, refresh token and pending action token in the same transaction. Balances
and ledger entries are kept: reversing settled double-entry rows would break the invariant that
debits equal credits. The caller's access token stops working on its next request because the
session it names is revoked.

Open orders are cancelled first. user-service asks order-service to cancel every resting order
through `POST /api/orders/internal/cancel-open`, and only closes the account once all of them have
left the book. If order-service is unreachable or reports an order it could not cancel, the response
is `503` `ORDER_CANCELLATION_FAILED` and nothing is erased: the account stays open so the caller can
retry. The `account_deletion` audit row records `open_orders_cancelled`.

### `GET /api/users/me/kyc`

```json
{ "user_id": "…", "kyc_status": "pending", "submission": { "status": "pending", "document_last4": "4567", … } }
```

`kyc_status` is one of `unverified | pending | verified | rejected`. Document numbers are never
returned in full — only the last four characters.

### `POST /api/users/me/kyc`

```json
{
  "legal_name": "Ada Lovelace",
  "date_of_birth": "1990-12-10",
  "country": "GB",
  "document_type": "passport",
  "document_number": "P1234567"
}
```

`document_type` ∈ `passport | national_id | drivers_license`. Applicant must be at least 18.
`201` → sets `kyc_status` to `pending`. `409` if already pending or verified.

### `POST /api/users/{user_id}/kyc/review` — internal

```json
{ "status": "verified", "reviewer_note": "documents match" }
```

`status` ∈ `verified | rejected`. Updates the submission and the user's `kyc_status`.
`409` `KYC_NO_PENDING_SUBMISSION` when there is nothing to review.

### `POST /api/users/kyc/webhook` — provider callback

Not browser-authenticated. The caller is the verification provider, authenticated by
`X-KYC-Signature: <hex HMAC-SHA256 of the raw body>` (an optional `sha256=` prefix is accepted) using
`KYC_WEBHOOK_SECRET`. The body is:

```json
{ "submission_id": "…", "status": "verified", "reason": "documents match" }
```

`submission_id` is the id returned by `POST /api/users/me/kyc`. A retried callback for an already
decided submission returns `{ "status": "already_decided" }` and writes no second audit row. `400`
`KYC_INVALID_CALLBACK` for a bad signature or body; `404` `KYC_SUBMISSION_NOT_FOUND` for an unknown id.

### `GET /api/users/admin/kyc-submissions?status=pending&limit=50&offset=0` — operator

The review queue, newest first. `status` also accepts `all`; the item includes the user's username,
email and account status next to the submission, so the console can act without a second lookup.
Document numbers are still reduced to `document_last4`.

### `POST /api/users/admin/kyc-submissions/{user_id}` — operator

Same body and effect as the internal review endpoint, but authorised by the operator's admin token
instead of `X-Internal-Service-Token`. The audit row names the operator as `actor_user_id`.

With `KYC_PROVIDER=manual` (the default) submissions wait for one of these review calls. With
`KYC_PROVIDER=webhook` the submission is also posted to `KYC_ENDPOINT` (bearer `KYC_API_KEY`) and the
signed callback above decides it; manual review remains available as a fallback.

### `GET /api/users/me/notifications?limit=30&before=` — authenticated

The caller's activity feed. Rows are derived from `audit_events`, not stored separately: order,
funding and KYC events already name the acting user, and an operator's withdrawal decision names
the subject in `metadata.subject_user_id`. Only user-facing event types are returned; internal
reconciliation and risk rows are filtered out.

```json
{
  "notifications": [
    { "id": "…", "event_type": "wallet.fill_settled", "title": "Order filled",
      "message": "Fill settled: sell 2 at 101.25.", "result": "success",
      "resource_type": "execution", "resource_id": "…", "created_at": "…" }
  ],
  "next_before": "…"
}
```

Pass `next_before` back as `before` to page older rows. The feed carries no read/unread state;
the console keeps the last-seen timestamp locally.

### `GET /api/users/admin/audit-events?event_type=&actor_user_id=&limit=100&offset=0` — operator

The unified compliance log: every service that moves money or changes an entitlement appends to
`audit_events` in the same transaction as the change it describes.

```json
[ { "id": "…", "event_type": "wallet.withdrawal_approved", "actor_user_id": "…",
    "resource_type": "wallet_funding_transaction", "resource_id": "…",
    "correlation_id": null, "result": "success",
    "metadata": { "subject_user_id": "…", "asset": "USD", "amount": "120.00000000" },
    "created_at": "…" } ]
```

`event_type` filters by prefix, so `wallet.` follows the whole money path and `order.` follows the
order lifecycle. `result` ∈ `success | failure | denied`. A non-operator token gets `403`
`ADMIN_REQUIRED`. Full event catalogue: see `docs/architecture.md`.

---

## Wallet Service — `/api/wallet`

### `GET /api/wallet/balances?assets=USD,BTC`

```json
{ "balances": [ { "account_id": "…", "asset": "USD", "available": "1000.00000000",
                  "locked": "0.00000000", "total": "1000.00000000", "updated_at": "…" } ] }
```

### `POST /api/wallet/deposits`

Simulated funding. The asset account is created on first deposit.

```json
{ "asset": "USD", "amount": "2500.00", "reference": "onboarding_credit",
  "idempotency_key": "dep-2026-10-27-001", "correlation_id": "corr_123" }
```

`201` →

```json
{
  "transaction_id": "…", "user_id": "…", "wallet_account_id": "…",
  "asset": "USD", "direction": "deposit", "amount": "2500.00000000",
  "status": "completed", "balance": { "available": "2500.00000000", "locked": "0.00000000", "…": "…" },
  "ledger_transaction_id": "…", "replayed": false, "processed_at": "…"
}
```

Every deposit writes a balanced double-entry pair: the user's asset account is debited and the
`system:external:<ASSET>` account is credited.

`422` `AMOUNT_LIMIT_EXCEEDED` above `MAXIMUM_DEPOSIT_AMOUNT` (default 1,000,000).

### `POST /api/wallet/withdrawals`

Same body as deposits. `409` `INSUFFICIENT_FUNDS` if available balance is too low; `404`
`ACCOUNT_NOT_FOUND` if the asset account was never funded. Subject to the KYC gate (see below).

The response carries `status`:

| Status | Meaning |
|---|---|
| `completed` | Paid immediately (amount below `WITHDRAWAL_APPROVAL_THRESHOLD`) |
| `pending` | Held for operator review; the amount sits in `locked`, and `system:external` is untouched |

A held withdrawal posts a balanced pair between the user's own `:available` and `:locked` ledger
legs, so no money leaves the platform until a reviewer decides.

### `GET /api/wallet/admin/withdrawals?status=pending&limit=50&offset=0` — operator

Withdrawals awaiting a decision, newest first, joined with the requesting user:

```json
{ "withdrawals": [ { "transaction_id": "…", "user_id": "…", "username": "trader_pro",
  "email": "trader@example.com", "asset": "USD", "amount": "120.00000000",
  "reference": "wire", "status": "pending", "created_at": "…" } ] }
```

### `POST /api/wallet/admin/withdrawals/{transaction_id}/approve` — operator
### `POST /api/wallet/admin/withdrawals/{transaction_id}/reject` — operator

Body: `{ "note": "wire verified" }` (optional, ≤255 chars, stored on the row).

Approval consumes the hold and posts the money-out pair against `system:external:<ASSET>`;
rejection reverses the hold, returning the amount to `available`. Both record `reviewed_by`,
`reviewed_at` and the note, and write `wallet.withdrawal_approved` (`success`) or
`wallet.withdrawal_rejected` (`denied`).

`404` `WITHDRAWAL_NOT_FOUND`, `409` `WITHDRAWAL_NOT_PENDING` (already decided),
`409` `BALANCE_INCONSISTENT` (locked no longer covers the amount). A non-operator token gets
`403` `ADMIN_REQUIRED`.

### `POST /api/wallet/admin/credits` — internal

Same body as deposits plus `user_id`. Records direction `admin_credit` for operator-driven funding.

### `GET /api/wallet/transactions?asset=USD&limit=50&offset=0`

Newest-first funding history (deposits, withdrawals, admin credits).

### Order reservation endpoints — internal

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/wallet/order-reservations` | Reserve quote (buy) or base (sell) funds for an order |
| POST | `/api/wallet/order-reservations/{id}/executions` | Consume reservation for a fill |
| POST | `/api/wallet/order-reservations/{id}/release` | Release remaining reservation on cancel |

### `GET /api/wallet/internal/holdings` — internal

Every non-zero balance across all wallets, for services that reconcile derived state:

```json
{ "holdings": [ { "user_id": "…", "asset": "BTC", "available": "0.40000000",
                  "locked": "0.00000000", "total": "0.40000000" } ] }
```

This is the only wallet endpoint that spans accounts, which is why it needs the internal token. The
portfolio's reconciliation pass compares it against its position quantities; see
[architecture](architecture.md#what-a-fill-does).

### Generic reservation endpoints (authenticated user)

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/wallet/reservations` | Lock funds with a human-readable reason |
| POST | `/api/wallet/reservations/{id}/commit` | Convert a lock into a double-entry transfer |
| POST | `/api/wallet/reservations/{id}/release` | Return locked funds to available |

A reservation is owned by the user whose `user:<id>:<asset>:available` ledger leg opened it. `commit`
and `release` verify that ownership **and** that every wallet account in the request belongs to the
caller; a mismatch returns `403 RESERVATION_FORBIDDEN` or `404 ACCOUNT_NOT_FOUND`. The order flow does
not use these endpoints — it uses the internal `order-reservations` ones above.

---

## Market Service — `/api/market`

### `GET /api/market/instruments?venue=&status=`

List tradeable instruments with the latest tick and 24h statistics.

### `GET /api/market/snapshot/{instrument_id}`

Best bid/ask, last price, volumes, and the current market state.

### `GET /api/market/candles/{instrument_id}?interval=1m&limit=120`

`interval` ∈ `1m | 5m | 1h | 1d`, `limit` ≤ 1000. Returns open/high/low/close/volume per bucket.
The live simulator maintains all four intervals; `1d` buckets close at 00:00 UTC.

---

## Order Service — `/api/orders`

### `POST /api/orders`

```json
{
  "instrument_id": "…",
  "side": "buy",
  "type": "limit",
  "time_in_force": "GTC",
  "quantity": "0.50",
  "limit_price": "65000.00",
  "client_order_id": "cli-001",
  "idempotency_key": "ord-idem-001"
}
```

`type` ∈ `limit | market | stop_limit`; `stop_limit` also requires `stop_price`;
`time_in_force` ∈ `GTC | IOC | FOK | DAY`.

Flow: eligibility check (account + KYC) → instrument validation → client-order-id replay check →
wallet reservation → order persistence → matching-engine submission.

Instrument validation runs even when the risk gate is off: `quantity` must be within
`minimum_order_quantity`/`maximum_order_quantity` and a multiple of `quantity_increment`, and
every supplied price must be a multiple of `price_increment`. Violations are rejected with `400`
and `QUANTITY_BELOW_MINIMUM`, `QUANTITY_ABOVE_MAXIMUM`, `QUANTITY_INCREMENT` or `PRICE_INCREMENT`;
they are never rounded.

When the risk gate is enabled, an approval's `decision_id` is linked to the order before it can
be submitted. If that link fails, the wallet reservation is released, the order is marked
`rejected`, and the response is `503 RISK_LINK_FAILED` rather than submitting an order with an
unauditable risk trail.

`201` → order with `state`, `executed_quantity`, `remaining_quantity`,
`average_execution_price` and `fills[]`.

Reusing `client_order_id` returns the original order instead of creating a second one.

`409` → `{"detail": {"code": "SELF_TRADE_PREVENTED", "message": "…"}}`. The order would have
matched the caller's own resting order on the opposite side, so the book refused it. No fills are
recorded, the resting order is left untouched, and the wallet reservation is released before the
response. The order is still persisted with `state = rejected`, so it appears in the order history
and in the audit log as `order.rejected` with `result = denied`. Cancel the caller's own order on
the other side and resubmit.

An order the engine rejects outright, including `FOK` without enough liquidity, is returned as
`201` with `state = rejected`; its reservation is released the same way.

### `GET /api/orders?instrument_id=&state=&limit=50&offset=0`

Caller's orders only, newest first.

### `GET /api/orders/{order_id}`

`404` if the order exists but belongs to another user.

`state` is not frozen at the value the last request wrote: the matching engine can move an
order to `expired` (DAY time in force), `rejected` (refused during a stop-limit tick pass) or
`cancelled` on its own. order-service copies that state back and releases the leftover wallet
reservation within `ORDER_RECONCILIATION_INTERVAL_SECONDS` (default 60s), so a poll may still see the
order as live for up to one interval after the book closed it.

### `POST /api/orders/{order_id}/cancel` (alias: `DELETE /api/orders/{order_id}`)

Cancels in the matching engine, releases the wallet reservation, and marks the order `cancelled`.
`400` when the order is already `filled`, `cancelled`, `rejected` or `expired`.

### `POST /api/orders/internal/cancel-open` — internal

```json
{ "user_id": "…" }
```

Cancels every `accepted` / `partially_filled` order belonging to the account. Used by
`DELETE /api/users/me`, because the account owner is about to lose the ability to cancel anything.
Requires `X-Internal-Service-Token`; Kong routes the prefix but a browser has no token.

`200` → `{ "user_id": "…", "cancelled": [order_id], "failed": [{ "order_id", "code", "message" }] }`.
A non-empty `failed` means the caller must not consider the account emptied; the orders that did
cancel have already committed, so retrying is safe and only the remainder is attempted.

### `POST /api/orders/{order_id}/amend`

```json
{ "quantity": "1.50", "limit_price": "66000.00", "correlation_id": "…" }
```

`200` → the replacement order. Either field may be omitted to keep the current value.

The exchange cannot resize an order in place without losing its queue position and its price
time priority, so an amend is a cancel followed by a fresh submission: the original becomes
`cancelled`, the new order carries `revision = old.revision + 1` and
`replaces_order_id = old.order_id`, and any fills already recorded against the original stay with
it. The reservation is adjusted by the difference rather than released and taken again, so a trader
who shrinks an order frees exactly the difference and one who re-prices pays for the whole
unexecuted quantity at the new price.

Risk policy is re-checked against the replacement before anything moves, so an amend cannot be used
to step around a limit, and an amend whose quantity is at or below the quantity already filled is
refused with `409 AMEND_BELOW_FILLED`. An amend that needs more funds than are available is
`409 INSUFFICIENT_FUNDS` and leaves the live order untouched. Both the cancel and the replacement
are written to the audit log.

---

## Ledger Service — `/api/ledger`

| Method | Path | Purpose |
|---|---|---|
| POST | `/accounts` | Create a ledger account (`account_code`, `asset`, `account_type`) |
| GET | `/accounts?asset=&account_type=` | List ledger accounts |
| POST | `/transactions` | Post a balanced multi-entry transaction |
| GET | `/entries?transaction_id=&ledger_account_id=&limit=` | Inspect posted entries |
| GET | `/audit` | Entry count and balance audit summary |

`POST /transactions` is idempotent on `transaction_id`: re-posting the same id and the same
posting (accounts, amounts, directions, `reference_type`, `reference_id`) returns the original
result. Re-using an id for a different posting is refused with `409 TRANSACTION_ID_REUSED`
instead of silently reporting a transfer that was never written. Every transaction must balance
per asset (Σ debits = Σ credits).

### Tenant scoping

User tokens only ever see and write their own ledger namespace. Accounts created by the wallet are
named `user:<users.id>:<asset>:<kind>`; anything else (`system:*`) is platform-owned.

| Operation | User token | Internal service token |
|---|---|---|
| `POST /accounts` | `account_code` must start with `user:<your id>:` → else `403 ACCOUNT_NAMESPACE_FORBIDDEN` | any code |
| `GET /accounts` | only your own accounts | all accounts |
| `GET /entries` | only entries on your own accounts | all entries |
| `POST /transactions` | every referenced account must be yours → else `403 LEDGER_ACCOUNT_FORBIDDEN` | any account |

`GET /audit` reconciles every transaction by summing credits minus debits per
`transaction_id`. `status` is `healthy` only when every transaction nets to zero, and
`unbalanced_transactions_count` counts the ones that do not. A user token is scoped to the
caller's own accounts; the internal service token sees the whole ledger.

---

## Dashboard Service — `POST /graphql`

Single endpoint, `application/json`:

```json
{ "query": "{ dashboard { portfolioValue availableCash positionsCount realizedPnl } }", "variables": {} }
```

Queries: `dashboard`, `positions`, `marketOverview`, `recentExecutions(limit)`.
Send the bearer token to scope results to the caller; without it, monetary fields are empty.
A present-but-invalid or expired bearer token is refused with `401
{"detail": {"code": "INVALID_TOKEN", "message": "…"}}` rather than evaluated anonymously, so
the browser can refresh and retry instead of rendering an empty dashboard.

---

## Ticker Service — `wss://localhost:8443/ws/market`

```json
{ "action": "subscribe", "instrument_ids": ["…"], "depth": 1, "from_sequence": 123 }
```

`instrument_ids` is a non-empty list (at most 20, no duplicates). `depth` is fixed at `1`.
`from_sequence` is optional: omit it to follow the live tail, or send the last `sequence`
the client processed to resume. A single cursor covers every stream in the subscription, so
clients that need exact replay should subscribe one instrument at a time.

Server pushes `tick` and `order_book` frames carrying `instrument_id` and `sequence`, and
acknowledges with `{"type": "subscribed", ...}`. If a resume cursor has already fallen out of
the Redis stream, the server sends `{"type": "resync_required", ...}` and closes with `1013`;
reconnect without `from_sequence` to continue. Unknown or inactive instruments close the
socket with `1008`.

A live connection also accepts:

```json
{ "action": "unsubscribe", "instrument_ids": ["…"] }
{ "action": "ping" }
```

`unsubscribe` acknowledges with `{"type": "unsubscribed", "instrument_ids": [...]}` and stops
delivery for those instruments while leaving the socket open; with nothing subscribed the
connection waits for the next control message rather than polling Redis. `ping` answers with
`{"type": "pong"}`. The server sends `{"type": "heartbeat", "server_time": "…"}` when a
subscribed stream has been quiet for `heartbeat_interval_ms` (default 15s), so a client can
tell a live-but-quiet feed from a half-open socket.

---

## Assistant Service — `/api/agent`

Reads the caller's own wallet, positions, recent fills and market history through the same
read-only queries the dashboard uses. It never writes and never sees another user's rows.

### `GET /api/agent/suggestions`

Unauthenticated. Returns the starter prompts the UI shows:

```json
{ "suggestions": ["What is my balance?", "Show my recent orders"] }
```

### `POST /api/agent/chat`

Requires a bearer token.

```json
{ "message": "How has AAPL performed over 15 years?" }
```

`message` is 1–2000 characters. Response:

```json
{
  "answer": "AAPL-USD closed at 231.40 …",
  "provider": "local-engine",
  "intent": "instrument",
  "tools": ["market.daily_history"],
  "generated_at": "2026-10-27T09:14:03Z",
  "suggestions": ["What is my balance?"]
}
```

- `intent` is the routing decision of the deterministic engine (`balance`, `orders`,
  `instrument`, `education`, `sizing`, …). It is reported even when a model writes the prose.
- `provider` is the model name when an OpenAI-compatible endpoint answered, and
  `local-engine` when no key is configured, the call failed, or the reply was rejected.
- `tools` names the internal queries that grounded the answer, so a wrong answer can be traced
  to a query rather than to the model.

There is no streaming and no conversation memory: every request is stateless and answers on its
own. A model is optional (`LLM_API_KEY` unset ⇒ `local-engine`), which is why the feature cannot
be taken down by a provider outage.

---

## Health

Every service exposes `GET /health` on its internal port. The edge exposes `GET :8080/health` over
plaintext (the container probe) and `GET :8443/health` over TLS.
Health returns `200` when the database check passes, `503` otherwise.

---

## KYC gate

`REQUIRE_KYC_FOR_TRADING` (default `false`) controls whether unverified users may trade:

| Action | When gate is off | When gate is on |
|---|---|---|
| Deposit | allowed | allowed |
| Withdrawal | allowed | requires `kyc_status = verified` |
| Place order | allowed | requires `kyc_status = verified` |

Suspended (`status != active`) accounts are always rejected with `403 ACCOUNT_INACTIVE`.

---

## Configuration reference

| Variable | Service | Default | Meaning |
|---|---|---|---|
| `DATABASE_URL` | all | — | PostgreSQL DSN (`postgresql+psycopg://`) |
| `ORDER_SERVICE_TOKEN` | order, wallet, user, ledger | dev token | Internal service-token secret (`X-Internal-Service-Token`) |
| `MAXIMUM_DEPOSIT_AMOUNT` | wallet | `1000000` | Per-deposit cap |
| `MAXIMUM_WITHDRAWAL_AMOUNT` | wallet | `1000000` | Per-withdrawal cap |
| `WITHDRAWAL_APPROVAL_THRESHOLD` | wallet | `0` | Withdrawals at or above this amount wait for an operator (`0` reviews every withdrawal) |
| `REQUIRE_KYC_FOR_TRADING` | order, wallet, user | `false` | Enforce verified KYC before trading |
| `ORDER_SERVICE_URL` | user | `http://order-service:8000` | Where account deletion asks for resting orders to be cancelled |
| `ORDER_SERVICE_TIMEOUT_SECONDS` | user | `10` | Timeout for that call |
| `KYC_PROVIDER` | user | `manual` | `manual` queues for an operator; `webhook` forwards to `KYC_ENDPOINT` |
| `KYC_ENDPOINT` / `KYC_API_KEY` | user | — | Adapter URL and bearer key used when `KYC_PROVIDER=webhook` |
| `KYC_WEBHOOK_SECRET` | user | — | HMAC-SHA256 key for `X-KYC-Signature` callbacks |
| `KYC_TIMEOUT_SECONDS` | user | `10` | Provider request timeout |
| `JWT_PRIVATE_KEY_FILE` / `JWT_PUBLIC_KEY_FILE` | services | — | RS256 key pair mounted from `auth-key-init` |
| `JWT_ACCESS_TOKEN_TTL_SECONDS` | auth | `900` | Access-token lifetime |
| `WALLET_SERVICE_URL` | order | `http://wallet-service:8000` | Wallet base URL |
| `MATCHING_GRPC_TARGET` | order | `matching-engine:50053` | Matching engine |
| `RISK_GRPC_TARGET` | order | `risk-service:50051` | Risk service |
| `PORTFOLIO_GRPC_TARGET` | order | `portfolio-service:50054` | Portfolio service |
| `RECONCILIATION_INTERVAL_SECONDS` | portfolio | `300` | How often the position reconciliation pass runs |
| `RECONCILIATION_ENABLED` | portfolio | `true` | Set to `false` to run position reconciliation only on demand |
| `TICK_RETENTION_DAYS` | market | `7` | Raw tick rows older than this are pruned |
| `RETENTION_INTERVAL_SECONDS` | market | `3600` | How often the market retention pass runs |
| `ORDER_RECONCILIATION_INTERVAL_SECONDS` | order | `60` | How often engine-side order states and their leftover reservations are reconciled |
| `ORDER_RECONCILIATION_ENABLED` | order | `true` | Set to `false` to reconcile order states only on demand |
| `HEARTBEAT_INTERVAL_MS` | ticker | `15000` | Heartbeat cadence for a subscribed but quiet market stream |
| `LLM_API_KEY` | agent | — | Enables the model-backed answer path; unset keeps the deterministic engine |
| `LLM_BASE_URL` | agent | `https://api.openai.com/v1` | Any OpenAI-compatible `/chat/completions` endpoint |
| `LLM_MODEL` | agent | `gpt-4o-mini` | Model name, reported back as `provider` |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_OUTPUT_TOKENS` | agent | `20` / `700` | Model call bounds before falling back to `local-engine` |
| `NEXT_PUBLIC_POSTHOG_KEY` | frontend | — | PostHog project key, inlined at build time; unset keeps session replay off and hides the consent banner |
| `NEXT_PUBLIC_POSTHOG_HOST` | frontend | `https://us.i.posthog.com` | PostHog ingestion host for the same build |
