from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from redis import Redis, RedisError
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

try:
    redis_client: Redis | None = Redis.from_url(
        settings.redis_url, decode_responses=True, socket_connect_timeout=1, socket_timeout=1
    )
except Exception:
    redis_client = None

app = FastAPI(title="Northstar Trading Platform - Assistant")
app.state.session_factory = SessionLocal
app.state.token_manager = TokenManager(settings)
app.state.redis = redis_client

SUGGESTIONS = [
    "What is my balance?",
    "Show my recent orders",
    "How has AAPL performed over 15 years?",
    "How do I make a profit?",
    "How should I size a position?",
    "What should I learn first?",
]


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)


class ChatResponse(BaseModel):
    answer: str
    provider: str
    intent: str
    tools: list[str]
    generated_at: datetime
    suggestions: list[str]
    remaining_queries: int | None = None
    is_unlimited: bool = False
    tier: str = "free"


def _check_quota(
    client: Redis | None, user_id: str, role: str, settings: AgentSettings
) -> tuple[bool, int | None]:
    limit = settings.get_daily_limit(role)
    if limit is None:
        return True, None  # Unlimited
    if client is None:
        return True, limit  # Graceful fallback if Redis unavailable
    try:
        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        key = f"agent:quota:{user_id}:{today}"
        used = client.incr(key)
        if used == 1:
            client.expire(key, 86400)
        if used > limit:
            return False, 0
        return True, max(0, limit - used)
    except RedisError:
        return True, limit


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
    positions = []
    for pos in snapshot.positions:
        pnl_info = ""
        if pos.unrealized_pnl is not None:
            pnl_info = (
                f", current price: {float(pos.current_price):,.2f}, "
                f"unrealized PnL: {float(pos.unrealized_pnl):+,.2f} USD ({float(pos.pnl_percent or 0):+,.1f}%)"
            )
        positions.append(
            f"{pos.symbol}: {pos.quantity} @ avg entry {pos.average_entry_price}{pnl_info}"
        )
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
    role = getattr(user, "role", "trader")
    allowed, remaining = _check_quota(
        request.app.state.redis, str(user.id), role, settings
    )
    if not allowed:
        limit = settings.get_daily_limit(role)
        raise HTTPException(
            status_code=429,
            detail=f"Daily query limit ({limit}) reached for {role} tier. Upgrade for higher limits.",
        )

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
    local = build_answer(intent, payload.message, snapshot, stats, symbol, session, user.id)
    balances, positions, orders, instrument_line = _context_lines(snapshot, stats)

    # Troubleshooting answers are authored procedures, and a model paraphrasing one is
    # how a user ends up following a step that does not exist. Serve them verbatim.
    history_dicts = [{"role": m.role, "content": m.content} for m in payload.history]
    answer = (
        complete(
            settings,
            build_context_block(balances, positions, orders, instrument_line),
            payload.message,
            history=history_dicts,
        )
        if intent != "faq"
        else None
    )
    provider = settings.llm_model if answer else "local-engine"
    if answer is None:
        answer = local.text

    limit = settings.get_daily_limit(role)
    is_unlimited = limit is None
    tier = settings.role_tier.get(role, "free")
    logger.info("agent reply intent=%s provider=%s tier=%s unlimited=%s", intent, provider, tier, is_unlimited)
    return ChatResponse(
        answer=answer,
        provider=provider,
        intent=intent,
        tools=local.tools,
        generated_at=datetime.now(timezone.utc),
        suggestions=SUGGESTIONS,
        remaining_queries=remaining,
        is_unlimited=is_unlimited,
        tier=tier,
    )


# --- Prometheus metrics -------------------------------------------------------
from common.metrics import install_metrics  # noqa: E402

install_metrics(app, settings.service_name)
