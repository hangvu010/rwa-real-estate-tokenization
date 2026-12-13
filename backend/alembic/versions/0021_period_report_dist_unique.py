"""P2-06 follow-up: unique dividend_distributions.period_report_id

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-13

"""

from typing import Sequence, Union

from alembic import op

revision: str = "0021"
down_revision: Union[str, None] = "0020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # SQLite UNIQUE allows multiple NULLs, so legacy rows without a report stay fine.
    with op.batch_alter_table("dividend_distributions") as batch:
        batch.create_unique_constraint(
            "uq_dividend_distributions_period_report_id",
            ["period_report_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("dividend_distributions") as batch:
        batch.drop_constraint("uq_dividend_distributions_period_report_id", type_="unique")
