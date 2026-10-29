"""One audit writer for every service that moves money.

The row is added to the caller's session rather than committed on its own, so the
record and the change it describes share a transaction: a rolled-back transfer
cannot leave a success event behind, and a committed one is never missing from the
log.

Event names are ``<domain>.<action>`` so the log can be filtered by area - order,
wallet, ledger - without knowing which service wrote the row. ``result`` is
``success``, ``failure`` or ``denied``: a rejected withdrawal is denied, not failed,
because nothing broke.
"""

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from database.models import AuditEvent

RESULTS = frozenset({"success", "failure", "denied"})


def record_audit(
    session: Session,
    event_type: str,
    *,
    actor_user_id: UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | UUID | None = None,
    correlation_id: str | None = None,
    result: str = "success",
    metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    if result not in RESULTS:
        raise ValueError(f"Unsupported audit result {result}")
    event = AuditEvent(
        id=uuid4(),
        event_type=event_type,
        actor_user_id=actor_user_id,
        resource_type=resource_type,
        resource_id=None if resource_id is None else str(resource_id),
        correlation_id=correlation_id,
        result=result,
        metadata_json=metadata,
    )
    session.add(event)
    return event
