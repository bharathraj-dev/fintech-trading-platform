from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.evaluator import (
    InstrumentRules,
    OrderRiskInput,
    RiskPolicy,
    evaluate_order,
    parse_decimal,
)


NOW = datetime(2026, 10, 15, 12, tzinfo=timezone.utc)


def make_order(**overrides):
    values = {
        "account_status": "active",
        "side": "buy",
        "order_type": "market",
        "time_in_force": "gtc",
        "quantity": Decimal("1.0000"),
        "limit_price": None,
        "stop_price": None,
        "mark_price": Decimal("100.0000"),
        "available_margin": Decimal("500.0000"),
        "account_equity": Decimal("1000.0000"),
        "current_exposure": Decimal("100.0000"),
        "current_position_quantity": Decimal("0.0000"),
        "current_drawdown": Decimal("0.0000"),
        "market_data_at": NOW,
    }
    values.update(overrides)
    return OrderRiskInput(**values)


RULES = InstrumentRules(
    status="active",
    minimum_order_quantity=Decimal("0.0100"),
    maximum_order_quantity=Decimal("100.0000"),
    quantity_increment=Decimal("0.0100"),
    price_increment=Decimal("0.0100"),
)

POLICY = RiskPolicy(
    maximum_leverage=Decimal("2.0000"),
    maximum_drawdown=Decimal("0.2000"),
    maximum_position_value=Decimal("1000.0000"),
    maximum_order_value=Decimal("500.0000"),
    trading_enabled=True,
    policy_version="test-v1",
)

SPOT_ONLY_RULES = InstrumentRules(
    status="active",
    minimum_order_quantity=Decimal("0.0100"),
    maximum_order_quantity=Decimal("100.0000"),
    quantity_increment=Decimal("0.0100"),
    price_increment=Decimal("0.0100"),
    allow_short=False,
)

SHORTABLE_RULES = InstrumentRules(
    status="active",
    minimum_order_quantity=Decimal("0.0100"),
    maximum_order_quantity=Decimal("100.0000"),
    quantity_increment=Decimal("0.0100"),
    price_increment=Decimal("0.0100"),
    allow_short=True,
)


def test_approves_order_and_calculates_exact_margin():
    result = evaluate_order(make_order(), RULES, POLICY, NOW, timedelta(seconds=5))

    assert result.decision == "approved"
    assert result.required_margin == Decimal("50.0000")
    assert result.projected_exposure == Decimal("200.0000")
    assert result.projected_leverage == Decimal("0.2000")
    # A 100.0000 notional against 1000.0000 equity is a 10% worst-case drawdown.
    assert result.projected_drawdown == Decimal("0.1000")


def test_projects_drawdown_from_the_new_order_notional():
    """A large order must move projected drawdown even when the account is at its peak."""
    result = evaluate_order(
        make_order(quantity=Decimal("5.0000")),
        RULES,
        POLICY,
        NOW,
        timedelta(seconds=5),
    )

    assert result.decision == "rejected"
    assert result.failure_code == "RISK_FAILURE_CODE_DRAWDOWN_LIMIT"
    assert result.projected_drawdown == Decimal("0.5000")


