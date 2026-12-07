"""market_listings.fee_bps: Marketplace fee fixed per listing (escrow marketplace)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-07

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("market_listings") as batch:
        batch.add_column(sa.Column("fee_bps", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("market_listings") as batch:
        batch.drop_column("fee_bps")
