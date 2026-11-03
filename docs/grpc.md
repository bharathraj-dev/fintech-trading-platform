# Northstar Trading Platform — gRPC Reference

Four services speak gRPC and none of them is published at the edge. They live on the private
Compose networks and are called only by other services, so the REST reference in
[api.md](api.md) is the entire client-facing surface.

| Contract | Service | Port | Called by |
|---|---|---|---|
| [`proto/market.proto`](../proto/market.proto) | `market-service` | `50052` | matching-engine, risk-service, portfolio-service |
| [`proto/matching.proto`](../proto/matching.proto) | `matching-engine` | `50053` | order-service |
| [`proto/risk.proto`](../proto/risk.proto) | `risk-service` | `50051` | order-service |
| [`proto/portfolio.proto`](../proto/portfolio.proto) | `portfolio-service` | `50054` | order-service |

All four share the protobuf package `fintech.trading.v1`.

---

## Calling a service

```bash
make gen-proto   # writes Python stubs into generated/
```

```python
from generated import risk_pb2, risk_pb2_grpc
import grpc

with grpc.insecure_channel("risk-service:50051") as channel:
    stub = risk_pb2_grpc.RiskServiceStub(channel)
    reply = stub.CheckOrder(request, metadata=(("authorization", f"Bearer {token}"),), timeout=3.0)
```

Two things this repo does differently from a plain protobuf setup:

- **Stubs are generated, not committed.** `generated/` is git-ignored and every service image
  runs `protoc` during its build. Run `make gen-proto` before type-checking locally.
- **Server reflection is not enabled.** Without reflection, `grpcurl` cannot discover the schema,
  so use the `.proto` files directly (`grpcurl -proto proto/risk.proto …`).

---

## Authentication

There are two credentials, and which one an RPC needs is part of its contract:

| Credential | Metadata key | Used by |
|---|---|---|
| Internal service token (`ORDER_SERVICE_TOKEN`) | `x-internal-service-token` | matching-engine, portfolio-service |
| User access token (RS256 JWT from auth-service) | `authorization: Bearer <token>` | risk-service, and portfolio-service when the call must be scoped to a user |

`market-service` requires neither: every RPC it serves is read-only market data.

A missing or wrong credential is `PERMISSION_DENIED` (service token) or `UNAUTHENTICATED`
(user token). The distinction is deliberate: a service token that does not match means the caller
is not who it claims to be, while a user token that does not match means the user is not logged
in any more.

---

## MarketDataService — `market-service:50052`

| RPC | Type | Returns |
|---|---|---|
| `ListInstruments` | unary | Active instruments with venue and currency |
| `StreamMarketData` | server streaming | `MarketEvent` frames while the stream stays open |
| `GetOrderBook` | unary | `OrderBookSnapshot` — bid and ask depth |

---

## MatchingService — `matching-engine:50053`

Requires the internal service token on every RPC.

| RPC | Type | Returns |
|---|---|---|
| `SubmitOrder` | unary | Accept/reject plus the fills it caused, in price-time priority |
| `CancelOrder` | unary | Terminal state and any quantity still resting |
| `GetOrder` | unary | Current engine-side state of one order |
| `StreamExecutionEvents` | server streaming | `ExecutionEvent` as fills happen |

`SubmitOrder` is idempotent on the request's idempotency key, applies self-trade prevention
before the fill-or-kill check, and returns zero fills with `SELF_TRADE_PREVENTED` rather than
partially filling against the same account.

---

## RiskService — `risk-service:50051`

Requires the caller's bearer token. The token decides which account may be checked: a request
naming another user's account is `PERMISSION_DENIED`, not `NOT_FOUND`, because the caller is
authenticated and the refusal is about authority.

| RPC | Type | Returns |
|---|---|---|
| `CheckOrder` | unary | Approve/reject decision with reason codes and the policy that produced it |
| `GetRiskPolicy` | unary | The effective policy for one account and instrument |
| `LinkOrderDecision` | unary | Attaches a stored decision to the order that was submitted |

`CheckOrder` reads the wallet balance over HTTP and the latest market price over gRPC, so it can
fail with `UNAVAILABLE` when either dependency is down. That is a refusal to decide, never an
implicit approval.

---

## PortfolioService — `portfolio-service:50054`

Requires the internal service token on every RPC; the user bearer token is optional and, when
present, scopes the call to that account.

| RPC | Type | Returns |
|---|---|---|
| `CheckInventory` | unary | Whether the account holds enough of an asset to sell |
| `GetPortfolio` | unary | Positions with mark price, market value and P&L |
| `ApplyExecution` | unary | Applies one fill exactly once and returns the resulting position |
| `GetRiskSnapshot` | unary | Aggregate exposure and concentration for an account |

`ApplyExecution` is idempotent on the execution id (`portfolio_applied_executions`), which is what
lets the settlement worker retry a fill without doubling a position.

---

## Status codes

| Code | Meaning here |
|---|---|
| `INVALID_ARGUMENT` | Malformed identifiers, non-positive quantity, missing required field |
| `UNAUTHENTICATED` | No/expired/revoked bearer token, or a session the DB says is gone |
| `PERMISSION_DENIED` | Wrong service token, or a valid user naming another user's account |
| `NOT_FOUND` | No such order, account, instrument or policy |
| `FAILED_PRECONDITION` | The order or account is not in a state that permits the request |
| `UNAVAILABLE` | A dependency (wallet, market data) could not be reached; retry is safe |
| `INTERNAL` | An unexpected failure, logged with the correlation id |

---

## Health

Every gRPC server registers the standard health service as well as its own name, so a probe can
ask either:

```bash
grpcurl -plaintext -proto proto/risk.proto risk-service:50051 grpc.health.v1.Health/Check
```

The Compose healthchecks ask for the service name (`fintech.trading.v1.RiskService`,
`...MatchingService`, `...PortfolioService`, `...MarketDataService`) so a server that is listening
but has not finished wiring its dependencies is still reported unhealthy.

---

## Observability

Each gRPC process serves Prometheus metrics from a small HTTP listener on `METRICS_PORT`
(default `9100`) — see [infrastructure/monitoring](../infrastructure/monitoring). The labels are
the RPC name and the status code, never the request payload, so cardinality stays bounded.
