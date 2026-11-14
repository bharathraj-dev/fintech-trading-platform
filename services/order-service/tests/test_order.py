from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4
import pytest
from fastapi import HTTPException

from app.routes import require_internal_service
from app.schemas import OrderCreateRequest


def test_cancel_open_orders_route_is_service_token_only():
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(order_service_token="service-token"))
    )

    with pytest.raises(HTTPException) as caught:
        require_internal_service(request, None)
    assert caught.value.status_code == 401

    with pytest.raises(HTTPException):
        require_internal_service(request, "wrong-token")

    # The right token passes; the dependency returns None rather than raising.
    assert require_internal_service(request, "service-token") is None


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


def _instrument():
    return SimpleNamespace(
        price_increment=Decimal("0.01"),
        quantity_increment=Decimal("0.001"),
        minimum_order_quantity=Decimal("0.001"),
        maximum_order_quantity=Decimal("10000"),
    )


def test_increment_validation_accepts_aligned_order():
    from app.routes import _validate_against_instrument

    _validate_against_instrument(_instrument(), Decimal("1.500"), [Decimal("50000.01")])


@pytest.mark.parametrize(
    ("quantity", "price", "code"),
    [
        (Decimal("1.5005"), Decimal("50000.00"), "QUANTITY_INCREMENT"),
        (Decimal("1.500"), Decimal("50000.005"), "PRICE_INCREMENT"),
        (Decimal("0.0001"), Decimal("50000.00"), "QUANTITY_BELOW_MINIMUM"),
        (Decimal("20000"), Decimal("50000.00"), "QUANTITY_ABOVE_MAXIMUM"),
    ],
)
def test_increment_validation_rejects_unaligned_order(quantity, price, code):
    from app.routes import _validate_against_instrument

    with pytest.raises(HTTPException) as caught:
        _validate_against_instrument(_instrument(), quantity, [price])

    assert caught.value.status_code == 400
    assert caught.value.detail["code"] == code
