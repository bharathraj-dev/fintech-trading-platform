"""DB-free cover for the reservation helpers.

Every other test in this directory needs a migrated PostgreSQL and skips without one, so
the logic that can be exercised with fakes is checked here: the buy price narrowing and
the source/destination account selection in the consumption payload.
"""

from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app import order_reservations
from app.service import WalletError


def _account(asset: str) -> Any:
    return SimpleNamespace(id=uuid4(), asset=asset)


def _reservation(**overrides) -> Any:
    values = {
        "id": uuid4(),
        "user_id": uuid4(),
        "side": "buy",
        "wallet_account_id": uuid4(),
        "base_asset": "BTC",
        "quote_asset": "USD",
        "remaining_amount": Decimal("0"),
        "remaining_quantity": None,
        "reservation_price": Decimal("50000"),
        "state": "consumed",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _consumption() -> Any:
    return SimpleNamespace(
        execution_id=uuid4(),
        executed_quantity=Decimal("1"),
        consumed_reserved_amount=Decimal("50000"),
        settled_quote_amount=Decimal("50000"),
    )


class _FakeSession:
    """Only the two reads _consumption_payload performs, no PostgreSQL involved."""

    def __init__(self, source: SimpleNamespace, destination: SimpleNamespace | None):
        self.source = source
        self.destination = destination

    def get(self, model, key):
        return self.source if key == self.source.id else None

    def scalar(self, statement):
        return self.destination


def _session(source, destination) -> Any:
    """A session stand-in; declared Any so it can pose as a real Session."""
    return _FakeSession(source, destination)


def test_buy_price_returns_the_reserved_price():
    assert order_reservations._buy_price(_reservation(reservation_price=Decimal("50000"))) == Decimal("50000")


def test_buy_price_rejects_a_missing_price():
    # Only buy reservations reach this helper; ck_wallet_reservations_price guarantees a
    # positive price for them, so a miss means the row was written outside the constraint.
    with pytest.raises(WalletError) as error:
        order_reservations._buy_price(_reservation(reservation_price=None))
    assert error.value.code == "INVALID_RESERVATION"


def _consumed_accounts(monkeypatch, source, destination) -> list:
    seen: list = []

    def spy(session, account):
        seen.append(account)
        return {"account_id": str(account.id)}

    monkeypatch.setattr(order_reservations, "_balance_response", spy)
    payload = order_reservations._consumption_payload(
        _consumption(),
        _reservation(wallet_account_id=source.id),
        _session(source, destination),
        None,
        False,
    )
    assert len(payload["balances"]) == len(seen)
    return seen


def test_consumption_reports_source_only_when_destination_is_the_source(monkeypatch):
    source = _account("BTC")
    assert _consumed_accounts(monkeypatch, source, source) == [source]


def test_consumption_reports_both_accounts_when_destination_differs(monkeypatch):
    source = _account("USD")
    destination = _account("BTC")
    assert _consumed_accounts(monkeypatch, source, destination) == [source, destination]


def test_consumption_reports_source_only_when_no_destination_account(monkeypatch):
    source = _account("USD")
    assert _consumed_accounts(monkeypatch, source, None) == [source]
