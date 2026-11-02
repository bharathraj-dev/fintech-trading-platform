"""Shared fixtures for tests that need several running services.

The platform is normally run as containers, but every service is a FastAPI app
that talks to PostgreSQL through a session factory. That lets us load several
services into one process, point them at the same migrated database, and drive a
real lifecycle through HTTP without Docker.

Each service ships a top-level ``app`` package, so importing a second service
requires evicting the previous one from ``sys.modules``; already-created FastAPI
objects stay valid because they hold direct references to their routes.

Fixtures here are opt-in: only tests that request ``services`` are affected, so
the pure-unit and maths-only integration suites keep running without a database.
"""

import importlib
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "services"

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://fintech_app:local_dev_only_password@localhost:5432/fintech",
)

# Must be set before any service module is imported.
os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["AUTH_ALLOW_EPHEMERAL_KEYS"] = "true"
os.environ["ENVIRONMENT"] = "development"

INTERNAL_TOKEN = "local_dev_order_wallet_token_change_me"

engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
SessionFactory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

#: Services loaded for HTTP-level suites. Order matters only for readability.
SERVICE_MODULES = (
    "auth-service",
    "user-service",
    "wallet-service",
    "ledger-service",
    "dashboard-service",
    "order-service",
)


def load_service_main(service: str):
    """Import ``<service>/app/main.py`` as ``app.main`` and return the module."""
    service_dir = SERVICES / service
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        sys.modules.pop(name, None)
    sys.path.insert(0, str(service_dir))
    try:
        return importlib.import_module("app.main")
    finally:
        sys.path.remove(str(service_dir))


@pytest.fixture(scope="session")
def migrated_database():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1 FROM wallet_funding_transactions LIMIT 1"))
            connection.execute(text("SELECT kyc_status FROM users LIMIT 1"))
    except Exception as error:  # pragma: no cover - environment dependent
        pytest.skip(f"Suite needs a migrated PostgreSQL at {TEST_DB_URL}: {error}")


@pytest.fixture(scope="session")
def token_manager():
    from common.crypto import TokenManager
    from common.settings import ServiceSettings

    settings = ServiceSettings(
        database_url=TEST_DB_URL,
        auth_allow_ephemeral_keys=True,
        environment="development",
    )
    return TokenManager(settings)


@pytest.fixture(scope="session")
def apps(migrated_database, token_manager):
    """Load the HTTP-facing services and return their FastAPI apps.

    One signing key and one database are shared across every app, mirroring the
    deployed topology where all services trust the auth-service public key.
    """
    loaded = {name: load_service_main(name) for name in SERVICE_MODULES}

    for module in loaded.values():
        module.app.state.session_factory = SessionFactory
        module.app.state.token_manager = token_manager
        module.app.state.order_service_token = INTERNAL_TOKEN
        module.app.state.internal_service_token = INTERNAL_TOKEN
        module.app.state.require_kyc_for_trading = False

    # The dashboard resolves its session factory and token manager from module globals.
    dashboard = loaded["dashboard-service"]
    # setattr keeps the module-attribute assignment legal: the dashboard resolves these
    # two names as globals, and pyright cannot see attributes added to a ModuleType.
    setattr(dashboard, "SessionLocal", SessionFactory)
    setattr(dashboard, "token_manager", token_manager)

    return {name: module.app for name, module in loaded.items()}


@pytest.fixture(scope="session")
def services(apps):
    """HTTP clients for each loaded service, keyed by service directory name."""
    return {name: TestClient(app) for name, app in apps.items()}


@pytest.fixture(scope="session")
def service_apps(services):
    """Short aliases for the apps, for tests that patch ``app.state``."""
    return {
        "auth": services["auth-service"].app,
        "user": services["user-service"].app,
        "wallet": services["wallet-service"].app,
        "ledger": services["ledger-service"].app,
        "dashboard": services["dashboard-service"].app,
        "order": services["order-service"].app,
    }


@pytest.fixture()
def db_session():
    session = SessionFactory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


class OrderIntegrationClient:
    """Stands in for order-service's gRPC/HTTP client facade.

    Wallet calls are forwarded to the real wallet service so fund locking is
    genuinely exercised; matching-engine and portfolio calls are recorded only.
    """

    def __init__(self, wallet_client, user_headers):
        self.wallet_client = wallet_client
        self.user_headers = user_headers
        self.submitted_orders = []
        self.cancelled_orders = []

    def _headers(self):
        return {**self.user_headers, "X-Internal-Service-Token": INTERNAL_TOKEN}

    def reserve_wallet_funds(
        self,
        order_id,
        user_id,
        side,
        base_asset,
        quote_asset,
        quantity,
        reservation_price,
        idempotency_key,
        correlation_id,
    ):
        payload = {
            "order_id": str(order_id),
            "account_id": str(user_id),
            "side": side,
            "base_asset": base_asset,
            "quote_asset": quote_asset,
            "quantity": str(quantity),
            "reservation_price": str(reservation_price) if reservation_price is not None else None,
            "idempotency_key": idempotency_key,
            "correlation_id": correlation_id,
        }
        response = self.wallet_client.post(
            "/api/wallet/order-reservations", json=payload, headers=self._headers()
        )
        assert response.status_code == 200, response.text
        return response.json()

    def submit_matching_order(self, **kwargs):
        self.submitted_orders.append(kwargs)
        return {"state": "accepted"}

    def cancel_matching_order(self, **kwargs):
        self.cancelled_orders.append(kwargs)
        return {"state": "cancelled"}

    def release_wallet_reservation(self, reservation_id, user_id, idempotency_key, correlation_id):
        response = self.wallet_client.post(
            f"/api/wallet/order-reservations/{reservation_id}/release",
            json={"idempotency_key": idempotency_key, "correlation_id": correlation_id},
            headers=self._headers(),
        )
        assert response.status_code == 200, response.text
        return response.json()


@pytest.fixture()
def order_client_factory(services, service_apps):
    """Install an :class:`OrderIntegrationClient` on the order service."""

    def install(headers):
        integration = OrderIntegrationClient(services["wallet-service"], headers)
        service_apps["order"].state.integration_client = integration
        return integration

    return install


@pytest.fixture()
def instrument_factory(db_session):
    """Create tradable instruments with unique symbols for order tests."""
    from decimal import Decimal
    from uuid import uuid4

    from database.models import Instrument

    def create(
        base_asset: str = "BTC",
        quote_asset: str = "USD",
        allow_short: bool = False,
        status: str = "active",
    ):
        instrument_id = uuid4()
        db_session.add(
            Instrument(
                id=instrument_id,
                symbol=f"T{uuid4().hex[:6].upper()}-{quote_asset}",
                base_asset=base_asset,
                quote_asset=quote_asset,
                venue="test",
                price_increment=Decimal("0.01"),
                quantity_increment=Decimal("0.00000001"),
                minimum_order_quantity=Decimal("0.0001"),
                maximum_order_quantity=Decimal("1000"),
                status=status,
                allow_short=allow_short,
            )
        )
        db_session.commit()
        return instrument_id

    return create
