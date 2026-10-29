from decimal import Decimal
from uuid import uuid4
import importlib
import pytest

order_schemas = importlib.import_module("services.order-service.app.schemas")
OrderCreateRequest = order_schemas.OrderCreateRequest


def test_order_submission_validation():
    inst_id = uuid4()
    order = OrderCreateRequest(
        instrument_id=inst_id,
        side="buy",
        type="limit",
        quantity=Decimal("2.5"),
        limit_price=Decimal("45000.00"),
    )
    assert order.quantity == Decimal("2.5")
    assert order.limit_price == Decimal("45000.00")

    with pytest.raises(ValueError):
        OrderCreateRequest(
            instrument_id=inst_id,
            side="buy",
            type="limit",
            quantity=Decimal("1.0"),
            limit_price=None,
        )


def test_order_negative_quantity_rejected():
    inst_id = uuid4()
    with pytest.raises(ValueError):
        OrderCreateRequest(
            instrument_id=inst_id,
            side="sell",
            type="market",
            quantity=Decimal("-1.0"),
        )
