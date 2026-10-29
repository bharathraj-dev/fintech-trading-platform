"""Downstream calls that move money and inventory for a settled fill.

Both calls are idempotent on the execution id, which is what lets the worker
retry without tracking per-step progress: replaying the wallet consumption
returns the original result and replays the portfolio application without
touching the position twice.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import grpc
import httpx


# Business refusals that will never succeed on a retry: the reservation is gone,
# the fill does not fit inside it, or the identifiers disagree. Retrying these
# would only burn attempts and hide the problem.
WALLET_PERMANENT_CODES = frozenset(
    {
        "ACCOUNT_NOT_FOUND",
        "BALANCE_NOT_FOUND",
        "FEE_SCHEDULE_UNCONFIGURED",
        "IDEMPOTENCY_CONFLICT",
        "INVALID_AMOUNT",
        "INVALID_EXECUTION",
        "INVALID_RESERVATION",
        "OVERFILL",
        "PRICE_PROTECTION_BREACH",
        "RESERVATION_CLOSED",
        "RESERVATION_FORBIDDEN",
        "RESERVATION_NOT_FOUND",
    }
)

# A hash mismatch means the same execution id was already applied with different
# numbers; a bad request means the payload is wrong. Neither improves on retry.
# Every other status (permission, unavailable, deadline, failed precondition) is
# treated as retryable: it is usually a deploy or ordering problem that a later
# attempt can survive.
PORTFOLIO_PERMANENT_CODES = frozenset({"INVALID_ARGUMENT", "ALREADY_EXISTS"})


class SettlementError(Exception):
    """A settlement step failed.

    `permanent` separates "this fill can never settle" from "try again later", so
    the queue can stop retrying a broken record instead of looping forever.
    """

    def __init__(self, code: str, message: str, *, permanent: bool) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.permanent = permanent


def _secret(value) -> str:
    return value.get_secret_value() if hasattr(value, "get_secret_value") else str(value)


class WalletClient:
    def __init__(self, base_url: str, token, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = {"X-Internal-Service-Token": _secret(token)}
        self.client = httpx.Client(timeout=httpx.Timeout(timeout, connect=min(timeout, 5.0)))

    def close(self) -> None:
        self.client.close()

    def consume(
        self,
        *,
        reservation_id: UUID,
        execution_id: UUID,
        quantity: Decimal,
        price: Decimal,
        fee: Decimal,
        fee_asset: str | None,
        correlation_id: str | None,
    ) -> dict:
        url = f"{self.base_url}/api/wallet/order-reservations/{reservation_id}/executions"
        payload = {
            "execution_id": str(execution_id),
            "executed_quantity": str(quantity),
            "execution_price": str(price),
            "fee_amount": str(fee),
            "fee_asset": fee_asset,
            "correlation_id": correlation_id,
        }
        try:
            response = self.client.post(url, json=payload, headers=self.headers)
        except httpx.HTTPError as error:
            raise SettlementError(
                "WALLET_UNAVAILABLE",
                f"wallet-service is unreachable: {error}",
                permanent=False,
            ) from error

        if response.status_code in (200, 201):
            return response.json()

        code, message = "WALLET_ERROR", response.text
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None
        if isinstance(detail, dict):
            code = detail.get("code", code)
            message = detail.get("message", message)
        elif isinstance(detail, str):
            message = detail
        raise SettlementError(
            code,
            message,
            permanent=code in WALLET_PERMANENT_CODES and response.status_code < 500,
        )


class PortfolioClient:
    def __init__(self, target: str, token, timeout: float) -> None:
        from generated import portfolio_pb2_grpc

        self.channel = grpc.insecure_channel(target)
        self.stub = portfolio_pb2_grpc.PortfolioServiceStub(self.channel)
        self.metadata = (("x-internal-service-token", _secret(token)),)
        self.timeout = timeout

    def close(self) -> None:
        self.channel.close()

    def apply_execution(
        self,
        *,
        execution_id: UUID,
        account_id: UUID,
        instrument_id: UUID,
        side: str,
        quantity: Decimal,
        price: Decimal,
        quote_asset: str,
        inventory_after: Decimal | None,
        correlation_id: str | None,
    ) -> dict:
        from generated import market_pb2, matching_pb2, portfolio_pb2

        request = portfolio_pb2.ApplyExecutionRequest(
            execution_id=str(execution_id),
            account_id=str(account_id),
            instrument_id=str(instrument_id),
            side=matching_pb2.ORDER_SIDE_BUY if side == "buy" else matching_pb2.ORDER_SIDE_SELL,
            quantity=market_pb2.DecimalValue(value=str(quantity), scale=8),
            price=market_pb2.DecimalValue(value=str(price), scale=8),
            quote_asset=quote_asset,
            idempotency_key=f"settlement:{execution_id}",
            correlation_id=correlation_id or "",
        )
        if inventory_after is not None:
            request.inventory_after.value = format(inventory_after, ".8f")
            request.inventory_after.scale = 8
        try:
            response = self.stub.ApplyExecution(request, metadata=self.metadata, timeout=self.timeout)
        except grpc.RpcError as error:
            code = error.code()
            raise SettlementError(
                code.name if code is not None else "GRPC_ERROR",
                error.details() or "portfolio-service call failed",
                permanent=code is not None and code.name in PORTFOLIO_PERMANENT_CODES,
            ) from error
        return {"applied": bool(response.applied)}
