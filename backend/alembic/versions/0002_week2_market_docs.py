"""week 2 marketplace, primary sale, property documents

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-16

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("real_estates", sa.Column("area_m2", sa.Float(), nullable=True))
    op.add_column(
        "real_estates",
        sa.Column("legal_status", sa.String(512), nullable=False, server_default=""),
    )
    op.add_column(
        "real_estates",
        sa.Column("metadata_cid", sa.String(128), nullable=False, server_default=""),
    )
    op.add_column(
        "real_estates",
        sa.Column("metadata_sha256", sa.String(80), nullable=False, server_default=""),
    )
    op.create_table(
        "property_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("filename", sa.String(256), nullable=False),
        sa.Column("cid", sa.String(128), nullable=False),
        sa.Column("sha256", sa.String(80), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "primary_sales",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False, unique=True),
        sa.Column("seller_address", sa.String(42), nullable=False),
        sa.Column("price_per_token", sa.String(80), nullable=False),
        sa.Column("inventory", sa.String(80), nullable=False),
        sa.Column("proceeds_receiver", sa.String(42), nullable=False),
        sa.Column("open", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("tx_hash", sa.String(66), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "market_listings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("chain_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("seller_address", sa.String(42), nullable=False),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("token_address", sa.String(42), nullable=False),
        sa.Column("amount", sa.String(80), nullable=False),
        sa.Column("remaining", sa.String(80), nullable=False),
        sa.Column("price_per_token", sa.String(80), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("list_tx_hash", sa.String(66), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("market_listings")
    op.drop_table("primary_sales")
    op.drop_table("property_documents")
    op.drop_column("real_estates", "metadata_sha256")
    op.drop_column("real_estates", "metadata_cid")
    op.drop_column("real_estates", "legal_status")
    op.drop_column("real_estates", "area_m2")
