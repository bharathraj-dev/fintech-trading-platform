import logging
from datetime import datetime, timezone
from hmac import compare_digest
from uuid import UUID, uuid4

from fastapi import BackgroundTasks, APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import and_, desc, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from common.auth import get_admin_user, get_authenticated_user
from common.kyc import KycApplication, KycProvider, KycWebhookError
from common.notifications import SUBJECT_EVENT_TYPES, USER_EVENT_TYPES, build_notification
from database.models import (
    AuditEvent,
    AuthActionToken,
    AuthRefreshToken,
    AuthSession,
    User,
    UserCredential,
    UserKycSubmission,
)

from .schemas import (
    KYC_STATUSES,
    AccountDeletionRequest,
    AuditEventResponse,
    KycQueueItem,
    KycReviewRequest,
    KycReviewResponse,
    KycStatusResponse,
    KycSubmissionRequest,
    KycSubmissionResponse,
    NotificationFeed,
    NotificationItem,
    PasswordChangeRequest,
    ProfileUpdateRequest,
    UserResponse,
)
from .orders import OrderCancellationError
from .security import hash_password, verify_password

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/users", tags=["users"])


def get_session(request: Request):
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def require_internal_service(
    request: Request,
    x_internal_service_token: str | None = Header(default=None),
) -> None:
    expected = getattr(request.app.state, "internal_service_token", None)
    if expected is None or x_internal_service_token is None or not compare_digest(x_internal_service_token, expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "INTERNAL_SERVICE_REQUIRED", "message": "Internal service authentication required"},
        )


def _submission_to_response(submission: UserKycSubmission) -> KycSubmissionResponse:
    return KycSubmissionResponse(
        id=submission.id,
        user_id=submission.user_id,
        legal_name=submission.legal_name,
        country=submission.country,
        document_type=submission.document_type,
        document_last4=submission.document_number[-4:],
        status=submission.status,
        reviewer_note=submission.reviewer_note,
        submitted_at=submission.submitted_at,
        reviewed_at=submission.reviewed_at,
    )


def _latest_submission(session: Session, user_id: UUID) -> UserKycSubmission | None:
    return session.scalar(
        select(UserKycSubmission)
        .where(UserKycSubmission.user_id == user_id)
        .order_by(desc(UserKycSubmission.submitted_at))
        .limit(1)
    )


def get_kyc_provider(request: Request) -> KycProvider:
    return request.app.state.kyc_provider


def _submit_to_provider(provider: KycProvider, application: KycApplication) -> None:
    """Forward a stored submission without letting a provider outage fail the request.

    The row is already pending and the operator queue still works, so a network
    failure is a delayed verification rather than a lost application.
    """
    try:
        provider.submit(application)
    except Exception:
        logger.exception("could not submit KYC application %s to provider", application.submission_id)


def _apply_review(
    session: Session,
    record: User,
    submission: UserKycSubmission,
    *,
    decision: str,
    note: str | None,
    actor_user_id: UUID | None,
) -> UserKycSubmission:
    now = datetime.now(timezone.utc)
    submission.status = decision
    submission.reviewer_note = note
    submission.reviewed_at = now
    record.kyc_status = decision
    record.kyc_updated_at = now
    record.updated_at = now
    session.add(
        AuditEvent(
            id=uuid4(),
            event_type="kyc_review",
            actor_user_id=actor_user_id,
            resource_type="user",
            resource_id=str(record.id),
            result="success",
            metadata_json={"decision": decision, "reviewer_note": note},
        )
    )
    session.commit()
    session.refresh(submission)
    return submission


@router.get("/me", response_model=UserResponse)
def current_user(user: User = Depends(get_authenticated_user)) -> UserResponse:
    return UserResponse.model_validate(user)


@router.patch("/me", response_model=UserResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> UserResponse:
    record = session.get(User, user.id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if payload.display_name is not None:
        record.display_name = payload.display_name
    if payload.email is not None:
        normalized_email = str(payload.email).strip().lower()
        if normalized_email != record.email:
            conflict = session.scalar(
                select(User).where(User.email == normalized_email, User.id != record.id)
            )
            if conflict:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Email address is already in use",
                )
            record.email = normalized_email
            # Verification is a statement about a mailbox, not about an account. The new
            # address has not been proven, so carrying the old flag over would mark an
            # unproven address as verified and quietly undo the whole point of it.
            record.email_verified_at = None

    record.updated_at = datetime.now(timezone.utc)
    session.add(
        AuditEvent(
            id=uuid4(),
            event_type="profile_update",
            actor_user_id=record.id,
            resource_type="user",
            resource_id=str(record.id),
            result="success",
        )
    )
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email address is already in use",
        ) from None
    session.refresh(record)
    return UserResponse.model_validate(record)


