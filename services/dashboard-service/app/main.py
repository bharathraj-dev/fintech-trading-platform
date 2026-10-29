from uuid import UUID
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import sessionmaker

from common.crypto import TokenVerifier
from common.logging import configure_logging
from common.settings import get_settings
from database.health import check_database_health
from database.session import create_database_engine

from .schema import schema

settings = get_settings()
configure_logging(settings.log_level)
engine = create_database_engine(settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
token_manager = TokenVerifier(settings)

app = FastAPI(title="FinTech Trading Platform - Dashboard Service")
app.state.session_factory = SessionLocal
app.state.token_manager = token_manager

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class GraphQLRequestBody(BaseModel):
    query: str
    variables: dict | None = None
    operationName: str | None = None


@app.post("/graphql")
async def graphql_endpoint(payload: GraphQLRequestBody, request: Request):
    user_id = None
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        try:
            token = auth_header[7:]
            claims = token_manager.decode(token)
            user_id = UUID(str(claims["sub"]))
        except Exception:
            pass

    with SessionLocal() as session:
        context = {"session": session, "user_id": user_id, "request": request}
        result = schema.execute(
            payload.query,
            variable_values=payload.variables,
            operation_name=payload.operationName,
            context_value=context,
        )

    response_data: dict = {}
    if result.errors:
        response_data["errors"] = [{"message": str(e)} for e in result.errors]
    if result.data:
        response_data["data"] = result.data

    return JSONResponse(status_code=200, content=response_data)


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

install_metrics(app, "dashboard-service")
