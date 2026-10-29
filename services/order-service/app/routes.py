import logging
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from common.audit import record_audit
from common.auth import enforce_trading_eligibility, get_authenticated_user
from database.models import Execution, Instrument, Order, User

from .grpc_client import ServiceCallError, ServiceIntegrationClient
from .schemas import (
    ExecutionFillResponse,
    OrderCancelResponse,
    OrderCreateRequest,
    OrderResponse,
)

router = APIRouter(prefix="/api/orders", tags=["orders"])
logger = logging.getLogger(__name__)


def get_session(request: Request):
    session_factory = request.app.state.session_factory
    with session_factory() as session:
        yield session


def get_client(request: Request) -> ServiceIntegrationClient:
    return request.app.state.integration_client


def _effective_state(order: Order, executed_qty: Decimal) -> str:
    """Reconcile the stored state with the executions that actually exist.

    The matching engine fills resting orders asynchronously and does not write back
    to `orders`, so a maker's row can still read `accepted` after it fully filled.
    """
    if executed_qty > Decimal("0") and executed_qty >= order.quantity:
        return "filled"
    if executed_qty > Decimal("0") and order.state in ("accepted", "partially_filled"):
        return "partially_filled"
    return order.state.lower()


def _order_to_response(order: Order, fills: list[Execution] | None = None) -> OrderResponse:
    executed_qty = sum((f.quantity for f in fills), Decimal("0")) if fills else Decimal("0")
    total_val = sum((f.quantity * f.price for f in fills), Decimal("0")) if fills else Decimal("0")
    avg_price = (total_val / executed_qty) if executed_qty > Decimal("0") else None
    remaining_qty = max(Decimal("0"), order.quantity - executed_qty)

    return OrderResponse(
        id=order.id,
        user_id=order.user_id,
        instrument_id=order.instrument_id,
        client_order_id=order.client_order_id,
        side=order.side.upper(),
        order_type=order.order_type.upper(),
        time_in_force=order.time_in_force.upper(),
        quantity=order.quantity,
        limit_price=order.limit_price,
        stop_price=order.stop_price,
        price_protection_price=order.price_protection_price,
        state=_effective_state(order, executed_qty),
        risk_decision_id=order.risk_decision_id,
        wallet_reservation_id=order.wallet_reservation_id,
        correlation_id=order.correlation_id,
        created_at=order.created_at,
        updated_at=order.updated_at,
        executed_quantity=executed_qty,
        remaining_quantity=remaining_qty,
        average_execution_price=avg_price,
        fills=[
            ExecutionFillResponse(
                execution_id=fill.id,
                order_id=fill.order_id,
                quantity=fill.quantity,
                price=fill.price,
                fee=fill.fee,
                fee_asset=fill.fee_asset,
                executed_at=fill.executed_at,
            )
            for fill in (fills or [])
        ],
    )


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_order(
    payload: OrderCreateRequest,
    request: Request,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
    client: ServiceIntegrationClient = Depends(get_client),
) -> OrderResponse:
    # 0. Enforce account and identity eligibility before touching any balances
    enforce_trading_eligibility(request, user)

    # 1. Validate instrument
    instrument = session.get(Instrument, payload.instrument_id)
    if not instrument or instrument.status != "active":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Instrument not found or inactive")

    # 2. Check client_order_id idempotency for user
    client_order_id = payload.client_order_id or f"ord_{uuid4().hex[:16]}"
    existing = session.scalar(
        select(Order).where(Order.user_id == user.id, Order.client_order_id == client_order_id)
    )
    if existing:
        fills = list(session.scalars(select(Execution).where(Execution.order_id == existing.id)))
        return _order_to_response(existing, fills)

    order_id = uuid4()
    now = datetime.now(timezone.utc)
    idempotency_key = payload.idempotency_key or f"order_{order_id}"

    # 3. Reserve wallet funds. A rejection here aborts the order: accepting an
    # order whose funds were never locked would let it fill against no balance.
    reservation_id = None
    side = payload.side.lower()
    # A BUY reserves quote currency at the protection price; a SELL reserves the base
    # quantity and must not send a price, which the wallet rejects outright.
    res_price = (payload.limit_price or payload.price_protection_price) if side == "buy" else None
    try:
        wallet_res = client.reserve_wallet_funds(
            order_id=order_id,
            user_id=user.id,
            side=side,
            base_asset=instrument.base_asset,
            quote_asset=instrument.quote_asset,
            quantity=payload.quantity,
            reservation_price=res_price,
            idempotency_key=idempotency_key,
            correlation_id=f"corr_{order_id}",
        )
    except ServiceCallError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": error.message},
        ) from error
    if not wallet_res or "reservation_id" not in wallet_res:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "WALLET_RESERVATION_FAILED", "message": "Wallet did not confirm the reservation"},
        )
    reservation_id = UUID(str(wallet_res["reservation_id"]))

    # 4. Create Order record
    order = Order(
        id=order_id,
        user_id=user.id,
        instrument_id=payload.instrument_id,
        client_order_id=client_order_id,
        side=side,
        order_type=payload.type.lower(),
        # Persisted lowercase: ck_orders_time_in_force allows only gtc/ioc/fok/day
        # and the matching engine consumes lowercase enums.
        time_in_force=payload.time_in_force.lower(),
        quantity=payload.quantity,
        limit_price=payload.limit_price,
        stop_price=payload.stop_price,
        price_protection_price=payload.price_protection_price,
        wallet_reservation_id=reservation_id,
        state="accepted",
        correlation_id=f"corr_{order_id}",
        created_at=now,
        updated_at=now,
    )
    session.add(order)
    record_audit(
        session,
        "order.submitted",
        actor_user_id=user.id,
        resource_type="order",
        resource_id=order_id,
        correlation_id=order.correlation_id,
        metadata={
            "instrument_id": str(payload.instrument_id),
            "side": side,
            "type": payload.type.lower(),
            "quantity": str(payload.quantity),
            "limit_price": None if payload.limit_price is None else str(payload.limit_price),
            "reservation_id": str(reservation_id),
            "state": order.state,
        },
    )
    session.commit()
    session.refresh(order)

    # 5. Submit to matching engine
    matching_res = client.submit_matching_order(
        order_id=order_id,
        client_order_id=client_order_id,
        account_id=user.id,
        instrument_id=payload.instrument_id,
        side=side,
        order_type=payload.type.lower(),
        time_in_force=payload.time_in_force.lower(),
        quantity=payload.quantity,
        limit_price=payload.limit_price,
        stop_price=payload.stop_price,
        price_protection_price=payload.price_protection_price,
        correlation_id=f"corr_{order_id}",
        idempotency_key=idempotency_key,
    )
    if matching_res:
        order.state = matching_res.get("state", "accepted")
        session.commit()
    else:
        # The book never accepted the order, so unwind: release the lock and mark
        # the order rejected rather than leaving funds stranded on a phantom order.
        client.release_wallet_reservation(
            reservation_id=reservation_id,
            user_id=user.id,
            idempotency_key=f"release_{order_id}",
            correlation_id=f"corr_{order_id}",
        )
        order.state = "rejected"
        order.updated_at = datetime.now(timezone.utc)
        record_audit(
            session,
            "order.rejected",
            actor_user_id=user.id,
            resource_type="order",
            resource_id=order_id,
            correlation_id=order.correlation_id,
            result="failure",
            metadata={"reason": "matching_unavailable", "reservation_released": True},
        )
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "MATCHING_UNAVAILABLE", "message": "Order was not accepted by the matching engine"},
        )

    fills = list(session.scalars(select(Execution).where(Execution.order_id == order.id)))
    if matching_res and order.state == "rejected":
        # The book refused the order outright (self-trade guard, FOK without enough
        # liquidity), so the reservation is untouched and can be released. The release
        # refunds only the remaining reserved amount, so it is also correct later in
        # the order's life when settlement has already consumed part of it.
        client.release_wallet_reservation(
            reservation_id=reservation_id,
            user_id=user.id,
            idempotency_key=f"release_{order_id}",
            correlation_id=f"corr_{order_id}",
        )
        rejection_code = matching_res.get("rejection_code") or "ENGINE_REJECTED"
        order.updated_at = datetime.now(timezone.utc)
        record_audit(
            session,
            "order.rejected",
            actor_user_id=user.id,
            resource_type="order",
            resource_id=order_id,
            correlation_id=order.correlation_id,
            result="denied" if rejection_code == "SELF_TRADE_PREVENTED" else "failure",
            metadata={"reason": rejection_code, "reservation_released": True},
        )
        session.commit()
        if rejection_code == "SELF_TRADE_PREVENTED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "SELF_TRADE_PREVENTED",
                    "message": "Order would have matched your own resting order; cancel that order first",
                },
            )

    return _order_to_response(order, fills)


