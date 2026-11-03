from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PostgreSQLUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


MONEY = Numeric(24, 8, asdecimal=True)


class Base(DeclarativeBase):
    type_annotation_map = {Decimal: MONEY, dict[str, Any]: JSONB}


class User(Base):
    __tablename__ = "users"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    display_name: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="active")
    role: Mapped[str] = mapped_column(String(24), nullable=False, server_default="trader")
    kyc_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="unverified")
    kyc_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL means the address was never proven. Registration does not block on it;
    # the flag exists so a password reset can be sent only to a verified mailbox.
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        CheckConstraint("status IN ('active', 'suspended', 'closed')", name="ck_users_status"),
        CheckConstraint("role IN ('trader', 'admin')", name="ck_users_role"),
        CheckConstraint(
            "kyc_status IN ('unverified', 'pending', 'verified', 'rejected')",
            name="ck_users_kyc_status",
        ),
    )


class UserCredential(Base):
    __tablename__ = "user_credentials"
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (CheckConstraint("failed_attempts >= 0", name="ck_user_credentials_failed_attempts"),)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (Index("ix_auth_sessions_user_id", "user_id"), CheckConstraint("expires_at > issued_at", name="ck_auth_sessions_expiry"))


class AuthRefreshToken(Base):
    """One rotating refresh credential per session.

    Only the digest is stored: the plaintext is returned to the client once and
    never leaves it. A token that is presented twice is either a retry (the
    replacement is still the only live token) or a stolen copy, so a replay
    revokes the whole `session_id` family rather than answering with a new one.
    """

    __tablename__ = "auth_refresh_tokens"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    session_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("auth_sessions.id", ondelete="CASCADE"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    __table_args__ = (
        CheckConstraint("expires_at > issued_at", name="ck_auth_refresh_tokens_expiry"),
        Index("ix_auth_refresh_tokens_user", "user_id"),
        Index("ix_auth_refresh_tokens_session", "session_id"),
    )


class AuthActionToken(Base):
    """A single-use token for password reset or email verification.

    Same rule as the refresh token: the row holds a digest, so a leaked backup
    cannot be turned into working reset links. Consumption is a timestamp rather
    than a delete so a replay can be told apart from an unknown token.
    """

    __tablename__ = "auth_action_tokens"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    purpose: Mapped[str] = mapped_column(String(24), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('password_reset', 'email_verification')",
            name="ck_auth_action_tokens_purpose",
        ),
        Index("ix_auth_action_tokens_user_purpose", "user_id", "purpose"),
    )


class UserKycSubmission(Base):
    __tablename__ = "user_kyc_submissions"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    legal_name: Mapped[str] = mapped_column(String(160), nullable=False)
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=False)
    country: Mapped[str] = mapped_column(String(2), nullable=False)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False)
    document_number: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="pending")
    reviewer_note: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        Index("ix_user_kyc_submissions_user", "user_id", "submitted_at"),
        CheckConstraint("status IN ('pending', 'verified', 'rejected')", name="ck_user_kyc_submissions_status"),
    )


class Instrument(Base):
    __tablename__ = "instruments"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    base_asset: Mapped[str] = mapped_column(String(16), nullable=False)
    quote_asset: Mapped[str] = mapped_column(String(16), nullable=False)
    venue: Mapped[str] = mapped_column(String(64), nullable=False)
    price_increment: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    quantity_increment: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    minimum_order_quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    maximum_order_quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="active")
    allow_short: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        CheckConstraint("price_increment > 0", name="ck_instruments_price_increment"),
        CheckConstraint("quantity_increment > 0", name="ck_instruments_quantity_increment"),
        CheckConstraint("minimum_order_quantity > 0", name="ck_instruments_min_quantity"),
        CheckConstraint("maximum_order_quantity >= minimum_order_quantity", name="ck_instruments_max_quantity"),
        CheckConstraint("status IN ('active', 'halted', 'suspended', 'delisted')", name="ck_instruments_status"),
    )


class MarketState(Base):
    __tablename__ = "market_states"
    instrument_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("instruments.id", ondelete="CASCADE"), primary_key=True)
    sequence: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    last_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (CheckConstraint("sequence >= 0", name="ck_market_states_sequence"), CheckConstraint("last_price > 0", name="ck_market_states_last_price"))


