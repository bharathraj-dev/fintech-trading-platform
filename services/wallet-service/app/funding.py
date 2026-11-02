"""User funding: deposits, withdrawals, and internal service credits.

Every movement of money updates the ``balances`` row and writes a balanced
double-entry ledger transaction in the same database transaction, so the
wallet can never drift from the accounting books.
"""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from common.audit import record_audit
from database.models import (
    Balance,
    IdempotencyKey,
    LedgerEntry,
    User,
    WalletAccount,
    WalletFundingTransaction,
)

from .service import (
    WalletError,
    _check_idempotency,
    _get_or_create_ledger_account,
    _hash_request,
    _record_idempotency,
)

ZERO = Decimal("0")
MAX_SCALE_EXPONENT = -8
FUNDING_DIRECTIONS = {"deposit", "withdrawal", "admin_credit"}


def normalize_asset(asset: str) -> str:
    normalized = asset.strip().upper()
    if not normalized or len(normalized) > 16 or not normalized.isalnum():
        raise WalletError("INVALID_ASSET", "Asset must be a 1-16 character alphanumeric code")
    return normalized


def validate_amount(amount: Decimal, maximum: Decimal | None = None) -> Decimal:
    if not amount.is_finite() or amount <= ZERO:
        raise WalletError("INVALID_AMOUNT", "Amount must be a positive finite decimal")
    # The is_finite() check above makes this an int; typeshed still types the exponent as
    # int | Literal['n', 'N', 'F'], so narrow it instead of comparing the union.
    exponent = amount.as_tuple().exponent
    if not isinstance(exponent, int):
        raise WalletError("INVALID_AMOUNT", "Amount must be a positive finite decimal")
    if exponent < MAX_SCALE_EXPONENT:
        raise WalletError("INVALID_AMOUNT", "Amount supports at most 8 decimal places")
    if maximum is not None and amount > maximum:
        raise WalletError("AMOUNT_LIMIT_EXCEEDED", f"Amount exceeds the configured limit of {maximum}")
    return amount


def _get_or_create_account(session: Session, user_id: UUID, asset: str) -> WalletAccount:
    account = session.scalar(
        select(WalletAccount).where(
            WalletAccount.user_id == user_id,
            WalletAccount.asset == asset,
            WalletAccount.status == "active",
        )
    )
    if account is None:
        account = WalletAccount(id=uuid4(), user_id=user_id, asset=asset, status="active")
        session.add(account)
        session.flush()
    return account


def _get_or_create_balance(session: Session, wallet_account_id: UUID) -> Balance:
    balance = session.get(Balance, wallet_account_id)
    if balance is None:
        balance = Balance(
            wallet_account_id=wallet_account_id,
            available=ZERO,
            locked=ZERO,
            version=0,
            updated_at=datetime.now(timezone.utc),
        )
        session.add(balance)
        session.flush()
    return balance


def _require_account(session: Session, user_id: UUID, asset: str) -> WalletAccount:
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


def _balance_snapshot(account: WalletAccount, available: Decimal, locked: Decimal) -> dict:
    return {
        "account_id": str(account.id),
        "asset": account.asset,
        "available": str(available),
        "locked": str(locked),
        "total": str(available + locked),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def _operation_response(
    funding: WalletFundingTransaction,
    account: WalletAccount,
    available: Decimal,
    locked: Decimal,
    replayed: bool,
    correlation_id: str | None,
) -> dict:
    return {
        "transaction_id": str(funding.id),
        "user_id": str(funding.user_id),
        "wallet_account_id": str(account.id),
        "asset": funding.asset,
        "direction": funding.direction,
        "amount": str(funding.amount),
        "reference": funding.reference,
        "status": funding.status,
        "balance": _balance_snapshot(account, available, locked),
        "ledger_transaction_id": str(funding.ledger_transaction_id),
        "correlation_id": correlation_id,
        "replayed": replayed,
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }


def _post_entries(
    session: Session,
    *,
    asset: str,
    amount: Decimal,
    debit_code: str,
    debit_type: str,
    credit_code: str,
    credit_type: str,
    reference_type: str,
    reference_id: str,
    correlation_id: str | None,
) -> UUID:
    """Post one balanced ledger transaction between two named accounts.

    ``debit`` increases its account and ``credit`` decreases it, the convention every
    posting in this service already follows.
    """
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
                reference_id=reference_id,
                correlation_id=correlation_id,
            ),
            LedgerEntry(
                id=uuid4(),
                transaction_id=transaction_id,
                ledger_account_id=credit_account.id,
                amount=amount,
                direction="credit",
                reference_type=reference_type,
                reference_id=reference_id,
                correlation_id=correlation_id,
            ),
        ]
    )
    return transaction_id


