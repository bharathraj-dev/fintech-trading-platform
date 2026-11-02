"""Withdrawal review: a request is held, then an operator settles or releases it.

The point of these tests is the seam between the two: no money leaves the platform
when the request is made, and the balance, the ledger and the audit entry agree at
every step.
"""

import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from database.models import (
    AuditEvent,
    AuthSession,
    LedgerAccount,
    LedgerEntry,
    User,
    WalletFundingTransaction,
)

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://fintech_app:local_dev_only_password@localhost:5432/fintech",
)

engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

INTERNAL_TOKEN = "local_dev_order_wallet_token_change_me"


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
    app.state.internal_service_token = INTERNAL_TOKEN
    app.state.require_kyc_for_trading = False
    # Zero means "review everything", which is the deployment default.
    app.state.withdrawal_approval_threshold = Decimal("0")
    return TestClient(app)


def _make_user(client, db_session, role: str = "trader") -> tuple[dict, User]:
    tm = client.app.state.token_manager
    user = User(
        id=uuid4(),
        username=f"wd_{uuid4().hex[:10]}",
        email=f"wd_{uuid4().hex[:10]}@example.com",
        status="active",
        role=role,
    )
    db_session.add(user)
    db_session.flush()

    session_id = uuid4()
    db_session.add(
        AuthSession(
            id=session_id,
            user_id=user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db_session.commit()

    token, _ = tm.issue(user_id=user.id, session_id=session_id)
    return {"Authorization": f"Bearer {token}"}, user


@pytest.fixture()
def trader(client, db_session):
    return _make_user(client, db_session, role="trader")


@pytest.fixture()
def operator(client, db_session):
    return _make_user(client, db_session, role="admin")


def _deposit(client, headers, amount="500.00"):
    response = client.post(
        "/api/wallet/deposits",
        json={"asset": "USD", "amount": amount, "idempotency_key": f"dep_{uuid4().hex}"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _withdraw(client, headers, amount="120.00", key=None):
    return client.post(
        "/api/wallet/withdrawals",
        json={
            "asset": "USD",
            "amount": amount,
            "idempotency_key": key or f"wd_{uuid4().hex}",
            "reference": "bank_transfer",
        },
        headers=headers,
    )


def _entries(db_session, transaction_id: str) -> list[tuple[LedgerEntry, str]]:
    return list(
        db_session.execute(
            select(LedgerEntry, LedgerAccount.account_code)
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.ledger_account_id)
            .where(LedgerEntry.transaction_id == transaction_id)
        ).all()
    )


def _audit(db_session, event_type: str, resource_id: str) -> AuditEvent | None:
    return db_session.scalar(
        select(AuditEvent)
        .where(AuditEvent.event_type == event_type, AuditEvent.resource_id == resource_id)
        .order_by(AuditEvent.created_at.desc())
    )


def test_withdrawal_at_threshold_is_held_and_never_paid(client, trader, db_session):
    headers, user = trader
    _deposit(client, headers, "500.00")

    response = _withdraw(client, headers, "120.00")
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["status"] == "pending"
    assert Decimal(body["balance"]["available"]) == Decimal("380.00000000")
    assert Decimal(body["balance"]["locked"]) == Decimal("120.00000000")

    funding = db_session.get(WalletFundingTransaction, body["transaction_id"])
    assert funding.status == "pending"
    assert funding.reviewed_by is None

    # A hold moves value between the user's own legs; the external account is untouched.
    entries = _entries(db_session, str(funding.ledger_transaction_id))
    assert {code for _, code in entries} == {
        f"user:{user.id}:USD:available",
        f"user:{user.id}:USD:locked",
    }
    debits = sum((e.amount for e, _ in entries if e.direction == "debit"), Decimal("0"))
    credits = sum((e.amount for e, _ in entries if e.direction == "credit"), Decimal("0"))
    assert debits == credits == Decimal("120.00000000")

    event = _audit(db_session, "wallet.withdrawal_held", body["transaction_id"])
    assert event is not None
    assert event.actor_user_id == user.id
    assert event.metadata_json is not None
    assert Decimal(event.metadata_json["amount"]) == Decimal("120")


def test_operator_approval_pays_the_withdrawal(client, trader, operator, db_session):
    headers, user = trader
    admin_headers, admin = operator
    _deposit(client, headers, "500.00")
    pending = _withdraw(client, headers, "120.00").json()

    approved = client.post(
        f"/api/wallet/admin/withdrawals/{pending['transaction_id']}/approve",
        json={"note": "verified with the bank"},
        headers=admin_headers,
    )
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "completed"
    assert Decimal(body["balance"]["available"]) == Decimal("380.00000000")
    assert Decimal(body["balance"]["locked"]) == Decimal("0")

    funding = db_session.get(WalletFundingTransaction, pending["transaction_id"])
    assert funding.status == "completed"
    assert funding.reviewed_by == admin.id
    assert funding.reviewed_at is not None
    assert funding.reviewer_note == "verified with the bank"

    # The payout now leaves the platform: the external account is debited and the
    # held leg is consumed.
    entries = _entries(db_session, str(funding.ledger_transaction_id))
    assert ("debit", "system:external:USD") in [(e.direction, code) for e, code in entries]

    event = _audit(db_session, "wallet.withdrawal_approved", pending["transaction_id"])
    assert event is not None
    assert event.actor_user_id == admin.id
    assert event.result == "success"
    assert event.metadata_json is not None
    assert event.metadata_json["subject_user_id"] == str(user.id)

    queue = client.get("/api/wallet/admin/withdrawals", headers=admin_headers).json()
    assert pending["transaction_id"] not in [item["transaction_id"] for item in queue["withdrawals"]]


def test_operator_rejection_releases_the_funds(client, trader, operator, db_session):
    headers, user = trader
    admin_headers, admin = operator
    _deposit(client, headers, "500.00")
    pending = _withdraw(client, headers, "120.00").json()

    rejected = client.post(
        f"/api/wallet/admin/withdrawals/{pending['transaction_id']}/reject",
        json={"note": "destination bank account does not match"},
        headers=admin_headers,
    )
    assert rejected.status_code == 200, rejected.text
    body = rejected.json()
    assert body["status"] == "rejected"
    assert Decimal(body["balance"]["available"]) == Decimal("500.00000000")
    assert Decimal(body["balance"]["locked"]) == Decimal("0")

    funding = db_session.get(WalletFundingTransaction, pending["transaction_id"])
    assert funding.status == "rejected"
    assert funding.reviewer_note == "destination bank account does not match"

    # The release is the hold reversed: value returns to the user's available leg.
    entries = _entries(db_session, str(funding.ledger_transaction_id))
    assert {code for _, code in entries} == {
        f"user:{user.id}:USD:available",
        f"user:{user.id}:USD:locked",
    }

    event = _audit(db_session, "wallet.withdrawal_rejected", pending["transaction_id"])
    assert event is not None
    assert event.actor_user_id == admin.id
    assert event.result == "denied"


def test_review_requires_an_operator_role(client, trader, db_session):
    headers, user = trader
    _deposit(client, headers, "500.00")
    pending = _withdraw(client, headers, "120.00").json()

    queue = client.get("/api/wallet/admin/withdrawals", headers=headers)
    assert queue.status_code == 403
    assert queue.json()["detail"]["code"] == "ADMIN_REQUIRED"

    approve = client.post(
        f"/api/wallet/admin/withdrawals/{pending['transaction_id']}/approve",
        json={},
        headers=headers,
    )
    assert approve.status_code == 403

    # The role is read from the row, so promotion takes effect without a new token.
    user.role = "admin"
    db_session.commit()
    assert client.get("/api/wallet/admin/withdrawals", headers=headers).status_code == 200


def test_a_withdrawal_cannot_be_reviewed_twice(client, trader, operator):
    headers, _ = trader
    admin_headers, _ = operator
    _deposit(client, headers, "500.00")
    pending = _withdraw(client, headers, "120.00").json()

    first = client.post(
        f"/api/wallet/admin/withdrawals/{pending['transaction_id']}/approve",
        json={},
        headers=admin_headers,
    )
    assert first.status_code == 200

    second = client.post(
        f"/api/wallet/admin/withdrawals/{pending['transaction_id']}/reject",
        json={},
        headers=admin_headers,
    )
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "WITHDRAWAL_NOT_PENDING"


def test_queue_shows_pending_withdrawals_with_the_requesting_user(client, trader, operator):
    headers, user = trader
    admin_headers, _ = operator
    _deposit(client, headers, "500.00")
    pending = _withdraw(client, headers, "75.00").json()

    response = client.get("/api/wallet/admin/withdrawals", headers=admin_headers)
    assert response.status_code == 200
    item = next(
        entry for entry in response.json()["withdrawals"] if entry["transaction_id"] == pending["transaction_id"]
    )
    assert item["username"] == user.username
    assert item["email"] == user.email
    assert Decimal(item["amount"]) == Decimal("75.00000000")
    assert item["status"] == "pending"


def test_replay_after_approval_reports_the_decision(client, trader, operator):
    headers, _ = trader
    admin_headers, _ = operator
    _deposit(client, headers, "500.00")
    key = f"wd_{uuid4().hex}"
    first = _withdraw(client, headers, "120.00", key=key)
    assert first.json()["status"] == "pending"

    assert (
        client.post(
            f"/api/wallet/admin/withdrawals/{first.json()['transaction_id']}/approve",
            json={},
            headers=admin_headers,
        ).status_code
        == 200
    )

    replay = _withdraw(client, headers, "120.00", key=key)
    assert replay.status_code == 201
    body = replay.json()
    assert body["replayed"] is True
    assert body["status"] == "completed"
    assert Decimal(body["balance"]["locked"]) == Decimal("0")


def test_withdrawal_below_threshold_settles_immediately(client, trader, db_session):
    headers, _ = trader
    _deposit(client, headers, "500.00")
    client.app.state.withdrawal_approval_threshold = Decimal("100")
    try:
        response = _withdraw(client, headers, "60.00")
    finally:
        client.app.state.withdrawal_approval_threshold = Decimal("0")

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert Decimal(body["balance"]["available"]) == Decimal("440.00000000")
    assert Decimal(body["balance"]["locked"]) == Decimal("0")
    assert _audit(db_session, "wallet.withdrawal", body["transaction_id"]) is not None


def test_deposit_and_admin_credit_are_audited(client, trader, db_session):
    headers, user = trader
    body = _deposit(client, headers, "250.00")

    event = _audit(db_session, "wallet.deposit", body["transaction_id"])
    assert event is not None
    assert event.actor_user_id == user.id
    assert event.result == "success"
    assert event.metadata_json is not None
    assert event.metadata_json["asset"] == "USD"

    credited = client.post(
        "/api/wallet/admin/credits",
        json={
            "user_id": str(user.id),
            "asset": "USD",
            "amount": "10.00",
            "idempotency_key": f"adm_{uuid4().hex}",
        },
        headers={"X-Internal-Service-Token": INTERNAL_TOKEN},
    )
    assert credited.status_code == 201, credited.text

    credit_event = _audit(db_session, "wallet.admin_credit", credited.json()["transaction_id"])
    assert credit_event is not None
    assert credit_event.metadata_json is not None
    assert credit_event.metadata_json["status"] == "completed"

