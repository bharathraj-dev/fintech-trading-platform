"""Deleting an account, which both app stores require to exist.

The interesting part is not the erasure, it is everything that has to die with the
account: the password, every live session, every refresh token and every pending
action token. An account marked closed while a refresh token still works is not a
deleted account, it is a hidden one.
"""

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from database.models import (
    AuditEvent,
    AuthActionToken,
    AuthRefreshToken,
    AuthSession,
    User,
    UserCredential,
)

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://fintech_app:local_dev_only_password@localhost:5432/fintech",
)

engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

PASSWORD = "ClosingTime42"


@pytest.fixture()
def db_session():
    try:
        with engine.connect() as probe:
            probe.execute(text("SELECT 1"))
    except Exception as error:  # pragma: no cover - depends on the local environment
        pytest.skip(f"Needs a migrated PostgreSQL at {TEST_DB_URL}: {error}")

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def client(db_session):
    os.environ["AUTH_ALLOW_EPHEMERAL_KEYS"] = "true"
    os.environ["ENVIRONMENT"] = "development"
    os.environ["DATABASE_URL"] = TEST_DB_URL

    from common.crypto import TokenManager
    from common.settings import ServiceSettings

    from app.main import app

    settings = ServiceSettings(
        database_url=TEST_DB_URL,
        auth_allow_ephemeral_keys=True,
        environment="development",
    )
    app.state.session_factory = TestingSessionLocal
    app.state.token_manager = TokenManager(settings)
    app.state.internal_service_token = "local_dev_order_wallet_token_change_me"
    app.state.require_kyc_for_trading = False
    return TestClient(app)


@pytest.fixture()
def account(client, db_session):
    """A signed-in account with a password, a session, a refresh token and a pending
    verification link - everything a live account actually holds."""
    from app.security import hash_password

    token_manager = client.app.state.token_manager
    user_id = uuid4()
    suffix = user_id.hex[:8]
    email = f"closing_{suffix}@example.com"
    db_session.add(
        User(
            id=user_id,
            username=f"closing_{suffix}",
            email=email,
            display_name="Ada Lovelace",
            status="active",
            email_verified_at=datetime.now(timezone.utc),
        )
    )
    db_session.add(UserCredential(user_id=user_id, password_hash=hash_password(PASSWORD)))
    session_id = uuid4()
    db_session.add(
        AuthSession(
            id=session_id,
            user_id=user_id,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db_session.add(
        AuthRefreshToken(
            id=uuid4(),
            user_id=user_id,
            session_id=session_id,
            token_hash=uuid4().hex + uuid4().hex,
            issued_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    db_session.add(
        AuthActionToken(
            id=uuid4(),
            user_id=user_id,
            purpose="email_verification",
            token_hash=uuid4().hex + uuid4().hex,
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    db_session.commit()

    access_token, _ = token_manager.issue(user_id=user_id, session_id=session_id)
    return {"Authorization": f"Bearer {access_token}"}, user_id, email, session_id


def test_deleting_an_account_requires_authentication(client):
    response = client.request("DELETE", "/api/users/me", json={"password": PASSWORD})

    assert response.status_code == 401


def test_deleting_an_account_requires_the_password(client, account):
    headers, user_id, email, _ = account

    response = client.request("DELETE", "/api/users/me", json={"password": "NotThePassword1"}, headers=headers)

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_PASSWORD"
    # A refused deletion changes nothing: the account is still there and still open.
    assert client.get("/api/users/me", headers=headers).status_code == 200
    db_session.expire_all()
    still_open = db_session.get(User, user_id)
    assert still_open is not None
    assert still_open.status == "active"
    assert still_open.email == email


def test_deleting_an_account_erases_the_identity_and_closes_it(client, account, db_session):
    headers, user_id, email, _ = account

    response = client.request("DELETE", "/api/users/me", json={"password": PASSWORD}, headers=headers)

    assert response.status_code == 204, response.text
    db_session.expire_all()
    record = db_session.get(User, user_id)
    assert record is not None, "the row has to survive: audit_events references it"
    assert record.status == "closed"
    assert record.email.endswith("@deleted.invalid")
    assert record.username.startswith("deleted-")
    assert record.display_name is None
    assert record.email_verified_at is None
    # The address is gone from the table entirely, which is what frees it for reuse.
    assert db_session.scalar(select(User).where(User.email == email)) is None


def test_deleting_an_account_removes_the_password_and_every_live_credential(client, account, db_session):
    headers, user_id, _, session_id = account

    assert client.request("DELETE", "/api/users/me", json={"password": PASSWORD}, headers=headers).status_code == 204

    db_session.expire_all()
    assert db_session.get(UserCredential, user_id) is None
    assert db_session.get(AuthSession, session_id).revoked_at is not None
    assert db_session.scalars(select(AuthRefreshToken).where(AuthRefreshToken.user_id == user_id, AuthRefreshToken.revoked_at.is_(None))).all() == []
    assert db_session.scalars(select(AuthActionToken).where(AuthActionToken.user_id == user_id, AuthActionToken.consumed_at.is_(None))).all() == []


def test_the_deleted_account_token_stops_working_immediately(client, account):
    headers, _, _, _ = account

    assert client.request("DELETE", "/api/users/me", json={"password": PASSWORD}, headers=headers).status_code == 204

    # Same header, same token: the session row it names is revoked, so the next request
    # has to fail even though the JWT itself has not expired.
    assert client.get("/api/users/me", headers=headers).status_code == 401


def test_deletion_writes_an_append_only_audit_row(client, account, db_session):
    headers, user_id, _, _ = account

    assert client.request("DELETE", "/api/users/me", json={"password": PASSWORD}, headers=headers).status_code == 204

    db_session.expire_all()
    events = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "account_deletion", AuditEvent.actor_user_id == user_id)
    ).all()
    assert len(events) == 1
    assert events[0].metadata_json == {"balances_retained": True, "ledger_retained": True}
