from uuid import UUID


class AuthError(Exception):
    """The caller presented a credential that cannot be used."""


def resolve_user_id(auth_header: str, token_manager) -> UUID | None:
    """Return the caller's id, or None for an anonymous request.

    An absent header is a legitimate anonymous read of public market data. A header
    that is present but malformed or expired is not: silently treating it as anonymous
    returned an empty dashboard with `200`, so the browser could not tell that its
    session had ended and never refreshed it.
    """
    if not auth_header:
        return None
    if not auth_header.startswith("Bearer "):
        raise AuthError("Authorization header must use the Bearer scheme")
    try:
        claims = token_manager.decode(auth_header[7:])
        return UUID(str(claims["sub"]))
    except Exception as error:
        raise AuthError("Invalid or expired token") from error
