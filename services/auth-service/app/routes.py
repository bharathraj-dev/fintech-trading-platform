import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from common.crypto import TokenManager
from common.mail import MailDeliveryError, MailTransport, OutgoingMail, render_action_mail
from common.settings import ServiceSettings
from database.models import AuditEvent, AuthSession, User, UserCredential

from .schemas import (
    ActionTokenResponse,
    EmailVerificationConfirm,
    LoginRequest,
    PasswordChangeRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshRequest,
    RegistrationRequest,
    SessionResponse,
    TokenResponse,
    UserResponse,
)
from .security import hash_password, verify_password
from .tokens import (
    EMAIL_VERIFICATION,
    PASSWORD_RESET,
    RefreshTokenReplayed,
    claim_action_token,
    claim_refresh_token,
    find_action_token,
    issue_action_token,
    issue_refresh_token,
    revoke_all_refresh_tokens,
    revoke_by_refresh_token,
    revoke_refresh_family,
)

router = APIRouter(prefix="/api/auth", tags=["authentication"])
logger = logging.getLogger(__name__)


def get_session(request: Request):
    session_factory = request.app.state.session_factory
    with session_factory() as session:
        yield session


def get_token_manager(request: Request) -> TokenManager:
    return request.app.state.token_manager


def get_auth_settings(request: Request) -> ServiceSettings:
    return request.app.state.auth_settings


def get_mail_transport(request: Request) -> MailTransport:
    return request.app.state.mail_transport


VERIFICATION_PATH = "/verify-email"
RESET_PATH = "/reset-password"


def _action_url(settings: ServiceSettings, purpose: str, token: str) -> str:
    """The link a recipient can actually open, built from the public origin.

    Not from the request's own host: the service is reached through the gateway on an
    internal name, so a link built from `Host` would be unroutable from a phone.
    """
    path = VERIFICATION_PATH if purpose == EMAIL_VERIFICATION else RESET_PATH
    return f"{settings.app_public_url.rstrip('/')}{path}?token={quote(token, safe='')}"


def _deliver(transport: MailTransport, mail: OutgoingMail, endpoint: str) -> None:
    try:
        transport.send(mail)
    except MailDeliveryError as error:
        # The exception carries a status code or a transport message, never the body,
        # so it is safe to log. The request has already been answered successfully:
        # the token is committed and the caller can retry the resend instead.
        logger.error("mail.delivery_failed: %s", error, extra={"endpoint": endpoint, "result": "failure"})


def _queue_action_mail(
    background: BackgroundTasks,
    transport: MailTransport,
    settings: ServiceSettings,
    *,
    to: str,
    purpose: str,
    token: str,
) -> None:
    """Hand the link to the mail transport after the response goes out.

    Sending inline would add a provider round-trip to exactly one branch of
    /password-reset/request - the branch where the address belongs to an account - and
    that difference in latency is a timing oracle in a handler whose entire job is to
    answer identically either way. Deferring it also means a mail outage cannot turn a
    committed reset request into a 500.
    """
    ttl = (
        settings.auth_verification_token_ttl_seconds
        if purpose == EMAIL_VERIFICATION
        else settings.auth_reset_token_ttl_seconds
    )
    mail = render_action_mail(
        to=to,
        purpose=purpose,
        action_url=_action_url(settings, purpose, token),
        ttl_seconds=ttl,
    )
    endpoint = VERIFICATION_PATH if purpose == EMAIL_VERIFICATION else RESET_PATH
    background.add_task(_deliver, transport, mail, endpoint)


def safe_authentication_error() -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")


def invalid_token_error(message: str = "This link is invalid or has expired") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": "INVALID_TOKEN", "message": message},
    )


def _audit(session: Session, event_type: str, *, user_id: UUID | None, resource_type: str, resource_id: str, result: str = "success") -> None:
    session.add(
        AuditEvent(
            id=uuid4(),
            event_type=event_type,
            actor_user_id=user_id,
            resource_type=resource_type,
            resource_id=resource_id,
            result=result,
        )
    )


