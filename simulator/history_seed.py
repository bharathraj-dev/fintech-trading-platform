"""Seed multi-year daily price history for every active instrument.

Three sources, tried in order, so the feature never hard-fails:

1. Yahoo Finance chart API — real daily OHLC for the last N years.
2. Stooq daily CSV — a second keyless source, used when Yahoo is unavailable.
3. Deterministic synthetic history — same SHA-256-driven approach the intraday
   simulator uses, so an offline machine still gets a coherent 15-year series.

Rows land in `market_candles` with interval `1d`, which keeps the chart read path
identical to the intraday one (`GET /api/market/candles/{id}?interval=1d`). A portable
archive also carries a few sessions of `5m` bars, which is what the 1D and 1W filters
on the chart page need to show a real curve instead of the last few live minutes. Those
same bars are rolled up into `1h` candles so the 1h filter has five sessions of history
too.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import logging
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from math import sqrt
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

# Database imports stay inside the functions that need them so `--export` runs with the
# standard library alone. That matters: the export runs on the host, which has internet
# but no database connection, while the import runs inside the service container, which
# has the database but usually no internet.
if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from database.models import Instrument

logger = logging.getLogger(__name__)

# Bumped when the archive layout changes so an old file can be spotted in a log line.
ARCHIVE_VERSION = 2

DAILY_INTERVAL = "1d"
# Intraday history is what makes the 1D and 1W filters on the chart page real rather
# than a handful of live bars. Yahoo serves 5-minute data for a rolling five sessions.
INTRADAY_INTERVAL = "5m"
INTRADAY_RANGE = "5d"
USER_AGENT = "Mozilla/5.0 (compatible; NorthstarHistorySeed/1.0)"

# How far past `open_time` a candle's window closes. Mirrors `CANDLE_INTERVALS` in the
# simulator: the table's `ck_market_candles_window` check requires close_time > open_time.
INTERVAL_WINDOW: dict[str, timedelta] = {
    DAILY_INTERVAL: timedelta(days=1),
    "1h": timedelta(hours=1),
    INTRADAY_INTERVAL: timedelta(minutes=5),
    "1m": timedelta(minutes=1),
}

# Instrument symbol -> upstream ticker.
PROVIDER_SYMBOLS: dict[str, str] = {
    "AAPL-USD": "AAPL",
    "BTC-USD": "BTC-USD",
    "ETH-USD": "ETH-USD",
    "MSFT-USD": "MSFT",
    "SPY-USD": "SPY",
}


@dataclass(frozen=True)
class DailyBar:
    open_time: datetime
    open_price: Decimal
    high_price: Decimal
    low_price: Decimal
    close_price: Decimal
    volume: Decimal


@dataclass(frozen=True)
class ArchiveEntry:
    """One symbol's slice of a portable archive: years of daily bars, days of intraday."""

    daily: list[DailyBar]
    source: str
    intraday: list[DailyBar] = field(default_factory=list)
    intraday_interval: str = INTRADAY_INTERVAL


def _provider_symbol(symbol: str) -> str:
    return PROVIDER_SYMBOLS.get(symbol, symbol.split("-")[0])


def _decimal(value: object) -> Decimal | None:
    try:
        result = Decimal(str(value))
    except Exception:
        return None
    # NUMERIC(24,8) is the storage width for MONEY.
    return result.quantize(Decimal("0.00000001")) if result > 0 else None


def _bar(open_time: datetime, o, h, lo, c, v) -> DailyBar | None:
    open_price = _decimal(o)
    high_price = _decimal(h)
    low_price = _decimal(lo)
    close_price = _decimal(c)
    if open_price is None or high_price is None or low_price is None or close_price is None:
        return None
    # Clamp instead of rejecting. Upstream feeds occasionally print a high below the
    # close after rounding, and dropping those rows punched holes in otherwise
    # continuous history (the chart then drew a straight line across the gap).
    high_price = max(high_price, open_price, close_price)
    low_price = min(low_price, open_price, close_price)
    return DailyBar(
        open_time=open_time,
        open_price=open_price,
        high_price=high_price,
        low_price=low_price,
        close_price=close_price,
        volume=(_decimal(v) or Decimal("0")).quantize(Decimal("0.00000001")),
    )


