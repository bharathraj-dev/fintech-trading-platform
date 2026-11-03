import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_EVEN
from uuid import UUID, uuid4

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from common.audit import record_audit
from database.models import (
    Balance,
    IdempotencyKey,
    LedgerEntry,
    WalletAccount,
    WalletReservation,
    WalletReservationConsumption,
)

from .service import WalletError, _get_or_create_ledger_account

SCALE = Decimal("0.00000001")
ZERO = Decimal("0")


def _hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _amount(value: Decimal, rounding=ROUND_HALF_EVEN) -> Decimal:
    if not value.is_finite() or value < ZERO:
        raise WalletError("INVALID_AMOUNT", "Financial values must be finite and non-negative")
    try:
        return value.quantize(SCALE, rounding=rounding)
    except ArithmeticError as error:
        raise WalletError("INVALID_AMOUNT", "Financial value exceeds NUMERIC(24,8) precision") from error


def _buy_price(reservation: WalletReservation) -> Decimal:
    """The price protection a buy reservation was created with.

    ck_wallet_reservations_price requires a positive reservation_price for buys and NULL
    for sells, so a miss here means the row was written outside the constraint.
    """
    price = reservation.reservation_price
    if price is None:
        raise WalletError("INVALID_RESERVATION", "Buy reservation has no price protection")
    return price


def _lock(session: Session, *keys: str) -> None:
    for key in sorted(keys):
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": key},
        )


def _wallet_account(session: Session, user_id: UUID, asset: str) -> WalletAccount:
    account = session.scalar(
        select(WalletAccount).where(
            WalletAccount.user_id == user_id,
            WalletAccount.asset == asset,
            WalletAccount.status == "active",
        )
    )
    if account is None:
        raise WalletError("ACCOUNT_NOT_FOUND", f"No active wallet account for asset {asset}")
    return account


def _ensure_credit_account(session: Session, user_id: UUID, asset: str) -> WalletAccount:
    session.execute(
        pg_insert(WalletAccount)
        .values(id=uuid4(), user_id=user_id, asset=asset, status="active")
        .on_conflict_do_nothing(index_elements=[WalletAccount.user_id, WalletAccount.asset])
    )
    account = session.scalar(
        select(WalletAccount).where(
            WalletAccount.user_id == user_id,
            WalletAccount.asset == asset,
        ).with_for_update()
    )
    if account is None or account.status != "active":
        raise WalletError("CREDIT_ACCOUNT_NOT_FOUND", f"No active wallet account for asset {asset}")
    session.execute(
        pg_insert(Balance)
        .values(wallet_account_id=account.id, available=ZERO, locked=ZERO, version=0)
        .on_conflict_do_nothing(index_elements=[Balance.wallet_account_id])
    )
    return account


def _balance_response(session: Session, account: WalletAccount) -> dict:
    balance = session.get(Balance, account.id)
    if balance is None:
        raise WalletError("BALANCE_NOT_FOUND", "Wallet balance record is missing")
    return {
        "account_id": str(account.id),
        "asset": account.asset,
        "available": str(balance.available),
        "locked": str(balance.locked),
        "total": str(balance.available + balance.locked),
        "updated_at": balance.updated_at.isoformat(),
    }


def _post_pair(
    session: Session,
    asset: str,
    debit_code: str,
    debit_type: str,
    credit_code: str,
    credit_type: str,
    amount: Decimal,
    reference_type: str,
    reference_id: UUID,
    correlation_id: str | None,
) -> None:
    if amount <= ZERO:
        return
    debit_account = _get_or_create_ledger_account(session, debit_code, asset, debit_type)
    credit_account = _get_or_create_ledger_account(session, credit_code, asset, credit_type)
    transaction_id = uuid4()
    session.add_all(
        [
            LedgerEntry(
                id=uuid4(),
                transaction_id=transaction_id,
                ledger_account_id=debit_account.id,
                amount=amount,
                direction="debit",
                reference_type=reference_type,
                reference_id=str(reference_id),
                correlation_id=correlation_id,
            ),
            LedgerEntry(
                id=uuid4(),
                transaction_id=transaction_id,
                ledger_account_id=credit_account.id,
                amount=amount,
                direction="credit",
                reference_type=reference_type,
                reference_id=str(reference_id),
                correlation_id=correlation_id,
            ),
        ]
    )


