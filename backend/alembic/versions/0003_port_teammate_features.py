"""teammate port: drafts, valuation, registration, notifications, dividends, OTP

Draft real estates and the valuation cache, self-registered accounts (CCCD encrypted),
notifications, dividend distributions and payouts, payment OTP and the email log.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.String(256), nullable=True))
    op.add_column("users", sa.Column("email", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("full_name", sa.String(256), nullable=True))
    op.add_column("users", sa.Column("cccd_enc", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("cccd_last4", sa.String(8), nullable=True))
    op.add_column(
        "users",
        sa.Column("self_registered", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    # SQLite cannot ALTER in a UNIQUE constraint; a unique index does the same (NULLs allowed).
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.add_column("kyc_applications", sa.Column("id_number_enc", sa.Text(), nullable=True))

    op.add_column(
        "real_estates",
        sa.Column("status", sa.String(32), nullable=False, server_default="tokenized"),
    )
    op.add_column(
        "real_estates",
        sa.Column("valuation", sa.String(80), nullable=False, server_default=""),
    )

    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("tx_hash", sa.String(66), nullable=True),
        sa.Column("link", sa.String(256), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])

    op.create_table(
        "dividend_distributions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("token_address", sa.String(42), nullable=False),
        sa.Column("period_label", sa.String(120), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("total_amount", sa.String(80), nullable=False),
        sa.Column("distributed_amount", sa.String(80), nullable=False),
        sa.Column("snapshot_block", sa.Integer(), nullable=False),
        sa.Column("eligible_supply", sa.String(80), nullable=False),
        sa.Column("recipients_count", sa.Integer(), nullable=False),
        sa.Column("excluded_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("distributed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_dividend_distributions_real_estate_id", "dividend_distributions", ["real_estate_id"])

    op.create_table(
        "dividend_payouts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "distribution_id", sa.Integer(), sa.ForeignKey("dividend_distributions.id"), nullable=False
        ),
        sa.Column("investor_id", sa.Integer(), nullable=True),
        sa.Column("investor_address", sa.String(42), nullable=False),
        sa.Column("balance", sa.String(80), nullable=False),
        sa.Column("share_bps", sa.Integer(), nullable=False),
        sa.Column("amount", sa.String(80), nullable=False),
        sa.Column("tx_hash", sa.String(66), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_dividend_payouts_distribution_id", "dividend_payouts", ["distribution_id"])
    op.create_index("ix_dividend_payouts_investor_id", "dividend_payouts", ["investor_id"])
    op.create_index("ix_dividend_payouts_investor_address", "dividend_payouts", ["investor_address"])

    op.create_table(
        "email_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("recipient", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("tx_hash", sa.String(66), nullable=True),
        sa.Column("delivery", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_email_logs_user_id", "email_logs", ["user_id"])

    op.create_table(
        "payment_otps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("public_id", sa.String(36), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("tx_type", sa.String(20), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.String(80), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("salt", sa.String(32), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_payment_otps_public_id", "payment_otps", ["public_id"], unique=True)
    op.create_index("ix_payment_otps_user_id", "payment_otps", ["user_id"])


def downgrade() -> None:
    op.drop_table("payment_otps")
    op.drop_table("email_logs")
    op.drop_table("dividend_payouts")
    op.drop_table("dividend_distributions")
    op.drop_table("notifications")
    with op.batch_alter_table("kyc_applications") as batch:
        batch.drop_column("id_number_enc")
    with op.batch_alter_table("real_estates") as batch:
        batch.drop_column("valuation")
        batch.drop_column("status")
    op.drop_index("ix_users_email", table_name="users")
    with op.batch_alter_table("users") as batch:
        for col in ("self_registered", "cccd_last4", "cccd_enc", "full_name", "email", "password_hash"):
            batch.drop_column(col)
