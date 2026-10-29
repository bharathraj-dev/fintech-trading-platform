"""Allow daily candles so the platform can hold multi-year price history.

The simulator only ever produced intraday buckets (1m/5m/1h), which is the wrong
resolution for a fifteen-year chart: intraday data for that span is gigabytes,
while daily bars are ~3,900 rows per instrument.

Revision ID: 20261028_0012
Revises: 20261027_0011
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20261028_0012"
down_revision: Union[str, None] = "20261027_0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINT = "ck_market_candles_interval"


def upgrade() -> None:
    op.drop_constraint(CONSTRAINT, "market_candles", type_="check")
    op.create_check_constraint(
        CONSTRAINT,
        "market_candles",
        "interval IN ('1m', '5m', '1h', '1d')",
    )


def downgrade() -> None:
    # Daily rows cannot satisfy the narrower constraint, so they have to go first.
    op.execute("DELETE FROM market_candles WHERE interval = '1d'")
    op.drop_constraint(CONSTRAINT, "market_candles", type_="check")
    op.create_check_constraint(
        CONSTRAINT,
        "market_candles",
        "interval IN ('1m', '5m', '1h')",
    )
