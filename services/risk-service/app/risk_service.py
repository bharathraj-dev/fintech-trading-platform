import hashlib
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
from typing import Literal, overload
from uuid import UUID, uuid4

import grpc
import httpx
from sqlalchemy import or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from common.crypto import TokenVerifier
from database.models import (
    AuditEvent,
    AuthSession,
    IdempotencyKey,
    Instrument,
    Order,
    Position,
    RiskDecision as RiskDecisionRecord,
    RiskPolicy as RiskPolicyRecord,
    User,
)
from generated import matching_pb2, risk_pb2, risk_pb2_grpc

from .evaluator import (
    InstrumentRules,
    OrderRiskInput,
    RiskPolicy,
    RiskResult,
    evaluate_order,
    parse_decimal,
)

logger = logging.getLogger(__name__)

FAILURE_CODES = {
    "RISK_FAILURE_CODE_INSUFFICIENT_MARGIN": risk_pb2.RISK_FAILURE_CODE_INSUFFICIENT_MARGIN,
    "RISK_FAILURE_CODE_LEVERAGE_LIMIT": risk_pb2.RISK_FAILURE_CODE_LEVERAGE_LIMIT,
    "RISK_FAILURE_CODE_DRAWDOWN_LIMIT": risk_pb2.RISK_FAILURE_CODE_DRAWDOWN_LIMIT,
    "RISK_FAILURE_CODE_INSTRUMENT_RESTRICTED": risk_pb2.RISK_FAILURE_CODE_INSTRUMENT_RESTRICTED,
    "RISK_FAILURE_CODE_ACCOUNT_SUSPENDED": risk_pb2.RISK_FAILURE_CODE_ACCOUNT_SUSPENDED,
    "RISK_FAILURE_CODE_STALE_MARKET_DATA": risk_pb2.RISK_FAILURE_CODE_STALE_MARKET_DATA,
    "RISK_FAILURE_CODE_DUPLICATE_REQUEST": risk_pb2.RISK_FAILURE_CODE_DUPLICATE_REQUEST,
    "RISK_FAILURE_CODE_INVALID_ORDER": risk_pb2.RISK_FAILURE_CODE_INVALID_ORDER,
    "RISK_FAILURE_CODE_INVALID_PRICE": risk_pb2.RISK_FAILURE_CODE_INVALID_PRICE,
    "RISK_FAILURE_CODE_QUANTITY_LIMIT": risk_pb2.RISK_FAILURE_CODE_QUANTITY_LIMIT,
    "RISK_FAILURE_CODE_ORDER_VALUE_LIMIT": risk_pb2.RISK_FAILURE_CODE_ORDER_VALUE_LIMIT,
    "RISK_FAILURE_CODE_POSITION_LIMIT": risk_pb2.RISK_FAILURE_CODE_POSITION_LIMIT,
    "RISK_FAILURE_CODE_POLICY_UNAVAILABLE": risk_pb2.RISK_FAILURE_CODE_POLICY_UNAVAILABLE,
    "RISK_FAILURE_CODE_TRADING_DISABLED": risk_pb2.RISK_FAILURE_CODE_TRADING_DISABLED,
}


class WalletUnavailable(Exception):
    pass


@overload
def _proto_decimal(message, field: str, required: Literal[True] = True) -> Decimal: ...


@overload
def _proto_decimal(message, field: str, required: Literal[False]) -> Decimal | None: ...


def _proto_decimal(message, field: str, required: bool = True) -> Decimal | None:
    if not message.HasField(field):
        if required:
            raise ValueError(f"{field} is required")
        return None
    decimal_value = getattr(message, field)
    return parse_decimal(decimal_value.value, decimal_value.scale)


def _set_decimal(message, value: Decimal) -> None:
    message.value = format(value, ".4f")
    message.scale = 4


def _request_hash(request) -> str:
    order = matching_pb2.OrderRequest()
    order.CopyFrom(request.order)
    order.ClearField("correlation_id")
    return hashlib.sha256(
        request.account_id.encode("utf-8") + order.SerializeToString(deterministic=True)
    ).hexdigest()


