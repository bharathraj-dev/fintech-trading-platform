import logging
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from common.crypto import TokenManager
from database.models import AuditEvent, AuthSession, User, UserCredential

from .schemas import LoginRequest, RegistrationRequest, TokenResponse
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