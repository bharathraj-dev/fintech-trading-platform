"""Add effective account and instrument risk policies.

Revision ID: 20261015_0003
Revises: 20260908_0002
Create Date: 2026-10-15
"""
from typing import Sequence, Union

from alembic import op


revision: str = "20261015_0003"
down_revision: Union[str, None] = "20260908_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE risk_policies (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            instrument_id UUID NOT NULL REFERENCES instruments(id) ON DELETE CASCADE,
            maximum_leverage NUMERIC(24,4) NOT NULL,
            maximum_drawdown NUMERIC(24,4) NOT NULL,
            maximum_position_value NUMERIC(24,4) NOT NULL,
            maximum_order_value NUMERIC(24,4) NOT NULL,
            trading_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            policy_version VARCHAR(64) NOT NULL,
            effective_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_risk_policies_user_instrument_version UNIQUE (user_id, instrument_id, policy_version),
            CONSTRAINT ck_risk_policies_maximum_leverage CHECK (maximum_leverage > 0),
            CONSTRAINT ck_risk_policies_maximum_drawdown CHECK (maximum_drawdown >= 0),
            CONSTRAINT ck_risk_policies_maximum_position_value CHECK (maximum_position_value > 0),
            CONSTRAINT ck_risk_policies_maximum_order_value CHECK (maximum_order_value > 0),
            CONSTRAINT ck_risk_policies_expiry CHECK (expires_at IS NULL OR expires_at > effective_at)
        );
        CREATE INDEX ix_risk_policies_effective
            ON risk_policies(user_id, instrument_id, effective_at, expires_at);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS risk_policies")