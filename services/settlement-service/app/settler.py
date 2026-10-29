"""The settlement loop: turn recorded fills into moved money and positions.

A fill is written by the matching engine as an event, and an event moves
nothing on its own. This worker is the missing consumer:

1. *discover* copies every `fill` event into `settlement_records`, once per
   execution id, so the queue survives restarts;
2. *claim* leases a batch of due rows with `FOR UPDATE SKIP LOCKED`, so two
   workers never fight over the same fill;
3. *settle* consumes the order's wallet reservation and applies the execution to
   the portfolio, in that order — cash moves before inventory is credited;
4. *finalise* marks the record settled, or schedules a retry with exponential
   backoff, or retires it after `settlement_max_attempts`.

The lease is what makes the second pass safe: the row is pushed out of the queue
before any network call, and the claim is committed immediately, so a slow
downstream service never blocks another worker.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text

from .clients import SettlementError

logger = logging.getLogger(__name__)

# The join on `orders` and `executions` is deliberate: a fill whose order row or
# execution row is missing can never be settled, so it should not enter the queue
# and sit there failing.
#
# This rescans the whole event log on every cycle, which is free at the scale of a
# simulated book and is what makes the worker self-healing after downtime: nothing
# can be missed because nothing is skipped. A busy real venue would instead carry a
# created_at watermark (plus a one-off backfill) so the scan stays bounded.
DISCOVER_SQL = """
INSERT INTO settlement_records (execution_id, order_id, event_id, reservation_id, executed_at)
SELECT e.execution_id, e.order_id, e.id, o.wallet_reservation_id, x.executed_at
FROM matching_execution_events e
JOIN orders o ON o.id = e.order_id
JOIN executions x ON x.id = e.execution_id
WHERE e.event_type = 'fill'
  AND e.execution_id IS NOT NULL
ON CONFLICT (execution_id) DO NOTHING
"""

# Oldest fill first, so a buy is always applied before a later sell of the same
# position: the portfolio refuses to sell inventory it has not been credited yet.
CLAIM_SQL = """
WITH claimable AS (
    SELECT execution_id
    FROM settlement_records
    WHERE state = 'pending' AND next_attempt_at <= now()
    ORDER BY executed_at, created_at
    LIMIT :batch
    FOR UPDATE SKIP LOCKED
)
UPDATE settlement_records AS record
SET attempts = record.attempts + 1,
    next_attempt_at = now() + make_interval(secs => :lease_seconds),
    updated_at = now()
FROM claimable
WHERE record.execution_id = claimable.execution_id
RETURNING record.execution_id
"""

LOAD_SQL = """
SELECT record.execution_id, record.order_id, record.reservation_id, record.attempts,
       orders.user_id, orders.instrument_id, orders.side, orders.correlation_id,
       executions.quantity, executions.price, executions.fee, executions.fee_asset,
       instruments.quote_asset, instruments.base_asset
FROM settlement_records AS record
JOIN orders ON orders.id = record.order_id
JOIN executions ON executions.id = record.execution_id
JOIN instruments ON instruments.id = orders.instrument_id
WHERE record.execution_id = :execution_id
"""

SETTLED_SQL = """
UPDATE settlement_records
SET state = 'settled', settled_at = now(), last_error = NULL, updated_at = now()
WHERE execution_id = :execution_id
"""

FINISHED_SQL = """
UPDATE settlement_records
SET state = :state, last_error = :error, next_attempt_at = :next_attempt_at, updated_at = now()
WHERE execution_id = :execution_id
"""

RETIRE_SQL = """
UPDATE settlement_records
SET state = 'failed', last_error = :error, updated_at = now()
WHERE execution_id = :execution_id
"""

QUEUE_COUNT_SQL = """
SELECT count(*) FILTER (WHERE state = 'pending') AS pending,
       count(*) FILTER (WHERE state = 'failed') AS failed
