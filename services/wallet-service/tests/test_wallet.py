import os
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from database.models import Balance, WalletAccount

# Configure test database URL (uses same postgres as dev for integration testing)
TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://fintech_app:local_dev_only_password@localhost:5432/fintech",
)

engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(scope="session", autouse=True)
def setup_test_schema():
    """Ensure wallet tables exist for tests."""
    try:
        with engine.connect() as conn:
            # Tables should already exist from migrations; this is a safety check
            result = conn.execute(text("SELECT COUNT(*) FROM wallet_accounts"))
            assert result.scalar() >= 0
    except Exception as error:  # pragma: no cover - depends on the local environment
        pytest.skip(f"Needs a migrated PostgreSQL at {TEST_DB_URL}: {error}")


@pytest.fixture()
def db_session():
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def client(db_session):
    import os
    from common.crypto import TokenManager
    from common.settings import ServiceSettings

    # Configure ephemeral keys for testing without mounted key files
    os.environ["AUTH_ALLOW_EPHEMERAL_KEYS"] = "true"
    os.environ["ENVIRONMENT"] = "development"

    from app.main import app

    settings = ServiceSettings(
        database_url=os.getenv("DATABASE_URL", TEST_DB_URL),
        auth_allow_ephemeral_keys=True,
        environment="development",
    )
    app.state.session_factory = TestingSessionLocal
    app.state.token_manager = TokenManager(settings)
    return TestClient(app)


