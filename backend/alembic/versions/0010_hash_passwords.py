"""Hash every remaining plaintext password, then drop users.password

Before 0010 the 5 seeded lab accounts kept the plaintext lab password in users.password (only
self-registered accounts had password_hash). Each row without a hash gets a salted PBKDF2-SHA256
hash of its old value, then the plaintext column is dropped. Downgrade re-adds the column empty
("!" never matches a login); plaintext passwords cannot be recovered.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-07

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.services.crypto import hash_password

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, password FROM users WHERE password_hash IS NULL OR password_hash = ''")).fetchall()
    for user_id, plain in rows:
        bind.execute(
            sa.text("UPDATE users SET password_hash = :h WHERE id = :id"),
            {"h": hash_password(plain or ""), "id": user_id},
        )
    with op.batch_alter_table("users") as batch:
        batch.drop_column("password")


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("password", sa.String(128), nullable=False, server_default="!"))
