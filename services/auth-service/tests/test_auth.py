import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text


TEST_DB_URL = os.getenv(
    "DATABASE_TEST_URL",
    os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://fintech_app:local_dev_only_password@localhost:5432/fintech",
    ),
)

engine = create_engine(TEST_DB_URL, pool_pre_ping=True)


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """Skip when no migrated PostgreSQL is reachable.

    This used to gate on DATABASE_TEST_URL being set, which only `make test-database`
    exports, so the suite skipped under `make test` even with a migrated database
    right there. Probing the database matches the other service suites.
    """
    try:
        with engine.connect() as probe:
            probe.execute(text("SELECT 1 FROM users LIMIT 1"))
    except Exception as error:  # pragma: no cover - depends on the local environment
        pytest.skip(f"Needs a migrated PostgreSQL at {TEST_DB_URL}: {error}")


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", TEST_DB_URL)
    monkeypatch.setenv("AUTH_ALLOW_EPHEMERAL_KEYS", "true")
    monkeypatch.setenv("ENVIRONMENT", "development")
    from app.main import app

    return TestClient(app)


def test_registration_login_logout_and_safe_user_response(client):
    suffix = uuid4().hex[:12]
    email = f"auth-{suffix}@example.com"
    registration = client.post("/api/auth/register", json={"username": f"auth_{suffix}", "email": email, "password": "StrongPassword9"})
    assert registration.status_code == 201
    body = registration.json()
    assert body["token_type"] == "bearer"
    assert "password" not in body
    assert "password_hash" not in body
    token = body["access_token"]
    login = client.post("/api/auth/login", json={"email": email, "password": "StrongPassword9"})
    assert login.status_code == 200
    assert client.get("/health").status_code == 200
    logout = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert logout.status_code == 204
    client.delete("/nonexistent")


def test_invalid_password_is_unauthorized(client):
    response = client.post("/api/auth/login", json={"email": "missing@example.com", "password": "WrongPassword9"})
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid credentials"


def test_duplicate_registration_and_wrong_password_are_rejected(client):
    suffix = uuid4().hex[:12]
    payload = {"username": f"dup_{suffix}", "email": f"dup-{suffix}@example.com", "password": "StrongPassword9"}
    assert client.post("/api/auth/register", json=payload).status_code == 201
    duplicate = client.post("/api/auth/register", json=payload)
    assert duplicate.status_code == 409
    wrong_password = client.post("/api/auth/login", json={"email": payload["email"], "password": "WrongPassword9"})
    assert wrong_password.status_code == 401