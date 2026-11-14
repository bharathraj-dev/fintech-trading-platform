import logging
from datetime import datetime, timezone
from decimal import Decimal
from hmac import compare_digest
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from common.audit import record_audit
from common.auth import enforce_trading_eligibility, get_authenticated_user
from database.models import Execution, Instrument, Order, User

from .grpc_client import ServiceCallError, ServiceIntegrationClient
from .schemas import (
    ExecutionFillResponse,
    OpenOrderCancelFailure,
    OpenOrdersCancelRequest,
    OpenOrdersCancelResponse,
    OrderAmendRequest,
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


def require_internal_service(
    request: Request,
    x_internal_service_token: str | None = Header(default=None),
) -> None:
    """Service-token gate for routes that no browser may call."""
    expected = getattr(request.app.state, "order_service_token", None)
    if expected is None or x_internal_service_token is None or not compare_digest(x_internal_service_token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Internal service authentication required",
        )


#: States in which an order is still matchable and therefore still holds a reservation.
OPEN_ORDER_STATES = ("accepted", "partially_filled")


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
        replaces_order_id=order.replaces_order_id,
        revision=order.revision,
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


def _bearer_token(request: Request) -> str:
    """The caller's own access token, forwarded to the services that check identity."""
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    return authorization[7:]


def _risk_gate(
    request: Request,
    client: ServiceIntegrationClient,
    *,
    user: User,
    order_id: UUID,
    client_order_id: str,
    instrument: Instrument,
    side: str,
    order_type: str,
    time_in_force: str,
    quantity: Decimal,
    limit_price: Decimal | None,
    stop_price: Decimal | None,
    price_protection_price: Decimal | None,
    idempotency_key: str,
    correlation_id: str | None,
) -> dict | None:
    """Risk approval, or None when the gate is switched off.

    Off by default. The gate is only meaningful once every trader has a policy for
    the instrument, because risk-service refuses an order it has no policy for - so
    turning it on without provisioning policies stops all trading. The flag exists
    so that decision is made deliberately rather than by a default.
    """
    if not getattr(request.app.state, "enable_risk_check", False):
        return None
    try:
        outcome = client.check_risk(
            request_id=str(uuid4()),
            order_id=order_id,
            client_order_id=client_order_id,
            account_id=user.id,
            instrument_id=instrument.id,
            quote_asset=instrument.quote_asset,
            side=side,
            order_type=order_type,
            time_in_force=time_in_force,
            quantity=quantity,
            limit_price=limit_price,
            stop_price=stop_price,
            price_protection_price=price_protection_price,
            user_token=_bearer_token(request),
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
        )
    except ServiceCallError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": error.message},
        ) from error
    if not outcome["approved"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": outcome["failure_code"] or "RISK_REJECTED",
                "message": outcome["failure_message"] or "The order was refused by the risk policy",
            },
        )
    return outcome


def _validate_against_instrument(
    instrument: Instrument,
    quantity: Decimal,
    prices: list[Decimal | None],
) -> None:
    """Reject anything the venue could not represent, before money is reserved.

    The risk service performs the same checks when it is enabled, but it is off by
    default. Alignment is a property of the instrument, not of a user's risk
    policy, so it must hold on every order path. Rejected rather than rounded:
    silently changing a price would fill at a level the trader never asked for.
    """
    if quantity < instrument.minimum_order_quantity:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "QUANTITY_BELOW_MINIMUM",
                "message": f"quantity must be at least {instrument.minimum_order_quantity}",
            },
        )
    if quantity > instrument.maximum_order_quantity:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "QUANTITY_ABOVE_MAXIMUM",
                "message": f"quantity must be at most {instrument.maximum_order_quantity}",
            },
        )
    if quantity % instrument.quantity_increment != 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "QUANTITY_INCREMENT",
                "message": f"quantity must be a multiple of {instrument.quantity_increment}",
            },
        )
    for price in prices:
        if price is not None and price % instrument.price_increment != 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "PRICE_INCREMENT",
                    "message": f"price must be a multiple of {instrument.price_increment}",
                },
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
    _validate_against_instrument(
        instrument,
        payload.quantity,
        [payload.limit_price, payload.stop_price, payload.price_protection_price],
    )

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

    # 3. Risk approval before any money moves. It is checked here rather than after
    # the reservation because risk-service prices the order against free cash, and
    # because an order that will be refused should not lock funds first.
    risk = _risk_gate(
        request,
        client,
        user=user,
        order_id=order_id,
        client_order_id=client_order_id,
        instrument=instrument,
        side=payload.side.lower(),
        order_type=payload.type.lower(),
        time_in_force=payload.time_in_force.lower(),
        quantity=payload.quantity,
        limit_price=payload.limit_price,
        stop_price=payload.stop_price,
        price_protection_price=payload.price_protection_price,
        idempotency_key=idempotency_key,
        correlation_id=f"corr_{order_id}",
    )

    # 4. Reserve wallet funds. A rejection here aborts the order: accepting an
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

    # 5. Create Order record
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
            "risk": None if risk is None else {k: risk[k] for k in ("decision", "policy_version")},
        },
    )
    session.commit()
    session.refresh(order)

    # 5b. Attach the approved risk decision to the order it authorised. The decision
    # is recorded by risk-service before the order row exists, so this is a distinct
    # step. A failed link would leave an approval that cannot be traced to its order,
    # so unwind rather than submit an order with an unauditable risk trail.
    if risk and risk.get("decision_id"):
        linked = client.link_risk_decision(
            decision_id=UUID(str(risk["decision_id"])),
            order_id=order_id,
            account_id=user.id,
            idempotency_key=idempotency_key,
            correlation_id=f"corr_{order_id}",
            user_token=_bearer_token(request),
        )
        if not linked:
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
                metadata={"reason": "risk_decision_link_failed", "reservation_released": True},
            )
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "RISK_LINK_FAILED", "message": "The risk decision could not be linked to the order"},
            )
        order.risk_decision_id = UUID(str(risk["decision_id"]))
        session.commit()
        session.refresh(order)

    # 6. Submit to matching engine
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


