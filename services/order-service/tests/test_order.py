from decimal import Decimal
from uuid import uuid4
import pytest
from app.schemas import OrderCreateRequest


def test_order_schema_validation():
    inst_id = uuid4()
    req = OrderCreateRequest(
        instrument_id=inst_id,
        side="buy",
        type="limit",
        quantity=Decimal("1.5"),
        limit_price=Decimal("50000.00"),
    )
    assert req.side == "buy"
    assert req.type == "limit"
    assert req.quantity == Decimal("1.5")


def test_order_schema_invalid_limit_missing_price():
    inst_id = uuid4()
    with pytest.raises(ValueError):
        OrderCreateRequest(
            instrument_id=inst_id,
            side="buy",
            type="limit",
            quantity=Decimal("1.0"),
            limit_price=None,
        )


def test_order_schema_market_order():
    inst_id = uuid4()
    req = OrderCreateRequest(
        instrument_id=inst_id,
        side="sell",
        type="market",
        quantity=Decimal("0.5"),
    )
    assert req.type == "market"