FROM settlement_records
"""


@dataclass(frozen=True)
class SettlementJob:
    """Everything one fill needs in order to be settled."""

    execution_id: UUID
    order_id: UUID
    reservation_id: UUID | None
    account_id: UUID
    instrument_id: UUID
    side: str
    quantity: Decimal
    price: Decimal
    fee: Decimal
    fee_asset: str | None
    quote_asset: str
    base_asset: str
    correlation_id: str | None
    attempts: int


def queue_counts(session) -> tuple[int, int]:
    row = session.execute(text(QUEUE_COUNT_SQL)).one()
    return int(row.pending), int(row.failed)


def _balance_total(receipt: dict, asset: str) -> Decimal | None:
    """Read the post-consumption holding of one asset out of a wallet receipt.

    The wallet reports the balances it touched, so an absent entry means this caller
    cannot vouch for the level and the portfolio has to fall back to its own state.
    """
    if not asset:
        return None
    for balance in receipt.get("balances") or []:
        if balance.get("asset") != asset:
            continue
        try:
            total = Decimal(str(balance["total"]))
        except (KeyError, TypeError, ArithmeticError):
            return None
        return total if total.is_finite() else None
    return None


class SettlementRunner:
    def __init__(self, session_factory, wallet, portfolio, settings) -> None:
        self.session_factory = session_factory
        self.wallet = wallet
        self.portfolio = portfolio
        self.batch_size = settings.settlement_batch_size
        self.max_attempts = settings.settlement_max_attempts
        self.lease_seconds = settings.settlement_lease_seconds
        self.backoff_base_seconds = settings.settlement_backoff_base_seconds
        self.backoff_max_seconds = settings.settlement_backoff_max_seconds
        self.poll_seconds = settings.settlement_poll_seconds

        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._status = {
            "cycles": 0,
            "settled": 0,
            "retrying": 0,
            "failed": 0,
            "last_run_at": None,
            "last_error": None,
        }

    # -- queue ---------------------------------------------------------------
    def discover(self) -> int:
        with self.session_factory() as session, session.begin():
            result = session.execute(text(DISCOVER_SQL))
            return result.rowcount or 0

    def claim(self, limit: int | None = None) -> list[UUID]:
        with self.session_factory() as session, session.begin():
            rows = session.execute(
                text(CLAIM_SQL),
                {"batch": limit or self.batch_size, "lease_seconds": self.lease_seconds},
            )
            return list(rows.scalars().all())

    def load(self, execution_id: UUID) -> SettlementJob | None:
        with self.session_factory() as session:
            row = session.execute(text(LOAD_SQL), {"execution_id": execution_id}).one_or_none()
        if row is None:
            return None
        return SettlementJob(
            execution_id=row.execution_id,
            order_id=row.order_id,
            reservation_id=row.reservation_id,
            account_id=row.user_id,
            instrument_id=row.instrument_id,
            side=row.side,
            quantity=row.quantity,
            price=row.price,
            fee=row.fee,
            fee_asset=row.fee_asset,
            quote_asset=row.quote_asset,
            base_asset=row.base_asset,
            correlation_id=row.correlation_id,
            attempts=int(row.attempts),
        )

    def backoff_delay(self, attempts: int) -> float:
        exponent = min(max(attempts - 1, 0), 20)
        return min(self.backoff_base_seconds * (2**exponent), self.backoff_max_seconds)

    def mark_settled(self, execution_id: UUID) -> None:
        with self.session_factory() as session, session.begin():
            session.execute(text(SETTLED_SQL), {"execution_id": execution_id})

    def retire(self, execution_id: UUID, error: str) -> None:
        """Retire a record that can never produce a settlement job."""
        with self.session_factory() as session, session.begin():
            session.execute(text(RETIRE_SQL), {"execution_id": execution_id, "error": error})

    def mark_unsettled(self, job: SettlementJob, error: str, *, permanent: bool) -> str:
        """Reschedule a failed record. Returns the state it ended up in."""
        state = "failed" if permanent else "pending"
        next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=self.backoff_delay(job.attempts))
        with self.session_factory() as session, session.begin():
            session.execute(
                text(FINISHED_SQL),
                {
                    "execution_id": job.execution_id,
                    "state": state,
                    "error": error,
                    "next_attempt_at": next_attempt_at,
                },
            )
        return state

    # -- settlement ----------------------------------------------------------
    def settle(self, job: SettlementJob) -> None:
        """Consume the reservation, then apply the fill to the portfolio.

        Order matters: a position is only credited once the matching cash or base
        asset has actually moved out of the locked balance.
        """
        if job.reservation_id is None:
            # Every accepted order reserves funds, so this means the reservation
            # was never recorded. Positions still have to follow the fill.
            logger.warning(
                "fill %s has no wallet reservation; applying to the portfolio only",
                job.execution_id,
                extra={"correlation_id": job.correlation_id},
            )
            inventory_after = None
        else:
            receipt = self.wallet.consume(
                reservation_id=job.reservation_id,
                execution_id=job.execution_id,
                quantity=job.quantity,
                price=job.price,
                fee=job.fee,
                fee_asset=job.fee_asset,
                correlation_id=job.correlation_id,
            )
            inventory_after = _balance_total(receipt, job.base_asset)
        self.portfolio.apply_execution(
            execution_id=job.execution_id,
            account_id=job.account_id,
            instrument_id=job.instrument_id,
            side=job.side,
            quantity=job.quantity,
            price=job.price,
            quote_asset=job.quote_asset,
            inventory_after=inventory_after,
            correlation_id=job.correlation_id,
        )

    def run_once(self) -> dict:
        counts = {"discovered": 0, "claimed": 0, "settled": 0, "retrying": 0, "failed": 0}
        started = time.perf_counter()
        counts["discovered"] = self.discover()
        claimed = self.claim()
        counts["claimed"] = len(claimed)

        for execution_id in claimed:
            job = self.load(execution_id)
            if job is None:
                # The order or execution row disappeared between discovery and
                # the claim; nothing can be settled from it.
                logger.error("settlement record %s has no order/execution context", execution_id)
                self.retire(execution_id, "SETTLEMENT_CONTEXT_MISSING: order or execution row is gone")
                counts["failed"] += 1
                continue
            try:
                self.settle(job)
            except SettlementError as error:
                permanent = error.permanent or job.attempts >= self.max_attempts
                state = self.mark_unsettled(job, f"{error.code}: {error.message}", permanent=permanent)
                counts["failed" if state == "failed" else "retrying"] += 1
                log = logger.error if permanent else logger.warning
                log(
                    "fill %s settlement %s (%s): %s",
                    job.execution_id,
                    state,
                    error.code,
                    error.message,
                    extra={"correlation_id": job.correlation_id},
                )
            except Exception as error:  # a broken record must not stop the loop
                permanent = job.attempts >= self.max_attempts
                state = self.mark_unsettled(job, f"{type(error).__name__}: {error}", permanent=permanent)
                counts["failed" if state == "failed" else "retrying"] += 1
                logger.exception(
                    "fill %s settlement crashed",
                    job.execution_id,
                    extra={"correlation_id": job.correlation_id},
                )
            else:
                self.mark_settled(job.execution_id)
                counts["settled"] += 1
                logger.info(
                    "fill %s settled %s %s @ %s",
                    job.execution_id,
                    job.side,
                    job.quantity,
                    job.price,
                    extra={"correlation_id": job.correlation_id},
                )

        self._record_cycle(counts, time.perf_counter() - started)
        return counts

    def _record_cycle(self, counts: dict, elapsed: float) -> None:
        with self._lock:
            self._status["cycles"] += 1
            self._status["settled"] += counts["settled"]
            self._status["retrying"] += counts["retrying"]
            self._status["failed"] += counts["failed"]
            self._status["last_run_at"] = datetime.now(timezone.utc).isoformat()
            if counts["claimed"]:
                logger.debug("settlement cycle %s in %.3fs", counts, elapsed)

    # -- lifecycle -----------------------------------------------------------
    def serve(self) -> None:
        logger.info(
            "settlement worker started: poll=%ss batch=%s max_attempts=%s",
            self.poll_seconds,
            self.batch_size,
            self.max_attempts,
        )
        while not self._stop.is_set():
            try:
                counts = self.run_once()
            except Exception:
                # A database outage must not kill the worker; the next cycle
                # retries discovery from scratch.
                logger.exception("settlement cycle failed")
                counts = {"claimed": 0}
            if counts["claimed"] >= self.batch_size:
                continue
            self._stop.wait(self.poll_seconds)
        logger.info("settlement worker stopped")

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        with self._lock:
            return dict(self._status)
