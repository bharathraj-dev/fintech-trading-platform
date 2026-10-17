"""Add Phase 3E order, matching, wallet reservation, and portfolio state.

Revision ID: 20261015_0005
Revises: 20261015_0004
Create Date: 2026-10-15
"""
from typing import Sequence, Union

from alembic import op


revision: str = "20261015_0005"
down_revision: Union[str, None] = "20261015_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE orders ADD COLUMN price_protection_price NUMERIC(24,8);
        ALTER TABLE orders ADD COLUMN risk_decision_id UUID UNIQUE REFERENCES risk_decisions(id);
        ALTER TABLE orders ADD COLUMN wallet_reservation_id UUID;
        ALTER TABLE orders DROP CONSTRAINT ck_orders_state;
        ALTER TABLE orders ADD CONSTRAINT ck_orders_state CHECK (
            state IN ('pending_reservation', 'pending_submission', 'accepted', 'partially_filled',
                      'filled', 'cancel_pending', 'cancelled', 'rejected', 'expired')
        );
        ALTER TABLE orders ADD CONSTRAINT ck_orders_market_price_protection CHECK (
            order_type <> 'market' OR price_protection_price > 0
        );

        ALTER TABLE executions ALTER COLUMN match_sequence TYPE NUMERIC(20,0)
            USING match_sequence::numeric;
        ALTER TABLE executions ADD CONSTRAINT ck_executions_match_sequence_uint64
            CHECK (match_sequence >= 1 AND match_sequence <= 18446744073709551615);

        CREATE TABLE wallet_reservations (
            id UUID PRIMARY KEY,
            order_id UUID NOT NULL UNIQUE,
            user_id UUID NOT NULL REFERENCES users(id),
            wallet_account_id UUID NOT NULL REFERENCES wallet_accounts(id),
            side VARCHAR(8) NOT NULL,
            base_asset VARCHAR(16) NOT NULL,
            quote_asset VARCHAR(16) NOT NULL,
            original_amount NUMERIC(24,8) NOT NULL,
            remaining_amount NUMERIC(24,8) NOT NULL,
            state VARCHAR(16) NOT NULL,
            idempotency_key VARCHAR(255) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_wallet_reservations_user_idempotency UNIQUE (user_id, idempotency_key),
            CONSTRAINT ck_wallet_reservations_side CHECK (side IN ('buy', 'sell')),
            CONSTRAINT ck_wallet_reservations_state CHECK (state IN ('reserved', 'partially_consumed', 'consumed', 'released')),
            CONSTRAINT ck_wallet_reservations_amounts CHECK (original_amount > 0 AND remaining_amount >= 0 AND remaining_amount <= original_amount)
        );

        CREATE TABLE wallet_reservation_consumptions (
            execution_id UUID PRIMARY KEY,
            reservation_id UUID NOT NULL REFERENCES wallet_reservations(id),
            executed_quantity NUMERIC(24,8) NOT NULL,
            consumed_reserved_amount NUMERIC(24,8) NOT NULL,
            settled_quote_amount NUMERIC(24,8) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_wallet_consumptions_quantity CHECK (executed_quantity > 0),
            CONSTRAINT ck_wallet_consumptions_amounts CHECK (consumed_reserved_amount > 0 AND settled_quote_amount >= 0)
        );

        CREATE TABLE matching_sequences (
            instrument_id UUID PRIMARY KEY,
            next_priority_sequence NUMERIC(20,0) NOT NULL DEFAULT 0,
            CONSTRAINT ck_matching_sequence_uint64 CHECK (next_priority_sequence >= 0 AND next_priority_sequence <= 18446744073709551615)
        );

        CREATE TABLE matching_orders (
            order_id UUID PRIMARY KEY,
            account_id UUID NOT NULL,
            client_order_id VARCHAR(128) NOT NULL,
            instrument_id UUID NOT NULL,
            side VARCHAR(8) NOT NULL,
            order_type VARCHAR(16) NOT NULL,
            time_in_force VARCHAR(8) NOT NULL,
            quantity NUMERIC(24,8) NOT NULL,
            remaining_quantity NUMERIC(24,8) NOT NULL,
            limit_price NUMERIC(24,8),
            stop_price NUMERIC(24,8),
            price_protection_price NUMERIC(24,8),
            priority_sequence NUMERIC(20,0) NOT NULL,
            server_received_at TIMESTAMPTZ NOT NULL,
            state VARCHAR(24) NOT NULL,
            CONSTRAINT uq_matching_orders_account_client UNIQUE (account_id, client_order_id),
            CONSTRAINT uq_matching_orders_instrument_priority UNIQUE (instrument_id, priority_sequence),
            CONSTRAINT ck_matching_orders_side CHECK (side IN ('buy', 'sell')),
            CONSTRAINT ck_matching_orders_type CHECK (order_type IN ('market', 'limit', 'stop_limit')),
            CONSTRAINT ck_matching_orders_tif CHECK (time_in_force IN ('gtc', 'ioc', 'fok', 'day')),
            CONSTRAINT ck_matching_orders_quantity CHECK (quantity > 0 AND remaining_quantity >= 0 AND remaining_quantity <= quantity),
            CONSTRAINT ck_matching_orders_priority_uint64 CHECK (priority_sequence >= 1 AND priority_sequence <= 18446744073709551615)
        );
        CREATE INDEX ix_matching_orders_book ON matching_orders(instrument_id, side, state, priority_sequence);

        CREATE TABLE matching_execution_events (
            id UUID PRIMARY KEY,
            order_id UUID NOT NULL,
            event_sequence NUMERIC(20,0) NOT NULL,
            execution_id UUID,
            event_type VARCHAR(16) NOT NULL,
            payload JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_matching_events_order_sequence UNIQUE (order_id, event_sequence),
            CONSTRAINT ck_matching_events_sequence_uint64 CHECK (event_sequence >= 1 AND event_sequence <= 18446744073709551615),
            CONSTRAINT ck_matching_events_type CHECK (event_type IN ('status', 'fill'))
        );
        CREATE INDEX ix_matching_events_order_sequence ON matching_execution_events(order_id, event_sequence);

        CREATE TABLE portfolio_applied_executions (
            execution_id UUID PRIMARY KEY,
            account_id UUID NOT NULL REFERENCES users(id),
            instrument_id UUID NOT NULL,
            side VARCHAR(8) NOT NULL,
            quantity NUMERIC(24,8) NOT NULL,
            price NUMERIC(24,8) NOT NULL,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_portfolio_applied_side CHECK (side IN ('buy', 'sell')),
            CONSTRAINT ck_portfolio_applied_values CHECK (quantity > 0 AND price > 0)
        );

        CREATE TABLE portfolio_risk_states (
            account_id UUID PRIMARY KEY REFERENCES users(id),
            high_water_equity NUMERIC(24,8) NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_portfolio_risk_high_water CHECK (high_water_equity > 0)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS portfolio_risk_states;
        DROP TABLE IF EXISTS portfolio_applied_executions;
        DROP TABLE IF EXISTS matching_execution_events;
        DROP TABLE IF EXISTS matching_orders;
        DROP TABLE IF EXISTS matching_sequences;
        DROP TABLE IF EXISTS wallet_reservation_consumptions;
        DROP TABLE IF EXISTS wallet_reservations;
        ALTER TABLE executions DROP CONSTRAINT IF EXISTS ck_executions_match_sequence_uint64;
        ALTER TABLE executions ALTER COLUMN match_sequence TYPE INTEGER USING match_sequence::integer;
        ALTER TABLE orders DROP CONSTRAINT IF EXISTS ck_orders_market_price_protection;
        ALTER TABLE orders DROP CONSTRAINT IF EXISTS ck_orders_state;
        ALTER TABLE orders ADD CONSTRAINT ck_orders_state CHECK (
            state IN ('accepted', 'partially_filled', 'filled', 'cancel_pending', 'cancelled', 'rejected', 'expired')
        );
        ALTER TABLE orders DROP COLUMN IF EXISTS wallet_reservation_id;
        ALTER TABLE orders DROP COLUMN IF EXISTS risk_decision_id;
        ALTER TABLE orders DROP COLUMN IF EXISTS price_protection_price;
        """
    )