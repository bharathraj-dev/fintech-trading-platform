"""Add wallet funding transactions, KYC state, and spot shorting rules.

Revision ID: 20261027_0011
Revises: 20261017_0010
Create Date: 2026-10-27
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20261027_0011"
down_revision: Union[str, None] = "20261017_0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None

MONEY = sa.Numeric(24, 8)


def upgrade() -> None:
    # --- KYC state on users -------------------------------------------------
    op.add_column(
        "users",
        sa.Column("kyc_status", sa.String(length=24), nullable=False, server_default="unverified"),
    )
    op.add_column(
        "users",
        sa.Column("kyc_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_users_kyc_status",
        "users",
        "kyc_status IN ('unverified', 'pending', 'verified', 'rejected')",
    )

    op.create_table(
        "user_kyc_submissions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("legal_name", sa.String(length=160), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column("country", sa.String(length=2), nullable=False),
        sa.Column("document_type", sa.String(length=32), nullable=False),
        sa.Column("document_number", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("reviewer_note", sa.Text(), nullable=True),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'verified', 'rejected')",
            name="ck_user_kyc_submissions_status",
        ),
    )
    op.create_index(
        "ix_user_kyc_submissions_user",
        "user_kyc_submissions",
        ["user_id", "submitted_at"],
    )

    # --- Spot-only default for instruments ----------------------------------
    op.add_column(
        "instruments",
        sa.Column("allow_short", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )

    # --- Funding ledger -----------------------------------------------------
    op.create_table(
        "wallet_funding_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column(
            "wallet_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("wallet_accounts.id"),
            nullable=False,
        ),
        sa.Column("asset", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("reference", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="completed"),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("ledger_transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("correlation_id", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_wallet_funding_user_idempotency",
        ),
        sa.CheckConstraint(
            "direction IN ('deposit', 'withdrawal', 'admin_credit')",
            name="ck_wallet_funding_direction",
        ),
        sa.CheckConstraint("amount > 0", name="ck_wallet_funding_amount"),
        sa.CheckConstraint(
            "status IN ('completed', 'failed')",
            name="ck_wallet_funding_status",
        ),
    )
    op.create_index(
        "ix_wallet_funding_user_time",
        "wallet_funding_transactions",
        ["user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_wallet_funding_user_time", table_name="wallet_funding_transactions")
    op.drop_table("wallet_funding_transactions")

    op.drop_column("instruments", "allow_short")

    op.drop_index("ix_user_kyc_submissions_user", table_name="user_kyc_submissions")
    op.drop_table("user_kyc_submissions")
    op.drop_constraint("ck_users_kyc_status", "users", type_="check")
    op.drop_column("users", "kyc_updated_at")
    op.drop_column("users", "kyc_status")