def _yahoo_bars(ticker: str, window: str, interval: str, timeout: float, daily: bool) -> list[DailyBar]:
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
        f"?range={window}&interval={interval}"
    )
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    result = payload["chart"]["result"][0]
    timestamps = result["timestamp"]
    quote = result["indicators"]["quote"][0]
    bars: list[DailyBar] = []
    for index, stamp in enumerate(timestamps):
        open_time = datetime.fromtimestamp(stamp, tz=timezone.utc)
        if daily:
            # Daily bars are day buckets, not instants: the archive keys on midnight UTC.
            open_time = open_time.replace(hour=0, minute=0, second=0, microsecond=0)
        bar = _bar(
            open_time,
            quote["open"][index],
            quote["high"][index],
            quote["low"][index],
            quote["close"][index],
            quote["volume"][index],
        )
        if bar is not None:
            bars.append(bar)
    return bars


def fetch_yahoo(ticker: str, years: int, timeout: float = 15.0) -> list[DailyBar]:
    return _yahoo_bars(ticker, f"{years}y", DAILY_INTERVAL, timeout, daily=True)


def fetch_yahoo_intraday(
    ticker: str,
    window: str = INTRADAY_RANGE,
    interval: str = INTRADAY_INTERVAL,
    timeout: float = 15.0,
) -> list[DailyBar]:
    return _yahoo_bars(ticker, window, interval, timeout, daily=False)


