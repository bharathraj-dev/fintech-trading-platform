"""Persist deterministic market state, ticks, and OHLCV candles.

Revision ID: 20261015_0004
Revises: 20261015_0003
Create Date: 2026-10-15
"""
from typing import Sequence, Union

from alembic import op


revision: str = "20261015_0004"
down_revision: Union[str, None] = "20261015_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE market_states (
            instrument_id UUID PRIMARY KEY REFERENCES instruments(id) ON DELETE CASCADE,
            sequence BIGINT NOT NULL DEFAULT 0,
            last_price NUMERIC(24,8) NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_market_states_sequence CHECK (sequence >= 0),
            CONSTRAINT ck_market_states_last_price CHECK (last_price > 0)
        );

        CREATE TABLE market_ticks (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            instrument_id UUID NOT NULL REFERENCES instruments(id) ON DELETE CASCADE,
            sequence BIGINT NOT NULL,
            bid_price NUMERIC(24,8) NOT NULL,
            ask_price NUMERIC(24,8) NOT NULL,
            last_price NUMERIC(24,8) NOT NULL,
            bid_quantity NUMERIC(24,8) NOT NULL,
            ask_quantity NUMERIC(24,8) NOT NULL,
            last_quantity NUMERIC(24,8) NOT NULL,
            volume_24h NUMERIC(24,8) NOT NULL,
            high_24h NUMERIC(24,8) NOT NULL,
            low_24h NUMERIC(24,8) NOT NULL,
            event_time TIMESTAMPTZ NOT NULL,
            source VARCHAR(64) NOT NULL,
            CONSTRAINT uq_market_ticks_instrument_sequence UNIQUE (instrument_id, sequence),
            CONSTRAINT ck_market_ticks_sequence CHECK (sequence > 0),
            CONSTRAINT ck_market_ticks_prices CHECK (bid_price > 0 AND ask_price >= bid_price AND last_price > 0),
            CONSTRAINT ck_market_ticks_quantities CHECK (bid_quantity > 0 AND ask_quantity > 0 AND last_quantity > 0)
        );
        CREATE INDEX ix_market_ticks_instrument_time ON market_ticks(instrument_id, event_time DESC);

        CREATE TABLE market_candles (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            instrument_id UUID NOT NULL REFERENCES instruments(id) ON DELETE CASCADE,
            interval VARCHAR(4) NOT NULL,
            open_time TIMESTAMPTZ NOT NULL,
            close_time TIMESTAMPTZ NOT NULL,
            open_price NUMERIC(24,8) NOT NULL,
            high_price NUMERIC(24,8) NOT NULL,
            low_price NUMERIC(24,8) NOT NULL,
            close_price NUMERIC(24,8) NOT NULL,
            volume NUMERIC(24,8) NOT NULL DEFAULT 0,
            tick_count BIGINT NOT NULL DEFAULT 0,
            CONSTRAINT uq_market_candles_instrument_interval_open UNIQUE (instrument_id, interval, open_time),
            CONSTRAINT ck_market_candles_interval CHECK (interval IN ('1m', '5m', '1h')),
            CONSTRAINT ck_market_candles_window CHECK (close_time > open_time),
            CONSTRAINT ck_market_candles_high CHECK (high_price >= open_price AND high_price >= close_price),
            CONSTRAINT ck_market_candles_low CHECK (low_price <= open_price AND low_price <= close_price),
            CONSTRAINT ck_market_candles_volume CHECK (volume >= 0 AND tick_count >= 0)
        );
        CREATE INDEX ix_market_candles_lookup ON market_candles(instrument_id, interval, open_time DESC);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS market_candles; DROP TABLE IF EXISTS market_ticks; DROP TABLE IF EXISTS market_states;")