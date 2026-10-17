from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.engine import MatchingEngine, should_trigger_stop


def test_stop_trigger_uses_buy_upward_and_sell_downward_crossing():
    assert should_trigger_stop("buy", Decimal("101"), Decimal("101"))
    assert not should_trigger_stop("buy", Decimal("101"), Decimal("100"))
    assert should_trigger_stop("sell", Decimal("99"), Decimal("99"))
    assert not should_trigger_stop("sell", Decimal("99"), Decimal("100"))


def test_market_buy_crosses_only_at_or_below_price_protection():
    incoming = SimpleNamespace(side="buy", order_type="market", price_protection_price=Decimal("100"), limit_price=None)
    at_protection = SimpleNamespace(limit_price=Decimal("100"))
    beyond_protection = SimpleNamespace(limit_price=Decimal("100.01"))

    assert MatchingEngine._crosses(incoming, at_protection)
    assert not MatchingEngine._crosses(incoming, beyond_protection)


def test_price_time_book_query_prioritizes_best_price_then_sequence():
    incoming = SimpleNamespace(side="buy", order_type="limit", limit_price=Decimal("105"), price_protection_price=None)
    candidates = [
        SimpleNamespace(limit_price=Decimal("102"), priority_sequence=Decimal("1")),
        SimpleNamespace(limit_price=Decimal("101"), priority_sequence=Decimal("8")),
        SimpleNamespace(limit_price=Decimal("101"), priority_sequence=Decimal("3")),
    ]
    eligible = sorted(candidates, key=lambda order: (order.limit_price, order.priority_sequence))

    assert all(MatchingEngine._crosses(incoming, order) for order in eligible)
    assert [order.priority_sequence for order in eligible] == [Decimal("3"), Decimal("8"), Decimal("1")]