def fetch_stooq(ticker: str, years: int, timeout: float = 15.0) -> list[DailyBar]:
    daily = ticker.lower().replace("-", "")
    url = f"https://stooq.com/q/d/l/?s={daily}.us&i=d"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        text = response.read().decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    cutoff = datetime.now(timezone.utc) - timedelta(days=365 * years + 5)
    bars: list[DailyBar] = []
    for row in reader:
        try:
            open_time = datetime.strptime(row["Date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except (KeyError, ValueError):
            continue
        if open_time < cutoff:
            continue
        bar = _bar(open_time, row.get("Open"), row.get("High"), row.get("Low"), row.get("Close"), row.get("Volume"))
        if bar is not None:
            bars.append(bar)
    return bars


def _entropy(seed: str, symbol: str, index: int) -> float:
    """Deterministic uniform in (0, 1) — matches the simulator's hashing approach."""
    digest = hashlib.sha256(f"{seed}:{symbol}:{index}".encode()).hexdigest()
    return (int(digest[:12], 16) + 1) / (16**12 + 1)


def align_to_increment(price: Decimal, increment: Decimal | None) -> Decimal:
    """Snap an archived close onto the instrument's tick size.

    `generate_quote` rejects a previous price that is not a clean multiple of the
    increment, so an unsnapped anchor (347.10000610 against a 0.01 tick) made every
    simulator iteration raise and the live feed go dead.
    """
    step = Decimal(increment) if increment and Decimal(increment) > 0 else Decimal("0.01")
    snapped = (price / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step
    return snapped if snapped > 0 else step


def synthetic_history(symbol: str, years: int, seed: str = "fintech-sim-v1") -> list[DailyBar]:
    """Geometric random walk over weekdays, deterministic per (seed, symbol)."""
    start_price = {"BTC-USD": 800.0, "ETH-USD": 60.0}.get(symbol, 25.0)
    annual_drift, annual_vol = 0.09, 0.28
    daily_drift = annual_drift / 252
    daily_vol = annual_vol / sqrt(252)
    now = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    start = now - timedelta(days=365 * years + 5)

    bars: list[DailyBar] = []
    price = start_price
    day, index = start, 0
    while day <= now:
        if day.weekday() < 5:
            shock = _entropy(seed, symbol, index) * 2 - 1
            price = max(0.5, price * (1 + daily_drift + daily_vol * shock))
            open_price = price * (1 + (_entropy(seed, symbol, index + 1_000_000) - 0.5) * 0.01)
            close_price = price
            high_price = max(open_price, close_price) * (1 + _entropy(seed, symbol, index + 2_000_000) * 0.008)
            low_price = min(open_price, close_price) * (1 - _entropy(seed, symbol, index + 3_000_000) * 0.008)
            volume = 500_000 + _entropy(seed, symbol, index + 4_000_000) * 4_500_000
            bar = _bar(
                day,
                round(open_price, 4),
                round(high_price, 4),
                round(low_price, 4),
                round(close_price, 4),
                round(volume, 2),
            )
            if bar is not None:
                bars.append(bar)
            index += 1
        day += timedelta(days=1)
    return bars


def resolve_history(symbol: str, years: int) -> tuple[list[DailyBar], str]:
    ticker = _provider_symbol(symbol)
    for source, fetch in (("yahoo", fetch_yahoo), ("stooq", fetch_stooq)):
        try:
            bars = fetch(ticker, years)
        # OSError covers timeouts, DNS failures and dropped connections (URLError and
        # HTTPError are subclasses); ValueError covers malformed JSON and CSV. Without
        # the broad net a single timeout aborted the whole seed instead of falling
        # through to the next source.
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            logger.warning("history source %s failed for %s: %s", source, ticker, error)
            continue
        if len(bars) > 250:
            return bars, source
        logger.warning("history source %s returned %s bars for %s", source, len(bars), ticker)
    return synthetic_history(symbol, years), "synthetic"


def resolve_intraday(symbol: str) -> list[DailyBar]:
    """Best-effort 5-minute history for the 1D and 1W chart filters.

    Unlike the daily series there is no synthetic fallback: a fabricated intraday
    curve would be indistinguishable from the live one in the UI. An empty list just
    means the chart falls back to the live rows the simulator produces.
    """
    ticker = _provider_symbol(symbol)
    try:
        return fetch_yahoo_intraday(ticker)
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        logger.warning("intraday history unavailable for %s: %s", ticker, error)
        return []


def roll_up_latest_session(daily: list[DailyBar], intraday: list[DailyBar]) -> list[DailyBar]:
    """Fold the newest intraday session into a daily bar.

    The upstream daily series usually lags by one session while the 5-minute feed
    already has it, so without this the chart ends a session behind the live quote —
    the ticker says 347.10 and the chart says 343.91, which reads as a bug.

    Volume is the sum of the session's 5-minute bars. A session still in progress rolls
    up as a partial day; the next import replaces it with the provider's own daily bar.
    """
    if not intraday or not daily:
        return daily
    intraday_sorted = sorted(intraday, key=lambda bar: bar.open_time)
    daily_sorted = sorted(daily, key=lambda bar: bar.open_time)
    last_day = intraday_sorted[-1].open_time.replace(hour=0, minute=0, second=0, microsecond=0)
    if daily_sorted[-1].open_time >= last_day:
        return daily
    session_bars = [
        bar for bar in intraday_sorted if bar.open_time.replace(hour=0, minute=0, second=0, microsecond=0) == last_day
    ]
    if not session_bars:
        return daily
    rolled = DailyBar(
        open_time=last_day,
        open_price=session_bars[0].open_price,
        high_price=max(bar.high_price for bar in session_bars),
        low_price=min(bar.low_price for bar in session_bars),
        close_price=session_bars[-1].close_price,
        volume=sum((bar.volume for bar in session_bars), Decimal("0")),
    )
    return [*daily, rolled]


def roll_up_intraday(intraday: list[DailyBar], interval: str = "1h") -> list[DailyBar]:
    """Aggregate 5-minute bars into whole-hour candles.

    The 1h chart asks for 120 bars (five sessions) but the seeder wrote only 5m and
    daily rows, so that filter showed nothing but the bars the simulator produced since
    it last booted. Hourly bars are derived from the intraday feed instead of a second
    upstream request, and buckets align to UTC hours exactly as `CANDLE_INTERVALS` does
    in the live generator.
    """
    if interval != "1h":
        raise ValueError(f"unsupported intraday roll-up interval: {interval}")
    if not intraday:
        return []
    buckets: dict[datetime, list[DailyBar]] = {}
    for bar in sorted(intraday, key=lambda item: item.open_time):
        bucket = bar.open_time.replace(minute=0, second=0, microsecond=0)
        buckets.setdefault(bucket, []).append(bar)
    rolled: list[DailyBar] = []
    for start in sorted(buckets):
        session_bars = buckets[start]
        rolled.append(
            DailyBar(
                open_time=start,
                open_price=session_bars[0].open_price,
                high_price=max(bar.high_price for bar in session_bars),
                low_price=min(bar.low_price for bar in session_bars),
                close_price=session_bars[-1].close_price,
                volume=sum((bar.volume for bar in session_bars), Decimal("0")),
            )
        )
    return rolled


def store_bars(
    session: "Session",
    instrument: "Instrument",
    bars: list[DailyBar],
    replace: bool = False,
    interval: str = DAILY_INTERVAL,
) -> int:
    """Insert candles at `interval`, skipping rows that already exist."""
    from sqlalchemy import delete
    from sqlalchemy.dialects.postgresql import insert

    from database.models import MarketCandle, MarketTick

    if not bars:
        return 0
    if replace:
        # Needed by the host-fetch import: identical (instrument, interval, open_time)
        # rows may already exist from a synthetic run, and `ON CONFLICT DO NOTHING`
        # would keep the simulated series instead of the real one.
        session.execute(
            delete(MarketCandle).where(
                MarketCandle.instrument_id == instrument.id,
                MarketCandle.interval == interval,
            )
        )
        if interval == DAILY_INTERVAL:
            # A daily import re-bases the whole instrument, so everything else has to go
            # too. The intraday rows and raw ticks are denominated in the old price
            # scale, and keeping them reported a "24h change" of +50% that never happened.
            session.execute(delete(MarketCandle).where(MarketCandle.instrument_id == instrument.id))
            session.execute(delete(MarketTick).where(MarketTick.instrument_id == instrument.id))
    window = INTERVAL_WINDOW.get(interval, timedelta(days=1))
    payload = [
        {
            "id": _stable_candle_id(instrument.id, bar.open_time, interval),
            "instrument_id": instrument.id,
            "interval": interval,
            "open_time": bar.open_time,
            "close_time": bar.open_time + window,
            "open_price": bar.open_price,
            "high_price": bar.high_price,
            "low_price": bar.low_price,
            "close_price": bar.close_price,
            "volume": bar.volume,
            "tick_count": 0,
        }
        for bar in bars
    ]
    statement = insert(MarketCandle).values(payload).on_conflict_do_nothing(
        index_elements=["instrument_id", "interval", "open_time"]
    )
    session.execute(statement)
    session.commit()
    return len(payload)


def anchor_market_state(session: "Session", instrument: "Instrument", bars: list[DailyBar]) -> None:
    """Point the live simulated quote at the newest archived close.

    Without this the Markets page keeps trading wherever the simulation happened to
    drift to, while the History page ends somewhere else — the same instrument showing
    two prices.

    The price must be snapped to the instrument's tick size first. Archived closes carry
    eight decimals (347.10000610), and the quote engine rejects a previous price that is
    not a clean multiple of `price_increment`, which stalled the whole simulator on every
    iteration instead of merely looking wrong.
    """
    from sqlalchemy import update

    from database.models import MarketState

    if not bars:
        return
    latest = max(bars, key=lambda bar: bar.open_time)
    anchor = align_to_increment(latest.close_price, instrument.price_increment)
    session.execute(
        update(MarketState).where(MarketState.instrument_id == instrument.id).values(last_price=anchor)
    )
    session.commit()


def _stable_candle_id(instrument_id: UUID, open_time: datetime, interval: str = DAILY_INTERVAL) -> UUID:
    # The interval is part of the hash: a 5-minute bar can land exactly on midnight UTC,
    # and the row id is the primary key, so omitting it would collide with the daily bar.
    digest = hashlib.sha256(f"{interval}:{instrument_id}:{open_time.isoformat()}".encode()).hexdigest()
    return UUID(digest[:32])


def seed_database(session: "Session", years: int = 15, replace: bool = False) -> list[dict[str, object]]:
    from sqlalchemy import select

    from database.models import Instrument

    instruments = session.scalars(select(Instrument).where(Instrument.status == "active")).all()
    report: list[dict[str, object]] = []
    for instrument in instruments:
        try:
            bars, source = resolve_history(instrument.symbol, years)
            # The live seeder used to stop at the daily series, so the 1D and 1W chart
            # filters had nothing but whatever the simulator had produced since boot.
            # Intraday is best-effort (see resolve_intraday); an empty list just means
            # the chart keeps using the daily bars and the live tail.
            intraday = resolve_intraday(instrument.symbol)
            bars = roll_up_latest_session(bars, intraday)
            rows = store_bars(session, instrument, bars, replace=replace)
            intraday_rows = store_bars(
                session, instrument, intraday, replace=replace, interval=INTRADAY_INTERVAL
            )
            store_bars(session, instrument, roll_up_intraday(intraday), replace=replace, interval="1h")
            anchor_market_state(session, instrument, bars + intraday)
        except Exception as error:  # one bad symbol must not abort the rest
            logger.exception("history seed failed for %s", instrument.symbol)
            report.append({"symbol": instrument.symbol, "rows": 0, "source": f"error: {error}"})
            session.rollback()
            continue
        note = source if not intraday_rows else f"{source} +{intraday_rows} {INTRADAY_INTERVAL}"
        report.append({"symbol": instrument.symbol, "rows": rows, "source": note})
    return report


def export_history(path: str, years: int = 15, symbols: list[str] | None = None) -> dict[str, str]:
    """Fetch on a machine with internet and write a portable JSON archive."""
    targets = symbols or list(PROVIDER_SYMBOLS)
    payload: dict[str, object] = {"version": ARCHIVE_VERSION}
    summary: dict[str, str] = {}
    for symbol in targets:
        bars, source = resolve_history(symbol, years)
        intraday = resolve_intraday(symbol)
        payload[symbol] = {
            "source": source,
            "bars": [_row(bar) for bar in bars],
            "intraday": {"interval": INTRADAY_INTERVAL, "bars": [_row(bar) for bar in intraday]},
        }
        summary[symbol] = f"{len(bars)} bars from {source}"
        if intraday:
            summary[symbol] += f", {len(intraday)} intraday"
    Path(path).write_text(json.dumps(payload), encoding="utf-8")
    return summary


def _row(bar: DailyBar) -> list[str]:
    return [
        bar.open_time.isoformat(),
        str(bar.open_price),
        str(bar.high_price),
        str(bar.low_price),
        str(bar.close_price),
        str(bar.volume),
    ]


def _rows_to_bars(rows: Sequence[Sequence[Any]], symbol: str) -> list[DailyBar]:
    bars: list[DailyBar] = []
    for row in rows:
        try:
            bars.append(
                DailyBar(
                    open_time=datetime.fromisoformat(row[0]),
                    open_price=Decimal(str(row[1])),
                    high_price=Decimal(str(row[2])),
                    low_price=Decimal(str(row[3])),
                    close_price=Decimal(str(row[4])),
                    volume=Decimal(str(row[5])),
                )
            )
        except (IndexError, TypeError, ValueError):
            logger.warning("skipping malformed bar for %s", symbol)
    return bars


def load_history_file(path: str) -> dict[str, ArchiveEntry]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    archive: dict[str, ArchiveEntry] = {}
    for symbol, entry in payload.items():
        if symbol == "version" or not isinstance(entry, dict):
            continue
        intraday = entry.get("intraday") or {}
        archive[symbol] = ArchiveEntry(
            daily=_rows_to_bars(entry.get("bars", []), symbol),
            source=str(entry.get("source", "file")),
            intraday=_rows_to_bars(intraday.get("bars", []), symbol),
            intraday_interval=str(intraday.get("interval", INTRADAY_INTERVAL)),
        )
    return archive


def seed_from_file(session: "Session", path: str, replace: bool = False) -> list[dict[str, object]]:
    """Import an archive written by `export_history`, matching on instrument symbol."""
    from sqlalchemy import select

    from database.models import Instrument

    report: list[dict[str, object]] = []
    for symbol, entry in load_history_file(path).items():
        instrument = session.scalar(select(Instrument).where(Instrument.symbol == symbol))
        if instrument is None:
            report.append({"symbol": symbol, "rows": 0, "source": "no instrument with this symbol"})
            continue
        # Daily first: a `replace` daily import re-bases the instrument and wipes every
        # other interval, so intraday written first would be deleted straight away.
        bars = roll_up_latest_session(entry.daily, entry.intraday)
        rows = store_bars(session, instrument, bars, replace=replace)
        intraday_rows = store_bars(
            session, instrument, entry.intraday, replace=replace, interval=entry.intraday_interval
        )
        store_bars(session, instrument, roll_up_intraday(entry.intraday), replace=replace, interval="1h")
        # Intraday is usually a session fresher than the daily series (upstream daily
        # bars lag by one session), so anchor on whichever series ends last. Otherwise
        # the live quote restarts from a yesterday close and jumps at the chart's edge.
        anchor_market_state(session, instrument, bars + entry.intraday)
        note = entry.source if not intraday_rows else f"{entry.source} +{intraday_rows} {entry.intraday_interval}"
        report.append({"symbol": symbol, "rows": rows, "source": note})
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed multi-year daily price history.")
    parser.add_argument("--years", type=int, default=15)
    parser.add_argument("--export", metavar="PATH", help="fetch to a JSON archive (no database needed)")
    parser.add_argument("--from-file", dest="from_file", metavar="PATH", help="import a JSON archive")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="delete existing bars for each instrument before inserting",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.export:
        for symbol, note in export_history(args.export, years=args.years).items():
            logger.info("%-10s %s", symbol, note)
        logger.info("archive written to %s", args.export)
        return

    from database.config import DatabaseSettings
    from database.session import create_database_engine
    from sqlalchemy.orm import Session

    engine = create_database_engine(DatabaseSettings())
    with Session(engine) as session:
        report = (
            seed_from_file(session, args.from_file, replace=args.replace)
            if args.from_file
            else seed_database(session, years=args.years, replace=args.replace)
        )
        for entry in report:
            logger.info("%-10s %6s rows  source=%s", entry["symbol"], entry["rows"], entry["source"])
    engine.dispose()


if __name__ == "__main__":
    main()
