import os
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from database.models import Balance, LedgerEntry, User, WalletAccount, WalletFundingTransaction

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
    # The deployment default reviews every withdrawal; the review flow itself is
    # covered in test_withdrawal_review.py.
    app.state.withdrawal_approval_threshold = Decimal("0")
    return TestClient(app)


@pytest.fixture()
def account(client, db_session):
    """Create a funded-less user with an auth session and return (headers, user_id)."""
    from datetime import datetime, timedelta, timezone

    from database.models import AuthSession

    tm = client.app.state.token_manager
    user_id = uuid4()
    db_session.add(
        User(
            id=user_id,
            username=f"fund_{user_id.hex[:8]}",
            email=f"fund_{user_id.hex[:8]}@example.com",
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


def _deposit(client, headers, amount="250.00", key=None, asset="USD"):
    payload = {
        "asset": asset,
        "amount": amount,
        "idempotency_key": key or f"dep_{uuid4().hex}",
        "reference": "test_funding",
    }
    return client.post("/api/wallet/deposits", json=payload, headers=headers)


def test_deposit_is_unauthorized_without_token(client):
    response = client.post(
        "/api/wallet/deposits",
        json={"asset": "USD", "amount": "10", "idempotency_key": "unauth"},
    )
    assert response.status_code == 401


def test_deposit_provisions_account_and_balance(client, account, db_session):
    headers, user_id = account

    response = _deposit(client, headers, "250.00")
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["direction"] == "deposit"
    assert Decimal(body["balance"]["available"]) == Decimal("250.00000000")
    assert Decimal(body["balance"]["locked"]) == Decimal("0")
    assert body["status"] == "completed"
    assert body["replayed"] is False

    wallet_account = db_session.scalar(
        select(WalletAccount).where(WalletAccount.user_id == user_id, WalletAccount.asset == "USD")
    )
    assert wallet_account is not None
    assert db_session.get(Balance, wallet_account.id) is not None


def test_deposit_writes_balanced_ledger_transaction(client, account, db_session):
    headers, _ = account
    body = _deposit(client, headers, "400.00").json()

    entries = list(
        db_session.scalars(
            select(LedgerEntry).where(LedgerEntry.reference_id == body["transaction_id"])
        )
    )
    assert len(entries) == 2

    debits = sum((e.amount for e in entries if e.direction == "debit"), Decimal("0"))
    credits = sum((e.amount for e in entries if e.direction == "credit"), Decimal("0"))
    assert debits == credits == Decimal("400.00000000")


def test_deposit_is_idempotent_for_identical_requests(client, account):
    headers, _ = account
    key = f"dep_{uuid4().hex}"

    first = _deposit(client, headers, "100.00", key=key)
    second = _deposit(client, headers, "100.00", key=key)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["transaction_id"] == second.json()["transaction_id"]
    assert second.json()["replayed"] is True
    assert Decimal(second.json()["balance"]["available"]) == Decimal("100.00000000")


def test_deposit_idempotency_key_reuse_with_different_amount_conflicts(client, account):
    headers, _ = account
    key = f"dep_{uuid4().hex}"

    assert _deposit(client, headers, "100.00", key=key).status_code == 201
    conflict = _deposit(client, headers, "101.00", key=key)

    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_deposit_rejects_amount_over_configured_limit(client, account):
    headers, _ = account
    response = _deposit(client, headers, "1000001.00")

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "AMOUNT_LIMIT_EXCEEDED"


def test_withdrawal_debits_balance_and_ledger(client, account, db_session):
    headers, _ = account
    _deposit(client, headers, "500.00")

    response = client.post(
        "/api/wallet/withdrawals",
        json={"asset": "USD", "amount": "120.00", "idempotency_key": f"wd_{uuid4().hex}"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["direction"] == "withdrawal"
    # Reviewable withdrawals leave available and wait in locked.
    assert body["status"] == "pending"
    assert Decimal(body["balance"]["available"]) == Decimal("380.00000000")
    assert Decimal(body["balance"]["locked"]) == Decimal("120.00000000")

    entries = list(
        db_session.scalars(
            select(LedgerEntry).where(LedgerEntry.reference_id == body["transaction_id"])
        )
    )
    debits = sum((e.amount for e in entries if e.direction == "debit"), Decimal("0"))
    credits = sum((e.amount for e in entries if e.direction == "credit"), Decimal("0"))
    assert debits == credits == Decimal("120.00000000")


def test_withdrawal_cannot_exceed_available_balance(client, account):
    headers, _ = account
    _deposit(client, headers, "50.00")

    response = client.post(
        "/api/wallet/withdrawals",
        json={"asset": "USD", "amount": "50.01", "idempotency_key": f"wd_{uuid4().hex}"},
        headers=headers,
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "INSUFFICIENT_FUNDS"


def test_withdrawal_without_account_is_not_found(client, account):
    headers, _ = account
    response = client.post(
        "/api/wallet/withdrawals",
        json={"asset": "EUR", "amount": "10.00", "idempotency_key": f"wd_{uuid4().hex}"},
        headers=headers,
    )
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "ACCOUNT_NOT_FOUND"


def test_withdrawal_is_blocked_when_kyc_is_required(client, account):
    headers, _ = account
    _deposit(client, headers, "75.00")
    client.app.state.require_kyc_for_trading = True

    try:
        response = client.post(
            "/api/wallet/withdrawals",
            json={"asset": "USD", "amount": "10.00", "idempotency_key": f"wd_{uuid4().hex}"},
            headers=headers,
        )
    finally:
        client.app.state.require_kyc_for_trading = False

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "KYC_REQUIRED"


def test_admin_credit_requires_internal_service_token(client, account, db_session):
    _, user_id = account
    payload = {
        "user_id": str(user_id),
        "asset": "USD",
        "amount": "900.00",
        "idempotency_key": f"adm_{uuid4().hex}",
    }

    forbidden = client.post("/api/wallet/admin/credits", json=payload)
    assert forbidden.status_code == 403

    credited = client.post(
        "/api/wallet/admin/credits",
        json=payload,
        headers={"X-Internal-Service-Token": INTERNAL_TOKEN},
    )
    assert credited.status_code == 201, credited.text
    assert credited.json()["direction"] == "admin_credit"
    assert Decimal(credited.json()["balance"]["available"]) == Decimal("900.00000000")


def test_funding_history_lists_newest_first(client, account, db_session):
    headers, user_id = account
    _deposit(client, headers, "10.00")
    client.post(
        "/api/wallet/withdrawals",
        json={"asset": "USD", "amount": "4.00", "idempotency_key": f"wd_{uuid4().hex}"},
        headers=headers,
    )

    response = client.get("/api/wallet/transactions", headers=headers)
    assert response.status_code == 200
    transactions = response.json()["transactions"]
    assert [t["direction"] for t in transactions[:2]] == ["withdrawal", "deposit"]

    stored = db_session.scalar(
        select(func.count(WalletFundingTransaction.id)).where(
            WalletFundingTransaction.user_id == user_id
        )
    )
    assert stored == 2