def _require_auth_session(request: Request, session: Session, token_manager: TokenManager) -> AuthSession:
    """Resolve the caller's live session row, or refuse the request.

    Every authenticated route here needs the same five steps - header, signature,
    session lookup, revocation check - so they live in one place instead of being
    copied into each handler with a slightly different 401 message.
    """
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        claims = token_manager.decode(authorization[7:])
        session_id = UUID(str(claims["jti"]))
    except Exception:
        raise safe_authentication_error() from None
    auth_session = session.get(AuthSession, session_id)
    if not auth_session or auth_session.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication is no longer valid")
    return auth_session


def _token_response(
    user: User,
    *,
    access_token: str,
    expires_at: datetime,
    refresh_token: str,
    refresh_expires_at: datetime,
) -> TokenResponse:
    return TokenResponse(
        access_token=access_token,
        expires_at=expires_at,
        refresh_token=refresh_token,
        refresh_expires_at=refresh_expires_at,
        user=UserResponse.model_validate(user),
    )


def _open_session(
    session: Session,
    token_manager: TokenManager,
    settings: ServiceSettings,
    user: User,
    *,
    now: datetime | None = None,
) -> tuple[TokenResponse, AuthSession]:
    """Create a session and its first refresh token. The caller commits.

    Nothing is committed here so registration can write the account and its first
    session in one transaction: an account that exists but was never handed a token
    is an account whose owner cannot tell whether registration worked.
    """
    current = now or datetime.now(timezone.utc)
    session_id = uuid4()
    access_token, expires_at = token_manager.issue(user.id, session_id)
    auth_session = AuthSession(
        id=session_id,
        user_id=user.id,
        issued_at=current,
        expires_at=current + timedelta(seconds=settings.jwt_refresh_token_ttl_seconds),
    )
    session.add(auth_session)
    # auth_refresh_tokens.session_id is a foreign key, so the session row has to be
    # flushed before the token row that points at it is inserted.
    session.flush()
    refresh_token, refresh_expires_at = issue_refresh_token(
        session,
        user_id=user.id,
        session_id=session_id,
        ttl_seconds=settings.jwt_refresh_token_ttl_seconds,
        now=current,
    )
    # The session lives exactly as long as the credential that can revive it. It used
    # to expire with the access token, which is why a live session could not be
    # refreshed: the row the refresh needed was already dead.
    auth_session.expires_at = refresh_expires_at
    return (
        _token_response(
            user,
            access_token=access_token,
            expires_at=expires_at,
            refresh_token=refresh_token,
            refresh_expires_at=refresh_expires_at,
        ),
        auth_session,
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegistrationRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
    settings: ServiceSettings = Depends(get_auth_settings),
    mail_transport: MailTransport = Depends(get_mail_transport),
) -> TokenResponse:
    normalized_email = str(payload.email).strip().lower()
    existing = session.scalar(select(User).where((User.email == normalized_email) | (User.username == payload.username)))
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with those registration details already exists")
    now = datetime.now(timezone.utc)
    user = User(id=uuid4(), username=payload.username, email=normalized_email, status="active")
    credential = UserCredential(user_id=user.id, password_hash=hash_password(payload.password))
    session.add_all([user, credential])
    verification_token = ""
    try:
        session.flush()
        _audit(session, "registration", user_id=user.id, resource_type="user", resource_id=str(user.id))
        response, _ = _open_session(session, token_manager, settings, user, now=now)
        # Registration does not block on proving the address, but the link has to
        # exist from the first minute or "unverified" becomes permanent.
        verification_token = issue_action_token(
            session,
            user_id=user.id,
            purpose=EMAIL_VERIFICATION,
            ttl_seconds=settings.auth_verification_token_ttl_seconds,
            now=now,
        )
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with those registration details already exists") from None
    _queue_action_mail(
        background_tasks,
        mail_transport,
        settings,
        to=normalized_email,
        purpose=EMAIL_VERIFICATION,
        token=verification_token,
    )
    return response


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
    settings: ServiceSettings = Depends(get_auth_settings),
) -> TokenResponse:
    normalized_email = str(payload.email).strip().lower()
    user = session.scalar(select(User).where(User.email == normalized_email))
    credential = session.scalar(select(UserCredential).where(UserCredential.user_id == user.id)) if user else None
    if not user or not credential or not verify_password(credential.password_hash, payload.password) or user.status != "active":
        _audit(session, "login_failure", user_id=user.id if user else None, resource_type="user", resource_id=str(user.id) if user else "", result="failure")
        session.commit()
        raise safe_authentication_error()
    response, _ = _open_session(session, token_manager, settings, user)
    _audit(session, "login_success", user_id=user.id, resource_type="user", resource_id=str(user.id))
    session.commit()
    return response


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    payload: RefreshRequest | None = None,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
) -> None:
    """End the caller's session, from a live access token or a refresh token.

    Accepting the refresh token matters for a browser that was closed and reopened
    later: its access token has expired, and without this path the refresh token
    would stay usable for its full month after the user asked to sign out.
    """
    now = datetime.now(timezone.utc)
    authorization = request.headers.get("Authorization", "")
    auth_session: AuthSession | None = None
    if authorization.startswith("Bearer "):
        try:
            claims = token_manager.decode(authorization[7:])
            auth_session = session.get(AuthSession, UUID(str(claims["jti"])))
        except Exception:
            auth_session = None
    if auth_session is not None and auth_session.revoked_at is None:
        auth_session.revoked_at = now
        revoke_refresh_family(session, session_id=auth_session.id, now=now)
        _audit(session, "logout", user_id=auth_session.user_id, resource_type="auth_session", resource_id=str(auth_session.id))
        session.commit()
        return
    if payload is not None and payload.refresh_token:
        revoked_session_id = revoke_by_refresh_token(session, token=payload.refresh_token, now=now)
        if revoked_session_id is None:
            raise safe_authentication_error()
        _audit(session, "logout", user_id=None, resource_type="auth_session", resource_id=str(revoked_session_id))
        session.commit()
        return
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    payload: RefreshRequest,
    request: Request,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
    settings: ServiceSettings = Depends(get_auth_settings),
) -> TokenResponse:
    """Exchange a refresh token for a new access token, rotating the refresh token.

    This no longer takes a bearer access token. Requiring a valid one made the
    endpoint useless in exactly the case it exists for: an expired access token.
    """
    now = datetime.now(timezone.utc)
    try:
        record = claim_refresh_token(session, token=payload.refresh_token, now=now)
    except RefreshTokenReplayed:
        # claim_refresh_token has already revoked the family; commit that before
        # answering, or the rollback would put the stolen token back in circulation.
        _audit(
            session,
            "token_refresh_replay",
            user_id=None,
            resource_type="refresh_token",
            resource_id="",
            result="denied",
        )
        session.commit()
        raise safe_authentication_error() from None
    except ValueError:
        raise safe_authentication_error() from None

    auth_session = session.get(AuthSession, record.session_id)
    user = session.get(User, record.user_id)
    if not auth_session or auth_session.revoked_at is not None or not user or user.status != "active":
        raise safe_authentication_error()

    access_token, expires_at = token_manager.issue(user.id, auth_session.id)
    new_refresh_token, refresh_expires_at = issue_refresh_token(
        session,
        user_id=user.id,
        session_id=auth_session.id,
        ttl_seconds=settings.jwt_refresh_token_ttl_seconds,
        now=now,
        replaces=record,
    )
    # A session that keeps being used keeps living; one that is not refreshed lapses
    # with its last token instead of being kept alive by a long-forgotten login.
    auth_session.expires_at = refresh_expires_at
    _audit(session, "token_refresh", user_id=user.id, resource_type="auth_session", resource_id=str(auth_session.id))
    session.commit()
    return _token_response(
        user,
        access_token=access_token,
        expires_at=expires_at,
        refresh_token=new_refresh_token,
        refresh_expires_at=refresh_expires_at,
    )