def _reservation_payload(reservation: WalletReservation, replayed: bool, correlation_id: str | None) -> dict:
    asset = reservation.quote_asset if reservation.side == "buy" else reservation.base_asset
    return {
        "reservation_id": str(reservation.id),
        "order_id": str(reservation.order_id),
        "account_id": str(reservation.user_id),
        "wallet_account_id": str(reservation.wallet_account_id),
        "asset": asset or "",
        "original_amount": reservation.original_amount,
        "remaining_amount": reservation.remaining_amount,
        "original_quantity": reservation.original_quantity or ZERO,
        "remaining_quantity": reservation.remaining_quantity or ZERO,
        "state": reservation.state,
        "replayed": replayed,
        "correlation_id": correlation_id,
    }


def reserve_order_funds(
    session: Session,
    *,
    order_id: UUID,
    user_id: UUID,
    side: str,
    base_asset: str,
    quote_asset: str,
    quantity: Decimal,
    reservation_price: Decimal | None,
    idempotency_key: str,
    correlation_id: str | None,
) -> dict:
    if side not in {"buy", "sell"} or quantity <= ZERO or not quantity.is_finite():
        raise WalletError("INVALID_RESERVATION", "Order side and quantity are invalid")
    quantity = _amount(quantity)
    if quantity <= ZERO:
        raise WalletError("INVALID_RESERVATION", "Reservation quantity rounds to zero")
    if side == "buy":
        if reservation_price is None or not reservation_price.is_finite() or reservation_price <= ZERO:
            raise WalletError("INVALID_RESERVATION", "BUY reservation requires a positive protection price")
        reservation_price = _amount(reservation_price, ROUND_CEILING)
        asset = quote_asset
        amount = _amount(quantity * reservation_price, ROUND_CEILING)
    else:
        if reservation_price is not None:
            raise WalletError("INVALID_RESERVATION", "SELL reservation must reserve base quantity")
        asset = base_asset
        amount = quantity

    request_hash = _hash(
        {
            "order_id": order_id,
            "user_id": user_id,
            "side": side,
            "base_asset": base_asset,
            "quote_asset": quote_asset,
            "quantity": quantity,
            "reservation_price": reservation_price,
        }
    )
    _lock(
        session,
        f"wallet.order_reserve:{user_id}:{idempotency_key}",
        f"wallet.order_reserve_order:{order_id}",
    )
    existing_key = session.scalar(
        select(WalletReservation).where(
            WalletReservation.user_id == user_id,
            WalletReservation.idempotency_key == idempotency_key,
        )
    )
    if existing_key is not None:
        if existing_key.request_hash != request_hash:
            raise WalletError("IDEMPOTENCY_CONFLICT", "Reservation key was reused with different order details")
        return _reservation_payload(existing_key, True, correlation_id)
    existing_order = session.scalar(
        select(WalletReservation).where(WalletReservation.order_id == order_id)
    )
    if existing_order is not None:
        raise WalletError("RESERVATION_EXISTS", "Order already has a wallet reservation")

    account = _wallet_account(session, user_id, asset)
    result = session.execute(
        update(Balance)
        .where(Balance.wallet_account_id == account.id, Balance.available >= amount)
        .values(
            available=Balance.available - amount,
            locked=Balance.locked + amount,
            version=Balance.version + 1,
            updated_at=datetime.now(timezone.utc),
        )
        .returning(Balance.available, Balance.locked)
    ).first()
    if result is None:
        raise WalletError("INSUFFICIENT_FUNDS", f"Insufficient available {asset} for order reservation")

    reservation = WalletReservation(
        id=uuid4(),
        order_id=order_id,
        user_id=user_id,
        wallet_account_id=account.id,
        side=side,
        base_asset=base_asset,
        quote_asset=quote_asset,
        reservation_price=reservation_price,
        original_quantity=quantity,
        remaining_quantity=quantity,
        original_amount=amount,
        remaining_amount=amount,
        state="reserved",
        idempotency_key=idempotency_key,
        request_hash=request_hash,
    )
    session.add(reservation)
    _post_pair(
        session,
        asset,
        f"system:locked:{asset}",
        "liability",
        f"user:{user_id}:{asset}:available",
        "asset",
        amount,
        "order_reservation",
        reservation.id,
        correlation_id,
    )
    session.flush()
    return _reservation_payload(reservation, False, correlation_id)


