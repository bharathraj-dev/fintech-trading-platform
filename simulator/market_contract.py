from datetime import datetime
from decimal import Decimal
from typing import Any


def decimal_text(value: Decimal) -> str:
    return format(value, "f")


def tick_payload(tick: Any, symbol: str | None = None) -> dict[str, Any]:
    return {
        "tick_id": str(tick.id if hasattr(tick, "id") else tick.tick_id),
        "instrument_id": str(tick.instrument_id),
        "symbol": symbol or tick.symbol,
        "bid_price": decimal_text(tick.bid_price if hasattr(tick, "bid_price") else tick.quote.bid_price),
        "ask_price": decimal_text(tick.ask_price if hasattr(tick, "ask_price") else tick.quote.ask_price),
        "last_price": decimal_text(tick.last_price if hasattr(tick, "last_price") else tick.quote.last_price),
        "bid_quantity": decimal_text(tick.bid_quantity if hasattr(tick, "bid_quantity") else tick.quote.bid_quantity),
        "ask_quantity": decimal_text(tick.ask_quantity if hasattr(tick, "ask_quantity") else tick.quote.ask_quantity),
        "last_quantity": decimal_text(tick.last_quantity if hasattr(tick, "last_quantity") else tick.quote.last_quantity),
        "volume_24h": decimal_text(tick.volume_24h),
        "high_24h": decimal_text(tick.high_24h),
        "low_24h": decimal_text(tick.low_24h),
        "event_time": _timestamp_text(tick.event_time),
        "source": tick.source,
        "sequence": tick.sequence,
    }


def candle_payload(candle: Any, symbol: str | None = None) -> dict[str, Any]:
    return {
        "instrument_id": str(candle.instrument_id),
        "symbol": symbol,
        "interval": candle.interval,
        "open_time": _timestamp_text(candle.open_time),
        "close_time": _timestamp_text(candle.close_time),
        "open": decimal_text(candle.open_price),
        "high": decimal_text(candle.high_price),
        "low": decimal_text(candle.low_price),
        "close": decimal_text(candle.close_price),
        "volume": decimal_text(candle.volume),
        "tick_count": candle.tick_count,
    }


def _timestamp_text(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Market timestamps must be timezone-aware")
    return value.isoformat()