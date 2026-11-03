from hmac import compare_digest
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from common.auth import enforce_trading_eligibility, get_admin_user, get_authenticated_user
from database.models import Balance, User, WalletAccount, WalletReservation

from .funding import deposit_funds, list_funding_transactions, list_withdrawals_for_review, review_withdrawal, withdraw_funds
from .schemas import (
    AdjustOrderReservationRequest,
    AdjustOrderReservationResponse,
    AdminCreditRequest,
    CommitReservationRequest,
    ConsumeReservationRequest,
    ConsumeReservationResponse,
    DepositRequest,
    FundingHistoryResponse,
    FundingOperationResponse,
    FundingTransactionResponse,
    GetBalancesResponse,
    InternalHoldingResponse,
    InternalHoldingsResponse,
    OrderReservationRequest,
    OrderReservationResponse,
    ReleaseReservationRequest,
    ReleaseOrderReservationRequest,
    ReleaseOrderReservationResponse,
    ReserveBalanceRequest,
    ReserveBalanceResponse,
    WalletOperationResponse,
    WithdrawalDecisionRequest,
    WithdrawalRequest,
    WithdrawalReviewResponse,
)
from .order_reservations import (
    adjust_order_reservation,
    consume_order_reservation,
    release_order_reservation,
    reserve_order_funds,
)
from .service import WalletError, commit_reservation, get_balances, release_reservation, reserve_balance

router = APIRouter()


def _get_session(request: Request):
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def require_order_service(
    request: Request,
    x_internal_service_token: str | None = Header(default=None),
) -> None:
    expected = request.app.state.order_service_token
    if x_internal_service_token is None or not compare_digest(x_internal_service_token, expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Order service authentication required")


def require_internal_service(
    request: Request,
    x_internal_service_token: str | None = Header(default=None),
) -> None:
    expected = getattr(request.app.state, "internal_service_token", None) or request.app.state.order_service_token
    if x_internal_service_token is None or not compare_digest(x_internal_service_token, expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "INTERNAL_SERVICE_REQUIRED", "message": "Internal service authentication required"},
        )


def _reservation_owner(session: Session, reservation_id: UUID) -> UUID:
    """Resolve the owner of an order reservation.

    The order-reservation endpoints are service-to-service: the order service holds
    no user bearer token, so the acting user is taken from the payload (reserve) or
    from the reservation row itself (consume/release). Money still moves only for
    the owning user.
    """
    owner_id = session.scalar(
        select(WalletReservation.user_id).where(WalletReservation.id == reservation_id)
    )
    if owner_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RESERVATION_NOT_FOUND", "message": "Order reservation does not exist"},
        )
    return owner_id


def _wallet_error(error: WalletError) -> HTTPException:
    code_status = {
        "ACCOUNT_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "RESERVATION_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "RESERVATION_FORBIDDEN": status.HTTP_403_FORBIDDEN,
        "IDEMPOTENCY_CONFLICT": status.HTTP_409_CONFLICT,
        "RESERVATION_EXISTS": status.HTTP_409_CONFLICT,
        "RESERVATION_CLOSED": status.HTTP_409_CONFLICT,
        "AMEND_BELOW_FILLED": status.HTTP_409_CONFLICT,
        "OVERFILL": status.HTTP_409_CONFLICT,
        "INSUFFICIENT_FUNDS": status.HTTP_409_CONFLICT,
        "PRICE_PROTECTION_BREACH": status.HTTP_409_CONFLICT,
        "INVALID_AMOUNT": 422,
        "INVALID_ASSET": 422,
        "AMOUNT_LIMIT_EXCEEDED": 422,
        "INVALID_DIRECTION": 422,
        "WITHDRAWAL_NOT_FOUND": status.HTTP_404_NOT_FOUND,
        "WITHDRAWAL_NOT_PENDING": status.HTTP_409_CONFLICT,
        "BALANCE_INCONSISTENT": status.HTTP_409_CONFLICT,
    }
    return HTTPException(
        status_code=code_status.get(error.code, status.HTTP_400_BAD_REQUEST),
        detail={"code": error.code, "message": error.message},
    )


