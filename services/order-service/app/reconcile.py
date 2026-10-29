"""Bring `orders` back in line with the book when the engine moves on its own.

order-service learns about fills by reading `executions`, so a resting order that fills
looks after itself. Three engine transitions have no reply path at all: a DAY order
expires, a stop-limit order is refused during a tick pass, and an order the engine
cancelled is gone from the book. Nothing writes those back to `orders`.

Left alone that is two bugs per order: it reads as live in the order history and in the
status endpoint, and its wallet reservation keeps the trader's funds locked against an
order that can never fill. This pass closes both - it copies the engine's terminal state
and releases whatever the reservation still holds.

The release is safe on a partially filled order: `release_order_reservation` refunds
`remaining_amount`, which settlement has already reduced by every consumed fill. Orders
with a settlement still in flight are skipped, because the wallet debits before the
portfolio is credited and releasing mid-settlement would race the settler for the same
remainder.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from common.audit import record_audit
from database.models import MatchingExecutionEvent, MatchingOrder, Order, SettlementRecord

logger = logging.getLogger(__name__)

# States where the book can still act on the order. `pending_submission` is included because
# the order row is written before the engine replies: if that reply is lost the order looks
# unsubmitted here while the book is already holding it.
LIVE_ORDER_STATES = ("accepted", "partially_filled", "pending_submission")
ENGINE_TERMINAL_STATES = ("expired", "cancelled", "rejected")

# An engine-side transition is not a failure of the platform: the order did exactly
# what its time in force or its self-trade guard said it would.
AUDIT_EVENT_BY_ENGINE_STATE = {
    "expired": "order.expired",
    "cancelled": "order.cancelled",
    "rejected": "order.rejected",
}
AUDIT_RESULT_BY_ENGINE_STATE = {
    "expired": "success",
    "cancelled": "success",
    "rejected": "denied",
}


class OrderStateReconciler:
    def __init__(
        self,
        session_factory: sessionmaker,
        client,
        *,
        interval_seconds: int = 60,
        batch_size: int = 200,
    ) -> None:
        self.session_factory = session_factory
        self.client = client
        self.interval_seconds = interval_seconds
        self.batch_size = batch_size
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def serve(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:
                logger.exception("Order state reconciliation pass failed")
            self._stop.wait(self.interval_seconds)

    def run_once(self) -> int:
        """Reconcile one batch and return how many orders were corrected."""
        reconciled = 0
        for order_id, engine_state in self._diverged():
            try:
                if self._reconcile(order_id, engine_state):
                    reconciled += 1
            except SQLAlchemyError:
                logger.exception("Order %s could not be reconciled to state %s", order_id, engine_state)
        if reconciled:
            logger.info("Reconciled %s order(s) against matching-engine state", reconciled)
        return reconciled

    def _diverged(self) -> list[tuple[UUID, str]]:
        pending_settlement = exists().where(
            SettlementRecord.order_id == Order.id,
            SettlementRecord.state == "pending",
        )
        with self.session_factory() as session:
            rows = session.execute(
                select(Order.id, MatchingOrder.state)
                .join(MatchingOrder, MatchingOrder.order_id == Order.id)
                .where(
                    Order.state.in_(LIVE_ORDER_STATES),
                    MatchingOrder.state.in_(ENGINE_TERMINAL_STATES),
                    ~pending_settlement,
                )
                .order_by(Order.created_at)
                .limit(self.batch_size)
            ).all()
        return [(order_id, engine_state) for order_id, engine_state in rows]

    def _reconcile(self, order_id: UUID, engine_state: str) -> bool:
        with self.session_factory() as session, session.begin():
            order = session.scalar(select(Order).where(Order.id == order_id).with_for_update())
            if order is None or order.state not in LIVE_ORDER_STATES:
                return False
            released = False
            if order.wallet_reservation_id is not None:
                # Released before the state change is committed: if the wallet call
                # fails, the order stays live and the next pass tries again. Marking
                # it terminal first would leave the funds locked with nothing looking.
                released = self.client.release_wallet_reservation(
                    reservation_id=order.wallet_reservation_id,
                    user_id=order.user_id,
                    idempotency_key=f"release_{order.id}",
                    correlation_id=order.correlation_id,
                )
                if not released:
                    logger.warning("Order %s is %s in the book but its reservation was not released", order.id, engine_state)
                    return False
            order.state = engine_state
            order.updated_at = datetime.now(timezone.utc)
            record_audit(
                session,
                AUDIT_EVENT_BY_ENGINE_STATE[engine_state],
                actor_user_id=order.user_id,
                resource_type="order",
                resource_id=order.id,
                correlation_id=order.correlation_id,
                result=AUDIT_RESULT_BY_ENGINE_STATE[engine_state],
                metadata={
                    "reason": "engine_state_reconciled",
                    "engine_state": engine_state,
                    "reason_code": self._engine_reason_code(session, order, engine_state),
                    "reservation_released": released,
                },
            )
            return True

    @staticmethod
    def _engine_reason_code(session: Session, order: Order, engine_state: str) -> str | None:
        """Recover the code the engine gave, which only survives in its status event.

        A stop-limit order refused during a tick pass is rejected asynchronously, so
        the reason (self-trade guard, FOK without liquidity) reaches nobody unless this
        pass reads it back out of `matching_execution_events`.
        """
        if engine_state != "rejected":
            return None
        latest = session.scalar(
            select(MatchingExecutionEvent)
            .where(
                MatchingExecutionEvent.order_id == order.id,
                MatchingExecutionEvent.event_type == "status",
            )
            .order_by(MatchingExecutionEvent.event_sequence.desc())
            .limit(1)
        )
        if latest is None:
            return None
        return (latest.payload or {}).get("status", {}).get("rejection_code") or None