def _post_ledger_pair(
    session: Session,
    user_id: UUID,
    asset: str,
    amount: Decimal,
    reference_type: str,
    reference_id: str,
    correlation_id: str | None,
    money_in: bool,
) -> UUID:
    """Write a balanced pair moving funds between the user and the external world.

    An increase to the user's available balance debits their asset account and
    credits the external counter-account; a decrease does the reverse.
    """
    user_code = f"user:{user_id}:{asset}:available"
    external_code = f"system:external:{asset}"
    if money_in:
        debit_code, debit_type, credit_code, credit_type = user_code, "asset", external_code, "equity"
    else:
        debit_code, debit_type, credit_code, credit_type = external_code, "equity", user_code, "asset"
    return _post_entries(
        session,
        asset=asset,
        amount=amount,
        debit_code=debit_code,
        debit_type=debit_type,
        credit_code=credit_code,
        credit_type=credit_type,
        reference_type=reference_type,
        reference_id=reference_id,
        correlation_id=correlation_id,
    )


def _post_hold(
    session: Session,
    user_id: UUID,
    asset: str,
    amount: Decimal,
    *,
    releasing: bool,
    reference_type: str,
    reference_id: str,
    correlation_id: str | None,
) -> UUID:
    """Move funds between a user's own available and locked legs.

    A hold is not a movement of money, so both legs belong to the same user and the
    platform's external position is untouched until a reviewer approves.
    """
    available_code = f"user:{user_id}:{asset}:available"
    locked_code = f"user:{user_id}:{asset}:locked"
    if releasing:
        debit_code, credit_code = available_code, locked_code
    else:
        debit_code, credit_code = locked_code, available_code
    return _post_entries(
        session,
        asset=asset,
        amount=amount,
        debit_code=debit_code,
        debit_type="asset",
        credit_code=credit_code,
        credit_type="asset",
        reference_type=reference_type,
        reference_id=reference_id,
        correlation_id=correlation_id,
    )


def deposit_funds(
    session: Session,
    user_id: UUID,
    asset: str,
    amount: Decimal,
    idempotency_key: str,
    reference: str | None = None,
    correlation_id: str | None = None,
    maximum: Decimal | None = None,
    direction: str = "deposit",
) -> dict:
    """Credit a user's available balance, creating the asset account on demand."""
    if direction not in FUNDING_DIRECTIONS:
        raise WalletError("INVALID_DIRECTION", f"Unsupported funding direction {direction}")
    asset = normalize_asset(asset)
    amount = validate_amount(amount, maximum)

    request_hash = _hash_request(
        {
            "user_id": str(user_id),
            "direction": direction,
            "asset": asset,
            "amount": str(amount),
            "reference": reference,
        }
    )
    scope = f"wallet.{direction}"
    cached = _check_idempotency(session, user_id, scope, idempotency_key, request_hash)
    if cached is not None:
        cached["replayed"] = True
        return cached

    account = _get_or_create_account(session, user_id, asset)
    _get_or_create_balance(session, account.id)

    row = session.execute(
        update(Balance)
        .where(Balance.wallet_account_id == account.id)
        .values(
            available=Balance.available + amount,
            version=Balance.version + 1,
            updated_at=datetime.now(timezone.utc),
        )
        .returning(Balance.available, Balance.locked)
    ).fetchone()
    if row is None:
        raise WalletError("ACCOUNT_NOT_FOUND", "Wallet balance record is missing")

    funding = WalletFundingTransaction(
        id=uuid4(),
        user_id=user_id,
        wallet_account_id=account.id,
        asset=asset,
        direction=direction,
        amount=amount,
        reference=reference,
        status="completed",
        idempotency_key=idempotency_key,
        ledger_transaction_id=uuid4(),
        correlation_id=correlation_id,
    )
    funding.ledger_transaction_id = _post_ledger_pair(
        session,
        user_id=user_id,
        asset=asset,
        amount=amount,
        reference_type=direction,
        reference_id=str(funding.id),
        correlation_id=correlation_id,
        money_in=True,
    )
    session.add(funding)
    record_audit(
        session,
        f"wallet.{direction}",
        actor_user_id=user_id,
        resource_type="wallet_funding_transaction",
        resource_id=funding.id,
        correlation_id=correlation_id,
        metadata={"asset": asset, "amount": str(amount), "status": funding.status, "reference": reference},
    )

    response = _operation_response(funding, account, row.available, row.locked, False, correlation_id)
    _record_idempotency(session, user_id, scope, idempotency_key, request_hash, response)
    return response


