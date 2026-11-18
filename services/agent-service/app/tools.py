"""Read-only data tools over the platform database.

Everything the assistant is allowed to say about a user's account comes from here.
Keeping the queries in one module means the answer engine and the language model
see the same numbers, and neither can invent a balance.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Balance, Execution, Instrument, MarketCandle, MarketTick, Order, Position, WalletAccount


@dataclass
class BalanceLine:
    asset: str
    available: Decimal
    locked: Decimal


@dataclass
class OrderLine:
    side: str
    symbol: str
    quantity: Decimal
    state: str
    created_at: datetime | None


@dataclass
class PositionLine:
    symbol: str
    quantity: Decimal
    average_entry_price: Decimal
    realized_pnl: Decimal
    current_price: Decimal | None = None
    unrealized_pnl: Decimal | None = None
    market_value: Decimal | None = None
    pnl_percent: Decimal | None = None


@dataclass
class AccountSnapshot:
    balances: list[BalanceLine] = field(default_factory=list)
    positions: list[PositionLine] = field(default_factory=list)
    open_orders: list[OrderLine] = field(default_factory=list)
    recent_fills: list[OrderLine] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


@dataclass
class InstrumentStats:
    symbol: str
    last_close: Decimal
    first_close: Decimal
    high: Decimal
    low: Decimal
    max_drawdown: float
    total_return: float
    years: float
    bars: int


def account_snapshot(session: Session, user_id: UUID, order_limit: int = 5) -> AccountSnapshot:
    snapshot = AccountSnapshot()

    balance_rows = session.execute(
        select(WalletAccount.asset, Balance.available, Balance.locked)
        .join(Balance, Balance.wallet_account_id == WalletAccount.id)
        .where(WalletAccount.user_id == user_id)
    ).all()
    snapshot.balances = [
        BalanceLine(asset=asset, available=available, locked=locked) for asset, available, locked in balance_rows
    ]
    if not snapshot.balances:
        snapshot.missing.append("balances")

    position_rows = session.execute(
        select(Position, Instrument.symbol, Instrument.id)
        .join(Instrument, Instrument.id == Position.instrument_id)
        .where(Position.user_id == user_id, Position.quantity != 0)
    ).all()

    positions: list[PositionLine] = []
    for row, symbol, inst_id in position_rows:
        last_tick = session.scalar(
            select(MarketTick)
            .where(MarketTick.instrument_id == inst_id)
            .order_by(MarketTick.sequence.desc())
            .limit(1)
        )
        current_price = last_tick.last_price if last_tick else None
        unrealized = None
        market_val = None
        pnl_pct = None
        if current_price is not None and row.quantity != 0:
            unrealized = (current_price - row.average_entry_price) * row.quantity
            market_val = current_price * abs(row.quantity)
            if row.average_entry_price > 0:
                pnl_pct = ((current_price - row.average_entry_price) / row.average_entry_price) * Decimal("100")

        positions.append(
            PositionLine(
                symbol=symbol,
                quantity=row.quantity,
                average_entry_price=row.average_entry_price,
                realized_pnl=row.realized_pnl,
                current_price=current_price,
                unrealized_pnl=unrealized,
                market_value=market_val,
                pnl_percent=pnl_pct,
            )
        )
    snapshot.positions = positions

    order_rows = session.execute(
        select(Order.side, Instrument.symbol, Order.quantity, Order.state, Order.created_at)
        .join(Instrument, Instrument.id == Order.instrument_id)
        .where(Order.user_id == user_id)
        .order_by(Order.created_at.desc())
        .limit(order_limit)
    ).all()
    snapshot.recent_fills = [
        OrderLine(side=side, symbol=symbol, quantity=quantity, state=state, created_at=created_at)
        for side, symbol, quantity, state, created_at in order_rows
    ]
    snapshot.open_orders = [order for order in snapshot.recent_fills if order.state in ("accepted", "partially_filled")]
    return snapshot


def instrument_stats(session: Session, instrument_id: UUID) -> InstrumentStats | None:
    instrument = session.get(Instrument, instrument_id)
    if instrument is None:
        return None
    candles = session.scalars(
        select(MarketCandle)
        .where(MarketCandle.instrument_id == instrument_id, MarketCandle.interval == "1d")
        .order_by(MarketCandle.open_time.asc())
    ).all()
    if len(candles) < 2:
        return None

    closes = [float(candle.close_price) for candle in candles]
    peak, max_drawdown = closes[0], 0.0
    for close in closes:
        peak = max(peak, close)
        max_drawdown = min(max_drawdown, close / peak - 1)

    span_days = (candles[-1].open_time - candles[0].open_time).total_seconds() / 86_400
    return InstrumentStats(
        symbol=instrument.symbol,
        last_close=candles[-1].close_price,
        first_close=candles[0].close_price,
        high=max(candle.high_price for candle in candles),
        low=min(candle.low_price for candle in candles),
        max_drawdown=max_drawdown,
        total_return=closes[-1] / closes[0] - 1,
        years=max(span_days / 365.25, 1 / 365),
        bars=len(candles),
    )


def instrument_catalogue(session: Session) -> list[dict[str, str]]:
    rows = session.execute(
        select(Instrument.id, Instrument.symbol, Instrument.status).order_by(Instrument.symbol.asc())
    ).all()
    return [{"instrument_id": str(row.id), "symbol": row.symbol, "status": row.status} for row in rows]


def resolve_instrument(session: Session, symbol_hint: str) -> Instrument | None:
    hint = symbol_hint.upper().replace("-", "").replace("_", "")
    if not hint:
        return None
    for row in session.scalars(select(Instrument).order_by(Instrument.symbol.asc())).all():
        if row.symbol.upper().replace("-", "").replace("_", "").startswith(hint):
            return row
    return None


def latest_executions(session: Session, user_id: UUID, limit: int = 5) -> list[dict[str, object]]:
    rows = session.execute(
        select(Execution, Order.side, Instrument.symbol)
        .join(Order, Order.id == Execution.order_id)
        .join(Instrument, Instrument.id == Order.instrument_id)
        .where(Order.user_id == user_id)
        .order_by(Execution.executed_at.desc())
        .limit(limit)
    ).all()
    return [
        {
            "side": side,
            "symbol": symbol,
            "quantity": str(execution.quantity),
            "price": str(execution.price),
            "executed_at": execution.executed_at.isoformat(),
        }
        for execution, side, symbol in rows
    ]


def mark_to_market(session: Session, user_id: UUID) -> MarkToMarket:
    """Calculate complete mark-to-market PnL for the user's portfolio."""
    snapshot = account_snapshot(session, user_id)
    timestamp = datetime.now()
    
    total_realized = sum((pos.realized_pnl for pos in snapshot.positions), Decimal("0"))
    total_unrealized = sum((pos.unrealized_pnl or Decimal("0") for pos in snapshot.positions), Decimal("0"))
    total_market = sum((pos.market_value or Decimal("0") for pos in snapshot.positions), Decimal("0"))
    
    return MarkToMarket(
        total_realized_pnl=total_realized,
        total_unrealized_pnl=total_unrealized,
        total_pnl=total_realized + total_unrealized,
        total_market_value=total_market,
        positions=snapshot.positions,
        timestamp=timestamp,
    )


__all__ = [
    "AccountSnapshot",
    "BalanceLine",
    "InstrumentStats",
    "MarkToMarket",
    "OrderLine",
    "PositionLine",
    "account_snapshot",
    "instrument_catalogue",
    "instrument_stats",
    "latest_executions",
    "mark_to_market",
    "resolve_instrument",
]


@dataclass
class MarkToMarket:
    """Complete mark-to-market PnL breakdown for the user's portfolio."""
    total_realized_pnl: Decimal
    total_unrealized_pnl: Decimal
    total_pnl: Decimal
    total_market_value: Decimal
    positions: list[PositionLine]
    timestamp: datetime
