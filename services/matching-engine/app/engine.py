import hashlib
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import grpc
from google.protobuf.json_format import MessageToDict
from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from database.models import (
    Execution,
    MatchingCancelRequest,
    MatchingExecutionEvent,
    MatchingOrder,
    MatchingSequence,
)
from generated import market_pb2, matching_pb2

ZERO = Decimal("0")
SCALE = Decimal("0.00000001")
MAX_UINT64 = 18446744073709551615
ACTIVE_STATES = ("accepted", "partially_filled")
TERMINAL_STATES = ("filled", "cancelled", "rejected", "expired")
SELF_TRADE_PREVENTED = "SELF_TRADE_PREVENTED"
SELF_TRADE_MESSAGE = "Order would have matched your own resting order; cancel that order first"


class MatchingError(Exception):
    def __init__(self, code: grpc.StatusCode, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def _read_decimal(message, field: str, required: bool = True) -> Decimal | None:
    if not message.HasField(field):
        if required:
            raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, f"{field} is required")
        return None
    value = getattr(message, field)
    try:
        result = Decimal(value.value)
    except InvalidOperation as error:
        raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, f"{field} is not a decimal") from error
    if not result.is_finite() or value.scale > 8 or result.as_tuple().exponent < -value.scale:
        raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, f"{field} exceeds supported decimal precision")
    return result


def _set_decimal(target, value: Decimal) -> None:
    target.value = format(value, ".8f")
    target.scale = 8


def _request_hash(request) -> str:
    normalized = matching_pb2.OrderRequest()
    normalized.CopyFrom(request)
    normalized.ClearField("correlation_id")
    normalized.ClearField("submitted_at")
    return hashlib.sha256(normalized.SerializeToString(deterministic=True)).hexdigest()


def _enum_name(enum_type, value: int, prefix: str) -> str:
    try:
        return enum_type.Name(value).removeprefix(prefix).lower()
    except ValueError as error:
        raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, "Order contains an unknown enum value") from error


def should_trigger_stop(side: str, stop_price: Decimal, last_price: Decimal) -> bool:
    return last_price >= stop_price if side == "buy" else last_price <= stop_price


