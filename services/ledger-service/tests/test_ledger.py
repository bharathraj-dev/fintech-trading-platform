from decimal import Decimal
from uuid import uuid4
import pytest
from app.schemas import LedgerEntryItem, PostTransactionRequest


def test_balanced_transaction_validation():
    acc1 = uuid4()
    acc2 = uuid4()
    req = PostTransactionRequest(
        reference_type="trade_settlement",
        reference_id="fill_123",
        entries=[
            LedgerEntryItem(
                ledger_account_id=acc1,
                asset="USD",
                amount=Decimal("100.00"),
                direction="debit",
            ),
            LedgerEntryItem(
                ledger_account_id=acc2,
                asset="USD",
                amount=Decimal("100.00"),
                direction="credit",
            ),
        ],
    )
    assert len(req.entries) == 2


def test_unbalanced_transaction_rejected():
    acc1 = uuid4()
    acc2 = uuid4()
    with pytest.raises(ValueError) as exc:
        PostTransactionRequest(
            reference_type="trade_settlement",
            reference_id="fill_123",
            entries=[
                LedgerEntryItem(
                    ledger_account_id=acc1,
                    asset="USD",
                    amount=Decimal("100.00"),
                    direction="debit",
                ),
                LedgerEntryItem(
                    ledger_account_id=acc2,
                    asset="USD",
                    amount=Decimal("50.00"),
                    direction="credit",
                ),
            ],
        )
    assert "Double entry violation" in str(exc.value)