def withdraw_funds(
    session: Session,
    user_id: UUID,
    asset: str,
    amount: Decimal,
    idempotency_key: str,
    reference: str | None = None,
    correlation_id: str | None = None,
    maximum: Decimal | None = None,
    approval_threshold: Decimal | None = None,
) -> dict:
    """Debit a user's available balance; never drives the balance negative.

    A withdrawal at or above ``approval_threshold`` is held rather than paid: the
    amount moves from available to locked and the transaction stays ``pending`` until
    an operator approves it. ``None`` disables review, which suits the internal
    service paths because they are already operator-initiated.
    """
    asset = normalize_asset(asset)
    amount = validate_amount(amount, maximum)
    hold_for_review = approval_threshold is not None and amount >= approval_threshold

    request_hash = _hash_request(
        {
            "user_id": str(user_id),
            "direction": "withdrawal",
            "asset": asset,
            "amount": str(amount),
            "reference": reference,
        }
    )
    scope = "wallet.withdrawal"
    cached = _check_idempotency(session, user_id, scope, idempotency_key, request_hash)
    if cached is not None:
        cached["replayed"] = True
        return cached

    account = _require_account(session, user_id, asset)

    values: dict = {
        "available": Balance.available - amount,
        "version": Balance.version + 1,
        "updated_at": datetime.now(timezone.utc),
    }
    if hold_for_review:
        values["locked"] = Balance.locked + amount
    row = session.execute(
        update(Balance)
        .where(
            Balance.wallet_account_id == account.id,
            Balance.available >= amount,
        )
        .values(**values)
        .returning(Balance.available, Balance.locked)
    ).fetchone()
    if row is None:
        raise WalletError("INSUFFICIENT_FUNDS", f"Insufficient available {asset} for withdrawal")

    funding = WalletFundingTransaction(
        id=uuid4(),
        user_id=user_id,
        wallet_account_id=account.id,
        asset=asset,
        direction="withdrawal",
        amount=amount,
        reference=reference,
        status="pending" if hold_for_review else "completed",
        idempotency_key=idempotency_key,
        ledger_transaction_id=uuid4(),
        correlation_id=correlation_id,
    )
    if hold_for_review:
        funding.ledger_transaction_id = _post_hold(
            session,
            user_id,
            asset,
            amount,
            releasing=False,
            reference_type="withdrawal_hold",
            reference_id=str(funding.id),
            correlation_id=correlation_id,
        )
    else:
        funding.ledger_transaction_id = _post_ledger_pair(
            session,
            user_id=user_id,
            asset=asset,
            amount=amount,
            reference_type="withdrawal",
            reference_id=str(funding.id),
            correlation_id=correlation_id,
            money_in=False,
        )
    session.add(funding)
    record_audit(
        session,
        "wallet.withdrawal_held" if hold_for_review else "wallet.withdrawal",
        actor_user_id=user_id,
        resource_type="wallet_funding_transaction",
        resource_id=funding.id,
        correlation_id=correlation_id,
        metadata={"asset": asset, "amount": str(amount), "status": funding.status, "reference": reference},
    )

    response = _operation_response(funding, account, row.available, row.locked, False, correlation_id)
    _record_idempotency(session, user_id, scope, idempotency_key, request_hash, response)
    return response


def list_funding_transactions(
    session: Session,
    user_id: UUID,
    limit: int = 50,
    offset: int = 0,
    asset: str | None = None,
) -> list[WalletFundingTransaction]:
    stmt = select(WalletFundingTransaction).where(WalletFundingTransaction.user_id == user_id)
    if asset:
        stmt = stmt.where(WalletFundingTransaction.asset == normalize_asset(asset))
    stmt = stmt.order_by(WalletFundingTransaction.created_at.desc()).limit(limit).offset(offset)
    return list(session.scalars(stmt))


