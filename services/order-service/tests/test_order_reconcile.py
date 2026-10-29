"""The order reconciler against a real database.

The pass exists because the engine moves orders to terminal states nobody writes back:
a DAY order expires, a stop-limit order is refused mid-tick. These tests drive the two
things that must then happen - `orders.state` follows the book, and the wallet
reservation is released - plus the two cases where it must not act yet.
"""

import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import sessionmaker

from database.config import DatabaseSettings
from database.models import (
    AuditEvent,
    Execution,
    Instrument,
    MatchingExecutionEvent,
    MatchingOrder,
    Order,
    SettlementRecord,
    User,
)
from database.session import create_database_engine

from app.reconcile import OrderStateReconciler

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://fintech_app:local_dev_only_password@localhost:5432/fintech",
)


class _WalletClient:
    """Records release calls instead of reaching the wallet service."""

    def __init__(self, release_ok: bool = True) -> None:
        self.release_ok = release_ok
        self.released: list = []

    def release_wallet_reservation(self, *, reservation_id, user_id, idempotency_key, correlation_id=None):
        self.released.append((reservation_id, idempotency_key))
        return self.release_ok


@pytest.fixture(scope="module")
def session_factory():
    try:
        engine = create_database_engine(DatabaseSettings(database_url=TEST_DB_URL))
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as error:  # pragma: no cover - depends on the environment
        pytest.skip(f"PostgreSQL is not reachable: {error}")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    engine.dispose()


@pytest.fixture
def book(session_factory):
    """A user, an instrument, and a teardown that leaves the shared dev DB clean."""
    user_id, instrument_id = uuid4(), uuid4()
    with session_factory() as session, session.begin():
        session.add(
            User(
                id=user_id,
                username=f"recon_{uuid4().hex[:10]}",
                email=f"recon-{uuid4().hex[:10]}@example.com",
                status="active",
            )
        )
        session.flush()
        session.add(
            Instrument(
                id=instrument_id,
                symbol=f"R{uuid4().hex[:8].upper()}",
                base_asset="SIM",
                quote_asset="USD",
                venue="SIMULATED",
                price_increment=Decimal("0.01"),
                quantity_increment=Decimal("0.01"),
                minimum_order_quantity=Decimal("0.01"),
                maximum_order_quantity=Decimal("1000"),
                status="active",
            )
        )

    created_orders: list = []
    try:
        yield user_id, instrument_id, created_orders
    finally:
        with session_factory() as session, session.begin():
            if created_orders:
                session.execute(delete(SettlementRecord).where(SettlementRecord.order_id.in_(created_orders)))
                session.execute(delete(Execution).where(Execution.order_id.in_(created_orders)))
                session.execute(delete(MatchingExecutionEvent).where(MatchingExecutionEvent.order_id.in_(created_orders)))
                session.execute(delete(MatchingOrder).where(MatchingOrder.order_id.in_(created_orders)))
                # Audit rows stay: `audit_events` is append-only by trigger, and a
                # compliance log that a test can erase is not a compliance log.
                session.execute(delete(Order).where(Order.id.in_(created_orders)))
            session.execute(delete(Instrument).where(Instrument.id == instrument_id))
            pinned = session.scalar(
                select(func.count()).select_from(AuditEvent).where(AuditEvent.actor_user_id == user_id)
            )
            if not pinned:
                # A user with audit history keeps its row: the log holds a foreign key
                # to the actor, so the identity stays resolvable after the test.
                session.execute(delete(User).where(User.id == user_id))


def _order_with_engine_state(session_factory, book, engine_state: str, *, order_state: str = "accepted", reservation=True):
    user_id, instrument_id, created_orders = book
    order_id = uuid4()
    created_orders.append(order_id)
    now = datetime.now(timezone.utc)
    with session_factory() as session, session.begin():
        session.add(
            Order(
                id=order_id,
                user_id=user_id,
                instrument_id=instrument_id,
                client_order_id=f"recon-{order_id.hex[:8]}",
                side="buy",
                order_type="limit",
                time_in_force="day",
                quantity=Decimal("1"),
                limit_price=Decimal("100"),
                state=order_state,
                wallet_reservation_id=uuid4() if reservation else None,
                correlation_id=f"corr_{order_id}",
            )
        )
        session.add(
            MatchingOrder(
                order_id=order_id,
                account_id=user_id,
                client_order_id=f"recon-{order_id.hex[:8]}",
                instrument_id=instrument_id,
                side="buy",
                order_type="limit",
                time_in_force="day",
                quantity=Decimal("1"),
                remaining_quantity=Decimal("0") if engine_state == "expired" else Decimal("1"),
                limit_price=Decimal("100"),
                priority_sequence=Decimal(uuid4().int % 1_000_000_000),
                server_received_at=now,
                expires_at=now + timedelta(days=1),
                state=engine_state,
            )
        )
    return order_id


