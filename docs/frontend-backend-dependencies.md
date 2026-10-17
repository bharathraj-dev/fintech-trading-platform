# Frontend Backend Dependencies

The frontend UI remains contract-gated for dependencies whose public contracts are not implemented and validated.

| Dependency | Required contract | Current state |
| --- | --- | --- |
| Authentication | Auth-service login, registration, session, refresh, logout, expiry, and unauthorized response schema | Missing; auth-service source files are empty |
| Market REST | `GET /api/market/instruments`, `/snapshot/{instrument_id}`, and `/candles/{instrument_id}` with `1m`, `5m`, or `1h` OHLCV | Implemented through NGINX/Kong; financial values are decimal strings |
| Market WebSocket | `/ws/market` subscription with instrument UUIDs, depth, and resume sequence; tick/order-book messages | Implemented through NGINX/Ticker using Redis Streams; simulator supports top-of-book depth only |
| Market gRPC | Existing `MarketDataService` list, stream, and order-book RPCs in `proto/market.proto` | Implemented; stream and order-book responses use persisted simulator ticks |
| Dashboard GraphQL | Public endpoint, schema, resolver fields, auth policy, and error format | Missing; dashboard-service source files are empty |
| Orders REST | Public order create/list/cancel routes, request validation, idempotency behavior, and response schema | Missing; order-service source files are empty |
| Portfolio REST | Public portfolio and position response schema | Missing; portfolio-service source files are empty |
| Wallet REST | Public balance response schema and authorization behavior | Missing; wallet-service source files are empty |
| Risk service | Internal `RiskService.CheckOrder` and `GetRiskPolicy` gRPC contract in `proto/risk.proto`; no public REST or frontend route | Implemented internally; policies require controlled PostgreSQL provisioning, and Order/Portfolio/Market callers remain incomplete |

No frontend page should issue requests for a row in this table until the owning service, gateway route, and validation tests exist. The current UI renders explicit contract-pending states instead of inventing URLs, fields, messages, or financial values.