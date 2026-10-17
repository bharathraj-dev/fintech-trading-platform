from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from simulator.market_contract import candle_payload, tick_payload


def test_tick_payload_serializes_financial_values_as_decimal_strings():
    tick = SimpleNamespace(
        id=uuid4(),
        instrument_id=uuid4(),
        bid_price=Decimal("99.99000000"),
        ask_price=Decimal("100.01000000"),
        last_price=Decimal("100.00000000"),
        bid_quantity=Decimal("2.00000000"),
        ask_quantity=Decimal("3.00000000"),
        last_quantity=Decimal("0.50000000"),
        volume_24h=Decimal("10.50000000"),
        high_24h=Decimal("101.00000000"),
        low_24h=Decimal("98.00000000"),
        event_time=datetime(2026, 10, 15, tzinfo=timezone.utc),
        source="deterministic-simulator",
        sequence=1,
    )

    payload = tick_payload(tick, "TEST-USD")

    assert payload["last_price"] == "100.00000000"
    assert payload["event_time"].endswith("+00:00")
    assert payload["sequence"] == 1


def test_candle_payload_uses_chart_ohlcv_keys():
    candle = SimpleNamespace(
        instrument_id=uuid4(),
        interval="1m",
        open_time=datetime(2026, 10, 15, tzinfo=timezone.utc),
        close_time=datetime(2026, 10, 15, 0, 1, tzinfo=timezone.utc),
        open_price=Decimal("1.00000000"),
        high_price=Decimal("2.00000000"),
        low_price=Decimal("0.50000000"),
        close_price=Decimal("1.50000000"),
        volume=Decimal("4.00000000"),
        tick_count=7,
    )

    payload = candle_payload(candle, "TEST-USD")

    assert (payload["open"], payload["high"], payload["low"], payload["close"]) == (
        "1.00000000", "2.00000000", "0.50000000", "1.50000000"
    )
    assert payload["volume"] == "4.00000000"
    assert payload["tick_count"] == 7