@router.post("/order-reservations", response_model=OrderReservationResponse)
def reserve_for_order(
    payload: OrderReservationRequest,
    _: None = Depends(require_order_service),
    session: Session = Depends(_get_session),
):
    try:
        with session.begin():
            return reserve_order_funds(
                session,
                order_id=payload.order_id,
                user_id=payload.account_id,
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
    "/order-reservations/{reservation_id}/adjust",
    response_model=AdjustOrderReservationResponse,
)
def adjust_order_reservation_for_amend(
    reservation_id: UUID,
    payload: AdjustOrderReservationRequest,
    _: None = Depends(require_order_service),
    session: Session = Depends(_get_session),
):
    """Move an existing order's lock to the terms of the order that replaces it."""
    try:
        with session.begin():
            return adjust_order_reservation(
                session,
                reservation_id=reservation_id,
                user_id=payload.account_id,
                order_id=payload.order_id,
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
    _: None = Depends(require_order_service),
    session: Session = Depends(_get_session),
):
    try:
        with session.begin():
            return consume_order_reservation(
                session,
                reservation_id=reservation_id,
                user_id=_reservation_owner(session, reservation_id),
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
    _: None = Depends(require_order_service),
    session: Session = Depends(_get_session),
):
    try:
        with session.begin():
            return release_order_reservation(
                session,
                reservation_id=reservation_id,
                user_id=_reservation_owner(session, reservation_id),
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
    except WalletError as error:
        raise _wallet_error(error) from error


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
    except WalletError as error:
        raise _wallet_error(error) from error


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


@router.post("/deposits", response_model=FundingOperationResponse, status_code=status.HTTP_201_CREATED)
def create_deposit(
    payload: DepositRequest,
    request: Request,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(_get_session),
):
    try:
        with session.begin():
            return deposit_funds(
                session,
                user_id=user.id,
                asset=payload.asset,
                amount=payload.amount,
                idempotency_key=payload.idempotency_key,
                reference=payload.reference,
                correlation_id=payload.correlation_id,
                maximum=request.app.state.maximum_deposit_amount,
            )
    except WalletError as error:
        raise _wallet_error(error) from error


@router.post("/withdrawals", response_model=FundingOperationResponse, status_code=status.HTTP_201_CREATED)
def create_withdrawal(
    payload: WithdrawalRequest,
    request: Request,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(_get_session),
):
    enforce_trading_eligibility(request, user)
    try:
        with session.begin():
            return withdraw_funds(
                session,
                user_id=user.id,
                asset=payload.asset,
                amount=payload.amount,
                idempotency_key=payload.idempotency_key,
                reference=payload.reference,
                correlation_id=payload.correlation_id,
                maximum=request.app.state.maximum_withdrawal_amount,
                approval_threshold=request.app.state.withdrawal_approval_threshold,
            )
    except WalletError as error:
        raise _wallet_error(error) from error


@router.get("/admin/withdrawals", response_model=WithdrawalReviewResponse)
def review_queue(
    status_filter: str | None = Query(default="pending", alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(get_admin_user),
    session: Session = Depends(_get_session),
):
    """Withdrawals awaiting an operator decision, newest first."""
    return {
        "withdrawals": list_withdrawals_for_review(
            session, status_filter=status_filter, limit=limit, offset=offset
        )
    }


@router.post("/admin/withdrawals/{transaction_id}/approve", response_model=FundingOperationResponse)
def approve_withdrawal(
    transaction_id: UUID,
    payload: WithdrawalDecisionRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(_get_session),
):
    try:
        with session.begin():
            return review_withdrawal(
                session, transaction_id, reviewer_id=admin.id, approve=True, note=payload.note
            )
    except WalletError as error:
        raise _wallet_error(error) from error


@router.post("/admin/withdrawals/{transaction_id}/reject", response_model=FundingOperationResponse)
def reject_withdrawal(
    transaction_id: UUID,
    payload: WithdrawalDecisionRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(_get_session),
):
    try:
        with session.begin():
            return review_withdrawal(
                session, transaction_id, reviewer_id=admin.id, approve=False, note=payload.note
            )
    except WalletError as error:
        raise _wallet_error(error) from error


@router.post("/admin/credits", response_model=FundingOperationResponse, status_code=status.HTTP_201_CREATED)
def create_admin_credit(
    payload: AdminCreditRequest,
    request: Request,
    _: None = Depends(require_internal_service),
    session: Session = Depends(_get_session),
):
    try:
        with session.begin():
            return deposit_funds(
                session,
                user_id=payload.user_id,
                asset=payload.asset,
                amount=payload.amount,
                idempotency_key=payload.idempotency_key,
                reference=payload.reference,
                correlation_id=payload.correlation_id,
                maximum=request.app.state.maximum_deposit_amount,
                direction="admin_credit",
            )
    except WalletError as error:
        raise _wallet_error(error) from error


@router.get("/internal/holdings", response_model=InternalHoldingsResponse)
def list_internal_holdings(
    _: None = Depends(require_internal_service),
    session: Session = Depends(_get_session),
):
    """Every non-zero asset balance across all wallets.

    Positions are derived from what the wallet holds, so the reconciler that keeps them
    equal needs the wallet's view rather than the other way round. This is the only
    endpoint that spans accounts, and it is why it requires the internal token.
    """
    rows = session.execute(
        select(WalletAccount.user_id, WalletAccount.asset, Balance.available, Balance.locked)
        .join(Balance, Balance.wallet_account_id == WalletAccount.id)
        .where(Balance.available + Balance.locked > 0)
        .order_by(WalletAccount.user_id, WalletAccount.asset)
    ).all()
    return InternalHoldingsResponse(
        holdings=[
            InternalHoldingResponse(
                user_id=row.user_id,
                asset=row.asset,
                available=row.available,
                locked=row.locked,
                total=row.available + row.locked,
            )
            for row in rows
        ]
    )


@router.get("/transactions", response_model=FundingHistoryResponse)
def list_transactions(
    asset: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(_get_session),
):
    try:
        transactions = list_funding_transactions(
            session, user.id, limit=limit, offset=offset, asset=asset
        )
    except WalletError as error:
        raise _wallet_error(error) from error
    return {
        "transactions": [FundingTransactionResponse.model_validate(item) for item in transactions],
        "correlation_id": None,
    }
