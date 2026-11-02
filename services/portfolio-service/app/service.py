import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN
from hmac import compare_digest
from uuid import UUID

import grpc
import httpx
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from common.crypto import TokenVerifier
from database.models import (
    AuthSession,
    Instrument,
    PortfolioAppliedExecution,
    PortfolioRiskState,
    Position,
    User,
)
from generated import matching_pb2, portfolio_pb2, portfolio_pb2_grpc

from .portfolio_math import PortfolioMathError, PositionValues, apply_fill

logger = logging.getLogger(__name__)
ZERO = Decimal("0")
SCALE = Decimal("0.00000001")


def _decimal_value(value, name: str, positive: bool = False) -> Decimal:
    try:
        parsed = Decimal(value.value)
    except Exception as error:
        raise ValueError(f"{name} is not a valid decimal") from error
    if not parsed.is_finite() or value.scale > 8 or parsed.as_tuple().exponent < -value.scale:
        raise ValueError(f"{name} exceeds NUMERIC(24,8) precision")
    if positive and parsed <= ZERO:
        raise ValueError(f"{name} must be positive")
    return parsed


def _set_decimal(target, value: Decimal) -> None:
    target.value = format(value, ".8f")
    target.scale = 8


def _response_position(position: Position, instrument: Instrument, mark_price: Decimal, updated_at: datetime):
    market_value = (position.quantity * mark_price).quantize(SCALE, rounding=ROUND_HALF_EVEN)
    unrealized = ((mark_price - position.average_entry_price) * position.quantity).quantize(
        SCALE, rounding=ROUND_HALF_EVEN
    )
    response = portfolio_pb2.Position(
        account_id=str(position.user_id),
        instrument_id=str(instrument.id),
        quote_asset=instrument.quote_asset,
    )
    _set_decimal(response.quantity, position.quantity)
    _set_decimal(response.average_entry_price, position.average_entry_price)
    _set_decimal(response.mark_price, mark_price)
    _set_decimal(response.market_value, market_value)
    _set_decimal(response.unrealized_pnl, unrealized)
    _set_decimal(response.realized_pnl, position.realized_pnl)
    response.updated_at.FromDatetime(updated_at)
    return response


