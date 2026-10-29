from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LedgerAccountCreateRequest(BaseModel):
    account_code: str = Field(min_length=3, max_length=64)
    asset: str = Field(min_length=2, max_length=16)
    account_type: str = Field(min_length=3, max_length=24)


class LedgerAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    account_code: str
    asset: str
    account_type: str
    created_at: datetime


class LedgerEntryItem(BaseModel):
    ledger_account_id: UUID
    asset: str = Field(min_length=2, max_length=16)
    amount: Decimal = Field(gt=0)
    direction: Literal["debit", "credit"]


class PostTransactionRequest(BaseModel):
    transaction_id: UUID | None = None
    reference_type: str = Field(min_length=2, max_length=32)
    reference_id: str = Field(min_length=1, max_length=128)
    correlation_id: str | None = Field(default=None, max_length=128)
    entries: list[LedgerEntryItem] = Field(min_length=2)

    @model_validator(mode="after")
    def validate_double_entry_balance(self):
        totals: dict[str, dict[str, Decimal]] = {}
        for entry in self.entries:
            asset = entry.asset.upper()
            if asset not in totals:
                totals[asset] = {"debit": Decimal("0"), "credit": Decimal("0")}
            totals[asset][entry.direction] += entry.amount

        for asset, counts in totals.items():
            if counts["debit"] != counts["credit"]:
                raise ValueError(
                    f"Double entry violation for asset {asset}: debits ({counts['debit']}) != credits ({counts['credit']})"
                )
        return self


class LedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    transaction_id: UUID
    ledger_account_id: UUID
    amount: Decimal
    direction: str
    reference_type: str
    reference_id: str
    correlation_id: str | None = None
    created_at: datetime


class PostTransactionResponse(BaseModel):
    transaction_id: UUID
    reference_type: str
    reference_id: str
    entries_count: int
    posted_at: datetime


class LedgerAuditResponse(BaseModel):
    status: str
    total_entries: int
    unbalanced_transactions_count: int
    verified_at: datetime
