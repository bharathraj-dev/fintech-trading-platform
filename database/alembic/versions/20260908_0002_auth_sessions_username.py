"""Add usernames and database-backed authentication sessions.

Revision ID: 20260908_0002
Revises: 20260908_0001
Create Date: 2026-09-08
"""
from typing import Sequence, Union

from alembic import op

revision: str = "20260908_0002"
down_revision: Union[str, None] = "20260908_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE users ADD COLUMN username VARCHAR(64) NOT NULL;
        ALTER TABLE users ADD CONSTRAINT users_username_key UNIQUE (username);
        ALTER TABLE users ADD CONSTRAINT ck_users_username_format CHECK (username ~ '^[a-z0-9_]{3,64}$');

        CREATE TABLE auth_sessions (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL,
            revoked_at TIMESTAMPTZ,
            CONSTRAINT ck_auth_sessions_expiry CHECK (expires_at > issued_at)
        );
        CREATE INDEX ix_auth_sessions_user_id ON auth_sessions(user_id);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_auth_sessions_user_id;
        DROP TABLE IF EXISTS auth_sessions;
        ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_username_format;
        ALTER TABLE users DROP CONSTRAINT IF EXISTS users_username_key;
        ALTER TABLE users DROP COLUMN IF EXISTS username;
        """
    )