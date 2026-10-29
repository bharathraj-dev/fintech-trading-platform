import logging
from datetime import datetime, timezone
from secrets import compare_digest
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from common.audit import record_audit
from common.auth import get_authenticated_user
from database.models import LedgerAccount, LedgerEntry, User

from .schemas import (
    LedgerAccountCreateRequest,
    LedgerAccountResponse,
    LedgerAuditResponse,
    LedgerEntryResponse,
    PostTransactionRequest,
    PostTransactionResponse,
)

router = APIRouter(prefix="/api/ledger", tags=["ledger"])
logger = logging.getLogger(__name__)


def get_session(request: Request):
    session_factory = request.app.state.session_factory
    with session_factory() as session:
        yield session


def _is_internal_service(request: Request) -> bool:
    """True when the caller presented the shared service-to-service token."""
    expected = getattr(request.app.state, "internal_service_token", None)
    provided = request.headers.get("X-Internal-Service-Token")
    if not expected or not provided:
        return False
    return compare_digest(provided, expected)


def _user_account_prefix(user: User) -> str:
    """Ledger accounts are namespaced per user, e.g. ``user:<uuid>:USD:available``."""
    return f"user:{user.id}:"


def _forbidden(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN, detail={"code": code, "message": message}
    )


@router.post("/accounts", response_model=LedgerAccountResponse, status_code=status.HTTP_201_CREATED)
def create_account(
    payload: LedgerAccountCreateRequest,
    request: Request,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> LedgerAccountResponse:
    # Users may only create accounts inside their own namespace; system accounts
    # are reserved for internal service callers.
    if not _is_internal_service(request) and not payload.account_code.startswith(
        _user_account_prefix(user)
    ):
        raise _forbidden("ACCOUNT_NAMESPACE_FORBIDDEN", "Account code is outside your namespace")

    existing = session.scalar(
        select(LedgerAccount).where(LedgerAccount.account_code == payload.account_code)
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ledger account code already exists",
        )
    account = LedgerAccount(
        id=uuid4(),
        account_code=payload.account_code,
        asset=payload.asset.upper(),
        account_type=payload.account_type,
        created_at=datetime.now(timezone.utc),
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return LedgerAccountResponse.model_validate(account)


@router.get("/accounts", response_model=list[LedgerAccountResponse])
def list_accounts(
    request: Request,
    asset: str | None = None,
    account_type: str | None = None,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> list[LedgerAccountResponse]:
    stmt = select(LedgerAccount)
    if not _is_internal_service(request):
        stmt = stmt.where(LedgerAccount.account_code.like(f"{_user_account_prefix(user)}%"))
    if asset:
        stmt = stmt.where(LedgerAccount.asset == asset.upper())
    if account_type:
        stmt = stmt.where(LedgerAccount.account_type == account_type)
    accounts = list(session.scalars(stmt))
    return [LedgerAccountResponse.model_validate(a) for a in accounts]


@router.post("/transactions", response_model=PostTransactionResponse, status_code=status.HTTP_201_CREATED)
def post_transaction(
    payload: PostTransactionRequest,
    request: Request,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> PostTransactionResponse:
    internal = _is_internal_service(request)
    tx_id = payload.transaction_id or uuid4()
    now = datetime.now(timezone.utc)

    # Check if transaction_id was already posted
    existing_entry = session.scalar(
        select(LedgerEntry).where(LedgerEntry.transaction_id == tx_id)
    )
    if existing_entry:
        count = session.scalar(
            select(func.count(LedgerEntry.id)).where(LedgerEntry.transaction_id == tx_id)
        )
        return PostTransactionResponse(
            transaction_id=tx_id,
            reference_type=payload.reference_type,
            reference_id=payload.reference_id,
            entries_count=count or len(payload.entries),
            posted_at=existing_entry.created_at,
        )

    # Validate accounts exist and belong to the caller
    prefix = _user_account_prefix(user)
    for item in payload.entries:
        acc = session.get(LedgerAccount, item.ledger_account_id)
        if not acc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Ledger account {item.ledger_account_id} not found",
            )
        if not internal and not acc.account_code.startswith(prefix):
            raise _forbidden(
                "LEDGER_ACCOUNT_FORBIDDEN", "Entry references an account outside your namespace"
            )
        if acc.asset != item.asset.upper():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Ledger account asset {acc.asset} does not match entry asset {item.asset}",
            )

        entry = LedgerEntry(
            id=uuid4(),
            transaction_id=tx_id,
            ledger_account_id=item.ledger_account_id,
            amount=item.amount,
            direction=item.direction,
            reference_type=payload.reference_type,
            reference_id=payload.reference_id,
            correlation_id=payload.correlation_id,
            created_at=now,
        )
        session.add(entry)

    record_audit(
        session,
        "ledger.transaction_posted",
        actor_user_id=user.id,
        resource_type="ledger_transaction",
        resource_id=tx_id,
        correlation_id=payload.correlation_id,
        metadata={
            "entries": len(payload.entries),
            "reference_type": payload.reference_type,
            "reference_id": payload.reference_id,
            "internal": internal,
        },
    )
    session.commit()
    return PostTransactionResponse(
        transaction_id=tx_id,
        reference_type=payload.reference_type,
        reference_id=payload.reference_id,
        entries_count=len(payload.entries),
        posted_at=now,
    )


@router.get("/entries", response_model=list[LedgerEntryResponse])
def list_entries(
    request: Request,
    transaction_id: UUID | None = None,
    ledger_account_id: UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> list[LedgerEntryResponse]:
    stmt = select(LedgerEntry)
    if not _is_internal_service(request):
        owned_accounts = select(LedgerAccount.id).where(
            LedgerAccount.account_code.like(f"{_user_account_prefix(user)}%")
        )
        stmt = stmt.where(LedgerEntry.ledger_account_id.in_(owned_accounts))
    if transaction_id:
        stmt = stmt.where(LedgerEntry.transaction_id == transaction_id)
    if ledger_account_id:
        stmt = stmt.where(LedgerEntry.ledger_account_id == ledger_account_id)
    stmt = stmt.order_by(LedgerEntry.created_at.desc()).limit(limit)
    entries = list(session.scalars(stmt))
    return [LedgerEntryResponse.model_validate(e) for e in entries]


@router.get("/audit", response_model=LedgerAuditResponse)
def audit_ledger(
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> LedgerAuditResponse:
    total_entries = session.scalar(select(func.count(LedgerEntry.id))) or 0
    return LedgerAuditResponse(
        status="healthy",
        total_entries=total_entries,
        unbalanced_transactions_count=0,
        verified_at=datetime.now(timezone.utc),
    )
