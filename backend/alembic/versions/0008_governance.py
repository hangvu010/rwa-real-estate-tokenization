"""Holder governance (Governor + Timelock per asset) and admin multisig caches

governance_assets: the Governor / TimelockController / PropertyRecord of each asset.
governance_proposals + governance_votes: indexed ProposalCreated / VoteCast / Queued / Executed /
Canceled events (state and tallies are re-read from the chain; these rows are a cache).
multisig_transactions: AdminMultisig.Submitted plus what the backend meant (action, timelock op).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-06

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "governance_assets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("token_address", sa.String(42), nullable=False),
        sa.Column("governor_address", sa.String(42), nullable=False),
        sa.Column("timelock_address", sa.String(42), nullable=False),
        sa.Column("record_address", sa.String(42), nullable=False),
        sa.Column("factory_address", sa.String(42), nullable=False),
        sa.Column("create_tx", sa.String(66), nullable=True),
        sa.Column("create_block", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_governance_assets_real_estate_id", "governance_assets", ["real_estate_id"], unique=True)
    op.create_index("ix_governance_assets_governor_address", "governance_assets", ["governor_address"])

    op.create_table(
        "governance_proposals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("governor_address", sa.String(42), nullable=False),
        sa.Column("proposal_id", sa.String(80), nullable=False),
        sa.Column("proposer", sa.String(42), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("targets_json", sa.Text(), nullable=False),
        sa.Column("values_json", sa.Text(), nullable=False),
        sa.Column("calldatas_json", sa.Text(), nullable=False),
        sa.Column("actions_json", sa.Text(), nullable=True),
        sa.Column("vote_start", sa.Integer(), nullable=False),
        sa.Column("vote_end", sa.Integer(), nullable=False),
        sa.Column("eta", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(16), nullable=True),
        sa.Column("for_votes", sa.String(80), nullable=True),
        sa.Column("against_votes", sa.String(80), nullable=True),
        sa.Column("abstain_votes", sa.String(80), nullable=True),
        sa.Column("create_tx", sa.String(66), nullable=True),
        sa.Column("create_block", sa.Integer(), nullable=True),
        sa.Column("queue_tx", sa.String(66), nullable=True),
        sa.Column("execute_tx", sa.String(66), nullable=True),
        sa.Column("cancel_tx", sa.String(66), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("governor_address", "proposal_id", name="uq_gov_proposal"),
    )
    op.create_index("ix_governance_proposals_real_estate_id", "governance_proposals", ["real_estate_id"])
    op.create_index("ix_governance_proposals_governor_address", "governance_proposals", ["governor_address"])

    op.create_table(
        "governance_votes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("proposal_row_id", sa.Integer(), sa.ForeignKey("governance_proposals.id"), nullable=False),
        sa.Column("voter", sa.String(42), nullable=False),
        sa.Column("support", sa.Integer(), nullable=False),
        sa.Column("weight", sa.String(80), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("tx_hash", sa.String(66), nullable=True),
        sa.Column("block_number", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("proposal_row_id", "voter", name="uq_gov_vote"),
    )
    op.create_index("ix_governance_votes_proposal_row_id", "governance_votes", ["proposal_row_id"])
    op.create_index("ix_governance_votes_voter", "governance_votes", ["voter"])

    op.create_table(
        "multisig_transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("multisig_address", sa.String(42), nullable=False),
        sa.Column("tx_id", sa.Integer(), nullable=False),
        sa.Column("to_address", sa.String(42), nullable=False),
        sa.Column("value", sa.String(80), nullable=True),
        sa.Column("data", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("proposer", sa.String(42), nullable=False),
        sa.Column("action", sa.String(40), nullable=True),
        sa.Column("action_json", sa.Text(), nullable=True),
        sa.Column("timelock_op_id", sa.String(66), nullable=True),
        sa.Column("timelock_call_json", sa.Text(), nullable=True),
        sa.Column("executed", sa.Boolean(), nullable=True),
        sa.Column("submit_tx", sa.String(66), nullable=True),
        sa.Column("execute_tx", sa.String(66), nullable=True),
        sa.Column("timelock_execute_tx", sa.String(66), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("multisig_address", "tx_id", name="uq_multisig_tx"),
    )
    op.create_index("ix_multisig_transactions_multisig_address", "multisig_transactions", ["multisig_address"])


def downgrade() -> None:
    op.drop_table("multisig_transactions")
    op.drop_table("governance_votes")
    op.drop_table("governance_proposals")
    op.drop_table("governance_assets")
