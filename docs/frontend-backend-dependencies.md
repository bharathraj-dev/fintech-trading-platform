# Frontend Backend Dependencies

The frontend UI contracts and their corresponding service implementations across the platform:

| Dependency | Required contract | Current state |
| --- | --- | --- |
| Authentication | Auth-service login, registration, session, refresh, logout, expiry, and unauthorized response schema | Implemented in `auth-service` via `/api/auth` (login, register, logout); integrated in UI login |
| Market REST | `GET /api/market/instruments`, `/snapshot/{instrument_id}`, and `/candles/{instrument_id}` with `1m`, `5m`, or `1h` OHLCV | Implemented through NGINX/Kong; financial values are decimal strings |
| Market WebSocket | `/ws/market` subscription with instrument UUIDs, depth, and resume sequence; tick/order-book messages | Implemented through NGINX/Ticker using Redis Streams; connected in UI markets page |
| Market gRPC | Existing `MarketDataService` list, stream, and order-book RPCs in `proto/market.proto` | Implemented; stream and order-book responses use persisted simulator ticks |
| Dashboard GraphQL | Public endpoint, schema, resolver fields, auth policy, and error format | Implemented in `dashboard-service` via `/graphql`; queried by UI dashboard & portfolio |
| Orders REST | Public order create/list/cancel routes, request validation, idempotency behavior, and response schema | Implemented in `order-service` via `/api/orders`; integrated in UI orders page & form |
| Portfolio REST | Public portfolio and position response schema | Implemented through `dashboard-service` GraphQL resolvers and `portfolio-service` gRPC |
| Wallet REST | Public balance response schema and authorization behavior | Implemented through `wallet-service` via `/api/wallet/balances` |
| Funding REST | Deposits, withdrawals, funding history, and the held-withdrawal status | Implemented through `wallet-service` via `/api/wallet/deposits`, `/withdrawals`, `/transactions`; integrated in UI funding page |
| Operator console | Withdrawal review queue plus the unified compliance log, restricted to `role = admin` | Implemented through `wallet-service` `/api/wallet/admin/withdrawals*` and `user-service` `/api/users/admin/audit-events`; UI page `/admin`, navigation link shown only for operators |
| Risk service | Internal `RiskService.CheckOrder` and `GetRiskPolicy` gRPC contract in `proto/risk.proto`; no public REST or frontend route | Implemented internally; integrated with Order and Portfolio services |
