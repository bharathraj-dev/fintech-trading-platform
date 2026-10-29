import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from database.models import AuditEvent, AuthSession, User, UserKycSubmission

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://fintech_app:local_dev_only_password@localhost:5432/fintech",
)

engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

INTERNAL_TOKEN = "local_dev_order_wallet_token_change_me"

KYC_PAYLOAD = {
    "legal_name": "Ada Lovelace",
    "date_of_birth": "1990-12-10",
    "country": "gb",
    "document_type": "passport",
    "document_number": "P1234567",
}


@pytest.fixture()
def db_session():
    # These tests need a migrated PostgreSQL. Skip rather than error when one is
    # not reachable, so `make test` stays green on a machine without a database.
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
    app.state.internal_service_token = INTERNAL_TOKEN
    app.state.require_kyc_for_trading = False
    return TestClient(app)


@pytest.fixture()
def account(client, db_session):
    tm = client.app.state.token_manager
    user_id = uuid4()
    db_session.add(
        User(
            id=user_id,
            username=f"kyc_{user_id.hex[:8]}",
            email=f"kyc_{user_id.hex[:8]}@example.com",
            status="active",
        )
    )
    db_session.flush()
    session_id = uuid4()
    db_session.add(
        AuthSession(
            id=session_id,
            user_id=user_id,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db_session.commit()

    token, _ = tm.issue(user_id=user_id, session_id=session_id)
    return {"Authorization": f"Bearer {token}"}, user_id


def test_profile_update_requires_authentication(client):
    assert client.patch("/api/users/me", json={"display_name": "Ada"}).status_code == 401


def test_profile_update_sets_display_name(client, account, db_session):
    headers, user_id = account
    response = client.patch("/api/users/me", json={"display_name": "  Ada L  "}, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["display_name"] == "Ada L"
    assert db_session.get(User, user_id).display_name == "Ada L"


def test_profile_update_rejects_email_already_in_use(client, account, db_session):
    headers, _ = account
    taken_id = uuid4()
    taken_email = f"taken_{taken_id.hex[:8]}@example.com"
    db_session.add(
        User(
            id=taken_id,
            username=f"taken_{taken_id.hex[:8]}",
            email=taken_email,
            status="active",
        )
    )
    db_session.commit()

    response = client.patch("/api/users/me", json={"email": taken_email.upper()}, headers=headers)

    assert response.status_code == 409


def test_kyc_status_defaults_to_unverified(client, account):
    headers, _ = account
    response = client.get("/api/users/me/kyc", headers=headers)

    assert response.status_code == 200
    assert response.json()["kyc_status"] == "unverified"
    assert response.json()["submission"] is None


def test_kyc_submission_moves_user_to_pending_and_masks_document(client, account, db_session):
    headers, user_id = account
    response = client.post("/api/users/me/kyc", json=KYC_PAYLOAD, headers=headers)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["kyc_status"] == "pending"
    assert body["submission"]["status"] == "pending"
    assert body["submission"]["country"] == "GB"
    assert body["submission"]["document_last4"] == "4567"
    assert "document_number" not in body["submission"]

    stored = db_session.scalar(select(UserKycSubmission).where(UserKycSubmission.user_id == user_id))
    assert stored.document_number == "P1234567"


def test_kyc_submission_twice_is_rejected(client, account):
    headers, _ = account
    assert client.post("/api/users/me/kyc", json=KYC_PAYLOAD, headers=headers).status_code == 201

    duplicate = client.post("/api/users/me/kyc", json=KYC_PAYLOAD, headers=headers)

    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "KYC_ALREADY_PENDING"


def test_kyc_submission_rejects_underage_applicant(client, account):
    headers, _ = account
    underage = dict(KYC_PAYLOAD)
    underage["date_of_birth"] = f"{datetime.now(timezone.utc).year - 10}-01-01"

    response = client.post("/api/users/me/kyc", json=underage, headers=headers)

    assert response.status_code == 422


def test_kyc_review_requires_internal_service_token(client, account):
    headers, user_id = account
    client.post("/api/users/me/kyc", json=KYC_PAYLOAD, headers=headers)

    forbidden = client.post(
        f"/api/users/{user_id}/kyc/review",
        json={"status": "verified"},
    )
    assert forbidden.status_code == 403


def test_kyc_review_verifies_user(client, account, db_session):
    headers, user_id = account
    client.post("/api/users/me/kyc", json=KYC_PAYLOAD, headers=headers)

    response = client.post(
        f"/api/users/{user_id}/kyc/review",
        json={"status": "verified", "reviewer_note": "documents match"},
        headers={"X-Internal-Service-Token": INTERNAL_TOKEN},
    )

    assert response.status_code == 200, response.text
    assert response.json()["kyc_status"] == "verified"
    assert db_session.get(User, user_id).kyc_status == "verified"


def test_rejected_applicant_can_resubmit(client, account, db_session):
    headers, user_id = account
    client.post("/api/users/me/kyc", json=KYC_PAYLOAD, headers=headers)
    client.post(
        f"/api/users/{user_id}/kyc/review",
        json={"status": "rejected", "reviewer_note": "blurry document"},
        headers={"X-Internal-Service-Token": INTERNAL_TOKEN},
    )

    resubmitted = client.post("/api/users/me/kyc", json=KYC_PAYLOAD, headers=headers)

    assert resubmitted.status_code == 201
    assert resubmitted.json()["kyc_status"] == "pending"


def test_review_without_pending_submission_conflicts(client, account):
    _, user_id = account
    response = client.post(
        f"/api/users/{user_id}/kyc/review",
        json={"status": "verified"},
        headers={"X-Internal-Service-Token": INTERNAL_TOKEN},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "KYC_NO_PENDING_SUBMISSION"


def _operator(client, db_session):
    tm = client.app.state.token_manager
    user_id = uuid4()
    db_session.add(
        User(
            id=user_id,
            username=f"ops_{user_id.hex[:8]}",
            email=f"ops_{user_id.hex[:8]}@example.com",
            status="active",
            role="admin",
        )
    )
    db_session.flush()
    session_id = uuid4()
    db_session.add(
        AuthSession(
            id=session_id,
            user_id=user_id,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db_session.commit()

    token, _ = tm.issue(user_id=user_id, session_id=session_id)
    return {"Authorization": f"Bearer {token}"}, user_id


def _audit_row(event_type: str, actor_user_id, offset_seconds: int) -> AuditEvent:
    return AuditEvent(
        id=uuid4(),
        event_type=event_type,
        actor_user_id=actor_user_id,
        resource_type="test",
        resource_id=uuid4().hex,
        result="success",
        metadata_json={"probe": event_type},
        created_at=datetime.now(timezone.utc) + timedelta(seconds=offset_seconds),
    )


def test_audit_log_requires_an_operator(client, account):
    headers, _ = account

    response = client.get("/api/users/admin/audit-events", headers=headers)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ADMIN_REQUIRED"


def test_audit_log_filters_by_event_type_and_actor(client, account, db_session):
    _, trader_id = account
    admin_headers, admin_id = _operator(client, db_session)

    # The development database already holds events from other suites, so every query
    # below is also scoped to an actor this test created.
    db_session.add_all(
        [
            _audit_row("wallet.deposit", trader_id, -90),
            _audit_row("order.submitted", trader_id, -60),
            _audit_row("wallet.withdrawal_approved", admin_id, -30),
        ]
    )
    db_session.commit()

    by_prefix = client.get(
        f"/api/users/admin/audit-events?event_type=wallet.&actor_user_id={admin_id}",
        headers=admin_headers,
    )
    assert by_prefix.status_code == 200, by_prefix.text
    events = by_prefix.json()
    assert [event["event_type"] for event in events] == ["wallet.withdrawal_approved"]
    assert events[0]["metadata"] == {"probe": "wallet.withdrawal_approved"}

    by_actor = client.get(
        f"/api/users/admin/audit-events?actor_user_id={trader_id}", headers=admin_headers
    )
    assert [event["event_type"] for event in by_actor.json()] == [
        "order.submitted",
        "wallet.deposit",
    ]


def test_profile_exposes_the_role_for_navigation(client, account):
    headers, _ = account

    body = client.get("/api/users/me", headers=headers).json()

    assert body["role"] == "trader"