@router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: PasswordChangeRequest,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> None:
    credential = session.scalar(select(UserCredential).where(UserCredential.user_id == user.id))
    if not credential or not verify_password(credential.password_hash, payload.current_password):
        session.add(
            AuditEvent(
                id=uuid4(),
                event_type="password_change_failure",
                actor_user_id=user.id,
                resource_type="user",
                resource_id=str(user.id),
                result="failure",
            )
        )
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    credential.password_hash = hash_password(payload.new_password)
    session.add(
        AuditEvent(
            id=uuid4(),
            event_type="password_change_success",
            actor_user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            result="success",
        )
    )
    session.commit()



@router.get("/me/notifications", response_model=NotificationFeed)
def list_notifications(
    limit: int = Query(default=30, ge=1, le=100),
    before: datetime | None = Query(default=None),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> NotificationFeed:
    """The caller's activity feed, derived from the audit log.

    Order, funding and KYC events already name the acting user, and a withdrawal
    decision names the subject in its metadata, so no second delivery table is
    needed. ``before`` is the ``next_before`` cursor from the previous page.
    """
    stmt = (
        select(AuditEvent)
        .where(
            or_(
                and_(
                    AuditEvent.actor_user_id == user.id,
                    AuditEvent.event_type.in_(USER_EVENT_TYPES),
                ),
                and_(
                    AuditEvent.event_type.in_(SUBJECT_EVENT_TYPES),
                    AuditEvent.metadata_json["subject_user_id"].astext == str(user.id),
                ),
            )
        )
        .order_by(desc(AuditEvent.created_at), desc(AuditEvent.id))
        .limit(limit)
    )
    if before is not None:
        stmt = stmt.where(AuditEvent.created_at < before)

    items: list[NotificationItem] = []
    for event in session.scalars(stmt):
        notification = build_notification(
            event.event_type,
            metadata=event.metadata_json,
            result=event.result,
            resource_type=event.resource_type,
            resource_id=event.resource_id,
            created_at=event.created_at,
        )
        if notification is None:
            continue
        items.append(
            NotificationItem(
                id=event.id,
                event_type=notification.event_type,
                title=notification.title,
                message=notification.message,
                result=notification.result,
                resource_type=notification.resource_type,
                resource_id=notification.resource_id,
                created_at=notification.created_at,
            )
        )

    next_before = items[-1].created_at if len(items) == limit else None
    return NotificationFeed(notifications=items, next_before=next_before)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    request: Request,
    payload: AccountDeletionRequest,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> None:
    """Close the account and erase the parts of it that identify a person.

    Both app stores require a signed-in route to this: an app that lets someone create
    an account and offers no way to remove it is rejected. The erasure is also a legal
    obligation rather than a courtesy in the jurisdictions the stores sell in.

    The row itself survives. ``audit_events.actor_user_id`` references it and that
    table is append-only - a trigger rejects UPDATE and DELETE - so a hard delete of a
    user with any history cannot succeed even if the cascade would allow it. What goes
    is the identity: the address and username are replaced with placeholders that free
    the originals for reuse, the password is deleted outright, and every session,
    refresh token and pending action token is revoked in the same transaction so no
    credential outlives the account.

    Balances and ledger history are deliberately kept. Reversing a settled double-entry
    ledger to erase a paper account would break the invariant that debits equal credits
    for every journal already written, and the money here is simulated. The remaining
    row is an opaque id that the audit trail can still resolve.

    Resting orders are cancelled first, through order-service. Leaving one live would
    let it fill against a closed account, which the settlement path has no answer for.
    If the cancellation fails the account stays open: the caller can retry, and an
    account that cannot be emptied is not one this service can safely close.
    """
    record = session.get(User, user.id)
    credential = session.scalar(select(UserCredential).where(UserCredential.user_id == user.id))
    if record is None or credential is None or not verify_password(credential.password_hash, payload.password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_PASSWORD", "message": "Password is incorrect"},
        )

    cancel_open_orders = getattr(request.app.state, "cancel_open_orders", None)
    if cancel_open_orders is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "ORDER_CANCELLATION_UNAVAILABLE",
                "message": "Order service is not configured, so open orders cannot be cancelled",
            },
        )
    try:
        cancelled_orders = cancel_open_orders(user_id=record.id)
    except OrderCancellationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "ORDER_CANCELLATION_FAILED", "message": str(error)},
        ) from error

    now = datetime.now(timezone.utc)
    # `ck_users_username_format` allows only lowercase letters, digits and underscores,
    # so the placeholder has to use `_`. A hyphen here made every deletion fail on a
    # migrated database with a check violation instead of erasing anything.
    placeholder = f"deleted_{record.id.hex}"
    # Every live credential dies before the row is scarred: revoked sessions stop the
    # access tokens on their next request, and the spent refresh and action tokens stop
    # anything from being revived or a stale reset link from resurrecting the address.
    session.execute(
        update(AuthSession)
        .where(AuthSession.user_id == record.id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    session.execute(
        update(AuthRefreshToken)
        .where(AuthRefreshToken.user_id == record.id, AuthRefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    session.execute(
        update(AuthActionToken)
        .where(AuthActionToken.user_id == record.id, AuthActionToken.consumed_at.is_(None))
        .values(consumed_at=now)
    )
    record.status = "closed"
    record.email = f"{placeholder}@deleted.invalid"
    record.username = placeholder
    record.display_name = None
    record.email_verified_at = None
    record.updated_at = now
    session.delete(credential)
    session.add(
        AuditEvent(
            id=uuid4(),
            event_type="account_deletion",
            actor_user_id=record.id,
            resource_type="user",
            resource_id=str(record.id),
            result="success",
            metadata_json={
                "balances_retained": True,
                "ledger_retained": True,
                "open_orders_cancelled": cancelled_orders,
            },
        )
    )
    session.commit()


@router.get("/me/kyc", response_model=KycStatusResponse)
def get_kyc_status(
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
) -> KycStatusResponse:
    record = session.get(User, user.id)
    submission = _latest_submission(session, user.id)
    return KycStatusResponse(
        user_id=user.id,
        kyc_status=record.kyc_status if record else "unverified",
        submission=_submission_to_response(submission) if submission else None,
    )


@router.post("/me/kyc", response_model=KycStatusResponse, status_code=status.HTTP_201_CREATED)
def submit_kyc(
    payload: KycSubmissionRequest,
    background: BackgroundTasks,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
    provider: KycProvider = Depends(get_kyc_provider),
) -> KycStatusResponse:
    record = session.get(User, user.id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if record.kyc_status == "verified":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "KYC_ALREADY_VERIFIED", "message": "Identity is already verified"},
        )
    if record.kyc_status == "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "KYC_ALREADY_PENDING", "message": "A verification submission is already under review"},
        )

    now = datetime.now(timezone.utc)
    submission = UserKycSubmission(
        id=uuid4(),
        user_id=record.id,
        legal_name=payload.legal_name,
        date_of_birth=payload.date_of_birth,
        country=payload.country,
        document_type=payload.document_type,
        document_number=payload.document_number,
        status="pending",
        submitted_at=now,
    )
    record.kyc_status = "pending"
    record.kyc_updated_at = now
    record.updated_at = now
    session.add_all(
        [
            submission,
            AuditEvent(
                id=uuid4(),
                event_type="kyc_submission",
                actor_user_id=record.id,
                resource_type="user",
                resource_id=str(record.id),
                result="success",
            ),
        ]
    )
    session.commit()
    session.refresh(submission)
    background.add_task(
        _submit_to_provider,
        provider,
        KycApplication(
            submission_id=str(submission.id),
            user_id=str(record.id),
            legal_name=submission.legal_name,
            date_of_birth=submission.date_of_birth.isoformat(),
            country=submission.country,
            document_type=submission.document_type,
            document_number=submission.document_number,
        ),
    )
    return KycStatusResponse(
        user_id=record.id,
        kyc_status=record.kyc_status,
        submission=_submission_to_response(submission),
    )


@router.post("/kyc/webhook", status_code=status.HTTP_202_ACCEPTED)
async def kyc_webhook(
    request: Request,
    x_kyc_signature: str | None = Header(default=None, alias="X-KYC-Signature"),
    session: Session = Depends(get_session),
    provider: KycProvider = Depends(get_kyc_provider),
) -> dict:
    """Accept a signed decision from the verification provider.

    This endpoint is intentionally outside the browser auth boundary: the caller is
    the provider, authenticated by the HMAC over the raw body. A malformed or forged
    callback is rejected before the submission is looked up.
    """
    body = await request.body()
    try:
        decision = provider.parse_webhook(body, x_kyc_signature)
    except KycWebhookError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "KYC_INVALID_CALLBACK", "message": str(error)},
        ) from None
    if decision is None:
        return {"status": "ignored"}

    try:
        submission_id = UUID(decision.submission_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "KYC_INVALID_CALLBACK", "message": "submission_id is not a UUID"},
        ) from None

    submission = session.get(UserKycSubmission, submission_id)
    if submission is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "KYC_SUBMISSION_NOT_FOUND", "message": "Unknown submission"},
        )
    record = session.get(User, submission.user_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    # A retried callback must not reopen a decided submission or write a second audit
    # row. Providers retry on a timeout, so this is the normal path, not an edge case.
    if submission.status != "pending":
        return {"status": "already_decided", "kyc_status": submission.status}

    _apply_review(
        session,
        record,
        submission,
        decision=decision.status,
        note=decision.reason,
        actor_user_id=None,
    )
    return {"status": "applied", "kyc_status": decision.status}


@router.post("/{user_id}/kyc/review", response_model=KycReviewResponse)
def review_kyc(
    user_id: UUID,
    payload: KycReviewRequest,
    _: None = Depends(require_internal_service),
    session: Session = Depends(get_session),
) -> KycReviewResponse:
    record = session.get(User, user_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    submission = _latest_submission(session, user_id)
    if submission is None or submission.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "KYC_NO_PENDING_SUBMISSION", "message": "No pending KYC submission to review"},
        )

    submission = _apply_review(
        session,
        record,
        submission,
        decision=payload.status,
        note=payload.reviewer_note,
        actor_user_id=None,
    )
    return KycReviewResponse(
        user_id=record.id,
        kyc_status=record.kyc_status,
        submission=_submission_to_response(submission),
    )