class MatchingEngine:
    def __init__(self, session_factory: sessionmaker, market_stub, clock=None) -> None:
        self.session_factory = session_factory
        self.market_stub = market_stub
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def submit(self, request):
        order_id, account_id, instrument_id = self._parse_ids(request)
        order = self._normalize_order(request)
        digest = _request_hash(request)
        lock_key = f"matching.submit:{order_id}"
        now = self.clock().astimezone(timezone.utc)

        stop_triggered = False
        if order["type"] == "stop_limit":
            stop_triggered = self._read_stop_trigger(instrument_id, order["side"], order["stop_price"])

        with self.session_factory() as session, session.begin():
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": lock_key},
            )
            existing = session.get(MatchingOrder, order_id)
            if existing is not None:
                if existing.request_hash != digest:
                    raise MatchingError(grpc.StatusCode.ALREADY_EXISTS, "Order ID was submitted with different order details")
                return self._status(session, existing)
            same_client_id = session.scalar(
                select(MatchingOrder).where(
                    MatchingOrder.account_id == account_id,
                    MatchingOrder.client_order_id == request.client_order_id,
                )
            )
            if same_client_id is not None:
                raise MatchingError(grpc.StatusCode.ALREADY_EXISTS, "Client order ID already exists")

            self._expire_due_orders(session, instrument_id, now)
            priority = self._next_priority_sequence(session, instrument_id)
            expiry = self._day_expiry(now) if order["time_in_force"] == "day" else None
            state = "stop_pending" if order["type"] == "stop_limit" and not stop_triggered else "accepted"
            matching_order = MatchingOrder(
                order_id=order_id,
                account_id=account_id,
                client_order_id=request.client_order_id,
                instrument_id=instrument_id,
                side=order["side"],
                order_type=order["type"],
                time_in_force=order["time_in_force"],
                quantity=order["quantity"],
                remaining_quantity=order["quantity"],
                limit_price=order["limit_price"],
                stop_price=order["stop_price"],
                price_protection_price=order["price_protection_price"],
                priority_sequence=priority,
                server_received_at=now,
                expires_at=expiry,
                state=state,
                request_hash=digest,
            )
            session.add(matching_order)
            session.flush()
            if state == "stop_pending":
                self._append_status(session, matching_order, now)
                return self._status(session, matching_order)

            candidates = self._opposite_book(session, matching_order, lock=True)
            # Refuse before any fill is recorded: a partial fill followed by a refusal
            # would leave the caller holding both a trade and a rejection for one order.
            if self._self_trade_blocked(matching_order, candidates):
                matching_order.state = "rejected"
                self._append_status(session, matching_order, now, SELF_TRADE_PREVENTED, SELF_TRADE_MESSAGE)
                return self._status(session, matching_order, SELF_TRADE_PREVENTED, SELF_TRADE_MESSAGE)
            if order["time_in_force"] == "fok" and self._available_quantity(matching_order, candidates) < order["quantity"]:
                matching_order.state = "rejected"
                self._append_status(session, matching_order, now, "FOK_NOT_FILLED", "FOK order could not be filled in full")
                return self._status(
                    session, matching_order, "FOK_NOT_FILLED", "FOK order could not be filled in full"
                )

            self._execute(session, matching_order, candidates, now)
            if matching_order.remaining_quantity > ZERO:
                if order["time_in_force"] in {"ioc", "fok"} or order["type"] == "market":
                    matching_order.state = "cancelled"
                elif matching_order.state != "partially_filled":
                    matching_order.state = "accepted"
            elif matching_order.remaining_quantity == ZERO:
                matching_order.state = "filled"
            self._append_status(session, matching_order, now)
            return self._status(session, matching_order)

    def cancel(self, request):
        try:
            order_id = UUID(request.order_id)
            account_id = UUID(request.account_id)
        except ValueError as error:
            raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, "Order and account IDs must be UUIDs") from error
        if not request.idempotency_key or len(request.idempotency_key) > 255:
            raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, "A valid cancel idempotency key is required")
        digest = hashlib.sha256(f"{order_id}:{account_id}".encode()).hexdigest()
        now = self.clock().astimezone(timezone.utc)
        with self.session_factory() as session, session.begin():
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": f"matching.cancel:{order_id}:{request.idempotency_key}"},
            )
            replay = session.scalar(
                select(MatchingCancelRequest).where(
                    MatchingCancelRequest.order_id == order_id,
                    MatchingCancelRequest.account_id == account_id,
                    MatchingCancelRequest.idempotency_key == request.idempotency_key,
                )
            )
            if replay:
                if replay.request_hash != digest:
                    raise MatchingError(grpc.StatusCode.ALREADY_EXISTS, "Cancel key was reused with different details")
                return self._status_from_dict(replay.response_body)

            order = session.scalar(
                select(MatchingOrder)
                .where(MatchingOrder.order_id == order_id, MatchingOrder.account_id == account_id)
                .with_for_update()
            )
            if order is None:
                raise MatchingError(grpc.StatusCode.NOT_FOUND, "Order not found for account")
            if order.state not in TERMINAL_STATES:
                order.state = "cancelled"
                self._append_status(session, order, now)
            response = self._status(session, order)
            session.add(
                MatchingCancelRequest(
                    id=uuid4(),
                    order_id=order_id,
                    account_id=account_id,
                    idempotency_key=request.idempotency_key,
                    request_hash=digest,
                    response_body=MessageToDict(response, preserving_proto_field_name=True),
                )
            )
            return response

    def get_order(self, request):
        try:
            order_id = UUID(request.order_id)
            account_id = UUID(request.account_id)
        except ValueError as error:
            raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, "Order and account IDs must be UUIDs") from error
        with self.session_factory() as session:
            order = session.scalar(
                select(MatchingOrder).where(
                    MatchingOrder.order_id == order_id,
                    MatchingOrder.account_id == account_id,
                )
            )
            if order is None:
                raise MatchingError(grpc.StatusCode.NOT_FOUND, "Order not found for account")
            return self._status(session, order)

    def stream_events(self, request, context):
        try:
            order_id = UUID(request.order_id)
            account_id = UUID(request.account_id)
        except ValueError:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Order and account IDs must be UUIDs")
            return
        with self.session_factory() as session:
            order = session.scalar(
                select(MatchingOrder).where(
                    MatchingOrder.order_id == order_id,
                    MatchingOrder.account_id == account_id,
                )
            )
            if order is None:
                context.abort(grpc.StatusCode.NOT_FOUND, "Order not found for account")
                return

        event_cursor = int(request.from_event_sequence)
        match_cursor = int(request.from_match_sequence)
        while context.is_active():
            with self.session_factory() as session:
                query = select(MatchingExecutionEvent).where(MatchingExecutionEvent.order_id == order_id)
                if event_cursor:
                    query = query.where(MatchingExecutionEvent.event_sequence > event_cursor)
                elif match_cursor:
                    query = query.where(
                        or_(
                            MatchingExecutionEvent.match_sequence > match_cursor,
                            MatchingExecutionEvent.match_sequence.is_(None),
                        )
                    )
                events = session.scalars(query.order_by(MatchingExecutionEvent.event_sequence).limit(100)).all()
                for stored in events:
                    event = matching_pb2.ExecutionEvent(event_sequence=int(stored.event_sequence))
                    if stored.event_type == "fill":
                        from google.protobuf.json_format import ParseDict

                        ParseDict(stored.payload["fill"], event.fill)
                    else:
                        from google.protobuf.json_format import ParseDict

                        ParseDict(stored.payload["status"], event.status)
                    event_cursor = int(stored.event_sequence)
                    match_cursor = int(stored.match_sequence or match_cursor)
                    yield event
            if not events:
                threading_event_wait(context, 0.2)

    def trigger_market_tick(self, tick) -> None:
        instrument_id = UUID(tick.instrument_id)
        last_price = Decimal(tick.last_price.value)
        now = tick.event_time.ToDatetime(tzinfo=timezone.utc)
        with self.session_factory() as session, session.begin():
            pending = session.scalars(
                select(MatchingOrder)
                .where(
                    MatchingOrder.instrument_id == instrument_id,
                    MatchingOrder.state == "stop_pending",
                )
                .order_by(MatchingOrder.priority_sequence)
                .with_for_update()
            ).all()
            for order in pending:
                if order.stop_price is None or not should_trigger_stop(order.side, order.stop_price, last_price):
                    continue
                order.priority_sequence = self._next_priority_sequence(session, instrument_id)
                order.state = "accepted"
                self._append_status(session, order, now)
                candidates = self._opposite_book(session, order, lock=True)
                if self._self_trade_blocked(order, candidates):
                    # The stop fired, but the only liquidity it could reach belongs to
                    # the same account, so the order is refused rather than washed.
                    order.state = "rejected"
                    self._append_status(session, order, now, SELF_TRADE_PREVENTED, SELF_TRADE_MESSAGE)
                    continue
                self._execute(session, order, candidates, now)
                if order.remaining_quantity == ZERO:
                    order.state = "filled"
                elif order.time_in_force in {"ioc", "fok"}:
                    order.state = "cancelled"
                else:
                    order.state = "partially_filled" if order.remaining_quantity < order.quantity else "accepted"
                self._append_status(session, order, now)

    def expire_due_orders(self) -> int:
        now = self.clock().astimezone(timezone.utc)
        count = 0
        with self.session_factory() as session, session.begin():
            due = session.scalars(
                select(MatchingOrder)
                .where(
                    MatchingOrder.time_in_force == "day",
                    MatchingOrder.expires_at <= now,
                    MatchingOrder.state.in_(ACTIVE_STATES + ("stop_pending",)),
                )
                .order_by(MatchingOrder.expires_at, MatchingOrder.priority_sequence)
                .with_for_update(skip_locked=True)
                .limit(500)
            ).all()
            for order in due:
                order.state = "expired"
                self._append_status(session, order, now)
                count += 1
        return count

    def _expire_due_orders(self, session: Session, instrument_id: UUID, now: datetime) -> None:
        due = session.scalars(
            select(MatchingOrder)
            .where(
                MatchingOrder.instrument_id == instrument_id,
                MatchingOrder.time_in_force == "day",
                MatchingOrder.expires_at <= now,
                MatchingOrder.state.in_(ACTIVE_STATES + ("stop_pending",)),
            )
            .order_by(MatchingOrder.expires_at, MatchingOrder.priority_sequence)
            .with_for_update(skip_locked=True)
        ).all()
        for order in due:
            order.state = "expired"
            self._append_status(session, order, now)

    def _read_stop_trigger(self, instrument_id: UUID, side: str, stop_price: Decimal) -> bool:
        request = market_pb2.SubscribeMarketRequest(instrument_ids=[str(instrument_id)], depth=1)
        try:
            book = self.market_stub.GetOrderBook(request, timeout=2)
        except grpc.RpcError as error:
            if error.code() == grpc.StatusCode.UNAVAILABLE:
                raise MatchingError(grpc.StatusCode.UNAVAILABLE, "Market data is unavailable for stop validation") from error
            return False
        if not book.bids or not book.asks:
            return False
        market_reference = Decimal(book.asks[0].price.value) if side == "buy" else Decimal(book.bids[0].price.value)
        return should_trigger_stop(side, stop_price, market_reference)

    @staticmethod
    def _parse_ids(request) -> tuple[UUID, UUID, UUID]:
        try:
            return UUID(request.order_id), UUID(request.account_id), UUID(request.instrument_id)
        except ValueError as error:
            raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, "Order, account, and instrument IDs must be UUIDs") from error

    @staticmethod
    def _normalize_order(request) -> dict:
        side = _enum_name(matching_pb2.OrderSide, request.side, "ORDER_SIDE_")
        order_type = _enum_name(matching_pb2.OrderType, request.type, "ORDER_TYPE_")
        time_in_force = _enum_name(matching_pb2.TimeInForce, request.time_in_force, "TIME_IN_FORCE_")
        quantity = _read_decimal(request, "quantity")
        limit_price = _read_decimal(request, "limit_price", required=False)
        stop_price = _read_decimal(request, "stop_price", required=False)
        protection_price = _read_decimal(request, "price_protection_price", required=False)
        if quantity is None or quantity <= ZERO or not request.client_order_id:
            raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, "Positive quantity and client_order_id are required")
        if order_type == "market":
            if limit_price is not None or stop_price is not None or protection_price is None or protection_price <= ZERO:
                raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, "Market order requires only a positive price protection value")
        elif order_type == "limit":
            if limit_price is None or limit_price <= ZERO or stop_price is not None:
                raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, "Limit order requires a positive limit price and no stop price")
        elif order_type == "stop_limit":
            if limit_price is None or stop_price is None or limit_price <= ZERO or stop_price <= ZERO:
                raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, "Stop-limit order requires positive stop and limit prices")
        if time_in_force not in {"gtc", "ioc", "fok", "day"}:
            raise MatchingError(grpc.StatusCode.INVALID_ARGUMENT, "Unsupported time in force")
        return {
            "side": side,
            "type": order_type,
            "time_in_force": time_in_force,
            "quantity": quantity,
            "limit_price": limit_price,
            "stop_price": stop_price,
            "price_protection_price": protection_price,
        }

    @staticmethod
    def _day_expiry(now: datetime) -> datetime:
        tomorrow = now.date() + timedelta(days=1)
        return datetime.combine(tomorrow, time.min, tzinfo=timezone.utc)

    @staticmethod
    def _next_priority_sequence(session: Session, instrument_id: UUID) -> Decimal:
        session.execute(
            pg_insert(MatchingSequence)
            .values(instrument_id=instrument_id, next_priority_sequence=0)
            .on_conflict_do_nothing(index_elements=[MatchingSequence.instrument_id])
        )
        sequence = session.scalar(
            select(MatchingSequence)
            .where(MatchingSequence.instrument_id == instrument_id)
            .with_for_update()
        )
        if sequence is None:
            # The upsert above guarantees the row; a miss means the write did not land.
            raise MatchingError(grpc.StatusCode.INTERNAL, "Priority sequence row is missing")
        next_value = int(sequence.next_priority_sequence) + 1
        if next_value > MAX_UINT64:
            raise MatchingError(grpc.StatusCode.RESOURCE_EXHAUSTED, "Instrument priority sequence is exhausted")
        sequence.next_priority_sequence = Decimal(next_value)
        return Decimal(next_value)

    @staticmethod
    def _opposite_book(session: Session, incoming: MatchingOrder, lock: bool) -> list[MatchingOrder]:
        opposite = "sell" if incoming.side == "buy" else "buy"
        query = select(MatchingOrder).where(
            MatchingOrder.instrument_id == incoming.instrument_id,
            MatchingOrder.side == opposite,
            MatchingOrder.order_type.in_(("limit", "stop_limit")),
            MatchingOrder.state.in_(ACTIVE_STATES),
            MatchingOrder.remaining_quantity > ZERO,
        )
        if incoming.side == "buy":
            query = query.order_by(MatchingOrder.limit_price.asc(), MatchingOrder.priority_sequence.asc())
        else:
            query = query.order_by(MatchingOrder.limit_price.desc(), MatchingOrder.priority_sequence.asc())
        if lock:
            query = query.with_for_update()
        return list(session.scalars(query).all())

    @staticmethod
    def _crosses(incoming: MatchingOrder, resting: MatchingOrder) -> bool:
        resting_price = resting.limit_price
        if resting_price is None:
            # _opposite_book only ever returns limit and stop-limit orders, so a missing
            # limit price is a data-consistency failure rather than a normal outcome.
            raise MatchingError(grpc.StatusCode.INTERNAL, "Resting order has no limit price")
        if incoming.side == "buy":
            ceiling = incoming.price_protection_price if incoming.order_type == "market" else incoming.limit_price
            return ceiling is not None and resting_price <= ceiling
        floor = incoming.price_protection_price if incoming.order_type == "market" else incoming.limit_price
        return floor is not None and resting_price >= floor

    @staticmethod
    def _self_trade_blocked(incoming: MatchingOrder, candidates: list[MatchingOrder]) -> bool:
        """True when the incoming order would match its own account.

        Walks the opposite book in the same price-time order ``_execute`` would and
        stops at the first self order, because that is the point where the book would
        otherwise trade with itself. Liquidity behind that point is irrelevant: the
        order is refused, not partially filled. The resting order is left alone - it
        was placed first and stays valid for everyone else.
        """
        remaining = incoming.quantity
        for candidate in candidates:
            if not MatchingEngine._crosses(incoming, candidate):
                break
            if candidate.account_id == incoming.account_id:
                return True
            remaining -= min(remaining, candidate.remaining_quantity)
            if remaining <= ZERO:
                break
        return False

    def _available_quantity(self, incoming: MatchingOrder, candidates: list[MatchingOrder]) -> Decimal:
        remaining = incoming.quantity
        for candidate in candidates:
            if not self._crosses(incoming, candidate):
                break
            if candidate.account_id == incoming.account_id:
                # Not liquidity for this caller, so the walk stops rather than
                # counting past it to worse-priced orders from other accounts.
                break
            remaining -= min(remaining, candidate.remaining_quantity)
            if remaining <= ZERO:
                return incoming.quantity
        return incoming.quantity - remaining

    def _execute(self, session: Session, incoming: MatchingOrder, candidates: list[MatchingOrder], now: datetime) -> None:
        ordinal = 0
        for resting in candidates:
            if incoming.remaining_quantity <= ZERO or not self._crosses(incoming, resting):
                break
            fill_quantity = min(incoming.remaining_quantity, resting.remaining_quantity)
            price = resting.limit_price
            if price is None:
                continue
            ordinal += 1
            buy_order = incoming if incoming.side == "buy" else resting
            sell_order = resting if incoming.side == "buy" else incoming
            self._record_fill(session, buy_order, sell_order, fill_quantity, price, ordinal, now)
            incoming.remaining_quantity -= fill_quantity
            resting.remaining_quantity -= fill_quantity
            incoming.state = "partially_filled" if incoming.remaining_quantity > ZERO else "filled"
            resting.state = "partially_filled" if resting.remaining_quantity > ZERO else "filled"
            self._append_status(session, incoming, now)
            self._append_status(session, resting, now)

    def _record_fill(
        self,
        session: Session,
        buy_order: MatchingOrder,
        sell_order: MatchingOrder,
        quantity: Decimal,
        price: Decimal,
        ordinal: int,
        now: datetime,
    ) -> None:
        for order, side in ((buy_order, "buy"), (sell_order, "sell")):
            previous = session.scalar(
                select(func.max(Execution.match_sequence)).where(Execution.order_id == order.order_id)
            )
            match_sequence = int(previous or 0) + 1
            if match_sequence > MAX_UINT64:
                raise MatchingError(grpc.StatusCode.RESOURCE_EXHAUSTED, "Order match sequence is exhausted")
            execution_id = uuid5(
                NAMESPACE_URL,
                f"phase3e:{order.instrument_id}:{buy_order.priority_sequence}:{sell_order.priority_sequence}:{ordinal}:{order.order_id}",
            )
            gross_value = (quantity * price).quantize(SCALE, rounding=ROUND_HALF_EVEN)
            execution = Execution(
                id=execution_id,
                order_id=order.order_id,
                quantity=quantity,
                price=price,
                fee=ZERO,
                fee_asset=None,
                match_sequence=Decimal(match_sequence),
                executed_at=now,
            )
            session.add(execution)
            fill = matching_pb2.ExecutionFill(
                execution_id=str(execution_id),
                order_id=str(order.order_id),
                instrument_id=str(order.instrument_id),
                side=matching_pb2.ORDER_SIDE_BUY if side == "buy" else matching_pb2.ORDER_SIDE_SELL,
                fee_currency="",
                match_sequence=match_sequence,
            )
            _set_decimal(fill.quantity, quantity)
            _set_decimal(fill.price, price)
            _set_decimal(fill.gross_value, gross_value)
            _set_decimal(fill.fee, ZERO)
            fill.executed_at.FromDatetime(now)
            self._append_event(session, order, "fill", {"fill": MessageToDict(fill, preserving_proto_field_name=True)}, match_sequence)

    def _append_status(
        self,
        session: Session,
        order: MatchingOrder,
        now: datetime,
        rejection_code: str = "",
        rejection_message: str = "",
    ) -> None:
        status = self._status(session, order, rejection_code, rejection_message, now)
        previous = session.scalar(
            select(func.max(Execution.match_sequence)).where(Execution.order_id == order.order_id)
        )
        self._append_event(
            session,
            order,
            "status",
            {"status": MessageToDict(status, preserving_proto_field_name=True)},
            int(previous) if previous is not None else None,
        )

    @staticmethod
    def _append_event(session: Session, order: MatchingOrder, event_type: str, payload: dict, match_sequence: int | None) -> None:
        previous = session.scalar(
            select(func.max(MatchingExecutionEvent.event_sequence)).where(
                MatchingExecutionEvent.order_id == order.order_id
            )
        )
        event_sequence = int(previous or 0) + 1
        if event_sequence > MAX_UINT64:
            raise MatchingError(grpc.StatusCode.RESOURCE_EXHAUSTED, "Order event sequence is exhausted")
        session.add(
            MatchingExecutionEvent(
                id=uuid4(),
                order_id=order.order_id,
                event_sequence=Decimal(event_sequence),
                match_sequence=Decimal(match_sequence) if match_sequence is not None else None,
                execution_id=UUID(payload["fill"]["execution_id"]) if event_type == "fill" else None,
                event_type=event_type,
                payload=payload,
            )
        )
        session.flush()

    def _status(
        self,
        session: Session,
        order: MatchingOrder,
        rejection_code: str = "",
        rejection_message: str = "",
        updated_at: datetime | None = None,
    ):
        fills = session.scalars(
            select(Execution).where(Execution.order_id == order.order_id).order_by(Execution.match_sequence)
        ).all()
        executed_quantity = sum((fill.quantity for fill in fills), ZERO)
        notional = sum((fill.quantity * fill.price for fill in fills), ZERO)
        average_price = (notional / executed_quantity).quantize(SCALE, rounding=ROUND_HALF_EVEN) if executed_quantity else ZERO
        state_map = {
            "accepted": matching_pb2.ORDER_STATE_ACCEPTED,
            "stop_pending": matching_pb2.ORDER_STATE_ACCEPTED,
            "partially_filled": matching_pb2.ORDER_STATE_PARTIALLY_FILLED,
            "filled": matching_pb2.ORDER_STATE_FILLED,
            "cancelled": matching_pb2.ORDER_STATE_CANCELLED,
            "rejected": matching_pb2.ORDER_STATE_REJECTED,
            "expired": matching_pb2.ORDER_STATE_EXPIRED,
            "cancel_pending": matching_pb2.ORDER_STATE_CANCEL_PENDING,
        }
        result = matching_pb2.OrderStatus(
            order_id=str(order.order_id),
            client_order_id=order.client_order_id,
            state=state_map[order.state],
            rejection_code=rejection_code,
            rejection_message=rejection_message,
        )
        _set_decimal(result.requested_quantity, order.quantity)
        _set_decimal(result.executed_quantity, executed_quantity)
        _set_decimal(result.remaining_quantity, order.remaining_quantity)
        _set_decimal(result.average_execution_price, average_price)
        result.updated_at.FromDatetime(updated_at or self.clock().astimezone(timezone.utc))
        for execution in fills:
            fill = result.fills.add(
                execution_id=str(execution.id),
                order_id=str(order.order_id),
                instrument_id=str(order.instrument_id),
                side=matching_pb2.ORDER_SIDE_BUY if order.side == "buy" else matching_pb2.ORDER_SIDE_SELL,
                fee_currency=execution.fee_asset or "",
                match_sequence=int(execution.match_sequence),
            )
            _set_decimal(fill.quantity, execution.quantity)
            _set_decimal(fill.price, execution.price)
            _set_decimal(fill.gross_value, (execution.quantity * execution.price).quantize(SCALE, rounding=ROUND_HALF_EVEN))
            _set_decimal(fill.fee, execution.fee)
            fill.executed_at.FromDatetime(execution.executed_at)
        return result

    def _status_from_dict(self, payload: dict):
        from google.protobuf.json_format import ParseDict

        status = matching_pb2.OrderStatus()
        ParseDict(payload, status)
        return status

    def get_order_book(self, instrument_id: UUID, depth: int) -> tuple[list[tuple[Decimal, Decimal, int]], list[tuple[Decimal, Decimal, int]]]:
        """Return real order book levels aggregated by price.
        
        Returns (bids, asks) where each is a list of (price, total_quantity, order_count)
        sorted by price priority (best first).
        """
        from sqlalchemy import func
        from database.models import MatchingOrder
        
        depth = max(1, min(depth, 20))
        
        with self.session_factory() as session:
            # Bids: buy side, highest price first
            bid_rows = session.execute(
                select(
                    MatchingOrder.limit_price,
                    func.sum(MatchingOrder.remaining_quantity),
                    func.count(MatchingOrder.order_id)
                ).where(
                    MatchingOrder.instrument_id == instrument_id,
                    MatchingOrder.side == "buy",
                    MatchingOrder.order_type.in_(("limit", "stop_limit")),
                    MatchingOrder.state.in_(ACTIVE_STATES),
                    MatchingOrder.remaining_quantity > ZERO,
                    MatchingOrder.limit_price.isnot(None)
                ).group_by(MatchingOrder.limit_price)
                .order_by(MatchingOrder.limit_price.desc())
                .limit(depth)
            ).all()
            
            # Asks: sell side, lowest price first
            ask_rows = session.execute(
                select(
                    MatchingOrder.limit_price,
                    func.sum(MatchingOrder.remaining_quantity),
                    func.count(MatchingOrder.order_id)
                ).where(
                    MatchingOrder.instrument_id == instrument_id,
                    MatchingOrder.side == "sell",
                    MatchingOrder.order_type.in_(("limit", "stop_limit")),
                    MatchingOrder.state.in_(ACTIVE_STATES),
                    MatchingOrder.remaining_quantity > ZERO,
                    MatchingOrder.limit_price.isnot(None)
                ).group_by(MatchingOrder.limit_price)
                .order_by(MatchingOrder.limit_price.asc())
                .limit(depth)
            ).all()
        
        bids = [(Decimal(row[0]), Decimal(row[1]), int(row[2])) for row in bid_rows]
        asks = [(Decimal(row[0]), Decimal(row[1]), int(row[2])) for row in ask_rows]
        return bids, asks


def threading_event_wait(context, seconds: float) -> None:
    import time

    time.sleep(seconds)