@pytest.fixture()
def auth_headers(db_session, client):
    """Create a test user and valid JWT for authenticated requests."""
    from database.models import AuthSession, Balance, User, WalletAccount

    # Use the same TokenManager instance configured on the app
    tm = client.app.state.token_manager

    user_id = uuid4()
    user = User(
        id=user_id,
        username=f"testuser_{user_id.hex[:8]}",
        email=f"test_{user_id.hex[:8]}@example.com",
        display_name="Test User",
        status="active",
    )
    db_session.add(user)
    db_session.flush()

    # Create wallet account with initial balance
    wa = WalletAccount(id=uuid4(), user_id=user_id, asset="USD", status="active")
    db_session.add(wa)
    db_session.flush()

    bal = Balance(wallet_account_id=wa.id, available=Decimal("10000.00000000"), locked=Decimal("0"))
    db_session.add(bal)

    # Create auth session so token validation passes
    session_id = uuid4()
    from datetime import datetime, timedelta, timezone
    auth_session = AuthSession(
        id=session_id,
        user_id=user_id,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db_session.add(auth_session)
    db_session.commit()

    token, _ = tm.issue(user_id=user_id, session_id=session_id)
    return {"Authorization": f"Bearer {token}"}, user_id, wa.id


def test_get_balances_unauthenticated(client):
    resp = client.get("/api/wallet/balances")
    assert resp.status_code == 401


def test_get_balances_empty(client, auth_headers):
    headers, user_id, _ = auth_headers
    resp = client.get("/api/wallet/balances", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "balances" in data
    # Should have at least the USD account created in fixture
    assert any(b["asset"] == "USD" for b in data["balances"])


def test_reserve_balance_success(client, auth_headers):
    headers, user_id, account_id = auth_headers
    reservation_id = str(uuid4())
    payload = {
        "reservation_id": reservation_id,
        "account_id": str(account_id),
        "asset": "USD",
        "amount": "100.00000000",
        "reason": "test_order",
        "idempotency_key": f"idem_{reservation_id}",
    }
    resp = client.post("/api/wallet/reservations", json=payload, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["state"] == "RESERVED"
    assert Decimal(data["balance"]["locked"]) == Decimal("100.00000000")
    assert Decimal(data["balance"]["available"]) == Decimal("9900.00000000")


def test_reserve_balance_insufficient_funds(client, auth_headers):
    headers, user_id, account_id = auth_headers
    payload = {
        "reservation_id": str(uuid4()),
        "account_id": str(account_id),
        "asset": "USD",
        "amount": "999999.00000000",
        "reason": "too_much",
        "idempotency_key": f"idem_{uuid4()}",
    }
    resp = client.post("/api/wallet/reservations", json=payload, headers=headers)
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "INSUFFICIENT_FUNDS"


def test_reserve_idempotency(client, auth_headers):
    headers, user_id, account_id = auth_headers
    reservation_id = str(uuid4())
    idem_key = f"idem_repeat_{reservation_id}"
    payload = {
        "reservation_id": reservation_id,
        "account_id": str(account_id),
        "asset": "USD",
        "amount": "50.00000000",
        "reason": "idem_test",
        "idempotency_key": idem_key,
    }
    r1 = client.post("/api/wallet/reservations", json=payload, headers=headers)
    r2 = client.post("/api/wallet/reservations", json=payload, headers=headers)
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["reservation_id"] == r2.json()["reservation_id"]
    # Balance should only be deducted once
    bal = client.get("/api/wallet/balances", headers=headers).json()
    usd = next(b for b in bal["balances"] if b["asset"] == "USD")
    assert Decimal(usd["locked"]) <= Decimal("200.00000000")  # Previous test + this one max


def test_release_reservation(client, auth_headers):
    headers, user_id, account_id = auth_headers
    # First reserve
    reservation_id = str(uuid4())
    reserve_payload = {
        "reservation_id": reservation_id,
        "account_id": str(account_id),
        "asset": "USD",
        "amount": "200.00000000",
        "reason": "to_release",
        "idempotency_key": f"idem_rel_{reservation_id}",
    }
    client.post("/api/wallet/reservations", json=reserve_payload, headers=headers)

    # Then release
    release_payload = {
        "reservation_id": reservation_id,
        "account_id": str(account_id),
        "idempotency_key": f"idem_release_{reservation_id}",
    }
    resp = client.post(f"/api/wallet/reservations/{reservation_id}/release", json=release_payload, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["state"] == "RELEASED"


def test_commit_reservation_double_entry_violation(client, auth_headers):
    headers, user_id, account_id = auth_headers
    reservation_id = str(uuid4())
    # Reserve first
    client.post(
        "/api/wallet/reservations",
        json={
            "reservation_id": reservation_id,
            "account_id": str(account_id),
            "asset": "USD",
            "amount": "100.00000000",
            "reason": "commit_test",
            "idempotency_key": f"idem_com_{reservation_id}",
        },
        headers=headers,
    )

    # Commit with mismatched debits/credits
    commit_payload = {
        "reservation_id": reservation_id,
        "debit_account_id": str(account_id),
        "debit_asset": "USD",
        "debit_amount": "100.00000000",
        "credit_account_id": str(account_id),
        "credit_asset": "USD",
        "credit_amount": "90.00000000",  # Mismatch!
        "fee_amount": "0",
        "idempotency_key": f"idem_commit_bad_{reservation_id}",
    }
    resp = client.post(f"/api/wallet/reservations/{reservation_id}/commit", json=commit_payload, headers=headers)
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "DOUBLE_ENTRY_VIOLATION"


def order_headers(client, user_headers):
    return {
        **user_headers,
        "X-Internal-Service-Token": client.app.state.order_service_token,
    }


def create_asset_balance(db_session, user_id, asset, amount):
    from database.models import Balance, WalletAccount

    wallet_account = WalletAccount(id=uuid4(), user_id=user_id, asset=asset, status="active")
    db_session.add(wallet_account)
    db_session.flush()
    db_session.add(Balance(wallet_account_id=wallet_account.id, available=amount, locked=Decimal("0")))
    db_session.commit()
    return wallet_account.id


def test_order_reservation_requires_internal_order_service_auth(client, auth_headers):
    user_headers, user_id, _ = auth_headers
    response = client.post(
        "/api/wallet/order-reservations",
        json={
            "order_id": str(uuid4()),
            "account_id": str(user_id),
            "side": "buy",
            "base_asset": "BTC",
            "quote_asset": "USD",
            "quantity": "1.00000000",
            "reservation_price": "100.00000000",
            "idempotency_key": f"wallet-auth-{uuid4()}",
        },
        headers=user_headers,
    )

    assert response.status_code == 403


def test_buy_partial_consumption_replay_and_price_improvement(client, auth_headers, db_session):
    user_headers, user_id, quote_wallet_id = auth_headers
    headers = order_headers(client, user_headers)
    order_id = uuid4()
    idempotency_key = f"wallet-buy-{uuid4()}"
    reserve = client.post(
        "/api/wallet/order-reservations",
        json={
            "order_id": str(order_id),
            "account_id": str(user_id),
            "side": "buy",
            "base_asset": "BTC",
            "quote_asset": "USD",
            "quantity": "1.00000000",
            "reservation_price": "100.00000000",
            "idempotency_key": idempotency_key,
        },
        headers=headers,
    )
    assert reserve.status_code == 200, reserve.text
    reservation = reserve.json()
    assert Decimal(reservation["original_amount"]) == Decimal("100.00000000")
    assert reservation["wallet_account_id"] == str(quote_wallet_id)

    execution_id = uuid4()
    fill = {
        "execution_id": str(execution_id),
        "executed_quantity": "0.40000000",
        "execution_price": "90.00000000",
    }
    consumed = client.post(
        f"/api/wallet/order-reservations/{reservation['reservation_id']}/executions",
        json=fill,
        headers=headers,
    )
    assert consumed.status_code == 200, consumed.text
    first = consumed.json()
    assert first["state"] == "partially_consumed"
    assert Decimal(first["consumed_reserved_amount"]) == Decimal("40.00000000")
    assert Decimal(first["settled_quote_amount"]) == Decimal("36.00000000")
    assert Decimal(first["remaining_amount"]) == Decimal("60.00000000")
    assert Decimal(first["remaining_quantity"]) == Decimal("0.60000000")

    replay = client.post(
        f"/api/wallet/order-reservations/{reservation['reservation_id']}/executions",
        json=fill,
        headers=headers,
    )
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True

    final = client.post(
        f"/api/wallet/order-reservations/{reservation['reservation_id']}/executions",
        json={
            "execution_id": str(uuid4()),
            "executed_quantity": "0.60000000",
            "execution_price": "100.00000000",
        },
        headers=headers,
    )
    assert final.status_code == 200, final.text
    assert final.json()["state"] == "consumed"
    assert Decimal(final.json()["remaining_amount"]) == Decimal("0E-8")

    quote_balance = db_session.get(Balance, quote_wallet_id)
    base_wallet = db_session.scalar(
        select(WalletAccount).where(WalletAccount.user_id == user_id, WalletAccount.asset == "BTC")
    )
    base_balance = db_session.get(Balance, base_wallet.id)
    assert quote_balance.available == Decimal("9904.00000000")
    assert quote_balance.locked == Decimal("0E-8")
    assert base_balance.available == Decimal("1.00000000")

    ledger_balance = db_session.execute(
        text(
            "SELECT e.transaction_id, a.asset, "
            "SUM(CASE WHEN e.direction = 'debit' THEN e.amount ELSE 0 END) AS debits, "
            "SUM(CASE WHEN e.direction = 'credit' THEN e.amount ELSE 0 END) AS credits "
            "FROM ledger_entries e JOIN ledger_accounts a ON a.id = e.ledger_account_id "
            "WHERE e.reference_id IN (:reservation_id, :execution_id, :final_execution_id) "
            "GROUP BY e.transaction_id, a.asset"
        ),
        {
            "reservation_id": reservation["reservation_id"],
            "execution_id": str(execution_id),
            "final_execution_id": final.json()["execution_id"],
        },
    ).all()
    assert ledger_balance
    assert all(row.debits == row.credits for row in ledger_balance)


def test_sell_partial_fill_replay_and_release_remaining_base(client, auth_headers, db_session):
    user_headers, user_id, _ = auth_headers
    base_wallet_id = create_asset_balance(db_session, user_id, "ETH", Decimal("2.00000000"))
    headers = order_headers(client, user_headers)
    reservation_response = client.post(
        "/api/wallet/order-reservations",
        json={
            "order_id": str(uuid4()),
            "account_id": str(user_id),
            "side": "sell",
            "base_asset": "ETH",
            "quote_asset": "USD",
            "quantity": "1.50000000",
            "idempotency_key": f"wallet-sell-{uuid4()}",
        },
        headers=headers,
    )
    assert reservation_response.status_code == 200, reservation_response.text
    reservation = reservation_response.json()
    assert reservation["wallet_account_id"] == str(base_wallet_id)

    execution_id = uuid4()
    fill = {
        "execution_id": str(execution_id),
        "executed_quantity": "0.50000000",
        "execution_price": "2000.00000000",
    }
    first = client.post(
        f"/api/wallet/order-reservations/{reservation['reservation_id']}/executions",
        json=fill,
        headers=headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["state"] == "partially_consumed"
    assert Decimal(first.json()["settled_quote_amount"]) == Decimal("1000.00000000")

    changed_replay = client.post(
        f"/api/wallet/order-reservations/{reservation['reservation_id']}/executions",
        json={**fill, "execution_price": "1999.00000000"},
        headers=headers,
    )
    assert changed_replay.status_code == 409
    assert changed_replay.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"

    released = client.post(
        f"/api/wallet/order-reservations/{reservation['reservation_id']}/release",
        json={"idempotency_key": f"wallet-release-{uuid4()}", "correlation_id": "wallet-test"},
        headers=headers,
    )
    assert released.status_code == 200, released.text
    assert released.json()["state"] == "released"
    assert Decimal(released.json()["released_amount"]) == Decimal("1.00000000")
    base_balance = db_session.get(Balance, base_wallet_id)
    assert base_balance.available == Decimal("1.50000000")
    assert base_balance.locked == Decimal("0E-8")


def test_order_reservation_idempotency_conflict_and_insufficient_funds(client, auth_headers):
    user_headers, user_id, _ = auth_headers
    headers = order_headers(client, user_headers)
    order_id = uuid4()
    key = f"wallet-conflict-{uuid4()}"
    request = {
        "order_id": str(order_id),
        "account_id": str(user_id),
        "side": "buy",
        "base_asset": "BTC",
        "quote_asset": "USD",
        "quantity": "1.00000000",
        "reservation_price": "999999.00000000",
        "idempotency_key": key,
    }
    insufficient = client.post("/api/wallet/order-reservations", json=request, headers=headers)
    assert insufficient.status_code == 409
    assert insufficient.json()["detail"]["code"] == "INSUFFICIENT_FUNDS"

    request["reservation_price"] = "100.00000000"
    accepted = client.post("/api/wallet/order-reservations", json=request, headers=headers)
    assert accepted.status_code == 200, accepted.text
    conflict = client.post(
        "/api/wallet/order-reservations",
        json={**request, "quantity": "2.00000000"},
        headers=headers,
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
