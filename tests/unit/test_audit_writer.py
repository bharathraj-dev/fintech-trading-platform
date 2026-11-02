"""The audit writer is the one place a money path records what it did.

These are pure unit tests: no database, because the writer's job is to build the row
and hand it to the caller's session so it commits with the change it describes.
"""

from typing import Any
from uuid import uuid4

import pytest

from common.audit import record_audit
from database.models import AuditEvent


class _Session:
    def __init__(self):
        self.added: list[object] = []

    def add(self, instance):
        self.added.append(instance)


def _session() -> Any:
    """Typed Any so the double can stand in for a Session without widening the real API."""
    return _Session()


def test_record_audit_builds_an_event_for_the_callers_session():
    session = _session()
    actor = uuid4()
    resource = uuid4()

    event = record_audit(
        session,
        "wallet.withdrawal_approved",
        actor_user_id=actor,
        resource_type="wallet_funding_transaction",
        resource_id=resource,
        correlation_id="corr-1",
        metadata={"amount": "120.00"},
    )

    assert session.added == [event]
    assert isinstance(event, AuditEvent)
    assert event.event_type == "wallet.withdrawal_approved"
    assert event.actor_user_id == actor
    assert event.resource_id == str(resource)
    assert event.result == "success"
    assert event.metadata_json == {"amount": "120.00"}


def test_record_audit_accepts_a_system_actor_and_an_explicit_result():
    event = record_audit(_session(), "order.rejected", result="failure")

    assert event.actor_user_id is None
    assert event.result == "failure"
    assert event.resource_id is None


def test_record_audit_refuses_an_unknown_result():
    with pytest.raises(ValueError, match="Unsupported audit result"):
        record_audit(_session(), "wallet.deposit", result="ok")
