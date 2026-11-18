import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from concurrent.futures import ThreadPoolExecutor

import grpc
import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from redis import Redis
from sqlalchemy.orm import sessionmaker

from common.logging import configure_logging
from database.config import DatabaseSettings
from database.health import check_database_health
from database.session import create_database_engine
from generated import market_pb2_grpc, matching_pb2_grpc

from .config import MarketSettings
from .grpc_service import MarketDataServicer
from .routes import router
from .service import MarketRuntime

from common.metrics import install_metrics

logger = logging.getLogger(__name__)


def create_app(runtime: MarketRuntime, session_factory: sessionmaker, redis_client: Redis) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(runtime.run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="Simulated Market Data Service", lifespan=lifespan)
    app.state.session_factory = session_factory
    app.include_router(router)

    @app.get("/health")
    def health_check() -> JSONResponse:
        try:
            with session_factory() as session:
                database_health = check_database_health(session)
            redis_healthy = bool(redis_client.ping())
            healthy = database_health.status == "healthy" and redis_healthy
            return JSONResponse(
                status_code=200 if healthy else 503,
                content={"status": "healthy" if healthy else "unavailable", "service": "market-service"},
            )
        except Exception:
            logger.exception("Market health check failed")
            return JSONResponse(status_code=503, content={"status": "unavailable", "service": "market-service"})

    install_metrics(app, "market-service")
    return app


def serve() -> None:
    # pydantic-settings fills required fields from the environment, which pyright cannot see.
    settings = MarketSettings()  # pyright: ignore[reportCallIssue]
    configure_logging(settings.log_level)
    engine = create_database_engine(DatabaseSettings())
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    redis_client = Redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2)
    runtime = MarketRuntime(
        session_factory=session_factory,
        redis_client=redis_client,
        seed=settings.simulator_seed,
        tick_interval_seconds=settings.tick_interval_seconds,
        tick_retention_days=settings.tick_retention_days,
        retention_interval_seconds=settings.retention_interval_seconds,
    )
    runtime.seed_catalog()

    # Create matching engine stub for real order book
    matching_channel = grpc.insecure_channel(f"matching-engine:{settings.grpc_port}")
    matching_stub = matching_pb2_grpc.MatchingServiceStub(matching_channel)

    grpc_server = grpc.server(ThreadPoolExecutor(max_workers=16))
    market_pb2_grpc.add_MarketDataServiceServicer_to_server(
        MarketDataServicer(session_factory, redis_client, matching_stub), grpc_server
    )
    health_servicer = health.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, grpc_server)
    health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    health_servicer.set("fintech.trading.v1.MarketDataService", health_pb2.HealthCheckResponse.SERVING)
    if grpc_server.add_insecure_port(f"[::]:{settings.grpc_port}") == 0:
        raise RuntimeError("Unable to bind the Market gRPC port")
    grpc_server.start()
    try:
        uvicorn.run(create_app(runtime, session_factory, redis_client), host="0.0.0.0", port=8000, log_config=None)
    finally:
        grpc_server.stop(grace=5).wait()
        matching_channel.close()
        redis_client.close()
        engine.dispose()


if __name__ == "__main__":
    serve()