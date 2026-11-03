from datetime import datetime, timezone
from hmac import compare_digest
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from common.auth import get_admin_user, get_authenticated_user
from database.models import AuditEvent, User, UserCredential, UserKycSubmission

from .schemas import (
    AuditEventResponse,
    KycReviewRequest,
    KycReviewResponse,
    KycStatusResponse,
    KycSubmissionRequest,
    KycSubmissionResponse,
    PasswordChangeRequest,
    ProfileUpdateRequest,
    UserResponse,
)
from .security import hash_password, verify_password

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
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_session),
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
    return KycStatusResponse(
        user_id=record.id,
        kyc_status=record.kyc_status,
        submission=_submission_to_response(submission),
    )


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

    now = datetime.now(timezone.utc)
    submission.status = payload.status
    submission.reviewer_note = payload.reviewer_note
    submission.reviewed_at = now
    record.kyc_status = payload.status
    record.kyc_updated_at = now
    record.updated_at = now
    session.add(
        AuditEvent(
            id=uuid4(),
            event_type="kyc_review",
            actor_user_id=None,
            resource_type="user",
            resource_id=str(record.id),
            result="success",
            metadata_json={"decision": payload.status, "reviewer_note": payload.reviewer_note},
        )
    )
    session.commit()
    session.refresh(submission)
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
