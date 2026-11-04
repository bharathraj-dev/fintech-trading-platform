"""The internal cancel-all used when an account is deleted.

An account that closes with a live order leaves a fill heading for a user who can no
longer sign in, so the route has to empty the book before user-service erases the
identity. These tests drive the route against a real database with the matching and
wallet calls replaced, which is the only part that needs a live stack.
"""

import os
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from database.models import AuditEvent, Execution, Instrument, Order, User

from app.grpc_client import ServiceCallError
from app.routes import cancel_open_orders
from app.schemas import OpenOrdersCancelRequest

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://fintech_app:local_dev_only_password@localhost:5432/fintech",
)

engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db_session():
    try:
        with engine.connect() as probe:
            probe.execute(text("SELECT 1"))
    except Exception as error:  # pragma: no cover - depends on the local environment
        pytest.skip(f"Needs a migrated PostgreSQL at {TEST_DB_URL}: {error}")

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


class FakeClient:
    """Records the engine/ledger calls and can be told to fail one order."""

    def __init__(self, failing_order_id=None):
        self.failing_order_id = failing_order_id
        self.cancelled = []
        self.released = []

    def cancel_matching_order(self, *, order_id, account_id, idempotency_key, correlation_id):
        if order_id == self.failing_order_id:
            raise ServiceCallError(503, "MATCHING_UNAVAILABLE", "matching-engine is unavailable")
        self.cancelled.append(order_id)

    def release_wallet_reservation(self, *, reservation_id, user_id, idempotency_key, correlation_id):
        self.released.append(reservation_id)
        return True


def _account(session):
    user_id = uuid4()
    suffix = user_id.hex[:8]
    session.add(
        User(
            id=user_id,
            username=f"cancel_{suffix}",
            email=f"cancel_{suffix}@example.com",
            status="active",
        )
    )
    instrument_id = uuid4()
    session.add(
        Instrument(
            id=instrument_id,
            symbol=f"CNL{suffix.upper()}",
            base_asset="BTC",
            quote_asset="USD",
            venue="SIMULATED",
            price_increment=Decimal("0.01"),
            quantity_increment=Decimal("0.0001"),
            minimum_order_quantity=Decimal("0.0001"),
            maximum_order_quantity=Decimal("1000"),
        )
    )
    session.flush()
    return user_id, instrument_id


def _order(session, *, user_id, instrument_id, state="accepted", quantity="2"):
    order = Order(
        id=uuid4(),
        user_id=user_id,
        instrument_id=instrument_id,
        client_order_id=uuid4().hex,
        side="buy",
        order_type="limit",
        time_in_force="gtc",
        quantity=Decimal(quantity),
        limit_price=Decimal("100.00"),
        state=state,
    )
    session.add(order)
    session.flush()
    return order


def test_it_cancels_every_live_order_and_leaves_the_rest_alone(db_session):
    user_id, instrument_id = _account(db_session)
    live = _order(db_session, user_id=user_id, instrument_id=instrument_id)
    partially_filled = _order(
        db_session, user_id=user_id, instrument_id=instrument_id, state="partially_filled"
    )
    done = _order(db_session, user_id=user_id, instrument_id=instrument_id, state="filled")
    rejected = _order(db_session, user_id=user_id, instrument_id=instrument_id, state="rejected")
    db_session.commit()

    client = FakeClient()
    result = cancel_open_orders(
        OpenOrdersCancelRequest(user_id=user_id),
        session=db_session,
        client=client,
        _=None,
    )

    assert sorted(result.cancelled) == sorted([live.id, partially_filled.id])
    assert result.failed == []
    assert sorted(client.cancelled) == sorted([live.id, partially_filled.id])

    db_session.expire_all()
    assert db_session.get(Order, live.id).state == "cancelled"
    assert db_session.get(Order, partially_filled.id).state == "cancelled"
    assert db_session.get(Order, done.id).state == "filled"
    assert db_session.get(Order, rejected.id).state == "rejected"

    events = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.event_type == "order.cancelled",
            AuditEvent.actor_user_id == user_id,
        )
    ).all()
    assert len(events) == 2


def test_an_order_that_is_already_fully_filled_is_not_cancelled(db_session):
    """The engine fills makers asynchronously, so a row can read `accepted` while a
    fill already exists. Cancelling it would race the reconciler and lose history."""
    user_id, instrument_id = _account(db_session)
    order = _order(db_session, user_id=user_id, instrument_id=instrument_id, quantity="2")
    db_session.add(
        Execution(
            id=uuid4(),
            order_id=order.id,
            quantity=Decimal("2"),
            price=Decimal("100.00"),
            fee=Decimal("0"),
            match_sequence=1,
        )
    )
    db_session.commit()

    client = FakeClient()
    result = cancel_open_orders(
        OpenOrdersCancelRequest(user_id=user_id),
        session=db_session,
        client=client,
        _=None,
    )

    assert result.cancelled == []
    assert result.failed == []
    assert client.cancelled == []
    db_session.expire_all()
    assert db_session.get(Order, order.id).state == "accepted"


def test_a_refused_cancel_is_reported_and_the_order_stays_live(db_session):
    user_id, instrument_id = _account(db_session)
    order = _order(db_session, user_id=user_id, instrument_id=instrument_id)
    db_session.commit()

    client = FakeClient(failing_order_id=order.id)
    result = cancel_open_orders(
        OpenOrdersCancelRequest(user_id=user_id),
        session=db_session,
        client=client,
        _=None,
    )

    assert result.cancelled == []
    assert len(result.failed) == 1
    assert result.failed[0].order_id == order.id
    assert result.failed[0].code == "MATCHING_UNAVAILABLE"
    # The account must stay open in user-service because this row is still matchable.
    db_session.expire_all()
    assert db_session.get(Order, order.id).state == "accepted"


def test_it_only_touches_the_account_being_deleted(db_session):
    first_user, instrument_id = _account(db_session)
    second_user, _ = _account(db_session)
    mine = _order(db_session, user_id=first_user, instrument_id=instrument_id)
    theirs = _order(db_session, user_id=second_user, instrument_id=instrument_id)
    db_session.commit()

    result = cancel_open_orders(
        OpenOrdersCancelRequest(user_id=first_user),
        session=db_session,
        client=FakeClient(),
        _=None,
    )

    assert result.cancelled == [mine.id]
    db_session.expire_all()
    assert db_session.get(Order, theirs.id).state == "accepted"
