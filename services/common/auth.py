from datetime import datetime, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from common.crypto import TokenManager
from database.models import AuthSession, User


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