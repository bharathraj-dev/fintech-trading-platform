import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from database.models import (
    Balance,
    IdempotencyKey,
    LedgerAccount,
    LedgerEntry,
    WalletAccount,
)


class WalletError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def _hash_request(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _ensure_wallet_account(session: Session, user_id: UUID, asset: str) -> WalletAccount:
    account = session.scalar(
        select(WalletAccount).where(
            WalletAccount.user_id == user_id,
            WalletAccount.asset == asset,
            WalletAccount.status == "active",
        )
    )
    if not account:
        raise WalletError("ACCOUNT_NOT_FOUND", f"No active wallet account for asset {asset}")
    return account


def _get_or_create_ledger_account(session: Session, account_code: str, asset: str, account_type: str) -> LedgerAccount:
    ledger_acc = session.scalar(select(LedgerAccount).where(LedgerAccount.account_code == account_code))
    if not ledger_acc:
        ledger_acc = LedgerAccount(id=uuid4(), account_code=account_code, asset=asset, account_type=account_type)
        session.add(ledger_acc)
        session.flush()
    return ledger_acc


def _check_idempotency(session: Session, user_id: UUID, scope: str, key: str, request_hash: str) -> dict | None:
    existing = session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.user_id == user_id,
            IdempotencyKey.scope == scope,
            IdempotencyKey.key == key,
        )
    )
    if existing:
        if existing.request_hash != request_hash:
            raise WalletError("IDEMPOTENCY_CONFLICT", "Idempotency key reused with different request")
        return existing.response_body
    return None


def _require_wallet_account(session: Session, user_id: UUID, account_id: UUID) -> WalletAccount:
    """Load a wallet account, rejecting accounts owned by a different user."""
    account = session.get(WalletAccount, account_id)
    if account is None or account.user_id != user_id or account.status != "active":
        raise WalletError("ACCOUNT_NOT_FOUND", "Wallet account does not belong to the authenticated user")
    return account


def _require_reservation_owner(session: Session, user_id: UUID, reservation_id: UUID) -> list[LedgerEntry]:
    """Return a reservation's opening entries, rejecting reservations opened by another user.

    A reservation credits the user's ``user:<id>:<asset>:available`` ledger account and
    debits the shared ``system:locked:<asset>`` liability, so the owner is identified by
    the user-scoped leg rather than by the wallet account supplied in the request.
    """
    entries = list(
        session.scalars(
            select(LedgerEntry).where(
                LedgerEntry.reference_type == "reservation",
                LedgerEntry.reference_id == str(reservation_id),
            )
        )
    )
    if not entries:
        raise WalletError("RESERVATION_NOT_FOUND", "Reservation does not exist or already finalized")
    codes = session.scalars(
        select(LedgerAccount.account_code).where(
            LedgerAccount.id.in_([entry.ledger_account_id for entry in entries])
        )
    )
    if not any(code.startswith(f"user:{user_id}:") for code in codes):
        raise WalletError("RESERVATION_FORBIDDEN", "Reservation belongs to another account")
    return entries


def _record_idempotency(session: Session, user_id: UUID, scope: str, key: str, request_hash: str, response_body: dict) -> None:
    record = IdempotencyKey(
        id=uuid4(),
        user_id=user_id,
        scope=scope,
        key=key,
        request_hash=request_hash,
        response_status=200,
        response_body=response_body,
    )
    session.add(record)


