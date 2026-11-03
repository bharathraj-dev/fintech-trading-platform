import os
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from database.config import DatabaseSettings
from database.health import check_database_health
from database.models import Base, MONEY
from database.session import create_database_engine


def test_database_settings_require_postgresql() -> None:
    settings = DatabaseSettings(database_url="postgresql+psycopg://user:password@localhost/db")
    assert settings.database_url.startswith("postgresql+psycopg://")
    with pytest.raises(ValueError):
        DatabaseSettings(database_url="sqlite:///not-supported.db")


def test_metadata_contains_phase_3a_tables() -> None:
    expected = {
        "users",
        "user_credentials",
        "auth_sessions",
        "instruments",
        "market_states",
        "market_ticks",
        "market_candles",
        "wallet_reservations",
        "wallet_reservation_consumptions",
        "wallet_accounts",
        "balances",
        "ledger_accounts",
        "ledger_entries",
        "orders",
        "executions",
        "matching_sequences",
        "matching_orders",
        "matching_execution_events",
        "matching_cancel_requests",
        "positions",
        "portfolio_applied_executions",
        "settlement_records",
        "portfolio_risk_states",
        "risk_decisions",
        "risk_policies",
        "idempotency_keys",
        "audit_events",
        "user_kyc_submissions",
        "wallet_funding_transactions",
        "auth_action_tokens",
        "auth_refresh_tokens",
    }
    assert set(Base.metadata.tables) == expected
    assert MONEY.precision == 24
    assert MONEY.scale == 8


def database_url() -> str | None:
    return os.environ.get("DATABASE_TEST_URL")


@pytest.fixture(scope="module")
def database_engine():
    url = database_url()
    if not url:
        pytest.skip("DATABASE_TEST_URL is required for PostgreSQL integration tests")
    engine = create_database_engine(DatabaseSettings(database_url=url))
    yield engine
    engine.dispose()


def test_database_health(database_engine) -> None:
    with Session(database_engine) as session:
        result = check_database_health(session)
    assert result.status == "healthy"


def test_migrated_tables_and_numeric_precision(database_engine) -> None:
    inspector = inspect(database_engine)
    assert set(inspector.get_table_names()) >= set(Base.metadata.tables) | {"alembic_version"}
    numeric_columns = database_engine.connect().execute(
        text(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_schema = 'public' AND data_type = 'numeric' "
            "AND numeric_precision = 24 AND numeric_scale = 8"
        )
    ).scalar_one()
    assert numeric_columns >= 16


def test_constraint_violation_rolls_back_transaction(database_engine) -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000001")
    with database_engine.begin() as connection:
        connection.execute(text("DELETE FROM users WHERE id = :user_id"), {"user_id": user_id})
        connection.execute(text("INSERT INTO users (id, email, username) VALUES (:user_id, :email, :username)"), {"user_id": user_id, "email": "rollback-test@example.invalid", "username": "rollback_test"})
    with pytest.raises(IntegrityError):
        with database_engine.begin() as connection:
            connection.execute(text("INSERT INTO users (id, email, username) VALUES (:user_id, :email, :username)"), {"user_id": UUID("00000000-0000-0000-0000-000000000002"), "email": "rollback-test@example.invalid", "username": "rollback_test_2"})
    with database_engine.begin() as connection:
        count = connection.execute(text("SELECT count(*) FROM users WHERE email = :email"), {"email": "rollback-test@example.invalid"}).scalar_one()
        assert count == 1
        connection.execute(text("DELETE FROM users WHERE id = :user_id"), {"user_id": user_id})


def test_financial_values_round_trip_as_decimal(database_engine) -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000003")
    account_id = UUID("00000000-0000-0000-0000-000000000004")
    with database_engine.begin() as connection:
        connection.execute(text("INSERT INTO users (id, email, username) VALUES (:user_id, :email, :username)"), {"user_id": user_id, "email": "decimal-test@example.invalid", "username": "decimal_test"})
        connection.execute(text("INSERT INTO wallet_accounts (id, user_id, asset) VALUES (:account_id, :user_id, 'SIM')"), {"account_id": account_id, "user_id": user_id})
        connection.execute(text("INSERT INTO balances (wallet_account_id, available) VALUES (:account_id, :amount)"), {"account_id": account_id, "amount": Decimal("123.45678901")})
        value = connection.execute(text("SELECT available FROM balances WHERE wallet_account_id = :account_id"), {"account_id": account_id}).scalar_one()
        assert value == Decimal("123.45678901")
        connection.execute(text("DELETE FROM balances WHERE wallet_account_id = :account_id"), {"account_id": account_id})
        connection.execute(text("DELETE FROM wallet_accounts WHERE id = :account_id"), {"account_id": account_id})
        connection.execute(text("DELETE FROM users WHERE id = :user_id"), {"user_id": user_id})


def test_ledger_entries_are_append_only(database_engine) -> None:
    transaction_id = UUID("00000000-0000-0000-0000-000000000005")
    account_id = UUID("00000000-0000-0000-0000-000000000006")
    entry_id = UUID("00000000-0000-0000-0000-000000000007")
    with Session(database_engine) as session:
        try:
            with session.begin():
                session.execute(
                    text("INSERT INTO ledger_accounts (id, account_code, asset, account_type) VALUES (:id, :code, 'SIM', 'asset')"),
                    {"id": account_id, "code": "test_append_only_account"},
                )
                session.execute(
                    text("INSERT INTO ledger_entries (id, transaction_id, ledger_account_id, amount, direction, reference_type, reference_id) VALUES (:id, :transaction_id, :account_id, 1.00000000, 'debit', 'test', 'append-only')"),
                    {"id": entry_id, "transaction_id": transaction_id, "account_id": account_id},
                )
                with pytest.raises(DBAPIError):
                    with session.begin_nested():
                        session.execute(text("UPDATE ledger_entries SET amount = 2.00000000 WHERE id = :id"), {"id": entry_id})
                raise RuntimeError("rollback append-only test transaction")
        except RuntimeError as error:
            assert str(error) == "rollback append-only test transaction"
