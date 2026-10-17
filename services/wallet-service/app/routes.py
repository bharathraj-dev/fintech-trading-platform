from hmac import compare_digest
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from common.auth import get_authenticated_user
from database.models import User

from .schemas import (
    CommitReservationRequest,
    ConsumeReservationRequest,
    ConsumeReservationResponse,
    GetBalancesRequest,
    GetBalancesResponse,
    OrderReservationRequest,
    OrderReservationResponse,
    ReleaseReservationRequest,
    ReleaseOrderReservationRequest,
    ReleaseOrderReservationResponse,
    ReserveBalanceRequest,
    ReserveBalanceResponse,
    WalletOperationResponse,
)
from .order_reservations import consume_order_reservation, release_order_reservation, reserve_order_funds
from .service import WalletError, commit_reservation, get_balances, release_reservation, reserve_balance

router = APIRouter()


def _get_session(request: Request) -> Session:
    return request.app.state.session_factory()


def require_order_service(
    request: Request,
    x_internal_service_token: str | None = Header(default=None),
) -> None:
    expected = request.app.state.order_service_token
    if x_internal_service_token is None or not compare_digest(x_internal_service_token, expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Order service authentication required")


def _wallet_error(error: WalletError) -> HTTPException:
    code_status = {
        "ACCOUNT_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "RESERVATION_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "IDEMPOTENCY_CONFLICT": status.HTTP_409_CONFLICT,
        "RESERVATION_EXISTS": status.HTTP_409_CONFLICT,
        "RESERVATION_CLOSED": status.HTTP_409_CONFLICT,
        "OVERFILL": status.HTTP_409_CONFLICT,
        "INSUFFICIENT_FUNDS": status.HTTP_409_CONFLICT,
        "PRICE_PROTECTION_BREACH": status.HTTP_409_CONFLICT,
    }
    return HTTPException(
        status_code=code_status.get(error.code, status.HTTP_400_BAD_REQUEST),
        detail={"code": error.code, "message": error.message},
    )


@router.post("/order-reservations", response_model=OrderReservationResponse)
def reserve_for_order(
    payload: OrderReservationRequest,
    user: User = Depends(get_authenticated_user),
    _: None = Depends(require_order_service),
    session: Session = Depends(_get_session),
):
    if payload.account_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Reservation account does not match authenticated user")
    try:
        with session.begin():
            return reserve_order_funds(
                session,
                order_id=payload.order_id,
                user_id=user.id,
                side=payload.side,
                base_asset=payload.base_asset,
                quote_asset=payload.quote_asset,
                quantity=payload.quantity,
                reservation_price=payload.reservation_price,
                idempotency_key=payload.idempotency_key,
                correlation_id=payload.correlation_id,
            )
    except WalletError as error:
        raise _wallet_error(error) from error


@router.post(
    "/order-reservations/{reservation_id}/executions",
    response_model=ConsumeReservationResponse,
)
def consume_for_execution(
    reservation_id: UUID,
    payload: ConsumeReservationRequest,
    user: User = Depends(get_authenticated_user),
    _: None = Depends(require_order_service),
    session: Session = Depends(_get_session),
):
    try:
        with session.begin():
            return consume_order_reservation(
                session,
                reservation_id=reservation_id,
                user_id=user.id,
                execution_id=payload.execution_id,
                executed_quantity=payload.executed_quantity,
                execution_price=payload.execution_price,
                fee_amount=payload.fee_amount,
                fee_asset=payload.fee_asset,
                correlation_id=payload.correlation_id,
            )
    except WalletError as error:
        raise _wallet_error(error) from error


@router.post(
    "/order-reservations/{reservation_id}/release",
    response_model=ReleaseOrderReservationResponse,
)
def release_order_funds(
    reservation_id: UUID,
    payload: ReleaseOrderReservationRequest,
    user: User = Depends(get_authenticated_user),
    _: None = Depends(require_order_service),
    session: Session = Depends(_get_session),
):
    try:
        with session.begin():
            return release_order_reservation(
                session,
                reservation_id=reservation_id,
                user_id=user.id,
                idempotency_key=payload.idempotency_key,
                correlation_id=payload.correlation_id,
            )
    except WalletError as error:
        raise _wallet_error(error) from error


@router.post("/reservations", response_model=ReserveBalanceResponse)
def create_reservation(
    payload: ReserveBalanceRequest,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(_get_session),
):
    try:
        with session.begin():
            result = reserve_balance(
                session=session,
                user_id=user.id,
                reservation_id=payload.reservation_id,
                asset=payload.asset,
                amount=payload.amount,
                reason=payload.reason,
                idempotency_key=payload.idempotency_key,
                correlation_id=payload.correlation_id,
            )
        return result
    except WalletError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"code": e.code, "message": e.message}) from e


@router.post("/reservations/{reservation_id}/commit", response_model=WalletOperationResponse)
def commit(
    reservation_id: UUID,
    payload: CommitReservationRequest,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(_get_session),
):
    if payload.reservation_id != reservation_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path and body reservation_id mismatch")
    try:
        with session.begin():
            result = commit_reservation(
                session=session,
                user_id=user.id,
                reservation_id=payload.reservation_id,
                debit_account_id=payload.debit_account_id,
                debit_asset=payload.debit_asset,
                debit_amount=payload.debit_amount,
                credit_account_id=payload.credit_account_id,
                credit_asset=payload.credit_asset,
                credit_amount=payload.credit_amount,
                fee_amount=payload.fee_amount,
                fee_asset=payload.fee_asset,
                idempotency_key=payload.idempotency_key,
                correlation_id=payload.correlation_id,
            )
        return result
    except WalletError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"code": e.code, "message": e.message}) from e


@router.post("/reservations/{reservation_id}/release", response_model=WalletOperationResponse)
def release(
    reservation_id: UUID,
    payload: ReleaseReservationRequest,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(_get_session),
):
    if payload.reservation_id != reservation_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path and body reservation_id mismatch")
    try:
        with session.begin():
            result = release_reservation(
                session=session,
                user_id=user.id,
                reservation_id=payload.reservation_id,
                account_id=payload.account_id,
                idempotency_key=payload.idempotency_key,
                correlation_id=payload.correlation_id,
            )
        return result
    except WalletError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"code": e.code, "message": e.message}) from e


@router.get("/balances", response_model=GetBalancesResponse)
def list_balances(
    account_id: UUID | None = None,
    assets: str | None = None,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(_get_session),
):
    asset_list = [a.strip() for a in assets.split(",") if a.strip()] if assets else None
    balances = get_balances(session, user.id, asset_list)
    return {"balances": balances, "correlation_id": None}
