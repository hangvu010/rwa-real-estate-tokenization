"""Add cover image fields to real_estates

Allows bundled free-use cover paths (/properties/...) and Issuer-uploaded
custom cover photos pinned to local IPFS (cover_cid + cover_mime).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-02

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("real_estates", sa.Column("cover_image", sa.String(256), nullable=False, server_default=""))
    op.add_column("real_estates", sa.Column("cover_cid", sa.String(128), nullable=False, server_default=""))
    op.add_column("real_estates", sa.Column("cover_mime", sa.String(64), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("real_estates", "cover_mime")
    op.drop_column("real_estates", "cover_cid")
    op.drop_column("real_estates", "cover_image")
