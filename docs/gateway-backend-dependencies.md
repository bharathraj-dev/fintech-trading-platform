# Gateway Backend Dependencies

The gateway configuration unifies the edge reverse proxy (Nginx) and API management (Kong) layers:

### Gateway Endpoints
- **Nginx Edge, TLS (`:8443`)**:
  - `/health`: Health status endpoint (`200 OK`)
  - `/api/`: Proxied upstream to Kong (`kong:8000`) with rate limiting and structured access logging
  - `/graphql`: Proxied upstream to `dashboard-service:8000` for GraphQL dashboard analytics
  - `/ws/`: Proxied upstream to `ticker-service:8000` with WebSocket upgrade support
  - Security headers on every response, including `Strict-Transport-Security`
- **Nginx Edge, plaintext (`:8080`)**:
  - `/health`: The same probe over HTTP, which is what the Compose healthcheck uses
  - everything else: `308` to `https://$host:8443$request_uri`

Certificate and key are read from `/etc/nginx/certs`, a read-only mount of `gateway/tls/certs/`. They are issued by the `tls-init` service (`gateway/tls/generate-certs.sh`), which nginx waits for and which is a no-op while the leaf is still valid.

### Kong Gateway Upstreams & Routes (`:8000`)
- `/api/auth` -> `auth-service:8000`
- `/api/users` -> `user-service:8000`
- `/api/wallet` -> `wallet-service:8000`
- `/api/market` -> `market-service:8000`
- `/api/orders` -> `order-service:8000`
- `/api/ledger` -> `ledger-service:8000`
- `/graphql` -> `dashboard-service:8000`

### Private gRPC Services
Internal microservices communicate directly over dedicated Docker networks without edge exposure:
- `risk-service` on port `50051`
- `market-service` on port `50052`
- `matching-engine` on port `50053`
- `portfolio-service` on port `50054`
