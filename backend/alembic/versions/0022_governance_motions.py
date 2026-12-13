"""P2-07: governance motion templates — stage workflow, comments, seconds

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-13

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: Union[str, None] = "0021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # SQLite batch_alter_table rejects unnamed FK constraints — columns only here.
    with op.batch_alter_table("governance_proposals") as batch:
        batch.add_column(sa.Column("template", sa.String(40), nullable=True))
        batch.add_column(sa.Column("stage", sa.String(24), nullable=True))
        batch.add_column(sa.Column("author_user_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("seconded_by", sa.String(42), nullable=True))
        batch.add_column(sa.Column("seconded_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("second_deadline", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("discussion_ends_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("payload_json", sa.Text(), nullable=True))
        batch.add_column(sa.Column("similarity_key", sa.String(160), nullable=True))
        batch.create_index("ix_governance_proposals_template", ["template"])
        batch.create_index("ix_governance_proposals_stage", ["stage"])
        batch.create_index("ix_governance_proposals_similarity_key", ["similarity_key"])

    op.create_table(
        "proposal_comments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("proposal_row_id", sa.Integer(), sa.ForeignKey("governance_proposals.id", name="fk_proposal_comments_proposal"), nullable=False),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id", name="fk_proposal_comments_author"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_proposal_comments_proposal_row_id", "proposal_comments", ["proposal_row_id"])
    op.create_index("ix_proposal_comments_author_id", "proposal_comments", ["author_id"])

    op.create_table(
        "proposal_seconds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("proposal_row_id", sa.Integer(), sa.ForeignKey("governance_proposals.id", name="fk_proposal_seconds_proposal"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", name="fk_proposal_seconds_user"), nullable=False),
        sa.Column("wallet", sa.String(42), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("proposal_row_id", "user_id", name="uq_proposal_second"),
    )
    op.create_index("ix_proposal_seconds_proposal_row_id", "proposal_seconds", ["proposal_row_id"])
    op.create_index("ix_proposal_seconds_user_id", "proposal_seconds", ["user_id"])


def downgrade() -> None:
    op.drop_table("proposal_seconds")
    op.drop_table("proposal_comments")
    with op.batch_alter_table("governance_proposals") as batch:
        batch.drop_index("ix_governance_proposals_similarity_key")
        batch.drop_index("ix_governance_proposals_stage")
        batch.drop_index("ix_governance_proposals_template")
        batch.drop_column("similarity_key")
        batch.drop_column("payload_json")
        batch.drop_column("discussion_ends_at")
        batch.drop_column("second_deadline")
        batch.drop_column("seconded_at")
        batch.drop_column("seconded_by")
        batch.drop_column("author_user_id")
        batch.drop_column("stage")
        batch.drop_column("template")
