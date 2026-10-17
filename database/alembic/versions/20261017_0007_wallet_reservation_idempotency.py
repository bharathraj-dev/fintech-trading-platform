"""Add price protection and idempotency fingerprints to Wallet reservations.

Revision ID: 20261017_0007
Revises: 20261015_0006
Create Date: 2026-10-17
"""
from typing import Sequence, Union

from alembic import op


revision: str = "20261017_0007"
down_revision: Union[str, None] = "20261015_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE wallet_reservations ADD COLUMN reservation_price NUMERIC(24,8);
        ALTER TABLE wallet_reservations ADD COLUMN original_quantity NUMERIC(24,8);
        ALTER TABLE wallet_reservations ADD COLUMN remaining_quantity NUMERIC(24,8);
        ALTER TABLE wallet_reservations ADD COLUMN request_hash VARCHAR(64);
        ALTER TABLE wallet_reservation_consumptions ADD COLUMN request_hash VARCHAR(64);
        ALTER TABLE wallet_reservations ADD CONSTRAINT ck_wallet_reservations_price CHECK (
            side IS NULL OR
            (side = 'buy' AND reservation_price > 0) OR
            (side = 'sell' AND reservation_price IS NULL)
        );
        ALTER TABLE wallet_reservations ADD CONSTRAINT ck_wallet_reservations_quantities CHECK (
            (original_quantity IS NULL AND remaining_quantity IS NULL) OR
            (original_quantity > 0 AND remaining_quantity >= 0 AND remaining_quantity <= original_quantity)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE wallet_reservations DROP CONSTRAINT IF EXISTS ck_wallet_reservations_price;
        ALTER TABLE wallet_reservation_consumptions DROP COLUMN IF EXISTS request_hash;
        ALTER TABLE wallet_reservations DROP COLUMN IF EXISTS request_hash;
        ALTER TABLE wallet_reservations DROP CONSTRAINT IF EXISTS ck_wallet_reservations_quantities;
        ALTER TABLE wallet_reservations DROP COLUMN IF EXISTS remaining_quantity;
        ALTER TABLE wallet_reservations DROP COLUMN IF EXISTS original_quantity;
        ALTER TABLE wallet_reservations DROP COLUMN IF EXISTS reservation_price;
        """
    )