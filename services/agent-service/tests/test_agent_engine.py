from decimal import Decimal

from app.engine import build_answer, classify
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
