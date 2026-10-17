from decimal import Decimal

import pytest

from app.portfolio_math import PortfolioMathError, PositionValues, apply_fill


def test_buy_updates_weighted_average_without_realized_pnl():
    result = apply_fill(
        PositionValues(Decimal("2"), Decimal("100"), Decimal("5")),
        "buy",
        Decimal("1"),
        Decimal("130"),
    )

    assert result == PositionValues(Decimal("3"), Decimal("110.00000000"), Decimal("5"))


def test_sell_updates_realized_pnl_and_keeps_average_for_remaining_inventory():
    result = apply_fill(
        PositionValues(Decimal("3"), Decimal("110"), Decimal("5")),
        "sell",
        Decimal("2"),
        Decimal("130"),
    )

    assert result == PositionValues(Decimal("1"), Decimal("110"), Decimal("45.00000000"))


def test_closing_position_resets_average_and_over_sell_is_rejected():
    closed = apply_fill(PositionValues(Decimal("1"), Decimal("10"), Decimal("0")), "sell", Decimal("1"), Decimal("9"))
    assert closed.quantity == 0
    assert closed.average_entry_price == 0
    with pytest.raises(PortfolioMathError):
        apply_fill(PositionValues(Decimal("1"), Decimal("10"), Decimal("0")), "sell", Decimal("2"), Decimal("9"))


@pytest.mark.parametrize("quantity,price", [(Decimal("0"), Decimal("1")), (Decimal("1"), Decimal("NaN"))])
def test_non_positive_or_non_finite_fill_is_rejected(quantity, price):
    with pytest.raises(PortfolioMathError):
        apply_fill(None, "buy", quantity, price)