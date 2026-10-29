"""Financial integrity tests: idempotency replay and double-spend resistance.

These cover the failure modes that silently create or destroy money: applying a
retried request twice, reusing an idempotency key for a different payload, and
racing two debits against one balance.
"""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import UUID, uuid4

from sqlalchemy import select

from database.models import LedgerEntry, WalletFundingTransaction, WalletReservation


def _available(balance, headers, asset="USD"):
    return balance(headers, asset)[0]


def test_replayed_withdrawal_is_applied_once(services, register, fund, balance):
    wallet = services["wallet-service"]
    headers, _ = register()
    fund(headers, "1000.00")
    key = f"wd_{uuid4().hex}"

    def withdraw():
        return wallet.post(
            "/api/wallet/withdrawals",
            json={"asset": "USD", "amount": "400.00", "idempotency_key": key},
            headers=headers,
        )

    first, second = withdraw(), withdraw()

    assert first.status_code == second.status_code == 201
    assert first.json()["transaction_id"] == second.json()["transaction_id"]
    assert second.json()["replayed"] is True
    assert _available(balance, headers) == Decimal("600.00000000")


def test_idempotency_key_reuse_with_a_different_payload_is_rejected(
    services, register, fund, balance
):
    wallet = services["wallet-service"]
    headers, _ = register()
    fund(headers, "1000.00")
    key = f"reuse_{uuid4().hex}"

    first = wallet.post(
        "/api/wallet/deposits",
        json={"asset": "USD", "amount": "100.00", "idempotency_key": key},
        headers=headers,
    )
    assert first.status_code == 201, first.text

    tampered = wallet.post(
        "/api/wallet/deposits",
        json={"asset": "USD", "amount": "900.00", "idempotency_key": key},
        headers=headers,
    )
    assert tampered.status_code == 409
    assert tampered.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"

    assert _available(balance, headers) == Decimal("1100.00000000")


def test_idempotency_keys_are_scoped_per_user(services, register, fund, balance):
    """A key chosen by one user must not replay another user's response."""
    wallet = services["wallet-service"]
    alice_headers, _ = register()
    bob_headers, _ = register()
    fund(alice_headers, "1000.00")

    key = "shared-key"
    alice = wallet.post(
        "/api/wallet/deposits",
        json={"asset": "USD", "amount": "250.00", "idempotency_key": key},
        headers=alice_headers,
    )
    bob = wallet.post(
        "/api/wallet/deposits",
        json={"asset": "USD", "amount": "250.00", "idempotency_key": key},
        headers=bob_headers,
    )

    assert alice.status_code == bob.status_code == 201
    assert alice.json()["transaction_id"] != bob.json()["transaction_id"]
    assert _available(balance, bob_headers) == Decimal("250.00000000")


def test_sequential_withdrawals_cannot_exceed_the_balance(services, register, fund, balance):
    wallet = services["wallet-service"]
    headers, _ = register()
    fund(headers, "100.00")

    first = wallet.post(
        "/api/wallet/withdrawals",
        json={"asset": "USD", "amount": "60.00", "idempotency_key": f"w1_{uuid4().hex}"},
        headers=headers,
    )
    assert first.status_code == 201, first.text

    second = wallet.post(
        "/api/wallet/withdrawals",
        json={"asset": "USD", "amount": "60.00", "idempotency_key": f"w2_{uuid4().hex}"},
        headers=headers,
    )
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "INSUFFICIENT_FUNDS"

    assert _available(balance, headers) == Decimal("40.00000000")


def test_concurrent_withdrawals_cannot_double_spend(services, register, fund, balance):
    """Two simultaneous debits of 60 against 100 must produce exactly one success."""
    wallet = services["wallet-service"]
    headers, _ = register()
    fund(headers, "100.00")

    barrier = Barrier(2)

    def withdraw(suffix):
        barrier.wait(timeout=10)
        return wallet.post(
            "/api/wallet/withdrawals",
            json={
                "asset": "USD",
                "amount": "60.00",
                "idempotency_key": f"race_{suffix}_{uuid4().hex}",
            },
            headers=headers,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = [future.result() for future in [pool.submit(withdraw, i) for i in range(2)]]

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201, 409], [response.text for response in responses]

    assert _available(balance, headers) == Decimal("40.00000000")


def test_withdrawal_of_exactly_the_available_balance_succeeds(services, register, fund, balance):
    wallet = services["wallet-service"]
    headers, _ = register()
    fund(headers, "75.50")

    drained = wallet.post(
        "/api/wallet/withdrawals",
        json={"asset": "USD", "amount": "75.50", "idempotency_key": f"drain_{uuid4().hex}"},
        headers=headers,
    )
    assert drained.status_code == 201, drained.text
    assert _available(balance, headers) == Decimal("0.00000000")


