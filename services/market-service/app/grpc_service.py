import json
import logging
from datetime import datetime
from uuid import UUID, uuid5

import grpc
from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from database.models import Instrument
from generated import market_pb2, market_pb2_grpc, matching_pb2

logger = logging.getLogger(__name__)


STATUS_VALUES = {
    "active": market_pb2.INSTRUMENT_STATUS_ACTIVE,
    "halted": market_pb2.INSTRUMENT_STATUS_HALTED,
    "suspended": market_pb2.INSTRUMENT_STATUS_SUSPENDED,
    "delisted": market_pb2.INSTRUMENT_STATUS_DELISTED,
}


STATUS_VALUES = {
    "active": market_pb2.INSTRUMENT_STATUS_ACTIVE,
    "halted": market_pb2.INSTRUMENT_STATUS_HALTED,
    "suspended": market_pb2.INSTRUMENT_STATUS_SUSPENDED,
    "delisted": market_pb2.INSTRUMENT_STATUS_DELISTED,
}


def _set_decimal(target, value) -> None:
    target.value = format(value, "f")
    target.scale = 8


def _instrument_to_proto(instrument: Instrument):
    result = market_pb2.Instrument(
        instrument_id=str(instrument.id),
        symbol=instrument.symbol,
        base_asset=instrument.base_asset,
        quote_asset=instrument.quote_asset,
        venue=instrument.venue,
        status=STATUS_VALUES[instrument.status],
    )
    for field in (
        "price_increment",
        "quantity_increment",
        "minimum_order_quantity",
        "maximum_order_quantity",
    ):
        _set_decimal(getattr(result, field), getattr(instrument, field))
    result.updated_at.FromDatetime(instrument.updated_at)
    return result


def _tick_to_proto(payload: dict):
    tick = market_pb2.MarketTick(
        tick_id=payload["tick_id"],
        instrument_id=payload["instrument_id"],
        symbol=payload["symbol"],
        source=payload["source"],
        sequence=payload["sequence"],
    )
    for field in (
        "bid_price",
        "ask_price",
        "last_price",
        "bid_quantity",
        "ask_quantity",
        "last_quantity",
        "volume_24h",
        "high_24h",
        "low_24h",
    ):
        value = getattr(tick, field)
        value.value = payload[field]
        value.scale = 8
    tick.event_time.FromDatetime(datetime.fromisoformat(payload["event_time"]))
    return tick


class MarketDataServicer(market_pb2_grpc.MarketDataServiceServicer):
    def __init__(self, session_factory: sessionmaker, redis_client: Redis, matching_stub=None) -> None:
        self.session_factory = session_factory
        self.redis = redis_client
        self.matching_stub = matching_stub

    def ListInstruments(self, request, context):
        if request.status not in (
            market_pb2.INSTRUMENT_STATUS_UNSPECIFIED,
            *STATUS_VALUES.values(),
        ):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Unknown instrument status")
        with self.session_factory() as session:
            query = select(Instrument)
            if request.status != market_pb2.INSTRUMENT_STATUS_UNSPECIFIED:
                requested_status = market_pb2.InstrumentStatus.Name(request.status).removeprefix("INSTRUMENT_STATUS_").lower()
                query = query.where(Instrument.status == requested_status)
            if request.venue:
                query = query.where(Instrument.venue == request.venue)
            instruments = session.scalars(query.order_by(Instrument.symbol)).all()
            response = market_pb2.ListInstrumentsResponse(correlation_id=request.correlation_id)
            response.instruments.extend(_instrument_to_proto(instrument) for instrument in instruments)
            return response

    def StreamMarketData(self, request, context):
        if len(request.instrument_ids) > 50:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "At most 50 instruments may be subscribed")
        try:
            requested_ids = {UUID(value) for value in request.instrument_ids}
        except ValueError:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "instrument_ids must be UUIDs")
            return

        with self.session_factory() as session:
            query = select(Instrument).where(Instrument.status == "active")
            if requested_ids:
                query = query.where(Instrument.id.in_(requested_ids))
            instruments = session.scalars(query.order_by(Instrument.symbol)).all()
        if requested_ids and len(instruments) != len(requested_ids):
            context.abort(grpc.StatusCode.NOT_FOUND, "An instrument is unknown or inactive")
        if not instruments:
            context.abort(grpc.StatusCode.NOT_FOUND, "No active instruments are available")

        stream_keys = {f"market:ticks:{instrument.id}": f"{request.from_sequence}-0" for instrument in instruments}
        try:
            for stream_key, _ in stream_keys.items():
                # redis-py 6.4.0 annotates the sync client's stream reads as Awaitable[Any] | Any,
                # so every use of their results needs a suppression until that stub is fixed.
                first_entry = self.redis.xrange(stream_key, count=1)
                if first_entry and request.from_sequence + 1 < int(first_entry[0][0].split("-")[0]):  # pyright: ignore[reportIndexIssue]
                    context.abort(grpc.StatusCode.OUT_OF_RANGE, "Requested market sequence has expired from the stream")
            while context.is_active():
                entries = self.redis.xread(stream_keys, count=100, block=1000)  # pyright: ignore[reportArgumentType]
                for stream_key, messages in entries:  # pyright: ignore[reportGeneralTypeIssues]
                    for entry_id, fields in messages:
                        stream_keys[stream_key] = entry_id
                        payload = json.loads(fields["payload"])
                        yield market_pb2.MarketEvent(tick=_tick_to_proto(payload))
        except grpc.RpcError:
            raise
        except Exception:
            context.abort(grpc.StatusCode.UNAVAILABLE, "Market stream is temporarily unavailable")

    def GetOrderBook(self, request, context: grpc.ServicerContext):
        """Return real order book from the matching engine."""
        if len(request.instrument_ids) != 1:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Exactly one instrument_id is required")
        if request.depth > 20:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Maximum depth is 20")
        try:
            instrument_id = UUID(request.instrument_ids[0])
        except ValueError:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "instrument_id must be a UUID")
            return market_pb2.OrderBookSnapshot()

        with self.session_factory() as session:
            instrument = session.get(Instrument, instrument_id)
        if instrument is None or instrument.status != "active":
            context.abort(grpc.StatusCode.NOT_FOUND, "Active instrument not found")

        # Delegate to matching engine for real order book
        if self.matching_stub is None:
            context.abort(grpc.StatusCode.UNAVAILABLE, "Matching engine is not configured")
            return market_pb2.OrderBookSnapshot()

        depth = max(1, min(request.depth or 1, 20))
        matching_request = matching_pb2.SubscribeMarketRequest(
            instrument_ids=[str(instrument_id)],
            depth=depth,
            correlation_id=f"book-{uuid5(instrument_id, 'get-order-book')}"
        )
        try:
            book = self.matching_stub.GetOrderBook(matching_request, timeout=2)
        except grpc.RpcError as error:
            if error.code() == grpc.StatusCode.UNAVAILABLE:
                context.abort(grpc.StatusCode.UNAVAILABLE, "Matching engine is unavailable")
            elif error.code() == grpc.StatusCode.PERMISSION_DENIED:
                context.abort(grpc.StatusCode.UNAVAILABLE, "Matching engine authentication failed")
            else:
                logger.exception("Matching engine order book error")
                context.abort(grpc.StatusCode.INTERNAL, "Order book query failed")
            return market_pb2.OrderBookSnapshot()

        return book