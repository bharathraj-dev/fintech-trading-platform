import logging
import threading
from concurrent.futures import ThreadPoolExecutor

import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from sqlalchemy.orm import sessionmaker

from common.grpc_metrics import install_grpc_metrics
from database.config import DatabaseSettings
from database.session import create_database_engine
from generated import market_pb2_grpc, matching_pb2_grpc

from .config import MatchingSettings
from .engine import MatchingEngine
from .service import MatchingServicer

logger = logging.getLogger(__name__)


def serve() -> None:
    # pydantic-settings fills required fields from the environment, which pyright cannot see.
    settings = MatchingSettings()  # pyright: ignore[reportCallIssue]
    engine = create_database_engine(DatabaseSettings(database_url=settings.database_url))
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    market_channel = grpc.insecure_channel(settings.market_grpc_target)
    market_stub = market_pb2_grpc.MarketDataServiceStub(market_channel)
    matching_engine = MatchingEngine(session_factory, market_stub)
    servicer = MatchingServicer(
        matching_engine,
        settings.order_service_token.get_secret_value(),
        market_stub,
    )

    # gRPC-only service: the interceptor and the listener in common.grpc_metrics are the
    # only thing that makes this process visible to Prometheus.
    metrics = install_grpc_metrics("matching-engine")
    server = grpc.server(
        ThreadPoolExecutor(max_workers=settings.grpc_workers),
        interceptors=[metrics.interceptor()],
    )
    matching_pb2_grpc.add_MatchingServiceServicer_to_server(servicer, server)
    health_servicer = health.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    health_servicer.set("fintech.trading.v1.MatchingService", health_pb2.HealthCheckResponse.SERVING)
    if server.add_insecure_port(f"[::]:{settings.grpc_port}") == 0:
        raise RuntimeError("Unable to bind the Matching gRPC port")
    server.start()

    watcher = threading.Thread(target=servicer.watch_market, name="matching-market-watch", daemon=True)
    expiry_worker = threading.Thread(
        target=servicer.expire_day_orders,
        args=(settings.day_expiry_poll_seconds,),
        name="matching-day-expiry",
        daemon=True,
    )
    watcher.start()
    expiry_worker.start()
    try:
        server.wait_for_termination()
    finally:
        servicer.stop()
        server.stop(grace=5).wait()
        market_channel.close()
        engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    serve()