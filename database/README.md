# Phase 3A Database Foundation

PostgreSQL is the authoritative store for users, credentials metadata, instruments, wallet balances, ledger entries, orders, executions, positions, risk decisions, idempotency records, and audit events.

Schema changes are managed exclusively through Alembic. `Base.metadata.create_all()` is not used for production setup.

Financial values use PostgreSQL `NUMERIC(24,8)` and SQLAlchemy `Decimal` mappings. Ledger entries and audit events are append-only through database triggers. Balance and order updates use transactional database sessions with pool pre-ping and rollback-on-error handling.

## Local validation

Start PostgreSQL privately:

```bash
docker compose up -d postgres
```

Build and run the migration image on the private data network:

```bash
docker build -t fintech-trading-platform-database-migrations database
docker run --rm \
  --network fintech-trading-platform_data_private \
  -e DATABASE_URL=postgresql+psycopg://fintech_app:local_dev_only_password@postgres:5432/fintech \
  fintech-trading-platform-database-migrations
```

Run unit tests locally and integration tests inside a network-attached Python environment with `DATABASE_TEST_URL` set. PostgreSQL is not published to the host.
