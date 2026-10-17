"""Create the authoritative PostgreSQL foundation.

Revision ID: 20260908_0001
Revises:
Create Date: 2026-09-08
"""
from typing import Sequence, Union

from alembic import op

revision: str = "20260908_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE EXTENSION IF NOT EXISTS pgcrypto;

        CREATE TABLE users (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            email VARCHAR(320) NOT NULL UNIQUE,
            display_name VARCHAR(120),
            status VARCHAR(24) NOT NULL DEFAULT 'active',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_users_status CHECK (status IN ('active', 'suspended', 'closed'))
        );

        CREATE TABLE user_credentials (
            user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            password_hash VARCHAR(255) NOT NULL,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_user_credentials_failed_attempts CHECK (failed_attempts >= 0)
        );

        CREATE TABLE instruments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            symbol VARCHAR(32) NOT NULL UNIQUE,
            base_asset VARCHAR(16) NOT NULL,
            quote_asset VARCHAR(16) NOT NULL,
            venue VARCHAR(64) NOT NULL,
            price_increment NUMERIC(24,8) NOT NULL,
            quantity_increment NUMERIC(24,8) NOT NULL,
            minimum_order_quantity NUMERIC(24,8) NOT NULL,
            maximum_order_quantity NUMERIC(24,8) NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'active',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_instruments_price_increment CHECK (price_increment > 0),
            CONSTRAINT ck_instruments_quantity_increment CHECK (quantity_increment > 0),
            CONSTRAINT ck_instruments_min_quantity CHECK (minimum_order_quantity > 0),
            CONSTRAINT ck_instruments_max_quantity CHECK (maximum_order_quantity >= minimum_order_quantity),
            CONSTRAINT ck_instruments_status CHECK (status IN ('active', 'halted', 'suspended', 'delisted'))
        );

        CREATE TABLE wallet_accounts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id),
            asset VARCHAR(16) NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'active',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_wallet_accounts_user_asset UNIQUE (user_id, asset),
            CONSTRAINT ck_wallet_accounts_status CHECK (status IN ('active', 'frozen', 'closed'))
        );

        CREATE TABLE balances (
            wallet_account_id UUID PRIMARY KEY REFERENCES wallet_accounts(id) ON DELETE CASCADE,
            available NUMERIC(24,8) NOT NULL DEFAULT 0,
            locked NUMERIC(24,8) NOT NULL DEFAULT 0,
            version INTEGER NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_balances_available CHECK (available >= 0),
            CONSTRAINT ck_balances_locked CHECK (locked >= 0),
            CONSTRAINT ck_balances_version CHECK (version >= 0)
        );

        CREATE TABLE ledger_accounts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            account_code VARCHAR(64) NOT NULL UNIQUE,
            asset VARCHAR(16) NOT NULL,
            account_type VARCHAR(24) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_ledger_accounts_type CHECK (account_type IN ('asset', 'liability', 'equity', 'revenue', 'expense'))
        );

        CREATE TABLE ledger_entries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            transaction_id UUID NOT NULL,
            ledger_account_id UUID NOT NULL REFERENCES ledger_accounts(id),
            amount NUMERIC(24,8) NOT NULL,
            direction VARCHAR(8) NOT NULL,
            reference_type VARCHAR(32) NOT NULL,
            reference_id VARCHAR(128) NOT NULL,
            correlation_id VARCHAR(128),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_ledger_entries_amount CHECK (amount > 0),
            CONSTRAINT ck_ledger_entries_direction CHECK (direction IN ('debit', 'credit'))
        );
        CREATE INDEX ix_ledger_entries_transaction_id ON ledger_entries(transaction_id);

        CREATE TABLE orders (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id),
            instrument_id UUID NOT NULL REFERENCES instruments(id),
            client_order_id VARCHAR(128) NOT NULL,
            side VARCHAR(8) NOT NULL,
            order_type VARCHAR(16) NOT NULL,
            time_in_force VARCHAR(8) NOT NULL,
            quantity NUMERIC(24,8) NOT NULL,
            limit_price NUMERIC(24,8),
            stop_price NUMERIC(24,8),
            state VARCHAR(24) NOT NULL,
            correlation_id VARCHAR(128),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_orders_user_client_order UNIQUE (user_id, client_order_id),
            CONSTRAINT ck_orders_side CHECK (side IN ('buy', 'sell')),
            CONSTRAINT ck_orders_type CHECK (order_type IN ('market', 'limit', 'stop_limit')),
            CONSTRAINT ck_orders_time_in_force CHECK (time_in_force IN ('gtc', 'ioc', 'fok', 'day')),
            CONSTRAINT ck_orders_quantity CHECK (quantity > 0),
            CONSTRAINT ck_orders_prices CHECK ((order_type = 'market' AND limit_price IS NULL) OR (order_type <> 'market' AND limit_price > 0)),
            CONSTRAINT ck_orders_state CHECK (state IN ('accepted', 'partially_filled', 'filled', 'cancel_pending', 'cancelled', 'rejected', 'expired'))
        );

        CREATE TABLE executions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            order_id UUID NOT NULL REFERENCES orders(id),
            quantity NUMERIC(24,8) NOT NULL,
            price NUMERIC(24,8) NOT NULL,
            fee NUMERIC(24,8) NOT NULL DEFAULT 0,
            fee_asset VARCHAR(16),
            match_sequence INTEGER NOT NULL,
            executed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_executions_quantity CHECK (quantity > 0),
            CONSTRAINT ck_executions_price CHECK (price > 0),
            CONSTRAINT ck_executions_fee CHECK (fee >= 0),
            CONSTRAINT uq_executions_order_sequence UNIQUE (order_id, match_sequence)
        );

        CREATE TABLE positions (
            user_id UUID NOT NULL REFERENCES users(id),
            instrument_id UUID NOT NULL REFERENCES instruments(id),
            quantity NUMERIC(24,8) NOT NULL DEFAULT 0,
            average_entry_price NUMERIC(24,8) NOT NULL DEFAULT 0,
            realized_pnl NUMERIC(24,8) NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, instrument_id)
        );

        CREATE TABLE risk_decisions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id),
            order_id UUID REFERENCES orders(id),
            decision VARCHAR(16) NOT NULL,
            reason_code VARCHAR(64),
            policy_version VARCHAR(64) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_risk_decisions_decision CHECK (decision IN ('approved', 'rejected', 'review'))
        );

        CREATE TABLE idempotency_keys (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id),
            scope VARCHAR(64) NOT NULL,
            key VARCHAR(255) NOT NULL,
            request_hash VARCHAR(128) NOT NULL,
            response_status INTEGER,
            response_body JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_idempotency_user_scope_key UNIQUE (user_id, scope, key),
            CONSTRAINT ck_idempotency_response_status CHECK (response_status IS NULL OR response_status BETWEEN 100 AND 599)
        );

        CREATE TABLE audit_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            event_type VARCHAR(64) NOT NULL,
            actor_user_id UUID REFERENCES users(id),
            resource_type VARCHAR(64),
            resource_id VARCHAR(128),
            correlation_id VARCHAR(128),
            result VARCHAR(24) NOT NULL,
            metadata JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_audit_events_result CHECK (result IN ('success', 'failure', 'denied'))
        );

        CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
        BEGIN
            NEW.updated_at = now();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        CREATE TRIGGER trg_users_updated_at BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        CREATE TRIGGER trg_user_credentials_updated_at BEFORE UPDATE ON user_credentials FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        CREATE TRIGGER trg_instruments_updated_at BEFORE UPDATE ON instruments FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        CREATE TRIGGER trg_balances_updated_at BEFORE UPDATE ON balances FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        CREATE TRIGGER trg_orders_updated_at BEFORE UPDATE ON orders FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        CREATE TRIGGER trg_positions_updated_at BEFORE UPDATE ON positions FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE OR REPLACE FUNCTION prevent_append_only_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'append-only record cannot be modified or deleted' USING ERRCODE = '55000';
        END;
        $$ LANGUAGE plpgsql;

        CREATE TRIGGER trg_ledger_entries_append_only BEFORE UPDATE OR DELETE ON ledger_entries FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();
        CREATE TRIGGER trg_audit_events_append_only BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_events_append_only ON audit_events;
        DROP TRIGGER IF EXISTS trg_ledger_entries_append_only ON ledger_entries;
        DROP TRIGGER IF EXISTS trg_positions_updated_at ON positions;
        DROP TRIGGER IF EXISTS trg_orders_updated_at ON orders;
        DROP TRIGGER IF EXISTS trg_balances_updated_at ON balances;
        DROP TRIGGER IF EXISTS trg_instruments_updated_at ON instruments;
        DROP TRIGGER IF EXISTS trg_user_credentials_updated_at ON user_credentials;
        DROP TRIGGER IF EXISTS trg_users_updated_at ON users;
        DROP FUNCTION IF EXISTS prevent_append_only_mutation();
        DROP FUNCTION IF EXISTS set_updated_at();
        DROP TABLE IF EXISTS audit_events;
        DROP TABLE IF EXISTS idempotency_keys;
        DROP TABLE IF EXISTS risk_decisions;
        DROP TABLE IF EXISTS positions;
        DROP TABLE IF EXISTS executions;
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS ledger_entries;
        DROP TABLE IF EXISTS ledger_accounts;
        DROP TABLE IF EXISTS balances;
        DROP TABLE IF EXISTS wallet_accounts;
        DROP TABLE IF EXISTS instruments;
        DROP TABLE IF EXISTS user_credentials;
        DROP TABLE IF EXISTS users;
        """
    )