def consume_order_reservation(
    session: Session,
    *,
    reservation_id: UUID,
    user_id: UUID,
    execution_id: UUID,
    executed_quantity: Decimal,
    execution_price: Decimal,
    fee_amount: Decimal,
    fee_asset: str | None,
    correlation_id: str | None,
) -> dict:
    if (
        not executed_quantity.is_finite()
        or not execution_price.is_finite()
        or executed_quantity <= ZERO
        or execution_price <= ZERO
    ):
        raise WalletError("INVALID_EXECUTION", "Execution quantity and price must be positive finite decimals")
    executed_quantity = _amount(executed_quantity)
    execution_price = _amount(execution_price)
    fee_amount = _amount(fee_amount)
    if fee_amount != ZERO:
        raise WalletError("FEE_SCHEDULE_UNCONFIGURED", "Phase 3E currently uses a zero-fee simulated schedule")
    if fee_asset:
        raise WalletError("FEE_SCHEDULE_UNCONFIGURED", "Fee asset is not supported until a fee schedule is configured")

    request_hash = _hash(
        {
            "reservation_id": reservation_id,
            "user_id": user_id,
            "execution_id": execution_id,
            "executed_quantity": executed_quantity,
            "execution_price": execution_price,
            "fee_amount": fee_amount,
            "fee_asset": fee_asset,
        }
    )
    _lock(session, f"wallet.execution:{execution_id}", f"wallet.reservation:{reservation_id}")
    existing = session.get(WalletReservationConsumption, execution_id)
    if existing is not None:
        if existing.request_hash != request_hash:
            raise WalletError("IDEMPOTENCY_CONFLICT", "Execution ID was reused with different settlement details")
        reservation = session.scalar(
            select(WalletReservation).where(WalletReservation.id == reservation_id)
        )
        if reservation is None or reservation.user_id != user_id:
            raise WalletError("RESERVATION_NOT_FOUND", "Wallet reservation does not belong to this account")
        return _consumption_payload(existing, reservation, session, correlation_id, True)

    reservation = session.scalar(
        select(WalletReservation)
        .where(WalletReservation.id == reservation_id, WalletReservation.user_id == user_id)
        .with_for_update()
    )
    if reservation is None or reservation.side not in {"buy", "sell"}:
        raise WalletError("RESERVATION_NOT_FOUND", "Order reservation does not belong to this account")
    if reservation.state not in {"reserved", "partially_consumed"}:
        raise WalletError("RESERVATION_CLOSED", "Order reservation is no longer consumable")
    if reservation.remaining_quantity is None or executed_quantity > reservation.remaining_quantity:
        raise WalletError("OVERFILL", "Execution quantity exceeds remaining reserved quantity")
    if reservation.side == "buy" and execution_price > _buy_price(reservation):
        raise WalletError("PRICE_PROTECTION_BREACH", "BUY execution exceeds its reserved price protection")

    if reservation.side == "buy":
        consumed_amount = (
            reservation.remaining_amount
            if executed_quantity == reservation.remaining_quantity
            else _amount(executed_quantity * _buy_price(reservation), ROUND_CEILING)
        )
        settled_quote_amount = _amount(executed_quantity * execution_price, ROUND_HALF_EVEN)
        if settled_quote_amount > consumed_amount:
            raise WalletError("PRICE_PROTECTION_BREACH", "Settlement exceeds the reserved quote amount")
        source_asset = reservation.quote_asset
        destination_asset = reservation.base_asset
        released_surplus = consumed_amount - settled_quote_amount
    else:
        consumed_amount = executed_quantity
        settled_quote_amount = _amount(executed_quantity * execution_price, ROUND_HALF_EVEN)
        source_asset = reservation.base_asset
        destination_asset = reservation.quote_asset
        released_surplus = ZERO

    if source_asset is None or destination_asset is None or consumed_amount > reservation.remaining_amount:
        raise WalletError("INVALID_RESERVATION", "Reservation asset or remaining amount is invalid")
    source_account = session.get(WalletAccount, reservation.wallet_account_id)
    if source_account is None or source_account.user_id != user_id or source_account.asset != source_asset:
        raise WalletError("INVALID_RESERVATION", "Reservation wallet subaccount does not match its reserved asset")

    debit_result = session.execute(
        update(Balance)
        .where(
            Balance.wallet_account_id == source_account.id,
            Balance.locked >= consumed_amount,
        )
        .values(
            locked=Balance.locked - consumed_amount,
            available=Balance.available + released_surplus,
            version=Balance.version + 1,
            updated_at=datetime.now(timezone.utc),
        )
        .returning(Balance.available, Balance.locked)
    ).first()
    if debit_result is None:
        raise WalletError("SETTLEMENT_FAILED", "Locked reservation balance is insufficient")

    destination_account = _ensure_credit_account(session, user_id, destination_asset)
    session.execute(
        update(Balance)
        .where(Balance.wallet_account_id == destination_account.id)
        .values(
            available=Balance.available + (executed_quantity if reservation.side == "buy" else settled_quote_amount),
            version=Balance.version + 1,
            updated_at=datetime.now(timezone.utc),
        )
    )

    clearing_code = f"system:trade-clearing:{source_asset}"
    if reservation.side == "buy":
        _post_pair(
            session,
            source_asset,
            clearing_code,
            "asset",
            f"system:locked:{source_asset}",
            "liability",
            settled_quote_amount,
            "trade_settlement",
            execution_id,
            correlation_id,
        )
        if released_surplus > ZERO:
            _post_pair(
                session,
                source_asset,
                f"user:{user_id}:{source_asset}:available",
                "asset",
                f"system:locked:{source_asset}",
                "liability",
                released_surplus,
                "reservation_price_improvement",
                execution_id,
                correlation_id,
            )
        _post_pair(
            session,
            destination_asset,
            f"user:{user_id}:{destination_asset}:available",
            "asset",
            f"system:trade-clearing:{destination_asset}",
            "asset",
            executed_quantity,
            "trade_settlement",
            execution_id,
            correlation_id,
        )
    else:
        _post_pair(
            session,
            source_asset,
            clearing_code,
            "asset",
            f"system:locked:{source_asset}",
            "liability",
            consumed_amount,
            "trade_settlement",
            execution_id,
            correlation_id,
        )
        _post_pair(
            session,
            destination_asset,
            f"user:{user_id}:{destination_asset}:available",
            "asset",
            f"system:trade-clearing:{destination_asset}",
            "asset",
            settled_quote_amount,
            "trade_settlement",
            execution_id,
            correlation_id,
        )

    reservation.remaining_amount -= consumed_amount
    reservation.remaining_quantity -= executed_quantity
    reservation.state = "consumed" if reservation.remaining_quantity == ZERO else "partially_consumed"
    reservation.updated_at = datetime.now(timezone.utc)
    consumption = WalletReservationConsumption(
        execution_id=execution_id,
        reservation_id=reservation.id,
        executed_quantity=executed_quantity,
        consumed_reserved_amount=consumed_amount,
        settled_quote_amount=settled_quote_amount,
        request_hash=request_hash,
    )
    session.add(consumption)
    session.flush()
    record_audit(
        session,
        "wallet.fill_settled",
        actor_user_id=user_id,
        resource_type="execution",
        resource_id=execution_id,
        correlation_id=correlation_id,
        metadata={
            "side": reservation.side,
            "executed_quantity": str(executed_quantity),
            "execution_price": str(execution_price),
            "settled_quote_amount": str(settled_quote_amount),
            "source_asset": source_asset,
            "destination_asset": destination_asset,
            "released_surplus": str(released_surplus),
        },
    )
    return _consumption_payload(consumption, reservation, session, correlation_id, False)