@router.get("/admin/kyc-submissions", response_model=list[KycQueueItem])
def list_kyc_submissions(
    status_filter: str = Query(default="pending", alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(get_admin_user),
    session: Session = Depends(get_session),
) -> list[KycQueueItem]:
    """The operator queue. ``status=all`` returns decided submissions too."""
    normalized = status_filter.strip().lower()
    if normalized != "all" and normalized not in KYC_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_KYC_STATUS", "message": "Unknown KYC status filter"},
        )

    stmt = (
        select(UserKycSubmission, User)
        .join(User, User.id == UserKycSubmission.user_id)
        .order_by(desc(UserKycSubmission.submitted_at))
        .limit(limit)
        .offset(offset)
    )
    if normalized != "all":
        stmt = stmt.where(UserKycSubmission.status == normalized)

    return [
        KycQueueItem(
            id=submission.id,
            user_id=submission.user_id,
            username=record.username,
            email=record.email,
            user_status=record.status,
            legal_name=submission.legal_name,
            country=submission.country,
            document_type=submission.document_type,
            document_last4=submission.document_number[-4:],
            status=submission.status,
            reviewer_note=submission.reviewer_note,
            submitted_at=submission.submitted_at,
            reviewed_at=submission.reviewed_at,
        )
        for submission, record in session.execute(stmt)
    ]


