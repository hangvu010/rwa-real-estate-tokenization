"""Merkle (pull) dividends: on-chain distribution id, root, deadline, proofs per holder

dividend_distributions gains mode ('push' = old per-holder transfers, 'merkle' = DividendDistributor),
the on-chain id, Merkle root, claim deadline, the full tree (JSON, so anyone can recheck the root)
and claim/reclaim totals. dividend_payouts gains the Merkle proof and the claim time. Existing rows
stay valid as mode='push'.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-01

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "dividend_distributions", sa.Column("mode", sa.String(16), nullable=False, server_default="push")
    )
    op.add_column("dividend_distributions", sa.Column("onchain_id", sa.Integer(), nullable=True))
    op.add_column("dividend_distributions", sa.Column("distributor_address", sa.String(42), nullable=True))
    op.add_column("dividend_distributions", sa.Column("merkle_root", sa.String(66), nullable=True))
    op.add_column("dividend_distributions", sa.Column("deadline", sa.Integer(), nullable=True))
    op.add_column("dividend_distributions", sa.Column("create_tx", sa.String(66), nullable=True))
    op.add_column("dividend_distributions", sa.Column("create_block", sa.Integer(), nullable=True))
    op.add_column(
        "dividend_distributions", sa.Column("claimed_amount", sa.String(80), nullable=False, server_default="0")
    )
    op.add_column("dividend_distributions", sa.Column("reclaimed_amount", sa.String(80), nullable=True))
    op.add_column("dividend_distributions", sa.Column("reclaim_tx", sa.String(66), nullable=True))
    op.add_column("dividend_distributions", sa.Column("tree_json", sa.Text(), nullable=True))
    op.add_column("dividend_payouts", sa.Column("proof_json", sa.Text(), nullable=True))
    op.add_column("dividend_payouts", sa.Column("claimed_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("dividend_payouts") as b:
        b.drop_column("claimed_at")
        b.drop_column("proof_json")
    with op.batch_alter_table("dividend_distributions") as b:
        for col in (
            "tree_json",
            "reclaim_tx",
            "reclaimed_amount",
            "claimed_amount",
            "create_block",
            "create_tx",
            "deadline",
            "merkle_root",
            "distributor_address",
            "onchain_id",
            "mode",
        ):
            b.drop_column(col)