class MarketTick(Base):
    __tablename__ = "market_ticks"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    instrument_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False)
    sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bid_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    ask_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    last_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    bid_quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    ask_quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    last_quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    volume_24h: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    high_24h: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    low_24h: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    __table_args__ = (
        UniqueConstraint("instrument_id", "sequence", name="uq_market_ticks_instrument_sequence"),
        Index("ix_market_ticks_instrument_time", "instrument_id", "event_time"),
        CheckConstraint("sequence > 0", name="ck_market_ticks_sequence"),
        CheckConstraint("bid_price > 0 AND ask_price >= bid_price AND last_price > 0", name="ck_market_ticks_prices"),
        CheckConstraint("bid_quantity > 0 AND ask_quantity > 0 AND last_quantity > 0", name="ck_market_ticks_quantities"),
    )


class MarketCandle(Base):
    __tablename__ = "market_candles"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    instrument_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False)
    interval: Mapped[str] = mapped_column(String(4), nullable=False)
    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    close_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    high_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    low_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    close_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    volume: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0")
    tick_count: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    __table_args__ = (
        UniqueConstraint("instrument_id", "interval", "open_time", name="uq_market_candles_instrument_interval_open"),
        Index("ix_market_candles_lookup", "instrument_id", "interval", "open_time"),
        CheckConstraint("interval IN ('1m', '5m', '1h', '1d')", name="ck_market_candles_interval"),
        CheckConstraint("close_time > open_time", name="ck_market_candles_window"),
        CheckConstraint("high_price >= open_price AND high_price >= close_price", name="ck_market_candles_high"),
        CheckConstraint("low_price <= open_price AND low_price <= close_price", name="ck_market_candles_low"),
        CheckConstraint("volume >= 0 AND tick_count >= 0", name="ck_market_candles_volume"),
    )


class WalletAccount(Base):
    __tablename__ = "wallet_accounts"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    asset: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (UniqueConstraint("user_id", "asset", name="uq_wallet_accounts_user_asset"),)


class Balance(Base):
    __tablename__ = "balances"
    wallet_account_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("wallet_accounts.id", ondelete="CASCADE"), primary_key=True)
    available: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0")
    locked: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        CheckConstraint("available >= 0", name="ck_balances_available"),
        CheckConstraint("locked >= 0", name="ck_balances_locked"),
        CheckConstraint("version >= 0", name="ck_balances_version"),
    )


class WalletReservation(Base):
    __tablename__ = "wallet_reservations"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False, unique=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    wallet_account_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("wallet_accounts.id"), nullable=False)
    side: Mapped[str | None] = mapped_column(String(8))
    base_asset: Mapped[str | None] = mapped_column(String(16))
    quote_asset: Mapped[str | None] = mapped_column(String(16))
    reservation_price: Mapped[Decimal | None] = mapped_column(MONEY)
    original_quantity: Mapped[Decimal | None] = mapped_column(MONEY)
    remaining_quantity: Mapped[Decimal | None] = mapped_column(MONEY)
    original_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    remaining_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_wallet_reservations_user_idempotency"),
        CheckConstraint("side IS NULL OR side IN ('buy', 'sell')", name="ck_wallet_reservations_side"),
        CheckConstraint("side IS NULL OR (side = 'buy' AND reservation_price > 0) OR (side = 'sell' AND reservation_price IS NULL)", name="ck_wallet_reservations_price"),
        CheckConstraint("(original_quantity IS NULL AND remaining_quantity IS NULL) OR (original_quantity > 0 AND remaining_quantity >= 0 AND remaining_quantity <= original_quantity)", name="ck_wallet_reservations_quantities"),
        CheckConstraint("state IN ('reserved', 'partially_consumed', 'consumed', 'released')", name="ck_wallet_reservations_state"),
        CheckConstraint("original_amount > 0 AND remaining_amount >= 0 AND remaining_amount <= original_amount", name="ck_wallet_reservations_amounts"),
    )


class WalletReservationConsumption(Base):
    __tablename__ = "wallet_reservation_consumptions"
    execution_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    reservation_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("wallet_reservations.id"), nullable=False)
    executed_quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    consumed_reserved_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    settled_quote_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        CheckConstraint("executed_quantity > 0", name="ck_wallet_consumptions_quantity"),
        CheckConstraint("consumed_reserved_amount > 0 AND settled_quote_amount >= 0", name="ck_wallet_consumptions_amounts"),
    )


