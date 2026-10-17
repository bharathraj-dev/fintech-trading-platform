import secrets

from fastapi import HTTPException, Request, status
from pydantic import SecretStr


def require_order_service(request: Request) -> None:
    expected: SecretStr | None = request.app.state.order_service_token
    presented = request.headers.get("X-Order-Service-Token", "")
    if expected is None or not secrets.compare_digest(presented, expected.get_secret_value()):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authorized Order service identity required",
        )