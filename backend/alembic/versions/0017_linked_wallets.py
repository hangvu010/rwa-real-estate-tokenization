"""P1-06: linked_wallets + linked_wallet_challenges tables for multi-wallet ONCHAINID bindings

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-08

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: Union[str, None] = "0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "linked_wallets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("address", sa.String(42), nullable=False),
        sa.Column("address_lower", sa.String(42), nullable=False),
        sa.Column("identity", sa.String(42), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("signature", sa.String(140), nullable=False),
        sa.Column("label", sa.String(128), nullable=False, server_default=""),
        sa.Column("tx_hash", sa.String(66), nullable=True),
        sa.Column("unlink_tx_hash", sa.String(66), nullable=True),
        sa.Column("reviewer_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("unlinked_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_linked_wallets_user_id", "linked_wallets", ["user_id"])
    op.create_index("ix_linked_wallets_address", "linked_wallets", ["address"])
    op.create_index("ix_linked_wallets_status", "linked_wallets", ["status"])
    op.create_index(
        "uq_linked_wallets_active_address",
        "linked_wallets",
        ["address_lower"],
        unique=True,
        sqlite_where=sa.text("status IN ('pending', 'approving', 'approved', 'unlinking')"),
        postgresql_where=sa.text("status IN ('pending', 'approving', 'approved', 'unlinking')"),
    )

    op.create_table(
        "linked_wallet_challenges",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("address", sa.String(42), nullable=False),
        sa.Column("identity", sa.String(42), nullable=False),
        sa.Column("nonce", sa.String(64), nullable=False),
        sa.Column("chain_id", sa.Integer(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_linked_wallet_challenges_user_id", "linked_wallet_challenges", ["user_id"])
    op.create_index("ix_linked_wallet_challenges_address", "linked_wallet_challenges", ["address"])
    op.create_index("ix_linked_wallet_challenges_nonce", "linked_wallet_challenges", ["nonce"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_linked_wallet_challenges_nonce", table_name="linked_wallet_challenges")
    op.drop_index("ix_linked_wallet_challenges_address", table_name="linked_wallet_challenges")
    op.drop_index("ix_linked_wallet_challenges_user_id", table_name="linked_wallet_challenges")
    op.drop_table("linked_wallet_challenges")

    op.drop_index("uq_linked_wallets_active_address", table_name="linked_wallets")
    op.drop_index("ix_linked_wallets_status", table_name="linked_wallets")
    op.drop_index("ix_linked_wallets_address", table_name="linked_wallets")
    op.drop_index("ix_linked_wallets_user_id", table_name="linked_wallets")
    op.drop_table("linked_wallets")