@router.get("", response_model=list[OrderResponse])
def list_orders(
    instrument_id: UUID | None = None,
    order_state: str | None = Query(default=None, alias="state"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> list[OrderResponse]:
    stmt = select(Order).where(Order.user_id == user.id)
    if instrument_id:
        stmt = stmt.where(Order.instrument_id == instrument_id)
    if order_state:
        stmt = stmt.where(Order.state == order_state.lower())
    stmt = stmt.order_by(desc(Order.created_at)).limit(limit).offset(offset)

    orders = list(session.scalars(stmt))
    result = []
    for o in orders:
        fills = list(session.scalars(select(Execution).where(Execution.order_id == o.id)))
        result.append(_order_to_response(o, fills))
    return result


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: UUID,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> OrderResponse:
    order = session.get(Order, order_id)
    if not order or order.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    fills = list(session.scalars(select(Execution).where(Execution.order_id == order.id)))
    return _order_to_response(order, fills)


@router.post("/{order_id}/cancel", response_model=OrderCancelResponse)
@router.delete("/{order_id}", response_model=OrderCancelResponse)
def cancel_order(
    order_id: UUID,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
    client: ServiceIntegrationClient = Depends(get_client),
) -> OrderCancelResponse:
    order = session.get(Order, order_id)
    if not order or order.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    if order.state in ("filled", "cancelled", "rejected", "expired"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot cancel order in state {order.state}",
        )
    filled_qty = sum(
        (fill.quantity for fill in session.scalars(select(Execution).where(Execution.order_id == order.id))),
        Decimal("0"),
    )
    if filled_qty >= order.quantity:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot cancel order in state filled",
        )

    # Cancel in matching engine
    idempotency_key = f"cancel_{order_id}_{uuid4().hex[:8]}"
    client.cancel_matching_order(
        order_id=order.id,
        account_id=user.id,
        idempotency_key=idempotency_key,
        correlation_id=order.correlation_id,
    )

    # Release wallet reservation if present
    if order.wallet_reservation_id:
        client.release_wallet_reservation(
            reservation_id=order.wallet_reservation_id,
            user_id=user.id,
            idempotency_key=f"release_{order_id}",
            correlation_id=order.correlation_id,
        )

    previous_state = order.state
    order.state = "cancelled"
    order.updated_at = datetime.now(timezone.utc)
    record_audit(
        session,
        "order.cancelled",
        actor_user_id=user.id,
        resource_type="order",
        resource_id=order.id,
        correlation_id=order.correlation_id,
        metadata={
            "state_before": previous_state,
            "filled_quantity": str(filled_qty),
            "released_reservation": order.wallet_reservation_id is not None,
        },
    )
    session.commit()

    return OrderCancelResponse(
        order_id=order.id,
        state="cancelled",
        correlation_id=order.correlation_id,
        message="Order successfully cancelled",
    )
