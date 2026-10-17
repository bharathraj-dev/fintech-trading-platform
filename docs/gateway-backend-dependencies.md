# Gateway Backend Dependencies

Phase 2 creates only the gateway infrastructure that can be traced to actual files. No application service has implemented a public endpoint yet, so no Kong upstream or application route is declared.

The gateway currently exposes only the Nginx health endpoint. `/api/`, `/graphql`, and `/ws/` return structured `503 contract_unavailable` responses until their owning services and validated contracts exist.

Application routes must be added only after the owning service has a real listener, a health check, an implementation, and integration tests. gRPC services remain private and must not be exposed through Nginx or Kong.