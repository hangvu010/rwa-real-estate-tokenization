"""P0 workflow API: asset dossiers, offerings, investor KYC tier/status and the audit log.

State changes only go through POST .../transitions, which applies the state machines in
app/services/workflow.py (allowed edge, role, ownership, reason, guard) and writes the
hash-chained audit log. Chain outcomes (offering opened / succeeded / failed / settled, KYC
expiry) are "system" moves and cannot be requested here."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.i18n import tr
from app.models.db import AssetDossier, DossierDocument, InvestorProfile, Offering, Spv, StateTransition, User, get_db
from app.services import audit_anchor
from app.services import offerings as offering_svc
from app.services import workflow as wf
from app.services.auth import require_role
from app.services.documents import MAX_UPLOAD_BYTES, safe_filename

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/workflow", tags=["workflow"])

EDITABLE = ("draft", "needs_info")
STAFF = ("compliance", "admin")
DOC_KINDS = ("photo", "inspection", "certificate", "legal", "other")
SHA256_RE = r"^([0-9a-f]{64})?$"


def _err(e: wf.TransitionError) -> HTTPException:
    status = 403 if e.code in ("forbidden_role", "not_owner") else 422 if e.code == "invalid_terms" else 409
    return HTTPException(status_code=status, detail=e.as_detail())


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() + "Z" if v else None


def _row(t: StateTransition) -> dict:
    return {
        "id": t.id, "from_state": t.from_state, "to_state": t.to_state, "actor_id": t.actor_id,
        "actor_role": t.actor_role, "reason": t.reason, "reason_code": t.reason_code,
        "attachment_sha256": t.attachment_sha256, "tx_hash": t.tx_hash, "created_at": _iso(t.created_at),
        "entry_hash": t.entry_hash,
    }


def _offering(o: Offering, user: User | None = None) -> dict:
    return {
        "id": o.id, "dossier_id": o.dossier_id, "state": o.state, "price_raw": o.price_raw,
        "soft_cap_tokens": o.soft_cap_tokens, "hard_cap_tokens": o.hard_cap_tokens,
        "min_purchase_tokens": o.min_purchase_tokens, "tier1_max_tokens": o.tier1_max_tokens,
        "tier2_max_tokens": o.tier2_max_tokens, "opens_at": _iso(o.opens_at), "closes_at": _iso(o.closes_at),
        "announced_at": _iso(o.announced_at), "foreign_only": o.foreign_only, "fee_bps": o.fee_bps,
        "retained_tokens": o.retained_tokens, "retained_lockup_days": o.retained_lockup_days,
        "chain_offering_id": o.chain_offering_id,
        "allowed_transitions": wf.allowed(o, user) if user is not None else [],
    }


def _latest_offering(d: AssetDossier) -> dict | None:
    o = max(d.offerings, key=lambda x: x.id, default=None)
    return None if o is None else {"id": o.id, "state": o.state}


def _doc(doc: DossierDocument) -> dict:
    return {
        "id": doc.id, "dossier_id": doc.dossier_id, "kind": doc.kind, "filename": doc.filename,
        "cid": doc.cid, "sha256": doc.sha256, "content_type": doc.content_type,
        "size_bytes": doc.size_bytes, "created_at": _iso(doc.created_at),
    }


def _spv(s: Spv) -> dict:
    return {
        "name": s.name, "enterprise_code": s.enterprise_code, "status": s.status,
        "registered_address": s.registered_address, "charter_sha256": s.charter_sha256,
        "wallet_address": s.wallet_address, "charter_capital_raw": s.charter_capital_raw,
        "representative_name": s.representative_name,
        "transfer_contract_sha256": s.transfer_contract_sha256,
        "spv_certificate_sha256": s.spv_certificate_sha256,
    }


def _dossier(db: Session, d: AssetDossier, user: User, full: bool = False) -> dict:
    out = {
        "id": d.id, "issuer_id": d.issuer_id, "state": d.state, "title": d.title, "subtype": d.subtype,
        "address": d.address, "area_m2": d.area_m2, "description": d.description,
        "province": d.province, "commune": d.commune, "lat": d.lat, "lng": d.lng,
        "land_area_m2": d.land_area_m2, "floor_area_m2": d.floor_area_m2,
        "year_built": d.year_built, "floors": d.floors, "condition": d.condition,
        "certificate_no": d.certificate_no, "certificate_sha256": d.certificate_sha256,
        "certificate_issue_no": d.certificate_issue_no, "parcel_no": d.parcel_no, "map_sheet": d.map_sheet,
        "land_purpose": d.land_purpose, "land_term": d.land_term, "ownership_form": d.ownership_form,
        "owner_name": d.owner_name, "owner_legal": d.owner_legal or {},
        "max_supply_tokens": d.max_supply_tokens, "valuation_raw": d.valuation_raw,
        "valuation_valid_until": _iso(d.valuation_valid_until), "legal_checklist": d.legal_checklist or {},
        "appraisals": list(d.appraisals_json or []), "ai_valuation_raw": d.ai_valuation_raw,
        "terms_draft": d.terms_draft or {}, "expected_yield_bps": d.expected_yield_bps,
        "documents": [_doc(x) for x in (d.documents or [])],
        "spv": None if d.spv is None else _spv(d.spv),
        "allowed_transitions": wf.allowed(d, user),
        "token_address": d.token_address, "real_estate_id": d.real_estate_id,
        "updated_at": _iso(d.updated_at),
        # Latest offering in short, so list screens can show the next action without a second request.
        "offering": _latest_offering(d),
        "completeness": wf.wizard_completeness(d),
    }
    if full:
        out["timeline"] = [_row(t) for t in wf.timeline(db, "asset", d.id)]
        out["offerings"] = [_offering(o, user) for o in d.offerings]
    return out


def _get_dossier(db: Session, did: int, user: User) -> AssetDossier:
    d = db.get(AssetDossier, did)
    if d is None or (user.role_label == "issuer" and d.issuer_id != user.id):
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy hồ sơ tài sản.", "Property dossier not found."))
    return d


# ---------------------------------------------------------------- dossiers


class DossierIn(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    subtype: str = Field(default="", max_length=64)
    address: str = Field(default="", max_length=512)
    area_m2: float | None = Field(default=None, gt=0)
    description: str = ""
    certificate_no: str = Field(default="", max_length=64)
    certificate_sha256: str = Field(default="", pattern=SHA256_RE)
    max_supply_tokens: int = Field(default=0, ge=0)
    province: str = Field(default="", max_length=128)
    commune: str = Field(default="", max_length=128)
    lat: float | None = None
    lng: float | None = None
    land_area_m2: float | None = Field(default=None, ge=0)
    floor_area_m2: float | None = Field(default=None, ge=0)
    year_built: int | None = Field(default=None, ge=1800, le=2100)
    floors: int | None = Field(default=None, ge=0, le=200)
    condition: str = Field(default="", max_length=256)


class DossierPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=256)
    subtype: str | None = Field(default=None, max_length=64)
    address: str | None = Field(default=None, max_length=512)
    area_m2: float | None = Field(default=None, gt=0)
    description: str | None = None
    certificate_no: str | None = Field(default=None, max_length=64)
    certificate_sha256: str | None = Field(default=None, pattern=SHA256_RE)
    max_supply_tokens: int | None = Field(default=None, ge=0)
    province: str | None = Field(default=None, max_length=128)
    commune: str | None = Field(default=None, max_length=128)
    lat: float | None = None
    lng: float | None = None
    land_area_m2: float | None = Field(default=None, ge=0)
    floor_area_m2: float | None = Field(default=None, ge=0)
    year_built: int | None = Field(default=None, ge=1800, le=2100)
    floors: int | None = Field(default=None, ge=0, le=200)
    condition: str | None = Field(default=None, max_length=256)
    certificate_issue_no: str | None = Field(default=None, max_length=64)
    parcel_no: str | None = Field(default=None, max_length=64)
    map_sheet: str | None = Field(default=None, max_length=64)
    land_purpose: str | None = Field(default=None, max_length=128)
    land_term: str | None = Field(default=None, max_length=128)
    ownership_form: str | None = Field(default=None, max_length=128)
    owner_name: str | None = Field(default=None, max_length=256)
    owner_legal: dict[str, bool] | None = None
    ai_valuation_raw: str | None = Field(default=None, pattern=r"^([0-9]+)?$")
    expected_yield_bps: int | None = Field(default=None, ge=0, le=100_000)
    terms_draft: dict | None = None


class SpvIn(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    enterprise_code: str = Field(default="", max_length=32)
    registered_address: str = Field(default="", max_length=512)
    charter_sha256: str = Field(default="", pattern=SHA256_RE)
    wallet_address: str | None = Field(default=None, pattern=r"^0x[0-9a-fA-F]{40}$")
    charter_capital_raw: str = Field(default="", pattern=r"^([0-9]+)?$")
    representative_name: str = Field(default="", max_length=256)
    transfer_contract_sha256: str = Field(default="", pattern=SHA256_RE)
    spv_certificate_sha256: str = Field(default="", pattern=SHA256_RE)

    @field_validator("wallet_address", mode="before")
    @classmethod
    def _empty_wallet_to_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class ChecklistItem(BaseModel):
    passed: bool
    note: str = ""


class LegalReviewIn(BaseModel):
    legal_checklist: dict[str, ChecklistItem] | None = None
    valuation_raw: str | None = Field(default=None, pattern=r"^[0-9]+$")
    valuation_valid_until: datetime | None = None
    spv_status: str | None = Field(default=None, pattern=r"^(pending|registered)$")


class AppraisalIn(BaseModel):
    appraiser: str = Field(min_length=1, max_length=256)
    value_raw: str = Field(pattern=r"^[0-9]+$")
    report_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    valid_until: datetime | None = None
    signature: str = Field(min_length=1, max_length=200)


class AppraisalsIn(BaseModel):
    appraisals: list[AppraisalIn] = Field(default_factory=list)


class DocMetaIn(BaseModel):
    kind: str = Field(pattern=r"^(photo|inspection|certificate|legal|other)$")
    filename: str = Field(min_length=1, max_length=256)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_type: str = Field(default="application/octet-stream", max_length=128)
    size_bytes: int = Field(default=0, ge=0)
    cid: str = Field(default="", max_length=128)


class TransitionIn(BaseModel):
    to: str = Field(min_length=1, max_length=32)
    reason: str = Field(default="", max_length=2000)
    reason_code: str = Field(default="", max_length=64)
    attachment_sha256: str = Field(default="", pattern=SHA256_RE)
    tx_hash: str = Field(default="", pattern=r"^(0x[0-9a-fA-F]{64})?$")
    # When true, also require the 7-step wizard completeness (P1-03). Omitted by legacy clients.
    wizard: bool = False


@router.post("/dossiers", status_code=201)
def create_dossier(body: DossierIn, user: User = Depends(require_role("issuer")), db: Session = Depends(get_db)):
    d = AssetDossier(
        issuer_id=user.id, state="draft", legal_checklist={}, owner_legal={}, appraisals_json=[],
        terms_draft={}, **body.model_dump(),
    )
    db.add(d)
    db.commit()
    db.refresh(d)
    return _dossier(db, d, user)


@router.get("/dossiers")
def list_dossiers(state: str | None = None, user: User = Depends(require_role("issuer", *STAFF, "auditor", "appraiser")),
                  db: Session = Depends(get_db)):
    q = db.query(AssetDossier)
    if user.role_label == "issuer":
        q = q.filter(AssetDossier.issuer_id == user.id)
    if state:
        q = q.filter(AssetDossier.state == state)
    return [_dossier(db, d, user) for d in q.order_by(AssetDossier.id.desc()).all()]


@router.get("/dossiers/{did}")
def get_dossier(did: int, user: User = Depends(require_role("issuer", *STAFF, "auditor", "appraiser")), db: Session = Depends(get_db)):
    return _dossier(db, _get_dossier(db, did, user), user, full=True)


@router.patch("/dossiers/{did}")
def patch_dossier(did: int, body: DossierPatch, user: User = Depends(require_role("issuer")),
                  db: Session = Depends(get_db)):
    d = _get_dossier(db, did, user)
    if d.state not in EDITABLE:
        raise HTTPException(
            status_code=409,
            detail=tr("Hồ sơ đang trong quá trình xét duyệt nên không thể chỉnh sửa.", "This dossier is under review and cannot be edited."),
        )
    data = body.model_dump(exclude_unset=True)
    if "owner_legal" in data and data["owner_legal"] is not None:
        unknown = set(data["owner_legal"]) - set(wf.OWNER_LEGAL_KEYS)
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=tr(f"Mục pháp lý không hợp lệ: {sorted(unknown)}", f"Invalid legal checklist fields: {sorted(unknown)}"),
            )
        data["owner_legal"] = {**(d.owner_legal or {}), **data["owner_legal"]}
    if "terms_draft" in data and data["terms_draft"] is not None:
        terms = dict(data["terms_draft"])
        terms.setdefault("price_raw", wf.DEFAULT_PRICE_RAW)
        terms.setdefault("foreign_only", False)
        data["terms_draft"] = terms
    for k, v in data.items():
        setattr(d, k, v)
    db.commit()
    db.refresh(d)
    return _dossier(db, d, user)


@router.put("/dossiers/{did}/spv")
def put_spv(did: int, body: SpvIn, user: User = Depends(require_role("issuer")), db: Session = Depends(get_db)):
    d = _get_dossier(db, did, user)
    if d.state not in EDITABLE:
        raise HTTPException(
            status_code=409,
            detail=tr("Hồ sơ đang trong quá trình xét duyệt nên không thể chỉnh sửa.", "This dossier is under review and cannot be edited."),
        )
    if d.spv is None:
        d.spv = Spv(dossier_id=d.id, status="pending", **body.model_dump())
    else:
        for k, v in body.model_dump().items():
            setattr(d.spv, k, v)
        d.spv.status = "pending"  # changed SPV data must be re-verified by compliance
    db.commit()
    db.refresh(d)
    return _dossier(db, d, user)


@router.put("/dossiers/{did}/legal-review")
def put_legal_review(did: int, body: LegalReviewIn, user: User = Depends(require_role("compliance")),
                     db: Session = Depends(get_db)):
    d = _get_dossier(db, did, user)
    if d.state != "legal_review":
        raise HTTPException(
            status_code=409,
            detail=tr("Hồ sơ không ở bước thẩm định pháp lý.", "This dossier is not currently in legal review."),
        )
    if body.legal_checklist is not None:
        unknown = set(body.legal_checklist) - set(wf.LEGAL_CHECKLIST)
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=tr(f"Mục kiểm tra không hợp lệ: {sorted(unknown)}", f"Invalid review checklist items: {sorted(unknown)}"),
            )
        d.legal_checklist = {**(d.legal_checklist or {}), **{k: v.model_dump() for k, v in body.legal_checklist.items()}}
    if body.valuation_raw is not None:
        d.valuation_raw = body.valuation_raw
    if body.valuation_valid_until is not None:
        d.valuation_valid_until = body.valuation_valid_until.replace(tzinfo=None)
    if body.spv_status is not None:
        if d.spv is None:
            raise HTTPException(
                status_code=409,
                detail=tr("Hồ sơ chưa có thông tin pháp nhân sở hữu tài sản (SPV).", "This dossier does not have an Asset Entity (SPV) yet."),
            )
        d.spv.status = body.spv_status
    db.commit()
    return _dossier(db, d, user)


@router.post("/dossiers/{did}/transitions")
def move_dossier(did: int, body: TransitionIn, user: User = Depends(require_role("issuer", *STAFF)),
                 db: Session = Depends(get_db)):
    d = _get_dossier(db, did, user)
    if body.wizard and body.to == "submitted":
        missing = wf.wizard_missing(d)
        if missing:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "wizard_incomplete",
                    "message": tr("Hồ sơ phát hành chưa hoàn thiện đủ 7 bước.", "All 7 dossier steps must be completed before submitting."),
                    "missing": missing,
                },
            )
    try:
        wf.transition(db, d, body.to, user, **body.model_dump(exclude={"to", "wizard"}))
    except wf.TransitionError as e:
        raise _err(e) from e
    db.refresh(d)
    return _dossier(db, d, user, full=True)


@router.get("/dossiers/{did}/completeness")
def dossier_completeness(did: int, user: User = Depends(require_role("issuer", *STAFF, "auditor", "appraiser")),
                         db: Session = Depends(get_db)):
    return wf.wizard_completeness(_get_dossier(db, did, user))


@router.put("/dossiers/{did}/appraisals")
def put_appraisals(did: int, body: AppraisalsIn, user: User = Depends(require_role("issuer")),
                   db: Session = Depends(get_db)):
    d = _get_dossier(db, did, user)
    if d.state not in EDITABLE:
        raise HTTPException(
            status_code=409,
            detail=tr("Hồ sơ đang trong quá trình xét duyệt nên không thể chỉnh sửa.", "This dossier is under review and cannot be edited."),
        )
    rows = []
    for a in body.appraisals:
        item = a.model_dump()
        if item.get("valid_until") is not None:
            item["valid_until"] = item["valid_until"].replace(tzinfo=None).isoformat() + "Z"
        rows.append(item)
    d.appraisals_json = rows
    if rows:
        # Mirror the first appraisal into the P0 valuation fields used by listing review.
        d.valuation_raw = rows[0]["value_raw"]
        try:
            d.valuation_valid_until = datetime.fromisoformat(str(rows[0]["valid_until"]).rstrip("Z"))
        except (TypeError, ValueError):
            d.valuation_valid_until = None
    db.commit()
    db.refresh(d)
    return _dossier(db, d, user)


@router.get("/dossiers/{did}/documents")
def list_dossier_documents(did: int, user: User = Depends(require_role("issuer", *STAFF, "auditor", "appraiser")),
                           db: Session = Depends(get_db)):
    d = _get_dossier(db, did, user)
    return [_doc(x) for x in d.documents]


def _add_doc(db: Session, d: AssetDossier, *, kind: str, filename: str, sha256: str,
             content_type: str, size_bytes: int, cid: str = "") -> DossierDocument:
    if kind not in DOC_KINDS:
        raise HTTPException(status_code=422, detail=tr("Loại tài liệu không hợp lệ.", "Invalid document type."))
    row = DossierDocument(
        dossier_id=d.id, kind=kind, filename=safe_filename(filename),
        cid=cid or f"meta-{sha256[:24]}", sha256=sha256,
        content_type=content_type[:128], size_bytes=size_bytes,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.post("/dossiers/{did}/documents", status_code=201)
def register_dossier_document(did: int, body: DocMetaIn, user: User = Depends(require_role("issuer")),
                              db: Session = Depends(get_db)):
    """Register a dossier attachment by sha256 (browser hashes the file; IPFS cid optional)."""
    d = _get_dossier(db, did, user)
    if d.state not in EDITABLE:
        raise HTTPException(
            status_code=409,
            detail=tr("Hồ sơ đang trong quá trình xét duyệt nên không thể chỉnh sửa.", "This dossier is under review and cannot be edited."),
        )
    return _doc(_add_doc(
        db, d, kind=body.kind, filename=body.filename, sha256=body.sha256,
        content_type=body.content_type, size_bytes=body.size_bytes, cid=body.cid,
    ))


@router.post("/dossiers/{did}/documents/upload", status_code=201)
async def upload_dossier_document(
    did: int,
    kind: str = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    d = _get_dossier(db, did, user)
    if d.state not in EDITABLE:
        raise HTTPException(
            status_code=409,
            detail=tr("Hồ sơ đang trong quá trình xét duyệt nên không thể chỉnh sửa.", "This dossier is under review and cannot be edited."),
        )
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail=tr("Tệp tải lên đang bị rỗng.", "Uploaded file is empty."))
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail=tr("Tệp tải lên vượt quá giới hạn 8MB.", "Uploaded file exceeds the 8MB size limit."))
    digest = hashlib.sha256(data).hexdigest()
    cid = ""
    try:
        from app.services.ipfs import add_bytes
        cid = add_bytes(data, safe_filename(file.filename))
    except Exception as exc:
        logger.warning("dossier document IPFS pin failed, storing local cid: %s", exc)
        cid = f"local-{digest[:24]}"
    ct = (file.content_type or "").strip().lower()
    if (not ct or ct == "application/octet-stream") and kind == "photo":
        ext = (file.filename or "").rsplit(".", 1)[-1].lower()
        ct = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}.get(ext, ct)
    return _doc(_add_doc(
        db, d, kind=kind, filename=file.filename or "upload.bin", sha256=digest,
        content_type=ct or "application/octet-stream", size_bytes=len(data), cid=cid,
    ))


@router.delete("/dossiers/{did}/documents/{doc_id}")
def delete_dossier_document(
    did: int,
    doc_id: int,
    user: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    d = _get_dossier(db, did, user)
    if d.state not in EDITABLE:
        raise HTTPException(
            status_code=409,
            detail=tr("Hồ sơ đang trong quá trình xét duyệt nên không thể chỉnh sửa.", "This dossier is under review and cannot be edited."),
        )
    doc = (
        db.query(DossierDocument)
        .filter(DossierDocument.id == doc_id, DossierDocument.dossier_id == d.id)
        .one_or_none()
    )
    if doc is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài liệu.", "Document not found."))
    db.delete(doc)
    db.commit()
    return {"deleted": doc_id}


class TokenizeIn(BaseModel):
    symbol: str = Field(pattern=r"^[A-Z0-9]{2,11}$")


@router.post("/dossiers/{did}/tokenize")
def tokenize(did: int, body: TokenizeIn, user: User = Depends(require_role("issuer")), db: Session = Depends(get_db)):
    """Approved dossier -> fixed-supply AssetToken (max supply = dossier.max_supply_tokens), minted
    only by OfferingEscrow when an offering succeeds. Creates the linked asset record."""
    d = _get_dossier(db, did, user)
    try:
        row = offering_svc.tokenize(db, d, user, body.symbol)
    except wf.TransitionError as e:
        raise _err(e) from e
    return {"dossier_id": d.id, "real_estate_id": row.id, "token_address": row.token_address,
            "tx_hash": row.create_tx_hash, "metadata_uri": row.metadata_uri}


# ---------------------------------------------------------------- offerings


class OfferingIn(BaseModel):
    price_raw: str | None = Field(default=None, pattern=r"^[0-9]+$")  # default 50 mUSDC
    soft_cap_tokens: int
    hard_cap_tokens: int
    min_purchase_tokens: int = 1
    tier1_max_tokens: int = 0
    tier2_max_tokens: int = 0
    opens_at: datetime
    closes_at: datetime
    foreign_only: bool = False
    fee_bps: int = 0
    retained_tokens: int = 0
    retained_lockup_days: int = 0


@router.post("/dossiers/{did}/offerings", status_code=201)
def create_offering(did: int, body: OfferingIn, user: User = Depends(require_role("issuer")),
                    db: Session = Depends(get_db)):
    d = _get_dossier(db, did, user)
    data = body.model_dump()
    for k in ("opens_at", "closes_at"):
        data[k] = data[k].replace(tzinfo=None)
    try:
        o = wf.create_offering(db, d, user, **data)
    except wf.TransitionError as e:
        raise _err(e) from e
    return _offering(o, user)


def _get_offering(db: Session, oid: int, user: User) -> Offering:
    o = db.get(Offering, oid)
    if o is None or (user.role_label == "issuer" and o.dossier.issuer_id != user.id):
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đợt chào bán.", "Offering not found."))
    return o


@router.get("/offerings/{oid}")
def get_offering(oid: int, user: User = Depends(require_role("issuer", *STAFF, "auditor")), db: Session = Depends(get_db)):
    if user.role_label != "auditor":
        offering_svc.sync(db)
    o = _get_offering(db, oid, user)
    db.refresh(o)
    return {**_offering(o, user), "timeline": [_row(t) for t in wf.timeline(db, "offering", o.id)]}


@router.post("/offerings/{oid}/transitions")
def move_offering(oid: int, body: TransitionIn, user: User = Depends(require_role("issuer", *STAFF)),
                  db: Session = Depends(get_db)):
    o = _get_offering(db, oid, user)
    try:
        # scheduled / paused / resumed / cancelled are sent to OfferingEscrow after a dry-run check;
        # open-by-time and the outcomes come from the chain (POST /offerings/sync, or any read).
        tx_hash = offering_svc.move(db, o, body.to, user, **body.model_dump(exclude={"to"}))
    except wf.TransitionError as e:
        raise _err(e) from e
    db.refresh(o)
    return {**_offering(o, user), "tx_hash": tx_hash}


# ---------------------------------------------------------------- investor KYC tier / status


class KycTransitionIn(TransitionIn):
    tier: int | None = Field(default=None, ge=1, le=2)
    residency_country: int | None = Field(default=None, ge=0, le=999)


class TierIn(BaseModel):
    tier: int = Field(ge=1, le=2)
    reason: str = Field(min_length=1, max_length=2000)
    attachment_sha256: str = Field(default="", pattern=r"^([0-9a-f]{64})?$")


def _profile(p: InvestorProfile, user: User | None) -> dict:
    return {
        "user_id": p.user_id, "kyc_status": p.kyc_status, "tier": p.tier,
        "residency_country": p.residency_country, "kyc_expires_at": _iso(p.kyc_expires_at),
        "rejection_count": p.rejection_count, "locked_until": _iso(p.locked_until),
        "onchain_identity": p.onchain_identity,
        "allowed_transitions": wf.allowed(p, user) if user is not None else [],
    }


@router.get("/kyc/me")
def my_kyc(user: User = Depends(require_role("investor")), db: Session = Depends(get_db)):
    return _profile(wf.investor_profile(db, user.id), user)


@router.post("/kyc/me/transitions")
def move_my_kyc(body: TransitionIn, user: User = Depends(require_role("investor")), db: Session = Depends(get_db)):
    p = wf.investor_profile(db, user.id)
    try:
        wf.transition(db, p, body.to, user, **body.model_dump(exclude={"to"}))
    except wf.TransitionError as e:
        raise _err(e) from e
    return _profile(p, user)


def _investor(db: Session, uid: int) -> InvestorProfile:
    u = db.get(User, uid)
    if u is None or u.role_label != "investor":
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy nhà đầu tư.", "Investor not found."))
    return wf.investor_profile(db, uid)


@router.get("/kyc/{uid}")
def get_kyc(uid: int, user: User = Depends(require_role(*STAFF, "auditor")), db: Session = Depends(get_db)):
    if user.role_label == "auditor":
        u = db.get(User, uid)
        if u is None or u.role_label != "investor":
            raise HTTPException(status_code=404, detail=tr("Không tìm thấy nhà đầu tư.", "Investor not found."))
        p = db.query(InvestorProfile).filter(InvestorProfile.user_id == uid).first()
        if p is None:
            return {
                "user_id": uid,
                "kyc_status": "none",
                "tier": 0,
                "residency_country": None,
                "kyc_expires_at": None,
                "rejection_count": 0,
                "locked_until": None,
                "onchain_identity": None,
                "allowed_transitions": [],
                "timeline": [],
            }
        return {
            **_profile(p, user),
            "timeline": [_row(t) for t in wf.timeline(db, "kyc", p.id)]
            + [_row(t) for t in wf.timeline(db, "kyc_tier", p.id)],
        }
    p = _investor(db, uid)
    return {**_profile(p, user), "timeline": [_row(t) for t in wf.timeline(db, "kyc", p.id)]
            + [_row(t) for t in wf.timeline(db, "kyc_tier", p.id)]}


@router.post("/kyc/{uid}/transitions")
def move_kyc(uid: int, body: KycTransitionIn, user: User = Depends(require_role("compliance")),
             db: Session = Depends(get_db)):
    p = _investor(db, uid)
    try:
        wf.transition(db, p, body.to, user, **body.model_dump(exclude={"to"}))
    except wf.TransitionError as e:
        raise _err(e) from e
    return _profile(p, user)


@router.post("/kyc/{uid}/tier")
def set_tier(uid: int, body: TierIn, user: User = Depends(require_role("compliance")), db: Session = Depends(get_db)):
    p = _investor(db, uid)
    try:
        wf.change_tier(db, p, body.tier, user, reason=body.reason, attachment_sha256=body.attachment_sha256)
    except wf.TransitionError as e:
        raise _err(e) from e
    return _profile(p, user)


# ---------------------------------------------------------------- audit log


@router.get("/audit")
def audit(entity_type: str | None = None, entity_id: int | None = None, limit: int = 200,
          _: User = Depends(require_role(*STAFF, "auditor")), db: Session = Depends(get_db)):
    q = db.query(StateTransition)
    if entity_type:
        q = q.filter(StateTransition.entity_type == entity_type)
    if entity_id is not None:
        q = q.filter(StateTransition.entity_id == entity_id)
    rows = q.order_by(StateTransition.id.desc()).limit(max(1, min(limit, 1000))).all()
    return [{**_row(t), "entity_type": t.entity_type, "entity_id": t.entity_id, "prev_hash": t.prev_hash} for t in rows]


@router.get("/audit/verify")
def audit_verify(_: User = Depends(require_role(*STAFF, "auditor")), db: Session = Depends(get_db)):
    ok, bad = wf.verify_chain(db)
    return {"ok": ok, "first_bad_id": bad, "entries": db.query(StateTransition).count()}


@router.post("/audit/anchor")
def anchor_audit(user: User = Depends(require_role("compliance")), db: Session = Depends(get_db)):
    """Anchor the newest audit-log head on RiskAnchor (compliance key)."""
    try:
        return audit_anchor.anchor(db, user)
    except audit_anchor.AnchorError as e:
        status = 400 if e.code == "chain_error" else 409
        raise HTTPException(status_code=status, detail=e.as_detail()) from e


@router.get("/audit/anchor")
def audit_anchor_status(_: User = Depends(require_role(*STAFF, "auditor")), db: Session = Depends(get_db)):
    """Local hash chain + match against the head anchored on chain."""
    try:
        return audit_anchor.verify(db)
    except audit_anchor.AnchorError as e:
        raise HTTPException(status_code=409, detail=e.as_detail()) from e

