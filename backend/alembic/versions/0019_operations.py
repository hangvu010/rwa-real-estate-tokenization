"""P2-05: operations tables (leases, ledger_entries, reserve_policies, incidents)

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-13

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: Union[str, None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "leases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("tenant_name", sa.String(256), nullable=False),
        sa.Column("tenant_tax_code", sa.String(64), nullable=True),
        sa.Column("rent_raw", sa.String(80), nullable=False),
        sa.Column("deposit_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("payment_period", sa.String(16), nullable=False),
        sa.Column("escalation_json", sa.Text(), nullable=False, server_default=""),
        sa.Column("file_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("file_uri", sa.String(512), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_leases_asset_id", "leases", ["asset_id"])
    op.create_index("ix_leases_status", "leases", ["status"])

    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("lease_id", sa.Integer(), sa.ForeignKey("leases.id"), nullable=True),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("amount_raw", sa.String(80), nullable=False),
        sa.Column("currency_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("doc_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("doc_uri", sa.String(512), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("voided", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("void_reason", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index("ix_ledger_entries_asset_id", "ledger_entries", ["asset_id"])
    op.create_index("ix_ledger_entries_lease_id", "ledger_entries", ["lease_id"])
    op.create_index("ix_ledger_entries_period", "ledger_entries", ["period"])

    op.create_table(
        "reserve_policies",
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), primary_key=True),
        sa.Column("vacancy_bps", sa.Integer(), nullable=False),
        sa.Column("maintenance_bps", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "incidents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("photo_sha256_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("quote_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("proposal_ref", sa.String(128), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_incidents_asset_id", "incidents", ["asset_id"])
    op.create_index("ix_incidents_status", "incidents", ["status"])


def downgrade() -> None:
    op.drop_index("ix_incidents_status", table_name="incidents")
    op.drop_index("ix_incidents_asset_id", table_name="incidents")
    op.drop_table("incidents")

    op.drop_table("reserve_policies")

    op.drop_index("ix_ledger_entries_period", table_name="ledger_entries")
    op.drop_index("ix_ledger_entries_lease_id", table_name="ledger_entries")
    op.drop_index("ix_ledger_entries_asset_id", table_name="ledger_entries")
    op.drop_table("ledger_entries")

    op.drop_index("ix_leases_status", table_name="leases")
    op.drop_index("ix_leases_asset_id", table_name="leases")
    op.drop_table("leases")