@pytest.mark.parametrize(
    ("overrides", "failure_code"),
    [
        ({"account_status": "suspended"}, "RISK_FAILURE_CODE_ACCOUNT_SUSPENDED"),
        ({"available_margin": Decimal("49.9999")}, "RISK_FAILURE_CODE_INSUFFICIENT_MARGIN"),
        ({"quantity": Decimal("0.0150")}, "RISK_FAILURE_CODE_QUANTITY_LIMIT"),
        ({"mark_price": Decimal("0.0000")}, "RISK_FAILURE_CODE_INVALID_PRICE"),
        ({"market_data_at": NOW - timedelta(seconds=6)}, "RISK_FAILURE_CODE_STALE_MARKET_DATA"),
        ({"current_exposure": Decimal("1900.0001")}, "RISK_FAILURE_CODE_LEVERAGE_LIMIT"),
        ({"quantity": Decimal("6.0000")}, "RISK_FAILURE_CODE_ORDER_VALUE_LIMIT"),
        ({"current_position_quantity": Decimal("9.5000")}, "RISK_FAILURE_CODE_POSITION_LIMIT"),
        ({"current_drawdown": Decimal("0.2001")}, "RISK_FAILURE_CODE_DRAWDOWN_LIMIT"),
        ({"time_in_force": "unspecified"}, "RISK_FAILURE_CODE_INVALID_ORDER"),
    ],
)
def test_rejects_invalid_or_over_limit_order(overrides, failure_code):
    result = evaluate_order(make_order(**overrides), RULES, POLICY, NOW, timedelta(seconds=5))

    assert result.decision == "rejected"
    assert result.failure_code == failure_code
    assert result.failure_message


def test_rejects_missing_policy_closed():
    result = evaluate_order(make_order(), RULES, None, NOW, timedelta(seconds=5))

    assert result.decision == "rejected"
    assert result.failure_code == "RISK_FAILURE_CODE_POLICY_UNAVAILABLE"


def test_spot_only_instrument_rejects_opening_a_short_position():
    """allow_short=False is the spot model: you cannot sell what you do not hold."""
    result = evaluate_order(
        make_order(side="sell", quantity=Decimal("1.0000")),
        SPOT_ONLY_RULES,
        POLICY,
        NOW,
        timedelta(seconds=5),
    )

    assert result.decision == "rejected"
    assert result.failure_code == "RISK_FAILURE_CODE_POSITION_LIMIT"
    assert "spot-only" in result.failure_message.lower()


def test_spot_only_instrument_allows_selling_an_existing_position():
    result = evaluate_order(
        make_order(
            side="sell",
            quantity=Decimal("0.5000"),
            current_position_quantity=Decimal("1.0000"),
        ),
        SPOT_ONLY_RULES,
        POLICY,
        NOW,
        timedelta(seconds=5),
    )

    assert result.decision == "approved"


def test_spot_only_instrument_allows_closing_the_whole_position():
    result = evaluate_order(
        make_order(
            side="sell",
            quantity=Decimal("1.0000"),
            current_position_quantity=Decimal("1.0000"),
        ),
        SPOT_ONLY_RULES,
        POLICY,
        NOW,
        timedelta(seconds=5),
    )

    assert result.decision == "approved"


def test_shortable_instrument_allows_opening_a_short_position():
    """Leverage is opt-in per instrument, never a global default."""
    result = evaluate_order(
        make_order(side="sell", quantity=Decimal("1.0000")),
        SHORTABLE_RULES,
        POLICY,
        NOW,
        timedelta(seconds=5),
    )

    assert result.decision == "approved"


def test_rejects_inactive_instrument():
    inactive_rules = InstrumentRules(
        status="halted",
        minimum_order_quantity=RULES.minimum_order_quantity,
        maximum_order_quantity=RULES.maximum_order_quantity,
        quantity_increment=RULES.quantity_increment,
        price_increment=RULES.price_increment,
    )

    result = evaluate_order(make_order(), inactive_rules, POLICY, NOW, timedelta(seconds=5))

    assert result.decision == "rejected"
    assert result.failure_code == "RISK_FAILURE_CODE_INSTRUMENT_RESTRICTED"


@pytest.mark.parametrize(
    "value",
    ["1.00001", "NaN", "Infinity", "1234567890123456789012345", "100000000000000000000"],
)
def test_decimal_parser_rejects_values_outside_numeric_24_4(value):
    with pytest.raises(ValueError):
        parse_decimal(value, 4)


def test_decimal_parser_accepts_exact_four_decimal_places():
    assert parse_decimal("123.4500", 4) == Decimal("123.4500")