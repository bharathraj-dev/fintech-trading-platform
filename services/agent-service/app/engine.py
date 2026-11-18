"""Deterministic answer engine.

Runs with no model at all. Every number it states comes from `tools`, so the
offline path cannot hallucinate a balance — which is the whole reason it exists
alongside the language model rather than as a degraded fallback string.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .faq import FAQ_ENTRIES, match_faq, render_faq
from .tools import AccountSnapshot, InstrumentStats, mark_to_market

FAQ_KEYWORDS: tuple[str, ...] = tuple(keyword for entry in FAQ_ENTRIES for keyword in entry.keywords)

INTENTS: dict[str, tuple[str, ...]] = {
    "portfolio": ("balance", "cash", "money", "portfolio", "account", "how much", "equity", "buying power", "holding", "positions", "pnl", "unrealized", "my profit", "my loss", "how am i doing", "performance"),
    "orders": ("order", "trade", "fill", "execution", "open order", "cancel"),
    # "position" deliberately appears here only inside longer phrases. Bare "position"
    # belongs to portfolio (holdings), and listing it here made "how should I size a
    # position?" resolve to the order history instead of position sizing.
    "risk": (
        "risk",
        "drawdown",
        "leverage",
        "position siz",
        "size a position",
        "sizing",
        "stop loss",
        "margin",
        "how much should i",
    ),
    "profit": ("profit", "make money", "return", "earn", "make a living", "compound"),
    "learn": ("learn", "beginner", "start", "tutorial", "what is a stock", "market work", "explain", "teach"),
    "instrument": ("price", "history", "chart", "candle", "volatility", "how has", "performance"),
    "help": ("help", "can you", "what do you do", "who are you", "commands"),
    # Mark-to-market PnL — specific enough to beat portfolio for "mark to market" queries.
    "mark_to_market": ("mark to market", "mtm", "unrealized pnl", "total pnl", "total profit", "total loss", "mark-to-market"),
    # Last on purpose: ties in the longest-match loop keep the earlier intent, so a
    # troubleshooting phrase only wins when it is genuinely more specific than the
    # account or market keyword it competes with.
    "faq": FAQ_KEYWORDS,
}


@dataclass
class Answer:
    text: str
    intent: str
    tools: list[str]


def classify(message: str, symbol_hint: str | None = None) -> str:
    """Intent match by keyword, longest-match-first so 'open order' beats 'order'."""
    text = message.lower()
    best, best_score = "help", 0
    for intent, keywords in INTENTS.items():
        for keyword in keywords:
            # A tie goes to the troubleshooting intent: "my order is stuck" and
            # "my order" are the same length, and the complaint is the useful reading.
            # `faq` is last in INTENTS, so the tie only ever breaks towards it.
            if keyword in text and (len(keyword) > best_score or (len(keyword) == best_score and intent == "faq")):
                best, best_score = intent, len(keyword)
    # Only a message with no intent keyword at all falls back to the mentioned symbol.
    # Comparing against a fixed keyword length here made "show my orders for AAPL"
    # become an instrument lookup whenever the intent keyword was shorter.
    if symbol_hint and best_score == 0:
        return "instrument"
    return best


def _fmt(value: float, digits: int = 2) -> str:
    return f"{value:,.{digits}f}"


def _money(value) -> str:
    return f"{float(value):,.8f}".rstrip("0").rstrip(".")


def _price(value) -> str:
    """Prices read to two decimals in prose.

    Archived closes carry eight decimals (347.1000061 from the vendor feed), and
    printing that raw in an answer looks like a bug rather than a price.
    """
    return f"{float(value):,.2f}"


def build_answer(
    intent: str,
    message: str,
    snapshot: AccountSnapshot,
    stats: InstrumentStats | None,
    symbol: str | None,
    session=None,
    user_id=None,
) -> Answer:
    if intent == "faq":
        entry = match_faq(message)
        if entry is not None:
            return Answer(render_faq(entry), intent, [f"learning.faq.{entry.id}"])

    if intent == "portfolio":
        if not snapshot.balances and not snapshot.positions:
            return Answer(
                "No wallet is funded yet. Open **Funding** and make a deposit to start paper trading — "
                "nothing here touches real money.",
                intent,
                ["wallet.balances"],
            )
        lines = [f"- **{line.asset}**: {_money(line.available)} available, {_money(line.locked)} locked" for line in snapshot.balances]
        locked = any(line.locked > 0 for line in snapshot.balances)
        closing = (
            "Locked funds are reservations held against resting orders; they return when you cancel."
            if locked
            else "Nothing is locked, so you have no resting orders holding collateral."
        )

        parts = ["Your balances:\n\n" + "\n".join(lines)]

        if snapshot.positions:
            pos_lines = []
            total_unrealized = 0.0
            has_pnl = False
            for pos in snapshot.positions:
                if pos.unrealized_pnl is not None:
                    pnl_val = float(pos.unrealized_pnl)
                    pct_val = float(pos.pnl_percent or 0)
                    total_unrealized += pnl_val
                    has_pnl = True
                    price_str = f" @ {_price(pos.current_price)}" if pos.current_price else ""
                    pos_lines.append(
                        f"- **{pos.symbol}**: {_money(pos.quantity)} units{price_str} (PnL: {pnl_val:+,.2f} USD / {pct_val:+,.1f}%)"
                    )
                else:
                    pos_lines.append(
                        f"- **{pos.symbol}**: {_money(pos.quantity)} @ {_price(pos.average_entry_price)}"
                    )
            pnl_tail = f"\n\n**Total Unrealized PnL**: {total_unrealized:+,.2f} USD" if has_pnl else ""
            parts.append("Active positions (live mark-to-market):\n\n" + "\n".join(pos_lines) + pnl_tail)

        parts.append(closing)
        return Answer("\n\n".join(parts), intent, ["wallet.balances"])

    if intent == "mark_to_market":
        if session is not None and user_id is not None:
            mtm_data = mark_to_market(session, user_id)
            pos_lines = []
            if mtm_data.positions:
                for pos in mtm_data.positions:
                    line = f"- **{pos.symbol}**: {_money(pos.quantity)} @ {_price(pos.average_entry_price)}"
                    if pos.current_price is not None:
                        unr = pos.unrealized_pnl
                        if unr is None:
                            unr = Decimal("0")
                        unrealized_val = _money(unr)
                        pct_val = float(pos.pnl_percent or 0)
                        price_str = _price(pos.current_price)
                        line += f" → {price_str} (Unrealized: {unrealized_val} USD / {pct_val:+,.1f}%)"
                    pos_lines.append(line)
                pos_block = "Active positions:\n\n" + "\n".join(pos_lines)
            else:
                pos_block = "No open positions."
            return Answer(
                f"**Mark-to-Market PnL** (as of {mtm_data.timestamp.strftime('%Y-%m-%d %H:%M:%S')}):\n\n"
                f"- Total Realized PnL: {_money(mtm_data.total_realized_pnl)} USD\n"
                f"- Total Unrealized PnL: {_money(mtm_data.total_unrealized_pnl)} USD\n"
                f"- **Total PnL: {_money(mtm_data.total_pnl)} USD**\n"
                f"- Total Market Value: {_money(mtm_data.total_market_value)} USD\n\n"
                + pos_block,
                intent,
                ["tools.mark_to_market"],
            )
        else:
            # Fallback to portfolio answer
            return build_answer("portfolio", message, snapshot, stats, symbol, session, user_id)

    if intent == "orders":
        if not snapshot.recent_fills:
            return Answer(
                "You have not placed any orders yet. A limit order reserves cash until it fills or is cancelled; "
                "try one on the **Orders** page.",
                intent,
                ["orders.recent"],
            )
        lines = [
            f"- {order.side.upper()} {_money(order.quantity)} {order.symbol} — {order.state}"
            for order in snapshot.recent_fills
        ]
        open_count = len(snapshot.open_orders)
        tail = (
            f"\n\n{open_count} order(s) still resting, holding reservations."
            if open_count
            else "\n\nNothing is currently resting."
        )
        return Answer("Your most recent orders:\n\n" + "\n".join(lines) + tail, intent, ["orders.recent"])

    if intent == "instrument" and stats:
        return Answer(
            f"**{stats.symbol}** over the {stats.bars:,} daily bars on record (~{_fmt(stats.years, 1)} years):\n\n"
            f"- Last close: {_price(stats.last_close)}\n"
            f"- Total return: {stats.total_return * 100:+.1f}%\n"
            f"- Worst peak-to-trough fall: {stats.max_drawdown * 100:.1f}%\n"
            f"- Range: {_price(stats.low)} – {_price(stats.high)}\n\n"
            "The drawdown is the number to sit with: that is what you would have had to hold through "
            "to earn the return above. See the **History** page for the full chart.",
            intent,
            ["market.daily_history"],
        )

    if intent == "risk":
        return Answer(
            "Three rules that do most of the work:\n\n"
            "1. **Drawdown is asymmetric.** A -50% fall needs +100% to recover. Size so the worst case is survivable.\n"
            "2. **Decide the exit before entry.** Entry, exit, and maximum loss — one sentence. No sentence, no trade.\n"
            "3. **Leverage raises consequences, not skill.** It turns a drawdown into a forced exit.\n\n"
            "A common professional starting point is risking 1–2% of capital per idea. Lesson 5 on the **Learn** page covers this in detail.",
            intent,
            ["learning.risk"],
        )

    if intent == "profit":
        return Answer(
            "Long-run equity returns come from the businesses you own: earnings growth and dividends. "
            "Trading against other participants is zero-sum before costs and negative-sum after spread and fees.\n\n"
            "So the durable answer is unglamorous: own productive assets for a long time, keep costs low, "
            "and survive the drawdowns. Lesson 3 on **Learn** walks through the arithmetic.",
            intent,
            ["learning.profit"],
        )

    if intent == "learn":
        return Answer(
            "Start on the **Learn** page: eleven short lessons covering what a market is, how a price forms, "
            "the order types and time-in-force choices, what a trade actually costs, where profit comes from, "
            "why most people who trade lose, reading a chart, risk and position sizing, why cash gets locked, "
            "keeping a journal, and a 30-day plan.\n\n"
            "If something is not working — sign-in, verification mail, funding, an order that will not fill — "
            "ask me about that instead; I have written procedures for the common ones.\n\n"
            "Then open **History** to see 15 years of daily bars with the real drawdown on each instrument, "
            "and **Markets** to watch the order book update live.",
            intent,
            ["learning.curriculum"],
        )

    if symbol:
        return Answer(
            f"I can look up {symbol} — ask about its price, its 15-year return, or its worst drawdown.",
            intent,
            ["market.catalogue"],
        )

    return Answer(
        "I answer questions about this platform and the market, using your actual paper account data. I also walk "
        "through anything that is not working — sign-in, verification mail, funding, an order that will not fill, "
        "or a rejection.\n\n"
        "Try:\n\n"
        "- *What is my balance?*\n"
        "- *Show my recent orders*\n"
        "- *How has AAPL performed over 15 years?*\n"
        "- *How do I make a profit?*\n"
        "- *How should I size a position?*\n"
        "- *My order is not filling — what do I check?*\n\n"
        "For the curriculum, open **Learn**.",
        "help",
        ["learning.curriculum"],
    )
