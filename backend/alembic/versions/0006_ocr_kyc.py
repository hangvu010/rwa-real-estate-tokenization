"""OCR extractions for KYC CCCD and legal documents

ocr_extractions stores SHA-256 of images + extracted fields (CCCD PII encrypted).
Images are not written to IPFS or the chain. kyc_applications and
document_signatures gain an ocr_fields_hash for the confirmation record.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ocr_extractions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("kyc_application_id", sa.Integer(), sa.ForeignKey("kyc_applications.id"), nullable=True),
        sa.Column("real_estate_id", sa.Integer(), sa.ForeignKey("real_estates.id"), nullable=True),
        sa.Column("property_document_id", sa.Integer(), sa.ForeignKey("property_documents.id"), nullable=True),
        sa.Column("image_sha256", sa.String(80), nullable=False, server_default=""),
        sa.Column("back_image_sha256", sa.String(80), nullable=True),
        sa.Column("image_enc", sa.Text(), nullable=True),
        sa.Column("back_image_enc", sa.Text(), nullable=True),
        sa.Column("extracted_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("extracted_enc", sa.Text(), nullable=True),
        sa.Column("warnings_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("raw_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("fields_hash", sa.String(66), nullable=True),
        sa.Column("engine", sa.String(64), nullable=False, server_default="tesseract-vie"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("confirmed_by", sa.Integer(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_ocr_extractions_user_id", "ocr_extractions", ["user_id"])
    op.create_index("ix_ocr_extractions_kyc_application_id", "ocr_extractions", ["kyc_application_id"])
    op.create_index("ix_ocr_extractions_real_estate_id", "ocr_extractions", ["real_estate_id"])
    op.create_index("ix_ocr_extractions_property_document_id", "ocr_extractions", ["property_document_id"])
    op.add_column("kyc_applications", sa.Column("ocr_extraction_id", sa.Integer(), nullable=True))
    op.add_column("kyc_applications", sa.Column("ocr_fields_hash", sa.String(66), nullable=True))
    op.add_column("kyc_applications", sa.Column("ocr_attestation_json", sa.Text(), nullable=True))
    op.add_column("kyc_applications", sa.Column("ocr_attestation_sig", sa.String(132), nullable=True))
    op.add_column("kyc_applications", sa.Column("ocr_attestation_digest", sa.String(66), nullable=True))
    op.add_column("document_signatures", sa.Column("ocr_fields_hash", sa.String(66), nullable=True))


def downgrade() -> None:
    op.drop_column("document_signatures", "ocr_fields_hash")
    op.drop_column("kyc_applications", "ocr_attestation_digest")
    op.drop_column("kyc_applications", "ocr_attestation_sig")
    op.drop_column("kyc_applications", "ocr_attestation_json")
    op.drop_column("kyc_applications", "ocr_fields_hash")
    op.drop_column("kyc_applications", "ocr_extraction_id")
    op.drop_index("ix_ocr_extractions_property_document_id", table_name="ocr_extractions")
    op.drop_index("ix_ocr_extractions_real_estate_id", table_name="ocr_extractions")
    op.drop_index("ix_ocr_extractions_kyc_application_id", table_name="ocr_extractions")
    op.drop_index("ix_ocr_extractions_user_id", table_name="ocr_extractions")
    op.drop_table("ocr_extractions")
