"""AML event index and risk alerts

chain_events + chain_sync_cursors (on-chain logs as ground truth), aml_alerts
(risk scores, rule flags, reviewer decisions) and aml_model_runs.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chain_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("chain_id", sa.Integer(), nullable=False),
        sa.Column("block_number", sa.Integer(), nullable=False),
        sa.Column("block_timestamp", sa.Integer(), nullable=False),
        sa.Column("tx_hash", sa.String(66), nullable=False),
        sa.Column("log_index", sa.Integer(), nullable=False),
        sa.Column("contract", sa.String(42), nullable=False),
        sa.Column("event_name", sa.String(64), nullable=False),
        sa.Column("token_address", sa.String(42), nullable=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=True),
        sa.Column("from_addr", sa.String(42), nullable=True),
        sa.Column("to_addr", sa.String(42), nullable=True),
        sa.Column("amount", sa.String(80), nullable=True),
        sa.Column("cost", sa.String(80), nullable=True),
        sa.Column("price_per_token", sa.String(80), nullable=True),
        sa.Column("listing_id", sa.Integer(), nullable=True),
        sa.Column("payload", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tx_hash", "log_index", name="uq_chain_events_tx_log"),
    )
    op.create_index("ix_chain_events_block", "chain_events", ["block_number"])
    op.create_index("ix_chain_events_token", "chain_events", ["token_address"])
    op.create_index("ix_chain_events_event", "chain_events", ["event_name"])
    op.create_index("ix_chain_events_real_estate_id", "chain_events", ["real_estate_id"])

    op.create_table(
        "chain_sync_cursors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cursor_key", sa.String(96), nullable=False, unique=True),
        sa.Column("contract_address", sa.String(42), nullable=False),
        sa.Column("last_block", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    op.create_table(
        "aml_alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("chain_events.id"), nullable=True),
        sa.Column("tx_hash", sa.String(66), nullable=False),
        sa.Column("log_index", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("wallet", sa.String(42), nullable=False),
        sa.Column("counterparty", sa.String(42), nullable=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=True),
        sa.Column("token_address", sa.String(42), nullable=True),
        sa.Column("amount", sa.String(80), nullable=True),
        sa.Column("cost", sa.String(80), nullable=True),
        sa.Column("price_per_token", sa.String(80), nullable=True),
        sa.Column("block_number", sa.Integer(), nullable=True),
        sa.Column("block_timestamp", sa.Integer(), nullable=True),
        sa.Column("risk_score", sa.Float(), nullable=False),
        sa.Column("iforest_score", sa.Float(), nullable=True),
        sa.Column("rule_flags", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("feature_vector", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("contributions", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("model_version", sa.String(64), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("reviewer_id", sa.Integer(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("report_hash", sa.String(66), nullable=True),
        sa.Column("anchor_tx_hash", sa.String(66), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tx_hash", "log_index", name="uq_aml_alerts_tx_log"),
    )
    op.create_index("ix_aml_alerts_status", "aml_alerts", ["status"])
    op.create_index("ix_aml_alerts_wallet", "aml_alerts", ["wallet"])
    op.create_index("ix_aml_alerts_risk", "aml_alerts", ["risk_score"])

    op.create_table(
        "aml_model_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("model_version", sa.String(64), nullable=False),
        sa.Column("n_train", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("metrics_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("trained_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("aml_model_runs")
    op.drop_index("ix_aml_alerts_risk", table_name="aml_alerts")
    op.drop_index("ix_aml_alerts_wallet", table_name="aml_alerts")
    op.drop_index("ix_aml_alerts_status", table_name="aml_alerts")
    op.drop_table("aml_alerts")
    op.drop_table("chain_sync_cursors")
    op.drop_index("ix_chain_events_real_estate_id", table_name="chain_events")
    op.drop_index("ix_chain_events_event", table_name="chain_events")
    op.drop_index("ix_chain_events_token", table_name="chain_events")
    op.drop_index("ix_chain_events_block", table_name="chain_events")
    op.drop_table("chain_events")
