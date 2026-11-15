# Northstar FinTech Trading Platform

Northstar is an institutional-grade Central Limit Order Book (CLOB) electronic trading exchange and portfolio system built with Python microservices, Next.js, PostgreSQL, Redis, Kong, and Nginx.

---

## Architecture Overview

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
   │                             │
   │                             ▼
   │                    [Settlement Service] ──► [Wallet Service (consume)]
   │                             └─────────────► [Portfolio Service (apply)]
   └──► [Ledger Service]
```

### Key Components

* **API Gateway & Edge Routing**:
  * **Nginx** (`:8443` TLS, `:8080` redirect): Edge reverse proxy with rate limiting, TLS 1.2+, HSTS, and security headers. Certificate issued and rotated locally by the `tls-init` service.
  * **Kong** (`:8000`): Upstream routing, CORS, correlation-ID injection, and request limits.
* **Core Trading Services**:
  * **Order Service** (`services/order-service`): Lifecycle orchestration, pre-trade validations, and order persistence.
  * **Matching Engine** (`services/matching-engine`): In-memory FIFO Central Limit Order Book with execution replay.
  * **Risk Service** (`services/risk-service`): gRPC pre-trade risk checks, leverage, and drawdown enforcement.
  * **Wallet Service** (`services/wallet-service`): Multi-asset accounts with atomic balance reservations to prevent double-spending.
  * **Ledger Service** (`services/ledger-service`): Immutable double-entry bookkeeping ($\sum \text{debits} == \sum \text{credits}$).
  * **Settlement Service** (`services/settlement-service`): Consumes recorded fills — releases the order's locked cash or base asset and applies the execution to the portfolio, so a filled order actually moves money. Idempotent per execution and retried with backoff; `/health` reports queue depth.
* **Market Data & Portfolio**:
  * **Market Service** (`services/market-service`): REST & gRPC market feeds and aggregated OHLCV candles.
  * **Ticker Service** (`services/ticker-service`): Real-time WebSocket order book depth and tick streaming.
  * **Portfolio Service** (`services/portfolio-service`): Mark-to-market valuations and realized/unrealized PnL.
  * **Dashboard Service** (`services/dashboard-service`): GraphQL aggregator serving unified trading desk analytics.
  * **Market Simulator** (`simulator/`): Stochastic geometric random-walk price and tick generator.
  * **History Seeder** (`simulator/history_seed.py`): Multi-year daily bars from Yahoo, then Stooq, then a deterministic synthetic series, plus five sessions of 5-minute bars for the intraday windows. Rolls the newest intraday session into a daily bar and anchors the live simulated quote to the newest archived close.
* **Learning & Assistance**:
  * **Platform Assistant** (`services/agent-service`): Answers questions from the user's own paper account and the archived market data. Uses an OpenAI-compatible model when `LLM_API_KEY` is set, and a deterministic engine over the platform database when it is not, so it never invents a number.
  * **Learn Page** (`frontend/app/learn`): Beginner curriculum with curated external courses and channels.
* **Frontend Portal** (`frontend/`):
  * Next.js 15 App Router trading interface with order submission, interactive price charts, depth tables, and portfolio views.
  * **Markets Page** (`frontend/app/markets`): OHLC candlesticks at 1m, 5m, 1h, and 1D, with a volume strip and a live tick folded into the open candle, above the Level 2 depth table.
  * **History Page** (`frontend/app/history`): Terminal-style price chart — 1D to ALL look-back filters over a price line and volume histogram, a session/valuation/52-week analytics grid, and return, CAGR, and max-drawdown metrics for the selected window.

See `docs/features.md` for the full feature catalog by domain.

---

## Quickstart

### Prerequisites
- Docker & Docker Compose
- Node.js 18+ (for frontend)
- Python 3.11+ (for local development/testing)

### 1. Launch Platform with Docker Compose
```bash
docker compose up -d --build
```

The gateway edge is accessible at `https://localhost:8443`. Plain HTTP on `:8080` only answers `/health` and redirects everything else with a `308`.
- **Web App**: `https://localhost:8443` (served by the `frontend` service through nginx)
- **API Endpoints**: `https://localhost:8443/api/*`
- **GraphQL Dashboard**: `https://localhost:8443/graphql`
- **WebSocket Feeds**: `wss://localhost:8443/ws/market`
- **Edge Health**: `http://localhost:8080/health` (plaintext, for the container probe) and `https://localhost:8443/health`

