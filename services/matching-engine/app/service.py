import logging
import threading
from hmac import compare_digest
from uuid import UUID, uuid5
from datetime import datetime, timezone

import grpc
from sqlalchemy.exc import SQLAlchemyError

from generated import market_pb2, matching_pb2

from .engine import MatchingEngine, MatchingError, _set_decimal

logger = logging.getLogger(__name__)


class MatchingServicer:
    def __init__(self, engine: MatchingEngine, order_service_token: str, market_stub) -> None:
        self.engine = engine
        self.order_service_token = order_service_token
        self.market_stub = market_stub
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def _authorize(self, context) -> None:
        metadata = dict(context.invocation_metadata())
        supplied = metadata.get("x-internal-service-token", "")
        if not supplied or not compare_digest(supplied, self.order_service_token):
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "Order service authentication required")

    def SubmitOrder(self, request, context):
        self._authorize(context)
        try:
            status = self.engine.submit(request)
            return matching_pb2.SubmitOrderResponse(status=status, correlation_id=request.correlation_id)
        except MatchingError as error:
            context.abort(error.code, error.message)
        except SQLAlchemyError:
            logger.exception("Matching submission database operation failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Matching order could not be persisted")

    def CancelOrder(self, request, context):
        self._authorize(context)
        try:
            status = self.engine.cancel(request)
            return matching_pb2.CancelOrderResponse(status=status, correlation_id=request.correlation_id)
        except MatchingError as error:
            context.abort(error.code, error.message)
        except SQLAlchemyError:
            logger.exception("Matching cancellation database operation failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Matching cancellation could not be persisted")

    def GetOrder(self, request, context):
        self._authorize(context)
        try:
            return self.engine.get_order(request)
        except MatchingError as error:
            context.abort(error.code, error.message)
        except SQLAlchemyError:
            logger.exception("Matching order lookup failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Matching order lookup is unavailable")

    def StreamExecutionEvents(self, request, context):
        self._authorize(context)
        try:
            yield from self.engine.stream_events(request, context)
        except SQLAlchemyError:
            logger.exception("Matching event replay query failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Matching execution replay is unavailable")

    def watch_market(self) -> None:
        request = market_pb2.SubscribeMarketRequest(correlation_id="matching-stop-trigger-watch")
        while not self._stop.is_set():
            try:
                for event in self.market_stub.StreamMarketData(request, timeout=30):
                    if self._stop.is_set():
                        return
                    if event.WhichOneof("event") == "tick":
                        self.engine.trigger_market_tick(event.tick)
            except grpc.RpcError as error:
                if error.code() not in {grpc.StatusCode.CANCELLED, grpc.StatusCode.DEADLINE_EXCEEDED}:
                    logger.warning("Market stream disconnected; Matching will reconnect: %s", error.code())
            except Exception:
                logger.exception("Matching stop-order market watcher failed")
            self._stop.wait(0.5)

    def expire_day_orders(self, poll_seconds: float) -> None:
        while not self._stop.is_set():
            try:
                self.engine.expire_due_orders()
            except Exception:
                logger.exception("Matching DAY order expiry pass failed")
            self._stop.wait(poll_seconds)

    def GetOrderBook(self, request, context):
        """Return real order book depth from the matching engine."""
        self._authorize(context)
        if len(request.instrument_ids) != 1:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Exactly one instrument_id is required")
        if request.depth > 20:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Maximum depth is 20")
        try:
            instrument_id = UUID(request.instrument_ids[0])
        except ValueError:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "instrument_id must be a UUID")
            return market_pb2.OrderBookSnapshot()
        
        depth = max(1, min(request.depth or 1, 20))
        try:
            bids, asks = self.engine.get_order_book(instrument_id, depth)
        except Exception:
            logger.exception("Failed to build order book")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Order book is temporarily unavailable")
            return market_pb2.OrderBookSnapshot()
        
        snapshot = market_pb2.OrderBookSnapshot(
            snapshot_id=str(uuid5(instrument_id, f"book:{int(datetime.now(timezone.utc).timestamp() * 1000)}")),
            instrument_id=str(instrument_id),
            sequence=0,  # Matching engine doesn't maintain a sequence for the book
        )
        snapshot.event_time.FromDatetime(datetime.now(timezone.utc))
        
        for price, qty, count in bids:
            bid = snapshot.bids.add(side=market_pb2.PRICE_SIDE_BID, order_count=count)
            _set_decimal(bid.price, price)
            _set_decimal(bid.quantity, qty)
        
        for price, qty, count in asks:
            ask = snapshot.asks.add(side=market_pb2.PRICE_SIDE_ASK, order_count=count)
            _set_decimal(ask.price, price)
            _set_decimal(ask.quantity, qty)
        
        return snapshot