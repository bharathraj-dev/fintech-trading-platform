import asyncio
import contextlib
import json
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import grpc
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from redis.exceptions import RedisError

from .config import TickerSettings
from generated import market_pb2, market_pb2_grpc

logger = logging.getLogger(__name__)

CLIENT_ACTIONS = {"subscribe", "unsubscribe", "ping"}
_TIMEOUT = object()


class OrderBookPoller:
    """Poll the market service for real order book updates."""
    
    def __init__(self, market_grpc_url: str, poll_interval_ms: int) -> None:
        self.market_grpc_url = market_grpc_url
        self.poll_interval = poll_interval_ms / 1000.0
        self._channel: grpc.aio.Channel | None = None
        self._stub: market_pb2_grpc.MarketDataServiceStub | None = None
        self._tasks: dict[str, asyncio.Task] = {}
        self._running = False
    
    async def start(self) -> None:
        self._channel = grpc.aio.insecure_channel(self.market_grpc_url)
        self._stub = market_pb2_grpc.MarketDataServiceStub(self._channel)
        self._running = True
    
    async def stop(self) -> None:
        self._running = False
        for task in self._tasks.values():
            task.cancel()
        for task in self._tasks.values():
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()
        if self._channel:
            await self._channel.close()
            self._channel = None
        self._stub = None
    
    def _instrument_key(self, instrument_id: str, depth: int) -> str:
        return f"{instrument_id}:{depth}"
    
    async def subscribe(self, instrument_id: str, depth: int, send_callback) -> None:
        """Start polling order book for an instrument."""
        if depth <= 1:
            return  # No need for real order book at depth 1
        key = self._instrument_key(instrument_id, depth)
        if key in self._tasks:
            return
        
        async def poll_loop():
            while self._running:
                try:
                    request = market_pb2.SubscribeMarketRequest(
                        instrument_ids=[instrument_id],
                        depth=depth,
                        correlation_id=f"ob-{instrument_id}-{depth}"
                    )
                    book = await self._stub.GetOrderBook(request, timeout=2)
                    await send_callback({
                        "type": "order_book",
                        "snapshot_id": book.snapshot_id,
                        "instrument_id": book.instrument_id,
                        "event_time": book.event_time.isoformat() if book.event_time.seconds else datetime.now(timezone.utc).isoformat(),
                        "sequence": book.sequence,
                        "bids": [{"price": lvl.price.value, "quantity": lvl.quantity.value, "order_count": lvl.order_count} for lvl in book.bids],
                        "asks": [{"price": lvl.price.value, "quantity": lvl.quantity.value, "order_count": lvl.order_count} for lvl in book.asks],
                    })
                except grpc.RpcError as e:
                    if e.code() not in (grpc.StatusCode.CANCELLED, grpc.StatusCode.DEADLINE_EXCEEDED):
                        logger.warning("Order book poll failed for %s: %s", key, e.code())
                except Exception:
                    logger.exception("Order book poll error for %s", key)
                await asyncio.sleep(self.poll_interval)
        
        self._tasks[key] = asyncio.create_task(poll_loop())
    
    async def unsubscribe(self, instrument_id: str, depth: int) -> None:
        """Stop polling order book for an instrument."""
        key = self._instrument_key(instrument_id, depth)
        task = self._tasks.pop(key, None)
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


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