def _order_state(session_factory, order_id):
    with session_factory() as session:
        return session.get(Order, order_id).state


def _audit_events(session_factory, order_id):
    with session_factory() as session:
        return session.scalars(
            select(AuditEvent).where(AuditEvent.resource_id == str(order_id))
        ).all()


def _released_keys(client, order_id):
    return [key for _, key in client.released if key == f"release_{order_id}"]


def test_an_expired_order_is_closed_and_its_reservation_released(session_factory, book):
    order_id = _order_with_engine_state(session_factory, book, "expired")
    client = _WalletClient()

    OrderStateReconciler(session_factory, client).run_once()

    assert _order_state(session_factory, order_id) == "expired"
    assert _released_keys(client, order_id) == [f"release_{order_id}"]
    events = _audit_events(session_factory, order_id)
    assert [event.event_type for event in events] == ["order.expired"]
    assert events[0].result == "success"
    assert events[0].metadata_json["reason"] == "engine_state_reconciled"
    assert events[0].metadata_json["reservation_released"] is True


def test_an_order_the_book_still_holds_is_untouched(session_factory, book):
    order_id = _order_with_engine_state(session_factory, book, "accepted")
    client = _WalletClient()

    OrderStateReconciler(session_factory, client).run_once()

    assert _order_state(session_factory, order_id) == "accepted"
    assert _released_keys(client, order_id) == []


def test_a_failed_release_leaves_the_order_live_for_the_next_pass(session_factory, book):
    order_id = _order_with_engine_state(session_factory, book, "expired")
    client = _WalletClient(release_ok=False)
    reconciler = OrderStateReconciler(session_factory, client)

    reconciler.run_once()
    # The order stays live on purpose: marking it terminal while the funds are still
    # locked would remove the only thing that notices them.
    assert _order_state(session_factory, order_id) == "accepted"

    client.release_ok = True
    reconciler.run_once()
    assert _order_state(session_factory, order_id) == "expired"
    assert len(_released_keys(client, order_id)) == 2


def test_an_order_with_a_settlement_in_flight_is_skipped(session_factory, book):
    order_id = _order_with_engine_state(session_factory, book, "expired")
    execution_id, event_id = uuid4(), uuid4()
    with session_factory() as session, session.begin():
        session.add(
            Execution(
                id=execution_id,
                order_id=order_id,
                quantity=Decimal("0.4"),
                price=Decimal("100"),
                fee=Decimal("0"),
                match_sequence=Decimal("1"),
            )
        )
        session.add(
            MatchingExecutionEvent(
                id=event_id,
                order_id=order_id,
                event_sequence=Decimal("2"),
                match_sequence=Decimal("1"),
                event_type="fill",
                payload={"fill": {}},
            )
        )
        session.add(
            SettlementRecord(
                execution_id=execution_id,
                order_id=order_id,
                event_id=event_id,
                executed_at=datetime.now(timezone.utc),
                state="pending",
            )
        )
    client = _WalletClient()

    OrderStateReconciler(session_factory, client).run_once()
    assert _order_state(session_factory, order_id) == "accepted"
    assert _released_keys(client, order_id) == []


def test_a_stop_limit_refused_mid_tick_records_the_engine_reason(session_factory, book):
    order_id = _order_with_engine_state(session_factory, book, "rejected")
    with session_factory() as session, session.begin():
        session.add(
            MatchingExecutionEvent(
                id=uuid4(),
                order_id=order_id,
                event_sequence=Decimal("3"),
                event_type="status",
                payload={"status": {"state": "ORDER_STATE_REJECTED", "rejection_code": "SELF_TRADE_PREVENTED"}},
            )
        )
    client = _WalletClient()

    OrderStateReconciler(session_factory, client).run_once()

    events = _audit_events(session_factory, order_id)
    assert [event.event_type for event in events] == ["order.rejected"]
    assert events[0].result == "denied"
    assert events[0].metadata_json["reason_code"] == "SELF_TRADE_PREVENTED"
