from decimal import Decimal
from uuid import uuid4
import importlib
import pytest

ledger_schemas = importlib.import_module("services.ledger-service.app.schemas")
LedgerEntryItem = ledger_schemas.LedgerEntryItem
PostTransactionRequest = ledger_schemas.PostTransactionRequest


def test_balanced_ledger_entry():
    acc_client = uuid4()
    acc_clearing = uuid4()

    tx = PostTransactionRequest(
        reference_type="trade_execution",
        reference_id="fill_999",
        entries=[
            LedgerEntryItem(
                ledger_account_id=acc_client,
                asset="USD",
                amount=Decimal("5000.00"),
                direction="debit",
            ),
            LedgerEntryItem(
                ledger_account_id=acc_clearing,
                asset="USD",
                amount=Decimal("5000.00"),
                direction="credit",
            ),
        ],
    )
    assert len(tx.entries) == 2


def test_unbalanced_ledger_entry_fails():
    acc_client = uuid4()
    acc_clearing = uuid4()

    with pytest.raises(ValueError) as excinfo:
        PostTransactionRequest(
            reference_type="trade_execution",
            reference_id="fill_999",
            entries=[
                LedgerEntryItem(
                    ledger_account_id=acc_client,
                    asset="USD",
                    amount=Decimal("5000.00"),
                    direction="debit",
                ),
                LedgerEntryItem(
                    ledger_account_id=acc_clearing,
                    asset="USD",
                    amount=Decimal("4999.00"),
                    direction="credit",
                ),
            ],
        )
    assert "Double entry violation" in str(excinfo.value)
