import os
import sys

import pytest
from fastapi.testclient import TestClient


pytestmark = pytest.mark.skipif(not os.getenv("DATABASE_TEST_URL"), reason="DATABASE_TEST_URL is required")


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.environ["DATABASE_TEST_URL"])
    monkeypatch.setenv("AUTH_ALLOW_EPHEMERAL_KEYS", "true")
    monkeypatch.setenv("ENVIRONMENT", "development")
    sys.modules.pop("app.main", None)
    sys.modules.pop("app", None)
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "services/user-service")))
    from app.main import app

    return TestClient(app)


def test_user_endpoint_requires_validated_identity(client):
    response = client.get("/api/users/me")
    assert response.status_code == 401