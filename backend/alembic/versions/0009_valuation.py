"""AI valuations and appraiser signatures (docs/dinh-gia-ai-oracle.md)

ai_valuations: every run of the offline model (inputs, point estimate, 80% interval, per-factor
contributions, model version + sha256), optionally tied to an asset.
appraisals: EIP-712 Appraisal messages signed by a licensed appraiser, waiting for a relay or
already recorded on ValuationOracle (the chain is the source of truth for recorded ones).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-06

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_valuations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=True),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("inputs_json", sa.Text(), nullable=False),
        sa.Column("estimate_vnd", sa.String(40), nullable=False),
        sa.Column("low_vnd", sa.String(40), nullable=False),
        sa.Column("high_vnd", sa.String(40), nullable=False),
        sa.Column("estimate_usdc", sa.String(80), nullable=False),
        sa.Column("low_usdc", sa.String(80), nullable=False),
        sa.Column("high_usdc", sa.String(80), nullable=False),
        sa.Column("vnd_per_usdc", sa.Integer(), nullable=False),
        sa.Column("contributions_json", sa.Text(), nullable=False),
        sa.Column("model_version", sa.String(64), nullable=False),
        sa.Column("model_hash", sa.String(66), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_ai_valuations_real_estate_id", "ai_valuations", ["real_estate_id"])
    op.create_table(
        "appraisals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("ai_valuation_id", sa.Integer(), sa.ForeignKey("ai_valuations.id"), nullable=True),
        sa.Column("oracle_address", sa.String(42), nullable=False),
        sa.Column("asset_address", sa.String(42), nullable=False),
        sa.Column("appraiser", sa.String(42), nullable=False),
        sa.Column("value_usdc", sa.String(80), nullable=False),
        sa.Column("ai_estimate_usdc", sa.String(80), nullable=False),
        sa.Column("ai_low_usdc", sa.String(80), nullable=False),
        sa.Column("ai_high_usdc", sa.String(80), nullable=False),
        sa.Column("model_hash", sa.String(66), nullable=False),
        sa.Column("report_hash", sa.String(66), nullable=False),
        sa.Column("report_cid", sa.String(128), nullable=False, server_default=""),
        sa.Column("issued_at", sa.Integer(), nullable=False),
        sa.Column("valid_until", sa.Integer(), nullable=False),
        sa.Column("nonce", sa.String(80), nullable=False),
        sa.Column("signature", sa.String(140), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        # pending -> recorded | rejected (relay failed for a reason that will not go away) | superseded
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("relay_tx", sa.String(66), nullable=True),
        sa.Column("relayed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_appraisals_real_estate_id", "appraisals", ["real_estate_id"])
    op.create_index("ix_appraisals_appraiser_nonce", "appraisals", ["oracle_address", "appraiser", "nonce"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_appraisals_appraiser_nonce", table_name="appraisals")
    op.drop_index("ix_appraisals_real_estate_id", table_name="appraisals")
    op.drop_table("appraisals")
    op.drop_index("ix_ai_valuations_real_estate_id", table_name="ai_valuations")
    op.drop_table("ai_valuations")
