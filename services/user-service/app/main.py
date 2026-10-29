from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.orm import sessionmaker

from common.crypto import TokenManager
from common.logging import configure_logging
from common.settings import get_settings
from database.health import check_database_health
from database.session import create_database_engine

from .routes import router

DEVELOPMENT_INTERNAL_SERVICE_TOKEN = "local_dev_order_wallet_token_change_me"

settings = get_settings()
configure_logging(settings.log_level)
engine = create_database_engine(settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
app = FastAPI(title="Simulated Trading User Service")
app.state.session_factory = SessionLocal
app.state.token_manager = TokenManager(settings)
app.state.internal_service_token = (
    settings.order_service_token.get_secret_value()
    if settings.order_service_token
    else DEVELOPMENT_INTERNAL_SERVICE_TOKEN
)
app.state.require_kyc_for_trading = settings.require_kyc_for_trading
app.include_router(router)


@app.get("/health")
def health() -> JSONResponse:
    with SessionLocal() as session:
        result = check_database_health(session)
    return JSONResponse(status_code=200 if result.status == "healthy" else 503, content={"status": result.status, "service": settings.service_name, "detail": result.detail})

# --- Prometheus metrics -------------------------------------------------------
from common.metrics import install_metrics  # noqa: E402

install_metrics(app, "user-service")
