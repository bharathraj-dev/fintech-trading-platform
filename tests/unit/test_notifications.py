"""Notifications are a view over audit rows, so the mapping is the whole feature.

The audit log is already written in the same transaction as the change and already
names the acting user. These tests pin the boundary that keeps internal reconciliation
rows out of a trader's feed and the wording that makes a row readable.
"""

from datetime import datetime, timezone

from common.notifications import (
    SUBJECT_EVENT_TYPES,
    USER_EVENT_TYPES,
    build_notification,
)

NOW = datetime(2026, 11, 4, 12, 0, tzinfo=timezone.utc)


def _build(event_type: str, metadata=None, result: str = "success"):
    return build_notification(
        event_type,
        metadata=metadata,
        result=result,
        resource_type="order",
        resource_id="order-1",
        created_at=NOW,
    )


def test_an_accepted_order_names_the_side_and_quantity():
    notification = _build(
        "order.submitted",
        {"side": "BUY", "quantity": "1.50000000", "instrument_id": "abc"},
    )

    assert notification is not None
    assert notification.title == "Order accepted"
    assert "buy" in notification.message
    assert "1.50000000" in notification.message
    assert notification.resource_id == "order-1"


def test_a_rejection_reason_is_made_readable():
    notification = _build("order.rejected", {"reason": "insufficient_funds"}, result="failure")

    assert notification is not None
    assert "insufficient funds" in notification.message


def test_a_deposit_names_the_amount_and_asset():
    notification = _build("wallet.deposit", {"amount": "1000", "asset": "USD"})

    assert notification is not None
    assert "1000 USD" in notification.message


def test_a_held_withdrawal_says_it_is_under_review():
    notification = _build("wallet.withdrawal_held", {"amount": "500", "asset": "USD"})

    assert notification is not None
    assert notification.title == "Withdrawal under review"
    assert "500 USD" in notification.message


def test_an_operator_decision_is_for_the_subject():
    notification = _build(
        "wallet.withdrawal_rejected",
        {"amount": "500", "asset": "USD", "note": "address mismatch"},
        result="denied",
    )

    assert notification is not None
    assert notification.title == "Withdrawal rejected"
    assert "released" in notification.message
    assert "address mismatch" in notification.message
    assert notification.result == "denied"


def test_a_settled_fill_names_side_quantity_and_price():
    notification = _build(
        "wallet.fill_settled",
        {"side": "SELL", "executed_quantity": "2", "execution_price": "101.25"},
    )

    assert notification is not None
    assert notification.title == "Order filled"
    assert "sell 2 at 101.25" in notification.message


def test_a_kyc_decision_carries_the_reviewer_note():
    notification = _build(
        "kyc_review",
        {"decision": "rejected", "reviewer_note": "document expired"},
    )

    assert notification is not None
    assert "rejected" in notification.message
    assert "document expired" in notification.message


def test_internal_events_are_not_exposed():
    assert _build("risk.order_check", {"reason": "margin"}) is None
    assert _build("wallet.reservation_adjusted", {}) is None
    assert "risk.order_check" not in USER_EVENT_TYPES
    assert "wallet.withdrawal_approved" in SUBJECT_EVENT_TYPES


def test_metadata_values_that_are_not_scalars_are_ignored():
    notification = _build("wallet.deposit", {"amount": {"nested": "1"}, "asset": ["USD"]})

    assert notification is not None
    assert notification.message == "Your deposit is now available."
