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
    # There is no mail transport here, so the reset and verification tokens come back
    # in the response. That is the same switch the local compose stack sets.
    monkeypatch.setenv("AUTH_EXPOSE_ACTION_TOKENS", "true")
    from app.main import app

    return TestClient(app)


def _register(client, *, password: str = "StrongPassword9") -> dict:
    suffix = uuid4().hex[:12]
    response = client.post(
        "/api/auth/register",
        json={"username": f"flow_{suffix}", "email": f"flow-{suffix}@example.com", "password": password},
    )
    assert response.status_code == 201
    body = response.json()
    body["email"] = f"flow-{suffix}@example.com"
    return body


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


def test_refresh_needs_no_access_token_and_rotates(client):
    """The whole point of the endpoint is that the access token is already dead.

    It used to require a valid bearer token, which meant it could only be called in
    the exact situation where it was not needed.
    """
    issued = _register(client)
    refreshed = client.post("/api/auth/refresh", json={"refresh_token": issued["refresh_token"]})
    assert refreshed.status_code == 200
    rotated = refreshed.json()
    assert rotated["refresh_token"] != issued["refresh_token"]
    # The access token is allowed to be byte-identical when the refresh lands in the
    # same second as the login - the signature covers iat/exp, which would not have
    # moved yet. What matters is that it is still a working token for the session.
    # The new access token identifies the same session, and works.
    sessions = client.get("/api/auth/sessions", headers={"Authorization": f"Bearer {rotated['access_token']}"})
    assert sessions.status_code == 200
    assert len(sessions.json()) == 1
    # The account screen labels this row instead of offering to sign itself out.
    assert sessions.json()[0]["current"] is True


def test_replaying_a_spent_refresh_token_kills_the_whole_family(client):
    """A rotated token is a one-shot credential; a second use means a second holder."""
    issued = _register(client)
    rotated = client.post("/api/auth/refresh", json={"refresh_token": issued["refresh_token"]}).json()

    replay = client.post("/api/auth/refresh", json={"refresh_token": issued["refresh_token"]})
    assert replay.status_code == 401
    # The token the legitimate client was just handed is gone too: we cannot tell
    # which of the two holders is the thief, so neither keeps the session.
    assert client.post("/api/auth/refresh", json={"refresh_token": rotated["refresh_token"]}).status_code == 401
    assert client.get("/api/auth/sessions", headers={"Authorization": f"Bearer {rotated['access_token']}"}).status_code == 401


def test_unknown_refresh_token_is_rejected(client):
    response = client.post("/api/auth/refresh", json={"refresh_token": "n" * 43})
    assert response.status_code == 401