class PortfolioServicer(portfolio_pb2_grpc.PortfolioServiceServicer):
    def __init__(
        self,
        session_factory: sessionmaker,
        token_verifier: TokenVerifier,
        order_service_token: str,
        wallet_service_url: str,
        market_service_url: str,
        market_data_max_age_seconds: int,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.token_verifier = token_verifier
        self.order_service_token = order_service_token
        self.wallet_service_url = wallet_service_url.rstrip("/")
        self.market_service_url = market_service_url.rstrip("/")
        self.market_data_max_age = timedelta(seconds=market_data_max_age_seconds)
        self.http_client = http_client or httpx.Client(
            timeout=httpx.Timeout(2.0, connect=1.0), follow_redirects=False
        )
        self._owns_http_client = http_client is None

    def close(self) -> None:
        if self._owns_http_client:
            self.http_client.close()

    def _authorize(self, context, require_user: bool) -> UUID | None:
        metadata = dict(context.invocation_metadata())
        supplied_service_token = metadata.get("x-internal-service-token", "")
        if not supplied_service_token or not compare_digest(supplied_service_token, self.order_service_token):
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "Order service authentication required")
        authorization = metadata.get("authorization", "")
        if not authorization.startswith("Bearer "):
            if require_user:
                context.abort(grpc.StatusCode.UNAUTHENTICATED, "User bearer token required")
            return None
        try:
            claims = self.token_verifier.decode(authorization[7:])
            user_id = UUID(str(claims["sub"]))
            session_id = UUID(str(claims["jti"]))
        except Exception:
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "Invalid user token")
            return None
        try:
            with self.session_factory() as session:
                auth_session = session.get(AuthSession, session_id)
                user = session.get(User, user_id)
                if (
                    auth_session is None
                    or auth_session.user_id != user_id
                    or auth_session.revoked_at is not None
                    or auth_session.expires_at <= datetime.now(timezone.utc)
                    or user is None
                    or user.status != "active"
                ):
                    context.abort(grpc.StatusCode.UNAUTHENTICATED, "User session is not active")
        except SQLAlchemyError:
            logger.exception("Portfolio authentication lookup failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Portfolio identity lookup is unavailable")
        return user_id

    @staticmethod
    def _check_account(requested: str, authenticated: UUID | None, context) -> UUID:
        try:
            account_id = UUID(requested)
        except ValueError:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "account_id must be a user UUID")
            # context.abort always raises; this keeps the branch explicitly terminal for
            # type checkers without chaining a confusing ValueError to the traceback.
            raise AssertionError from None
        if authenticated is not None and authenticated != account_id:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "account_id does not match authenticated user")
        return account_id

    def _market_snapshot(self, instrument_id: UUID, token: str | None = None) -> tuple[Decimal, datetime]:
        try:
            response = self.http_client.get(
                f"{self.market_service_url}/api/market/snapshot/{instrument_id}",
                headers={"Authorization": f"Bearer {token}"} if token else {},
            )
            if response.status_code != 200:
                raise ValueError("Market snapshot is unavailable")
            body = response.json()
            mark_price = Decimal(str(body["last_price"]))
            market_time = datetime.fromisoformat(body["event_time"].replace("Z", "+00:00"))
            if not mark_price.is_finite() or mark_price <= ZERO or market_time.tzinfo is None:
                raise ValueError("Market snapshot contains invalid data")
            if market_time > datetime.now(timezone.utc) + timedelta(seconds=1):
                raise ValueError("Market snapshot timestamp is in the future")
            if datetime.now(timezone.utc) - market_time > self.market_data_max_age:
                raise ValueError("Market snapshot is stale")
            return mark_price, market_time.astimezone(timezone.utc)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise MatchingErrorProxy("Market data is unavailable or stale") from error

    def _wallet_balances(self, token: str) -> list[dict]:
        try:
            response = self.http_client.get(
                f"{self.wallet_service_url}/api/wallet/balances",
                headers={"Authorization": f"Bearer {token}"},
            )
            if response.status_code != 200:
                raise ValueError("Wallet balances are unavailable")
            return response.json()["balances"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise MatchingErrorProxy("Wallet balances are unavailable") from error

    def _position_rows(self, account_id: UUID) -> list[tuple[Position, Instrument | None]]:
        with self.session_factory() as session:
            positions = session.scalars(
                select(Position).where(Position.user_id == account_id).order_by(Position.instrument_id)
            ).all()
            instrument_ids = [position.instrument_id for position in positions]
            instruments = {
                instrument.id: instrument
                for instrument in session.scalars(select(Instrument).where(Instrument.id.in_(instrument_ids))).all()
            } if instrument_ids else {}
            return [(position, instruments.get(position.instrument_id)) for position in positions]

    def _record_deposited_positions(self, account_id: UUID, token: str, position_rows) -> bool:
        """Record base assets that reached the wallet without ever touching the book.

        Funding credits a wallet balance but no position row, so a holder would see an
        empty portfolio until their first settled trade. The wallet is authoritative for
        what is held, so a missing row is opened at the current mark price - a neutral
        basis, because funding never records what the asset cost. Returns True when a row
        was written and the caller should re-read.
        """
        try:
            balances = self._wallet_balances(token)
        except MatchingErrorProxy:
            logger.warning("Deposit position sync skipped: wallet balances are unavailable", extra={"account_id": str(account_id)})
            return False
        held = {}
        for balance in balances:
            total = Decimal(balance["total"])
            if total > ZERO:
                held[balance["asset"]] = total
        if not held:
            return False
        recorded = {position.instrument_id for position, _ in position_rows}
        with self.session_factory() as session:
            candidates = [
                instrument
                for instrument in session.scalars(
                    select(Instrument).where(
                        Instrument.base_asset.in_(sorted(held)),
                        Instrument.status == "active",
                    )
                ).all()
                if instrument.id not in recorded
            ]
        by_base_asset: dict[str, list[Instrument]] = {}
        for instrument in candidates:
            by_base_asset.setdefault(instrument.base_asset, []).append(instrument)
        opening = []
        for base_asset, instruments in by_base_asset.items():
            if len(instruments) > 1:
                logger.warning(
                    "Deposit position sync skipped: several active instruments share base asset %s",
                    base_asset,
                    extra={"account_id": str(account_id)},
                )
                continue
            instrument = instruments[0]
            try:
                mark_price, _ = self._market_snapshot(instrument.id, token)
            except MatchingErrorProxy:
                logger.warning(
                    "Deposit position sync skipped: no mark price for instrument %s",
                    instrument.id,
                    extra={"account_id": str(account_id)},
                )
                continue
            opening.append((instrument, held[base_asset], mark_price))
        if not opening:
            return False
        created = False
        with self.session_factory() as session, session.begin():
            for instrument, quantity, mark_price in opening:
                session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                    {"lock_key": f"portfolio.position:{account_id}:{instrument.id}"},
                )
                if session.get(Position, (account_id, instrument.id)) is not None:
                    continue
                session.add(
                    Position(
                        user_id=account_id,
                        instrument_id=instrument.id,
                        quantity=quantity,
                        average_entry_price=mark_price,
                        realized_pnl=ZERO,
                    )
                )
                created = True
                logger.info(
                    "Recorded deposited position for account %s instrument %s quantity %s",
                    account_id,
                    instrument.id,
                    quantity,
                    extra={"account_id": str(account_id)},
                )
        return created

    def _portfolio(self, account_id: UUID, token: str):
        position_rows = self._position_rows(account_id)
        if self._record_deposited_positions(account_id, token, position_rows):
            position_rows = self._position_rows(account_id)

        response = portfolio_pb2.GetPortfolioResponse(account_id=str(account_id))
        response_time = datetime.now(timezone.utc)
        quote_assets = set()
        for position, instrument in position_rows:
            if instrument is None or instrument.status not in {"active", "halted", "suspended"}:
                raise MatchingErrorProxy("Position instrument is unavailable")
            mark_price, market_time = self._market_snapshot(instrument.id, token)
            quote_assets.add(instrument.quote_asset)
            response.positions.add().CopyFrom(_response_position(position, instrument, mark_price, market_time))
            market_value = (position.quantity * mark_price).quantize(SCALE, rounding=ROUND_HALF_EVEN)
            unrealized = ((mark_price - position.average_entry_price) * position.quantity).quantize(
                SCALE, rounding=ROUND_HALF_EVEN
            )
            response.total_market_value.value = format(
                Decimal(response.total_market_value.value or "0") + market_value, ".8f"
            )
            response.total_unrealized_pnl.value = format(
                Decimal(response.total_unrealized_pnl.value or "0") + unrealized, ".8f"
            )
            response.total_realized_pnl.value = format(
                Decimal(response.total_realized_pnl.value or "0") + position.realized_pnl, ".8f"
            )
            response.total_market_value.scale = 8
            response.total_unrealized_pnl.scale = 8
            response.total_realized_pnl.scale = 8
            response_time = min(response_time, market_time)
        if len(quote_assets) > 1:
            raise MatchingErrorProxy("Mixed quote assets cannot be aggregated without FX market contracts")
        response.as_of.FromDatetime(response_time)
        return response, position_rows

    def CheckInventory(self, request, context: grpc.ServicerContext):
        user_id = self._authorize(context, require_user=True)
        account_id = self._check_account(request.account_id, user_id, context)
        try:
            instrument_id = UUID(request.instrument_id)
            quantity = _decimal_value(request.quantity, "quantity", positive=True)
            side = matching_pb2.OrderSide.Name(request.side)
        except (ValueError, TypeError) as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))
        side = side.removeprefix("ORDER_SIDE_").lower()
        if side not in {"buy", "sell"}:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "side must be BUY or SELL")
        try:
            with self.session_factory() as session:
                position = session.get(Position, (account_id, instrument_id))
                available = position.quantity if position else ZERO
                projected = available + quantity if side == "buy" else available - quantity
                instrument = session.get(Instrument, instrument_id)
                if instrument is None or instrument.status != "active":
                    context.abort(grpc.StatusCode.FAILED_PRECONDITION, "Instrument is not active")
                response = portfolio_pb2.InventoryCheckResponse(
                    request_id=request.request_id,
                    approved=(side == "buy" or quantity <= available),
                    failure_code="" if side == "buy" or quantity <= available else "INSUFFICIENT_INVENTORY",
                    failure_message="" if side == "buy" or quantity <= available else "Sell quantity exceeds available long inventory",
                    correlation_id=request.correlation_id,
                )
                _set_decimal(response.available_quantity, available)
                _set_decimal(response.projected_quantity, projected)
                response.checked_at.FromDatetime(datetime.now(timezone.utc))
                return response
        except SQLAlchemyError:
            logger.exception("Portfolio inventory lookup failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Portfolio inventory is unavailable")

    def GetPortfolio(self, request, context):
        user_id = self._authorize(context, require_user=True)
        account_id = self._check_account(request.account_id, user_id, context)
        try:
            response, _ = self._portfolio(account_id, dict(context.invocation_metadata()).get("authorization", "")[7:])
            response.correlation_id = request.correlation_id
            return response
        except MatchingErrorProxy as error:
            context.abort(grpc.StatusCode.UNAVAILABLE, str(error))
        except SQLAlchemyError:
            logger.exception("Portfolio query failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Portfolio data is unavailable")

    def ApplyExecution(self, request, context: grpc.ServicerContext):
        self._authorize(context, require_user=False)
        try:
            execution_id = UUID(request.execution_id)
            account_id = UUID(request.account_id)
            instrument_id = UUID(request.instrument_id)
            quantity = _decimal_value(request.quantity, "quantity", positive=True)
            price = _decimal_value(request.price, "price", positive=True)
            side = matching_pb2.OrderSide.Name(request.side).removeprefix("ORDER_SIDE_").lower()
            if side not in {"buy", "sell"}:
                raise ValueError("side must be BUY or SELL")
            inventory_after = (
                _decimal_value(request.inventory_after, "inventory_after")
                if request.HasField("inventory_after")
                else None
            )
        except (ValueError, TypeError) as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))

        digest = hashlib.sha256(
            json.dumps(
                {
                    "account_id": str(account_id),
                    "instrument_id": str(instrument_id),
                    "side": side,
                    "quantity": str(quantity),
                    "price": str(price),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        try:
            with self.session_factory() as session, session.begin():
                session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                    {"lock_key": f"portfolio.execution:{execution_id}"},
                )
                existing = session.get(PortfolioAppliedExecution, execution_id)
                if existing is not None:
                    existing_hash = hashlib.sha256(
                        json.dumps(
                            {
                                "account_id": str(existing.account_id),
                                "instrument_id": str(existing.instrument_id),
                                "side": existing.side,
                                "quantity": str(existing.quantity),
                                "price": str(existing.price),
                            },
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode()
                    ).hexdigest()
                    if existing_hash != digest:
                        context.abort(grpc.StatusCode.ALREADY_EXISTS, "Execution ID was reused with different fill data")
                    position = session.get(Position, (existing.account_id, existing.instrument_id))
                    instrument = session.get(Instrument, existing.instrument_id)
                    result_position = self._position_proto(position, instrument, position.average_entry_price)
                    response = portfolio_pb2.ApplyExecutionResponse(
                        applied=False,
                        position=result_position,
                        correlation_id=request.correlation_id,
                    )
                    response.applied_at.FromDatetime(existing.applied_at)
                    return response

                instrument = session.get(Instrument, instrument_id)
                if instrument is None or instrument.quote_asset != request.quote_asset:
                    context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Execution instrument or quote asset is invalid")
                if instrument.status not in {"active", "halted"}:
                    context.abort(grpc.StatusCode.FAILED_PRECONDITION, "Execution instrument is not available")
                session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                    {"lock_key": f"portfolio.position:{account_id}:{instrument_id}"},
                )
                position = session.get(Position, (account_id, instrument_id))
                current = PositionValues(position.quantity, position.average_entry_price, position.realized_pnl) if position else None
                try:
                    updated = apply_fill(current, side, quantity, price, inventory_after)
                except PortfolioMathError as error:
                    context.abort(grpc.StatusCode.FAILED_PRECONDITION, str(error))
                if position is None:
                    position = Position(
                        user_id=account_id,
                        instrument_id=instrument_id,
                        quantity=updated.quantity,
                        average_entry_price=updated.average_entry_price,
                        realized_pnl=updated.realized_pnl,
                    )
                    session.add(position)
                else:
                    position.quantity = updated.quantity
                    position.average_entry_price = updated.average_entry_price
                    position.realized_pnl = updated.realized_pnl
                    position.updated_at = datetime.now(timezone.utc)
                applied = PortfolioAppliedExecution(
                    execution_id=execution_id,
                    account_id=account_id,
                    instrument_id=instrument_id,
                    side=side,
                    quantity=quantity,
                    price=price,
                )
                session.add(applied)
                session.flush()
                response = portfolio_pb2.ApplyExecutionResponse(
                    applied=True,
                    position=self._position_proto(position, instrument, price),
                    correlation_id=request.correlation_id,
                )
                response.applied_at.FromDatetime(applied.applied_at)
                return response
        except SQLAlchemyError:
            logger.exception("Portfolio execution apply failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Portfolio execution application is unavailable")

    def GetRiskSnapshot(self, request, context):
        user_id = self._authorize(context, require_user=True)
        account_id = self._check_account(request.account_id, user_id, context)
        token = dict(context.invocation_metadata()).get("authorization", "")[7:]
        try:
            portfolio, position_rows = self._portfolio(account_id, token)
            balances = self._wallet_balances(token)
            quote_assets = {instrument.quote_asset for _, instrument in position_rows if instrument is not None}
            quote_asset = next(iter(quote_assets), "USD")
            if quote_asset != "USD" or any(asset != "USD" for asset in quote_assets):
                context.abort(grpc.StatusCode.FAILED_PRECONDITION, "Portfolio risk snapshot currently requires USD-quoted simulated instruments")
            available_cash = ZERO
            total_cash = ZERO
            for balance in balances:
                if balance["asset"] == quote_asset:
                    available_cash += Decimal(balance["available"])
                    total_cash += Decimal(balance["total"])
            market_value = Decimal(portfolio.total_market_value.value or "0")
            equity = (total_cash + market_value).quantize(SCALE, rounding=ROUND_HALF_EVEN)
            if not equity.is_finite() or equity <= ZERO:
                context.abort(grpc.StatusCode.FAILED_PRECONDITION, "Portfolio equity is unavailable or non-positive")
            with self.session_factory() as session, session.begin():
                session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                    {"lock_key": f"portfolio.risk-state:{account_id}"},
                )
                state = session.get(PortfolioRiskState, account_id)
                if state is None:
                    state = PortfolioRiskState(account_id=account_id, high_water_equity=equity)
                    session.add(state)
                else:
                    state.high_water_equity = max(state.high_water_equity, equity)
                    state.updated_at = datetime.now(timezone.utc)
                drawdown = max(ZERO, (state.high_water_equity - equity) / state.high_water_equity)
                response = portfolio_pb2.GetRiskSnapshotResponse(
                    account_id=str(account_id),
                    correlation_id=request.correlation_id,
                )
                _set_decimal(response.equity, equity)
                _set_decimal(response.high_water_equity, state.high_water_equity)
                _set_decimal(response.gross_exposure, Decimal(portfolio.total_market_value.value or "0"))
                _set_decimal(response.current_drawdown, drawdown.quantize(SCALE, rounding=ROUND_HALF_EVEN))
                market_times = [item.updated_at.ToDatetime(tzinfo=timezone.utc) for item in portfolio.positions]
                market_at = min(market_times) if market_times else datetime.now(timezone.utc)
                response.as_of.FromDatetime(market_at)
                return response
        except MatchingErrorProxy as error:
            context.abort(grpc.StatusCode.UNAVAILABLE, str(error))
        except (SQLAlchemyError, httpx.HTTPError, ValueError, KeyError, TypeError):
            logger.exception("Portfolio risk snapshot failed")
            context.abort(grpc.StatusCode.UNAVAILABLE, "Authoritative portfolio risk data is unavailable")

    @staticmethod
    def _position_proto(position: Position, instrument: Instrument, mark_price: Decimal):
        result = portfolio_pb2.Position(
            account_id=str(position.user_id),
            instrument_id=str(position.instrument_id),
            quote_asset=instrument.quote_asset,
        )
        _set_decimal(result.quantity, position.quantity)
        _set_decimal(result.average_entry_price, position.average_entry_price)
        _set_decimal(result.mark_price, mark_price)
        _set_decimal(result.market_value, (position.quantity * mark_price).quantize(SCALE, rounding=ROUND_HALF_EVEN))
        _set_decimal(result.unrealized_pnl, ((mark_price - position.average_entry_price) * position.quantity).quantize(SCALE, rounding=ROUND_HALF_EVEN))
        _set_decimal(result.realized_pnl, position.realized_pnl)
        result.updated_at.FromDatetime(position.updated_at)
        return result


class MatchingErrorProxy(Exception):
    pass