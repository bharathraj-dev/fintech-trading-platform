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


def test_confirmed_level_lets_a_deposited_asset_be_sold_without_a_position_row():
    result = apply_fill(None, "sell", Decimal("5"), Decimal("100"), Decimal("0"))

    assert result == PositionValues(Decimal("0"), Decimal("0"), Decimal("0")), "a full sale of an unrecorded deposit leaves nothing behind and books no profit"


def test_confirmed_level_keeps_the_unsold_part_of_a_deposit():
    result = apply_fill(None, "sell", Decimal("2"), Decimal("100"), Decimal("3"))

    assert result == PositionValues(Decimal("3"), Decimal("100.00000000"), Decimal("0")), "the remainder stays owned at the fill price so no gain is invented"


def test_confirmed_level_seeds_a_buy_that_lands_on_top_of_a_deposit():
    result = apply_fill(None, "buy", Decimal("2"), Decimal("100"), Decimal("7"))

    assert result == PositionValues(Decimal("7"), Decimal("100.00000000"), Decimal("0"))


def test_confirmed_level_at_the_recorded_quantity_changes_nothing():
    result = apply_fill(
        PositionValues(Decimal("5"), Decimal("10"), Decimal("0")), "sell", Decimal("1"), Decimal("100"), Decimal("4")
    )

    assert result == PositionValues(Decimal("4"), Decimal("10"), Decimal("90.00000000"))


def test_confirmed_level_that_exceeds_the_book_is_blended_at_the_fill_price():
    result = apply_fill(
        PositionValues(Decimal("2"), Decimal("50"), Decimal("0")), "sell", Decimal("2"), Decimal("100"), Decimal("3")
    )

    assert result == PositionValues(Decimal("3"), Decimal("80.00000000"), Decimal("40.00000000")), "the unrecorded units join the average cost at the fill price"


@pytest.mark.parametrize("side,quantity,level", [("sell", Decimal("1"), Decimal("-1")), ("buy", Decimal("5"), Decimal("2"))])
def test_confirmed_level_that_contradicts_the_fill_is_rejected(side, quantity, level):
    with pytest.raises(PortfolioMathError):
        apply_fill(None, side, quantity, Decimal("100"), level)