from datetime import datetime, timezone
from decimal import Decimal

import pytest

from simulator.instruments import SIMULATED_INSTRUMENTS
from simulator.market_generator import generate_market_tick, update_candle


def test_tick_generation_is_reproducible_and_timestamped():
    instrument = SIMULATED_INSTRUMENTS[0]
    event_time = datetime(2026, 10, 15, 12, 30, tzinfo=timezone.utc)
    arguments = (instrument, "stable-seed", 4, instrument.initial_price, event_time)

    first = generate_market_tick(*arguments)
    second = generate_market_tick(*arguments)

    assert first == second
    assert first.event_time == event_time
    assert first.sequence == 4
    assert first.volume_24h == first.quote.last_quantity
    assert first.high_24h >= first.quote.last_price >= first.low_24h


def test_candle_aggregates_ohlcv_in_utc_bucket():
    initial_time = datetime(2026, 10, 15, 12, 0, 10, tzinfo=timezone.utc)
    first = update_candle(None, "1m", initial_time, Decimal("100"), Decimal("2"))
    updated = update_candle(first, "1m", initial_time.replace(second=50), Decimal("103"), Decimal("3"))

    assert updated.open_time == first.open_time
    assert updated.close_time == datetime(2026, 10, 15, 12, 1, tzinfo=timezone.utc)
    assert (updated.open_price, updated.high_price, updated.low_price, updated.close_price) == (
        Decimal("100"), Decimal("103"), Decimal("100"), Decimal("103")
    )
    assert updated.volume == Decimal("5")
    assert updated.tick_count == 2


def test_candle_starts_new_bucket_and_rejects_unknown_interval():
    first = update_candle(
        None,
        "1m",
        datetime(2026, 10, 15, 12, 0, 59, tzinfo=timezone.utc),
        Decimal("100"),
        Decimal("1"),
    )
    next_bucket = update_candle(
        first,
        "1m",
        datetime(2026, 10, 15, 12, 1, 1, tzinfo=timezone.utc),
        Decimal("99"),
        Decimal("1"),
    )

    assert next_bucket.open_time > first.open_time
    with pytest.raises(ValueError):
        update_candle(None, "1w", datetime.now(timezone.utc), Decimal("1"), Decimal("1"))


def test_daily_candle_buckets_on_utc_midnight():
    """The live simulator must maintain the same 1d bar the UI and history seeder use."""
    first = update_candle(
        None,
        "1d",
        datetime(2026, 10, 15, 9, 30, tzinfo=timezone.utc),
        Decimal("100"),
        Decimal("1"),
    )
    same_day = update_candle(
        first,
        "1d",
        datetime(2026, 10, 15, 20, 0, tzinfo=timezone.utc),
        Decimal("105"),
        Decimal("2"),
    )
    next_day = update_candle(
        same_day,
        "1d",
        datetime(2026, 10, 16, 0, 0, 1, tzinfo=timezone.utc),
        Decimal("99"),
        Decimal("1"),
    )

    assert first.open_time == datetime(2026, 10, 15, 0, 0, tzinfo=timezone.utc)
    assert first.close_time == datetime(2026, 10, 16, 0, 0, tzinfo=timezone.utc)
    assert same_day.open_time == first.open_time
    assert same_day.close_price == Decimal("105")
    assert same_day.volume == Decimal("3")
    assert next_day.open_time == datetime(2026, 10, 16, 0, 0, tzinfo=timezone.utc)