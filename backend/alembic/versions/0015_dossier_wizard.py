"""P1-03: dossier wizard fields, dossier_documents, SPV extras

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-08

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: Union[str, None] = "0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("asset_dossiers") as batch:
        batch.add_column(sa.Column("province", sa.String(128), nullable=False, server_default=""))
        batch.add_column(sa.Column("commune", sa.String(128), nullable=False, server_default=""))
        batch.add_column(sa.Column("lat", sa.Float(), nullable=True))
        batch.add_column(sa.Column("lng", sa.Float(), nullable=True))
        batch.add_column(sa.Column("land_area_m2", sa.Float(), nullable=True))
        batch.add_column(sa.Column("floor_area_m2", sa.Float(), nullable=True))
        batch.add_column(sa.Column("year_built", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("floors", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("condition", sa.String(256), nullable=False, server_default=""))
        batch.add_column(sa.Column("certificate_issue_no", sa.String(64), nullable=False, server_default=""))
        batch.add_column(sa.Column("parcel_no", sa.String(64), nullable=False, server_default=""))
        batch.add_column(sa.Column("map_sheet", sa.String(64), nullable=False, server_default=""))
        batch.add_column(sa.Column("land_purpose", sa.String(128), nullable=False, server_default=""))
        batch.add_column(sa.Column("land_term", sa.String(128), nullable=False, server_default=""))
        batch.add_column(sa.Column("ownership_form", sa.String(128), nullable=False, server_default=""))
        batch.add_column(sa.Column("owner_name", sa.String(256), nullable=False, server_default=""))
        batch.add_column(sa.Column("owner_legal", sa.JSON(), nullable=False, server_default=sa.text("'{}'")))
        batch.add_column(sa.Column("appraisals_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")))
        batch.add_column(sa.Column("ai_valuation_raw", sa.String(80), nullable=False, server_default=""))
        batch.add_column(sa.Column("terms_draft", sa.JSON(), nullable=False, server_default=sa.text("'{}'")))
        batch.add_column(sa.Column("expected_yield_bps", sa.Integer(), nullable=False, server_default="0"))

    with op.batch_alter_table("spvs") as batch:
        batch.add_column(sa.Column("charter_capital_raw", sa.String(80), nullable=False, server_default=""))
        batch.add_column(sa.Column("representative_name", sa.String(256), nullable=False, server_default=""))
        batch.add_column(sa.Column("transfer_contract_sha256", sa.String(64), nullable=False, server_default=""))
        batch.add_column(sa.Column("spv_certificate_sha256", sa.String(64), nullable=False, server_default=""))

    op.create_table(
        "dossier_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("dossier_id", sa.Integer(), sa.ForeignKey("asset_dossiers.id"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False, server_default="other"),
        sa.Column("filename", sa.String(256), nullable=False),
        sa.Column("cid", sa.String(128), nullable=False, server_default=""),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False, server_default="application/octet-stream"),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_dossier_documents_dossier_id", "dossier_documents", ["dossier_id"])
    op.create_index("ix_dossier_documents_kind", "dossier_documents", ["kind"])


def downgrade() -> None:
    op.drop_index("ix_dossier_documents_kind", "dossier_documents")
    op.drop_index("ix_dossier_documents_dossier_id", "dossier_documents")
    op.drop_table("dossier_documents")
    with op.batch_alter_table("spvs") as batch:
        batch.drop_column("spv_certificate_sha256")
        batch.drop_column("transfer_contract_sha256")
        batch.drop_column("representative_name")
        batch.drop_column("charter_capital_raw")
    with op.batch_alter_table("asset_dossiers") as batch:
        for col in (
            "expected_yield_bps", "terms_draft", "ai_valuation_raw", "appraisals_json", "owner_legal",
            "owner_name", "ownership_form", "land_term", "land_purpose", "map_sheet", "parcel_no",
            "certificate_issue_no", "condition", "floors", "year_built", "floor_area_m2", "land_area_m2",
            "lng", "lat", "commune", "province",
        ):
            batch.drop_column(col)
