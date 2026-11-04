"""Ask order-service to empty an account's open orders before it is closed.

user-service does not own ``orders.state`` and must not write that table by hand: a
row marked cancelled while the matching engine still holds the order is worse than
no cancellation at all. The deletion path therefore goes through order-service's
internal cancel route and refuses to close the account if anything is left live.
"""

from __future__ import annotations

import logging
from uuid import UUID

import httpx

logger = logging.getLogger(__name__)


class OrderCancellationError(RuntimeError):
    """One or more resting orders could not be taken out of the book."""


def cancel_open_orders(*, base_url: str, service_token: str, user_id: UUID, timeout: float) -> int:
    """Cancel every live order for ``user_id``; return how many left the book.

    Raises ``OrderCancellationError`` on a transport failure or if order-service
    reports any order it could not cancel. The caller keeps the account open in that
    case so the request can be retried against an unchanged account.
    """
    url = f"{base_url.rstrip('/')}/api/orders/internal/cancel-open"
    try:
        response = httpx.post(
            url,
            json={"user_id": str(user_id)},
            headers={"X-Internal-Service-Token": service_token},
            timeout=timeout,
        )
    except httpx.HTTPError as error:
        raise OrderCancellationError(f"order-service is unreachable: {error}") from error

    if response.status_code != 200:
        raise OrderCancellationError(
            f"order-service refused the cancellation ({response.status_code})"
        )

    try:
        body = response.json()
    except ValueError as error:
        raise OrderCancellationError("order-service returned an unreadable response") from error

    cancelled = body.get("cancelled") or []
    failed = body.get("failed") or []
    if failed:
        first = failed[0]
        reason = first.get("message") or first.get("code") or "unknown error"
        raise OrderCancellationError(
            f"{len(failed)} open order(s) could not be cancelled, starting with "
            f"{first.get('order_id')}: {reason}"
        )
    return len(cancelled)
