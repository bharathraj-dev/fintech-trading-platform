"""Allow descriptive Wallet reservation lifecycle states.

Revision ID: 20261017_0008
Revises: 20261017_0007
Create Date: 2026-10-17
"""
from typing import Sequence, Union

from alembic import op


revision: str = "20261017_0008"
down_revision: Union[str, None] = "20261017_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE wallet_reservations ALTER COLUMN state TYPE VARCHAR(24)")


def downgrade() -> None:
    op.execute("ALTER TABLE wallet_reservations ALTER COLUMN state TYPE VARCHAR(16)")