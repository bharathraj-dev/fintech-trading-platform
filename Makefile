.PHONY: help up down restart rebuild logs ps migrate gen-proto seed-history lint test test-unit test-integration \
        test-e2e test-security test-services test-database test-integration-stack test-frontend build-frontend coverage \
        load-test admin backup restore clean verify tls-rotate tls-ca

PYTHON ?= python3
PYTEST ?= $(PYTHON) -m pytest
# Individual suites need their own service directory on PYTHONPATH because every
# service ships its own top-level `app` package. `generated` holds the gRPC stubs
# from `make gen-proto`; the path is ignored when the directory does not exist.
SERVICE_PATH = .:services:generated

help:
	@echo "Northstar FinTech Trading Platform"
	@echo ""
	@echo "  make up                - Build and start all services via Docker Compose"
	@echo "  make down              - Stop and remove all containers"
	@echo "  make restart           - Restart containers"
	@echo "  make rebuild SERVICE=x - Rebuild one service and bounce the edge"
	@echo "  make logs              - Tail container logs"
	@echo "  make ps                - Show status of services"
	@echo "  make migrate           - Apply Alembic migrations to DATABASE_URL"
	@echo "  make admin EMAIL=x     - Grant the platform-operator role to an existing user"
	@echo "  make backup            - Create a timestamped PostgreSQL backup archive"
	@echo "  make restore FILE=x    - Restore a backup archive after confirmation"
	@echo "  make gen-proto         - Generate Python gRPC stubs into generated/"
	@echo "  make seed-history      - Load 15 years of daily bars for each instrument"
	@echo "  make seed-history-real - Fetch real bars on the host, import them into the DB"
	@echo "  make tls-rotate        - Reissue the edge's development certificate and reload nginx"
	@echo "  make tls-ca            - Show the development CA and how to trust it"
	@echo ""
	@echo "  make test              - Run every suite that does not need the running stack"
	@echo "  make test-unit         - Unit tests only"
	@echo "  make test-integration  - Integration tests only"
	@echo "  make test-services    - Per-service suites (wallet, risk, matching, ...)"
	@echo "  make test-database     - Migration and schema tests against DATABASE_URL"
	@echo "  make test-e2e          - End-to-end flows (skips when the stack is unavailable)"
	@echo "  make test-integration-stack - gRPC/REST/WebSocket contracts inside the running stack"
	@echo "  make test-security     - Authorization, idempotency, and double-spend checks"
	@echo "  make coverage          - Statement coverage for the in-process suites + XML report"
	@echo "  make load-test         - Concurrent load against the running edge (CLIENTS=, SECONDS=)"
	@echo "  make lint              - Ruff static analysis"
	@echo "  make verify            - Lint, backend suites and frontend tests before merging"
	@echo "  make build-frontend    - Build the Next.js production bundle"
	@echo "  make clean             - Remove caches and generated stubs"

up:
	docker compose up -d --build

down:
	docker compose down

restart:
	docker compose restart

# Rebuild one service, then bounce the edge. Kong resolves service hostnames once and
# caches the Docker DNS record, so a recreated container can keep receiving traffic on
# its old IP until the edge is restarted. This target does both steps.
rebuild:
ifndef SERVICE
	$(error usage: make rebuild SERVICE=wallet-service)
endif
	docker compose up -d --build $(SERVICE)
	docker compose restart kong
	# `restart kong nginx` runs both at once, and nginx resolves upstream names on
	# start, so it could come up before kong's DNS record existed and exit. Wait for
	# kong to answer first, then bounce the edge.
	docker compose up -d --wait --no-deps kong
	docker compose restart nginx

logs:
	docker compose logs -f

ps:
	docker compose ps

# Rotates the edge certificate. The tls-init service is a no-op while the leaf is still
# valid, so rotation has to be asked for; nginx keeps serving the old certificate until
# it is reloaded, which is why this does both steps.
tls-rotate:
	docker compose run --rm -e FORCE_ROTATE=1 tls-init
	docker compose exec -T nginx nginx -s reload

# The CA is issued once and reused by every leaf, so a browser only has to trust it once.
# It lives on the host because the tls-init service writes into a bind mount.
tls-ca:
	@test -s gateway/tls/certs/ca.crt || (echo "no CA yet; run 'make up' first" && exit 1)
	@echo "Import gateway/tls/certs/ca.crt into the OS trust store to stop the browser warning:"
	@echo "  macOS: sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain gateway/tls/certs/ca.crt"

migrate:
	cd database && PYTHONPATH=.. $(PYTHON) -m alembic -c alembic.ini upgrade head

# Operators are a database fact, not a deployment flag: the role is read from the user
# row on every request, so this takes effect without a redeploy or a new token.
admin:
ifndef EMAIL
	$(error usage: make admin EMAIL=someone@example.com)
endif
	docker compose exec -T postgres psql -U $${POSTGRES_USER:-fintech_app} -d $${POSTGRES_DB:-fintech} \
		-c "UPDATE users SET role = 'admin' WHERE lower(email) = lower('$(EMAIL)');"

backup:
	./scripts/backup_database.sh

restore:
ifndef FILE
	$(error usage: make restore FILE=backups/northstar-YYYYMMDDTHHMMSSZ.dump)
endif
	./scripts/restore_database.sh "$(FILE)"

# --pyi_out emits stubs for the message classes protoc builds dynamically at import
# time; without them every `matching_pb2.X(...)` is an error for a type checker.
# grpcio-tools already ships the flag, so this adds no dependency.
gen-proto:
	@mkdir -p generated
	$(PYTHON) -m grpc_tools.protoc -I proto \
		--python_out=generated \
		--pyi_out=generated \
		--grpc_python_out=generated \
		proto/market.proto proto/matching.proto proto/risk.proto proto/portfolio.proto
	@touch generated/__init__.py
	@echo "gRPC stubs generated in generated/ (add to PYTHONPATH to use them locally)"

