"""P2-02: off-chain order book tables (orders, order_fills, asset_trading_halts)

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-09

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: Union[str, None] = "0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("maker", sa.String(42), nullable=False),
        sa.Column("maker_identity", sa.String(42), nullable=True),
        sa.Column("asset_token", sa.String(42), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("amount_raw", sa.String(80), nullable=False),
        sa.Column("filled_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("price_raw", sa.String(80), nullable=False),
        sa.Column("expiry", sa.BigInteger(), nullable=False),
        sa.Column("nonce", sa.BigInteger(), nullable=False),
        sa.Column("salt", sa.String(80), nullable=False),
        sa.Column("order_hash", sa.String(66), nullable=False),
        sa.Column("signature", sa.String(140), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("pre_halt_status", sa.String(24), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_orders_asset_id", "orders", ["asset_id"])
    op.create_index("ix_orders_user_id", "orders", ["user_id"])
    op.create_index("ix_orders_maker", "orders", ["maker"])
    op.create_index("ix_orders_maker_identity", "orders", ["maker_identity"])
    op.create_index("ix_orders_asset_token", "orders", ["asset_token"])
    op.create_index("ix_orders_order_hash", "orders", ["order_hash"], unique=True)
    op.create_index("ix_orders_status", "orders", ["status"])

    op.create_table(
        "order_fills",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("buy_order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("sell_order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("fill_amount_raw", sa.String(80), nullable=False),
        sa.Column("price_raw", sa.String(80), nullable=False),
        sa.Column("cost_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("tx_hash", sa.String(66), nullable=True),
        sa.Column("fee_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("tax_raw", sa.String(80), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_order_fills_asset_id", "order_fills", ["asset_id"])
    op.create_index("ix_order_fills_buy_order_id", "order_fills", ["buy_order_id"])
    op.create_index("ix_order_fills_sell_order_id", "order_fills", ["sell_order_id"])
    op.create_index("ix_order_fills_status", "order_fills", ["status"])
    op.create_index("ix_order_fills_tx_hash", "order_fills", ["tx_hash"])

    op.create_table(
        "asset_trading_halts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("halted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("actor", sa.String(128), nullable=False, server_default=""),
        sa.Column("tx_hash", sa.String(66), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_asset_trading_halts_asset_id", "asset_trading_halts", ["asset_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_asset_trading_halts_asset_id", table_name="asset_trading_halts")
    op.drop_table("asset_trading_halts")

    op.drop_index("ix_order_fills_tx_hash", table_name="order_fills")
    op.drop_index("ix_order_fills_status", table_name="order_fills")
    op.drop_index("ix_order_fills_sell_order_id", table_name="order_fills")
    op.drop_index("ix_order_fills_buy_order_id", table_name="order_fills")
    op.drop_index("ix_order_fills_asset_id", table_name="order_fills")
    op.drop_table("order_fills")

    op.drop_index("ix_orders_status", table_name="orders")
    op.drop_index("ix_orders_order_hash", table_name="orders")
    op.drop_index("ix_orders_asset_token", table_name="orders")
    op.drop_index("ix_orders_maker_identity", table_name="orders")
    op.drop_index("ix_orders_maker", table_name="orders")
    op.drop_index("ix_orders_user_id", table_name="orders")
    op.drop_index("ix_orders_asset_id", table_name="orders")
    op.drop_table("orders")