@router.post("/{order_id}/amend", response_model=OrderResponse)
def amend_order(
    order_id: UUID,
    payload: OrderAmendRequest,
    request: Request,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
    client: ServiceIntegrationClient = Depends(get_client),
) -> OrderResponse:
    """Amend a live order by replacing it.

    An exchange cannot resize an order that is already in the book without losing
    its queue position, so the amendment is a cancel followed by a new order. The
    two halves are ordered so that a failure at any step leaves a state the trader
    can act on: the funds are re-sized first (a refusal stops the amend before the
    book is touched), then the original is cancelled, and only then is the
    replacement created. If the book refuses the replacement, the original stays
    cancelled and the new lock is released - the trader sees a rejected order rather
    than a silently re-placed old one.
    """
    enforce_trading_eligibility(request, user)

    order = session.get(Order, order_id)
    if not order or order.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    fills = list(session.scalars(select(Execution).where(Execution.order_id == order.id)))
    executed_qty = sum((fill.quantity for fill in fills), Decimal("0"))
    state = _effective_state(order, executed_qty)
    if state not in ("accepted", "partially_filled"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ORDER_NOT_AMENDABLE",
                "message": f"An order in state {state} cannot be amended",
            },
        )
    if payload.quantity <= executed_qty:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "AMEND_BELOW_FILLED",
                "message": f"Order already executed {executed_qty}; the amended quantity must be larger",
            },
        )

    instrument = session.get(Instrument, order.instrument_id)
    if not instrument or instrument.status != "active":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Instrument not found or inactive")

    # Omitted fields keep their current value; only what the caller sends changes.
    limit_price = payload.limit_price if payload.limit_price is not None else order.limit_price
    stop_price = payload.stop_price if payload.stop_price is not None else order.stop_price
    time_in_force = (payload.time_in_force or order.time_in_force).lower()
    order_type = order.order_type.lower()
    side = order.side.lower()
    if order_type == "limit" and limit_price is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "LIMIT_PRICE_REQUIRED", "message": "A limit order must keep a limit price"},
        )
    if order_type == "stop_limit" and (limit_price is None or stop_price is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "STOP_PRICE_REQUIRED", "message": "A stop-limit order needs both a stop and a limit price"},
        )

    replacement_id = uuid4()
    revision = order.revision + 1
    # The engine keys client order IDs per account, so the replacement needs its own.
    replacement_client_id = f"{order.client_order_id[:118]}-r{revision}"
    idempotency_key = payload.idempotency_key or f"amend_{replacement_id}"

    risk = _risk_gate(
        request,
        client,
        user=user,
        order_id=replacement_id,
        client_order_id=replacement_client_id,
        instrument=instrument,
        side=side,
        order_type=order_type,
        time_in_force=time_in_force,
        quantity=payload.quantity,
        limit_price=limit_price,
        stop_price=stop_price,
        price_protection_price=order.price_protection_price,
        idempotency_key=idempotency_key,
        correlation_id=f"corr_{replacement_id}",
    )

    # A BUY reserves quote at its protection price, a SELL reserves base and must
    # send no price at all.
    reservation_price = (limit_price or order.price_protection_price) if side == "buy" else None
    reservation_id = order.wallet_reservation_id
    try:
        if reservation_id is not None:
            adjusted = client.adjust_wallet_reservation(
                reservation_id=reservation_id,
                user_id=user.id,
                order_id=replacement_id,
                quantity=payload.quantity,
                reservation_price=reservation_price,
                idempotency_key=idempotency_key,
                correlation_id=f"corr_{replacement_id}",
            )
            if not adjusted:
                raise ServiceCallError(
                    status.HTTP_502_BAD_GATEWAY,
                    "WALLET_RESERVATION_FAILED",
                    "Wallet did not confirm the amended reservation",
                )
        else:
            # An order written before reservations were attached has nothing to
            # re-size, so the replacement gets a reservation of its own.
            created = client.reserve_wallet_funds(
                order_id=replacement_id,
                user_id=user.id,
                side=side,
                base_asset=instrument.base_asset,
                quote_asset=instrument.quote_asset,
                quantity=payload.quantity,
                reservation_price=reservation_price,
                idempotency_key=idempotency_key,
                correlation_id=f"corr_{replacement_id}",
            )
            if not created:
                raise ServiceCallError(
                    status.HTTP_502_BAD_GATEWAY,
                    "WALLET_RESERVATION_FAILED",
                    "Wallet did not confirm the reservation",
                )
            reservation_id = UUID(str(created["reservation_id"]))
    except ServiceCallError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": error.message},
        ) from error

    # The funds are re-sized, so the original must leave the book before the
    # replacement is recognisable. If this fails the wallet is put back, because an
    # amend that did not happen must not leave the trader over-reserved.
    try:
        client.cancel_matching_order(
            order_id=order.id,
            account_id=user.id,
            idempotency_key=f"amend_cancel_{replacement_id}",
            correlation_id=order.correlation_id,
        )
    except ServiceCallError as error:
        if order.wallet_reservation_id is not None:
            client.adjust_wallet_reservation(
                reservation_id=order.wallet_reservation_id,
                user_id=user.id,
                order_id=order.id,
                quantity=order.quantity,
                reservation_price=(
                    (order.limit_price or order.price_protection_price) if side == "buy" else None
                ),
                idempotency_key=f"amend_rollback_{replacement_id}",
                correlation_id=order.correlation_id,
            )
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": error.message},
        ) from error

    now = datetime.now(timezone.utc)
    replacement = Order(
        id=replacement_id,
        user_id=user.id,
        instrument_id=order.instrument_id,
        client_order_id=replacement_client_id,
        side=side,
        order_type=order_type,
        time_in_force=time_in_force,
        quantity=payload.quantity,
        limit_price=limit_price,
        stop_price=stop_price,
        price_protection_price=order.price_protection_price,
        wallet_reservation_id=reservation_id,
        state="accepted",
        replaces_order_id=order.id,
        revision=revision,
        correlation_id=f"corr_{replacement_id}",
        created_at=now,
        updated_at=now,
    )
    session.add(replacement)
    previous_state = order.state
    order.state = "cancelled"
    order.updated_at = now
    record_audit(
        session,
        "order.amended",
        actor_user_id=user.id,
        resource_type="order",
        resource_id=replacement_id,
        correlation_id=replacement.correlation_id,
        metadata={
            "replaces_order_id": str(order.id),
            "revision": revision,
            "state_before": previous_state,
            "quantity_before": str(order.quantity),
            "quantity_after": str(payload.quantity),
            "limit_price_before": None if order.limit_price is None else str(order.limit_price),
            "limit_price_after": None if limit_price is None else str(limit_price),
            "executed_quantity": str(executed_qty),
            "wallet_reservation_id": None if reservation_id is None else str(reservation_id),
            "risk": None if risk is None else {k: risk[k] for k in ("decision", "policy_version")},
        },
    )
    session.commit()
    session.refresh(replacement)

    matching_res = client.submit_matching_order(
        order_id=replacement_id,
        client_order_id=replacement_client_id,
        account_id=user.id,
        instrument_id=order.instrument_id,
        side=side,
        order_type=order_type,
        time_in_force=time_in_force,
        quantity=payload.quantity,
        limit_price=limit_price,
        stop_price=stop_price,
        price_protection_price=order.price_protection_price,
        correlation_id=replacement.correlation_id,
        idempotency_key=idempotency_key,
    )
    if not matching_res:
        if reservation_id is not None:
            client.release_wallet_reservation(
                reservation_id=reservation_id,
                user_id=user.id,
                idempotency_key=f"release_{replacement_id}",
                correlation_id=replacement.correlation_id,
            )
        replacement.state = "rejected"
        replacement.updated_at = datetime.now(timezone.utc)
        record_audit(
            session,
            "order.rejected",
            actor_user_id=user.id,
            resource_type="order",
            resource_id=replacement_id,
            correlation_id=replacement.correlation_id,
            result="failure",
            metadata={"reason": "matching_unavailable", "reservation_released": True, "amends": str(order.id)},
        )
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "MATCHING_UNAVAILABLE",
                "message": "The amendment cancelled the original order but the replacement was not accepted",
            },
        )

    replacement.state = matching_res.get("state", "accepted")
    if replacement.state == "rejected":
        if reservation_id is not None:
            client.release_wallet_reservation(
                reservation_id=reservation_id,
                user_id=user.id,
                idempotency_key=f"release_{replacement_id}",
                correlation_id=replacement.correlation_id,
            )
        rejection_code = matching_res.get("rejection_code") or "ENGINE_REJECTED"
        record_audit(
            session,
            "order.rejected",
            actor_user_id=user.id,
            resource_type="order",
            resource_id=replacement_id,
            correlation_id=replacement.correlation_id,
            result="denied" if rejection_code == "SELF_TRADE_PREVENTED" else "failure",
            metadata={"reason": rejection_code, "reservation_released": True, "amends": str(order.id)},
        )
    session.commit()

    replacement_fills = list(session.scalars(select(Execution).where(Execution.order_id == replacement_id)))
    return _order_to_response(replacement, replacement_fills)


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


