# AGENTS.md

Working agreement for anyone — human or agent — changing this repository.

This file exists because several agents work on this codebase in parallel, each in
its own git worktree. Your instincts about what "clean" looks like are less reliable
than the conventions below, which were paid for with real debugging. When this file
and your judgement disagree, follow this file; if it is wrong, fix it in the same
branch and say so.

## 1. What this repository is

A paper-trading platform: deterministic simulated market data flows through risk
validation, a matching engine, wallet and double-entry ledger settlement, and
portfolio updates, and reaches a Next.js dashboard over REST, GraphQL and WebSocket.

No real money and no real exchange. **Never describe a movement of funds here as
real.** The KYC, funding and withdrawal flows are faithful to the real shape of the
problem precisely because the money is simulated.

## 2. Layout

| Path | Contents |
|---|---|
| `database/` | SQLAlchemy models, Alembic migrations, session/health helpers. Shared by every service. |
| `services/common/` | Auth, token manager, audit writer, metrics, logging, settings. Copied into each image. |
| `services/<name>-service/app/` | FastAPI services (REST). `matching-engine`, `risk-service` and `portfolio-service` are gRPC. |
| `simulator/` | Deterministic market data generator and history seeder. |
| `frontend/` | Next.js 15 App Router dashboard. |
| `gateway/` | Kong declarative config and the Nginx edge. |
| `infrastructure/` | Prometheus, Grafana, alert rules. |
| `tests/` | Cross-service unit, integration, e2e and security suites with a shared harness. |
| `docs/` | `api.md`, `architecture.md`, `database.md`, plus dependency maps. |

## 3. Commands

Safe to run at any time:

```bash
make lint                  # ruff, must be clean
make test-unit             # cross-service unit suites
make test-integration
make test-services         # per-service suites
cd frontend && npm test    # vitest
cd frontend && npx tsc --noEmit
```

**Do not run `docker compose`.** The stack is a single shared instance and the human
owns it; two agents restarting containers produce verification results nobody can
reproduce. If your change needs a live service, say so in your report and hand the
probe to the reviewer.

Database-backed suites must run **inside the container**: Postgres is not published
to the host.

```bash
docker compose exec -T wallet-service python -m pytest tests -q   # asked for, not run by agents
```

## 4. Invariants

Breaking any of these makes the change wrong even if the tests pass.

1. **Money and quantities are exact decimals, serialized as strings.** Never a float
   in a Python model, a Pydantic schema, a JSON payload or a React state value.
2. **Prices align to the instrument's tick increment.** An unaligned limit price is
   rejected, not rounded silently.
3. **`orders.time_in_force` is lowercase** (`gtc`, `day`, `fok`, `ioc`). The DB check
   constraint enforces it; `.lower()` at the boundary.
4. **There are two different reservation releases and they are not interchangeable.**
   The *order* release refunds only the remaining amount, so it stays correct after
   partial fills. The *funding* release refunds the whole original hold. Reaching for
   the wrong one either leaks funds or over-refunds.
5. **Audit through `common.audit.record_audit` with the caller's session** so the row
   commits with the change. `audit_events` is append-only — a trigger rejects UPDATE
   and DELETE. Its `actor_user_id` FK means a user with audit history cannot be
   hard-deleted.
6. **The matching engine owns `matching_orders.state`; order-service owns
   `orders.state`.** A terminal engine state reaches the order through the request
   path or the reconciler — never by writing the other service's table by hand.
7. **In an unwind path, release the reservation before committing** the terminal
   state. If the release fails, the record must stay live so the next pass retries.
8. **Self-trade prevention rejects the aggressor and leaves the resting order
   alive.** The resting order is valid liquidity for everyone else, and an engine-side
   cancel has no reply path.
9. **Frontend styling is plain CSS.** Design tokens live in `:root` of
   `frontend/app/globals.css`; components apply global class names. No Tailwind, no
   CSS-in-JS, no CSS modules, no new colour literals in components.
10. **Versions are pinned exactly** — `==` in `requirements.txt`, no carets in
    `package.json`. `npm install <pkg>` without `--save-exact` is a mistake.
