from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.orm import sessionmaker

from common.crypto import TokenManager
from common.logging import configure_logging
from database.health import check_database_health
from database.session import create_database_engine

from .config import WalletSettings
from .routes import router

settings = WalletSettings()
configure_logging(settings.log_level)
engine = create_database_engine(settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

app = FastAPI(title="FinTech Trading Platform - Wallet Service")
app.state.session_factory = SessionLocal
app.state.token_manager = TokenManager(settings)
app.state.order_service_token = settings.order_service_token.get_secret_value()
app.include_router(router, prefix="/api/wallet", tags=["wallet"])


@app.get("/health")
def health():
    with SessionLocal() as session:
        result = check_database_health(session)
    return JSONResponse(
        status_code=200 if result.status == "healthy" else 503,
        content={"status": result.status, "service": settings.service_name, "detail": result.detail},
    )