def adjust_order_reservation(
    session: Session,
    *,
    reservation_id: UUID,
    user_id: UUID,
    quantity: Decimal,
    reservation_price: Decimal | None,
    idempotency_key: str,
    correlation_id: str | None,
    order_id: UUID | None = None,
) -> dict:
    """Re-size a live order reservation to the amended order's terms.

    The lock is moved by the difference rather than released and re-taken: a release
    first would put the trader's own money back in the open pool, where a concurrent
    order could take it and make the amend fail for funds the trader never spent.

    `quantity` is the amended order's total, so the target is what is still unexecuted:
    an order that filled two of ten and is amended to twelve must end up reserving ten.
    A buy re-prices the whole remaining lock rather than only the quantity change,
    because a higher limit price needs more quote currency for the shares already held.
    """
    if not quantity.is_finite() or quantity <= ZERO:
        raise WalletError("INVALID_RESERVATION", "Amended quantity must be a positive finite decimal")
    if reservation_price is not None and not reservation_price.is_finite():
        raise WalletError("INVALID_RESERVATION", "Reservation price must be a finite decimal")
    quantity = _amount(quantity)
    if quantity <= ZERO:
        raise WalletError("INVALID_RESERVATION", "Amended quantity rounds to zero")
    if reservation_price is not None and reservation_price <= ZERO:
        raise WalletError("INVALID_RESERVATION", "Reservation price must be positive")
    padded_price = _amount(reservation_price, ROUND_CEILING) if reservation_price is not None else None

    request_hash = _hash(
        {
            "reservation_id": reservation_id,
            "user_id": user_id,
            "quantity": quantity,
            "reservation_price": reservation_price,
            "order_id": order_id,
        }
    )
    scope = "wallet.order_reservation.adjust"
    _lock(session, f"wallet.adjust:{user_id}:{idempotency_key}", f"wallet.reservation:{reservation_id}")
    existing_key = session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.user_id == user_id,
            IdempotencyKey.scope == scope,
            IdempotencyKey.key == idempotency_key,
        )
    )
    if existing_key is not None:
        if existing_key.request_hash != request_hash:
            raise WalletError("IDEMPOTENCY_CONFLICT", "Adjust key was reused with different details")
        if existing_key.response_body is None:
            raise WalletError("IDEMPOTENCY_CONFLICT", "Adjust key has no stored response")
        return existing_key.response_body

    reservation = session.scalar(
        select(WalletReservation)
        .where(WalletReservation.id == reservation_id, WalletReservation.user_id == user_id)
        .with_for_update()
    )
    if reservation is None or reservation.side not in {"buy", "sell"}:
        raise WalletError("RESERVATION_NOT_FOUND", "Order reservation does not belong to this account")
    if reservation.state not in {"reserved", "partially_consumed"}:
        raise WalletError("RESERVATION_CLOSED", "Order reservation is no longer amendable")
    if reservation.original_quantity is None or reservation.remaining_quantity is None:
        raise WalletError("INVALID_RESERVATION", "Reservation has no quantity to amend")
    if reservation.side == "buy" and padded_price is None:
        raise WalletError("INVALID_RESERVATION", "BUY reservation requires a positive protection price")
    if reservation.side == "sell" and padded_price is not None:
        raise WalletError("INVALID_RESERVATION", "SELL reservation must reserve base quantity")

    consumed_quantity = reservation.original_quantity - reservation.remaining_quantity
    if quantity <= consumed_quantity:
        raise WalletError(
            "AMEND_BELOW_FILLED",
            f"Order already executed {consumed_quantity}; an amended quantity must exceed it",
        )
    new_remaining_quantity = _amount(quantity - consumed_quantity)
    required_amount = (
        _amount(new_remaining_quantity * padded_price, ROUND_CEILING)
        if padded_price is not None
        else new_remaining_quantity
    )
    if required_amount <= ZERO:
        raise WalletError("INVALID_RESERVATION", "Amended reservation rounds to zero")

    account = session.get(WalletAccount, reservation.wallet_account_id)
    if account is None or account.user_id != user_id:
        raise WalletError("INVALID_RESERVATION", "Reservation wallet subaccount is unavailable")

    delta = required_amount - reservation.remaining_amount
    if delta > ZERO:
        result = session.execute(
            update(Balance)
            .where(Balance.wallet_account_id == account.id, Balance.available >= delta)
            .values(
                available=Balance.available - delta,
                locked=Balance.locked + delta,
                version=Balance.version + 1,
                updated_at=datetime.now(timezone.utc),
            )
            .returning(Balance.available, Balance.locked)
        ).first()
        if result is None:
            raise WalletError(
                "INSUFFICIENT_FUNDS",
                f"Amending this order needs {delta} more available {account.asset}",
            )
        _post_pair(
            session,
            account.asset,
            f"system:locked:{account.asset}",
            "liability",
            f"user:{user_id}:{account.asset}:available",
            "asset",
            delta,
            "order_reservation_adjust",
            reservation.id,
            correlation_id,
        )
    elif delta < ZERO:
        released = -delta
        result = session.execute(
            update(Balance)
            .where(Balance.wallet_account_id == account.id, Balance.locked >= released)
            .values(
                available=Balance.available + released,
                locked=Balance.locked - released,
                version=Balance.version + 1,
                updated_at=datetime.now(timezone.utc),
            )
            .returning(Balance.available, Balance.locked)
        ).first()
        if result is None:
            raise WalletError("RELEASE_FAILED", "Locked reservation balance is insufficient")
        _post_pair(
            session,
            account.asset,
            f"user:{user_id}:{account.asset}:available",
            "asset",
            f"system:locked:{account.asset}",
            "liability",
            released,
            "order_reservation_adjust",
            reservation.id,
            correlation_id,
        )

    consumed_amount = reservation.original_amount - reservation.remaining_amount
    previous_quantity = reservation.original_quantity
    previous_amount = reservation.remaining_amount
    if order_id is not None:
        reservation.order_id = order_id
    reservation.original_quantity = quantity
    reservation.remaining_quantity = new_remaining_quantity
    reservation.original_amount = required_amount + consumed_amount
    reservation.remaining_amount = required_amount
    reservation.reservation_price = padded_price
    reservation.updated_at = datetime.now(timezone.utc)

    payload = _reservation_payload(reservation, False, correlation_id)
    payload["delta_amount"] = delta
    payload["balance"] = _balance_response(session, account)
    record_audit(
        session,
        "wallet.reservation_adjusted",
        actor_user_id=user_id,
        resource_type="wallet_reservation",
        resource_id=reservation.id,
        correlation_id=correlation_id,
        metadata={
            "quantity_before": str(previous_quantity),
            "quantity_after": str(quantity),
            "remaining_quantity": str(new_remaining_quantity),
            "amount_before": str(previous_amount),
            "amount_after": str(required_amount),
            "delta_amount": str(delta),
            "asset": account.asset,
        },
    )
    # JSONB takes no Decimal, and a replay has to answer with the same shape the
    # first call did, so the stored copy is stringified field by field.
    session.add(
        IdempotencyKey(
            id=uuid4(),
            user_id=user_id,
            scope=scope,
            key=idempotency_key,
            request_hash=request_hash,
            response_status=200,
            response_body={
                key: str(value) if isinstance(value, Decimal) else value
                for key, value in {**payload, "delta_amount": delta}.items()
            },
        )
    )
    session.flush()
    return payload


