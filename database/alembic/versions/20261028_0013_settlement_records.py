"""Queue fill executions for wallet and portfolio settlement.

The matching engine records every fill in `matching_execution_events`, but the
event itself moves nothing: the order that filled keeps its cash locked and the
portfolio never learns the position exists. This table is the durable work queue
that closes that gap, so a fill is settled exactly once even across restarts.

Revision ID: 20261028_0013
Revises: 20261028_0012
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20261028_0013"
down_revision: Union[str, None] = "20261028_0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE settlement_records (
            execution_id UUID PRIMARY KEY REFERENCES executions(id) ON DELETE CASCADE,
            order_id UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            event_id UUID NOT NULL UNIQUE REFERENCES matching_execution_events(id) ON DELETE CASCADE,
            reservation_id UUID NULL,
            executed_at TIMESTAMPTZ NOT NULL,
            state VARCHAR(16) NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NULL,
            next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            settled_at TIMESTAMPTZ NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_settlement_records_state CHECK (state IN ('pending', 'settled', 'failed')),
            CONSTRAINT ck_settlement_records_attempts CHECK (attempts >= 0)
        );
        """
    )
    op.execute(
        """
        CREATE INDEX ix_settlement_records_queue
        ON settlement_records (state, next_attempt_at, executed_at);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS settlement_records")