def test_password_reset_recovers_the_account_and_signs_out_every_device(client):
    issued = _register(client)
    email = issued["email"]
    requested = client.post("/api/auth/password-reset/request", json={"email": email})
    assert requested.status_code == 202
    reset_token = requested.json()["token"]
    assert reset_token

    # An address with no account gets the same answer and no token, so the endpoint
    # cannot be used to find out who has an account here.
    unknown = client.post("/api/auth/password-reset/request", json={"email": f"nobody-{uuid4().hex[:8]}@example.com"})
    assert unknown.status_code == 202
    assert unknown.json() == {"message": requested.json()["message"], "token": None}

    confirmed = client.post(
        "/api/auth/password-reset/confirm",
        json={"token": reset_token, "new_password": "AnotherPassword9"},
    )
    assert confirmed.status_code == 204
    # Single use: the same link cannot be replayed to set a different password.
    replayed = client.post(
        "/api/auth/password-reset/confirm",
        json={"token": reset_token, "new_password": "ThirdPassword9"},
    )
    assert replayed.status_code == 400

    assert client.post("/api/auth/login", json={"email": email, "password": "StrongPassword9"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": "AnotherPassword9"}).status_code == 200
    # Whatever was signed in before the reset is signed out now.
    assert client.get("/api/auth/sessions", headers={"Authorization": f"Bearer {issued['access_token']}"}).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": issued["refresh_token"]}).status_code == 401


def test_password_reset_rejects_a_weak_password(client):
    issued = _register(client)
    reset_token = client.post("/api/auth/password-reset/request", json={"email": issued["email"]}).json()["token"]
    weak = client.post("/api/auth/password-reset/confirm", json={"token": reset_token, "new_password": "alllowercase1"})
    assert weak.status_code == 422


def test_email_verification_and_logout_from_a_refresh_token(client):
    issued = _register(client)
    assert issued["user"]["email_verified_at"] is None
    authorization = {"Authorization": f"Bearer {issued['access_token']}"}

    requested = client.post("/api/auth/email-verification/request", headers=authorization)
    assert requested.status_code == 202
    token = requested.json()["token"]
    assert token
    assert client.post("/api/auth/email-verification/confirm", json={"token": token}).status_code == 204

    verified = client.post("/api/auth/login", json={"email": issued["email"], "password": "StrongPassword9"})
    assert verified.status_code == 200
    assert verified.json()["user"]["email_verified_at"] is not None
    # Nothing left to do, so a second request says so instead of issuing another link.
    again = client.post("/api/auth/email-verification/request", headers={"Authorization": f"Bearer {verified.json()['access_token']}"})
    assert again.status_code == 202
    assert again.json()["token"] is None

    # A browser that lost its access token can still sign out.
    signed_out = client.post("/api/auth/logout", json={"refresh_token": verified.json()["refresh_token"]})
    assert signed_out.status_code == 204
    assert client.post("/api/auth/refresh", json={"refresh_token": verified.json()["refresh_token"]}).status_code == 401


def test_reloading_a_verification_link_is_not_an_error(client):
    """Browsers re-request links; a second click must not show a red failure page."""
    issued = _register(client)
    token = client.post(
        "/api/auth/email-verification/request",
        headers={"Authorization": f"Bearer {issued['access_token']}"},
    ).json()["token"]
    assert client.post("/api/auth/email-verification/confirm", json={"token": token}).status_code == 204
    # The token is spent, but the outcome the trader asked for already happened.
    assert client.post("/api/auth/email-verification/confirm", json={"token": token}).status_code == 204

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {issued['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email_verified_at"] is not None

    # Only a spent verification token gets that tolerance - a token we never issued
    # is still an error, and so is a replayed password reset (see above).
    assert client.post("/api/auth/email-verification/confirm", json={"token": "n" * 43}).status_code == 400


def test_password_change_keeps_the_calling_tab_and_drops_the_rest(client):
    issued = _register(client)
    other = client.post("/api/auth/login", json={"email": issued["email"], "password": "StrongPassword9"}).json()

    changed = client.post(
        "/api/auth/password-change",
        headers={"Authorization": f"Bearer {other['access_token']}"},
        json={"current_password": "StrongPassword9", "new_password": "ChangedPassword9"},
    )
    assert changed.status_code == 200
    # The caller keeps working, with a refresh token that was minted after the change.
    refreshed = client.post("/api/auth/refresh", json={"refresh_token": changed.json()["refresh_token"]})
    assert refreshed.status_code == 200
    # The other session does not.
    assert client.post("/api/auth/refresh", json={"refresh_token": issued["refresh_token"]}).status_code == 401
    assert client.post("/api/auth/login", json={"email": issued["email"], "password": "StrongPassword9"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": issued["email"], "password": "ChangedPassword9"}).status_code == 200


def test_password_change_requires_the_current_password(client):
    issued = _register(client)
    response = client.post(
        "/api/auth/password-change",
        headers={"Authorization": f"Bearer {issued['access_token']}"},
        json={"current_password": "WrongPassword9", "new_password": "ChangedPassword9"},
    )
    assert response.status_code == 401