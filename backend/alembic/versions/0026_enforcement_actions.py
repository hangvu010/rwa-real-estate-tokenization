"""P3-05: enforcement_actions (freeze / forced transfer reason codes)

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-14

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: Union[str, None] = "0025"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "enforcement_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=True),
        sa.Column("target_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("reason_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("basis_doc_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("basis_doc_uri", sa.String(512), nullable=False, server_default=""),
        sa.Column("tx_hash", sa.String(66), nullable=False, server_default=""),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_enforcement_actions_kind", "enforcement_actions", ["kind"])
    op.create_index("ix_enforcement_actions_asset_id", "enforcement_actions", ["asset_id"])
    op.create_index("ix_enforcement_actions_target_user_id", "enforcement_actions", ["target_user_id"])
    op.create_index("ix_enforcement_actions_reason_code", "enforcement_actions", ["reason_code"])
    op.create_index("ix_enforcement_actions_actor_id", "enforcement_actions", ["actor_id"])
    op.create_index("ix_enforcement_actions_created_at", "enforcement_actions", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_enforcement_actions_created_at", table_name="enforcement_actions")
    op.drop_index("ix_enforcement_actions_actor_id", table_name="enforcement_actions")
    op.drop_index("ix_enforcement_actions_reason_code", table_name="enforcement_actions")
    op.drop_index("ix_enforcement_actions_target_user_id", table_name="enforcement_actions")
    op.drop_index("ix_enforcement_actions_asset_id", table_name="enforcement_actions")
    op.drop_index("ix_enforcement_actions_kind", table_name="enforcement_actions")
    op.drop_table("enforcement_actions")