# Seeds daily bars for the 15-year history charts. Tries Yahoo, then Stooq, then a
# deterministic synthetic series, so it works offline. Idempotent: re-running only
# adds bars that are not already stored. Runs inside market-service so it always
# talks to the same database the application uses.
seed-history:
	docker compose exec -T market-service python -m simulator.history_seed

# Real history, for when the service containers have no outbound internet (the usual
# case on a locked-down network). The fetch happens here on the host, the archive is
# copied into the container, and the import replaces the synthetic daily bars. The
# database itself is never exposed to the host.
seed-history-real:
	$(PYTHON) -m simulator.history_seed --export /tmp/northstar-history.json
	docker compose cp /tmp/northstar-history.json market-service:/tmp/history.json
	docker compose exec -T market-service python -m simulator.history_seed --from-file /tmp/history.json --replace

test: test-unit test-integration test-services

test-unit:
	PYTHONPATH=$(SERVICE_PATH) $(PYTEST) tests/unit

test-integration:
	PYTHONPATH=$(SERVICE_PATH) $(PYTEST) tests/integration

test-e2e:
	PYTHONPATH=$(SERVICE_PATH) $(PYTEST) tests/e2e

# The cross-service contract suites: REST, gRPC and WebSocket against the running
# stack. Each one runs inside its own service container, which already carries the
# tests, pytest and the generated stubs. It has to: no service port is published to
# the host, so these tests address the other services by Compose DNS name.
test-integration-stack:
	docker compose exec -T -e RUN_MARKET_INTEGRATION=1 market-service \
		python -m pytest /app/tests/test_market_integration.py -q
	docker compose exec -T -e RUN_MATCHING_INTEGRATION=1 matching-engine \
		python -m pytest /app/tests/test_matching_integration.py -q
	docker compose exec -T -e RUN_RISK_GRPC_INTEGRATION=1 risk-service \
		python -m pytest /app/tests/test_grpc_integration.py -q
	docker compose exec -T -e RUN_PORTFOLIO_INTEGRATION=1 portfolio-service \
		python -m pytest /app/tests/test_portfolio_integration.py -q
	docker compose exec -T -e RUN_TICKER_INTEGRATION=1 ticker-service \
		python -m pytest /app/tests/test_ticker_integration.py -q

test-security:
	PYTHONPATH=$(SERVICE_PATH) $(PYTEST) tests/security

# Statement coverage for the suites that share one process. The per-service suites each
# run in their own process with their own top-level `app` package, so merging them into
# one figure would sum import-time artefacts rather than measure anything twice. The floor
# is the measured baseline of this suite: a ratchet against regression, not a target.
coverage:
	PYTHONPATH=$(SERVICE_PATH) $(PYTEST) tests/unit tests/integration tests/security \
		--cov=services --cov=database --cov=simulator \
		--cov-report=term-missing \
		--cov-report=xml:coverage.xml \
		--cov-fail-under=50

# Concurrent load against the running edge. Deliberately not part of `verify`: it needs
# the stack, a logged-in user, and a quiet machine before the numbers mean anything.
load-test:
	$(PYTHON) scripts/load_test.py --clients $(or $(CLIENTS),20) --seconds $(or $(SECONDS),30) \
		$(if $(TOKEN),--token $(TOKEN),)

test-services:
	PYTHONPATH=$(SERVICE_PATH):simulator $(PYTEST) simulator/tests
	PYTHONPATH=$(SERVICE_PATH):services/auth-service $(PYTEST) services/auth-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/user-service $(PYTEST) services/user-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/wallet-service $(PYTEST) services/wallet-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/ledger-service $(PYTEST) services/ledger-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/order-service $(PYTEST) services/order-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/market-service $(PYTEST) services/market-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/ticker-service $(PYTEST) services/ticker-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/matching-engine $(PYTEST) services/matching-engine/tests
	PYTHONPATH=$(SERVICE_PATH):services/risk-service $(PYTEST) services/risk-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/portfolio-service $(PYTEST) services/portfolio-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/dashboard-service $(PYTEST) services/dashboard-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/agent-service $(PYTEST) services/agent-service/tests
	PYTHONPATH=$(SERVICE_PATH):services/settlement-service $(PYTEST) services/settlement-service/tests
	PYTHONPATH=$(SERVICE_PATH) $(PYTEST) database/tests

# DATABASE_TEST_URL is scoped to this suite: the per-service suites resolve their
# own URL and would otherwise try to reach a database that is not running.
test-database:
	DATABASE_TEST_URL=$(DATABASE_URL) PYTHONPATH=$(SERVICE_PATH) $(PYTEST) database/tests

lint:
	ruff check services database simulator tests scripts conftest.py

build-frontend:
	cd frontend && npm ci && npm run build

# The ESLint config is frontend/.eslintrc.json, which `next lint` reads as a legacy
# config. eslint-config-next is pinned to 15.x to match next: the 16.x package exports
# a flat config array, and feeding that to `next lint` fails with "Converting circular
# structure to JSON" instead of reporting a lint result.
test-frontend:
	cd frontend && npm run test --if-present && npm run typecheck --if-present && npm run lint --if-present

# The single gate a branch must pass before it is merged. Each target stays callable
# on its own so a developer can run only the part they touched. `test-database` is in
# here because the migration and schema assertions are the only cover the Alembic
# revisions get, and no other target runs them.
verify: lint test test-database test-frontend

clean:
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +
	find . -type d -name ".pytest_cache" -prune -exec rm -rf {} +
	rm -rf generated