@router.post("/admin/kyc-submissions/{user_id}", response_model=KycReviewResponse)
def review_kyc_as_admin(
    user_id: UUID,
    payload: KycReviewRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_session),
) -> KycReviewResponse:
    """Let an operator decide from the console instead of through an internal token."""
    record = session.get(User, user_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    submission = _latest_submission(session, user_id)
    if submission is None or submission.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "KYC_NO_PENDING_SUBMISSION", "message": "No pending KYC submission to review"},
        )

    submission = _apply_review(
        session,
        record,
        submission,
        decision=payload.status,
        note=payload.reviewer_note,
        actor_user_id=admin.id,
    )
    return KycReviewResponse(
        user_id=record.id,
        kyc_status=record.kyc_status,
        submission=_submission_to_response(submission),
    )


@router.get("/admin/audit-events", response_model=list[AuditEventResponse])
def list_audit_events(
    event_type: str | None = None,
    actor_user_id: UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(get_admin_user),
    session: Session = Depends(get_session),
):
    """Newest-first compliance log spanning every service that writes an audit row.

    Filter by ``event_type`` prefix-style (``wallet.``, ``order.``) or by the actor, so
    an operator can follow one user or one money path instead of scrolling.
    """
    stmt = select(AuditEvent).order_by(desc(AuditEvent.created_at)).limit(limit).offset(offset)
    if event_type:
        stmt = stmt.where(AuditEvent.event_type.startswith(event_type))
    if actor_user_id:
        stmt = stmt.where(AuditEvent.actor_user_id == actor_user_id)
    return [
        AuditEventResponse(
            id=event.id,
            event_type=event.event_type,
            actor_user_id=event.actor_user_id,
            resource_type=event.resource_type,
            resource_id=event.resource_id,
            correlation_id=event.correlation_id,
            result=event.result,
            metadata=event.metadata_json,
            created_at=event.created_at,
        )
        for event in session.scalars(stmt)
    ]
