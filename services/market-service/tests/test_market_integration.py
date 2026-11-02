import os
from decimal import Decimal

import grpc
import httpx
import pytest

pytest.importorskip("generated.market_pb2", reason="run `make gen-proto` first")
from generated import market_pb2, market_pb2_grpc

# This suite runs inside the Compose network (`make test-integration-stack`), where
# services resolve by name. No service port is published to the host, so a loopback
# address would only ever reach the test process itself.
BASE_URL = "http://market-service:8000"
GRPC_TARGET = "market-service:50052"


@pytest.mark.skipif(os.getenv("RUN_MARKET_INTEGRATION") != "1", reason="requires the running Compose stack")
def test_market_rest_grpc_stream_and_ohlcv_contracts():
    instruments_response = httpx.get(f"{BASE_URL}/api/market/instruments", timeout=5)
    assert instruments_response.status_code == 200
    instruments = instruments_response.json()
    assert {item["symbol"] for item in instruments} >= {"BTC-USD", "ETH-USD", "AAPL-USD"}
    instrument = next(item for item in instruments if item["symbol"] == "BTC-USD")
    assert instrument["last_price"] is not None
    assert instrument["bid_price"] < instrument["ask_price"]
    assert isinstance(instrument["last_price"], str)

    instrument_id = instrument["instrument_id"]
    snapshot_response = httpx.get(
        f"{BASE_URL}/api/market/snapshot/{instrument_id}", timeout=5
    )
    assert snapshot_response.status_code == 200
    snapshot = snapshot_response.json()
    assert snapshot["event_time"].endswith(("Z", "+00:00"))
    assert snapshot["sequence"] > 0
    assert snapshot["last_price"] == instrument["last_price"]

    candles_response = httpx.get(
        f"{BASE_URL}/api/market/candles/{instrument_id}",
        params={"interval": "1m", "limit": 10},
        timeout=5,
    )
    assert candles_response.status_code == 200
    candles = candles_response.json()
    assert candles
    for candle in candles:
        assert Decimal(candle["low"]) <= Decimal(candle["open"])
        assert Decimal(candle["high"]) >= Decimal(candle["close"])
        assert candle["tick_count"] > 0

    channel = grpc.insecure_channel(GRPC_TARGET)
    grpc.channel_ready_future(channel).result(timeout=5)
    stub = market_pb2_grpc.MarketDataServiceStub(channel)
    listed = stub.ListInstruments(market_pb2.ListInstrumentsRequest(), timeout=5)
    assert any(item.instrument_id == instrument_id for item in listed.instruments)

    book = stub.GetOrderBook(
        market_pb2.SubscribeMarketRequest(instrument_ids=[instrument_id], depth=1), timeout=5
    )
    assert len(book.bids) == len(book.asks) == 1
    assert Decimal(book.bids[0].price.value) < Decimal(book.asks[0].price.value)

    stream = stub.StreamMarketData(
        market_pb2.SubscribeMarketRequest(
            instrument_ids=[instrument_id],
            from_sequence=snapshot["sequence"],
        ),
        timeout=5,
    )
    event = next(stream)
    assert event.WhichOneof("event") == "tick"
    assert event.tick.sequence > snapshot["sequence"]
    channel.close()