from datetime import datetime, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select

from database.models import AuthSession, User

ADMIN_ROLE = "admin"


def get_authenticated_user(request: Request) -> User:
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        claims = request.app.state.token_manager.decode(authorization[7:])
        user_id = UUID(str(claims["sub"]))
        session_id = UUID(str(claims["jti"]))
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token") from None
    session_factory = request.app.state.session_factory
    with session_factory() as session:
        auth_session = session.scalar(select(AuthSession).where(AuthSession.id == session_id, AuthSession.user_id == user_id))
        user = session.get(User, user_id)
        if not auth_session or not user or auth_session.revoked_at is not None or auth_session.expires_at <= datetime.now(timezone.utc) or user.status != "active":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication is no longer valid")
        return user


def get_admin_user(user: User = Depends(get_authenticated_user)) -> User:
    """Require a platform operator.

    The role is read from the user row rather than the token, so revoking operator
    access takes effect immediately instead of lasting until the token expires.
    """
    if getattr(user, "role", "trader") != ADMIN_ROLE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ADMIN_REQUIRED", "message": "Platform operator access is required"},
        )
    return user


def enforce_trading_eligibility(request: Request, user: User) -> None:
    """Block trading actions for inactive accounts and, when configured, unverified KYC.

    ``app.state.require_kyc_for_trading`` is read per request so deployments can
    enable the gate without a code change, and tests can toggle it directly.
    """
    if user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ACCOUNT_INACTIVE", "message": f"Account status '{user.status}' cannot trade"},
        )
    if getattr(request.app.state, "require_kyc_for_trading", False):
        kyc_status = getattr(user, "kyc_status", "unverified")
        if kyc_status != "verified":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "KYC_REQUIRED",
                    "message": "Identity verification must be completed before this action",
                },
            )