import logging
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from common.crypto import TokenManager
from database.models import AuditEvent, AuthSession, User, UserCredential

from .schemas import LoginRequest, RegistrationRequest, SessionResponse, TokenResponse
from .security import hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["authentication"])
logger = logging.getLogger(__name__)


def get_session(request: Request):
    session_factory = request.app.state.session_factory
    with session_factory() as session:
        yield session


def get_token_manager(request: Request) -> TokenManager:
    return request.app.state.token_manager


def safe_authentication_error() -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegistrationRequest, request: Request, session: Session = Depends(get_session), token_manager: TokenManager = Depends(get_token_manager)) -> TokenResponse:
    normalized_email = str(payload.email).strip().lower()
    existing = session.scalar(select(User).where((User.email == normalized_email) | (User.username == payload.username)))
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with those registration details already exists")
    user = User(id=uuid4(), username=payload.username, email=normalized_email, status="active")
    credential = UserCredential(user_id=user.id, password_hash=hash_password(payload.password))
    session.add_all([user, credential])
    try:
        session.flush()
        session.add(AuditEvent(id=uuid4(), event_type="registration", actor_user_id=user.id, resource_type="user", resource_id=str(user.id), result="success"))
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with those registration details already exists") from None
    session_id = uuid4()
    token, expires_at = token_manager.issue(user.id, session_id)
    session.add(AuthSession(id=session_id, user_id=user.id, issued_at=datetime.now(timezone.utc), expires_at=expires_at))
    session.commit()
    # UserResponse declares from_attributes, so pydantic validates the ORM row into it.
    return TokenResponse(access_token=token, expires_at=expires_at, user=user)  # pyright: ignore[reportArgumentType]


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, session: Session = Depends(get_session), token_manager: TokenManager = Depends(get_token_manager)) -> TokenResponse:
    normalized_email = str(payload.email).strip().lower()
    user = session.scalar(select(User).where(User.email == normalized_email))
    credential = session.scalar(select(UserCredential).where(UserCredential.user_id == user.id)) if user else None
    if not user or not credential or not verify_password(credential.password_hash, payload.password) or user.status != "active":
        session.add(AuditEvent(id=uuid4(), event_type="login_failure", actor_user_id=user.id if user else None, resource_type="user", resource_id=str(user.id) if user else None, result="failure"))
        session.commit()
        raise safe_authentication_error()
    session_id = uuid4()
    token, expires_at = token_manager.issue(user.id, session_id)
    session.add(AuthSession(id=session_id, user_id=user.id, issued_at=datetime.now(timezone.utc), expires_at=expires_at))
    session.add(AuditEvent(id=uuid4(), event_type="login_success", actor_user_id=user.id, resource_type="user", resource_id=str(user.id), result="success"))
    session.commit()
    # UserResponse declares from_attributes, so pydantic validates the ORM row into it.
    return TokenResponse(access_token=token, expires_at=expires_at, user=user)  # pyright: ignore[reportArgumentType]


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, session: Session = Depends(get_session), token_manager: TokenManager = Depends(get_token_manager)) -> None:
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        claims = token_manager.decode(authorization[7:])
        session_id = claims["jti"]
    except Exception:
        raise safe_authentication_error() from None
    auth_session = session.get(AuthSession, session_id)
    if not auth_session or auth_session.revoked_at is not None:
        raise safe_authentication_error()
    auth_session.revoked_at = datetime.now(timezone.utc)
    session.add(AuditEvent(id=uuid4(), event_type="logout", actor_user_id=auth_session.user_id, resource_type="auth_session", resource_id=str(auth_session.id), result="success"))
    session.commit()


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    request: Request,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
) -> TokenResponse:
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        claims = token_manager.decode(authorization[7:])
        session_id = claims["jti"]
    except Exception:
        raise safe_authentication_error() from None
    auth_session = session.get(AuthSession, session_id)
    if not auth_session or auth_session.revoked_at is not None:
        raise safe_authentication_error()
    now = datetime.now(timezone.utc)
    if auth_session.expires_at < now:
        raise safe_authentication_error()

    user = session.get(User, auth_session.user_id)
    if not user or user.status != "active":
        raise safe_authentication_error()

    # Token rotation: revoke current session and issue fresh one
    auth_session.revoked_at = now
    new_session_id = uuid4()
    new_token, new_expires_at = token_manager.issue(user.id, new_session_id)
    session.add(AuthSession(id=new_session_id, user_id=user.id, issued_at=now, expires_at=new_expires_at))
    session.add(
        AuditEvent(
            id=uuid4(),
            event_type="token_refresh",
            actor_user_id=user.id,
            resource_type="auth_session",
            resource_id=str(new_session_id),
            result="success",
        )
    )
    session.commit()
    return TokenResponse(access_token=new_token, expires_at=new_expires_at, user=user)  # pyright: ignore[reportArgumentType]


@router.get("/sessions", response_model=list[SessionResponse])
def list_sessions(
    request: Request,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
) -> list[SessionResponse]:
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        claims = token_manager.decode(authorization[7:])
        session_id = claims["jti"]
    except Exception:
        raise safe_authentication_error() from None
    auth_session = session.get(AuthSession, session_id)
    if not auth_session or auth_session.revoked_at is not None:
        raise safe_authentication_error()
    stmt = (
        select(AuthSession)
        .where(AuthSession.user_id == auth_session.user_id, AuthSession.revoked_at.is_(None))
        .order_by(desc(AuthSession.issued_at))
    )
    return list(session.scalars(stmt))


@router.delete("/sessions/{target_session_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_session(
    target_session_id: UUID,
    request: Request,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
) -> None:
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        claims = token_manager.decode(authorization[7:])
        session_id = claims["jti"]
    except Exception:
        raise safe_authentication_error() from None
    caller_session = session.get(AuthSession, session_id)
    if not caller_session or caller_session.revoked_at is not None:
        raise safe_authentication_error()

    target = session.get(AuthSession, target_session_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    if target.user_id != caller_session.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot revoke another user's session")

    now = datetime.now(timezone.utc)
    target.revoked_at = now
    session.add(
        AuditEvent(
            id=uuid4(),
            event_type="session_revocation",
            actor_user_id=caller_session.user_id,
            resource_type="auth_session",
            resource_id=str(target.id),
            result="success",
        )
    )
    session.commit()
