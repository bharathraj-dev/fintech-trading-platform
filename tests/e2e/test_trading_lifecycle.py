"""End-to-end trading lifecycle across auth, user, wallet, ledger, order, and dashboard.

Flow under test:

    register -> deposit -> limit order (funds locked) -> cancel (funds released)
             -> withdrawal -> dashboard valuation -> ledger balance invariant
"""

from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import case, func, select

from database.models import LedgerEntry, MarketState, Position, WalletReservation


def _register(client):
    suffix = uuid4().hex[:10]
    response = client.post(
        "/api/auth/register",
        json={
            "username": f"e2e_{suffix}",
            "email": f"e2e_{suffix}@example.com",
            "password": "Str0ng-Passphrase-42",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["user"]


def _deposit(wallet, headers, amount="100000.00", asset="USD"):
    response = wallet.post(
        "/api/wallet/deposits",
        json={
            "asset": asset,
            "amount": amount,
            "idempotency_key": f"e2e_dep_{uuid4().hex}",
            "reference": "e2e_funding",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _available(wallet, headers, asset="USD"):
    response = wallet.get(f"/api/wallet/balances?assets={asset}", headers=headers)
    assert response.status_code == 200, response.text
    balances = {item["asset"]: item for item in response.json()["balances"]}
    return balances[asset]


def test_registration_deposit_and_withdrawal_are_reflected_in_dashboard(services, service_apps):
    auth = services["auth-service"]
    wallet = services["wallet-service"]
    ledger = services["ledger-service"]
    dashboard = services["dashboard-service"]

    headers, user = _register(auth)

    profile = services["user-service"].get("/api/users/me", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["kyc_status"] == "unverified"

    deposited = _deposit(wallet, headers, "10000.00")
    assert deposited["direction"] == "deposit"
    assert Decimal(_available(wallet, headers)["available"]) == Decimal("10000.00000000")

    # The deployment default reviews every withdrawal, which moves the amount into
    # `locked` until an operator decides. This test is about a settled withdrawal
    # reaching the dashboard, so it raises the threshold instead of depending on the
    # default; the review flow itself is covered in test_withdrawal_review.py.
    wallet_app = service_apps["wallet"]
    previous_threshold = wallet_app.state.withdrawal_approval_threshold
    wallet_app.state.withdrawal_approval_threshold = Decimal("1000000")
    try:
        withdrawal = wallet.post(
            "/api/wallet/withdrawals",
            json={"asset": "USD", "amount": "2500.00", "idempotency_key": f"e2e_wd_{uuid4().hex}"},
            headers=headers,
        )
    finally:
        wallet_app.state.withdrawal_approval_threshold = previous_threshold
    assert withdrawal.status_code == 201, withdrawal.text
    assert withdrawal.json()["status"] == "completed"

    balance = _available(wallet, headers)
    assert Decimal(balance["available"]) == Decimal("7500.00000000")
    assert Decimal(balance["locked"]) == Decimal("0.00000000")

    history = wallet.get("/api/wallet/transactions", headers=headers)
    assert [item["direction"] for item in history.json()["transactions"][:2]] == [
        "withdrawal",
        "deposit",
    ]

    overview = ledger.get("/api/ledger/audit", headers=headers)
    assert overview.status_code == 200

    graphql = dashboard.post(
        "/graphql",
        json={"query": "{ dashboard { availableCash portfolioValue positionsCount realizedPnl } }"},
        headers=headers,
    )
    assert graphql.status_code == 200
    payload = graphql.json()["data"]["dashboard"]
    assert payload["availableCash"] == "7500.00"
    assert payload["portfolioValue"] == "7500.00"
    assert payload["positionsCount"] == 0


def test_limit_order_locks_funds_and_cancel_releases_them(services, service_apps, db_session, instrument_factory, order_client_factory):
    auth = services["auth-service"]
    wallet = services["wallet-service"]
    order = services["order-service"]

    headers, user = _register(auth)
    _deposit(wallet, headers, "100000.00")
    instrument_id = instrument_factory()

    integration = order_client_factory(headers)

    placed = order.post(
        "/api/orders",
        json={
            "instrument_id": str(instrument_id),
            "side": "buy",
            "type": "limit",
            "time_in_force": "GTC",
            "quantity": "0.5",
            "limit_price": "60000.00",
        },
        headers=headers,
    )
    assert placed.status_code == 201, placed.text
    order_body = placed.json()
    assert order_body["state"] == "accepted"
    assert order_body["wallet_reservation_id"] is not None
    assert len(integration.submitted_orders) == 1

    locked = _available(wallet, headers)
    assert Decimal(locked["available"]) == Decimal("70000.00000000")
    assert Decimal(locked["locked"]) == Decimal("30000.00000000")

    reservation = db_session.scalar(
        select(WalletReservation).where(WalletReservation.order_id == UUID(order_body["id"]))
    )
    assert reservation is not None
    assert reservation.state in ("reserved", "partially_consumed")

    cancelled = order.post(f"/api/orders/{order_body['id']}/cancel", headers=headers)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["state"] == "cancelled"
    assert len(integration.cancelled_orders) == 1

    released = _available(wallet, headers)
    assert Decimal(released["available"]) == Decimal("100000.00000000")
    assert Decimal(released["locked"]) == Decimal("0.00000000")


def test_kyc_gate_blocks_orders_until_verification(services, service_apps, instrument_factory, order_client_factory):
    auth = services["auth-service"]
    wallet = services["wallet-service"]
    user_service = services["user-service"]
    order = services["order-service"]

    headers, user_record = _register(auth)
    _deposit(wallet, headers, "50000.00")
    instrument_id = instrument_factory()

    order_client_factory(headers)
    service_apps["order"].state.require_kyc_for_trading = True

    order_payload = {
        "instrument_id": str(instrument_id),
        "side": "buy",
        "type": "limit",
        "time_in_force": "GTC",
        "quantity": "0.1",
        "limit_price": "50000.00",
    }
    try:
        blocked = order.post("/api/orders", json=order_payload, headers=headers)
        assert blocked.status_code == 403
        assert blocked.json()["detail"]["code"] == "KYC_REQUIRED"

        submitted = user_service.post(
            "/api/users/me/kyc",
            json={
                "legal_name": "Grace Hopper",
                "date_of_birth": "1985-12-09",
                "country": "US",
                "document_type": "passport",
                "document_number": "X9876543",
            },
            headers=headers,
        )
        assert submitted.status_code == 201, submitted.text

        reviewed = user_service.post(
            f"/api/users/{user_record['id']}/kyc/review",
            json={"status": "verified", "reviewer_note": "e2e approval"},
            headers={"X-Internal-Service-Token": "local_dev_order_wallet_token_change_me"},
        )
        assert reviewed.status_code == 200, reviewed.text

        approved = order.post("/api/orders", json=order_payload, headers=headers)
        assert approved.status_code == 201, approved.text
        assert approved.json()["state"] == "accepted"
    finally:
        service_apps["order"].state.require_kyc_for_trading = False


def test_dashboard_marks_a_position_to_the_market(services, db_session, instrument_factory):
    """The dashboard has to value a position, not just count it.

    `positions` stores quantity and average_entry_price only; mark price, market value
    and unrealized P&L have to be derived. Every other e2e case here runs on an empty
    portfolio, so the derivation was never exercised.
    """
    headers, user = _register(services["auth-service"])
    instrument_id = instrument_factory()
    db_session.add(
        Position(
            user_id=UUID(user["id"]),
            instrument_id=instrument_id,
            quantity=Decimal("2"),
            average_entry_price=Decimal("100"),
            realized_pnl=Decimal("5"),
        )
    )
    db_session.add(MarketState(instrument_id=instrument_id, last_price=Decimal("130")))
    db_session.commit()

    response = services["dashboard-service"].post(
        "/graphql",
        json={
            "query": (
                "{ dashboard { portfolioValue positionsCount realizedPnl unrealizedPnl }"
                " positions { instrumentId quantity markPrice marketValue unrealizedPnl } }"
            )
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json().get("errors") is None, response.text

    payload = response.json()["data"]
    assert payload["dashboard"]["positionsCount"] == 1
    assert payload["dashboard"]["portfolioValue"] == "260.00"
    assert payload["dashboard"]["realizedPnl"] == "5.00"
    assert payload["dashboard"]["unrealizedPnl"] == "60.00"

    position = payload["positions"][0]
    assert position["instrumentId"] == str(instrument_id)
    assert Decimal(position["markPrice"]) == Decimal("130")
    assert Decimal(position["marketValue"]) == Decimal("260")
    assert Decimal(position["unrealizedPnl"]) == Decimal("60")


def test_every_ledger_transaction_is_balanced(services, db_session):
    """Global invariant over the whole ledger, not just this suite's rows."""
    net = func.sum(
        case(
            (LedgerEntry.direction == "debit", LedgerEntry.amount),
            else_=-LedgerEntry.amount,
        )
    )
    unbalanced = db_session.execute(
        select(LedgerEntry.transaction_id, net.label("net"))
        .group_by(LedgerEntry.transaction_id)
        .having(net != 0)
    ).all()

    assert unbalanced == [], f"unbalanced ledger transactions: {unbalanced}"


def test_deposit_idempotency_replay_returns_the_same_transaction(services):
    wallet = services["wallet-service"]
    headers, _ = _register(services["auth-service"])
    key = f"e2e_idem_{uuid4().hex}"

    def deposit():
        return wallet.post(
            "/api/wallet/deposits",
            json={"asset": "USD", "amount": "320.00", "idempotency_key": key},
            headers=headers,
        )

    first, second = deposit(), deposit()

    assert first.status_code == second.status_code == 201
    assert first.json()["transaction_id"] == second.json()["transaction_id"]
    assert second.json()["replayed"] is True
    assert Decimal(_available(wallet, headers)["available"]) == Decimal("320.00000000")
