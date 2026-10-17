import logging
import threading
import time
from hmac import compare_digest

import grpc
from google.protobuf.json_format import ParseDict
from sqlalchemy.exc import SQLAlchemyError

from generated import market_pb2, matching_pb2

from .engine import MatchingEngine, MatchingError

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