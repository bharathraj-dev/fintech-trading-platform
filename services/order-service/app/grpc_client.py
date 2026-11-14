import logging
from datetime import datetime
from decimal import Decimal
from uuid import UUID

import httpx
from fastapi import status

logger = logging.getLogger(__name__)


def _error_from_response(resp: httpx.Response, code: str, message: str) -> "ServiceCallError":
    """Turn a service's `{code, message}` detail into the error the route re-raises."""
    try:
        detail = resp.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, dict):
        code = detail.get("code", code)
        message = detail.get("message", message)
    elif isinstance(detail, str):
        message = detail
    return ServiceCallError(
        resp.status_code if resp.status_code < 500 else status.HTTP_503_SERVICE_UNAVAILABLE,
        code,
        message,
    )


class ServiceCallError(Exception):
    """A downstream service refused or could not serve the call.

    Propagated instead of returning `None` because an order whose funds were never
    reserved must not be accepted: the caller has to see the failure.
    """

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class ServiceIntegrationClient:
    def __init__(self, settings):
        self.settings = settings
        self.wallet_service_url = settings.wallet_service_url.rstrip("/")
        self.market_service_url = settings.market_service_url.rstrip("/")
        self.order_service_token = (
            settings.order_service_token.get_secret_value()
            if hasattr(settings.order_service_token, "get_secret_value")
            else str(settings.order_service_token)
        )
        self.http_client = httpx.Client(timeout=httpx.Timeout(5.0, connect=2.0))

    def close(self):
        self.http_client.close()

    def reserve_wallet_funds(
        self,
        *,
        order_id: UUID,
        user_id: UUID,
        side: str,
        base_asset: str,
        quote_asset: str,
        quantity: Decimal,
        reservation_price: Decimal | None,
        idempotency_key: str,
        correlation_id: str | None = None,
    ) -> dict | None:
        url = f"{self.wallet_service_url}/api/wallet/order-reservations"
        payload = {
            "order_id": str(order_id),
            "account_id": str(user_id),
            "side": side.lower(),
            "base_asset": base_asset,
            "quote_asset": quote_asset,
            "quantity": str(quantity),
            "reservation_price": str(reservation_price) if reservation_price is not None else None,
            "idempotency_key": idempotency_key,
            "correlation_id": correlation_id,
        }
        headers = {"X-Internal-Service-Token": self.order_service_token}
        try:
            resp = self.http_client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as error:
            raise ServiceCallError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "WALLET_UNAVAILABLE",
                f"wallet-service is unreachable: {error}",
            ) from error
        if resp.status_code in (200, 201):
            return resp.json()

        raise _error_from_response(resp, "WALLET_ERROR", resp.text)

    def adjust_wallet_reservation(
        self,
        *,
        reservation_id: UUID,
        user_id: UUID,
        order_id: UUID,
        quantity: Decimal,
        reservation_price: Decimal | None,
        idempotency_key: str,
        correlation_id: str | None = None,
    ) -> dict | None:
        """Move a live lock to the amended order's terms, in one movement.

        Release-then-reserve would expose the trader's own funds to other orders in
        between, so an amend could fail for money the trader still has. The lock is
        re-pointed at the replacement order, which is the only live claim on it.
        """
        url = f"{self.wallet_service_url}/api/wallet/order-reservations/{reservation_id}/adjust"
        payload = {
            "account_id": str(user_id),
            "order_id": str(order_id),
            "quantity": str(quantity),
            "reservation_price": str(reservation_price) if reservation_price is not None else None,
            "idempotency_key": idempotency_key,
            "correlation_id": correlation_id,
        }
        headers = {"X-Internal-Service-Token": self.order_service_token}
        try:
            resp = self.http_client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as error:
            raise ServiceCallError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "WALLET_UNAVAILABLE",
                f"wallet-service is unreachable: {error}",
            ) from error
        if resp.status_code in (200, 201):
            return resp.json()
        raise _error_from_response(resp, "WALLET_ERROR", resp.text)

    def release_wallet_reservation(
        self,
        *,
        reservation_id: UUID,
        user_id: UUID,
        idempotency_key: str,
        correlation_id: str | None = None,
    ) -> bool:
        url = f"{self.wallet_service_url}/api/wallet/order-reservations/{reservation_id}/release"
        payload = {
            "account_id": str(user_id),
            "idempotency_key": idempotency_key,
            "correlation_id": correlation_id,
        }
        headers = {"X-Internal-Service-Token": self.order_service_token}
        try:
            resp = self.http_client.post(url, json=payload, headers=headers)
            return resp.status_code in (200, 204)
        except Exception as e:
            logger.warning("Failed to release wallet reservation: %s", e)
            return False

    def submit_matching_order(
        self,
        *,
        order_id: UUID,
        client_order_id: str,
        account_id: UUID,
        instrument_id: UUID,
        side: str,
        order_type: str,
        time_in_force: str,
        quantity: Decimal,
        limit_price: Decimal | None,
        stop_price: Decimal | None,
        price_protection_price: Decimal | None,
        correlation_id: str | None,
        idempotency_key: str,
    ) -> dict | None:
        try:
            import grpc
            from generated import market_pb2, matching_pb2, matching_pb2_grpc

            # DecimalValue is declared in market.proto and only imported by
            # matching.proto, so the message class lives on market_pb2. The engine
            # also rejects any value with more decimal places than `scale`.
            def decimal_value(value: Decimal) -> market_pb2.DecimalValue:
                return market_pb2.DecimalValue(value=str(value), scale=8)

            channel = grpc.insecure_channel(self.settings.matching_grpc_target)
            stub = matching_pb2_grpc.MatchingServiceStub(channel)

            side_enum = (
                matching_pb2.ORDER_SIDE_BUY
                if side.lower() == "buy"
                else matching_pb2.ORDER_SIDE_SELL
            )
            type_map = {
                "market": matching_pb2.ORDER_TYPE_MARKET,
                "limit": matching_pb2.ORDER_TYPE_LIMIT,
                "stop_limit": matching_pb2.ORDER_TYPE_STOP_LIMIT,
            }
            type_enum = type_map.get(order_type.lower(), matching_pb2.ORDER_TYPE_LIMIT)

            tif_map = {
                "gtc": matching_pb2.TIME_IN_FORCE_GTC,
                "ioc": matching_pb2.TIME_IN_FORCE_IOC,
                "fok": matching_pb2.TIME_IN_FORCE_FOK,
                "day": matching_pb2.TIME_IN_FORCE_DAY,
            }
            tif_enum = tif_map.get(time_in_force.lower(), matching_pb2.TIME_IN_FORCE_GTC)

            proto_req = matching_pb2.OrderRequest(
                order_id=str(order_id),
                client_order_id=client_order_id,
                account_id=str(account_id),
                instrument_id=str(instrument_id),
                side=side_enum,
                type=type_enum,
                time_in_force=tif_enum,
                quantity=decimal_value(quantity),
                limit_price=decimal_value(limit_price) if limit_price else None,
                stop_price=decimal_value(stop_price) if stop_price else None,
                price_protection_price=decimal_value(price_protection_price) if price_protection_price else None,
                idempotency_key=idempotency_key,
                correlation_id=correlation_id or "",
            )
            metadata = (("x-internal-service-token", self.order_service_token),)
            response = stub.SubmitOrder(proto_req, metadata=metadata, timeout=3.0)
            channel.close()

            status = response.status
            state_names = {
                matching_pb2.ORDER_STATE_ACCEPTED: "accepted",
                matching_pb2.ORDER_STATE_PARTIALLY_FILLED: "partially_filled",
                matching_pb2.ORDER_STATE_FILLED: "filled",
                matching_pb2.ORDER_STATE_CANCELLED: "cancelled",
                matching_pb2.ORDER_STATE_REJECTED: "rejected",
                matching_pb2.ORDER_STATE_EXPIRED: "expired",
            }
            return {
                "state": state_names.get(status.state, "accepted"),
                "rejection_code": status.rejection_code,
                "rejection_message": status.rejection_message,
            }
        except Exception as e:
            logger.warning("Matching engine call skipped or failed: %s", e)
            return None

    def cancel_matching_order(
        self,
        *,
        order_id: UUID,
        account_id: UUID,
        idempotency_key: str,
        correlation_id: str | None,
    ) -> bool:
        """Cancel in the book, and report the truth about whether it happened.

        This used to return True even when the call failed, which marked orders
        cancelled in the database while they were still live and matchable. NOT_FOUND
        is still success - the order is not in the book either way.
        """
        import grpc
        from generated import matching_pb2, matching_pb2_grpc

        try:
            channel = grpc.insecure_channel(self.settings.matching_grpc_target)
            stub = matching_pb2_grpc.MatchingServiceStub(channel)
            proto_req = matching_pb2.CancelOrderRequest(
                order_id=str(order_id),
                account_id=str(account_id),
                idempotency_key=idempotency_key,
                correlation_id=correlation_id or "",
            )
            metadata = (("x-internal-service-token", self.order_service_token),)
            try:
                stub.CancelOrder(proto_req, metadata=metadata, timeout=3.0)
            finally:
                channel.close()
            return True
        except grpc.RpcError as error:
            if error.code() == grpc.StatusCode.NOT_FOUND:
                logger.info("Cancel %s: the engine has no such order, treating as cancelled", order_id)
                return True
            raise ServiceCallError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "MATCHING_UNAVAILABLE",
                f"matching-engine could not cancel this order: {error.details() or error.code().name}",
            ) from error
        except Exception as error:
            raise ServiceCallError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "MATCHING_UNAVAILABLE",
                f"matching-engine could not cancel this order: {error}",
            ) from error

    def market_reference(self, instrument_id: UUID) -> tuple[Decimal, datetime]:
        """Last traded price and the moment it printed.

        A risk check cannot value an order without a mark price, and a gate that
        quietly skipped itself while market data was missing would approve every
        order during an outage. The caller gets an error instead.
        """
        url = f"{self.market_service_url}/api/market/snapshot/{instrument_id}"
        try:
            resp = self.http_client.get(url)
        except httpx.HTTPError as error:
            raise ServiceCallError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "MARKET_DATA_UNAVAILABLE",
                f"market-service is unreachable: {error}",
            ) from error
        if resp.status_code != 200:
            raise ServiceCallError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "MARKET_DATA_UNAVAILABLE",
                "No market data is available for this instrument yet",
            )
        body = resp.json()
        return Decimal(str(body["last_price"])), datetime.fromisoformat(str(body["event_time"]))

    def wallet_available(self, user_token: str, asset: str) -> Decimal:
        """Free (unlocked) balance of one asset, read as the acting user.

        The balance endpoint is user-scoped, so this forwards the caller's own bearer
        token rather than the service token: the order service may only read the
        wallet of the person placing the order.
        """
        url = f"{self.wallet_service_url}/api/wallet/balances"
        try:
            resp = self.http_client.get(url, params={"assets": asset}, headers={"Authorization": f"Bearer {user_token}"})
        except httpx.HTTPError as error:
            raise ServiceCallError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "WALLET_UNAVAILABLE",
                f"wallet-service is unreachable: {error}",
            ) from error
        if resp.status_code != 200:
            raise _error_from_response(resp, "WALLET_UNAVAILABLE", "Could not read the wallet balance")
        balances = resp.json().get("balances", [])
        for balance in balances:
            if balance.get("asset") == asset:
                return Decimal(str(balance["available"]))
        return Decimal("0")

    def portfolio_risk(self, account_id: UUID, user_token: str) -> dict:
        """Equity, gross exposure and drawdown from the service that owns positions."""
        try:
            import grpc
            from generated import portfolio_pb2, portfolio_pb2_grpc

            channel = grpc.insecure_channel(self.settings.portfolio_grpc_target)
            stub = portfolio_pb2_grpc.PortfolioServiceStub(channel)
            metadata = (
                ("x-internal-service-token", self.order_service_token),
                ("authorization", f"Bearer {user_token}"),
            )
            try:
                response = stub.GetRiskSnapshot(
                    portfolio_pb2.GetRiskSnapshotRequest(account_id=str(account_id)),
                    metadata=metadata,
                    timeout=3.0,
                )
            finally:
                channel.close()
            return {
                "equity": Decimal(response.equity.value),
                "exposure": Decimal(response.gross_exposure.value),
                "drawdown": Decimal(response.current_drawdown.value),
            }
        except Exception as error:
            raise ServiceCallError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "PORTFOLIO_UNAVAILABLE",
                f"portfolio risk data is unavailable: {error}",
            ) from error

    def check_risk(
        self,
        *,
        request_id: str,
        order_id: UUID,
        client_order_id: str,
        account_id: UUID,
        instrument_id: UUID,
        quote_asset: str,
        side: str,
        order_type: str,
        time_in_force: str,
        quantity: Decimal,
        limit_price: Decimal | None,
        stop_price: Decimal | None,
        price_protection_price: Decimal | None,
        user_token: str,
        idempotency_key: str,
        correlation_id: str | None,
    ) -> dict:
        """Ask risk-service to approve this order before any money moves.

        Every input the evaluator needs is fetched rather than defaulted: a zeroed
        equity or a stale mark price would approve orders the policy meant to stop.
        """
        mark_price, market_at = self.market_reference(instrument_id)
        risk_state = self.portfolio_risk(account_id, user_token)
        available_margin = self.wallet_available(user_token, quote_asset)

        try:
            import grpc
            from generated import market_pb2, matching_pb2, risk_pb2, risk_pb2_grpc

            def decimal_value(value: Decimal) -> "market_pb2.DecimalValue":
                return market_pb2.DecimalValue(value=format(value, ".8f"), scale=8)

            side_enum = (
                matching_pb2.ORDER_SIDE_BUY if side.lower() == "buy" else matching_pb2.ORDER_SIDE_SELL
            )
            type_map = {
                "market": matching_pb2.ORDER_TYPE_MARKET,
                "limit": matching_pb2.ORDER_TYPE_LIMIT,
                "stop_limit": matching_pb2.ORDER_TYPE_STOP_LIMIT,
            }
            tif_map = {
                "gtc": matching_pb2.TIME_IN_FORCE_GTC,
                "ioc": matching_pb2.TIME_IN_FORCE_IOC,
                "fok": matching_pb2.TIME_IN_FORCE_FOK,
                "day": matching_pb2.TIME_IN_FORCE_DAY,
            }
            order_message = matching_pb2.OrderRequest(
                order_id=str(order_id),
                client_order_id=client_order_id,
                account_id=str(account_id),
                instrument_id=str(instrument_id),
                side=side_enum,
                type=type_map.get(order_type.lower(), matching_pb2.ORDER_TYPE_LIMIT),
                time_in_force=tif_map.get(time_in_force.lower(), matching_pb2.TIME_IN_FORCE_GTC),
                quantity=decimal_value(quantity),
                limit_price=decimal_value(limit_price) if limit_price else None,
                stop_price=decimal_value(stop_price) if stop_price else None,
                price_protection_price=decimal_value(price_protection_price) if price_protection_price else None,
                idempotency_key=idempotency_key,
                correlation_id=correlation_id or "",
            )
            request = risk_pb2.RiskCheckRequest(
                request_id=request_id,
                account_id=str(account_id),
                order=order_message,
                mark_price=decimal_value(mark_price),
                account_equity=decimal_value(risk_state["equity"]),
                available_margin=decimal_value(available_margin),
                current_exposure=decimal_value(risk_state["exposure"]),
                current_drawdown=decimal_value(risk_state["drawdown"]),
                idempotency_key=idempotency_key,
                correlation_id=correlation_id or "",
            )
            request.market_data_at.FromDatetime(market_at)

            channel = grpc.insecure_channel(self.settings.risk_grpc_target)
            stub = risk_pb2_grpc.RiskServiceStub(channel)
            try:
                response = stub.CheckOrder(
                    request,
                    metadata=(("authorization", f"Bearer {user_token}"),),
                    timeout=5.0,
                )
            finally:
                channel.close()
        except ServiceCallError:
            raise
        except Exception as error:
            raise ServiceCallError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "RISK_UNAVAILABLE",
                f"risk-service could not evaluate this order: {error}",
            ) from error

        approved = response.decision == risk_pb2.RISK_DECISION_APPROVED
        return {
            "approved": approved,
            "decision": risk_pb2.RiskDecision.Name(response.decision).removeprefix("RISK_DECISION_").lower(),
            "failure_code": (
                risk_pb2.RiskFailureCode.Name(response.failure_code).removeprefix("RISK_FAILURE_CODE_")
                if response.failure_code != risk_pb2.RISK_FAILURE_CODE_UNSPECIFIED
                else None
            ),
            "failure_message": response.failure_message,
            "policy_version": response.policy_version,
            "decision_id": response.decision_id or None,
        }

    def link_risk_decision(
        self,
        *,
        decision_id: UUID,
        order_id: UUID,
        account_id: UUID,
        idempotency_key: str,
        correlation_id: str | None,
        user_token: str,
    ) -> bool:
        """Attach the approved risk decision to the order that was just created."""
        try:
            import grpc
            from generated import risk_pb2, risk_pb2_grpc

            channel = grpc.insecure_channel(self.settings.risk_grpc_target)
            stub = risk_pb2_grpc.RiskServiceStub(channel)
            try:
                response = stub.LinkOrderDecision(
                    risk_pb2.LinkOrderDecisionRequest(
                        decision_id=str(decision_id),
                        account_id=str(account_id),
                        order_id=str(order_id),
                        idempotency_key=idempotency_key,
                        correlation_id=correlation_id or "",
                    ),
                    metadata=(("authorization", f"Bearer {user_token}"),),
                    timeout=3.0,
                )
            finally:
                channel.close()
            return bool(response.linked)
        except Exception as error:
            logger.warning("Risk decision link failed: %s", error)
            return False