def _cancel_live_order(
    session: Session,
    client: ServiceIntegrationClient,
    order: Order,
    *,
    filled_qty: Decimal,
) -> None:
    """Take one live order out of the book, release its hold and record the state.

    The caller owns the transaction. The engine call happens first on purpose: an
    order that is still matchable must not be marked cancelled in the database, or
    the row hides a live order. ``release_wallet_reservation`` is keyed by the order
    id, so retrying a half-applied cancel cannot release the same hold twice.
    """
    client.cancel_matching_order(
        order_id=order.id,
        account_id=order.user_id,
        idempotency_key=f"cancel_{order.id}_{uuid4().hex[:8]}",
        correlation_id=order.correlation_id,
    )

    if order.wallet_reservation_id:
        client.release_wallet_reservation(
            reservation_id=order.wallet_reservation_id,
            user_id=order.user_id,
            idempotency_key=f"release_{order.id}",
            correlation_id=order.correlation_id,
        )

    previous_state = order.state
    order.state = "cancelled"
    order.updated_at = datetime.now(timezone.utc)
    record_audit(
        session,
        "order.cancelled",
        actor_user_id=order.user_id,
        resource_type="order",
        resource_id=order.id,
        correlation_id=order.correlation_id,
        metadata={
            "state_before": previous_state,
            "filled_quantity": str(filled_qty),
            "released_reservation": order.wallet_reservation_id is not None,
        },
    )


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

    try:
        _cancel_live_order(session, client, order, filled_qty=filled_qty)
    except ServiceCallError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": error.message},
        ) from error

    session.commit()

    return OrderCancelResponse(
        order_id=order.id,
        state="cancelled",
        correlation_id=order.correlation_id,
        message="Order successfully cancelled",
    )


