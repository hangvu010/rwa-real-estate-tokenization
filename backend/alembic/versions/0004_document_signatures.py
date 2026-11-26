"""EIP-712 document signatures

property_documents.doc_type (legal_deed | supporting) and the document_signatures table
(issuer attest, compliance review, investor purchase acknowledgement).

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "property_documents",
        sa.Column("doc_type", sa.String(32), nullable=False, server_default="supporting"),
    )
    # Deeds generated before this migration: POST /assets/{id}/documents/deed names them so.
    op.execute(
        "UPDATE property_documents SET doc_type = 'legal_deed' "
        "WHERE filename LIKE 'Ho_so_phap_ly_%' AND filename LIKE '%.docx'"
    )

    op.create_table(
        "document_signatures",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=False),
        sa.Column("document_id", sa.Integer(), sa.ForeignKey("property_documents.id"), nullable=True),
        sa.Column("signer_user_id", sa.Integer(), nullable=True),
        sa.Column("signer_address", sa.String(42), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("document_hash", sa.String(66), nullable=False),
        sa.Column("cid", sa.String(128), nullable=False, server_default=""),
        sa.Column("digest", sa.String(66), nullable=False),
        sa.Column("signature", sa.String(132), nullable=False),
        sa.Column("typed_data_json", sa.Text(), nullable=False),
        sa.Column("nonce", sa.Integer(), nullable=False),
        sa.Column("deadline", sa.Integer(), nullable=False),
        sa.Column("amount", sa.String(80), nullable=True),
        sa.Column("price_per_token", sa.String(80), nullable=True),
        sa.Column("signed_via", sa.String(16), nullable=False, server_default="lab"),
        sa.Column("status", sa.String(16), nullable=False, server_default="verified"),
        sa.Column("tx_hash", sa.String(66), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_document_signatures_real_estate_id", "document_signatures", ["real_estate_id"])
    op.create_index("ix_document_signatures_document_id", "document_signatures", ["document_id"])
    op.create_index("ix_document_signatures_signer_user_id", "document_signatures", ["signer_user_id"])
    op.create_index("ix_document_signatures_digest", "document_signatures", ["digest"])


def downgrade() -> None:
    op.drop_index("ix_document_signatures_digest", table_name="document_signatures")
    op.drop_index("ix_document_signatures_signer_user_id", table_name="document_signatures")
    op.drop_index("ix_document_signatures_document_id", table_name="document_signatures")
    op.drop_index("ix_document_signatures_real_estate_id", table_name="document_signatures")
    op.drop_table("document_signatures")
    with op.batch_alter_table("property_documents") as batch:
        batch.drop_column("doc_type")