def list_withdrawals_for_review(
    session: Session,
    status_filter: str | None = "pending",
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Withdrawals waiting on an operator, newest first.

    The user row is joined in because a reviewer judges a request by who made it,
    not by an opaque id.
    """
    stmt = (
        select(WalletFundingTransaction, User)
        .join(User, User.id == WalletFundingTransaction.user_id)
        .where(WalletFundingTransaction.direction == "withdrawal")
        .order_by(WalletFundingTransaction.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if status_filter:
        stmt = stmt.where(WalletFundingTransaction.status == status_filter)
    return [
        {
            "transaction_id": str(funding.id),
            "user_id": str(funding.user_id),
            "username": user.username,
            "email": user.email,
            "asset": funding.asset,
            "amount": str(funding.amount),
            "reference": funding.reference,
            "status": funding.status,
            "correlation_id": funding.correlation_id,
            "created_at": funding.created_at,
            "reviewed_at": funding.reviewed_at,
            "reviewer_note": funding.reviewer_note,
        }
        for funding, user in session.execute(stmt).all()
    ]


def review_withdrawal(
    session: Session,
    transaction_id: UUID,
    reviewer_id: UUID,
    *,
    approve: bool,
    note: str | None = None,
) -> dict:
    """Settle or release a held withdrawal.

    Approval posts the money-out pair and consumes the hold; rejection reverses the
    hold so the funds are spendable again. Either way the row records who decided and
    when, and the decision is audited in the same transaction it describes.
    """
    funding = session.scalar(
        select(WalletFundingTransaction)
        .where(
            WalletFundingTransaction.id == transaction_id,
            WalletFundingTransaction.direction == "withdrawal",
        )
        .with_for_update()
    )
    if funding is None:
        raise WalletError("WITHDRAWAL_NOT_FOUND", "No withdrawal with that identifier")
    if funding.status != "pending":
        raise WalletError("WITHDRAWAL_NOT_PENDING", f"Withdrawal is already {funding.status}")

    values: dict = {
        "locked": Balance.locked - funding.amount,
        "version": Balance.version + 1,
        "updated_at": datetime.now(timezone.utc),
    }
    if not approve:
        values["available"] = Balance.available + funding.amount
    row = session.execute(
        update(Balance)
        .where(
            Balance.wallet_account_id == funding.wallet_account_id,
            Balance.locked >= funding.amount,
        )
        .values(**values)
        .returning(Balance.available, Balance.locked)
    ).fetchone()
    if row is None:
        raise WalletError("BALANCE_INCONSISTENT", "Locked balance no longer covers this withdrawal")

    if approve:
        funding.ledger_transaction_id = _post_entries(
            session,
            asset=funding.asset,
            amount=funding.amount,
            debit_code=f"system:external:{funding.asset}",
            debit_type="equity",
            credit_code=f"user:{funding.user_id}:{funding.asset}:locked",
            credit_type="asset",
            reference_type="withdrawal",
            reference_id=str(funding.id),
            correlation_id=funding.correlation_id,
        )
        funding.status = "completed"
    else:
        _post_hold(
            session,
            funding.user_id,
            funding.asset,
            funding.amount,
            releasing=True,
            reference_type="withdrawal_release",
            reference_id=str(funding.id),
            correlation_id=funding.correlation_id,
        )
        funding.status = "rejected"

    funding.reviewed_by = reviewer_id
    funding.reviewed_at = datetime.now(timezone.utc)
    funding.reviewer_note = note
    record_audit(
        session,
        "wallet.withdrawal_approved" if approve else "wallet.withdrawal_rejected",
        actor_user_id=reviewer_id,
        resource_type="wallet_funding_transaction",
        resource_id=funding.id,
        correlation_id=funding.correlation_id,
        result="success" if approve else "denied",
        metadata={
            "subject_user_id": str(funding.user_id),
            "asset": funding.asset,
            "amount": str(funding.amount),
            "note": note,
        },
    )

    account = session.get(WalletAccount, funding.wallet_account_id)
    if account is None:
        raise WalletError("ACCOUNT_NOT_FOUND", "Funding wallet account record is missing")
    response = _operation_response(funding, account, row.available, row.locked, False, funding.correlation_id)
    # Keep the idempotent replay honest: a client retrying its original request must
    # see the decision, not the pending snapshot it was answered with.
    cached = session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.user_id == funding.user_id,
            IdempotencyKey.scope == "wallet.withdrawal",
            IdempotencyKey.key == funding.idempotency_key,
        )
    )
    if cached is not None:
        cached.response_body = response
    return response
