import os
import sys

import pytest
from fastapi.testclient import TestClient


TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://fintech_app:local_dev_only_password@localhost:5432/fintech",
)


@pytest.fixture()
def client(monkeypatch):
    # Rejection happens in get_authenticated_user before any session is opened, so
    # this test needs no database; it only needs the app to import.
    monkeypatch.setenv("DATABASE_URL", TEST_DB_URL)
    monkeypatch.setenv("AUTH_ALLOW_EPHEMERAL_KEYS", "true")
    monkeypatch.setenv("ENVIRONMENT", "development")
    sys.modules.pop("app.main", None)
    sys.modules.pop("app", None)
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "services/user-service")))
    from app.main import app

    # Build a real token rather than asserting that an arbitrary bearer value is
    # rejected before the app has initialized its database engine.
    from common.crypto import TokenManager
    from common.settings import ServiceSettings

    settings = ServiceSettings(
        database_url=TEST_DB_URL,
        auth_allow_ephemeral_keys=True,
        environment="development",
    )
    app.state.token_manager = TokenManager(settings)
    app.state.session_factory = lambda: pytest.fail("This test must not open a database session")

    return TestClient(app)


def test_user_endpoint_requires_validated_identity(client):
    response = client.get("/api/users/me", headers={"Authorization": "Bearer not-a-token"})
    assert response.status_code == 401