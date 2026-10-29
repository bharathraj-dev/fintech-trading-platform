import logging
from decimal import Decimal
from uuid import UUID

import httpx
from fastapi import status

logger = logging.getLogger(__name__)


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

        code, message = "WALLET_ERROR", resp.text
        try:
            detail = resp.json().get("detail")
        except ValueError:
            detail = None
        if isinstance(detail, dict):
            code = detail.get("code", code)
            message = detail.get("message", message)
        elif isinstance(detail, str):
            message = detail
        raise ServiceCallError(
            resp.status_code if resp.status_code < 500 else status.HTTP_503_SERVICE_UNAVAILABLE,
            code,
            message,
        )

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
        try:
            import grpc
            from generated import matching_pb2, matching_pb2_grpc

            channel = grpc.insecure_channel(self.settings.matching_grpc_target)
            stub = matching_pb2_grpc.MatchingServiceStub(channel)
            proto_req = matching_pb2.CancelOrderRequest(
                order_id=str(order_id),
                account_id=str(account_id),
                idempotency_key=idempotency_key,
                correlation_id=correlation_id or "",
            )
            metadata = (("x-internal-service-token", self.order_service_token),)
            stub.CancelOrder(proto_req, metadata=metadata, timeout=3.0)
            channel.close()
            return True
        except Exception as e:
            logger.warning("Cancel matching order skipped or failed: %s", e)
            return True
