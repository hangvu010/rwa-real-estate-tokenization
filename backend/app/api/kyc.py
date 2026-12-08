import hashlib
import json
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from web3 import Web3

from app.models.db import KycApplication, RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import asset_token, contract, send_role_tx
from app.services.crypto import decrypt_bytes, decrypt_pii, encrypt_bytes, encrypt_pii, mask_tail
from app.services.notify import notify, notify_role
from app.services import onchainid
from app.services import workflow as wf

router = APIRouter(prefix="/kyc", tags=["kyc"])

# P1-04 investor questionnaire (values must match the wizard <select> options).
_QUESTIONNAIRE_KEYS = (
    "experience",
    "risk_tolerance",
    "source_of_funds",
    "annual_income",
    "professional",
    "understands_rwa_risks",
)
_QUESTIONNAIRE_ENUMS = {
    "experience": {"none", "beginner", "intermediate", "advanced"},
    "risk_tolerance": {"low", "medium", "high"},
    "source_of_funds": {"salary", "savings", "business", "other"},
    "annual_income": {"<100m", "100-500m", "500m-1b", ">1b"},
}
_SELFIE_MAX_BYTES = 8 * 1024 * 1024
_SELFIE_TYPES = {"image/jpeg", "image/png", "image/webp"}

# Separation of duties: KYC, whitelist and freeze belong to compliance only.
# Admin manages roles (see app.api.admin) and is refused here, on-chain too.
#
# P0: every approval writes both the legacy whitelist (old assets, Marketplace, DocumentRegistry)
# and ONCHAINID claims (app.services.onchainid; offering assets and OfferingEscrow read them).
# The investor's KYC profile (tier, status, expiry) follows the workflow state machine and each
# change lands in the hash-chained audit log.


def _profile_to(db: Session, user: User, to: str, actor, **kw) -> None:
    """Move an investor's KYC profile; other roles have no profile. Already there = no-op."""
    if user.role_label != "investor":
        return
    prof = wf.investor_profile(db, user.id)
    if prof.kyc_status == to:
        for k in ("tier", "residency_country"):
            if kw.get(k) is not None:
                setattr(prof, k, kw[k])
        db.commit()
        return
    try:
        wf.transition(db, prof, to, actor, **kw)
    except wf.TransitionError as e:
        raise HTTPException(status_code=409, detail=e.as_detail()) from e


def _country(foreign: bool | None, country: int | None) -> int:
    """Residency claim value: explicit ISO numeric code, else 0 (foreign, not recorded) or 704."""
    if country is not None:
        if foreign is True and country == onchainid.VIETNAM:
            raise HTTPException(status_code=400, detail="Nhà đầu tư nước ngoài không thể có mã cư trú 704 (Việt Nam)")
        if foreign is False and country != onchainid.VIETNAM:
            raise HTTPException(status_code=400, detail="Nhà đầu tư trong nước phải có mã cư trú 704")
        return country
    return 0 if foreign else onchainid.VIETNAM


def _issue(db: Session, *, user: User, reviewer: User, tier: int, country: int, reason: str = "") -> dict:
    """ONCHAINID claims + KYC profile approved (direct onboarding needs a reason in the log)."""
    addr = Web3.to_checksum_address(user.address)
    result = onchainid.issue_claims(db, wallet=addr, tier=tier, country=country, actor_id=reviewer.id)
    if user.role_label == "investor":
        prof = wf.investor_profile(db, user.id)
        prof.onchain_identity = result.get("identity")
        db.commit()
        direct = prof.kyc_status != "pending"
        _profile_to(db, user, "approved", reviewer, tier=tier, residency_country=country,
                    reason=reason or ("Compliance onboard trực tiếp (lab)" if direct else ""))
    return result


def _ocr_summary(app: KycApplication, db: Session) -> dict | None:
    if not app.ocr_extraction_id:
        return None
    from app.models.db import OcrExtraction
    from app.services.ocr.pipeline import extraction_payload

    row = db.get(OcrExtraction, app.ocr_extraction_id)
    if not row:
        return None
    payload = extraction_payload(row, reveal=False)
    return {
        "id": payload["id"],
        "confidence": payload["confidence"],
        "warnings": payload["warnings"],
        "fields": payload["fields"],
        "fields_hash": payload["fields_hash"],
        "status": payload["status"],
        "engine": payload["engine"],
        "qr_ok": payload.get("qr_ok"),
        "mrz_ok": payload.get("mrz_ok"),
    }