11. **One Alembic revision per change**, `down_revision` set to the current head. Use
    your reserved slot from §6; never invent a number without telling the reviewer.
12. **Tests must not depend on rows they did not create.** The dev database is
    shared, so scope every assertion to ids created in the test.

## 5. File ownership

Parallel branches only stay mergeable if shared files have exactly one owner.

| Owner | Paths |
|---|---|
| backend agent | `services/settlement-service`, `services/order-service`, `services/wallet-service`, `services/portfolio-service` |
| frontend agent | `frontend/app/learn`, `frontend/components`, `frontend/lib/learning.ts`, `frontend/tests` |
| assistant/infra agent | `services/agent-service`, `infrastructure`, `gateway`, `docker-compose.yml` |
| **reviewer (human)** | `database/models.py`, `database/alembic/versions/`, `frontend/lib/api.ts`, `frontend/package.json`, `.env.example`, `Makefile` |

If you need a change in a reviewer-owned file, add it to your report as a request
rather than editing it. The exception is a one-line fix required to make your own
branch compile — call it out explicitly in the commit message.

## 6. Worktrees and branches

```bash
git worktree list
# <repo>                              clean-main    (reviewer)
# ../fintech-trading-platform.worktrees/wt-backend     feat/backend
# ../fintech-trading-platform.worktrees/wt-learning    feat/frontend-learning
# ../fintech-trading-platform.worktrees/wt-infra       feat/assistant-infra
```

- Work only in your own worktree. Never `git checkout` a branch that another
  worktree has checked out.
- The frontend worktree needs its own install once: `cd frontend && npm ci`.
- Commit small and often on your own branch. Do not merge your own branch.
- Reserved migration slots: **0015** learning progress, **0016** assistant
  retrieval, **0017** backend. Need another? Ask before taking 0018.

## 7. Definition of done

- New behaviour has a test that fails without the change. A test that passes either
  way is decoration.
- `make lint` clean; the suites covering your area green; `npm test` and
  `npx tsc --noEmit` clean for frontend work.
- The contract docs updated when the contract changed: `docs/api.md` for endpoints
  and error codes, `docs/architecture.md` for mechanisms, `docs/database.md` for
  schema and retention consequences.
- No `TODO`/`FIXME` left behind, no commented-out blocks, no dead imports.
- The commit message says what changed and why, in a form a reviewer can skim.

## 8. Traps already paid for

- **Every service package is literally named `app`.** Importing two of them in one
  process collides; the shared harness in `tests/conftest.py` loads each under a
  distinct module name. Do not add a second import mechanism.
- **gRPC stubs are generated, not committed.** `make gen-proto` writes to
  `generated/`, and tests `importorskip` it. Missing stubs cause skips, not failures
  — check for skips, not just green output.
- **A FastAPI container's CMD must be `uvicorn app.main:app`.** `python -m app.main`
  starts and then exits in ways that look like a health-check flake.
- **Kong caches Docker DNS.** After recreating a service, the edge can keep routing
  to the dead IP. `make rebuild SERVICE=x` bounces both.
- **`next lint` prompts interactively** when no ESLint config exists, which hangs CI.
  It is deliberately not in `test-frontend`.
- **A gRPC status response needs the rejection code passed explicitly.** Recording it
  on the status event does not put it in the response; an empty `rejection_code`
  reaches the client as `""`.
- **Silently dropped ORM writes**: assigning an attribute that is not mapped
  (`session.created_at` instead of `issued_at`) raises nothing and persists nothing.
  Verify the mapped name.
- **Flex-based bar charts need span normalisation** or they overflow and flatten.
- **Redis Streams subscribers need `XREAD` from `$`** (or an explicit id) to see new
  entries; `0` replays history and looks like a duplicate-delivery bug.
- **Only the edge is published to the host** (Nginx on `127.0.0.1:8080`). Postgres and
  Redis are internal — connect through a container.

## 9. Read before you change

- `docs/architecture.md` — the money path, reconciliation, self-trade policy, audit.
- `docs/api.md` — endpoints, error codes, configuration flags.
- `docs/database.md` — schema, constraints, append-only guarantees.
- The module you are editing, in full. This codebase is small enough that reading a
  whole file is cheaper than guessing at its edges.
