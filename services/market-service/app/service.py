import asyncio
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from redis import Redis
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from database.models import Instrument, MarketCandle, MarketState, MarketTick
from simulator.instruments import SimulatedInstrument, get_simulated_instruments
from simulator.market_contract import tick_payload
from simulator.market_generator import CANDLE_INTERVALS, CandleValues, generate_market_tick, update_candle

logger = logging.getLogger(__name__)


class MarketRuntime:
    def __init__(
        self,
        session_factory: sessionmaker,
        redis_client: Redis,
        seed: str,
        tick_interval_seconds: Decimal,
        tick_retention_days: int = 7,
        retention_interval_seconds: int = 3600,
    ) -> None:
        self.session_factory = session_factory
        self.redis = redis_client
        self.seed = seed
        self.tick_interval_seconds = tick_interval_seconds
        self.tick_retention_days = tick_retention_days
        self.retention_interval_seconds = retention_interval_seconds
        self.profiles_by_id: dict = {}

    def seed_catalog(self) -> None:
        profiles = {profile.symbol: profile for profile in get_simulated_instruments()}
        with self.session_factory() as session, session.begin():
            for profile in profiles.values():
                instrument = session.scalar(select(Instrument).where(Instrument.symbol == profile.symbol))
                if instrument is None:
                    instrument = Instrument(
                        id=profile.instrument_id,
                        symbol=profile.symbol,
                        base_asset=profile.base_asset,
                        quote_asset=profile.quote_asset,
                        venue=profile.venue,
                        price_increment=profile.price_increment,
                        quantity_increment=profile.quantity_increment,
                        minimum_order_quantity=profile.minimum_order_quantity,
                        maximum_order_quantity=profile.maximum_order_quantity,
                        status="active",
                    )
                    session.add(instrument)
                    session.flush()
                state = session.get(MarketState, instrument.id)
                if state is None:
                    session.add(
                        MarketState(
                            instrument_id=instrument.id,
                            sequence=0,
                            last_price=profile.initial_price,
                        )
                    )
                self.profiles_by_id[instrument.id] = profile

    def generate_once(self, event_time: datetime | None = None) -> list[MarketTick]:
        timestamp = event_time or datetime.now(timezone.utc)
        if timestamp.tzinfo is None:
            raise ValueError("Market event timestamps must be timezone-aware")
        ticks = []
        for instrument_id in self.profiles_by_id:
            tick = self._generate_instrument_tick(instrument_id, timestamp.astimezone(timezone.utc))
            if tick is not None:
                ticks.append(tick)
        return ticks

    def _generate_instrument_tick(self, instrument_id, event_time: datetime) -> MarketTick | None:
        profile: SimulatedInstrument = self.profiles_by_id[instrument_id]
        with self.session_factory() as session, session.begin():
            instrument = session.get(Instrument, instrument_id)
            if instrument is None or instrument.status != "active":
                return None
            state = session.scalar(
                select(MarketState)
                .where(MarketState.instrument_id == instrument_id)
                .with_for_update()
            )
            if state is None:
                raise RuntimeError(f"Market state is not initialized for {instrument.symbol}")

            cutoff = event_time - timedelta(hours=24)
            recent = session.execute(
                select(
                    func.max(MarketTick.last_price),
                    func.min(MarketTick.last_price),
                    func.coalesce(func.sum(MarketTick.last_quantity), Decimal("0")),
                ).where(
                    MarketTick.instrument_id == instrument_id,
                    MarketTick.event_time >= cutoff,
                )
            ).one()
            sequence = state.sequence + 1
            generated = generate_market_tick(
                profile,
                seed=self.seed,
                sequence=sequence,
                previous_price=state.last_price,
                event_time=event_time,
                recent_high=recent[0] or state.last_price,
                recent_low=recent[1] or state.last_price,
                recent_volume=recent[2],
                instrument_id=instrument_id,
            )
            tick = MarketTick(
                id=generated.tick_id,
                instrument_id=instrument_id,
                sequence=generated.sequence,
                bid_price=generated.quote.bid_price,
                ask_price=generated.quote.ask_price,
                last_price=generated.quote.last_price,
                bid_quantity=generated.quote.bid_quantity,
                ask_quantity=generated.quote.ask_quantity,
                last_quantity=generated.quote.last_quantity,
                volume_24h=generated.volume_24h,
                high_24h=generated.high_24h,
                low_24h=generated.low_24h,
                event_time=generated.event_time,
                source=generated.source,
            )
            session.add(tick)
            state.sequence = sequence
            state.last_price = generated.quote.last_price
            state.updated_at = event_time
            self._update_candles(session, instrument_id, generated)
            session.flush()

        self._publish_pending(instrument_id, profile.symbol)
        return tick

    @staticmethod
    def _update_candles(session, instrument_id, tick) -> None:
        for interval in CANDLE_INTERVALS:
            bucket = update_candle(None, interval, tick.event_time, tick.quote.last_price, tick.quote.last_quantity)
            candle = session.scalar(
                select(MarketCandle)
                .where(
                    MarketCandle.instrument_id == instrument_id,
                    MarketCandle.interval == interval,
                    MarketCandle.open_time == bucket.open_time,
                )
                .with_for_update()
            )
            if candle is None:
                session.add(
                    MarketCandle(
                        id=uuid4(),
                        instrument_id=instrument_id,
                        interval=interval,
                        open_time=bucket.open_time,
                        close_time=bucket.close_time,
                        open_price=bucket.open_price,
                        high_price=bucket.high_price,
                        low_price=bucket.low_price,
                        close_price=bucket.close_price,
                        volume=bucket.volume,
                        tick_count=bucket.tick_count,
                    )
                )
                continue
            current = CandleValues(
                open_time=candle.open_time,
                close_time=candle.close_time,
                open_price=candle.open_price,
                high_price=candle.high_price,
                low_price=candle.low_price,
                close_price=candle.close_price,
                volume=candle.volume,
                tick_count=candle.tick_count,
            )
            updated = update_candle(current, interval, tick.event_time, tick.quote.last_price, tick.quote.last_quantity)
            candle.high_price = updated.high_price
            candle.low_price = updated.low_price
            candle.close_price = updated.close_price
            candle.volume = updated.volume
            candle.tick_count = updated.tick_count

    def _publish_pending(self, instrument_id, symbol: str) -> None:
        stream_key = f"market:ticks:{instrument_id}"
        try:
            while True:
                entries = self.redis.xrevrange(stream_key, count=1)
                last_sequence = int(entries[0][0].split("-")[0]) if entries else 0  # pyright: ignore[reportIndexIssue]  # sync Redis; stub types xrevrange as Awaitable | Any
                with self.session_factory() as session:
                    pending = session.scalars(
                        select(MarketTick)
                        .where(
                            MarketTick.instrument_id == instrument_id,
                            MarketTick.sequence > last_sequence,
                        )
                        .order_by(MarketTick.sequence)
                        .limit(1000)
                    ).all()
                if not pending:
                    return
                for tick in pending:
                    payload = json.dumps(tick_payload(tick, symbol), separators=(",", ":"), sort_keys=True)
                    self.redis.xadd(
                        stream_key,
                        {"payload": payload},
                        id=f"{tick.sequence}-0",
                        maxlen=10000,
                        approximate=True,
                    )
        except Exception:
            logger.exception("Unable to publish persisted market ticks to Redis", extra={"instrument_id": str(instrument_id)})

    def prune_once(self) -> dict[str, int]:
        from .retention import prune_market_data

        with self.session_factory() as session, session.begin():
            deleted = prune_market_data(
                session, tick_retention_days=self.tick_retention_days
            )
        return deleted

    async def run(self) -> None:
        interval = float(self.tick_interval_seconds)
        last_prune = 0.0
        while True:
            start = time.monotonic()
            try:
                await asyncio.to_thread(self.generate_once)
            except Exception:
                logger.exception("Market simulator iteration failed")
            now = time.monotonic()
            if now - last_prune >= self.retention_interval_seconds:
                try:
                    deleted = await asyncio.to_thread(self.prune_once)
                    logger.info("Market data retention pass", extra={"deleted": deleted})
                except Exception:
                    logger.exception("Market data retention pass failed")
                last_prune = now
            await asyncio.sleep(max(0.0, interval - (time.monotonic() - start)))