from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import sessionmaker

from common.auth import get_authenticated_user
from common.crypto import TokenManager
from common.logging import configure_logging
from database.health import check_database_health
from database.models import User
from database.session import create_database_engine

from .config import AgentSettings
from .engine import build_answer, classify
from .llm import build_context_block, complete
from .tools import account_snapshot, instrument_catalogue, instrument_stats, resolve_instrument

# pydantic-settings fills required fields from the environment, which pyright cannot see.
settings = AgentSettings()  # pyright: ignore[reportCallIssue]
configure_logging(settings.log_level)
logger = logging.getLogger(__name__)

engine = create_database_engine(settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

app = FastAPI(title="Northstar Trading Platform - Assistant")
app.state.session_factory = SessionLocal
app.state.token_manager = TokenManager(settings)

SUGGESTIONS = [
    "What is my balance?",
    "Show my recent orders",
    "How has AAPL performed over 15 years?",
    "How do I make a profit?",
    "How should I size a position?",
    "What should I learn first?",
]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    answer: str
    provider: str
    intent: str
    tools: list[str]
    generated_at: datetime
    suggestions: list[str]


def _find_symbol_hint(message: str, catalogue: list[dict[str, str]]) -> str | None:
    """Match a symbol mentioned in the message, e.g. 'aapl' -> 'AAPL-USD'.

    Matches whole tokens rather than substrings: a substring check made 'ETH' fire on
    any word containing it ('whether', 'method'), silently retargeting the question to
    an instrument.
    """
    tokens = {token for token in re.split(r"[^A-Z0-9]+", message.upper()) if token}
    for entry in catalogue:
        symbol = entry["symbol"]
        if symbol.split("-")[0] in tokens:
            return symbol
    return None


def _context_lines(snapshot, stats) -> tuple[list[str], list[str], list[str], str | None]:
    balances = [f"{line.asset}: {line.available} available, {line.locked} locked" for line in snapshot.balances]
    positions = [
        f"{position.symbol}: {position.quantity} @ {position.average_entry_price}" for position in snapshot.positions
    ]
    orders = [f"{order.side} {order.quantity} {order.symbol} ({order.state})" for order in snapshot.recent_fills]
    instrument = None
    if stats is not None:
        instrument = (
            f"{stats.symbol}: last close {stats.last_close}, 15y total return {stats.total_return * 100:.1f}%, "
            f"max drawdown {stats.max_drawdown * 100:.1f}%, range {stats.low}-{stats.high}, {stats.bars} daily bars"
        )
    return balances, positions, orders, instrument


@app.get("/health")
def health():
    with SessionLocal() as session:
        result = check_database_health(session)
    return JSONResponse(
        status_code=200 if result.status == "healthy" else 503,
        content={
            "status": result.status,
            "service": settings.service_name,
            "llm": settings.llm_model if settings.llm_enabled else "disabled",
        },
    )


@app.get("/api/agent/suggestions")
def suggestions() -> dict[str, list[str]]:
    return {"suggestions": SUGGESTIONS}


@app.post("/api/agent/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, request: Request, user: User = Depends(get_authenticated_user)) -> ChatResponse:
    with request.app.state.session_factory() as session:
        snapshot = account_snapshot(session, user.id)
        catalogue = instrument_catalogue(session)
        symbol = _find_symbol_hint(payload.message, catalogue)
        stats = None
        if symbol:
            instrument = resolve_instrument(session, symbol)
            if instrument is not None:
                stats = instrument_stats(session, instrument.id)

    intent = classify(payload.message, symbol_hint=symbol)
    local = build_answer(intent, payload.message, snapshot, stats, symbol)
    balances, positions, orders, instrument_line = _context_lines(snapshot, stats)

    # Troubleshooting answers are authored procedures, and a model paraphrasing one is
    # how a user ends up following a step that does not exist. Serve them verbatim.
    answer = complete(settings, build_context_block(balances, positions, orders, instrument_line), payload.message) if intent != "faq" else None
    provider = settings.llm_model if answer else "local-engine"
    if answer is None:
        answer = local.text

    logger.info("agent reply intent=%s provider=%s", intent, provider)
    return ChatResponse(
        answer=answer,
        provider=provider,
        intent=intent,
        tools=local.tools,
        generated_at=datetime.now(timezone.utc),
        suggestions=SUGGESTIONS,
    )


# --- Prometheus metrics -------------------------------------------------------
from common.metrics import install_metrics  # noqa: E402

install_metrics(app, settings.service_name)
