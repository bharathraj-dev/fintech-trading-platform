"""Add matching request fingerprints, DAY expiry, and fill replay indexes.

Revision ID: 20261017_0009
Revises: 20261017_0008
Create Date: 2026-10-17
"""
from typing import Sequence, Union

from alembic import op


revision: str = "20261017_0009"
down_revision: Union[str, None] = "20261017_0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE matching_orders ADD COLUMN expires_at TIMESTAMPTZ;
        ALTER TABLE matching_orders ADD COLUMN request_hash VARCHAR(64);
        ALTER TABLE matching_execution_events ADD COLUMN match_sequence NUMERIC(20,0);
        CREATE INDEX ix_matching_events_order_match_sequence
            ON matching_execution_events(order_id, match_sequence)
            WHERE match_sequence IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_matching_events_order_match_sequence;
        ALTER TABLE matching_execution_events DROP COLUMN IF EXISTS match_sequence;
        ALTER TABLE matching_orders DROP COLUMN IF EXISTS request_hash;
        ALTER TABLE matching_orders DROP COLUMN IF EXISTS expires_at;
        """
    )