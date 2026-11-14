import json
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import TickerSettings
from app.main import create_app, parse_client_message, parse_subscription, parse_unsubscribe


class FakeRedis:
    """The smallest slice of redis.asyncio the ticker actually uses."""

    def __init__(self) -> None:
        self.keys: set[str] = set()
        self.ticks: dict[str, list[tuple[str, dict]]] = {}
        self.reads: list[dict[str, str]] = []

    async def ping(self):
        return True

    async def exists(self, key: str) -> bool:
        return key in self.keys

    async def xrange(self, key: str, count: int | None = None):
        entries = self.ticks.get(key, [])
        return entries[:count] if count is not None else entries

    async def xread(self, streams, count: int = 100, block: int | None = None):
        self.reads.append(dict(streams))
        batches = []
        for key in streams:
            pending = self.ticks.get(key)
            if pending:
                batches.append((key, [pending.pop(0)]))
        return batches

    async def aclose(self):
        return None


def _tick(instrument_id, sequence: int) -> dict:
    return {
        "tick_id": f"{instrument_id}-{sequence}",
        "instrument_id": str(instrument_id),
        "event_time": "2026-11-09T12:00:00+00:00",
        "sequence": sequence,
        "bid_price": "100.00",
        "bid_quantity": "1.00000000",
        "ask_price": "100.01",
        "ask_quantity": "1.00000000",
        "last_price": "100.00",
    }


def _settings() -> TickerSettings:
    return TickerSettings(
        redis_url="redis://localhost:6379/0",
        redis_block_ms=100,
        heartbeat_interval_ms=100,
    )


def _receive_until(websocket, wanted: str, limit: int = 40) -> dict:
    for _ in range(limit):
        message = websocket.receive_json()
        if message.get("type") == wanted:
            return message
    raise AssertionError(f"never received a {wanted} frame")


def test_parse_client_message_defaults_to_subscribe_and_rejects_unknown_actions():
    assert parse_client_message({"instrument_ids": []}) == "subscribe"
    assert parse_client_message({"action": "ping"}) == "ping"
    assert parse_client_message({"action": "unsubscribe", "instrument_ids": ["x"]}) == "unsubscribe"
    with pytest.raises(ValueError, match="action"):
        parse_client_message({"action": "resubscribe"})


def test_parse_unsubscribe_normalizes_ids_and_rejects_duplicates():
    instrument_id = uuid4()
    assert parse_unsubscribe({"instrument_ids": [str(instrument_id)]}, 20) == [str(instrument_id)]
    with pytest.raises(ValueError, match="duplicates"):
        parse_unsubscribe({"instrument_ids": [str(instrument_id), str(instrument_id)]}, 20)


def test_parse_subscription_still_defaults_to_the_live_tail():
    instrument_id = uuid4()
    ids, depth, from_sequence = parse_subscription({"instrument_ids": [str(instrument_id)]}, 20)
    assert ids == [str(instrument_id)]
    assert depth == 1
    assert from_sequence is None


def test_ticker_delivers_ticks_unsubscribes_and_answers_ping():
    redis = FakeRedis()
    app = create_app(_settings(), redis_client=redis)
    instrument_id = uuid4()
    stream_key = f"market:ticks:{instrument_id}"
    redis.keys.add(stream_key)
    redis.ticks[stream_key] = [(f"{sequence}-0", {"payload": json.dumps(_tick(instrument_id, sequence))}) for sequence in (1,)]

    with TestClient(app) as client:
        with client.websocket_connect("/ws/market") as websocket:
            websocket.send_json(
                {"action": "subscribe", "instrument_ids": [str(instrument_id)], "depth": 1}
            )
            assert _receive_until(websocket, "subscribed")["instrument_ids"] == [str(instrument_id)]
            assert _receive_until(websocket, "tick")["sequence"] == 1
            assert _receive_until(websocket, "order_book")["instrument_id"] == str(instrument_id)

            websocket.send_json({"action": "unsubscribe", "instrument_ids": [str(instrument_id)]})
            assert _receive_until(websocket, "unsubscribed")["instrument_ids"] == [str(instrument_id)]

            websocket.send_json({"action": "ping"})
            assert _receive_until(websocket, "pong")["type"] == "pong"

            # With nothing subscribed the loop must not keep polling Redis.
            before = len(redis.reads)
            time.sleep(0.2)
            assert len(redis.reads) == before


def test_ticker_sends_a_heartbeat_when_the_stream_is_quiet():
    redis = FakeRedis()
    app = create_app(_settings(), redis_client=redis)
    instrument_id = uuid4()
    stream_key = f"market:ticks:{instrument_id}"
    redis.keys.add(stream_key)

    with TestClient(app) as client:
        with client.websocket_connect("/ws/market") as websocket:
            websocket.send_json({"action": "subscribe", "instrument_ids": [str(instrument_id)]})
            assert _receive_until(websocket, "subscribed")["type"] == "subscribed"

            heartbeat = _receive_until(websocket, "heartbeat")
            assert heartbeat["server_time"]
