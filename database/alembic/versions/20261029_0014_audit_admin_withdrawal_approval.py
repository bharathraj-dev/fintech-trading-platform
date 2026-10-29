"""Operator role, withdrawal review state, and the indexes the compliance log needs.

Withdrawals used to complete the moment a user asked for one. They now stop at
``pending`` with the amount held in ``locked`` until an operator approves or rejects
them, so the review columns and the extra status values have to exist before the
wallet can write that state.

The audit table had no indexes at all: it was write-only. Reading it - the reason a
compliance log exists - needs one path per access pattern below.

Revision ID: 20261029_0014
Revises: 20261028_0013
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision: str = "20261029_0014"
down_revision: Union[str, None] = "20261028_0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("role", sa.String(24), nullable=False, server_default="trader"),
    )
    op.create_check_constraint("ck_users_role", "users", "role IN ('trader', 'admin')")

    op.add_column(
        "wallet_funding_transactions",
        sa.Column("reviewed_by", UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "wallet_funding_transactions",
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "wallet_funding_transactions",
        sa.Column("reviewer_note", sa.String(255), nullable=True),
    )
    op.create_foreign_key(
        "fk_wallet_funding_reviewed_by",
        "wallet_funding_transactions",
        "users",
        ["reviewed_by"],
        ["id"],
    )
    op.drop_constraint("ck_wallet_funding_status", "wallet_funding_transactions", type_="check")
    op.create_check_constraint(
        "ck_wallet_funding_status",
        "wallet_funding_transactions",
        "status IN ('pending', 'completed', 'rejected', 'failed')",
    )
    op.create_index(
        "ix_wallet_funding_status_time",
        "wallet_funding_transactions",
        ["status", "created_at"],
        unique=False,
    )

    op.create_index("ix_audit_events_created_at", "audit_events", ["created_at"], unique=False)
    op.create_index("ix_audit_events_event_type", "audit_events", ["event_type", "created_at"], unique=False)
    op.create_index("ix_audit_events_actor", "audit_events", ["actor_user_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_audit_events_actor", table_name="audit_events")
    op.drop_index("ix_audit_events_event_type", table_name="audit_events")
    op.drop_index("ix_audit_events_created_at", table_name="audit_events")

    op.drop_index("ix_wallet_funding_status_time", table_name="wallet_funding_transactions")
    op.drop_constraint("ck_wallet_funding_status", "wallet_funding_transactions", type_="check")
    # Rewrite before narrowing the constraint, or the new one rejects these rows.
    op.execute("UPDATE wallet_funding_transactions SET status = 'completed' WHERE status IN ('pending', 'rejected')")
    op.create_check_constraint(
        "ck_wallet_funding_status",
        "wallet_funding_transactions",
        "status IN ('completed', 'failed')",
    )
    op.drop_constraint("fk_wallet_funding_reviewed_by", "wallet_funding_transactions", type_="foreignkey")
    op.drop_column("wallet_funding_transactions", "reviewer_note")
    op.drop_column("wallet_funding_transactions", "reviewed_at")
    op.drop_column("wallet_funding_transactions", "reviewed_by")

    op.drop_constraint("ck_users_role", "users", type_="check")
    op.drop_column("users", "role")
