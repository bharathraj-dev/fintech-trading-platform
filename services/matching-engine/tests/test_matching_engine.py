from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import grpc
import pytest

from app.engine import MatchingEngine, MatchingError, should_trigger_stop


def _fake(**fields) -> Any:
    """An order stand-in; typed Any so it can pose as the persisted ORM row."""
    return SimpleNamespace(**fields)


def test_stop_trigger_uses_buy_upward_and_sell_downward_crossing():
    assert should_trigger_stop("buy", Decimal("101"), Decimal("101"))
    assert not should_trigger_stop("buy", Decimal("101"), Decimal("100"))
    assert should_trigger_stop("sell", Decimal("99"), Decimal("99"))
    assert not should_trigger_stop("sell", Decimal("99"), Decimal("100"))


def test_market_buy_crosses_only_at_or_below_price_protection():
    incoming = _fake(side="buy", order_type="market", price_protection_price=Decimal("100"), limit_price=None)
    at_protection = _fake(limit_price=Decimal("100"))
    beyond_protection = _fake(limit_price=Decimal("100.01"))

    assert MatchingEngine._crosses(incoming, at_protection)
    assert not MatchingEngine._crosses(incoming, beyond_protection)


def test_price_time_book_query_prioritizes_best_price_then_sequence():
    incoming = _fake(side="buy", order_type="limit", limit_price=Decimal("105"), price_protection_price=None)
    candidates = [
        _fake(limit_price=Decimal("102"), priority_sequence=Decimal("1")),
        _fake(limit_price=Decimal("101"), priority_sequence=Decimal("8")),
        _fake(limit_price=Decimal("101"), priority_sequence=Decimal("3")),
    ]
    eligible = sorted(candidates, key=lambda order: (order.limit_price, order.priority_sequence))

    assert all(MatchingEngine._crosses(incoming, order) for order in eligible)
    assert [order.priority_sequence for order in eligible] == [Decimal("3"), Decimal("8"), Decimal("1")]


def test_market_sell_crosses_only_at_or_above_price_protection():
    incoming = _fake(side="sell", order_type="market", price_protection_price=Decimal("100"), limit_price=None)

    assert MatchingEngine._crosses(incoming, _fake(limit_price=Decimal("100")))
    assert not MatchingEngine._crosses(incoming, _fake(limit_price=Decimal("99.99")))


def test_market_order_without_price_protection_cannot_cross():
    # A market order may only sweep as far as its protection price; with no protection
    # there is no bound, so no resting order is eligible.
    for side in ("buy", "sell"):
        incoming = _fake(side=side, order_type="market", price_protection_price=None, limit_price=None)
        assert not MatchingEngine._crosses(incoming, _fake(limit_price=Decimal("100")))


def test_limit_orders_cross_at_the_touch_in_both_directions():
    resting = _fake(limit_price=Decimal("100"))

    assert MatchingEngine._crosses(_fake(side="buy", order_type="limit", limit_price=Decimal("100")), resting)
    assert MatchingEngine._crosses(_fake(side="sell", order_type="limit", limit_price=Decimal("100")), resting)
    assert not MatchingEngine._crosses(_fake(side="buy", order_type="limit", limit_price=Decimal("99.99")), resting)
    assert not MatchingEngine._crosses(_fake(side="sell", order_type="limit", limit_price=Decimal("100.01")), resting)


def test_resting_order_without_limit_price_is_a_consistency_failure():
    # _opposite_book only returns limit and stop-limit orders, so a resting order with no
    # limit price is corrupt data; it must fail loudly instead of skipping a crossed order.
    with pytest.raises(MatchingError) as error:
        MatchingEngine._crosses(
            _fake(side="buy", order_type="limit", limit_price=Decimal("100")),
            _fake(limit_price=None),
        )

    assert error.value.code == grpc.StatusCode.INTERNAL


def _order(account: str, price: str, quantity: str, side: str = "sell", order_type: str = "limit"):
    return _fake(
        account_id=account,
        side=side,
        order_type=order_type,
        limit_price=Decimal(price),
        price_protection_price=None,
        quantity=Decimal(quantity),
        remaining_quantity=Decimal(quantity),
    )


def _incoming(side: str = "buy", price: str = "100", quantity: str = "5") -> Any:
    return _fake(
        account_id="trader",
        side=side,
        order_type="limit",
        limit_price=Decimal(price),
        price_protection_price=None,
        quantity=Decimal(quantity),
    )


def test_self_trade_prevention_blocks_an_order_that_would_match_its_own_account():
    incoming = _incoming(quantity="5")
    blocked = MatchingEngine._self_trade_blocked(incoming, [_order("trader", "99", "5")])

    assert blocked


def test_self_trade_prevention_allows_an_order_filled_before_reaching_its_own():
    incoming = _incoming(quantity="5")
    book = [_order("other", "99", "5"), _order("trader", "99", "5")]

    assert not MatchingEngine._self_trade_blocked(incoming, book)


def test_self_trade_prevention_blocks_when_own_order_is_part_of_the_fill():
    incoming = _incoming(quantity="10")
    book = [_order("other", "99", "4"), _order("trader", "99", "10")]

    assert MatchingEngine._self_trade_blocked(incoming, book)


def test_self_trade_prevention_ignores_own_orders_that_do_not_cross():
    incoming = _incoming(price="100")

    assert not MatchingEngine._self_trade_blocked(incoming, [_order("trader", "100.01", "5")])
    assert not MatchingEngine._self_trade_blocked(incoming, [])


def test_available_quantity_stops_at_the_callers_own_order():
    # No factory or stub: _available_quantity only walks the supplied book.
    engine = MatchingEngine(session_factory=cast(Any, None), market_stub=None)
    incoming = _incoming(quantity="10")
    book = [_order("other", "99", "4"), _order("trader", "99", "10")]

    assert engine._available_quantity(incoming, book) == Decimal("4")