def _parse_questionnaire(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _normalize_selfie_ctype(ctype: str | None) -> str:
    c = (ctype or "").lower().strip()
    return "image/jpeg" if c == "image/jpg" else c


def _sniff_selfie(data: bytes) -> str | None:
    """Return a safe image/* type from magic bytes, or None if not JPEG/PNG/WebP."""
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _validate_questionnaire(answers: dict | None) -> dict:
    """Return a cleaned answers dict or raise HTTPException."""
    if not isinstance(answers, dict):
        raise HTTPException(status_code=400, detail="Bảng hỏi không hợp lệ")
    missing = [k for k in _QUESTIONNAIRE_KEYS if k not in answers]
    if missing:
        raise HTTPException(status_code=400, detail=f"Thiếu câu trả lời: {', '.join(missing)}")
    cleaned: dict = {}
    for key, allowed in _QUESTIONNAIRE_ENUMS.items():
        raw = answers.get(key)
        if not isinstance(raw, str) or not raw.strip() or raw.strip() not in allowed:
            raise HTTPException(status_code=400, detail=f"Giá trị bảng hỏi không hợp lệ: {key}")
        cleaned[key] = raw.strip()
    if not isinstance(answers.get("professional"), bool):
        raise HTTPException(status_code=400, detail="Giá trị bảng hỏi không hợp lệ: professional")
    if answers.get("understands_rwa_risks") is not True:
        raise HTTPException(status_code=400, detail="Bạn phải xác nhận đã hiểu rủi ro RWA")
    cleaned["professional"] = answers["professional"]
    cleaned["understands_rwa_risks"] = True
    return cleaned


def _questionnaire_complete(answers: dict | None) -> bool:
    try:
        _validate_questionnaire(answers)
    except HTTPException:
        return False
    return True


def _assert_can_edit_onboarding(db: Session, user: User) -> None:
    """Block mid-wizard writes once a pending app exists or the wallet is already verified."""
    if _on_chain_verified(user.address):
        raise HTTPException(status_code=409, detail="Ví của bạn đã được xác minh, không cần gửi lại hồ sơ")
    pending = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == user.id, KycApplication.status == "pending")
        .first()
    )
    if pending:
        raise HTTPException(status_code=409, detail="Bạn đã có hồ sơ KYC đang chờ duyệt")


def _get_draft(db: Session, user: User) -> KycApplication | None:
    return (
        db.query(KycApplication)
        .filter(KycApplication.user_id == user.id, KycApplication.status == "draft")
        .order_by(KycApplication.id.desc())
        .first()
    )


def _ensure_draft(db: Session, user: User) -> KycApplication:
    draft = _get_draft(db, user)
    if draft:
        return draft
    draft = KycApplication(
        user_id=user.id,
        full_name="",
        id_number="",
        note="",
        status="draft",
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return draft


def _step_flags(app: KycApplication | None, user: User) -> dict:
    answers = _parse_questionnaire(app.questionnaire_json if app else None)
    profile_done = bool(app and (app.full_name or "").strip() and (app.id_number_enc or (app.id_number or "").strip()))
    return {
        "profile": {
            "done": profile_done,
            "full_name": (app.full_name if app else "") or "",
            "id_masked": (app.id_number if app and app.id_number else "") or "",
        },
        "documents": {
            "done": bool(app and app.ocr_extraction_id),
            "ocr_extraction_id": app.ocr_extraction_id if app else None,
        },
        "selfie": {
            "done": bool(app and app.selfie_sha256 and app.selfie_enc),
            "sha256": app.selfie_sha256 if app else None,
        },
        "questionnaire": {
            "done": _questionnaire_complete(answers),
            "answers": answers,
        },
        "wallet": {
            "done": bool(user.address),
            "address": user.address,
            "multi_wallet_soon": True,
        },
    }


def _can_submit_steps(steps: dict) -> bool:
    return all(steps[k]["done"] for k in ("profile", "documents", "selfie", "questionnaire", "wallet"))


def _claims_payload(db: Session, user: User) -> dict:
    prof = None
    if user.role_label == "investor":
        prof = wf.investor_profile(db, user.id)
    chain = onchainid.status(user.address)
    tier = int(prof.tier) if prof and prof.tier else int(chain.get("tier") or 0)
    residency = prof.residency_country if prof and prof.residency_country is not None else chain.get("country")
    expires = prof.kyc_expires_at.isoformat() if prof and prof.kyc_expires_at else None
    return {
        "kyc": bool(chain.get("verified")) or (prof is not None and prof.kyc_status == "approved"),
        "kyc_status": prof.kyc_status if prof else None,
        "tier": tier,
        "residency": residency,
        "expires_at": expires,
        "verified": bool(chain.get("verified")),
        "identity": (prof.onchain_identity if prof else None) or chain.get("identity"),
        "foreign": chain.get("foreign"),
    }


def _onboarding_payload(db: Session, user: User) -> dict:
    draft = _get_draft(db, user)
    latest = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == user.id, KycApplication.status != "draft")
        .order_by(KycApplication.id.desc())
        .first()
    )
    if draft:
        steps = _step_flags(draft, user)
        status = "draft"
        app_id = draft.id
    elif latest:
        steps = _step_flags(latest, user)
        status = latest.status
        app_id = latest.id
    else:
        steps = _step_flags(None, user)
        status = wf.investor_profile(db, user.id).kyc_status if user.role_label == "investor" else "none"
        app_id = None
    return {
        "status": status,
        "draft_id": draft.id if draft else None,
        "application_id": app_id,
        "steps": steps,
        "can_submit": bool(draft) and _can_submit_steps(steps),
        "claims": _claims_payload(db, user),
    }