@router.get("/me", response_model=UserResponse)
def current_user(
    request: Request,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
) -> UserResponse:
    """The caller's auth record, including whether the address is verified.

    The profile endpoint in user-service returns the trading profile but not
    email_verified_at, so the account screen had no way to tell an unverified
    address from a verified one.
    """
    auth_session = _require_auth_session(request, session, token_manager)
    user = session.get(User, auth_session.user_id)
    if user is None:
        raise safe_authentication_error()
    return UserResponse.model_validate(user)


@router.get("/sessions", response_model=list[SessionResponse])
def list_sessions(
    request: Request,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
) -> list[SessionResponse]:
    auth_session = _require_auth_session(request, session, token_manager)
    stmt = (
        select(AuthSession)
        .where(AuthSession.user_id == auth_session.user_id, AuthSession.revoked_at.is_(None))
        .order_by(desc(AuthSession.issued_at))
    )
    return [
        SessionResponse.model_validate(row).model_copy(
            update={"current": row.id == auth_session.id}
        )
        for row in session.scalars(stmt)
    ]


@router.delete("/sessions/{target_session_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_session(
    target_session_id: UUID,
    request: Request,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
) -> None:
    caller_session = _require_auth_session(request, session, token_manager)

    target = session.get(AuthSession, target_session_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    if target.user_id != caller_session.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot revoke another user's session")

    now = datetime.now(timezone.utc)
    target.revoked_at = now
    # The access token dies with the session row that every service checks on each
    # request; the refresh token is a separate credential and needs its own kill.
    revoke_refresh_family(session, session_id=target.id, now=now)
    _audit(session, "session_revocation", user_id=caller_session.user_id, resource_type="auth_session", resource_id=str(target.id))
    session.commit()


@router.post("/password-reset/request", status_code=status.HTTP_202_ACCEPTED, response_model=ActionTokenResponse)
def request_password_reset(
    payload: PasswordResetRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    settings: ServiceSettings = Depends(get_auth_settings),
    mail_transport: MailTransport = Depends(get_mail_transport),
) -> ActionTokenResponse:
    """Start a reset for an address, whether or not it belongs to an account.

    The answer is the same either way. A different response for a known address turns
    this endpoint into a list of who banks here.
    """
    message = "If that address belongs to an account, a reset link has been sent to it."
    normalized_email = str(payload.email).strip().lower()
    user = session.scalar(select(User).where(User.email == normalized_email))
    token: str | None = None
    if user is not None and user.status != "closed":
        now = datetime.now(timezone.utc)
        token = issue_action_token(
            session,
            user_id=user.id,
            purpose=PASSWORD_RESET,
            ttl_seconds=settings.auth_reset_token_ttl_seconds,
            now=now,
        )
        _audit(session, "password_reset_requested", user_id=user.id, resource_type="user", resource_id=str(user.id))
        logger.info("Password reset requested for user %s", user.id)
    session.commit()
    if token is not None:
        _queue_action_mail(
            background_tasks,
            mail_transport,
            settings,
            to=normalized_email,
            purpose=PASSWORD_RESET,
            token=token,
        )
    return ActionTokenResponse(message=message, token=token if settings.auth_expose_action_tokens else None)


@router.post("/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
def confirm_password_reset(
    payload: PasswordResetConfirm,
    request: Request,
    session: Session = Depends(get_session),
) -> None:
    now = datetime.now(timezone.utc)
    record = claim_action_token(session, token=payload.token, purpose=PASSWORD_RESET, now=now)
    if record is None:
        raise invalid_token_error("This reset link is invalid or has expired")
    user = session.get(User, record.user_id)
    credential = session.get(UserCredential, record.user_id) if user else None
    if user is None or credential is None:
        raise invalid_token_error("This reset link is invalid or has expired")
    credential.password_hash = hash_password(payload.new_password)
    # A reset is also the recovery path for a compromised account, so every device
    # that was signed in has to be signed out. Access tokens still in flight expire
    # within fifteen minutes; the sessions and refresh tokens stop working now.
    credential.failed_attempts = 0
    credential.locked_until = None
    revoke_all_refresh_tokens(session, user_id=user.id, now=now)
    _audit(session, "password_reset_completed", user_id=user.id, resource_type="user", resource_id=str(user.id))
    session.commit()


@router.post("/password-change", response_model=TokenResponse)
def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
    settings: ServiceSettings = Depends(get_auth_settings),
) -> TokenResponse:
    """Change the password of a signed-in user and return a fresh token pair.

    Every other device is signed out. The tab that made the change keeps working,
    because being logged out of the device you just secured is not a feature.
    """
    auth_session = _require_auth_session(request, session, token_manager)
    user = session.get(User, auth_session.user_id)
    credential = session.get(UserCredential, auth_session.user_id) if user else None
    if user is None or credential is None or not verify_password(credential.password_hash, payload.current_password):
        raise safe_authentication_error()

    now = datetime.now(timezone.utc)
    credential.password_hash = hash_password(payload.new_password)
    revoke_all_refresh_tokens(session, user_id=user.id, now=now)
    # revoke_all_refresh_tokens revokes this session's row too; bring it back and
    # hand it a new refresh token so the caller is not the one being logged out.
    auth_session.revoked_at = None
    access_token, expires_at = token_manager.issue(user.id, auth_session.id)
    refresh_token, refresh_expires_at = issue_refresh_token(
        session,
        user_id=user.id,
        session_id=auth_session.id,
        ttl_seconds=settings.jwt_refresh_token_ttl_seconds,
        now=now,
    )
    auth_session.expires_at = refresh_expires_at
    _audit(session, "password_changed", user_id=user.id, resource_type="user", resource_id=str(user.id))
    session.commit()
    return _token_response(
        user,
        access_token=access_token,
        expires_at=expires_at,
        refresh_token=refresh_token,
        refresh_expires_at=refresh_expires_at,
    )


@router.post("/email-verification/request", status_code=status.HTTP_202_ACCEPTED, response_model=ActionTokenResponse)
def request_email_verification(
    request: Request,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    token_manager: TokenManager = Depends(get_token_manager),
    settings: ServiceSettings = Depends(get_auth_settings),
    mail_transport: MailTransport = Depends(get_mail_transport),
) -> ActionTokenResponse:
    auth_session = _require_auth_session(request, session, token_manager)
    user = session.get(User, auth_session.user_id)
    if user is None:
        raise safe_authentication_error()
    if user.email_verified_at is not None:
        return ActionTokenResponse(message="This address is already verified.")
    now = datetime.now(timezone.utc)
    token = issue_action_token(
        session,
        user_id=user.id,
        purpose=EMAIL_VERIFICATION,
        ttl_seconds=settings.auth_verification_token_ttl_seconds,
        now=now,
    )
    _audit(session, "email_verification_requested", user_id=user.id, resource_type="user", resource_id=str(user.id))
    session.commit()
    _queue_action_mail(
        background_tasks,
        mail_transport,
        settings,
        to=user.email,
        purpose=EMAIL_VERIFICATION,
        token=token,
    )
    return ActionTokenResponse(
        message="A verification link has been sent to the address on this account.",
        token=token if settings.auth_expose_action_tokens else None,
    )


@router.post("/email-verification/confirm", status_code=status.HTTP_204_NO_CONTENT)
def confirm_email_verification(
    payload: EmailVerificationConfirm,
    request: Request,
    session: Session = Depends(get_session),
) -> None:
    now = datetime.now(timezone.utc)
    record = claim_action_token(session, token=payload.token, purpose=EMAIL_VERIFICATION, now=now)
    if record is None:
        # A reloaded link is not an attack and not an error. If this verification
        # token was already spent and the address is verified, the outcome the
        # trader wanted has happened, so answer 204 instead of a red error page.
        # Password reset deliberately does not get this treatment: replaying a
        # reset link can only ever undo someone's intent.
        spent = find_action_token(session, token=payload.token, purpose=EMAIL_VERIFICATION)
        already_verified = session.get(User, spent.user_id) if spent is not None else None
        if already_verified is not None and already_verified.email_verified_at is not None:
            return
        raise invalid_token_error("This verification link is invalid or has expired")
    user = session.get(User, record.user_id)
    if user is None:
        raise invalid_token_error("This verification link is invalid or has expired")
    # Idempotent: a trader who clicks the same link twice does not get an error.
    user.email_verified_at = user.email_verified_at or now
    _audit(session, "email_verified", user_id=user.id, resource_type="user", resource_id=str(user.id))
    session.commit()
