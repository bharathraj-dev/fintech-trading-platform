"""Allow legacy generic Wallet reservations without order metadata.

Revision ID: 20261015_0006
Revises: 20261015_0005
Create Date: 2026-10-15
"""
from typing import Sequence, Union

from alembic import op


revision: str = "20261015_0006"
down_revision: Union[str, None] = "20261015_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE wallet_reservations ALTER COLUMN side DROP NOT NULL;
        ALTER TABLE wallet_reservations ALTER COLUMN base_asset DROP NOT NULL;
        ALTER TABLE wallet_reservations ALTER COLUMN quote_asset DROP NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE wallet_reservations ALTER COLUMN side SET NOT NULL;
        ALTER TABLE wallet_reservations ALTER COLUMN base_asset SET NOT NULL;
        ALTER TABLE wallet_reservations ALTER COLUMN quote_asset SET NOT NULL;
        """
    )