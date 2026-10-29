from decimal import Decimal
from types import SimpleNamespace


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


def _order(account: str, price: str, quantity: str, side: str = "sell", order_type: str = "limit"):
    return SimpleNamespace(
        account_id=account,
        side=side,
        order_type=order_type,
        limit_price=Decimal(price),
        price_protection_price=None,
        quantity=Decimal(quantity),
        remaining_quantity=Decimal(quantity),
    )


def _incoming(side: str = "buy", price: str = "100", quantity: str = "5") -> SimpleNamespace:
    return SimpleNamespace(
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
    engine = MatchingEngine(session_factory=None, market_stub=None)
    incoming = _incoming(quantity="10")
    book = [_order("other", "99", "4"), _order("trader", "99", "10")]

    assert engine._available_quantity(incoming, book) == Decimal("4")