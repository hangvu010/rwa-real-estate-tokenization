"""P0: audit-log heads anchored on RiskAnchor.anchorAudit

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-08

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: Union[str, None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit_anchors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("head", sa.String(64), nullable=False),
        sa.Column("entries", sa.Integer(), nullable=False),
        sa.Column("last_transition_id", sa.Integer(), nullable=False),
        sa.Column("tx_hash", sa.String(66), nullable=False, server_default=""),
        sa.Column("contract_address", sa.String(42), nullable=False, server_default=""),
        sa.Column("anchored_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("audit_anchors")