def test_reservation_cannot_exceed_available_funds(services, register, fund, wallet_account_id):
    wallet = services["wallet-service"]
    headers, _ = register()
    fund(headers, "1000.00")

    response = wallet.post(
        "/api/wallet/reservations",
        json={
            "reservation_id": str(uuid4()),
            "account_id": wallet_account_id(headers),
            "asset": "USD",
            "amount": "1000.01",
            "reason": "over-lock",
            "idempotency_key": f"over_{uuid4().hex}",
        },
        headers=headers,
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INSUFFICIENT_FUNDS"


def test_order_reservation_cannot_exceed_available_funds(
    services, register, fund, internal_headers
):
    wallet = services["wallet-service"]
    headers, user = register()
    fund(headers, "1000.00")

    response = wallet.post(
        "/api/wallet/order-reservations",
        json={
            "order_id": str(uuid4()),
            "account_id": user["id"],
            "side": "buy",
            "base_asset": "BTC",
            "quote_asset": "USD",
            "quantity": "1",
            "reservation_price": "50000.00",
            "idempotency_key": f"over_{uuid4().hex}",
        },
        headers={**headers, **internal_headers},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "INSUFFICIENT_FUNDS"


def test_non_positive_amounts_are_rejected(services, register):
    wallet = services["wallet-service"]
    headers, _ = register()

    for amount in ("0", "-1", "-0.01"):
        response = wallet.post(
            "/api/wallet/deposits",
            json={"asset": "USD", "amount": amount, "idempotency_key": f"neg_{uuid4().hex}"},
            headers=headers,
        )
        assert response.status_code == 422, f"{amount} -> {response.status_code}"


def test_amounts_above_the_configured_limit_are_rejected(services, register, balance):
    wallet = services["wallet-service"]
    headers, _ = register()
    app = services["wallet-service"].app
    original = app.state.maximum_deposit_amount

    app.state.maximum_deposit_amount = Decimal("500.00")
    try:
        response = wallet.post(
            "/api/wallet/deposits",
            json={"asset": "USD", "amount": "500.01", "idempotency_key": f"big_{uuid4().hex}"},
            headers=headers,
        )
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "AMOUNT_LIMIT_EXCEEDED"
        assert _available(balance, headers) == Decimal("0")
    finally:
        app.state.maximum_deposit_amount = original


def test_each_funding_transaction_posts_a_balanced_ledger_pair(
    services, register, fund, db_session
):
    wallet = services["wallet-service"]
    headers, user = register()
    fund(headers, "900.00")
    wallet.post(
        "/api/wallet/withdrawals",
        json={"asset": "USD", "amount": "400.00", "idempotency_key": f"bal_{uuid4().hex}"},
        headers=headers,
    )

    transactions = list(
        db_session.scalars(
            select(WalletFundingTransaction).where(
                WalletFundingTransaction.user_id == UUID(user["id"])
            )
        )
    )
    assert {txn.direction for txn in transactions} == {"deposit", "withdrawal"}

    for txn in transactions:
        entries = list(
            db_session.scalars(
                select(LedgerEntry).where(LedgerEntry.transaction_id == txn.ledger_transaction_id)
            )
        )
        assert len(entries) == 2, f"{txn.direction} must post a two-leg pair"
        debits = sum((e.amount for e in entries if e.direction == "debit"), Decimal("0"))
        credits = sum((e.amount for e in entries if e.direction == "credit"), Decimal("0"))
        assert debits == credits == txn.amount


def test_order_client_order_id_replay_does_not_double_reserve(
    services, register, fund, instrument_factory, order_client_factory, balance, db_session
):
    headers, _ = register()
    fund(headers, "100000.00")
    integration = order_client_factory(headers)
    instrument_id = instrument_factory()
    order_service = services["order-service"]

    payload = {
        "instrument_id": str(instrument_id),
        "side": "buy",
        "type": "limit",
        "time_in_force": "GTC",
        "quantity": "0.5",
        "limit_price": "60000.00",
        "client_order_id": f"dup_{uuid4().hex}",
    }

    first = order_service.post("/api/orders", json=payload, headers=headers)
    second = order_service.post("/api/orders", json=payload, headers=headers)

    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert len(integration.submitted_orders) == 1, "the retry must not re-submit"

    available, locked = balance(headers)
    assert (available, locked) == (Decimal("70000.00000000"), Decimal("30000.00000000"))

    reservations = list(
        db_session.scalars(
            select(WalletReservation).where(
                WalletReservation.order_id == UUID(first.json()["id"])
            )
        )
    )
    assert len(reservations) == 1, "a replayed order must reuse its single reservation"


def test_cancelled_order_cannot_be_cancelled_twice(services, register, fund, instrument_factory, order_client_factory):
    headers, _ = register()
    fund(headers, "100000.00")
    order_client_factory(headers)
    order_service = services["order-service"]

    placed = order_service.post(
        "/api/orders",
        json={
            "instrument_id": str(instrument_factory()),
            "side": "buy",
            "type": "limit",
            "time_in_force": "GTC",
            "quantity": "0.5",
            "limit_price": "60000.00",
        },
        headers=headers,
    )
    assert placed.status_code == 201, placed.text
    order_id = placed.json()["id"]

    assert order_service.post(f"/api/orders/{order_id}/cancel", headers=headers).status_code == 200
    second = order_service.post(f"/api/orders/{order_id}/cancel", headers=headers)
    assert second.status_code == 400