def release_order_reservation(
    session: Session,
    *,
    reservation_id: UUID,
    user_id: UUID,
    idempotency_key: str,
    correlation_id: str | None,
) -> dict:
    request_hash = _hash({"reservation_id": reservation_id, "user_id": user_id})
    scope = "wallet.order_reservation.release"
    _lock(session, f"wallet.release:{user_id}:{idempotency_key}", f"wallet.reservation:{reservation_id}")
    existing_key = session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.user_id == user_id,
            IdempotencyKey.scope == scope,
            IdempotencyKey.key == idempotency_key,
        )
    )
    if existing_key is not None:
        if existing_key.request_hash != request_hash:
            raise WalletError("IDEMPOTENCY_CONFLICT", "Release key was reused for a different reservation")
        # This function writes the body in the same transaction, so a NULL means the row
        # came from somewhere else. Returning it would answer a replay with HTTP 200 null.
        if existing_key.response_body is None:
            raise WalletError("IDEMPOTENCY_CONFLICT", "Release key has no stored response")
        return existing_key.response_body

    reservation = session.scalar(
        select(WalletReservation)
        .where(WalletReservation.id == reservation_id, WalletReservation.user_id == user_id)
        .with_for_update()
    )
    if reservation is None or reservation.side not in {"buy", "sell"}:
        raise WalletError("RESERVATION_NOT_FOUND", "Order reservation does not belong to this account")
    if reservation.state in {"consumed", "released"} or reservation.remaining_amount == ZERO:
        released_amount = ZERO
        if reservation.state != "consumed":
            reservation.state = "released"
    else:
        account = session.get(WalletAccount, reservation.wallet_account_id)
        if account is None or account.user_id != user_id:
            raise WalletError("INVALID_RESERVATION", "Reservation wallet subaccount is unavailable")
        released_amount = reservation.remaining_amount
        result = session.execute(
            update(Balance)
            .where(Balance.wallet_account_id == account.id, Balance.locked >= released_amount)
            .values(
                locked=Balance.locked - released_amount,
                available=Balance.available + released_amount,
                version=Balance.version + 1,
                updated_at=datetime.now(timezone.utc),
            )
            .returning(Balance.available, Balance.locked)
        ).first()
        if result is None:
            raise WalletError("RELEASE_FAILED", "Locked reservation balance is insufficient")
        _post_pair(
            session,
            account.asset,
            f"user:{user_id}:{account.asset}:available",
            "asset",
            f"system:locked:{account.asset}",
            "liability",
            released_amount,
            "order_reservation_release",
            reservation.id,
            correlation_id,
        )
        reservation.remaining_amount = ZERO
        reservation.remaining_quantity = ZERO
        reservation.state = "released"
        reservation.updated_at = datetime.now(timezone.utc)

    account = session.get(WalletAccount, reservation.wallet_account_id)
    if account is None:
        raise WalletError("ACCOUNT_NOT_FOUND", "Reservation wallet account record is missing")
    response = {
        "reservation_id": str(reservation.id),
        "account_id": str(user_id),
        "released_amount": str(released_amount),
        "state": reservation.state,
        "balance": _balance_response(session, account),
        "replayed": False,
        "correlation_id": correlation_id,
    }
    session.add(
        IdempotencyKey(
            id=uuid4(),
            user_id=user_id,
            scope=scope,
            key=idempotency_key,
            request_hash=request_hash,
            response_status=200,
            response_body=response,
        )
    )
    session.flush()
    return response


