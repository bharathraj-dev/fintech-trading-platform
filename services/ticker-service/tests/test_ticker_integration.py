import asyncio
import json
import os

import httpx
import pytest
import websockets


@pytest.mark.skipif(os.getenv("RUN_TICKER_INTEGRATION") != "1", reason="requires the Phase 3D Compose stack")
def test_websocket_streams_tick_and_top_of_book_through_nginx():
    async def run() -> None:
        response = httpx.get("http://nginx:8080/api/market/instruments", timeout=5)
        response.raise_for_status()
        instrument = next(item for item in response.json() if item["symbol"] == "BTC-USD")
        snapshot = httpx.get(
            f"http://nginx:8080/api/market/snapshot/{instrument['instrument_id']}",
            timeout=5,
        )
        snapshot.raise_for_status()
        uri = "ws://nginx:8080/ws/market"
        async with websockets.connect(uri, origin="http://localhost:3000", open_timeout=5) as socket:
            await socket.send(
                json.dumps(
                    {
                        "instrument_ids": [instrument["instrument_id"]],
                        "depth": 1,
                        "from_sequence": snapshot.json()["sequence"],
                        "correlation_id": "phase3d-test",
                    }
                )
            )
            subscribed = json.loads(await asyncio.wait_for(socket.recv(), timeout=3))
            tick = json.loads(await asyncio.wait_for(socket.recv(), timeout=5))
            book = json.loads(await asyncio.wait_for(socket.recv(), timeout=3))
            assert subscribed["type"] == "subscribed"
            assert tick["type"] == "tick"
            assert tick["sequence"] > snapshot.json()["sequence"]
            assert book["type"] == "order_book"
            assert book["bids"][0]["price"] < book["asks"][0]["price"]

    asyncio.run(run())