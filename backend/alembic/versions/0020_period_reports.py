"""P2-06: period_reports + dividend tax / report link columns

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-13

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: Union[str, None] = "0019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "period_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("period", sa.String(16), nullable=False),
        sa.Column("income_raw", sa.String(80), nullable=False),
        sa.Column("expense_raw", sa.String(80), nullable=False),
        sa.Column("reserve_raw", sa.String(80), nullable=False),
        sa.Column("distributable_raw", sa.String(80), nullable=False),
        sa.Column("report_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("report_uri", sa.String(512), nullable=False, server_default=""),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("issuer_signature", sa.Text(), nullable=True),
        sa.Column("issuer_signed_at", sa.DateTime(), nullable=True),
        sa.Column("auditor_signature", sa.Text(), nullable=True),
        sa.Column("auditor_signed_at", sa.DateTime(), nullable=True),
        sa.Column("registry_tx", sa.String(66), nullable=True),
        sa.Column("zero_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("summary_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_period_reports_asset_id", "period_reports", ["asset_id"])
    op.create_index("ix_period_reports_period", "period_reports", ["period"])
    op.create_index("ix_period_reports_status", "period_reports", ["status"])
    op.create_index(
        "uq_period_reports_asset_period",
        "period_reports",
        ["asset_id", "period"],
        unique=True,
    )

    # SQLite needs batch mode to add columns / FKs on existing tables.
    with op.batch_alter_table("dividend_distributions") as batch:
        batch.add_column(sa.Column("period_report_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("tax_bps", sa.Integer(), nullable=False, server_default="0"))
        batch.create_foreign_key(
            "fk_dividend_distributions_period_report_id",
            "period_reports",
            ["period_report_id"],
            ["id"],
        )
        batch.create_index("ix_dividend_distributions_period_report_id", ["period_report_id"])

    with op.batch_alter_table("dividend_payouts") as batch:
        batch.add_column(sa.Column("gross_raw", sa.String(80), nullable=True))
        batch.add_column(sa.Column("tax_raw", sa.String(80), nullable=True))
        batch.add_column(sa.Column("net_raw", sa.String(80), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("dividend_payouts") as batch:
        batch.drop_column("net_raw")
        batch.drop_column("tax_raw")
        batch.drop_column("gross_raw")

    with op.batch_alter_table("dividend_distributions") as batch:
        batch.drop_index("ix_dividend_distributions_period_report_id")
        batch.drop_constraint("fk_dividend_distributions_period_report_id", type_="foreignkey")
        batch.drop_column("tax_bps")
        batch.drop_column("period_report_id")

    op.drop_index("uq_period_reports_asset_period", table_name="period_reports")
    op.drop_index("ix_period_reports_status", table_name="period_reports")
    op.drop_index("ix_period_reports_period", table_name="period_reports")
    op.drop_index("ix_period_reports_asset_id", table_name="period_reports")
    op.drop_table("period_reports")
