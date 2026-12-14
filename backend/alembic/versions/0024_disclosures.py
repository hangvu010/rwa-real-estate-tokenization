"""P3-03: disclosures (periodic / extraordinary)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-14

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: Union[str, None] = "0023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "disclosures",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),  # periodic | extraordinary
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("period", sa.String(16), nullable=True),
        sa.Column("file_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("file_uri", sa.String(512), nullable=False, server_default=""),
        sa.Column("halt_trading", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("registry_tx", sa.String(66), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_disclosures_asset_id", "disclosures", ["asset_id"])
    op.create_index("ix_disclosures_category", "disclosures", ["category"])
    op.create_index("ix_disclosures_kind", "disclosures", ["kind"])
    op.create_index("ix_disclosures_period", "disclosures", ["period"])
    op.create_index("ix_disclosures_status", "disclosures", ["status"])


def downgrade() -> None:
    op.drop_index("ix_disclosures_status", table_name="disclosures")
    op.drop_index("ix_disclosures_period", table_name="disclosures")
    op.drop_index("ix_disclosures_kind", table_name="disclosures")
    op.drop_index("ix_disclosures_category", table_name="disclosures")
    op.drop_index("ix_disclosures_asset_id", table_name="disclosures")
    op.drop_table("disclosures")
