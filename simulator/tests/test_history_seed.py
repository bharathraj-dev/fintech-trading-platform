"""Tests for the daily history seeder.

Nothing here touches the network. The provider fetchers are replaced with fakes, so
the tests pin the behaviour that matters: a deterministic offline series, a sane
OHLC shape, a fallback chain that always ends in a usable series, and stable row
identity so re-running the seeder cannot duplicate bars.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from history_seed import (
    DailyBar,
    _bar,
    _provider_symbol,
    _stable_candle_id,
    align_to_increment,
    load_history_file,
    resolve_history,
    roll_up_intraday,
    synthetic_history,
)


def _fake_bar(day: datetime) -> DailyBar:
    return DailyBar(
        open_time=day,
        open_price=Decimal("100"),
        high_price=Decimal("101"),
        low_price=Decimal("99"),
        close_price=Decimal("100.5"),
        volume=Decimal("1000"),
    )


def test_bar_clamps_inconsistent_ohlc_instead_of_dropping_it():
    # Real feeds occasionally report a high below the close after rounding. The bar
    # still has to be stored, otherwise the history gets holes.
    bar = _bar(datetime(2024, 1, 2, tzinfo=timezone.utc), 100, 99, 98, 103, 1000)
    assert bar is not None
    assert bar.high_price == Decimal("103")
    assert bar.low_price == Decimal("98")


def test_bar_rejects_missing_prices():
    assert _bar(datetime(2024, 1, 2, tzinfo=timezone.utc), None, 99, 98, 100, 1000) is None
    assert _bar(datetime(2024, 1, 2, tzinfo=timezone.utc), 0, 99, 98, 100, 1000) is None


def test_synthetic_history_is_deterministic_and_complete():
    first = synthetic_history("AAPL-USD", years=15)
    second = synthetic_history("AAPL-USD", years=15)
    assert len(first) == len(second) > 3000
    assert [bar.close_price for bar in first] == [bar.close_price for bar in second]
    # Weekdays only, and every bar satisfies the table's check constraints.
    for bar in first[:50]:
        assert bar.open_time.weekday() < 5
        assert bar.high_price >= max(bar.open_price, bar.close_price)
        assert bar.low_price <= min(bar.open_price, bar.close_price)
        assert bar.open_time < bar.open_time + timedelta(days=1)


def test_synthetic_history_differs_per_symbol():
    assert synthetic_history("AAPL-USD", 2)[-1].close_price != synthetic_history("MSFT-USD", 2)[-1].close_price


def test_resolve_history_falls_back_to_synthetic_when_every_source_fails(monkeypatch):
    import history_seed

    def boom(ticker, years, timeout=15.0):
        raise OSError("network down")

    monkeypatch.setattr(history_seed, "fetch_yahoo", boom)
    monkeypatch.setattr(history_seed, "fetch_stooq", boom)
    bars, source = resolve_history("AAPL-USD", years=15)
    assert source == "synthetic"
    assert len(bars) > 3000


def test_resolve_history_uses_the_first_source_with_enough_bars(monkeypatch):
    import history_seed

    days = [datetime(2024, 1, 2, tzinfo=timezone.utc) + timedelta(days=index) for index in range(400)]
    monkeypatch.setattr(history_seed, "fetch_yahoo", lambda ticker, years, timeout=15.0: [_fake_bar(day) for day in days])
    monkeypatch.setattr(history_seed, "fetch_stooq", lambda *args, **kwargs: pytest.fail("stooq should not be called"))
    bars, source = resolve_history("AAPL-USD", years=15)
    assert source == "yahoo"
    assert len(bars) == 400


def test_resolve_history_rejects_a_thin_source(monkeypatch):
    import history_seed

    day = datetime(2024, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(history_seed, "fetch_yahoo", lambda ticker, years, timeout=15.0: [_fake_bar(day)])
    monkeypatch.setattr(
        history_seed,
        "fetch_stooq",
        lambda ticker, years, timeout=15.0: [_fake_bar(day + timedelta(days=index)) for index in range(300)],
    )
    bars, source = resolve_history("MSFT-USD", years=15)
    assert source == "stooq"
    assert len(bars) == 300


def test_candle_id_is_stable_and_unique_per_day():
    from uuid import uuid4

    instrument_id = uuid4()
    day = datetime(2024, 1, 2, tzinfo=timezone.utc)
    assert _stable_candle_id(instrument_id, day) == _stable_candle_id(instrument_id, day)
    assert _stable_candle_id(instrument_id, day) != _stable_candle_id(instrument_id, day + timedelta(days=1))
    assert _stable_candle_id(instrument_id, day) != _stable_candle_id(uuid4(), day)
    # The row id is the primary key, and a 5-minute bar can land exactly on midnight,
    # so the interval has to be part of the hash or the two rows collide.
    assert _stable_candle_id(instrument_id, day, "5m") != _stable_candle_id(instrument_id, day, "1d")


def test_provider_symbol_mapping():
    assert _provider_symbol("AAPL-USD") == "AAPL"
    assert _provider_symbol("BTC-USD") == "BTC-USD"
    # Unmapped instruments fall back to the base asset rather than failing.
    assert _provider_symbol("SOL-USD") == "SOL"


def test_align_to_increment_snaps_an_archived_close_onto_the_tick_size():
    # 347.10000610 is what Yahoo returns. Storing that as the live anchor made
    # generate_quote raise on every iteration and the market feed went dead, because
    # it rejects a previous price that is not a clean multiple of the increment.
    anchor = align_to_increment(Decimal("347.10000610"), Decimal("0.01"))
    assert anchor == Decimal("347.10")
    assert (anchor / Decimal("0.01")) == (anchor / Decimal("0.01")).to_integral_value()

    assert align_to_increment(Decimal("80815.45312500"), Decimal("0.01")) == Decimal("80815.45")
    # A missing or nonsense increment falls back to a cent rather than dividing by zero.
    assert align_to_increment(Decimal("12.345"), None) == Decimal("12.35")
    assert align_to_increment(Decimal("12.345"), Decimal("0")) == Decimal("12.35")


def test_export_and_load_round_trip(tmp_path, monkeypatch):
    import history_seed

    day = datetime(2024, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(
        history_seed,
        "resolve_history",
        lambda symbol, years: ([_fake_bar(day + timedelta(days=index)) for index in range(3)], "yahoo"),
    )
    monkeypatch.setattr(
        history_seed,
        "resolve_intraday",
        lambda symbol: [_fake_bar(day + timedelta(minutes=5 * index)) for index in range(4)],
    )
    path = tmp_path / "archive.json"
    summary = history_seed.export_history(str(path), years=1, symbols=["AAPL-USD"])
    assert summary["AAPL-USD"] == "3 bars from yahoo, 4 intraday"

    entry = history_seed.load_history_file(str(path))["AAPL-USD"]
    assert entry.source == "yahoo"
    assert len(entry.daily) == 3
    assert entry.daily[0].open_time == day
    assert entry.daily[0].close_price == Decimal("100.5")
    assert entry.daily[0].volume == Decimal("1000")
    # The intraday block survives the trip with its own interval label.
    assert entry.intraday_interval == "5m"
    assert len(entry.intraday) == 4
    assert entry.intraday[1].open_time == day + timedelta(minutes=5)


def test_load_history_file_skips_malformed_rows(tmp_path):
    path = tmp_path / "archive.json"
    path.write_text(
        '{"version": 2, "AAPL-USD": {"source": "yahoo", "bars": [["not-a-date", 1, 2, 3, 4, 5], '
        '["2024-01-02T00:00:00+00:00", "100", "101", "99", "100.5", "1000"]]}}'
    )
    entry = load_history_file(str(path))["AAPL-USD"]
    assert len(entry.daily) == 1
    assert entry.daily[0].open_time.year == 2024
    # An archive without an intraday block is still valid — that is what an older
    # export (or a feed with no intraday data) looks like.
    assert entry.intraday == []


def test_resolve_intraday_returns_empty_when_the_feed_is_unreachable(monkeypatch):
    import history_seed

    def boom(ticker, window="5d", interval="5m", timeout=15.0):
        raise OSError("network down")

    monkeypatch.setattr(history_seed, "fetch_yahoo_intraday", boom)
    # No synthetic stand-in here: a fabricated intraday curve would be
    # indistinguishable from the live one on the chart.
    assert history_seed.resolve_intraday("AAPL-USD") == []


def test_interval_windows_match_the_table_constraint():
    import history_seed

    # `ck_market_candles_window` requires close_time > open_time, so every interval the
    # seeder can write needs a positive window.
    for interval in ("1m", "5m", "1h", "1d"):
        assert history_seed.INTERVAL_WINDOW[interval] > timedelta(0)


def test_roll_up_folds_the_newest_intraday_session_into_a_daily_bar():
    from history_seed import roll_up_latest_session

    last_daily = datetime(2026, 10, 26, tzinfo=timezone.utc)
    daily = [_fake_bar(last_daily)]
    day = datetime(2026, 10, 27, tzinfo=timezone.utc)
    intraday = [
        DailyBar(day + timedelta(minutes=5 * index), Decimal("100"), Decimal("101"), Decimal("99"), Decimal("100.5"), Decimal("10"))
        for index in range(3)
    ]

    merged = roll_up_latest_session(daily, intraday)
    assert len(merged) == 2
    rolled = merged[-1]
    assert rolled.open_time == day
    assert rolled.open_price == Decimal("100")
    assert rolled.high_price == Decimal("101")
    assert rolled.low_price == Decimal("99")
    assert rolled.volume == Decimal("30")


def test_roll_up_leaves_the_daily_series_alone_when_it_is_already_current():
    from history_seed import roll_up_latest_session

    day = datetime(2026, 10, 27, tzinfo=timezone.utc)
    daily = [_fake_bar(day), _fake_bar(day + timedelta(days=1))]
    intraday = [_fake_bar(day)]
    # The daily bar for that session already exists; re-rolling it would double-count.
    assert roll_up_latest_session(daily, intraday) == daily
    # No intraday archive at all is the common offline case.
    assert roll_up_latest_session(daily, []) == daily


def test_roll_up_intraday_buckets_five_minute_bars_on_utc_hours():
    start = datetime(2026, 10, 27, 9, 30, tzinfo=timezone.utc)
    intraday = [
        DailyBar(
            start + timedelta(minutes=5 * index),
            Decimal("100") + index,
            Decimal("110") + index,
            Decimal("90") + index,
            Decimal("105") + index,
            Decimal("10"),
        )
        for index in range(12)
    ]

    hourly = roll_up_intraday(intraday)

    # 09:30-09:55 and 10:00-10:25 are two whole-hour buckets.
    assert [bar.open_time for bar in hourly] == [
        datetime(2026, 10, 27, 9, 0, tzinfo=timezone.utc),
        datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc),
    ]
    first, second = hourly
    assert first.open_price == Decimal("100")
    assert first.close_price == Decimal("110")
    assert first.high_price == Decimal("115")
    assert first.low_price == Decimal("90")
    assert first.volume == Decimal("60")
    assert second.open_price == Decimal("106")
    assert second.close_price == Decimal("116")
    assert second.high_price == Decimal("121")
    assert second.low_price == Decimal("96")
    assert second.volume == Decimal("60")
    assert roll_up_intraday([]) == []


def test_seed_database_writes_intraday_and_rolls_the_newest_session_up(monkeypatch):
    """`make seed-history` must seed the same intervals the chart offers.

    The live seeder used to write only the daily series, leaving the 1D and 1W filters
    with nothing but bars produced since the container last booted.
    """
    import history_seed
    from types import SimpleNamespace
    from uuid import uuid4

    last_daily = datetime(2026, 10, 26, tzinfo=timezone.utc)
    day = datetime(2026, 10, 27, tzinfo=timezone.utc)
    daily = [_fake_bar(last_daily)]
    intraday = [_fake_bar(day + timedelta(minutes=5 * index)) for index in range(2)]
    instrument = SimpleNamespace(id=uuid4(), symbol="AAPL-USD", price_increment=Decimal("0.01"))

    class _Result:
        def __init__(self, items):
            self._items = items

        def all(self):
            return self._items

    class FakeSession:
        def scalars(self, statement):
            return _Result([instrument])

        def rollback(self):
            pass

    monkeypatch.setattr(history_seed, "resolve_history", lambda symbol, years: (daily, "yahoo"))
    monkeypatch.setattr(history_seed, "resolve_intraday", lambda symbol: intraday)
    stored = []

    def fake_store(session, target, bars, replace=False, interval=history_seed.DAILY_INTERVAL):
        stored.append((interval, list(bars)))
        return len(bars)

    monkeypatch.setattr(history_seed, "store_bars", fake_store)
    anchored = []
    monkeypatch.setattr(
        history_seed, "anchor_market_state", lambda session, target, bars: anchored.append(list(bars))
    )

    report = history_seed.seed_database(FakeSession(), years=1)

    assert [interval for interval, _ in stored] == ["1d", "5m", "1h"]
    # The newest intraday session is folded into a daily bar for that day.
    assert len(stored[0][1]) == 2
    assert stored[0][1][-1].open_time == day
    assert len(stored[1][1]) == 2
    # Hourly candles are derived from the same 5m bars, not a second upstream request.
    assert stored[2][1] == roll_up_intraday(intraday)
    # The live anchor follows whichever series ends last.
    assert len(anchored[0]) == 4
    assert report[0]["source"] == "yahoo +2 5m"
