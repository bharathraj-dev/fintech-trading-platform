"""Turn audit rows into user-facing notifications.

Notifications are derived, not stored. Every user-facing action already writes an
append-only audit row in the same transaction as the change, with the acting user on
``actor_user_id``. A second table would duplicate that state and create a delivery
problem: a notifier that writes after the commit can lose an event that the audit log
already has.

Only whitelisted event types are exposed. The audit log also carries internal
reconciliation and risk rows; replaying all of them would turn the notification centre
into a debug console.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

#: Events the acting user should see. Withdrawal decisions are handled separately:
#: the actor is the operator, and the subject is named in the metadata.
USER_EVENT_TYPES = frozenset(
    {
        "order.submitted",
        "order.rejected",
        "order.amended",
        "order.cancelled",
        "order.expired",
        "wallet.deposit",
        "wallet.withdrawal",
        "wallet.withdrawal_held",
        "wallet.fill_settled",
        "kyc_submission",
        "kyc_review",
    }
)

#: Decisions written by an operator. These are included when the event's
#: ``subject_user_id`` is the caller, not when the caller is the actor.
SUBJECT_EVENT_TYPES = frozenset({"wallet.withdrawal_approved", "wallet.withdrawal_rejected"})


@dataclass(frozen=True)
class Notification:
    event_type: str
    title: str
    message: str
    result: str
    resource_type: str | None
    resource_id: str | None
    created_at: datetime


def _value(metadata: dict[str, Any] | None, key: str) -> str | None:
    if not metadata:
        return None
    value = metadata.get(key)
    if value is None or isinstance(value, (dict, list)):
        return None
    return str(value)


def _amount(metadata: dict[str, Any] | None) -> str | None:
    amount = _value(metadata, "amount")
    asset = _value(metadata, "asset")
    if amount is None:
        return None
    return f"{amount} {asset}" if asset else amount


def build_notification(
    event_type: str,
    *,
    metadata: dict[str, Any] | None,
    result: str,
    resource_type: str | None,
    resource_id: str | None,
    created_at: datetime,
) -> Notification | None:
    """Map one audit row, or return ``None`` when it is not for the user."""
    title: str
    message: str

    if event_type == "order.submitted":
        side = (_value(metadata, "side") or "order").lower()
        quantity = _value(metadata, "quantity")
        title = "Order accepted"
        message = f"A {side} order{f' for {quantity}' if quantity else ''} was accepted."
    elif event_type == "order.rejected":
        reason = _value(metadata, "reason") or _value(metadata, "reason_code") or "the venue rejected it"
        title = "Order rejected"
        message = f"Your order was rejected: {reason.replace('_', ' ')}."
    elif event_type == "order.amended":
        title = "Order amended"
        message = "Your replacement order was accepted."
    elif event_type == "order.cancelled":
        title = "Order cancelled"
        message = "Your order was cancelled."
    elif event_type == "order.expired":
        title = "Order expired"
        message = "Your order expired before it could fill."
    elif event_type == "wallet.deposit":
        title = "Deposit completed"
        message = f"{_amount(metadata) or 'Your deposit'} is now available."
    elif event_type == "wallet.withdrawal":
        title = "Withdrawal completed"
        message = f"{_amount(metadata) or 'Your withdrawal'} was paid out."
    elif event_type == "wallet.withdrawal_held":
        title = "Withdrawal under review"
        message = f"{_amount(metadata) or 'Your withdrawal'} is waiting for an operator."
    elif event_type in SUBJECT_EVENT_TYPES:
        approved = event_type.endswith("approved")
        title = "Withdrawal approved" if approved else "Withdrawal rejected"
        message = (
            f"{_amount(metadata) or 'Your withdrawal'} was approved."
            if approved
            else f"{_amount(metadata) or 'Your withdrawal'} was rejected and the hold released."
        )
        note = _value(metadata, "note")
        if note:
            message = f"{message} Note: {note}"
    elif event_type == "wallet.fill_settled":
        side = (_value(metadata, "side") or "").lower()
        quantity = _value(metadata, "executed_quantity")
        price = _value(metadata, "execution_price")
        title = "Order filled"
        parts = [part for part in (side, quantity, f"at {price}" if price else None) if part]
        message = f"Fill settled: {' '.join(parts)}." if parts else "A fill was settled."
    elif event_type == "kyc_submission":
        title = "Identity submitted"
        message = "Your identity documents are queued for review."
    elif event_type == "kyc_review":
        decision = _value(metadata, "decision") or "reviewed"
        title = "Identity verification"
        message = f"Your identity verification was {decision}."
        note = _value(metadata, "reviewer_note")
        if note:
            message = f"{message} Note: {note}"
    else:
        return None

    return Notification(
        event_type=event_type,
        title=title,
        message=message,
        result=result,
        resource_type=resource_type,
        resource_id=resource_id,
        created_at=created_at,
    )
