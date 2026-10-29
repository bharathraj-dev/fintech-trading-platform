"""Keep position quantities equal to what the wallet actually holds.

Three paths write positions - settlement, the deposit sync performed on read, and this
pass - but only the wallet knows what an account owns. Comparing against it catches the
cases the other two cannot: a base asset withdrawn without a trade leaves the position
overstating the holding, and a deposit nobody ever read leaves no row at all.

Only the quantity is corrected. Basis and realised PnL are trading history, and funding
is not a trade, so units moving in or out must not invent profit: units added are carried
at the mark price, and units removed leave the basis untouched.

Accounts with a settlement still in flight are skipped. The wallet debits before the
portfolio is credited, so mid-settlement an account genuinely looks short by exactly the
fill, and correcting that would fight the settlement worker.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import httpx
from sqlalchemy import select, text

from database.models import Instrument, Position

logger = logging.getLogger(__name__)
ZERO = Decimal("0")
SCALE = Decimal("0.00000001")

IN_FLIGHT_SQL = """
SELECT DISTINCT orders.user_id
FROM settlement_records AS record
JOIN orders ON orders.id = record.order_id
WHERE record.state = 'pending'
"""


@dataclass(frozen=True)
class Drift:
    """One account/instrument pair whose recorded quantity disagrees with the wallet."""

    account_id: UUID
    instrument_id: UUID
    base_asset: str
    recorded: Decimal
    held: Decimal


def find_drift(
    positions: dict[tuple[UUID, UUID], Decimal],
    holdings: dict[tuple[UUID, str], Decimal],
    base_by_instrument: dict[UUID, str],
    instrument_by_base: dict[str, UUID],
    excluded_accounts: frozenset[UUID] = frozenset(),
) -> list[Drift]:
    """Compare recorded quantities with wallet holdings.

    Holdings for an asset that maps to no single active instrument are ignored rather
    than guessed at, and so are accounts whose settlements are still moving.
    """
    drifts = []
    compared: set[tuple[UUID, UUID]] = set()
    for (account_id, instrument_id), recorded in positions.items():
        base_asset = base_by_instrument.get(instrument_id)
        if base_asset is None or account_id in excluded_accounts:
            continue
        compared.add((account_id, instrument_id))
        held = holdings.get((account_id, base_asset), ZERO)
        if held != recorded:
            drifts.append(
                Drift(
                    account_id=account_id,
                    instrument_id=instrument_id,
                    base_asset=base_asset,
                    recorded=recorded,
                    held=held,
                )
            )
    for (account_id, base_asset), held in holdings.items():
        instrument_id = instrument_by_base.get(base_asset)
        if instrument_id is None or account_id in excluded_accounts:
            continue
        if (account_id, instrument_id) in compared or held == ZERO:
            continue
        drifts.append(
            Drift(
                account_id=account_id,
                instrument_id=instrument_id,
                base_asset=base_asset,
                recorded=ZERO,
                held=held,
            )
        )
    return sorted(drifts, key=lambda drift: (str(drift.account_id), str(drift.instrument_id)))


class PositionReconciler:
    """Background pass that measures positions against the wallet and repairs the quantity."""

    def __init__(
        self,
        session_factory,
        wallet_service_url: str,
        market_service_url: str,
        service_token: str,
        interval_seconds: int,
        repair: bool,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.wallet_service_url = wallet_service_url.rstrip("/")
        self.market_service_url = market_service_url.rstrip("/")
        self.service_token = service_token
        self.interval_seconds = interval_seconds
        self.repair = repair
        self.http_client = http_client or httpx.Client(timeout=httpx.Timeout(5.0, connect=2.0))
        self._owns_http_client = http_client is None
        self._stop = threading.Event()
        self.cycles = 0
        self.detected = 0
        self.repaired = 0
        self.failures = 0

    def close(self) -> None:
        if self._owns_http_client:
            self.http_client.close()

    def stop(self) -> None:
        self._stop.set()

    def serve(self) -> None:
        logger.info("position reconciler started", extra={"interval_seconds": self.interval_seconds})
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:
                self.failures += 1
                logger.exception("position reconciliation pass failed")
            self._stop.wait(self.interval_seconds)
        logger.info("position reconciler stopped")

    def run_once(self) -> list[Drift]:
        try:
            holdings = self._holdings()
        except (httpx.HTTPError, ValueError, KeyError) as error:
            self.failures += 1
            logger.warning("position reconciliation skipped: wallet holdings unavailable: %s", error)
            return []
        with self.session_factory() as session:
            positions = {
                (position.user_id, position.instrument_id): position.quantity
                for position in session.scalars(select(Position)).all()
            }
            instruments = session.scalars(select(Instrument).where(Instrument.status == "active")).all()
        by_base_asset: dict[str, list[Instrument]] = {}
        for instrument in instruments:
            by_base_asset.setdefault(instrument.base_asset, []).append(instrument)
        base_by_instrument = {rows[0].id: base for base, rows in by_base_asset.items() if len(rows) == 1}
        instrument_by_base = {base: rows[0].id for base, rows in by_base_asset.items() if len(rows) == 1}
        drifts = find_drift(
            positions,
            holdings,
            base_by_instrument,
            instrument_by_base,
            self._accounts_settling(),
        )
        self.cycles += 1
        self.detected += len(drifts)
        for drift in drifts:
            logger.warning(
                "position drift account=%s instrument=%s base_asset=%s recorded=%s held=%s",
                drift.account_id,
                drift.instrument_id,
                drift.base_asset,
                drift.recorded,
                drift.held,
            )
        if drifts and self.repair:
            self.repaired += self._repair(drifts)
        return drifts

    def _holdings(self) -> dict[tuple[UUID, str], Decimal]:
        response = self.http_client.get(
            f"{self.wallet_service_url}/api/wallet/internal/holdings",
            headers={"X-Internal-Service-Token": self.service_token},
        )
        if response.status_code != 200:
            raise ValueError(f"wallet holdings returned {response.status_code}")
        return {
            (UUID(row["user_id"]), row["asset"]): Decimal(str(row["total"]))
            for row in response.json()["holdings"]
        }

    def _mark_price(self, instrument_id: UUID) -> Decimal:
        response = self.http_client.get(f"{self.market_service_url}/api/market/snapshot/{instrument_id}")
        if response.status_code != 200:
            raise ValueError(f"market snapshot returned {response.status_code}")
        price = Decimal(str(response.json()["last_price"]))
        if not price.is_finite() or price <= ZERO:
            raise ValueError("market snapshot contains an invalid price")
        return price

    def _accounts_settling(self) -> frozenset[UUID]:
        with self.session_factory() as session:
            return frozenset(row.user_id for row in session.execute(text(IN_FLIGHT_SQL)).all())

    def _repair(self, drifts: list[Drift]) -> int:
        marks: dict[UUID, Decimal] = {}
        for drift in drifts:
            if drift.held > drift.recorded and drift.instrument_id not in marks:
                try:
                    marks[drift.instrument_id] = self._mark_price(drift.instrument_id)
                except (httpx.HTTPError, ValueError, KeyError) as error:
                    logger.warning(
                        "position repair deferred for instrument %s: no mark price: %s",
                        drift.instrument_id,
                        error,
                    )
        repaired = 0
        with self.session_factory() as session, session.begin():
            for drift in drifts:
                needs_mark = drift.held > drift.recorded
                if needs_mark and drift.instrument_id not in marks:
                    continue
                session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                    {"lock_key": f"portfolio.position:{drift.account_id}:{drift.instrument_id}"},
                )
                position = session.get(Position, (drift.account_id, drift.instrument_id))
                if position is None:
                    if drift.held <= ZERO:
                        continue
                    session.add(
                        Position(
                            user_id=drift.account_id,
                            instrument_id=drift.instrument_id,
                            quantity=drift.held,
                            average_entry_price=marks[drift.instrument_id],
                            realized_pnl=ZERO,
                        )
                    )
                else:
                    if position.quantity == drift.held:
                        continue
                    if needs_mark:
                        carried_cost = (
                            position.quantity * position.average_entry_price
                            + (drift.held - position.quantity) * marks[drift.instrument_id]
                        )
                        position.average_entry_price = (carried_cost / drift.held).quantize(SCALE)
                    position.quantity = drift.held
                    position.updated_at = datetime.now(timezone.utc)
                repaired += 1
                logger.warning(
                    "position repaired account=%s instrument=%s recorded=%s held=%s",
                    drift.account_id,
                    drift.instrument_id,
                    drift.recorded,
                    drift.held,
                )
        return repaired
