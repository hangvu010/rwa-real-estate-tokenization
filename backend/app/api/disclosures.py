"""P3-03: Disclosures API — periodic / extraordinary announcements with optional trading halt."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models.db import User, get_db
from app.services import disclosures as svc
from app.services.auth import require_role

router = APIRouter(prefix="/disclosures", tags=["disclosures"])


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except svc.DisclosureError as exc:
        svc.raise_http(exc)


class CreateDisclosureBody(BaseModel):
    category: str = Field(..., min_length=1)
    kind: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    body: str = ""
    period: str | None = None
    file_sha256: str = Field(..., min_length=64, max_length=66)
    file_uri: str = ""
    halt_trading: bool = False


@router.post("/assets/{asset_id}")
def post_draft(
    asset_id: int,
    body: CreateDisclosureBody,
    user: User = Depends(require_role("issuer", "admin")),
    db: Session = Depends(get_db),
):
    return _call(
        svc.create_draft,
        db,
        user,
        asset_id,
        category=body.category,
        kind=body.kind,
        title=body.title,
        body=body.body,
        period=body.period,
        file_sha256=body.file_sha256,
        file_uri=body.file_uri,
        halt_trading=body.halt_trading,
    )


@router.get("/assets/{asset_id}/due")
def get_due(
    asset_id: int,
    user: User = Depends(require_role("issuer", "admin", "compliance", "auditor", "property_manager")),
    db: Session = Depends(get_db),
):
    return _call(svc.due_reports, db, asset_id, user)


@router.get("/assets/{asset_id}")
def get_list(
    asset_id: int,
    user: User = Depends(
        require_role("issuer", "admin", "investor", "compliance", "auditor", "property_manager", "appraiser")
    ),
    db: Session = Depends(get_db),
):
    return _call(svc.list_for_asset, db, asset_id, user)


@router.post("/{disclosure_id}/publish")
def post_publish(
    disclosure_id: int,
    user: User = Depends(require_role("issuer", "admin")),
    db: Session = Depends(get_db),
):
    return _call(svc.publish, db, user, disclosure_id)


@router.get("/{disclosure_id}/verify")
def get_verify(
    disclosure_id: int,
    file_sha256: str | None = Query(default=None, min_length=64, max_length=66),
    user: User = Depends(
        require_role("issuer", "admin", "investor", "compliance", "auditor", "property_manager", "appraiser")
    ),
    db: Session = Depends(get_db),
):
    return _call(svc.verify, db, disclosure_id, user, provided_sha256=file_sha256)


@router.get("/{disclosure_id}")
def get_one(
    disclosure_id: int,
    user: User = Depends(
        require_role("issuer", "admin", "investor", "compliance", "auditor", "property_manager", "appraiser")
    ),
    db: Session = Depends(get_db),
):
    return _call(svc.get_one, db, disclosure_id, user)
