from decimal import Decimal

import pytest

from simulator.price_engine import generate_quote


def test_quote_is_deterministic_and_respects_increments():
    inputs = {
        "seed": "phase3d-test-seed",
        "symbol": "BTC-USD",
        "sequence": 17,
        "previous_price": Decimal("65000.00"),
        "price_increment": Decimal("0.01"),
        "quantity_increment": Decimal("0.0001"),
    }

    first = generate_quote(**inputs)
    second = generate_quote(**inputs)

    assert first == second
    assert first.bid_price < first.last_price < first.ask_price
    assert first.bid_price % inputs["price_increment"] == 0
    assert first.ask_price % inputs["price_increment"] == 0
    assert first.bid_quantity % inputs["quantity_increment"] == 0
    assert first.ask_quantity % inputs["quantity_increment"] == 0
    assert first.last_quantity % inputs["quantity_increment"] == 0


def test_quote_rejects_invalid_price_state():
    with pytest.raises(ValueError):
        generate_quote("seed", "BTC-USD", 1, Decimal("1.001"), Decimal("0.01"), Decimal("0.1"))