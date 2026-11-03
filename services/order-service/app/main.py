from contextlib import asynccontextmanager
import threading

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.orm import sessionmaker

from common.crypto import TokenVerifier
from common.logging import configure_logging
from database.health import check_database_health
from database.session import create_database_engine

from .config import OrderSettings
from .grpc_client import ServiceIntegrationClient
from .reconcile import OrderStateReconciler
from .routes import router

# pydantic-settings fills required fields from the environment, which pyright cannot see.
settings = OrderSettings()  # pyright: ignore[reportCallIssue]
configure_logging(settings.log_level)
engine = create_database_engine(settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
integration_client = ServiceIntegrationClient(settings)
reconciler = OrderStateReconciler(
    SessionLocal,
    integration_client,
    interval_seconds=settings.order_reconciliation_interval_seconds,
)
reconciler_worker: threading.Thread | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global reconciler_worker
    if settings.order_reconciliation_enabled:
        reconciler_worker = threading.Thread(target=reconciler.serve, name="order-state-reconciler", daemon=True)
        reconciler_worker.start()
    yield
    reconciler.stop()
    if reconciler_worker is not None and reconciler_worker.is_alive():
        reconciler_worker.join(timeout=10)
    integration_client.close()
    engine.dispose()


app = FastAPI(title="FinTech Trading Platform - Order Service", lifespan=lifespan)
app.state.session_factory = SessionLocal
app.state.token_manager = TokenVerifier(settings)
app.state.integration_client = integration_client
app.state.order_service_token = settings.order_service_token.get_secret_value()
app.state.require_kyc_for_trading = settings.require_kyc_for_trading
app.state.enable_risk_check = settings.enable_risk_check

app.include_router(router)


@app.get("/health")
def health() -> JSONResponse:
    with SessionLocal() as session:
        result = check_database_health(session)
    return JSONResponse(
        status_code=200 if result.status == "healthy" else 503,
        content={"status": result.status, "service": settings.service_name, "detail": result.detail},
    )


# --- Prometheus metrics -------------------------------------------------------
from common.metrics import install_metrics  # noqa: E402

install_metrics(app, "order-service")
