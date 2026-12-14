"""P3-02: corporate_actions + corporate_action_positions (buyback / liquidation)

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-14

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: Union[str, None] = "0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "corporate_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),  # buyback | liquidation
        sa.Column("onchain_id", sa.Integer(), nullable=True),
        sa.Column("proposal_row_id", sa.Integer(), sa.ForeignKey("governance_proposals.id"), nullable=True),
        sa.Column("price_per_token_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("max_amount_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("funded_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("total_tendered_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("accepted_ratio_x18", sa.String(80), nullable=False, server_default="0"),
        sa.Column("start", sa.DateTime(), nullable=True),
        sa.Column("end", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("contract_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("contract_uri", sa.String(512), nullable=False, server_default=""),
        sa.Column("sale_price_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("spv_address", sa.String(42), nullable=True),
        sa.Column("property_record", sa.String(42), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_corporate_actions_asset_id", "corporate_actions", ["asset_id"])
    op.create_index("ix_corporate_actions_kind", "corporate_actions", ["kind"])
    op.create_index("ix_corporate_actions_status", "corporate_actions", ["status"])
    op.create_index("ix_corporate_actions_onchain_id", "corporate_actions", ["onchain_id"])

    op.create_table(
        "corporate_action_positions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "corporate_action_id",
            sa.Integer(),
            sa.ForeignKey("corporate_actions.id"),
            nullable=False,
        ),
        sa.Column("holder", sa.String(42), nullable=False),
        sa.Column("tendered_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("accepted_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("paid_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("claimed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_corporate_action_positions_action_id",
        "corporate_action_positions",
        ["corporate_action_id"],
    )
    op.create_index("ix_corporate_action_positions_holder", "corporate_action_positions", ["holder"])
    op.create_index(
        "uq_corporate_action_positions_action_holder",
        "corporate_action_positions",
        ["corporate_action_id", "holder"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_corporate_action_positions_action_holder", table_name="corporate_action_positions")
    op.drop_index("ix_corporate_action_positions_holder", table_name="corporate_action_positions")
    op.drop_index("ix_corporate_action_positions_action_id", table_name="corporate_action_positions")
    op.drop_table("corporate_action_positions")

    op.drop_index("ix_corporate_actions_onchain_id", table_name="corporate_actions")
    op.drop_index("ix_corporate_actions_status", table_name="corporate_actions")
    op.drop_index("ix_corporate_actions_kind", table_name="corporate_actions")
    op.drop_index("ix_corporate_actions_asset_id", table_name="corporate_actions")
    op.drop_table("corporate_actions")
