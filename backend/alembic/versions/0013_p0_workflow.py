"""P0 domain workflow: asset dossiers, SPV, offerings, investor KYC profiles, state-transition audit log

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-08

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "asset_dossiers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("issuer_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("state", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("subtype", sa.String(64), nullable=False, server_default=""),
        sa.Column("address", sa.String(512), nullable=False, server_default=""),
        sa.Column("area_m2", sa.Float(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("certificate_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("certificate_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("legal_checklist", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("valuation_raw", sa.String(80), nullable=False, server_default=""),
        sa.Column("valuation_valid_until", sa.DateTime(), nullable=True),
        sa.Column("max_supply_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=True),
        sa.Column("token_address", sa.String(42), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_asset_dossiers_issuer_id", "asset_dossiers", ["issuer_id"])
    op.create_index("ix_asset_dossiers_state", "asset_dossiers", ["state"])
    op.create_table(
        "spvs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("dossier_id", sa.Integer(), sa.ForeignKey("asset_dossiers.id"), nullable=False, unique=True),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("enterprise_code", sa.String(32), nullable=False, server_default=""),
        sa.Column("registered_address", sa.String(512), nullable=False, server_default=""),
        sa.Column("charter_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("wallet_address", sa.String(42), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "offerings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("dossier_id", sa.Integer(), sa.ForeignKey("asset_dossiers.id"), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("chain_offering_id", sa.Integer(), nullable=True),
        sa.Column("price_raw", sa.String(80), nullable=False, server_default="50000000"),
        sa.Column("soft_cap_tokens", sa.Integer(), nullable=False),
        sa.Column("hard_cap_tokens", sa.Integer(), nullable=False),
        sa.Column("min_purchase_tokens", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("tier1_max_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tier2_max_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("opens_at", sa.DateTime(), nullable=False),
        sa.Column("closes_at", sa.DateTime(), nullable=False),
        sa.Column("announced_at", sa.DateTime(), nullable=True),
        sa.Column("foreign_only", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("fee_bps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retained_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retained_lockup_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_offerings_dossier_id", "offerings", ["dossier_id"])
    op.create_index("ix_offerings_state", "offerings", ["state"])
    op.create_table(
        "investor_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False, unique=True),
        sa.Column("kyc_status", sa.String(16), nullable=False, server_default="none"),
        sa.Column("tier", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("residency_country", sa.Integer(), nullable=True),
        sa.Column("kyc_expires_at", sa.DateTime(), nullable=True),
        sa.Column("rejection_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(), nullable=True),
        sa.Column("onchain_identity", sa.String(42), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "state_transitions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("entity_type", sa.String(16), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("from_state", sa.String(32), nullable=False),
        sa.Column("to_state", sa.String(32), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("actor_role", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason_code", sa.String(64), nullable=False, server_default=""),
        sa.Column("attachment_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("tx_hash", sa.String(66), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("entry_hash", sa.String(64), nullable=False, unique=True),
    )
    op.create_index("ix_state_transitions_entity_type", "state_transitions", ["entity_type"])
    op.create_index("ix_state_transitions_entity_id", "state_transitions", ["entity_id"])


def downgrade() -> None:
    op.drop_table("state_transitions")
    op.drop_table("investor_profiles")
    op.drop_index("ix_offerings_state", "offerings")
    op.drop_index("ix_offerings_dossier_id", "offerings")
    op.drop_table("offerings")
    op.drop_table("spvs")
    op.drop_index("ix_asset_dossiers_state", "asset_dossiers")
    op.drop_index("ix_asset_dossiers_issuer_id", "asset_dossiers")
    op.drop_table("asset_dossiers")
