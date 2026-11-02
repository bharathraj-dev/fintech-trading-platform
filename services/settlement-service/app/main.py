"""Settlement service entrypoint.

The HTTP surface exists for operators, not for traffic: `/health` reports queue
depth and the state of the worker thread, so a stuck queue is visible without
opening a database session by hand.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from threading import Thread

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from common.logging import configure_logging
from database.health import check_database_health
from database.session import create_database_engine

from .clients import PortfolioClient, WalletClient
from .config import SettlementSettings
from .settler import SettlementRunner, queue_counts

# pydantic-settings fills required fields from the environment, which pyright cannot see.
settings = SettlementSettings()  # pyright: ignore[reportCallIssue]
configure_logging(settings.log_level)
logger = logging.getLogger(__name__)

engine = create_database_engine(settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@asynccontextmanager
async def lifespan(application: FastAPI):
    wallet = WalletClient(
        settings.wallet_service_url,
        settings.order_service_token,
        settings.settlement_timeout_seconds,
    )
    portfolio = PortfolioClient(
        settings.portfolio_grpc_target,
        settings.order_service_token,
        settings.settlement_timeout_seconds,
    )
    runner = SettlementRunner(SessionLocal, wallet, portfolio, settings)
    application.state.runner = runner

    worker = Thread(target=runner.serve, name="settlement-loop", daemon=True)
    if settings.settlement_enabled:
        worker.start()
    else:
        logger.warning("settlement worker is disabled (SETTLEMENT_ENABLED=false)")
    try:
        yield
    finally:
        runner.stop()
        if worker.is_alive():
            worker.join(timeout=settings.settlement_timeout_seconds + 5)
        wallet.close()
        portfolio.close()


app = FastAPI(title="Northstar Trading Platform - Settlement", lifespan=lifespan)
app.state.runner = None


@app.get("/health")
def health():
    with SessionLocal() as session:
        result = check_database_health(session)
        try:
            pending, failed = queue_counts(session)
        except SQLAlchemyError:
            # Reported separately from connectivity: an unmigrated database is
            # reachable but cannot settle anything.
            session.rollback()
            pending, failed = None, None

    runner = app.state.runner
    healthy = result.status == "healthy" and pending is not None
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "healthy" if healthy else "unavailable",
            "service": settings.service_name,
            "database": result.status,
            "queue": {"pending": pending, "failed": failed},
            "worker": runner.status() if runner is not None else None,
            "enabled": settings.settlement_enabled,
        },
    )


# --- Prometheus metrics -------------------------------------------------------
from common.metrics import install_metrics  # noqa: E402

install_metrics(app, settings.service_name)