class WalletFundingTransaction(Base):
    __tablename__ = "wallet_funding_transactions"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    wallet_account_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("wallet_accounts.id"), nullable=False)
    asset: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    reference: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="completed")
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    ledger_transaction_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(128))
    reviewed_by: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewer_note: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_wallet_funding_user_idempotency"),
        CheckConstraint(
            "direction IN ('deposit', 'withdrawal', 'admin_credit')",
            name="ck_wallet_funding_direction",
        ),
        CheckConstraint("amount > 0", name="ck_wallet_funding_amount"),
        CheckConstraint(
            "status IN ('pending', 'completed', 'rejected', 'failed')",
            name="ck_wallet_funding_status",
        ),
        Index("ix_wallet_funding_user_time", "user_id", "created_at"),
        Index("ix_wallet_funding_status_time", "status", "created_at"),
    )


class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    account_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    asset: Mapped[str] = mapped_column(String(16), nullable=False)
    account_type: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    transaction_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    ledger_account_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("ledger_accounts.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reference_id: Mapped[str] = mapped_column(String(128), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (CheckConstraint("amount > 0", name="ck_ledger_entries_amount"), CheckConstraint("direction IN ('debit', 'credit')", name="ck_ledger_entries_direction"), Index("ix_ledger_entries_transaction_id", "transaction_id"))


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    instrument_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("instruments.id"), nullable=False)
    client_order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), nullable=False)
    time_in_force: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    limit_price: Mapped[Decimal | None] = mapped_column(MONEY)
    stop_price: Mapped[Decimal | None] = mapped_column(MONEY)
    price_protection_price: Mapped[Decimal | None] = mapped_column(MONEY)
    risk_decision_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("risk_decisions.id"), unique=True)
    wallet_reservation_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    # An amend is a new order that points at the one it replaced, so the fills and
    # the audit trail of the original stay attached to the original.
    replaces_order_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("orders.id"))
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    correlation_id: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        UniqueConstraint("user_id", "client_order_id", name="uq_orders_user_client_order"),
        CheckConstraint("quantity > 0", name="ck_orders_quantity"),
        CheckConstraint("revision >= 1", name="ck_orders_revision"),
    )


class Execution(Base):
    __tablename__ = "executions"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("orders.id"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    fee: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0")
    fee_asset: Mapped[str | None] = mapped_column(String(16))
    match_sequence: Mapped[Decimal] = mapped_column(Numeric(20, 0, asdecimal=True), nullable=False)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_executions_quantity"),
        CheckConstraint("price > 0", name="ck_executions_price"),
        CheckConstraint("fee >= 0", name="ck_executions_fee"),
        CheckConstraint("match_sequence >= 1 AND match_sequence <= 18446744073709551615", name="ck_executions_match_sequence_uint64"),
        UniqueConstraint("order_id", "match_sequence", name="uq_executions_order_sequence"),
    )


class MatchingSequence(Base):
    __tablename__ = "matching_sequences"
    instrument_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    next_priority_sequence: Mapped[Decimal] = mapped_column(Numeric(20, 0, asdecimal=True), nullable=False, server_default="0")
    __table_args__ = (CheckConstraint("next_priority_sequence >= 0 AND next_priority_sequence <= 18446744073709551615", name="ck_matching_sequence_uint64"),)


class MatchingOrder(Base):
    __tablename__ = "matching_orders"
    order_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    client_order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    instrument_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), nullable=False)
    time_in_force: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    remaining_quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    limit_price: Mapped[Decimal | None] = mapped_column(MONEY)
    stop_price: Mapped[Decimal | None] = mapped_column(MONEY)
    price_protection_price: Mapped[Decimal | None] = mapped_column(MONEY)
    priority_sequence: Mapped[Decimal] = mapped_column(Numeric(20, 0, asdecimal=True), nullable=False)
    server_received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64))
    __table_args__ = (
        UniqueConstraint("account_id", "client_order_id", name="uq_matching_orders_account_client"),
        UniqueConstraint("instrument_id", "priority_sequence", name="uq_matching_orders_instrument_priority"),
        CheckConstraint("side IN ('buy', 'sell')", name="ck_matching_orders_side"),
        CheckConstraint("order_type IN ('market', 'limit', 'stop_limit')", name="ck_matching_orders_type"),
        CheckConstraint("time_in_force IN ('gtc', 'ioc', 'fok', 'day')", name="ck_matching_orders_tif"),
        CheckConstraint("quantity > 0 AND remaining_quantity >= 0 AND remaining_quantity <= quantity", name="ck_matching_orders_quantity"),
        CheckConstraint("priority_sequence >= 1 AND priority_sequence <= 18446744073709551615", name="ck_matching_orders_priority_uint64"),
        Index("ix_matching_orders_book", "instrument_id", "side", "state", "priority_sequence"),
    )


