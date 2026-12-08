"""P1-04: KYC onboarding selfie + questionnaire on kyc_applications

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-08

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: Union[str, None] = "0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("kyc_applications") as batch:
        batch.add_column(sa.Column("selfie_sha256", sa.String(64), nullable=True))
        batch.add_column(sa.Column("selfie_enc", sa.Text(), nullable=True))
        batch.add_column(sa.Column("selfie_content_type", sa.String(128), nullable=True))
        batch.add_column(sa.Column("questionnaire_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("kyc_applications") as batch:
        batch.drop_column("questionnaire_json")
        batch.drop_column("selfie_content_type")
        batch.drop_column("selfie_enc")
        batch.drop_column("selfie_sha256")
