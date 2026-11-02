# pyright: reportCallIssue=false
# graphene populates ObjectType instances from the fields declared on the class, so
# "PositionType(quantity=...)" is how every graphene resolver builds a result. Those
# arguments are not parameters of __init__ (which graphene inherits from object), so
# every one of these calls is a false positive rather than a real signature mismatch.

from decimal import ROUND_HALF_EVEN, Decimal
from uuid import UUID
import graphene
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from database.models import (
    Balance,
    Execution,
    Instrument,
    MarketState,
    Order,
    Position,
    WalletAccount,
)

SCALE = Decimal("0.00000001")


def _mark_price(session: Session, position: Position) -> Decimal:
    """The last traded price for the position's instrument.

    `positions` stores quantity and average_entry_price only, so a valuation has to
    come from the market state. Cost basis is the fallback when the instrument has
    never traded, which reports no P&L instead of inventing a mark.
    """
    state = session.scalar(
        select(MarketState).where(MarketState.instrument_id == position.instrument_id)
    )
    if state is not None:
        return state.last_price
    return position.average_entry_price


def _valuation(position: Position, mark_price: Decimal) -> tuple[Decimal, Decimal]:
    """Market value and unrealized P&L, matching portfolio-service's formula."""
    market_value = (position.quantity * mark_price).quantize(SCALE, rounding=ROUND_HALF_EVEN)
    unrealized = ((mark_price - position.average_entry_price) * position.quantity).quantize(
        SCALE, rounding=ROUND_HALF_EVEN
    )
    return market_value, unrealized


class PositionType(graphene.ObjectType):
    instrument_id = graphene.String(required=True)
    symbol = graphene.String()
    quantity = graphene.String(required=True)
    average_entry_price = graphene.String(required=True)
    mark_price = graphene.String(required=True)
    market_value = graphene.String(required=True)
    realized_pnl = graphene.String(required=True)
    unrealized_pnl = graphene.String(required=True)


class MarketSummaryType(graphene.ObjectType):
    instrument_id = graphene.String(required=True)
    symbol = graphene.String(required=True)
    base_asset = graphene.String(required=True)
    quote_asset = graphene.String(required=True)
    last_price = graphene.String()
    status = graphene.String()


class ExecutionType(graphene.ObjectType):
    execution_id = graphene.String(required=True)
    order_id = graphene.String(required=True)
    quantity = graphene.String(required=True)
    price = graphene.String(required=True)
    executed_at = graphene.String(required=True)


class DashboardMetrics(graphene.ObjectType):
    portfolio_value = graphene.String(required=True)
    available_cash = graphene.String(required=True)
    positions_count = graphene.Int(required=True)
    risk_status = graphene.String(required=True)
    realized_pnl = graphene.String(required=True)
    unrealized_pnl = graphene.String(required=True)


class Query(graphene.ObjectType):
    dashboard = graphene.Field(
        DashboardMetrics,
        account_id=graphene.String(),
    )
    positions = graphene.List(
        PositionType,
        account_id=graphene.String(),
    )
    market_overview = graphene.List(MarketSummaryType)
    recent_executions = graphene.List(
        ExecutionType,
        account_id=graphene.String(),
        limit=graphene.Int(default_value=10),
    )

    def resolve_dashboard(self, info, account_id=None):
        session: Session = info.context.get("session")
        user_id = info.context.get("user_id")
        target_id = None
        if account_id:
            try:
                target_id = UUID(account_id)
            except ValueError:
                pass
        if not target_id and user_id:
            target_id = user_id

        cash = Decimal("0")
        portfolio_val = Decimal("0")
        unrealized = Decimal("0")
        realized = Decimal("0")
        pos_count = 0

        if session and target_id:
            # Query cash balances
            wallet_accs = list(
                session.scalars(select(WalletAccount).where(WalletAccount.user_id == target_id))
            )
            for wa in wallet_accs:
                bal = session.scalar(select(Balance).where(Balance.wallet_account_id == wa.id))
                if bal and wa.asset in ("USD", "USDT", "USDC"):
                    cash += bal.available
                    portfolio_val += bal.available + bal.locked

            # Query positions
            positions = list(
                session.scalars(select(Position).where(Position.user_id == target_id))
            )
            pos_count = len(positions)
            for p in positions:
                market_value, unrealized_pnl = _valuation(p, _mark_price(session, p))
                unrealized += unrealized_pnl
                realized += p.realized_pnl
                portfolio_val += market_value

        return DashboardMetrics(
            portfolio_value=f"{portfolio_val:.2f}",
            available_cash=f"{cash:.2f}",
            positions_count=pos_count,
            risk_status="NORMAL",
            realized_pnl=f"{realized:.2f}",
            unrealized_pnl=f"{unrealized:.2f}",
        )

    def resolve_positions(self, info, account_id=None):
        session: Session = info.context.get("session")
        user_id = info.context.get("user_id")
        target_id = None
        if account_id:
            try:
                target_id = UUID(account_id)
            except ValueError:
                pass
        if not target_id and user_id:
            target_id = user_id

        if not session or not target_id:
            return []

        positions = list(session.scalars(select(Position).where(Position.user_id == target_id)))
        result = []
        for p in positions:
            inst = session.get(Instrument, p.instrument_id)
            mark = _mark_price(session, p)
            market_value, unrealized = _valuation(p, mark)
            result.append(
                PositionType(
                    instrument_id=str(p.instrument_id),
                    symbol=inst.symbol if inst else "UNKNOWN",
                    quantity=str(p.quantity),
                    average_entry_price=str(p.average_entry_price),
                    mark_price=str(mark),
                    market_value=str(market_value),
                    realized_pnl=str(p.realized_pnl),
                    unrealized_pnl=str(unrealized),
                )
            )
        return result

    def resolve_market_overview(self, info):
        session: Session = info.context.get("session")
        if not session:
            return []
        instruments = list(session.scalars(select(Instrument).limit(20)))
        result = []
        for inst in instruments:
            state = session.scalar(
                select(MarketState).where(MarketState.instrument_id == inst.id)
            )
            last_px = str(state.last_price) if state and state.last_price else None
            result.append(
                MarketSummaryType(
                    instrument_id=str(inst.id),
                    symbol=inst.symbol,
                    base_asset=inst.base_asset,
                    quote_asset=inst.quote_asset,
                    last_price=last_px,
                    status=inst.status,
                )
            )
        return result

    def resolve_recent_executions(self, info, account_id=None, limit=10):
        session: Session = info.context.get("session")
        user_id = info.context.get("user_id")
        target_id = None
        if account_id:
            try:
                target_id = UUID(account_id)
            except ValueError:
                pass
        if not target_id and user_id:
            target_id = user_id

        if not session or not target_id:
            return []

        orders = list(
            session.scalars(
                select(Order).where(Order.user_id == target_id).order_by(desc(Order.created_at)).limit(limit)
            )
        )
        order_ids = [o.id for o in orders]
        if not order_ids:
            return []

        executions = list(
            session.scalars(
                select(Execution).where(Execution.order_id.in_(order_ids)).order_by(desc(Execution.executed_at)).limit(limit)
            )
        )
        return [
            ExecutionType(
                execution_id=str(e.id),
                order_id=str(e.order_id),
                quantity=str(e.quantity),
                price=str(e.price),
                executed_at=e.executed_at.isoformat(),
            )
            for e in executions
        ]


schema = graphene.Schema(query=Query)
