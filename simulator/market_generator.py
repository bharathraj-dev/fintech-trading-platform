from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid5

from simulator.instruments import SimulatedInstrument
from simulator.price_engine import PriceQuote, generate_quote


CANDLE_INTERVALS = {"1m": 60, "5m": 300, "1h": 3600, "1d": 86400}
MARKET_TICK_SOURCE = "deterministic-simulator"


@dataclass(frozen=True)
class GeneratedTick:
	tick_id: UUID
	instrument_id: UUID
	symbol: str
	sequence: int
	quote: PriceQuote
	volume_24h: Decimal
	high_24h: Decimal
	low_24h: Decimal
	event_time: datetime
	source: str = MARKET_TICK_SOURCE


@dataclass(frozen=True)
class CandleValues:
	open_time: datetime
	close_time: datetime
	open_price: Decimal
	high_price: Decimal
	low_price: Decimal
	close_price: Decimal
	volume: Decimal
	tick_count: int


def generate_market_tick(
	instrument: SimulatedInstrument,
	seed: str,
	sequence: int,
	previous_price: Decimal,
	event_time: datetime,
	recent_high: Decimal | None = None,
	recent_low: Decimal | None = None,
	recent_volume: Decimal = Decimal("0"),
	instrument_id: UUID | None = None,
) -> GeneratedTick:
	if event_time.tzinfo is None:
		raise ValueError("Market event timestamps must be timezone-aware")
	if recent_volume < 0:
		raise ValueError("Recent volume cannot be negative")
	quote = generate_quote(
		seed,
		instrument.symbol,
		sequence,
		previous_price,
		instrument.price_increment,
		instrument.quantity_increment,
	)
	persistent_instrument_id = instrument_id or instrument.instrument_id
	return GeneratedTick(
		tick_id=uuid5(persistent_instrument_id, str(sequence)),
		instrument_id=persistent_instrument_id,
		symbol=instrument.symbol,
		sequence=sequence,
		quote=quote,
		volume_24h=recent_volume + quote.last_quantity,
		high_24h=max(quote.last_price, recent_high or quote.last_price),
		low_24h=min(quote.last_price, recent_low or quote.last_price),
		event_time=event_time.astimezone(timezone.utc),
	)


def update_candle(
	current: CandleValues | None,
	interval: str,
	event_time: datetime,
	price: Decimal,
	quantity: Decimal,
) -> CandleValues:
	if interval not in CANDLE_INTERVALS:
		raise ValueError("Unsupported candle interval")
	if event_time.tzinfo is None:
		raise ValueError("Candle event timestamps must be timezone-aware")
	if price <= 0 or quantity <= 0:
		raise ValueError("Candle price and quantity must be positive")

	seconds = CANDLE_INTERVALS[interval]
	timestamp = event_time.astimezone(timezone.utc)
	bucket_seconds = int(timestamp.timestamp()) // seconds * seconds
	open_time = datetime.fromtimestamp(bucket_seconds, timezone.utc)
	close_time = open_time + timedelta(seconds=seconds)
	if current is None or current.open_time != open_time:
		return CandleValues(open_time, close_time, price, price, price, price, quantity, 1)
	return CandleValues(
		open_time=current.open_time,
		close_time=current.close_time,
		open_price=current.open_price,
		high_price=max(current.high_price, price),
		low_price=min(current.low_price, price),
		close_price=price,
		volume=current.volume + quantity,
		tick_count=current.tick_count + 1,
	)
