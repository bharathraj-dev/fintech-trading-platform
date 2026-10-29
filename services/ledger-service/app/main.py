from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.orm import sessionmaker

from common.crypto import TokenVerifier
from common.logging import configure_logging
from common.settings import get_settings
from database.health import check_database_health
from database.session import create_database_engine

from .routes import router

settings = get_settings()
configure_logging(settings.log_level)
engine = create_database_engine(settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

app = FastAPI(title="FinTech Trading Platform - Ledger Service")
app.state.session_factory = SessionLocal
app.state.token_manager = TokenVerifier(settings)
app.state.internal_service_token = (
    settings.order_service_token.get_secret_value() if settings.order_service_token else None
)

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

install_metrics(app, "ledger-service")