def _policy_model(record: RiskPolicyRecord) -> RiskPolicy:
    return RiskPolicy(
        maximum_leverage=record.maximum_leverage,
        maximum_drawdown=record.maximum_drawdown,
        maximum_position_value=record.maximum_position_value,
        maximum_order_value=record.maximum_order_value,
        trading_enabled=record.trading_enabled,
        policy_version=record.policy_version,
    )


def _policy_query(session: Session, user_id: UUID, instrument_id: UUID, at: datetime):
    return session.scalar(
        select(RiskPolicyRecord)
        .where(
            RiskPolicyRecord.user_id == user_id,
            RiskPolicyRecord.instrument_id == instrument_id,
            RiskPolicyRecord.effective_at <= at,
            or_(RiskPolicyRecord.expires_at.is_(None), RiskPolicyRecord.expires_at > at),
        )
        .order_by(RiskPolicyRecord.effective_at.desc(), RiskPolicyRecord.created_at.desc())
        .limit(1)
    )


def _response_body(response) -> dict:
    return {
        "request_id": response.request_id,
        "decision": response.decision,
        "failure_code": response.failure_code,
        "failure_message": response.failure_message,
        "required_margin": response.required_margin.value,
        "projected_exposure": response.projected_exposure.value,
        "projected_leverage": response.projected_leverage.value,
        "projected_drawdown": response.projected_drawdown.value,
        "policy_version": response.policy_version,
        "correlation_id": response.correlation_id,
        "decision_id": response.decision_id,
        "evaluated_at_seconds": response.evaluated_at.seconds,
        "evaluated_at_nanos": response.evaluated_at.nanos,
    }


def _cached_response(body: dict):
    response = risk_pb2.RiskCheckResponse(
        request_id=body["request_id"],
        decision=body["decision"],
        failure_code=body["failure_code"],
        failure_message=body["failure_message"],
        policy_version=body["policy_version"],
        correlation_id=body["correlation_id"],
        decision_id=body.get("decision_id", ""),
    )
    for field in ("required_margin", "projected_exposure", "projected_leverage", "projected_drawdown"):
        decimal_value = getattr(response, field)
        decimal_value.value = body[field]
        decimal_value.scale = 4
    response.evaluated_at.seconds = body["evaluated_at_seconds"]
    response.evaluated_at.nanos = body["evaluated_at_nanos"]
    return response