def _consumption_payload(
    consumption: WalletReservationConsumption,
    reservation: WalletReservation,
    session: Session,
    correlation_id: str | None,
    replayed: bool,
) -> dict:
    source = session.get(WalletAccount, reservation.wallet_account_id)
    if source is None:
        raise WalletError("ACCOUNT_NOT_FOUND", "Reservation wallet account record is missing")
    destination_asset = reservation.base_asset if reservation.side == "buy" else reservation.quote_asset
    destination = session.scalar(
        select(WalletAccount).where(
            WalletAccount.user_id == reservation.user_id,
            WalletAccount.asset == destination_asset,
        )
    )
    accounts = [source]
    if destination is not None and destination.id != source.id:
        accounts.append(destination)
    return {
        "reservation_id": str(reservation.id),
        "execution_id": str(consumption.execution_id),
        "account_id": str(reservation.user_id),
        "side": reservation.side,
        "executed_quantity": consumption.executed_quantity,
        "consumed_reserved_amount": consumption.consumed_reserved_amount,
        "settled_quote_amount": consumption.settled_quote_amount,
        "remaining_amount": reservation.remaining_amount,
        "remaining_quantity": reservation.remaining_quantity or ZERO,
        "state": reservation.state,
        "balances": [_balance_response(session, account) for account in accounts],
        "replayed": replayed,
        "correlation_id": correlation_id,
    }