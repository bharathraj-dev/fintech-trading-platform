from decimal import Decimal

from app.engine import build_answer, classify
from app.faq import FAQ_ENTRIES, render_faq
from app.tools import AccountSnapshot, BalanceLine, InstrumentStats, OrderLine, PositionLine


def _snapshot() -> AccountSnapshot:
    return AccountSnapshot(
        balances=[BalanceLine(asset="USD", available=Decimal("44000"), locked=Decimal("6000"))],
        positions=[PositionLine(symbol="BTC-USD", quantity=Decimal("0.1"), average_entry_price=Decimal("58000"), realized_pnl=Decimal("0"))],
        open_orders=[OrderLine(side="buy", symbol="BTC-USD", quantity=Decimal("0.1"), state="accepted", created_at=None)],
        recent_fills=[OrderLine(side="buy", symbol="BTC-USD", quantity=Decimal("0.1"), state="accepted", created_at=None)],
    )


def _stats() -> InstrumentStats:
    return InstrumentStats(
        symbol="AAPL-USD",
        last_close=Decimal("220.74"),
        first_close=Decimal("30.00"),
        high=Decimal("260.00"),
        low=Decimal("28.00"),
        max_drawdown=-0.33,
        total_return=6.35,
        years=15.0,
        bars=3770,
    )


def test_classify_routes_each_question_family():
    assert classify("What is my balance?") == "portfolio"
    assert classify("show my recent orders") == "orders"
    assert classify("how should I size a position?") == "risk"
    assert classify("how do I make a profit") == "profit"
    assert classify("where do I start as a beginner") == "learn"


def test_symbol_mention_wins_over_weak_keyword():
    # "aapl" alone carries no intent keyword, so the symbol should drive it.
    assert classify("aapl", symbol_hint="AAPL-USD") == "instrument"


def test_explicit_intent_beats_symbol_hint():
    # "show my orders for AAPL" is an account question, not an instrument lookup.
    assert classify("show my orders for AAPL", symbol_hint="AAPL-USD") == "orders"


def test_portfolio_answer_reports_locked_funds():
    answer = build_answer("portfolio", "balance?", _snapshot(), _stats(), None)
    assert "44,000" in answer.text
    assert "locked" in answer.text
    assert answer.tools == ["wallet.balances"]


def test_instrument_answer_uses_stored_drawdown():
    answer = build_answer("instrument", "how has aapl done", _snapshot(), _stats(), "AAPL-USD")
    assert "AAPL-USD" in answer.text
    assert "-33.0%" in answer.text
    assert "3,770" in answer.text


def test_empty_account_does_not_invent_balances():
    answer = build_answer("portfolio", "balance?", AccountSnapshot(), None, None)
    assert "No wallet is funded" in answer.text


def test_unknown_question_returns_guided_help():
    answer = build_answer("help", "what is the weather", AccountSnapshot(), None, None)
    assert "What is my balance?" in answer.text


def test_troubleshooting_questions_route_to_the_faq():
    assert classify("I can't log in") == "faq"
    assert classify("my order was rejected, what do I do?") == "faq"
    assert classify("prices are not updating") == "faq"
    assert classify("where did my deposit go?") == "faq"


def test_troubleshooting_beats_a_shorter_account_keyword():
    # "order" alone is the order-history intent; the specific complaint must win.
    assert classify("my order is stuck") == "faq"
    assert classify("my balance is zero") == "faq"


def test_account_and_market_questions_are_not_captured_by_the_faq():
    assert classify("What is my balance?") == "portfolio"
    assert classify("show my recent orders") == "orders"
    assert classify("How should I size a position?") == "risk"
    assert classify("how has AAPL performed over 15 years?") == "instrument"


def test_curly_apostrophes_still_match():
    assert classify("I can\u2019t log in") == "faq"


def test_faq_answer_is_a_procedure_with_a_page_pointer():
    answer = build_answer("faq", "my order is not filling", _snapshot(), _stats(), None)
    assert "limit order" in answer.text
    assert "1. " in answer.text
    assert "**Orders**" in answer.text
    assert answer.tools == ["learning.faq.order-not-filling"]


def test_every_faq_entry_renders_a_numbered_procedure():
    for entry in FAQ_ENTRIES:
        text = render_faq(entry)
        assert entry.answer.strip(), entry.id
        assert entry.steps, entry.id
        assert f"1. {entry.steps[0]}" in text, entry.id
        assert entry.question in text, entry.id
        assert entry.page, entry.id


def test_faq_headings_do_not_double_their_punctuation():
    for entry in FAQ_ENTRIES:
        text = render_faq(entry)
        assert ".." not in text, entry.id
        assert "?." not in text, entry.id
        assert "!" + "." not in text, entry.id


def test_portfolio_reports_live_mark_to_market_pnl():
    snap = AccountSnapshot(
        balances=[BalanceLine(asset="USD", available=Decimal("10000"), locked=Decimal("0"))],
        positions=[
            PositionLine(
                symbol="AAPL-USD",
                quantity=Decimal("10"),
                average_entry_price=Decimal("150"),
                realized_pnl=Decimal("0"),
                current_price=Decimal("165"),
                unrealized_pnl=Decimal("150"),
                market_value=Decimal("1650"),
                pnl_percent=Decimal("10.0"),
            )
        ],
    )
    answer = build_answer("portfolio", "What is my PnL?", snap, None, None)
    assert "Active positions (live mark-to-market)" in answer.text
    assert "AAPL-USD" in answer.text
    assert "+150.00 USD" in answer.text
    assert "+10.0%" in answer.text
    assert "Total Unrealized PnL" in answer.text


def test_quota_check_unlimited_and_limits():
    import os
    os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://test:test@localhost/test")
    os.environ.setdefault("ENVIRONMENT", "development")
    os.environ.setdefault("AUTH_ALLOW_EPHEMERAL_KEYS", "true")
    from app.main import _check_quota
    from app.config import AgentSettings

    settings = AgentSettings()

    # Unlimited role bypasses without Redis
    allowed, rem = _check_quota(None, "user-123", "unlimited", settings)
    assert allowed is True
    assert rem is None

    # Free user without redis gracefully gets limit
    allowed, rem = _check_quota(None, "user-456", "trader", settings)
    assert allowed is True
    assert rem == settings.free_daily_query_limit

    # Pro user gets pro limit
    allowed, rem = _check_quota(None, "user-789", "pro", settings)
    assert allowed is True
    assert rem == settings.pro_daily_query_limit

    # VIP user gets vip limit
    allowed, rem = _check_quota(None, "user-999", "vip", settings)
    assert allowed is True
    assert rem == settings.vip_daily_query_limit