class SubmitKyc(BaseModel):
    full_name: str
    id_number: str
    note: str = ""
    ocr_extraction_id: int | None = None


class OnboardingProfile(BaseModel):
    full_name: str
    id_number: str
    note: str = ""


class OnboardingDocuments(BaseModel):
    ocr_extraction_id: int


class OnboardingQuestionnaire(BaseModel):
    answers: dict = Field(default_factory=dict)


@router.get("/me/onboarding")
def my_onboarding(
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    """Wizard progress (5 steps) + ONCHAINID / profile claim summary."""
    return _onboarding_payload(db, user)


@router.put("/me/onboarding/profile")
def save_onboarding_profile(
    body: OnboardingProfile,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    if not body.full_name.strip() or not body.id_number.strip():
        raise HTTPException(status_code=400, detail="Hãy nhập họ tên và số giấy tờ")
    _assert_can_edit_onboarding(db, user)
    draft = _ensure_draft(db, user)
    draft.full_name = body.full_name.strip()
    draft.id_number = mask_tail(body.id_number)
    draft.id_number_enc = encrypt_pii(body.id_number.strip())
    draft.note = body.note or ""
    db.commit()
    return _onboarding_payload(db, user)


@router.put("/me/onboarding/documents")
def save_onboarding_documents(
    body: OnboardingDocuments,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    from app.models.db import OcrExtraction

    _assert_can_edit_onboarding(db, user)
    draft = _ensure_draft(db, user)
    extraction = db.get(OcrExtraction, body.ocr_extraction_id)
    if not extraction or extraction.kind != "cccd" or extraction.user_id not in {user.id, None}:
        raise HTTPException(status_code=400, detail="Kết quả OCR không hợp lệ hoặc không thuộc về bạn")
    draft.ocr_extraction_id = extraction.id
    draft.ocr_fields_hash = extraction.fields_hash
    db.commit()
    return _onboarding_payload(db, user)


@router.post("/me/onboarding/selfie")
def save_onboarding_selfie(
    file: UploadFile = File(...),
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    _assert_can_edit_onboarding(db, user)
    # Cap the read so a huge upload cannot exhaust RAM before the size check.
    data = file.file.read(_SELFIE_MAX_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="Hãy chọn ảnh selfie")
    if len(data) > _SELFIE_MAX_BYTES:
        raise HTTPException(status_code=400, detail="Ảnh selfie tối đa 8 MB")
    declared = _normalize_selfie_ctype(file.content_type)
    if declared not in _SELFIE_TYPES:
        raise HTTPException(status_code=400, detail="Selfie phải là ảnh JPEG/PNG/WebP")
    sniffed = _sniff_selfie(data)
    if sniffed is None:
        raise HTTPException(status_code=400, detail="Selfie không phải JPEG/PNG/WebP hợp lệ")
    draft = _ensure_draft(db, user)
    digest = hashlib.sha256(data).hexdigest()
    draft.selfie_sha256 = digest
    draft.selfie_enc = encrypt_bytes(data)
    draft.selfie_content_type = sniffed  # never trust client MIME for serving
    db.commit()
    return {"selfie_sha256": digest, "size_bytes": len(data), **_onboarding_payload(db, user)}


@router.put("/me/onboarding/questionnaire")
def save_onboarding_questionnaire(
    body: OnboardingQuestionnaire,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    _assert_can_edit_onboarding(db, user)
    cleaned = _validate_questionnaire(body.answers or {})
    draft = _ensure_draft(db, user)
    draft.questionnaire_json = json.dumps(cleaned, ensure_ascii=False, sort_keys=True)
    db.commit()
    return _onboarding_payload(db, user)


@router.post("/me/onboarding/submit")
def submit_onboarding(
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    """Finalize the 5-step wizard → pending. Does not change the KYC state machine rules."""
    _assert_can_edit_onboarding(db, user)
    draft = _get_draft(db, user)
    if not draft:
        raise HTTPException(status_code=400, detail="Chưa có bản nháp onboarding")
    steps = _step_flags(draft, user)
    missing = [k for k in ("profile", "documents", "selfie", "questionnaire", "wallet") if not steps[k]["done"]]
    if missing:
        raise HTTPException(status_code=400, detail=f"Thiếu bước onboarding: {', '.join(missing)}")
    draft.status = "pending"
    _profile_to(db, user, "pending", user)
    if draft.ocr_extraction_id:
        from app.models.db import OcrExtraction

        extraction = db.get(OcrExtraction, draft.ocr_extraction_id)
        if extraction:
            extraction.kyc_application_id = draft.id
    db.commit()
    db.refresh(draft)
    notify_role(
        db, "compliance", "kyc", "Hồ sơ KYC mới chờ duyệt",
        f"{user.display_name} ({user.username}) vừa nộp hồ sơ KYC (wizard).", link="/dashboard/review",
    )
    return {"id": draft.id, "status": draft.status}


@router.post("/submit")
def submit_kyc(
    body: SubmitKyc,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    if not body.full_name.strip() or not body.id_number.strip():
        raise HTTPException(status_code=400, detail="Hãy nhập họ tên và số giấy tờ")
    pending = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == user.id, KycApplication.status == "pending")
        .first()
    )
    if pending:
        raise HTTPException(status_code=409, detail="Bạn đã có hồ sơ KYC đang chờ duyệt")
    if _on_chain_verified(user.address):
        raise HTTPException(status_code=409, detail="Ví của bạn đã được xác minh, không cần gửi lại hồ sơ")
    extraction = None
    if body.ocr_extraction_id:
        from app.models.db import OcrExtraction

        extraction = db.get(OcrExtraction, body.ocr_extraction_id)
        if not extraction or extraction.kind != "cccd" or extraction.user_id not in {user.id, None}:
            raise HTTPException(status_code=400, detail="Kết quả OCR không hợp lệ hoặc không thuộc về bạn")
    app = KycApplication(
        user_id=user.id,
        full_name=body.full_name,
        # CCCD stays off-chain and is stored encrypted (AES-256-GCM); only the tail is shown.
        id_number=mask_tail(body.id_number),
        id_number_enc=encrypt_pii(body.id_number.strip()),
        note=body.note,
        status="pending",
        ocr_extraction_id=extraction.id if extraction else None,
        ocr_fields_hash=extraction.fields_hash if extraction else None,
    )
    _profile_to(db, user, "pending", user)
    db.add(app)
    db.commit()
    db.refresh(app)
    if extraction:
        extraction.kyc_application_id = app.id
        db.commit()
    notify_role(db, "compliance", "kyc", "Hồ sơ KYC mới chờ duyệt",
                f"{user.display_name} ({user.username}) vừa nộp hồ sơ KYC.", link="/dashboard")
    return {"id": app.id, "status": app.status}


@router.get("/pending")
def list_pending(
    _: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    rows = db.query(KycApplication).filter(KycApplication.status == "pending").all()
    out = []
    for r in rows:
        u = db.get(User, r.user_id)
        verified = _on_chain_verified(u.address) if u else False
        foreign = _on_chain_foreign(u.address) if u and verified else None
        out.append(
            {
                "id": r.id,
                "full_name": r.full_name,
                "id_number": r.id_number,
                "id_encrypted": bool(r.id_number_enc),
                "note": r.note,
                "status": r.status,
                "user": {"id": u.id, "username": u.username, "address": u.address} if u else None,
                # Re-approval of an already whitelisted wallet: the UI prefills the stored
                # nationality instead of a default, so approving never flips it silently.
                "verified": verified,
                "foreign": foreign,
                "ocr": _ocr_summary(r, db),
                "has_selfie": bool(r.selfie_enc and r.selfie_sha256),
                "selfie_sha256": r.selfie_sha256,
                "questionnaire": _parse_questionnaire(r.questionnaire_json),
            }
        )
    return out


@router.get("/{kyc_id}/selfie")
def get_kyc_selfie(
    kyc_id: int,
    _: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    """Decrypt the stored selfie for compliance review (image bytes, not IPFS)."""
    app = db.get(KycApplication, kyc_id)
    if not app:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ KYC")
    if not app.selfie_enc:
        raise HTTPException(status_code=404, detail="Hồ sơ này không có selfie")
    try:
        data = decrypt_bytes(app.selfie_enc)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail="Không giải mã được selfie") from exc
    # Prefer sniffed bytes over any stored/client type (blocks SVG/XSS even if legacy rows exist).
    ctype = _sniff_selfie(data) or (
        app.selfie_content_type if app.selfie_content_type in _SELFIE_TYPES else None
    )
    if ctype is None:
        raise HTTPException(status_code=400, detail="Selfie lưu trữ không hợp lệ")
    return Response(
        content=data,
        media_type=ctype,
        headers={
            "Content-Disposition": 'inline; filename="selfie"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.get("/{kyc_id}/identity")
def reveal_identity(
    kyc_id: int,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    """Decrypt the CCCD of one application for review. Every reveal is written to the audit log."""
    from app.models.db import AuditSign

    app = db.get(KycApplication, kyc_id)
    if not app:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ KYC")
    if app.id_number_enc:
        try:
            number = decrypt_pii(app.id_number_enc)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail="Không giải mã được CCCD (sai PII_ENC_KEY?)") from exc
    else:
        number = app.id_number  # legacy row from before encryption
    db.add(
        AuditSign(
            user_id=reviewer.id,
            role_label=reviewer.role_label,
            action="revealCccd",
            contract="off-chain",
            tx_hash="",
            payload=f"kyc_id={app.id} user_id={app.user_id}",
        )
    )
    db.commit()
    return {"id": app.id, "full_name": app.full_name, "id_number": number, "encrypted": bool(app.id_number_enc)}


@router.get("/mine")
def my_kyc(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == user.id)
        .order_by(KycApplication.id.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "full_name": r.full_name,
            "status": r.status,
            "tx_hash": r.tx_hash,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


def _on_chain_verified(address: str) -> bool:
    registry = contract("IdentityRegistry")
    return bool(registry.functions.isVerified(Web3.to_checksum_address(address)).call())


@router.get("/status")
def my_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """On-chain whitelist status of the logged-in wallet plus its latest KYC application."""
    latest = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == user.id)
        .order_by(KycApplication.id.desc())
        .first()
    )
    verified = _on_chain_verified(user.address)
    return {
        "address": user.address,
        "verified": verified,
        "foreign": _on_chain_foreign(user.address) if verified else None,
        "kyc_status": latest.status if latest else None,
        # Approved earlier but compliance removed the wallet from the whitelist since.
        "removed": bool(latest and latest.status in ("approved", "removed") and not verified),
        "onchainid": onchainid.status(user.address),
    }


@router.get("/my-flags")
def my_flags(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Per token: paused, and whether the logged-in wallet is frozen on it (investor banners)."""
    addr = Web3.to_checksum_address(user.address)
    out = []
    for row in db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).order_by(RealEstate.id).all():
        token = asset_token(row.token_address)
        out.append(
            {
                "asset_id": row.id,
                "title": row.title,
                "symbol": row.symbol,
                "paused": bool(token.functions.paused().call()),
                "frozen": bool(token.functions.isFrozen(addr).call()),
            }
        )
    return out


def _on_chain_foreign(address: str) -> bool:
    registry = contract("IdentityRegistry")
    return bool(registry.functions.isForeign(Web3.to_checksum_address(address)).call())


def _whitelist_address(
    *, address: str, reviewer: User, db: Session, action: str = "addToWhitelist", foreign: bool | None = None
) -> str:
    """Whitelist on-chain. With `foreign` given, also record nationality (registerInvestor)."""
    registry = contract("IdentityRegistry")
    addr = Web3.to_checksum_address(address)
    if registry.functions.isVerified(addr).call():
        return ""  # already whitelisted; caller may treat as no-op
    fn = registry.functions.addToWhitelist(addr) if foreign is None else registry.functions.registerInvestor(addr, foreign)
    return send_role_tx(
        role="compliance",
        user_id=reviewer.id,
        action=action if foreign is None else "registerInvestor",
        contract_name="IdentityRegistry",
        fn=fn,
        db=db,
    )


def _set_nationality(*, address: str, foreign: bool, reviewer: User, db: Session) -> list[str]:
    """Change nationality, then re-count the wallet on every token it holds."""
    addr = Web3.to_checksum_address(address)
    if _on_chain_foreign(addr) == foreign:
        return []
    registry = contract("IdentityRegistry")
    hashes = [
        send_role_tx(
            role="compliance",
            user_id=reviewer.id,
            action="setForeign",
            contract_name="IdentityRegistry",
            fn=registry.functions.setForeign(addr, foreign),
            db=db,
        )
    ]
    for row in db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).all():
        token = asset_token(row.token_address)
        if int(token.functions.balanceOf(addr).call()) == 0:
            continue
        hashes.append(
            send_role_tx(
                role="compliance",
                user_id=reviewer.id,
                action="syncForeignStatus",
                contract_name="AssetToken",
                fn=token.functions.syncForeignStatus(addr),
                db=db,
            )
        )
    return hashes


class NationalityBody(BaseModel):
    user_id: int
    foreign: bool


@router.post("/nationality")
def set_nationality(
    body: NationalityBody,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    """Mark a lab wallet as foreign (người nước ngoài) or Vietnamese on-chain."""
    target = db.get(User, body.user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản")
    # Residency claim first: offering assets read isForeign from it when syncForeignStatus runs.
    hashes = onchainid.update_residency(db, wallet=target.address, country=_country(body.foreign, None),
                                        actor_id=reviewer.id)
    hashes += _set_nationality(address=target.address, foreign=body.foreign, reviewer=reviewer, db=db)
    if target.role_label == "investor":
        prof = wf.investor_profile(db, target.id)
        if prof.kyc_status == "approved":
            prof.residency_country = _country(body.foreign, None)
            db.commit()
    return {"user_id": target.id, "address": target.address, "foreign": body.foreign, "tx_hashes": hashes}


@router.get("/lab-wallets")
def list_lab_wallets(
    _: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    """All seeded lab wallets + on-chain whitelist status (issuer included, no submit required)."""
    users = db.query(User).order_by(User.id).all()
    out = []
    for u in users:
        latest = (
            db.query(KycApplication)
            .filter(KycApplication.user_id == u.id)
            .order_by(KycApplication.id.desc())
            .first()
        )
        pending = (
            db.query(KycApplication)
            .filter(KycApplication.user_id == u.id, KycApplication.status == "pending")
            .order_by(KycApplication.id.desc())
            .first()
        )
        try:
            verified = _on_chain_verified(u.address)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Không kết nối được blockchain: {exc}") from exc
        out.append(
            {
                "id": u.id,
                "username": u.username,
                "display_name": u.display_name,
                "role_label": u.role_label,
                "address": u.address,
                "verified": verified,
                "foreign": _on_chain_foreign(u.address),
                "kyc_status": latest.status if latest else None,
                "pending_kyc_id": pending.id if pending else None,
            }
        )
    return out


@router.post("/whitelist/{user_id}")
def whitelist_lab_wallet(
    user_id: int,
    foreign: bool | None = None,
    tier: int = 1,
    country: int | None = None,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    """Whitelist any lab wallet on-chain without a KYC submit (needed for Issuer Lab mint/transfer)."""
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản")

    addr = Web3.to_checksum_address(target.address)
    if tier not in (1, 2):
        raise HTTPException(status_code=400, detail="Bậc KYC phải là 1 hoặc 2")
    residency = _country(foreign, country)
    if _on_chain_verified(addr):
        if foreign is not None:
            _set_nationality(address=addr, foreign=foreign, reviewer=reviewer, db=db)
        # Wallets whitelisted before ONCHAINID (or after a revocation) get their claims now.
        if not onchainid.status(addr)["verified"]:
            _issue(db, user=target, reviewer=reviewer, tier=tier, country=residency)
        return {
            "user_id": target.id,
            "username": target.username,
            "address": addr,
            "verified": True,
            "foreign": _on_chain_foreign(addr),
            "tx_hash": None,
            "already_whitelisted": True,
        }

    tx_hash = _whitelist_address(address=addr, reviewer=reviewer, db=db, foreign=foreign)
    _issue(db, user=target, reviewer=reviewer, tier=tier, country=residency)

    # Mark any pending KYC apps for this user as approved so UI stays consistent.
    pending_rows = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == target.id, KycApplication.status == "pending")
        .all()
    )
    now = datetime.utcnow()
    for app in pending_rows:
        app.status = "approved"
        app.reviewed_at = now
        app.reviewer_id = reviewer.id
        app.tx_hash = tx_hash

    # If issuer/admin never submitted KYC, record a lab whitelist audit row.
    if not pending_rows and target.role_label != "investor":
        db.add(
            KycApplication(
                user_id=target.id,
                full_name=target.display_name,
                id_number="lab-direct",
                note="Direct lab whitelist (no investor KYC submit)",
                status="approved",
                reviewed_at=now,
                reviewer_id=reviewer.id,
                tx_hash=tx_hash,
            )
        )
    db.commit()
    return {
        "user_id": target.id,
        "username": target.username,
        "address": addr,
        "verified": True,
        "foreign": _on_chain_foreign(addr),
        "tx_hash": tx_hash,
        "already_whitelisted": False,
    }


@router.post("/{kyc_id}/approve")
def approve_kyc(
    kyc_id: int,
    foreign: bool | None = None,
    tier: int = 1,
    country: int | None = None,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    app = db.get(KycApplication, kyc_id)
    if not app:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ KYC")
    if app.status != "pending":
        raise HTTPException(status_code=400, detail="Hồ sơ KYC này đã được xử lý")
    applicant = db.get(User, app.user_id)
    if not applicant:
        raise HTTPException(status_code=400, detail="Không tìm thấy người nộp hồ sơ")

    if tier not in (1, 2):
        raise HTTPException(status_code=400, detail="Bậc KYC phải là 1 hoặc 2")
    residency = _country(foreign, country)
    addr = Web3.to_checksum_address(applicant.address)
    if _on_chain_verified(addr):
        tx_hash = None
        if foreign is not None:
            _set_nationality(address=addr, foreign=foreign, reviewer=reviewer, db=db)
    else:
        tx_hash = _whitelist_address(address=addr, reviewer=reviewer, db=db, foreign=foreign)
    claims = _issue(db, user=applicant, reviewer=reviewer, tier=tier, country=residency)

    app.status = "approved"
    app.reviewed_at = datetime.utcnow()
    app.reviewer_id = reviewer.id
    app.tx_hash = tx_hash
    # Confirmed fields hash (submitted name + CCCD, and OCR hash if present) + optional
    # off-chain EIP-712 KycFieldsAttestation. DocumentAttestation is not modified.
    try:
        from app.services.ocr.fields_hash import hash_fields
        from app.services.crypto import decrypt_pii as _dec

        number = _dec(app.id_number_enc) if app.id_number_enc else app.id_number
        confirmed = {
            "id_number": number,
            "full_name": app.full_name,
            "birth_date": "",
            "sex": "",
            "nationality": "Nước ngoài" if foreign else "Việt Nam",
            "residence": "",
        }
        if app.ocr_extraction_id:
            from app.models.db import OcrExtraction
            import json as _json

            ext = db.get(OcrExtraction, app.ocr_extraction_id)
            if ext:
                try:
                    raw = _json.loads(_dec(ext.extracted_enc)) if ext.extracted_enc else _json.loads(ext.extracted_json or "{}")
                except Exception:
                    raw = {}
                for key in ("birth_date", "sex", "nationality", "residence"):
                    if raw.get(key):
                        confirmed[key] = raw[key]
                ext.status = "confirmed"
                ext.confirmed_by = reviewer.id
                ext.confirmed_at = datetime.utcnow()
        app.ocr_fields_hash = hash_fields(confirmed, kind="cccd")
        try:
            from app.services import eip712
            from app.services.chain import private_key_for_role

            typed = eip712.kyc_fields_typed_data(
                eip712.domain(),
                account=addr,
                fields_hash=app.ocr_fields_hash,
                nonce=app.id,
                deadline=eip712.default_deadline(24 * 3600),
            )
            sig = eip712.sign(typed, private_key_for_role("compliance"))
            app.ocr_attestation_json = __import__("json").dumps(typed, sort_keys=True)
            app.ocr_attestation_sig = sig
            app.ocr_attestation_digest = eip712.digest_of(typed)
        except Exception:
            pass  # lab without DocumentRegistry: still keep the hash on the approval record
    except Exception:
        pass
    db.commit()
    notify(db, applicant.id, "kyc", "Hồ sơ KYC đã được duyệt",
           "Ví của bạn đã vào whitelist on-chain, bạn có thể mua và nhận token.", tx_hash=tx_hash, link="/dashboard")
    return {
        "id": app.id,
        "status": app.status,
        "tx_hash": tx_hash,
        "address": addr,
        "foreign": _on_chain_foreign(addr),
        "ocr_fields_hash": app.ocr_fields_hash,
        "ocr_attestation_digest": app.ocr_attestation_digest,
        "onchain_identity": claims.get("identity"),
        "claim_tx_hashes": claims.get("tx_hashes", []),
        "tier": tier,
        "residency_country": residency,
    }


class RejectBody(BaseModel):
    reason: str = "Hồ sơ KYC không đạt"
    reason_code: str = "KYC_REJECTED"


@router.post("/{kyc_id}/reject")
def reject_kyc(
    kyc_id: int,
    body: RejectBody | None = None,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    app = db.get(KycApplication, kyc_id)
    if not app:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ KYC")
    if app.status != "pending":
        raise HTTPException(status_code=400, detail="Hồ sơ KYC này đã được xử lý")
    body = body or RejectBody()
    applicant = db.get(User, app.user_id)
    if applicant is not None:
        _profile_to(db, applicant, "rejected", reviewer, reason=body.reason, reason_code=body.reason_code)
    app.status = "rejected"
    app.note = (app.note + "\n" if app.note else "") + f"[{body.reason_code}] {body.reason}"
    app.reviewed_at = datetime.utcnow()
    app.reviewer_id = reviewer.id
    db.commit()
    notify(db, app.user_id, "kyc", "Hồ sơ KYC bị từ chối",
           "Bộ phận tuân thủ đã từ chối hồ sơ. Hãy kiểm tra thông tin và nộp lại.", link="/dashboard")
    return {"id": app.id, "status": app.status}


@router.post("/unwhitelist/{user_id}")
def unwhitelist_lab_wallet(
    user_id: int,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản")
    addr = Web3.to_checksum_address(target.address)
    if not _on_chain_verified(addr):
        return {"user_id": target.id, "address": addr, "verified": False, "tx_hash": None}
    registry = contract("IdentityRegistry")
    tx_hash = send_role_tx(
        role="compliance",
        user_id=reviewer.id,
        action="removeFromWhitelist",
        contract_name="IdentityRegistry",
        fn=registry.functions.removeFromWhitelist(addr),
        db=db,
    )
    onchainid.revoke_claims(db, wallet=addr, actor_id=reviewer.id)
    _profile_to(db, target, "revoked", reviewer, reason="Compliance gỡ ví khỏi whitelist",
                reason_code="COMPLIANCE_REMOVED")
    # Record the removal so the investor's dashboard can say so (not "Chưa KYC").
    db.add(
        KycApplication(
            user_id=target.id,
            full_name=target.display_name,
            id_number="lab-removed",
            note="Removed from the whitelist by compliance",
            status="removed",
            reviewed_at=datetime.utcnow(),
            reviewer_id=reviewer.id,
            tx_hash=tx_hash,
        )
    )
    db.commit()
    notify(db, target.id, "kyc", "Ví đã bị gỡ khỏi whitelist",
           "Bộ phận tuân thủ đã gỡ ví của bạn khỏi whitelist; bạn tạm thời không giao dịch được.", tx_hash=tx_hash)
    return {"user_id": target.id, "address": addr, "verified": False, "tx_hash": tx_hash}


def _asset_or_404(asset_id: int, db: Session) -> RealEstate:
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài sản hoặc token")
    return row


@router.get("/freezes/{asset_id}")
def list_freezes(
    asset_id: int,
    _: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    """Frozen status of every lab wallet on one property token."""
    row = _asset_or_404(asset_id, db)
    token = asset_token(row.token_address)
    out = []
    for u in db.query(User).order_by(User.id).all():
        addr = Web3.to_checksum_address(u.address)
        out.append(
            {
                "user_id": u.id,
                "username": u.username,
                "display_name": u.display_name,
                "role_label": u.role_label,
                "address": addr,
                "frozen": bool(token.functions.isFrozen(addr).call()),
                "balance": str(token.functions.balanceOf(addr).call()),
            }
        )
    return out


class FreezeBody(BaseModel):
    asset_id: int
    user_id: int
    frozen: bool


@router.post("/freeze")
def set_frozen(
    body: FreezeBody,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    row = _asset_or_404(body.asset_id, db)
    target = db.get(User, body.user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản")
    addr = Web3.to_checksum_address(target.address)
    token = asset_token(row.token_address)
    tx_hash = send_role_tx(
        role="compliance",
        user_id=reviewer.id,
        action="freeze" if body.frozen else "unfreeze",
        contract_name="AssetToken",
        fn=token.functions.setFrozen(addr, body.frozen),
        db=db,
    )
    if body.frozen:
        notify(db, target.id, "freeze", f"Ví bị đóng băng với {row.symbol}",
               f"Bộ phận tuân thủ đã đóng băng ví của bạn với tài sản «{row.title}».", tx_hash=tx_hash)
    else:
        notify(db, target.id, "freeze", f"Ví được mở băng với {row.symbol}",
               f"Ví của bạn đã giao dịch lại được với tài sản «{row.title}».", tx_hash=tx_hash)
    return {"asset_id": row.id, "user_id": target.id, "address": addr, "frozen": body.frozen, "tx_hash": tx_hash}