class RiskServiceServicer(risk_pb2_grpc.RiskServiceServicer):
    def __init__(
        self,
        session_factory: sessionmaker,
        token_manager: TokenVerifier,
        wallet_service_url: str,
        market_data_max_age_seconds: int,
    ) -> None:
        self.session_factory = session_factory
        self.token_manager = token_manager
        self.wallet_service_url = wallet_service_url.rstrip("/")
        self.market_data_max_age = timedelta(seconds=market_data_max_age_seconds)
        self.http_client = httpx.Client(timeout=httpx.Timeout(2.0, connect=1.0), follow_redirects=False)

    def close(self) -> None:
        self.http_client.close()

    def _authenticate(self, context) -> tuple[UUID, str] | None:
        metadata = dict(context.invocation_metadata())
        authorization = metadata.get("authorization", "")
        if not authorization.startswith("Bearer "):
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "Bearer authentication required")
        token = authorization[7:]
        try:
            claims = self.token_manager.decode(token)
            user_id = UUID(str(claims["sub"]))
            session_id = UUID(str(claims["jti"]))
        except Exception:
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "Invalid authentication token")
            return None

        now = datetime.now(timezone.utc)
        try:
            with self.session_factory() as session:
                auth_session = session.get(AuthSession, session_id)
                user = session.get(User, user_id)
                if (
                    auth_session is None
                    or auth_session.user_id != user_id
                    or auth_session.revoked_at is not None
                    or auth_session.expires_at <= now
                    or user is None
                    or user.status != "active"
                ):
                    context.abort(grpc.StatusCode.UNAUTHENTICATED, "Authentication is no longer valid")
                    return None
        except SQLAlchemyError:
            logger.exception("Risk authentication database query failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Authentication service is unavailable")
            return None
        return user_id, token

    def _wallet_available(self, token: str, asset: str) -> Decimal:
        try:
            response = self.http_client.get(
                f"{self.wallet_service_url}/api/wallet/balances",
                params={"assets": asset},
                headers={"Authorization": f"Bearer {token}"},
            )
            if response.status_code != 200:
                raise WalletUnavailable("Wallet balance service returned an unsuccessful response")
            balances = response.json().get("balances", [])
            balance = next((item for item in balances if item.get("asset") == asset), None)
            if balance is None:
                return Decimal("0.0000")
            amount = Decimal(str(balance["available"]))
            if not amount.is_finite() or amount < 0:
                raise WalletUnavailable("Wallet balance is outside the supported financial precision")
            return amount.quantize(Decimal("0.0001"), rounding=ROUND_DOWN)
        except (httpx.HTTPError, ArithmeticError, ValueError, KeyError, TypeError) as error:
            raise WalletUnavailable("Wallet balance service is unavailable") from error

    def _make_response(
        self,
        request,
        result: RiskResult,
        policy_version: str,
        evaluated_at: datetime,
    ):
        response = risk_pb2.RiskCheckResponse(
            request_id=request.request_id,
            decision=(
                risk_pb2.RISK_DECISION_APPROVED
                if result.decision == "approved"
                else risk_pb2.RISK_DECISION_REJECTED
            ),
            failure_code=FAILURE_CODES.get(
                result.failure_code or "",
                risk_pb2.RISK_FAILURE_CODE_UNSPECIFIED,
            ),
            failure_message=result.failure_message,
            policy_version=policy_version,
            correlation_id=request.correlation_id,
        )
        _set_decimal(response.required_margin, result.required_margin)
        _set_decimal(response.projected_exposure, result.projected_exposure)
        _set_decimal(response.projected_leverage, result.projected_leverage)
        _set_decimal(response.projected_drawdown, result.projected_drawdown)
        response.evaluated_at.FromDatetime(evaluated_at)
        return response

    def _record_decision(
        self,
        session: Session,
        user_id: UUID,
        request,
        response,
        policy_version: str,
        idempotency_key: str,
        request_hash: str,
    ) -> None:
        approved = response.decision == risk_pb2.RISK_DECISION_APPROVED
        failure_name = risk_pb2.RiskFailureCode.Name(response.failure_code)
        failure_code = (
            None
            if response.failure_code == risk_pb2.RISK_FAILURE_CODE_UNSPECIFIED
            else failure_name
        )
        decision_id = uuid4()
        # The decision id travels back to the caller so order-service can attach the
        # order to this exact approval with LinkOrderDecision.
        response.decision_id = str(decision_id)
        session.add(
            RiskDecisionRecord(
                id=decision_id,
                user_id=user_id,
                order_id=None,
                decision="approved" if approved else "rejected",
                reason_code=failure_code,
                policy_version=policy_version,
            )
        )
        session.add(
            AuditEvent(
                id=uuid4(),
                event_type="risk.order_check",
                actor_user_id=user_id,
                resource_type="order",
                resource_id=request.order.order_id,
                correlation_id=request.correlation_id or None,
                result="success" if approved else "denied",
                metadata_json={
                    "request_id": request.request_id,
                    "failure_code": failure_code,
                    "policy_version": policy_version,
                },
            )
        )
        session.add(
            IdempotencyKey(
                id=uuid4(),
                user_id=user_id,
                scope="risk.check_order",
                key=idempotency_key,
                request_hash=request_hash,
                response_status=200,
                response_body=_response_body(response),
            )
        )

    def CheckOrder(self, request, context: grpc.ServicerContext):
        authenticated = self._authenticate(context)
        if authenticated is None:
            return risk_pb2.RiskCheckResponse()
        user_id, token = authenticated
        now = datetime.now(timezone.utc)

        if not request.request_id or len(request.request_id) > 128 or not request.HasField("order"):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "request_id and order are required")
        try:
            account_id = UUID(request.account_id)
            order_account_id = UUID(request.order.account_id)
            order_id = UUID(request.order.order_id)
            instrument_id = UUID(request.order.instrument_id)
        except (ValueError, AttributeError):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Account, order, and instrument identifiers must be UUIDs")
            return risk_pb2.RiskCheckResponse()
        if account_id != user_id or order_account_id != user_id:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "Order account does not match the authenticated user")
        if not request.order.client_order_id or len(request.order.client_order_id) > 128:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "client_order_id is required and must be at most 128 characters")

        idempotency_key = request.idempotency_key or request.order.idempotency_key
        if (
            not idempotency_key
            or len(idempotency_key) > 255
            or (request.order.idempotency_key and request.idempotency_key and request.order.idempotency_key != request.idempotency_key)
        ):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "A matching idempotency key is required")
        request_hash = _request_hash(request)

        try:
            quantity = _proto_decimal(request.order, "quantity")
            mark_price = _proto_decimal(request, "mark_price")
            available_margin = _proto_decimal(request, "available_margin")
            account_equity = _proto_decimal(request, "account_equity")
            current_exposure = _proto_decimal(request, "current_exposure")
            current_drawdown = _proto_decimal(request, "current_drawdown")
            limit_price = _proto_decimal(request.order, "limit_price", required=False)
            stop_price = _proto_decimal(request.order, "stop_price", required=False)
        except ValueError as error:
            response = self._make_response(
                request,
                RiskResult("rejected", "RISK_FAILURE_CODE_INVALID_ORDER", str(error), Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0")),
                "unavailable",
                now,
            )
            return response

        if not request.HasField("market_data_at"):
            result = RiskResult(
                "rejected",
                "RISK_FAILURE_CODE_STALE_MARKET_DATA",
                "Market-data timestamp is required",
                Decimal("0"),
                Decimal("0"),
                Decimal("0"),
                Decimal("0"),
            )
            return self._make_response(request, result, "unavailable", now)

        market_data_at = request.market_data_at.ToDatetime(tzinfo=timezone.utc)
        try:
            with self.session_factory() as session, session.begin():
                session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                    {"lock_key": f"{user_id}:risk.check_order:{idempotency_key}"},
                )
                existing = session.scalar(
                    select(IdempotencyKey).where(
                        IdempotencyKey.user_id == user_id,
                        IdempotencyKey.scope == "risk.check_order",
                        IdempotencyKey.key == idempotency_key,
                    )
                )
                if existing:
                    if existing.request_hash != request_hash:
                        result = RiskResult(
                            "rejected",
                            "RISK_FAILURE_CODE_DUPLICATE_REQUEST",
                            "Idempotency key was already used for a different risk request",
                            Decimal("0"),
                            Decimal("0"),
                            Decimal("0"),
                            Decimal("0"),
                        )
                        return self._make_response(request, result, "unavailable", now)
                    return _cached_response(existing.response_body)

                user = session.get(User, user_id)
                instrument = session.get(Instrument, instrument_id)
                if user is None or user.status != "active":
                    context.abort(grpc.StatusCode.PERMISSION_DENIED, "Account is not active")
                duplicate = session.scalar(
                    select(Order.id)
                    .where(
                        Order.user_id == user_id,
                        or_(Order.id == order_id, Order.client_order_id == request.order.client_order_id),
                    )
                    .limit(1)
                )
                if duplicate:
                    result = RiskResult(
                        "rejected",
                        "RISK_FAILURE_CODE_DUPLICATE_REQUEST",
                        "An order with this identifier already exists",
                        Decimal("0"),
                        Decimal("0"),
                        Decimal("0"),
                        Decimal("0"),
                    )
                    response = self._make_response(request, result, "unavailable", now)
                    self._record_decision(session, user_id, request, response, "unavailable", idempotency_key, request_hash)
                    return response
                if instrument is None:
                    result = RiskResult(
                        "rejected",
                        "RISK_FAILURE_CODE_INSTRUMENT_RESTRICTED",
                        "Instrument does not exist",
                        Decimal("0"),
                        Decimal("0"),
                        Decimal("0"),
                        Decimal("0"),
                    )
                    response = self._make_response(request, result, "unavailable", now)
                    self._record_decision(session, user_id, request, response, "unavailable", idempotency_key, request_hash)
                    return response

                policy_record = _policy_query(session, user_id, instrument_id, now)
                policy = _policy_model(policy_record) if policy_record else None
                if policy and request.HasField("maximum_leverage"):
                    requested_leverage = _proto_decimal(request, "maximum_leverage")
                    if requested_leverage <= 0:
                        raise ValueError("maximum_leverage must be positive")
                    policy = RiskPolicy(
                        min(policy.maximum_leverage, requested_leverage),
                        policy.maximum_drawdown,
                        policy.maximum_position_value,
                        policy.maximum_order_value,
                        policy.trading_enabled,
                        policy.policy_version,
                    )
                if policy and request.HasField("maximum_drawdown"):
                    requested_drawdown = _proto_decimal(request, "maximum_drawdown")
                    if requested_drawdown < 0:
                        raise ValueError("maximum_drawdown cannot be negative")
                    policy = RiskPolicy(
                        policy.maximum_leverage,
                        min(policy.maximum_drawdown, requested_drawdown),
                        policy.maximum_position_value,
                        policy.maximum_order_value,
                        policy.trading_enabled,
                        policy.policy_version,
                    )

                position = session.get(Position, (user_id, instrument_id))
                current_position_quantity = position.quantity if position else Decimal("0.0000")
                try:
                    wallet_available = self._wallet_available(token, instrument.quote_asset)
                except WalletUnavailable:
                    logger.exception("Wallet balance query failed during order risk check")
                    context.abort(grpc.StatusCode.UNAVAILABLE, "Wallet service is unavailable; order risk check cannot proceed")
                    return risk_pb2.RiskCheckResponse()

                try:
                    side = matching_pb2.OrderSide.Name(request.order.side).removeprefix("ORDER_SIDE_").lower()
                except ValueError:
                    side = "unspecified"
                try:
                    order_type = matching_pb2.OrderType.Name(request.order.type).removeprefix("ORDER_TYPE_").lower()
                except ValueError:
                    order_type = "unspecified"
                try:
                    time_in_force = matching_pb2.TimeInForce.Name(request.order.time_in_force).removeprefix("TIME_IN_FORCE_").lower()
                except ValueError:
                    time_in_force = "unspecified"
                order_input = OrderRiskInput(
                    account_status=user.status,
                    side=side,
                    order_type=order_type,
                    time_in_force=time_in_force,
                    quantity=quantity,
                    limit_price=limit_price,
                    stop_price=stop_price,
                    mark_price=mark_price,
                    available_margin=min(available_margin, wallet_available),
                    account_equity=account_equity,
                    current_exposure=current_exposure,
                    current_position_quantity=current_position_quantity,
                    current_drawdown=current_drawdown,
                    market_data_at=market_data_at,
                )
                rules = InstrumentRules(
                    status=instrument.status,
                    minimum_order_quantity=instrument.minimum_order_quantity,
                    maximum_order_quantity=instrument.maximum_order_quantity,
                    quantity_increment=instrument.quantity_increment,
                    price_increment=instrument.price_increment,
                    allow_short=bool(getattr(instrument, "allow_short", False)),
                )
                result = evaluate_order(order_input, rules, policy, now, self.market_data_max_age)
                policy_version = policy.policy_version if policy else "unavailable"
                response = self._make_response(request, result, policy_version, now)
                self._record_decision(session, user_id, request, response, policy_version, idempotency_key, request_hash)
                return response
        except (SQLAlchemyError, ValueError, ArithmeticError):
            logger.exception("Risk order check failed")
            context.abort(grpc.StatusCode.INTERNAL, "Risk order check could not be completed")
            return risk_pb2.RiskCheckResponse()

    def GetRiskPolicy(self, request, context):
        authenticated = self._authenticate(context)
        if authenticated is None:
            return risk_pb2.RiskPolicyResponse()
        user_id, _ = authenticated
        try:
            requested_user_id = UUID(request.account_id)
            instrument_id = UUID(request.instrument_id)
        except ValueError:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Account and instrument identifiers must be UUIDs")
            return risk_pb2.RiskPolicyResponse()
        if requested_user_id != user_id:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "Risk policy is only available to its account owner")

        now = datetime.now(timezone.utc)
        try:
            with self.session_factory() as session:
                record = _policy_query(session, user_id, instrument_id, now)
                if record is None:
                    context.abort(grpc.StatusCode.NOT_FOUND, "No effective risk policy exists for this account and instrument")
                    return risk_pb2.RiskPolicyResponse()
                response = risk_pb2.RiskPolicyResponse(
                    account_id=str(user_id),
                    trading_enabled=record.trading_enabled,
                    policy_version=record.policy_version,
                )
                for field in (
                    "maximum_leverage",
                    "maximum_drawdown",
                    "maximum_position_value",
                    "maximum_order_value",
                ):
                    _set_decimal(getattr(response, field), getattr(record, field))
                response.effective_at.FromDatetime(record.effective_at)
                return response
        except SQLAlchemyError:
            logger.exception("Risk policy query failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Risk policy service is unavailable")
            return risk_pb2.RiskPolicyResponse()

    def LinkOrderDecision(self, request, context):
        """Attach an approved risk decision to the order it authorised.

        CheckOrder records its decision before the order row exists, so the link is
        a second, explicit step once order-service has committed the order. Without
        it the risk_decisions row can never be traced back to the order it approved.
        """
        authenticated = self._authenticate(context)
        if authenticated is None:
            return risk_pb2.LinkOrderDecisionResponse()
        user_id, _ = authenticated

        if len(request.idempotency_key) > 255:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "idempotency_key is too long")
        try:
            decision_id = UUID(request.decision_id)
            account_id = UUID(request.account_id)
            order_id = UUID(request.order_id)
        except (ValueError, AttributeError):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Decision, account, and order identifiers must be UUIDs")
            return risk_pb2.LinkOrderDecisionResponse()
        if account_id != user_id:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "Decision does not belong to the authenticated account")

        now = datetime.now(timezone.utc)

        def failure(code: str, message: str) -> "risk_pb2.LinkOrderDecisionResponse":
            return risk_pb2.LinkOrderDecisionResponse(
                linked=False,
                failure_code=code,
                failure_message=message,
                correlation_id=request.correlation_id,
            )

        try:
            with self.session_factory() as session, session.begin():
                decision = session.get(RiskDecisionRecord, decision_id, with_for_update=True)
                if decision is None or decision.user_id != user_id:
                    return failure("RISK_DECISION_NOT_FOUND", "Risk decision was not found for this account")
                if decision.decision != "approved":
                    return failure("RISK_DECISION_NOT_APPROVED", "Only an approved decision can be linked to an order")
                order = session.get(Order, order_id)
                if order is None or order.user_id != user_id:
                    return failure("ORDER_NOT_FOUND", "Order was not found for this account")
                if decision.order_id is not None and decision.order_id != order_id:
                    return failure("RISK_DECISION_ALREADY_LINKED", "Risk decision is already linked to another order")
                decision.order_id = order_id
                order.risk_decision_id = decision_id
        except SQLAlchemyError:
            logger.exception("Risk decision link failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Risk decision link is unavailable")
            return risk_pb2.LinkOrderDecisionResponse()

        return risk_pb2.LinkOrderDecisionResponse(
            linked=True,
            correlation_id=request.correlation_id,
            linked_at=now,
        )