class MatchingExecutionEvent(Base):
    __tablename__ = "matching_execution_events"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    event_sequence: Mapped[Decimal] = mapped_column(Numeric(20, 0, asdecimal=True), nullable=False)
    match_sequence: Mapped[Decimal | None] = mapped_column(Numeric(20, 0, asdecimal=True))
    execution_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        UniqueConstraint("order_id", "event_sequence", name="uq_matching_events_order_sequence"),
        CheckConstraint("event_sequence >= 1 AND event_sequence <= 18446744073709551615", name="ck_matching_events_sequence_uint64"),
        CheckConstraint("event_type IN ('status', 'fill')", name="ck_matching_events_type"),
        Index("ix_matching_events_order_sequence", "order_id", "event_sequence"),
    )


class MatchingCancelRequest(Base):
    __tablename__ = "matching_cancel_requests"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("matching_orders.order_id", ondelete="CASCADE"), nullable=False)
    account_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_body: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        UniqueConstraint("order_id", "account_id", "idempotency_key", name="uq_matching_cancel_request_key"),
    )


class Position(Base):
    __tablename__ = "positions"
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    instrument_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("instruments.id"), primary_key=True)
    quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0")
    average_entry_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0")
    realized_pnl: Mapped[Decimal] = mapped_column(MONEY, nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PortfolioAppliedExecution(Base):
    __tablename__ = "portfolio_applied_executions"
    execution_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    instrument_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class SettlementRecord(Base):
    """One row per fill execution awaiting money and position settlement.

    The matching engine writes fills as events, but nothing moves funds or
    inventory on the strength of an event alone. This table is the work queue
    between the two: a row is inserted per `fill` event, and the settlement
    worker clears it once the wallet reservation is consumed and the execution
    is applied to the portfolio. Both downstream steps are idempotent on the
    execution id, so a retry is always safe.
    """

    __tablename__ = "settlement_records"
    execution_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("executions.id", ondelete="CASCADE"), primary_key=True)
    order_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    event_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("matching_execution_events.id", ondelete="CASCADE"), nullable=False, unique=True)
    reservation_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        CheckConstraint("state IN ('pending', 'settled', 'failed')", name="ck_settlement_records_state"),
        CheckConstraint("attempts >= 0", name="ck_settlement_records_attempts"),
        Index("ix_settlement_records_queue", "state", "next_attempt_at", "executed_at"),
    )


class PortfolioRiskState(Base):
    __tablename__ = "portfolio_risk_states"
    account_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    high_water_equity: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class RiskDecision(Base):
    __tablename__ = "risk_decisions"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    order_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("orders.id"))
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class RiskPolicy(Base):
    __tablename__ = "risk_policies"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    instrument_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False)
    maximum_leverage: Mapped[Decimal] = mapped_column(Numeric(24, 4, asdecimal=True), nullable=False)
    maximum_drawdown: Mapped[Decimal] = mapped_column(Numeric(24, 4, asdecimal=True), nullable=False)
    maximum_position_value: Mapped[Decimal] = mapped_column(Numeric(24, 4, asdecimal=True), nullable=False)
    maximum_order_value: Mapped[Decimal] = mapped_column(Numeric(24, 4, asdecimal=True), nullable=False)
    trading_enabled: Mapped[bool] = mapped_column(nullable=False, server_default="true")
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (
        UniqueConstraint("user_id", "instrument_id", "policy_version", name="uq_risk_policies_user_instrument_version"),
        Index("ix_risk_policies_effective", "user_id", "instrument_id", "effective_at", "expires_at"),
        CheckConstraint("maximum_leverage > 0", name="ck_risk_policies_maximum_leverage"),
        CheckConstraint("maximum_drawdown >= 0", name="ck_risk_policies_maximum_drawdown"),
        CheckConstraint("maximum_position_value > 0", name="ck_risk_policies_maximum_position_value"),
        CheckConstraint("maximum_order_value > 0", name="ck_risk_policies_maximum_order_value"),
        CheckConstraint("expires_at IS NULL OR expires_at > effective_at", name="ck_risk_policies_expiry"),
    )


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    response_status: Mapped[int | None] = mapped_column(Integer)
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    __table_args__ = (UniqueConstraint("user_id", "scope", "key", name="uq_idempotency_user_scope_key"),)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True), ForeignKey("users.id"))
    resource_type: Mapped[str | None] = mapped_column(String(64))
    resource_id: Mapped[str | None] = mapped_column(String(128))
    correlation_id: Mapped[str | None] = mapped_column(String(128))
    result: Mapped[str] = mapped_column(String(24), nullable=False)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())