from concurrent.futures import ThreadPoolExecutor

import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from sqlalchemy.orm import sessionmaker

from common.crypto import TokenVerifier
from common.grpc_metrics import install_grpc_metrics
from common.logging import configure_logging
from database.config import DatabaseSettings
from database.session import create_database_engine
from generated import risk_pb2_grpc

from .config import RiskServiceSettings
from .risk_service import RiskServiceServicer


def serve() -> None:
    # pydantic-settings fills required fields from the environment, which pyright cannot see.
    settings = RiskServiceSettings()  # pyright: ignore[reportCallIssue]
    configure_logging(settings.log_level)
    engine = create_database_engine(DatabaseSettings())
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    token_manager = TokenVerifier(settings)
    servicer = RiskServiceServicer(
        session_factory=session_factory,
        token_manager=token_manager,
        wallet_service_url=settings.wallet_service_url,
        market_data_max_age_seconds=settings.market_data_max_age_seconds,
    )

    # gRPC-only service: the interceptor and the listener in common.grpc_metrics are the
    # only thing that makes this process visible to Prometheus.
    metrics = install_grpc_metrics(settings.service_name)
    server = grpc.server(
        ThreadPoolExecutor(max_workers=settings.grpc_workers),
        interceptors=[metrics.interceptor()],
    )
    risk_pb2_grpc.add_RiskServiceServicer_to_server(servicer, server)
    health_servicer = health.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    health_servicer.set("fintech.trading.v1.RiskService", health_pb2.HealthCheckResponse.SERVING)
    server.add_insecure_port(f"[::]:{settings.grpc_port}")
    server.start()
    try:
        server.wait_for_termination()
    finally:
        server.stop(grace=5).wait()
        servicer.close()
        engine.dispose()


if __name__ == "__main__":
    serve()