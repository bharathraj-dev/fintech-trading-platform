import json
import logging
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from redis.exceptions import RedisError

from .config import TickerSettings

logger = logging.getLogger(__name__)


def parse_subscription(payload: object, maximum_instruments: int) -> tuple[list[str], int, int | None]:
    if not isinstance(payload, dict):
        raise ValueError("Subscription must be a JSON object")
    instrument_ids = payload.get("instrument_ids")
    depth = payload.get("depth", 1)
    # `None` means "no sequence requested": follow the live tail. A fresh subscriber
    # cannot know a sequence number, so defaulting this to 0 made every new connection
    # replay from the start of the stream and get rejected once the stream had advanced.
    from_sequence = payload.get("from_sequence")
    if not isinstance(instrument_ids, list) or not instrument_ids:
        raise ValueError("instrument_ids must be a non-empty list")
    if not all(isinstance(value, str) for value in instrument_ids):
        raise ValueError("instrument_ids must be UUID strings")
    if len(instrument_ids) > maximum_instruments or len(set(instrument_ids)) != len(instrument_ids):
        raise ValueError("instrument_ids exceed the limit or contain duplicates")
    try:
        normalized_ids = [str(UUID(value)) for value in instrument_ids if isinstance(value, str)]
    except ValueError as error:
        raise ValueError("instrument_ids must be UUID strings") from error
    if len(normalized_ids) != len(instrument_ids):
        raise ValueError("instrument_ids must be UUID strings")
    if not isinstance(depth, int) or isinstance(depth, bool) or depth not in (0, 1):
        raise ValueError("The deterministic simulator supports depth 1 only")
    if from_sequence is not None:
        if not isinstance(from_sequence, int) or isinstance(from_sequence, bool) or not 0 <= from_sequence < 2**64:
            raise ValueError("from_sequence must be an unsigned 64-bit integer")
    return normalized_ids, max(depth, 1), from_sequence


def create_app(settings: TickerSettings | None = None, redis_client: Redis | None = None) -> FastAPI:
    active_settings = settings or TickerSettings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        client = redis_client or Redis.from_url(
            active_settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=5,
        )
        app.state.redis = client
        app.state.owns_redis = redis_client is None
        yield
        if app.state.owns_redis:
            await client.aclose()

    app = FastAPI(title="Simulated Market Ticker", lifespan=lifespan)

    @app.get("/health")
    async def health() -> JSONResponse:
        try:
            await app.state.redis.ping()
            return JSONResponse(status_code=200, content={"status": "healthy", "service": "ticker-service"})
        except RedisError:
            return JSONResponse(status_code=503, content={"status": "unavailable", "service": "ticker-service"})

    @app.websocket("/ws/market")
    async def market_stream(websocket: WebSocket) -> None:
        origin = websocket.headers.get("origin")
        if origin and origin not in active_settings.origin_set:
            await websocket.close(code=1008, reason="Origin is not allowed")
            return
        await websocket.accept()
        try:
            payload = await websocket.receive_json()
            try:
                instrument_ids, depth, from_sequence = parse_subscription(
                    payload, active_settings.max_subscribed_instruments
                )
            except ValueError as error:
                await websocket.close(code=1008, reason=str(error)[:120])
                return

            redis = app.state.redis
            streams = {}
            for instrument_id in instrument_ids:
                stream_key = f"market:ticks:{instrument_id}"
                if from_sequence is None:
                    # Follow the live tail. `$` asks Redis for entries added after the
                    # subscription, which is what a browser opening the market view
                    # actually wants; replaying history is a separate, explicit request.
                    if not await redis.exists(stream_key):
                        await websocket.close(code=1008, reason="Unknown or inactive instrument")
                        return
                    streams[stream_key] = "$"
                    continue
                first_entry = await redis.xrange(stream_key, count=1)
                if not first_entry:
                    await websocket.close(code=1008, reason="Unknown or inactive instrument")
                    return
                first_sequence = int(first_entry[0][0].split("-")[0])
                if from_sequence + 1 < first_sequence:
                    await websocket.send_json(
                        {
                            "type": "resync_required",
                            "instrument_id": instrument_id,
                            "from_sequence": from_sequence,
                            "earliest_sequence": first_sequence,
                        }
                    )
                    await websocket.close(code=1013, reason="Requested sequence is no longer retained")
                    return
                streams[stream_key] = f"{from_sequence}-0"

            await websocket.send_json(
                {"type": "subscribed", "instrument_ids": instrument_ids, "depth": depth, "from_sequence": from_sequence}
            )
            while True:
                entries = await redis.xread(streams, count=100, block=active_settings.redis_block_ms)
                for stream_key, messages in entries:
                    for entry_id, fields in messages:
                        streams[stream_key] = entry_id
                        tick = json.loads(fields["payload"])
                        await websocket.send_json({"type": "tick", **tick})
                        await websocket.send_json(
                            {
                                "type": "order_book",
                                "snapshot_id": tick["tick_id"],
                                "instrument_id": tick["instrument_id"],
                                "event_time": tick["event_time"],
                                "sequence": tick["sequence"],
                                "bids": [
                                    {"side": "bid", "price": tick["bid_price"], "quantity": tick["bid_quantity"], "order_count": 1}
                                ],
                                "asks": [
                                    {"side": "ask", "price": tick["ask_price"], "quantity": tick["ask_quantity"], "order_count": 1}
                                ],
                            }
                        )
        except WebSocketDisconnect:
            return
        except RedisError:
            logger.exception("Ticker Redis stream failed")
            await websocket.close(code=1013, reason="Market stream is temporarily unavailable")
        except (json.JSONDecodeError, KeyError, TypeError):
            logger.exception("Ticker received an invalid market stream event")
            await websocket.close(code=1011, reason="Market event is invalid")

    return app


app = create_app()

# --- Prometheus metrics -------------------------------------------------------
from common.metrics import install_metrics  # noqa: E402

install_metrics(app, "ticker-service")