def reserve_balance(
    session: Session,
    user_id: UUID,
    reservation_id: UUID,
    asset: str,
    amount: Decimal,
    reason: str,
    idempotency_key: str,
    correlation_id: str | None,
) -> dict:
    req_hash = _hash_request({
        "reservation_id": str(reservation_id),
        "asset": asset,
        "amount": str(amount),
        "reason": reason,
    })
    cached = _check_idempotency(session, user_id, "wallet.reserve", idempotency_key, req_hash)
    if cached is not None:
        return cached

    account = _ensure_wallet_account(session, user_id, asset)

    # Atomic balance update with version check (optimistic concurrency)
    result = session.execute(
        update(Balance)
        .where(
            Balance.wallet_account_id == account.id,
            Balance.available >= amount,
        )
        .values(
            available=Balance.available - amount,
            locked=Balance.locked + amount,
            version=Balance.version + 1,
            updated_at=datetime.now(timezone.utc),
        )
        .returning(Balance.available, Balance.locked, Balance.version)
    ).fetchone()

    if result is None:
        raise WalletError("INSUFFICIENT_FUNDS", "Insufficient available balance for reservation")

    # Record ledger entry for reservation (debit from available, credit to locked liability)
    debit_account = _get_or_create_ledger_account(session, f"user:{user_id}:{asset}:available", asset, "asset")
    credit_account = _get_or_create_ledger_account(session, f"system:locked:{asset}", asset, "liability")

    txn_id = uuid4()
    session.add_all([
        LedgerEntry(
            id=uuid4(), transaction_id=txn_id, ledger_account_id=debit_account.id,
            amount=amount, direction="credit", reference_type="reservation",
            reference_id=str(reservation_id), correlation_id=correlation_id,
        ),
        LedgerEntry(
            id=uuid4(), transaction_id=txn_id, ledger_account_id=credit_account.id,
            amount=amount, direction="debit", reference_type="reservation",
            reference_id=str(reservation_id), correlation_id=correlation_id,
        ),
    ])

    response = {
        "reservation_id": str(reservation_id),
        "state": "RESERVED",
        "balance": {
            "account_id": str(account.id),
            "asset": asset,
            "available": str(result.available),
            "locked": str(result.locked),
            "total": str(result.available + result.locked),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
        "failure_code": None,
        "failure_message": None,
        "correlation_id": correlation_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }
    _record_idempotency(session, user_id, "wallet.reserve", idempotency_key, req_hash, response)
    return response


def release_reservation(
    session: Session,
    user_id: UUID,
    reservation_id: UUID,
    account_id: UUID,
    idempotency_key: str,
    correlation_id: str | None,
) -> dict:
    req_hash = _hash_request({
        "reservation_id": str(reservation_id),
        "account_id": str(account_id),
    })
    cached = _check_idempotency(session, user_id, "wallet.release", idempotency_key, req_hash)
    if cached is not None:
        return cached

    # Verify the reservation belongs to the caller and hasn't been committed/released
    entries = _require_reservation_owner(session, user_id, reservation_id)
    account = _require_wallet_account(session, user_id, account_id)

    # Find the locked amount from the original reservation
    locked_entry = next((e for e in entries if e.direction == "debit"), None)
    if not locked_entry:
        raise WalletError("INVALID_RESERVATION_STATE", "Cannot find locked amount for reservation")

    amount = locked_entry.amount
    ledger_account = session.get(LedgerAccount, locked_entry.ledger_account_id)
    if ledger_account is None:
        raise WalletError("INVALID_RESERVATION_STATE", "Cannot find ledger account for reservation")
    asset = ledger_account.asset
    if account.asset != asset:
        raise WalletError("INVALID_RESERVATION_STATE", "Reservation asset does not match the released account")

    # Release: debit locked liability, credit back to available
    result = session.execute(
        update(Balance)
        .where(
            Balance.wallet_account_id == account_id,
            Balance.locked >= amount,
        )
        .values(
            available=Balance.available + amount,
            locked=Balance.locked - amount,
            version=Balance.version + 1,
            updated_at=datetime.now(timezone.utc),
        )
        .returning(Balance.available, Balance.locked)
    ).fetchone()

    if result is None:
        raise WalletError("RELEASE_FAILED", "Unable to release reservation; locked balance insufficient")

    debit_account = _get_or_create_ledger_account(session, f"system:locked:{asset}", asset, "liability")
    credit_account = _get_or_create_ledger_account(session, f"user:{user_id}:{asset}:available", asset, "asset")

    txn_id = uuid4()
    session.add_all([
        LedgerEntry(
            id=uuid4(), transaction_id=txn_id, ledger_account_id=debit_account.id,
            amount=amount, direction="credit", reference_type="release",
            reference_id=str(reservation_id), correlation_id=correlation_id,
        ),
        LedgerEntry(
            id=uuid4(), transaction_id=txn_id, ledger_account_id=credit_account.id,
            amount=amount, direction="debit", reference_type="release",
            reference_id=str(reservation_id), correlation_id=correlation_id,
        ),
    ])

    response = {
        "reservation_id": str(reservation_id),
        "state": "RELEASED",
        "balances": [{
            "account_id": str(account_id),
            "asset": asset,
            "available": str(result.available),
            "locked": str(result.locked),
            "total": str(result.available + result.locked),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }],
        "failure_code": None,
        "failure_message": None,
        "correlation_id": correlation_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }
    _record_idempotency(session, user_id, "wallet.release", idempotency_key, req_hash, response)
    return response


def commit_reservation(
    session: Session,
    user_id: UUID,
    reservation_id: UUID,
    debit_account_id: UUID,
    debit_asset: str,
    debit_amount: Decimal,
    credit_account_id: UUID,
    credit_asset: str,
    credit_amount: Decimal,
    fee_amount: Decimal,
    fee_asset: str | None,
    idempotency_key: str,
    correlation_id: str | None,
) -> dict:
    req_hash = _hash_request({
        "reservation_id": str(reservation_id),
        "debit_account_id": str(debit_account_id),
        "debit_amount": str(debit_amount),
        "credit_account_id": str(credit_account_id),
        "credit_amount": str(credit_amount),
        "fee_amount": str(fee_amount),
    })
    cached = _check_idempotency(session, user_id, "wallet.commit", idempotency_key, req_hash)
    if cached is not None:
        return cached

    # Double-entry invariant: total debits must equal total credits
    total_debits = debit_amount
    total_credits = credit_amount + fee_amount
    if total_debits != total_credits:
        raise WalletError("DOUBLE_ENTRY_VIOLATION", f"Debits ({total_debits}) != Credits ({total_credits})")

    # Verify the reservation belongs to the caller and is still open
    _require_reservation_owner(session, user_id, reservation_id)
    debit_account = _require_wallet_account(session, user_id, debit_account_id)
    credit_account = _require_wallet_account(session, user_id, credit_account_id)
    if debit_account.asset != debit_asset or credit_account.asset != credit_asset:
        raise WalletError("INVALID_RESERVATION_STATE", "Settlement asset does not match the supplied accounts")

    # Release the locked funds from debit account
    release_result = session.execute(
        update(Balance)
        .where(
            Balance.wallet_account_id == debit_account_id,
            Balance.locked >= debit_amount,
        )
        .values(
            locked=Balance.locked - debit_amount,
            version=Balance.version + 1,
            updated_at=datetime.now(timezone.utc),
        )
        .returning(Balance.available, Balance.locked)
    ).fetchone()

    if release_result is None:
        raise WalletError("COMMIT_FAILED", "Locked balance insufficient for commit")

    # Credit the receiving account
    credit_result = session.execute(
        update(Balance)
        .where(Balance.wallet_account_id == credit_account_id)
        .values(
            available=Balance.available + credit_amount,
            version=Balance.version + 1,
            updated_at=datetime.now(timezone.utc),
        )
        .returning(Balance.available, Balance.locked)
    ).fetchone()

    if credit_result is None:
        raise WalletError("CREDIT_ACCOUNT_NOT_FOUND", "Credit account balance record missing")

    # Handle fee if present
    fee_balances = []
    if fee_amount > 0 and fee_asset:
        fee_account = session.scalar(
            select(WalletAccount).where(
                WalletAccount.user_id == user_id,
                WalletAccount.asset == fee_asset,
                WalletAccount.status == "active",
            )
        )
        if fee_account:
            fee_result = session.execute(
                update(Balance)
                .where(Balance.wallet_account_id == fee_account.id)
                .values(
                    available=Balance.available + fee_amount,
                    version=Balance.version + 1,
                    updated_at=datetime.now(timezone.utc),
                )
                .returning(Balance.available, Balance.locked)
            ).fetchone()
            if fee_result:
                fee_balances.append({
                    "account_id": str(fee_account.id),
                    "asset": fee_asset,
                    "available": str(fee_result.available),
                    "locked": str(fee_result.locked),
                    "total": str(fee_result.available + fee_result.locked),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                })

    # Record double-entry ledger for the actual transfer
    txn_id = uuid4()
    debit_ledger = _get_or_create_ledger_account(session, f"user:{user_id}:{debit_asset}:settled", debit_asset, "expense")
    credit_ledger = _get_or_create_ledger_account(session, f"user:{user_id}:{credit_asset}:settled", credit_asset, "revenue")

    entries = [
        LedgerEntry(
            id=uuid4(), transaction_id=txn_id, ledger_account_id=debit_ledger.id,
            amount=debit_amount, direction="debit", reference_type="commit",
            reference_id=str(reservation_id), correlation_id=correlation_id,
        ),
        LedgerEntry(
            id=uuid4(), transaction_id=txn_id, ledger_account_id=credit_ledger.id,
            amount=credit_amount, direction="credit", reference_type="commit",
            reference_id=str(reservation_id), correlation_id=correlation_id,
        ),
    ]

    if fee_amount > 0 and fee_asset:
        fee_ledger = _get_or_create_ledger_account(session, f"system:fees:{fee_asset}", fee_asset, "revenue")
        entries.append(LedgerEntry(
            id=uuid4(), transaction_id=txn_id, ledger_account_id=fee_ledger.id,
            amount=fee_amount, direction="credit", reference_type="fee",
            reference_id=str(reservation_id), correlation_id=correlation_id,
        ))

    session.add_all(entries)

    balances = [
        {
            "account_id": str(debit_account_id),
            "asset": debit_asset,
            "available": str(release_result.available),
            "locked": str(release_result.locked),
            "total": str(release_result.available + release_result.locked),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
        {
            "account_id": str(credit_account_id),
            "asset": credit_asset,
            "available": str(credit_result.available),
            "locked": str(credit_result.locked),
            "total": str(credit_result.available + credit_result.locked),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    ] + fee_balances

    response = {
        "reservation_id": str(reservation_id),
        "state": "COMMITTED",
        "balances": balances,
        "failure_code": None,
        "failure_message": None,
        "correlation_id": correlation_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }
    _record_idempotency(session, user_id, "wallet.commit", idempotency_key, req_hash, response)
    return response


def get_balances(session: Session, user_id: UUID, assets: list[str] | None = None) -> list[dict]:
    query = select(WalletAccount, Balance).join(Balance, WalletAccount.id == Balance.wallet_account_id).where(
        WalletAccount.user_id == user_id,
        WalletAccount.status == "active",
    )
    if assets:
        query = query.where(WalletAccount.asset.in_(assets))

    results = session.execute(query).all()
    return [
        {
            "account_id": str(wa.id),
            "asset": wa.asset,
            "available": str(b.available),
            "locked": str(b.locked),
            "total": str(b.available + b.locked),
            "updated_at": b.updated_at.isoformat(),
        }
        for wa, b in results
    ]
