"""Refresh and action tokens that live longer than an access token.

An access token is a fifteen-minute assertion about a live session; a fifteen-minute
credential cannot be renewed with itself, which is why a closed tab used to cost a
re-login. These are the two long-lived credentials instead:

* a refresh token, one per session, rotating on every use. Rotation means a stolen
  copy is only useful once, and the second use of a revoked token is the signal that
  someone else has it - at which point the whole session family is revoked.
* a single-use action token for password reset and email verification.

Neither is stored in plaintext. A bearer credential sitting in a table is a working
password for anyone who can read a backup, so the row keeps a SHA-256 digest and the
value itself is returned to the caller exactly once.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from database.models import AuthActionToken, AuthRefreshToken, AuthSession

PASSWORD_RESET = "password_reset"
EMAIL_VERIFICATION = "email_verification"


def digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_token() -> str:
    # 32 bytes of entropy from the OS; the digest above is what makes it unguessable
    # in a dump, not the length of the string.
    return secrets.token_urlsafe(32)


def issue_refresh_token(
    session: Session,
    *,
    user_id: UUID,
    session_id: UUID,
    ttl_seconds: int,
    now: datetime | None = None,
    replaces: AuthRefreshToken | None = None,
) -> tuple[str, datetime]:
    """Mint a refresh token, spending `replaces` in the same transaction.

    Retirement and replacement happen together so there is no instant where both
    the old and the new credential are live, and so the old row carries the pointer
    that makes a replay traceable to the token that superseded it.
    """
    issued_at = now or datetime.now(timezone.utc)
    expires_at = issued_at + timedelta(seconds=ttl_seconds)
    token = _new_token()
    record = AuthRefreshToken(
        id=uuid4(),
        user_id=user_id,
        session_id=session_id,
        token_hash=digest(token),
        issued_at=issued_at,
        expires_at=expires_at,
    )
    session.add(record)
    if replaces is not None:
        replaces.revoked_at = issued_at
        replaces.replaced_by = record.id
    return token, expires_at


def revoke_refresh_family(session: Session, *, session_id: UUID, now: datetime) -> None:
    """Kill every refresh token minted for one session.

    Called on logout, on a replayed token, and on a password change: in all three
    cases anything that can still refresh belongs to a session that should be gone.
    """
    session.execute(
        update(AuthRefreshToken)
        .where(AuthRefreshToken.session_id == session_id, AuthRefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


def revoke_all_refresh_tokens(session: Session, *, user_id: UUID, now: datetime) -> None:
    session.execute(
        update(AuthRefreshToken)
        .where(AuthRefreshToken.user_id == user_id, AuthRefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    session.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )


def find_refresh_token(session: Session, *, token: str) -> AuthRefreshToken | None:
    return session.scalar(
        select(AuthRefreshToken).where(AuthRefreshToken.token_hash == digest(token))
    )


def revoke_by_refresh_token(session: Session, *, token: str, now: datetime) -> UUID | None:
    """Revoke a session using its refresh token, without needing a live access token.

    A closed browser usually comes back holding nothing but an expired access token
    and the refresh token, so signing out has to work from the refresh token alone -
    otherwise a credential stays valid for a month after the user asked for it to go.
    """
    record = find_refresh_token(session, token=token)
    if record is None:
        return None
    revoke_refresh_family(session, session_id=record.session_id, now=now)
    session.execute(
        update(AuthSession)
        .where(AuthSession.id == record.session_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    return record.session_id


class RefreshTokenReplayed(Exception):
    """A rotated token was presented again; the family is no longer trustworthy."""


def claim_refresh_token(
    session: Session,
    *,
    token: str,
    now: datetime | None = None,
) -> AuthRefreshToken:
    """Validate and spend a refresh token, returning the row it belonged to.

    Raises `RefreshTokenReplayed` when a consumed token comes back. That is not a
    retry: a client that lost the response still holds the token it was given, and
    the only way both copies are in circulation is that one of them was stolen.
    """
    current = now or datetime.now(timezone.utc)
    record = session.scalar(
        select(AuthRefreshToken).where(AuthRefreshToken.token_hash == digest(token)).with_for_update()
    )
    if record is None:
        raise ValueError("Refresh token is unknown")
    if record.revoked_at is not None or record.expires_at <= current:
        revoke_refresh_family(session, session_id=record.session_id, now=current)
        session.execute(
            update(AuthSession)
            .where(AuthSession.id == record.session_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=current)
        )
        raise RefreshTokenReplayed("Refresh token was already used or has expired")
    return record


def issue_action_token(
    session: Session,
    *,
    user_id: UUID,
    purpose: str,
    ttl_seconds: int,
    now: datetime | None = None,
) -> str:
    issued_at = now or datetime.now(timezone.utc)
    # Only the newest link for a purpose should work, so the previous ones are spent
    # rather than left valid until their own expiry.
    session.execute(
        update(AuthActionToken)
        .where(
            AuthActionToken.user_id == user_id,
            AuthActionToken.purpose == purpose,
            AuthActionToken.consumed_at.is_(None),
        )
        .values(consumed_at=issued_at)
    )
    token = _new_token()
    session.add(
        AuthActionToken(
            id=uuid4(),
            user_id=user_id,
            purpose=purpose,
            token_hash=digest(token),
            expires_at=issued_at + timedelta(seconds=ttl_seconds),
        )
    )
    return token


def find_action_token(session: Session, *, token: str, purpose: str) -> AuthActionToken | None:
    """Look up a token row without requiring it to be unused.

    `claim_action_token` hides the difference between unknown, spent and expired on
    purpose. A caller with a benign reason to accept a spent token - an email link
    the browser reloaded - needs the row itself, so this lookup returns it and
    leaves the decision to the caller.
    """
    return session.scalar(
        select(AuthActionToken).where(
            AuthActionToken.token_hash == digest(token), AuthActionToken.purpose == purpose
        )
    )


def claim_action_token(
    session: Session,
    *,
    token: str,
    purpose: str,
    now: datetime | None = None,
) -> AuthActionToken | None:
    """Spend a single-use token, or return None when it is not usable.

    There is deliberately no distinction between unknown, spent and expired: the
    caller answers all three the same way, so a probe cannot learn which of them it
    hit.
    """
    current = now or datetime.now(timezone.utc)
    record = session.scalar(
        select(AuthActionToken)
        .where(AuthActionToken.token_hash == digest(token), AuthActionToken.purpose == purpose)
        .with_for_update()
    )
    if record is None or record.consumed_at is not None or record.expires_at <= current:
        return None
    record.consumed_at = current
    return record
