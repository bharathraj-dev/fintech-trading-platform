import asyncio
import json
import os
import ssl

import httpx
import pytest
import websockets


@pytest.mark.skipif(os.getenv("RUN_TICKER_INTEGRATION") != "1", reason="requires the Phase 3D Compose stack")
def test_websocket_streams_tick_and_top_of_book_through_nginx():
    async def run() -> None:
        # The edge intentionally redirects plaintext API traffic to its TLS listener.
        # Exercise the same origin the browser uses; the Compose edge uses a locally
        # trusted development certificate.
        async with httpx.AsyncClient(base_url="https://nginx:8443", timeout=5, verify=False) as client:
            response = await client.get("/api/market/instruments")
            response.raise_for_status()
            instrument = next(item for item in response.json() if item["symbol"] == "BTC-USD")
            snapshot = await client.get(f"/api/market/snapshot/{instrument['instrument_id']}")
            snapshot.raise_for_status()
            sequence = snapshot.json()["sequence"]
        uri = "wss://nginx:8443/ws/market"
        # The local TLS certificate is issued for nginx's internal hostname; this is a
        # contract test for the edge path, not a browser trust-store test.
        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE
        async with websockets.connect(
            uri,
            origin="https://localhost:8443",
            open_timeout=5,
            ssl=ssl_context,
        ) as socket:
            await socket.send(
                json.dumps(
                    {
                        "instrument_ids": [instrument["instrument_id"]],
                        "depth": 1,
                        "from_sequence": sequence,
                        "correlation_id": "phase3d-test",
                    }
                )
            )
            subscribed = json.loads(await asyncio.wait_for(socket.recv(), timeout=3))
            tick = json.loads(await asyncio.wait_for(socket.recv(), timeout=5))
            book = json.loads(await asyncio.wait_for(socket.recv(), timeout=3))
            assert subscribed["type"] == "subscribed"
            assert tick["type"] == "tick"
            assert tick["sequence"] > sequence
            assert book["type"] == "order_book"
            assert book["bids"][0]["price"] < book["asks"][0]["price"]

    asyncio.run(run())