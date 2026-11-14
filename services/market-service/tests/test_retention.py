from datetime import datetime, timedelta, timezone

from app.retention import CANDLE_RETENTION_DAYS, prune_market_data, retention_cutoffs

NOW = datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)


class _Result:
    rowcount = 3


class FakeSession:
    def __init__(self) -> None:
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return _Result()


def test_cutoffs_keep_daily_history_and_window_the_rest():
    cutoffs = retention_cutoffs(NOW, tick_retention_days=7)

    assert cutoffs["ticks"] == NOW - timedelta(days=7)
    assert cutoffs["1m"] == NOW - timedelta(days=30)
    assert cutoffs["5m"] == NOW - timedelta(days=180)
    assert cutoffs["1h"] == NOW - timedelta(days=730)
    # Daily candles are the fallback history once intraday rows are gone.
    assert "1d" not in cutoffs
    assert set(cutoffs) == {"ticks", *CANDLE_RETENTION_DAYS}


def test_prune_deletes_ticks_and_intraday_candles_only():
    session = FakeSession()

    deleted = prune_market_data(session, now=NOW, tick_retention_days=7)

    assert set(deleted) == {"ticks", "1m", "5m", "1h"}
    assert all(count == 3 for count in deleted.values())
    assert len(session.statements) == 4

    compiled = [
        str(statement.compile(compile_kwargs={"literal_binds": True}))
        for statement in session.statements
    ]
    assert "market_ticks" in compiled[0]
    candle_sql = " ".join(compiled[1:])
    assert "'1m'" in candle_sql
    assert "'5m'" in candle_sql
    assert "'1h'" in candle_sql
    assert "'1d'" not in candle_sql
