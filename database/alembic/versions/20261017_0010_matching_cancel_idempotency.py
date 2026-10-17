"""Persist Matching cancellation idempotency responses.

Revision ID: 20261017_0010
Revises: 20261017_0009
Create Date: 2026-10-17
"""
from typing import Sequence, Union

from alembic import op


revision: str = "20261017_0010"
down_revision: Union[str, None] = "20261017_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE matching_cancel_requests (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            order_id UUID NOT NULL REFERENCES matching_orders(order_id) ON DELETE CASCADE,
            account_id UUID NOT NULL,
            idempotency_key VARCHAR(255) NOT NULL,
            request_hash VARCHAR(64) NOT NULL,
            response_body JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_matching_cancel_request_key UNIQUE (order_id, account_id, idempotency_key)
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS matching_cancel_requests")