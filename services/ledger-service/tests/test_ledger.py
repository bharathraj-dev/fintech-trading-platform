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


def _payload(acc1, acc2, amount="100.00"):
    return PostTransactionRequest(
        reference_type="trade_settlement",
        reference_id="fill_123",
        entries=[
            LedgerEntryItem(
                ledger_account_id=acc1,
                asset="USD",
                amount=Decimal(amount),
                direction="debit",
            ),
            LedgerEntryItem(
                ledger_account_id=acc2,
                asset="USD",
                amount=Decimal(amount),
                direction="credit",
            ),
        ],
    )


def test_replay_with_the_same_body_matches_regardless_of_order_or_scale():
    from app.routes import _replay_matches
    from types import SimpleNamespace

    acc1, acc2 = uuid4(), uuid4()
    existing = [
        SimpleNamespace(
            ledger_account_id=acc2,
            amount=Decimal("100"),
            direction="credit",
            reference_type="trade_settlement",
            reference_id="fill_123",
        ),
        SimpleNamespace(
            ledger_account_id=acc1,
            amount=Decimal("100.000"),
            direction="debit",
            reference_type="trade_settlement",
            reference_id="fill_123",
        ),
    ]

    assert _replay_matches(existing, _payload(acc1, acc2)) is True


def test_replay_with_a_different_body_is_rejected():
    from app.routes import _replay_matches
    from types import SimpleNamespace

    acc1, acc2 = uuid4(), uuid4()
    existing = [
        SimpleNamespace(
            ledger_account_id=acc1,
            amount=Decimal("100.00"),
            direction="debit",
            reference_type="trade_settlement",
            reference_id="fill_123",
        ),
        SimpleNamespace(
            ledger_account_id=acc2,
            amount=Decimal("100.00"),
            direction="credit",
            reference_type="trade_settlement",
            reference_id="fill_123",
        ),
    ]

    assert _replay_matches(existing, _payload(acc1, acc2, amount="50.00")) is False
