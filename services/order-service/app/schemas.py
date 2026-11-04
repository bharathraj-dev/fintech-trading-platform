from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class OrderCreateRequest(BaseModel):
    instrument_id: UUID
    side: Literal["buy", "sell", "BUY", "SELL"]
    type: Literal["limit", "market", "stop_limit", "LIMIT", "MARKET", "STOP_LIMIT"]
    time_in_force: Literal["GTC", "IOC", "FOK", "DAY"] = "GTC"
    quantity: Decimal = Field(gt=0)
    limit_price: Decimal | None = Field(default=None, gt=0)
    stop_price: Decimal | None = Field(default=None, gt=0)
    price_protection_price: Decimal | None = Field(default=None, gt=0)
    client_order_id: str | None = Field(default=None, max_length=128)
    idempotency_key: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def validate_order(self):
        normalized_type = self.type.lower()
        if normalized_type == "limit" and self.limit_price is None:
            raise ValueError("LIMIT orders require a limit_price")
        if normalized_type == "stop_limit" and (self.limit_price is None or self.stop_price is None):
            raise ValueError("STOP_LIMIT orders require both limit_price and stop_price")
        return self


class OrderAmendRequest(BaseModel):
    """An amendment only states what changes; everything else is carried over.

    Re-sending the untouched fields would let a client silently rewrite the side or
    the order type of a live order, neither of which an exchange can honour without
    cancelling it first.
    """

    quantity: Decimal = Field(gt=0)
    limit_price: Decimal | None = Field(default=None, gt=0)
    stop_price: Decimal | None = Field(default=None, gt=0)
    time_in_force: Literal["GTC", "IOC", "FOK", "DAY", "gtc", "ioc", "fok", "day"] | None = None
    idempotency_key: str | None = Field(default=None, max_length=255)


class ExecutionFillResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    execution_id: UUID
    order_id: UUID
    quantity: Decimal
    price: Decimal
    fee: Decimal
    fee_asset: str | None = None
    executed_at: datetime


class OrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    user_id: UUID
    instrument_id: UUID
    client_order_id: str
    side: str
    order_type: str
    time_in_force: str
    quantity: Decimal
    limit_price: Decimal | None = None
    stop_price: Decimal | None = None
    price_protection_price: Decimal | None = None
    state: str
    risk_decision_id: UUID | None = None
    wallet_reservation_id: UUID | None = None
    replaces_order_id: UUID | None = None
    revision: int = 1
    correlation_id: str | None = None
    created_at: datetime
    updated_at: datetime
    executed_quantity: Decimal = Decimal("0")
    remaining_quantity: Decimal = Decimal("0")
    average_execution_price: Decimal | None = None
    fills: list[ExecutionFillResponse] = []


class OrderCancelResponse(BaseModel):
    order_id: UUID
    state: str
    correlation_id: str | None = None
    message: str


class OpenOrdersCancelRequest(BaseModel):
    """Internal: the account is closing, so every resting order has to leave the book."""

    user_id: UUID


class OpenOrderCancelFailure(BaseModel):
    order_id: UUID
    code: str
    message: str


class OpenOrdersCancelResponse(BaseModel):
    user_id: UUID
    cancelled: list[UUID] = []
    failed: list[OpenOrderCancelFailure] = []
