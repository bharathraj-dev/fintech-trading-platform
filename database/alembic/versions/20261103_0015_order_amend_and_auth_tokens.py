"""Order amendments, and the credentials that outlive an access token.

An amended order is a new order, not an edit: the exchange needs a fresh book
entry with a fresh priority, and the original has to keep the fills it already
earned. ``orders.replaces_order_id`` records that chain so the trader can see
what a new order came from; ``revision`` makes it readable without walking it.

The rest of this revision is the state a session needs once its fifteen-minute
access token expires. ``auth_refresh_tokens`` holds one short-lived credential
per refresh, rotating on every use and revocable as a family. ``auth_action_tokens``
carries password reset and email verification. Both store only the SHA-256 of
the token: these rows are bearer credentials, so a database dump must not hand
an attacker a working reset link.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision: str = "20261103_0015"
down_revision: Union[str, None] = "20261029_0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("replaces_order_id", UUID(as_uuid=True), nullable=True))
    op.add_column(
        "orders",
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_foreign_key(
        "fk_orders_replaces_order_id",
        "orders",
        "orders",
        ["replaces_order_id"],
        ["id"],
    )
    op.create_check_constraint("ck_orders_revision", "orders", "revision >= 1")

    op.add_column(
        "users",
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "auth_refresh_tokens",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("auth_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaced_by", UUID(as_uuid=True), nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_auth_refresh_tokens_hash"),
        sa.CheckConstraint("expires_at > issued_at", name="ck_auth_refresh_tokens_expiry"),
    )
    op.create_index("ix_auth_refresh_tokens_user", "auth_refresh_tokens", ["user_id"])
    # Reuse of a revoked token has to revoke every token in that family, which is a
    # lookup by session rather than by id.
    op.create_index("ix_auth_refresh_tokens_session", "auth_refresh_tokens", ["session_id"])

    op.create_table(
        "auth_action_tokens",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("purpose", sa.String(24), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("token_hash", name="uq_auth_action_tokens_hash"),
        sa.CheckConstraint(
            "purpose IN ('password_reset', 'email_verification')",
            name="ck_auth_action_tokens_purpose",
        ),
    )
    op.create_index("ix_auth_action_tokens_user_purpose", "auth_action_tokens", ["user_id", "purpose"])


def downgrade() -> None:
    op.drop_index("ix_auth_action_tokens_user_purpose", table_name="auth_action_tokens")
    op.drop_table("auth_action_tokens")

    op.drop_index("ix_auth_refresh_tokens_session", table_name="auth_refresh_tokens")
    op.drop_index("ix_auth_refresh_tokens_user", table_name="auth_refresh_tokens")
    op.drop_table("auth_refresh_tokens")

    op.drop_column("users", "email_verified_at")

    op.drop_constraint("ck_orders_revision", "orders", type_="check")
    op.drop_constraint("fk_orders_replaces_order_id", "orders", type_="foreignkey")
    op.drop_column("orders", "revision")
    op.drop_column("orders", "replaces_order_id")