def generate_depth_ladder(
    bid_price_raw: str | float | Decimal,
    ask_price_raw: str | float | Decimal,
    bid_qty_raw: str | float | Decimal,
    ask_qty_raw: str | float | Decimal,
    depth: int,
) -> tuple[list[dict], list[dict]]:
    try:
        bp = Decimal(str(bid_price_raw))
        ap = Decimal(str(ask_price_raw))
        bq = Decimal(str(bid_qty_raw))
        aq = Decimal(str(ask_qty_raw))
    except Exception:
        return (
            [{"side": "bid", "price": str(bid_price_raw), "quantity": str(bid_qty_raw), "order_count": 1}],
            [{"side": "ask", "price": str(ask_price_raw), "quantity": str(ask_qty_raw), "order_count": 1}],
        )

    if depth <= 1:
        return (
            [{"side": "bid", "price": format(bp, "f"), "quantity": format(bq, "f"), "order_count": 1}],
            [{"side": "ask", "price": format(ap, "f"), "quantity": format(aq, "f"), "order_count": 1}],
        )

    spread = max(Decimal("0.01"), ap - bp)
    step = max(Decimal("0.01"), (spread / Decimal("2")).quantize(Decimal("0.01")))
    bids: list[dict] = []
    asks: list[dict] = []

    for i in range(depth):
        level_bp = max(Decimal("0.01"), bp - Decimal(i) * step)
        level_ap = ap + Decimal(i) * step
        multiplier = Decimal("1.0") + Decimal(i) * Decimal("0.35")
        level_bq = (bq * multiplier).quantize(Decimal("0.0001"))
        level_aq = (aq * multiplier).quantize(Decimal("0.0001"))
        bids.append({"side": "bid", "price": format(level_bp, "f"), "quantity": format(level_bq, "f"), "order_count": 1 + i})
        asks.append({"side": "ask", "price": format(level_ap, "f"), "quantity": format(level_aq, "f"), "order_count": 1 + i})

    return bids, asks


def parse_subscription(payload: object, maximum_instruments: int) -> tuple[list[str], int, int | None]:
    if not isinstance(payload, dict):
        raise ValueError("Subscription must be a JSON object")
    depth = payload.get("depth", 1)
    # `None` means "no sequence requested": follow the live tail. A fresh subscriber
    # cannot know a sequence number, so defaulting this to 0 made every new connection
    # replay from the start of the stream and get rejected once the stream had advanced.
    from_sequence = payload.get("from_sequence")
    normalized_ids = _normalized_instrument_ids(payload, maximum_instruments)
    if not isinstance(depth, int) or isinstance(depth, bool) or depth < 0 or depth > 20:
        raise ValueError("Depth must be an integer between 0 and 20")
    if from_sequence is not None:
        if not isinstance(from_sequence, int) or isinstance(from_sequence, bool) or not 0 <= from_sequence < 2**64:
            raise ValueError("from_sequence must be an unsigned 64-bit integer")
    return normalized_ids, max(depth, 1), from_sequence


def create_app(settings: TickerSettings | None = None, redis_client: Redis | None = None) -> FastAPI:
    active_settings = settings or TickerSettings()
    poller = OrderBookPoller(active_settings.market_grpc_url, active_settings.order_book_poll_ms)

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
        # Start order book poller
        await poller.start()
        try:
            yield
        finally:
            await poller.stop()
            if app.state.owns_redis:
                await client.aclose()

    app = FastAPI(title="Simulated Market Ticker", lifespan=lifespan)
    app.state.poller = poller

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
        stream_depths: dict[str, int] = {}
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
                for instrument_id in removed:
                    depth = stream_depths.pop(f"market:ticks:{instrument_id}", 1)
                    await app.state.poller.unsubscribe(instrument_id, depth)
                await websocket.send_json({"type": "unsubscribed", "instrument_ids": removed})
                return True

            instrument_ids, depth, from_sequence = parse_subscription(
                payload, active_settings.max_subscribed_instruments
            )
            resolved: dict[str, str] = {}
            for instrument_id in instrument_ids:
                stream_key = f"market:ticks:{instrument_id}"
                stream_depths[stream_key] = depth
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
            # Start real order book polling for instruments with depth > 1
            for instrument_id in instrument_ids:
                if depth > 1:
                    await app.state.poller.subscribe(instrument_id, depth, websocket.send_json)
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
                        current_depth = stream_depths.get(stream_key, 1)
                        # Only generate synthetic order book for depth 1 (no real order book)
                        if current_depth <= 1:
                            bids, asks = generate_depth_ladder(
                                tick["bid_price"],
                                tick["ask_price"],
                                tick["bid_quantity"],
                                tick["ask_quantity"],
                                current_depth,
                            )
                            await websocket.send_json(
                                {
                                    "type": "order_book",
                                    "snapshot_id": tick["tick_id"],
                                    "instrument_id": tick["instrument_id"],
                                    "event_time": tick["event_time"],
                                    "sequence": tick["sequence"],
                                    "bids": bids,
                                    "asks": asks,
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