The certificate is signed by a local development CA. Import it once so the browser stops warning, and
point command-line clients at it with `--cacert`:

```bash
make tls-ca     # prints gateway/tls/certs/ca.crt and the one-line trust command
curl --cacert gateway/tls/certs/ca.crt https://localhost:8443/health
```

`make tls-rotate` reissues the leaf and reloads nginx without touching the CA, so the trust you
imported survives.

Observability stack:
- **Grafana**: `http://localhost:3001` (admin / `GRAFANA_ADMIN_PASSWORD`, defaults to `admin`) — pre-provisioned `Northstar Overview` dashboard
- **Prometheus**: `http://localhost:9090` — scrapes `GET /metrics` on every REST service

Running the console without Docker for local UI work: `cd frontend && npm ci && npm run dev` (then open `http://localhost:3000`; the API and GraphQL URLs default to same-origin, so set `NEXT_PUBLIC_API_URL=https://localhost:8443` if you want that dev server to talk to the Dockerised edge).

### 1b. Load Price History
The History page needs daily bars. Two targets:

```bash
make seed-history        # inside the container: Yahoo -> Stooq -> synthetic, auto fallback
make seed-history-real   # fetch on the host, copy the archive in, replace the bars
```

Use `seed-history-real` when the service containers have no outbound internet (the
usual case on a locked-down network). It fetches on your machine, writes a JSON
archive, copies it into `market-service`, and re-anchors the live simulated quote to
the newest real close so the Markets and History pages agree on today's price.
Both targets are idempotent.

The archive carries two series per instrument: `1d` bars for the 1M–ALL filters and
`5m` bars for 1D and 1W (one daily bar cannot draw a line). If the 5-minute feed is
unreachable the intraday windows fall back to daily bars and say so on the page.

### 2. Run Test Suites
```bash
# Install the combined dev/CI dependency set
pip install -r requirements-dev.txt

# Everything that does not need the running stack
make test

# Individual layers
make test-unit
make test-integration
make test-services     # all 12 per-service suites
make test-security     # authorization, idempotency, double-spend
make test-e2e          # full funding -> order lifecycle
make test-database     # Alembic revisions and schema constraints
make coverage          # in-process suites with a statement-coverage floor

# Cross-service contracts: these address services by Compose DNS name, so they run
# inside the stack's own containers rather than on the host.
make test-integration-stack

# Concurrent load against the edge (needs the stack up; not part of `make verify`)
make load-test CLIENTS=50 SECONDS=30
```

### 3. Continuous Integration

`.github/workflows/ci.yml` runs four jobs:

| Job | What it does |
| --- | --- |
| `python` | Ruff, Alembic migrations, schema suite, coverage suite, per-service suites, e2e |
| `frontend` | Vitest, `tsc --noEmit`, `next lint`, production build |
| `images` | Builds every image in the stack and publishes it to `ghcr.io/<repo>/<service>:<sha>` |
| `stack` | Pulls those published images and runs `make test-integration-stack` against them |

On a pull request `images` still builds (so every Dockerfile is validated) but does not push, and
`stack` builds locally because nothing was published. On a push the stack job runs
`docker compose pull` followed by `up --no-build`, so the contract suites exercise the exact
artifacts the registry holds, including an edge TLS smoke check.

Suite-level tests need a migrated PostgreSQL reachable via `DATABASE_URL`:

```bash
make migrate
export DATABASE_URL=postgresql+psycopg://fintech_app:local_dev_only_password@localhost:5432/fintech
```

To run a single service suite directly, include the repo root, `services/`, and that
service directory on `PYTHONPATH` (each service ships its own top-level `app` package):

```bash
PYTHONPATH=.:services:services/wallet-service pytest services/wallet-service/tests
```

### 3. Generate gRPC Stubs Locally
```bash
make gen-proto   # writes Python stubs into generated/
```

### 4. Build Frontend
```bash
cd frontend
npm install
npm run build
```
