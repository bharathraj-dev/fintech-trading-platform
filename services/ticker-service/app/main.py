import asyncio
import contextlib
import json
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import UUID

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from redis.exceptions import RedisError

from .config import TickerSettings

logger = logging.getLogger(__name__)

CLIENT_ACTIONS = {"subscribe", "unsubscribe", "ping"}
_TIMEOUT = object()


def _normalized_instrument_ids(payload: object, maximum_instruments: int) -> list[str]:
    instrument_ids = payload.get("instrument_ids") if isinstance(payload, dict) else None
    if not isinstance(instrument_ids, list) or not instrument_ids:
        raise ValueError("instrument_ids must be a non-empty list")
    if not all(isinstance(value, str) for value in instrument_ids):
        raise ValueError("instrument_ids must be UUID strings")
    if len(instrument_ids) > maximum_instruments or len(set(instrument_ids)) != len(instrument_ids):
        raise ValueError("instrument_ids exceed the limit or contain duplicates")
    try:
        normalized_ids = [str(UUID(value)) for value in instrument_ids]
    except ValueError as error:
        raise ValueError("instrument_ids must be UUID strings") from error
    return normalized_ids


def parse_client_message(payload: object) -> str:
    if not isinstance(payload, dict):
        raise ValueError("Message must be a JSON object")
    action = payload.get("action", "subscribe")
    if not isinstance(action, str) or action not in CLIENT_ACTIONS:
        raise ValueError("action must be subscribe, unsubscribe or ping")
    return action


def parse_unsubscribe(payload: object, maximum_instruments: int) -> list[str]:
    if not isinstance(payload, dict):
        raise ValueError("Unsubscribe must be a JSON object")
    return _normalized_instrument_ids(payload, maximum_instruments)


def parse_subscription(payload: object, maximum_instruments: int) -> tuple[list[str], int, int | None]:
    if not isinstance(payload, dict):
        raise ValueError("Subscription must be a JSON object")
    depth = payload.get("depth", 1)
    # `None` means "no sequence requested": follow the live tail. A fresh subscriber
    # cannot know a sequence number, so defaulting this to 0 made every new connection
    # replay from the start of the stream and get rejected once the stream had advanced.
    from_sequence = payload.get("from_sequence")
    normalized_ids = _normalized_instrument_ids(payload, maximum_instruments)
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
        redis = app.state.redis
        streams: dict[str, str] = {}
        actions: asyncio.Queue = asyncio.Queue()
        heartbeat_seconds = active_settings.heartbeat_interval_ms / 1000

        async def reader() -> None:
            try:
                while True:
                    await actions.put(await websocket.receive_json())
            except WebSocketDisconnect:
                await actions.put(None)
            except Exception:
                await actions.put(None)

        async def apply(payload: object) -> bool:
            """Apply one client action. False means the socket must be closed."""
            action = parse_client_message(payload)
            if action == "ping":
                await websocket.send_json({"type": "pong"})
                return True
            if action == "unsubscribe":
                instrument_ids = parse_unsubscribe(payload, active_settings.max_subscribed_instruments)
                removed = [
                    instrument_id
                    for instrument_id in instrument_ids
                    if streams.pop(f"market:ticks:{instrument_id}", None) is not None
                ]
                await websocket.send_json({"type": "unsubscribed", "instrument_ids": removed})
                return True

            instrument_ids, depth, from_sequence = parse_subscription(
                payload, active_settings.max_subscribed_instruments
            )
            resolved: dict[str, str] = {}
            for instrument_id in instrument_ids:
                stream_key = f"market:ticks:{instrument_id}"
                if stream_key in streams:
                    resolved[stream_key] = streams[stream_key]
                    continue
                if from_sequence is None:
                    # Follow the live tail. `$` asks Redis for entries added after the
                    # subscription, which is what a browser opening the market view
                    # actually wants; replaying history is a separate, explicit request.
                    if not await redis.exists(stream_key):
                        await websocket.close(code=1008, reason="Unknown or inactive instrument")
                        return False
                    resolved[stream_key] = "$"
                    continue
                first_entry = await redis.xrange(stream_key, count=1)
                if not first_entry:
                    await websocket.close(code=1008, reason="Unknown or inactive instrument")
                    return False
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
                    return False
                resolved[stream_key] = f"{from_sequence}-0"
            streams.update(resolved)
            await websocket.send_json(
                {
                    "type": "subscribed",
                    "instrument_ids": instrument_ids,
                    "depth": depth,
                    "from_sequence": from_sequence,
                }
            )
            return True

        reader_task = asyncio.create_task(reader())
        last_sent = time.monotonic()
        try:
            while True:
                while True:
                    try:
                        payload = actions.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                    if payload is None:
                        return
                    if not await apply(payload):
                        return
                if not streams:
                    # Nothing subscribed: wait for a control message without polling
                    # Redis, but keep the socket answerable and the heartbeat alive.
                    try:
                        payload = await asyncio.wait_for(actions.get(), timeout=0.05)
                    except asyncio.TimeoutError:
                        payload = _TIMEOUT
                    if payload is _TIMEOUT:
                        if time.monotonic() - last_sent >= heartbeat_seconds:
                            await websocket.send_json(
                                {"type": "heartbeat", "server_time": datetime.now(timezone.utc).isoformat()}
                            )
                            last_sent = time.monotonic()
                        continue
                    if payload is None:
                        return
                    if not await apply(payload):
                        return
                    continue

                entries = await redis.xread(
                    dict(streams), count=100, block=active_settings.redis_block_ms
                )
                if not entries:
                    if time.monotonic() - last_sent >= heartbeat_seconds:
                        await websocket.send_json(
                            {"type": "heartbeat", "server_time": datetime.now(timezone.utc).isoformat()}
                        )
                        last_sent = time.monotonic()
                    continue
                for stream_key, messages in entries:
                    # The client may have unsubscribed while this read was in flight.
                    if stream_key not in streams:
                        continue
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
                        last_sent = time.monotonic()
        except WebSocketDisconnect:
            return
        except RedisError:
            logger.exception("Ticker Redis stream failed")
            await websocket.close(code=1013, reason="Market stream is temporarily unavailable")
        except (json.JSONDecodeError, KeyError, TypeError):
            logger.exception("Ticker received an invalid market stream event")
            await websocket.close(code=1011, reason="Market event is invalid")
        finally:
            reader_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reader_task

    return app


app = create_app()

# --- Prometheus metrics -------------------------------------------------------
from common.metrics import install_metrics  # noqa: E402

install_metrics(app, "ticker-service")
