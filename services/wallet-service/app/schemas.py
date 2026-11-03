from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class BalanceResponse(BaseModel):
    account_id: UUID
    asset: str
    available: Decimal
    locked: Decimal
    total: Decimal
    updated_at: datetime

    @field_validator("available", "locked", "total")
    @classmethod
    def validate_non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("Balance values must be non-negative")
        return v


class InternalHoldingResponse(BaseModel):
    user_id: UUID
    asset: str
    available: Decimal
    locked: Decimal
    total: Decimal


class InternalHoldingsResponse(BaseModel):
    holdings: list[InternalHoldingResponse]


class ReserveBalanceRequest(BaseModel):
    reservation_id: UUID
    account_id: UUID
    asset: str
    amount: Decimal = Field(gt=0)
    reason: str = Field(min_length=1, max_length=255)
    idempotency_key: str = Field(min_length=1, max_length=255)
    correlation_id: str | None = None


class ReserveBalanceResponse(BaseModel):
    reservation_id: UUID
    state: str
    balance: BalanceResponse | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    correlation_id: str | None = None
    processed_at: datetime


class CommitReservationRequest(BaseModel):
    reservation_id: UUID
    debit_account_id: UUID
    debit_asset: str
    debit_amount: Decimal = Field(gt=0)
    credit_account_id: UUID
    credit_asset: str
    credit_amount: Decimal = Field(gt=0)
    fee_amount: Decimal = Field(ge=0)
    fee_asset: str | None = None
    idempotency_key: str = Field(min_length=1, max_length=255)
    correlation_id: str | None = None


class ReleaseReservationRequest(BaseModel):
    reservation_id: UUID
    account_id: UUID
    idempotency_key: str = Field(min_length=1, max_length=255)
    correlation_id: str | None = None


class WalletOperationResponse(BaseModel):
    reservation_id: UUID
    state: str
    balances: list[BalanceResponse] = []
    failure_code: str | None = None
    failure_message: str | None = None
    correlation_id: str | None = None
    processed_at: datetime


class GetBalancesRequest(BaseModel):
    account_id: UUID
    assets: list[str] = []
    correlation_id: str | None = None


class GetBalancesResponse(BaseModel):
    balances: list[BalanceResponse]
    correlation_id: str | None = None


class OrderReservationRequest(BaseModel):
    order_id: UUID
    account_id: UUID
    side: Literal["buy", "sell"]
    base_asset: str = Field(min_length=2, max_length=16)
    quote_asset: str = Field(min_length=2, max_length=16)
    quantity: Decimal = Field(gt=0)
    reservation_price: Decimal | None = Field(default=None, gt=0)
    idempotency_key: str = Field(min_length=1, max_length=255)
    correlation_id: str | None = None

    @model_validator(mode="after")
    def validate_reservation_price(self):
        if self.side == "buy" and self.reservation_price is None:
            raise ValueError("BUY reservations require a positive price protection value")
        if self.side == "sell" and self.reservation_price is not None:
            raise ValueError("SELL reservations reserve base quantity and do not accept a reservation price")
        if not self.quantity.is_finite() or (self.reservation_price is not None and not self.reservation_price.is_finite()):
            raise ValueError("Reservation values must be finite decimals")
        return self


class OrderReservationResponse(BaseModel):
    reservation_id: UUID
    order_id: UUID
    account_id: UUID
    wallet_account_id: UUID
    asset: str
    original_amount: Decimal
    remaining_amount: Decimal
    original_quantity: Decimal
    remaining_quantity: Decimal
    state: str
    replayed: bool = False
    correlation_id: str | None = None


class AdjustOrderReservationRequest(BaseModel):
    account_id: UUID
    # The order that now owns the lock. Re-pointing it keeps wallet_reservations.order_id
    # honest: after an amend there is exactly one live order holding the funds.
    order_id: UUID | None = None
    quantity: Decimal = Field(gt=0)
    reservation_price: Decimal | None = Field(default=None, gt=0)
    idempotency_key: str = Field(min_length=1, max_length=255)
    correlation_id: str | None = None

    @model_validator(mode="after")
    def validate_values(self):
        if not self.quantity.is_finite() or (self.reservation_price is not None and not self.reservation_price.is_finite()):
            raise ValueError("Amendment values must be finite decimals")
        return self


class AdjustOrderReservationResponse(OrderReservationResponse):
    # Positive moved more money into the lock, negative refunded the excess.
    delta_amount: Decimal
    balance: BalanceResponse


class ConsumeReservationRequest(BaseModel):
    execution_id: UUID
    executed_quantity: Decimal = Field(gt=0)
    execution_price: Decimal = Field(gt=0)
    fee_amount: Decimal = Field(default=Decimal("0"), ge=0)
    fee_asset: str | None = None
    correlation_id: str | None = None

    @field_validator("executed_quantity", "execution_price", "fee_amount")
    @classmethod
    def validate_finite_values(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("Execution values must be finite decimals")
        return value


class ConsumeReservationResponse(BaseModel):
    reservation_id: UUID
    execution_id: UUID
    account_id: UUID
    side: str
    executed_quantity: Decimal
    consumed_reserved_amount: Decimal
    settled_quote_amount: Decimal
    remaining_amount: Decimal
    remaining_quantity: Decimal
    state: str
    balances: list[BalanceResponse]
    replayed: bool = False
    correlation_id: str | None = None


class ReleaseOrderReservationRequest(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=255)
    correlation_id: str | None = None


class ReleaseOrderReservationResponse(BaseModel):
    reservation_id: UUID
    account_id: UUID
    released_amount: Decimal
    state: str
    balance: BalanceResponse
    replayed: bool = False
    correlation_id: str | None = None


class FundingRequest(BaseModel):
    asset: str = Field(min_length=1, max_length=16)
    amount: Decimal = Field(gt=0)
    reference: str | None = Field(default=None, max_length=128)
    idempotency_key: str = Field(min_length=1, max_length=255)
    correlation_id: str | None = None

    @field_validator("amount")
    @classmethod
    def validate_finite_amount(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("Amount must be a finite decimal")
        return value


class DepositRequest(FundingRequest):
    pass


class WithdrawalRequest(FundingRequest):
    pass


class AdminCreditRequest(FundingRequest):
    user_id: UUID


class FundingOperationResponse(BaseModel):
    transaction_id: UUID
    user_id: UUID
    wallet_account_id: UUID
    asset: str
    direction: str
    amount: Decimal
    reference: str | None = None
    status: str
    balance: BalanceResponse
    ledger_transaction_id: UUID
    correlation_id: str | None = None
    replayed: bool = False
    processed_at: datetime


class FundingTransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    wallet_account_id: UUID
    asset: str
    direction: str
    amount: Decimal
    reference: str | None = None
    status: str
    ledger_transaction_id: UUID
    correlation_id: str | None = None
    created_at: datetime


class FundingHistoryResponse(BaseModel):
    transactions: list[FundingTransactionResponse]
    correlation_id: str | None = None


class WithdrawalDecisionRequest(BaseModel):
    note: str | None = Field(default=None, max_length=255)

    @field_validator("note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class WithdrawalReviewItem(BaseModel):
    transaction_id: UUID
    user_id: UUID
    username: str
    email: str
    asset: str
    amount: Decimal
    reference: str | None = None
    status: str
    correlation_id: str | None = None
    created_at: datetime
    reviewed_at: datetime | None = None
    reviewer_note: str | None = None


class WithdrawalReviewResponse(BaseModel):
    withdrawals: list[WithdrawalReviewItem]
