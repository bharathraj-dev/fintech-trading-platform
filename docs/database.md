# Database Architecture & Domain Models

The platform uses PostgreSQL with SQLAlchemy 2.0 ORM and Alembic migrations.

## Domain Model Entities

### 1. Identity & Access
- `users`: Core user account record (UUID, username, email, status, `role` of `trader` or `admin`).
- `user_credentials`: Argon2id password hash for user authentication.
- `auth_sessions`: Active JWT sessions with expiry tracking and revocation timestamp.

### 2. Market Data
- `instruments`: Tradable instruments (e.g. `BTC-USD`, `ETH-USD`, `AAPL-USD`) with base/quote assets and status.
- `market_states`: Current top-of-book prices (bid, ask, last, spread, volume_24h).
- `market_ticks`: Append-only history of simulated and matched ticks, indexed on `(instrument_id, event_time)`; old rows are removed by retention (below), not rewritten.
- `market_candles`: OHLCV aggregated candles across standard timeframes (`1m`, `5m`, `1h`, `1d`).

Market data is pruned by the market-service runtime on a schedule (`retention_interval_seconds`,
default hourly): raw ticks older than `tick_retention_days` (default 7) are deleted, as are `1m`
candles older than 30 days, `5m` older than 180 days and `1h` older than 730 days. Daily candles
are never pruned — they are the fallback history once the intraday windows expire. The 24h
statistics and every chart filter read inside these windows, so pruning removes storage that no
query reaches.

### 3. Wallets & Balances
- `wallet_accounts`: Sub-accounts partitioned by user and asset code.
- `balances`: Available, locked, and total amounts per wallet account.
- `wallet_funding_transactions`: Deposits, withdrawals, and operator credits with `status` of `pending`/`completed`/`rejected`/`failed`; reviewed withdrawals also carry `reviewed_by`, `reviewed_at`, and `reviewer_note`, and `(status, created_at)` is indexed for the review queue.
- `wallet_reservations`: Pre-trade balance locks with idempotency keys and state tracking.
- `wallet_reservation_consumptions`: Audit log of reservation fills and fee deductions.

### 4. Orders & Matching Engine
- `orders`: High-level user order submissions with client order ID, quantity, limit/stop prices, and states (`accepted`, `partially_filled`, `filled`, `cancelled`, `rejected`).
- `matching_orders`: Low-level matching engine book orders with remaining quantities.
- `matching_sequences`: Monotonically increasing sequence numbers per instrument.
- `matching_execution_events`: Ordered event stream of matching engine outputs.
- `executions`: Immutable fill records (order_id, match_sequence, quantity, price, fee).
- `settlement_records`: Work queue of fills awaiting settlement, one row per `execution_id`, with `pending`/`settled`/`failed` state, attempt count, and next-attempt backoff.

### 5. Double-Entry Accounting
- `ledger_accounts`: Chart of accounts categorized by asset and account type (`customer`, `clearing`, `fee_revenue`, etc.).
- `ledger_entries`: Balanced transaction lines with `debit` and `credit` directions and reference IDs.

### 6. Portfolio & Risk
- `positions`: Net quantities, average entry prices, and mark-to-market valuations per user and instrument.
- `risk_policies`: Account-level risk parameters (maximum leverage, drawdown, position limits).
- `risk_decisions`: Audit log of pre-trade risk evaluations and approval/rejection reasons.

### 7. Reliability & Audit
- `idempotency_keys`: Cryptographic request deduplication records with response caching.
- `audit_events`: System-wide, append-only audit log for compliance and security events. A database trigger rejects `UPDATE` and `DELETE`; wallet, order, and ledger append to it in the same transaction as the change they describe, and it is indexed on `created_at`, `event_type`, and `actor_user_id` so the operator log can be filtered by prefix or actor. `actor_user_id` is a foreign key to `users`, which means an account with audit history cannot be hard-deleted - the identity has to stay resolvable, so account removal would need anonymisation rather than a `DELETE`.