@router.post("/internal/cancel-open", response_model=OpenOrdersCancelResponse)
def cancel_open_orders(
    payload: OpenOrdersCancelRequest,
    session: Session = Depends(get_session),
    client: ServiceIntegrationClient = Depends(get_client),
    _: None = Depends(require_internal_service),
) -> OpenOrdersCancelResponse:
    """Cancel every resting order for an account that is being deleted.

    Internal, service-token authenticated. The account owner is gone in a moment, so
    there is nobody left to drive the per-order cancel route; a live order left in
    the book can fill against a closed account. Failures are reported rather than
    swallowed: user-service refuses the deletion while any remain, which makes a
    retry of the deletion the retry of this call.
    """
    orders = list(
        session.scalars(
            select(Order).where(Order.user_id == payload.user_id, Order.state.in_(OPEN_ORDER_STATES))
        )
    )
    cancelled: list[UUID] = []
    failed: list[OpenOrderCancelFailure] = []
    for order in orders:
        # Held before the transaction is touched: a rollback expires the instance, and
        # the failure record must not depend on reloading a row after it.
        order_id = order.id
        ordered_qty = order.quantity
        filled_qty = sum(
            (fill.quantity for fill in session.scalars(select(Execution).where(Execution.order_id == order_id))),
            Decimal("0"),
        )
        if filled_qty >= ordered_qty:
            # Nothing left to cancel. The reconciler copies the terminal filled state
            # back; deleting here would race it and lose the order's history.
            continue
        try:
            _cancel_live_order(session, client, order, filled_qty=filled_qty)
            session.commit()
        except ServiceCallError as error:
            session.rollback()
            failed.append(
                OpenOrderCancelFailure(order_id=order_id, code=error.code, message=error.message)
            )
        else:
            cancelled.append(order_id)

    return OpenOrdersCancelResponse(user_id=payload.user_id, cancelled=cancelled, failed=failed)
