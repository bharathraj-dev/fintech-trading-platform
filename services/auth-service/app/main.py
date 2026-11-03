from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.orm import sessionmaker

from common.crypto import TokenManager
from common.logging import configure_logging
from common.mail import build_mail_transport
from common.settings import get_settings
from database.health import check_database_health
from database.session import create_database_engine

from .routes import router

settings = get_settings()
configure_logging(settings.log_level)
engine = create_database_engine(settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
app = FastAPI(title="Simulated Trading Authentication Service")
app.state.session_factory = SessionLocal
app.state.token_manager = TokenManager(settings)
# Built once, at startup: a provider that is configured but unusable (no key) fails
# here instead of at the first signup, where nobody would see it.
app.state.mail_transport = build_mail_transport(settings)
# Read per request so a deployment can change token lifetimes or the dev-only
# action-token exposure without a code change.
app.state.auth_settings = settings
app.include_router(router)


@app.get("/health")
def health() -> JSONResponse:
    with SessionLocal() as session:
        result = check_database_health(session)
    return JSONResponse(status_code=200 if result.status == "healthy" else 503, content={"status": result.status, "service": settings.service_name, "detail": result.detail})

# --- Prometheus metrics -------------------------------------------------------
from common.metrics import install_metrics  # noqa: E402

install_metrics(app, "auth-service")
