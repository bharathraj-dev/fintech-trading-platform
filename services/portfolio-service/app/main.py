import logging
import threading
from concurrent.futures import ThreadPoolExecutor

import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from sqlalchemy.orm import sessionmaker

from common.crypto import TokenVerifier
from common.grpc_metrics import install_grpc_metrics
from common.logging import configure_logging
from database.config import DatabaseSettings
from database.session import create_database_engine
from generated import portfolio_pb2_grpc

from .config import PortfolioSettings
from .reconcile import PositionReconciler
from .service import PortfolioServicer

logger = logging.getLogger(__name__)


def serve() -> None:
    # pydantic-settings fills required fields from the environment, which pyright cannot see.
    settings = PortfolioSettings()  # pyright: ignore[reportCallIssue]
    configure_logging(settings.log_level)
    engine = create_database_engine(DatabaseSettings(database_url=settings.database_url))
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    servicer = PortfolioServicer(
        session_factory=session_factory,
        token_verifier=TokenVerifier(settings),
        order_service_token=settings.order_service_token.get_secret_value(),
        wallet_service_url=settings.wallet_service_url,
        market_service_url=settings.market_service_url,
        market_data_max_age_seconds=settings.market_data_max_age_seconds,
    )

    # gRPC-only service: the interceptor and the listener in common.grpc_metrics are the
    # only thing that makes this process visible to Prometheus.
    metrics = install_grpc_metrics("portfolio-service")
    server = grpc.server(ThreadPoolExecutor(max_workers=16), interceptors=[metrics.interceptor()])
    portfolio_pb2_grpc.add_PortfolioServiceServicer_to_server(servicer, server)
    health_servicer = health.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    health_servicer.set("fintech.trading.v1.PortfolioService", health_pb2.HealthCheckResponse.SERVING)
    if server.add_insecure_port(f"[::]:{settings.grpc_port}") == 0:
        raise RuntimeError("Unable to bind the Portfolio gRPC port")
    reconciler = PositionReconciler(
        session_factory=session_factory,
        wallet_service_url=settings.wallet_service_url,
        market_service_url=settings.market_service_url,
        service_token=settings.order_service_token.get_secret_value(),
        interval_seconds=settings.reconciliation_interval_seconds,
        repair=settings.reconciliation_repair,
    )
    worker = None
    if settings.reconciliation_enabled:
        worker = threading.Thread(target=reconciler.serve, name="position-reconciler", daemon=True)
        worker.start()
    server.start()
    try:
        server.wait_for_termination()
    finally:
        reconciler.stop()
        server.stop(grace=5).wait()
        if worker is not None and worker.is_alive():
            worker.join(timeout=10)
        servicer.close()
        reconciler.close()
        engine.dispose()


if __name__ == "__main__":
    serve()