"""Time-based retention for the market data the simulator writes every second.

`market_ticks` grows by one row per instrument per tick and the intraday candle tables
grow with it. Nothing reads a raw tick older than the 24h statistics window, and the
chart filters only reach back a few sessions unless the history seeder put years of
daily bars there. Keeping the whole tick history therefore costs storage without
serving a query, so the runtime prunes it on a schedule.

Daily candles are deliberately not pruned: they are the history the 1D/1W views fall
back to after the intraday windows are gone.
"""

from datetime import datetime, timedelta, timezone

# interval -> days of history to keep. Missing intervals are kept indefinitely.
CANDLE_RETENTION_DAYS = {
    "1m": 30,
    "5m": 180,
    "1h": 730,
}


def retention_cutoffs(
    now: datetime | None = None, tick_retention_days: int = 7
) -> dict[str, datetime]:
    at = now or datetime.now(timezone.utc)
    cutoffs = {"ticks": at - timedelta(days=tick_retention_days)}
    for interval, days in CANDLE_RETENTION_DAYS.items():
        cutoffs[interval] = at - timedelta(days=days)
    return cutoffs


def prune_market_data(session, now: datetime | None = None, tick_retention_days: int = 7) -> dict[str, int]:
    """Delete rows past their retention window. The caller commits.

    Returns the deleted row count per bucket so the caller can log it; a zero for a
    bucket is normal, not an error.
    """
    from sqlalchemy import delete

    from database.models import MarketCandle, MarketTick

    cutoffs = retention_cutoffs(now, tick_retention_days)
    deleted = {
        "ticks": session.execute(
            delete(MarketTick).where(MarketTick.event_time < cutoffs["ticks"])
        ).rowcount,
    }
    for interval in CANDLE_RETENTION_DAYS:
        deleted[interval] = session.execute(
            delete(MarketCandle).where(
                MarketCandle.interval == interval,
                MarketCandle.open_time < cutoffs[interval],
            )
        ).rowcount
    return deleted
