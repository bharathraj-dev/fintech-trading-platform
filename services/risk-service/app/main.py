from concurrent.futures import ThreadPoolExecutor

import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from sqlalchemy.orm import sessionmaker

from common.crypto import TokenVerifier
from common.logging import configure_logging
from database.config import DatabaseSettings
from database.session import create_database_engine
from generated import market_pb2_grpc, portfolio_pb2_grpc, risk_pb2_grpc

from .config import RiskServiceSettings
from .risk_service import RiskServiceServicer


def serve() -> None:
    settings = RiskServiceSettings()
    configure_logging(settings.log_level)
    engine = create_database_engine(DatabaseSettings())
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    token_manager = TokenVerifier(settings)
    portfolio_channel = grpc.insecure_channel(settings.portfolio_grpc_target)
    market_channel = grpc.insecure_channel(settings.market_grpc_target)
    servicer = RiskServiceServicer(
        session_factory=session_factory,
        token_manager=token_manager,
        order_service_token=settings.order_service_token.get_secret_value(),
        wallet_service_url=settings.wallet_service_url,
        market_service_url=settings.market_service_url,
        portfolio_stub=portfolio_pb2_grpc.PortfolioServiceStub(portfolio_channel),
        market_stub=market_pb2_grpc.MarketDataServiceStub(market_channel),
        market_data_max_age_seconds=settings.market_data_max_age_seconds,
    )

    server = grpc.server(ThreadPoolExecutor(max_workers=settings.grpc_workers))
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
        portfolio_channel.close()
        market_channel.close()
        engine.dispose()


if __name__ == "__main__":
    serve()