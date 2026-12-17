import hashlib
import json
import logging
import secrets
from datetime import datetime, timedelta

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import InvestorProfile, KycApplication, LinkedWallet, LinkedWalletChallenge, RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import asset_token, contract, send_role_tx
from app.services.crypto import decrypt_bytes, decrypt_pii, encrypt_bytes, encrypt_pii, mask_tail
from app.services.notify import notify, notify_role
from app.services import eip712, onchainid
from app.services import workflow as wf

router = APIRouter(prefix="/kyc", tags=["kyc"])
logger = logging.getLogger(__name__)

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
            raise HTTPException(
                status_code=400,
                detail=tr(
                    "Nhà đầu tư nước ngoài không thể dùng mã cư trú 704 (Việt Nam).",
                    "Foreign investors cannot use residency country code 704 (Vietnam).",
                ),
            )
        if foreign is False and country != onchainid.VIETNAM:
            raise HTTPException(
                status_code=400,
                detail=tr(
                    "Nhà đầu tư trong nước phải dùng mã cư trú 704 (Việt Nam).",
                    "Domestic investors must use residency country code 704 (Vietnam).",
                ),
            )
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
        raise HTTPException(status_code=400, detail=tr("Bảng câu hỏi không hợp lệ.", "Invalid questionnaire data."))
    missing = [k for k in _QUESTIONNAIRE_KEYS if k not in answers]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=tr(f"Thiếu câu trả lời cho các mục: {', '.join(missing)}.", f"Missing required answers: {', '.join(missing)}."),
        )
    cleaned: dict = {}
    for key, allowed in _QUESTIONNAIRE_ENUMS.items():
        raw = answers.get(key)
        if not isinstance(raw, str) or not raw.strip() or raw.strip() not in allowed:
            raise HTTPException(
                status_code=400,
                detail=tr(f"Giá trị bảng câu hỏi không hợp lệ ({key}).", f"Invalid questionnaire value ({key})."),
            )
        cleaned[key] = raw.strip()
    if not isinstance(answers.get("professional"), bool):
        raise HTTPException(
            status_code=400,
            detail=tr("Giá trị bảng câu hỏi không hợp lệ (professional).", "Invalid questionnaire value (professional)."),
        )
    if answers.get("understands_rwa_risks") is not True:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Bạn cần xác nhận đã hiểu rõ rủi ro đầu tư tài sản số hóa.",
                "You must confirm that you understand the investment risks.",
            ),
        )
    cleaned["professional"] = answers["professional"]
    cleaned["understands_rwa_risks"] = True
    return cleaned


def _questionnaire_complete(answers: dict | None) -> bool:
    try:
        _validate_questionnaire(answers)
    except HTTPException:
        return False
    return True


def _can_renew_profile(db: Session, user: User) -> tuple[InvestorProfile | None, bool]:
    prof = wf.investor_profile(db, user.id) if user.role_label == "investor" else None
    can_renew = prof is not None and prof.kyc_status in ("expired", "revoked", "rejected")
    return prof, can_renew


def _assert_can_edit_onboarding(db: Session, user: User) -> None:
    """Block mid-wizard writes once a pending app exists, the wallet is verified, or rejections lock it."""
    prof, can_renew = _can_renew_profile(db, user)
    if prof is not None and prof.locked_until is not None and prof.locked_until > datetime.utcnow():
        raise HTTPException(
            status_code=409,
            detail=tr(
                "Hồ sơ KYC đang tạm khóa 30 ngày do bị từ chối nhiều lần. Vui lòng thử lại sau.",
                "KYC submission is locked for 30 days due to repeated rejections. Please try again later.",
            ),
        )
    if not can_renew and _on_chain_verified(user.address):
        raise HTTPException(
            status_code=409,
            detail=tr("Ví của bạn đã được xác minh, không cần nộp lại hồ sơ.", "Your wallet is already verified; no resubmission is needed."),
        )
    pending = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == user.id, KycApplication.status == "pending")
        .first()
    )
    if pending:
        raise HTTPException(
            status_code=409,
            detail=tr("Bạn đã có hồ sơ KYC đang chờ duyệt.", "You already have a KYC application pending review."),
        )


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
            "multi_wallet_soon": False,
            "linked_count": 0,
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
    prof = wf.investor_profile(db, user.id) if user.role_label == "investor" else None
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
    elif latest and latest.status == "rejected":
        steps = _step_flags(None, user)
        steps["profile"]["full_name"] = latest.full_name or ""
        status = "rejected"
        app_id = latest.id
    elif latest:
        steps = _step_flags(latest, user)
        status = latest.status
        app_id = latest.id
    else:
        steps = _step_flags(None, user)
        status = prof.kyc_status if prof else "none"
        app_id = None
    steps["wallet"]["linked_count"] = (
        db.query(LinkedWallet)
        .filter(LinkedWallet.user_id == user.id, LinkedWallet.status.in_(ACTIVE_LINKED_STATUSES))
        .count()
    )
    return {
        "status": status,
        "draft_id": draft.id if draft else None,
        "application_id": app_id,
        "rejection_count": int(prof.rejection_count or 0) if prof else 0,
        "locked_until": (prof.locked_until.isoformat() + "Z") if (prof and prof.locked_until) else None,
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
        raise HTTPException(
            status_code=400,
            detail=tr("Vui lòng nhập đầy đủ họ tên và số giấy tờ tùy thân.", "Please enter your full name and ID number."),
        )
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
        raise HTTPException(
            status_code=400,
            detail=tr("Kết quả quét giấy tờ không hợp lệ hoặc không thuộc về tài khoản của bạn.", "Document scan result is invalid or does not belong to you."),
        )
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
        raise HTTPException(status_code=400, detail=tr("Vui lòng chọn ảnh chân dung (selfie).", "Please select a selfie image."))
    if len(data) > _SELFIE_MAX_BYTES:
        raise HTTPException(status_code=400, detail=tr("Ảnh chân dung tối đa 8 MB.", "Selfie image must be 8 MB or smaller."))
    declared = _normalize_selfie_ctype(file.content_type)
    if declared not in _SELFIE_TYPES:
        raise HTTPException(status_code=400, detail=tr("Ảnh chân dung phải ở định dạng JPEG, PNG hoặc WebP.", "Selfie must be a JPEG, PNG, or WebP image."))
    sniffed = _sniff_selfie(data)
    if sniffed is None:
        raise HTTPException(status_code=400, detail=tr("Tệp ảnh chân dung không hợp lệ (chỉ hỗ trợ JPEG, PNG, WebP).", "Invalid selfie file (only JPEG, PNG, or WebP is supported)."))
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
        raise HTTPException(status_code=400, detail=tr("Chưa có bản nháp hồ sơ KYC.", "No KYC onboarding draft found."))
    steps = _step_flags(draft, user)
    missing = [k for k in ("profile", "documents", "selfie", "questionnaire", "wallet") if not steps[k]["done"]]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Vui lòng hoàn tất các bước còn thiếu trước khi nộp: {', '.join(missing)}.",
                f"Please complete the remaining onboarding steps before submitting: {', '.join(missing)}.",
            ),
        )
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
        db,
        "compliance",
        "kyc",
        "Hồ sơ KYC mới chờ duyệt",
        f"{user.display_name} ({user.username}) vừa nộp hồ sơ KYC.",
        link="/dashboard/review",
        title_en="New KYC application awaiting review",
        message_en=f"{user.display_name} ({user.username}) submitted a KYC application.",
    )
    return {"id": draft.id, "status": draft.status}


@router.post("/submit")
def submit_kyc(
    body: SubmitKyc,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    if not body.full_name.strip() or not body.id_number.strip():
        raise HTTPException(
            status_code=400,
            detail=tr("Vui lòng nhập đầy đủ họ tên và số giấy tờ tùy thân.", "Please enter your full name and ID number."),
        )
    pending = (
        db.query(KycApplication)
        .filter(KycApplication.user_id == user.id, KycApplication.status == "pending")
        .first()
    )
    if pending:
        raise HTTPException(
            status_code=409,
            detail=tr("Bạn đã có hồ sơ KYC đang chờ duyệt.", "You already have a KYC application pending review."),
        )
    _, can_renew = _can_renew_profile(db, user)
    if not can_renew and _on_chain_verified(user.address):
        raise HTTPException(
            status_code=409,
            detail=tr("Ví của bạn đã được xác minh, không cần nộp lại hồ sơ.", "Your wallet is already verified; no resubmission is needed."),
        )
    extraction = None
    if body.ocr_extraction_id:
        from app.models.db import OcrExtraction

        extraction = db.get(OcrExtraction, body.ocr_extraction_id)
        if not extraction or extraction.kind != "cccd" or extraction.user_id not in {user.id, None}:
            raise HTTPException(
                status_code=400,
                detail=tr("Kết quả quét giấy tờ không hợp lệ hoặc không thuộc về tài khoản của bạn.", "Document scan result is invalid or does not belong to you."),
            )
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
    notify_role(
        db,
        "compliance",
        "kyc",
        "Hồ sơ KYC mới chờ duyệt",
        f"{user.display_name} ({user.username}) vừa nộp hồ sơ KYC.",
        link="/dashboard/review",
        title_en="New KYC application awaiting review",
        message_en=f"{user.display_name} ({user.username}) submitted a KYC application.",
    )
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


# ---------------------------------------------------------------- linked wallets (P1-06)

MAX_LINKED_WALLETS_PER_USER = 5
LINKED_WALLET_CHALLENGE_TTL_MINUTES = 15
LINKED_WALLET_STUCK_SECONDS = 120
ACTIVE_LINKED_STATUSES = ("pending", "approving", "approved", "unlinking")
LINKED_WALLET_STATUSES = {"pending", "approving", "approved", "unlinking", "rejected", "unlinked"}


class LinkedWalletRequestBody(BaseModel):
    address: str
    signature: str
    nonce: str | None = Field(default=None, max_length=64)
    label: str = Field(default="", max_length=128)


class LinkedWalletActionBody(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)
    reason_code: str = Field(default="", max_length=64)


def linked_wallet_message(
    user: User,
    wallet_address: str,
    identity: str,
    *,
    nonce: str,
    chain_id: int,
    expires_at: datetime,
) -> str:
    """Pure-ASCII, single-use EIP-191 challenge message binding wallet, identity, chain and nonce."""
    addr_cs = Web3.to_checksum_address(wallet_address)
    ident_cs = Web3.to_checksum_address(identity)
    exp_iso = expires_at.replace(microsecond=0).isoformat() + "Z"
    return (
        "DiaSo Linked Wallet Ownership Proof\n"
        f"account: {user.username} (user_id={user.id})\n"
        f"wallet: {addr_cs}\n"
        f"identity: {ident_cs}\n"
        f"chain_id: {int(chain_id)}\n"
        f"nonce: {nonce}\n"
        f"expires_at: {exp_iso}"
    )


def _require_onchainid_available() -> None:
    if not onchainid.available():
        raise HTTPException(
            status_code=503,
            detail=tr(
                "Hệ thống Hồ sơ định danh số hiện chưa sẵn sàng.",
                "Digital Identity service is not currently available.",
            ),
        )


def _validate_new_wallet_address(raw: str, primary_address: str | None) -> str:
    if not primary_address or not Web3.is_address(primary_address):
        raise HTTPException(
            status_code=400,
            detail=tr("Tài khoản chưa có địa chỉ ví chính hợp lệ.", "Your account does not have a valid primary wallet address."),
        )
    cleaned = (raw or "").strip()
    if not cleaned or not Web3.is_address(cleaned):
        raise HTTPException(status_code=400, detail=tr("Địa chỉ ví không hợp lệ.", "Invalid wallet address."))
    addr = Web3.to_checksum_address(cleaned)
    if int(addr, 16) == 0:
        raise HTTPException(status_code=400, detail=tr("Không thể liên kết địa chỉ ví rỗng.", "Cannot link the zero address."))
    if addr.lower() == primary_address.lower():
        raise HTTPException(status_code=400, detail=tr("Ví này đã là ví chính của bạn.", "This wallet is already your primary wallet."))
    return addr


def _verify_wallet_ownership_sig(message: str, signature: str, expected_address: str) -> str:
    sig_hex = (signature or "").strip()
    if not sig_hex:
        raise HTTPException(status_code=400, detail=tr("Thiếu chữ ký xác nhận sở hữu ví.", "Wallet ownership signature is required."))
    try:
        raw = bytes.fromhex(sig_hex.lower().removeprefix("0x"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=tr("Chữ ký không đúng định dạng.", "Signature format is invalid.")) from exc
    if len(raw) != 65:
        raise HTTPException(status_code=400, detail=tr("Chữ ký không đúng độ dài tiêu chuẩn.", "Signature has an invalid length."))
    s = int.from_bytes(raw[32:64], "big")
    v = raw[64]
    if s == 0 or s > eip712.SECP256K1_N // 2:
        raise HTTPException(status_code=400, detail=tr("Chữ ký xác nhận ví không hợp lệ.", "Wallet signature is invalid."))
    if v not in (0, 1, 27, 28):
        raise HTTPException(status_code=400, detail=tr("Chữ ký xác nhận ví không hợp lệ.", "Wallet signature is invalid."))
    try:
        signer = Account.recover_message(encode_defunct(text=message), signature=sig_hex)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=tr("Chữ ký xác nhận ví không hợp lệ.", "Wallet signature is invalid.")) from exc
    expected_cs = Web3.to_checksum_address(expected_address)
    if Web3.to_checksum_address(signer) != expected_cs:
        raise HTTPException(
            status_code=400,
            detail=tr("Chữ ký không khớp với địa chỉ ví mới.", "Signature does not match the new wallet address."),
        )
    return expected_cs


def _resolve_user_identity(db: Session, user: User) -> str | None:
    if user.role_label == "investor":
        prof = wf.investor_profile(db, user.id)
        if prof.onchain_identity:
            return Web3.to_checksum_address(prof.onchain_identity)
    if user.address and Web3.is_address(user.address) and onchainid.available():
        try:
            return onchainid.identity_of(user.address)
        except Exception:  # noqa: BLE001
            return None
    return None


def _assert_wallet_unclaimed(
    db: Session,
    addr: str,
    *,
    owner_user_id: int,
    expected_identity: str | None,
    exclude_link_id: int | None = None,
) -> None:
    _require_onchainid_available()
    existing_user = db.query(User).filter(func.lower(User.address) == addr.lower()).first()
    if existing_user is not None:
        if existing_user.id == owner_user_id:
            raise HTTPException(status_code=400, detail=tr("Ví này đã là ví chính của bạn.", "This wallet is already your primary wallet."))
        raise HTTPException(status_code=409, detail=tr("Ví này đã được liên kết với tài khoản khác.", "This wallet is already linked to another account."))
    q = db.query(LinkedWallet).filter(
        LinkedWallet.address_lower == addr.lower(),
        LinkedWallet.status.in_(ACTIVE_LINKED_STATUSES),
    )
    if exclude_link_id is not None:
        q = q.filter(LinkedWallet.id != exclude_link_id)
    if q.first() is not None:
        raise HTTPException(
            status_code=409,
            detail=tr("Ví này đã có yêu cầu đang chờ hoặc đã được liên kết.", "This wallet already has a pending or active link request."),
        )
    try:
        chain_ident = onchainid.identity_of(addr)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to query ONCHAINID identity_of(%s): %s", addr, exc)
        raise HTTPException(
            status_code=503,
            detail=tr("Không thể kiểm tra Hồ sơ định danh số lúc này.", "Could not verify Digital Identity status right now."),
        ) from exc
    if chain_ident is not None and (not expected_identity or chain_ident.lower() != expected_identity.lower()):
        raise HTTPException(
            status_code=409,
            detail=tr("Ví này đã thuộc Hồ sơ định danh số của tài khoản khác.", "This wallet is already attached to another Digital Identity."),
        )


def _active_linked_count(db: Session, user_id: int) -> int:
    return (
        db.query(LinkedWallet)
        .filter(LinkedWallet.user_id == user_id, LinkedWallet.status.in_(ACTIVE_LINKED_STATUSES))
        .count()
    )


def _linked_wallet_dict(row: LinkedWallet, owner: User | None = None) -> dict:
    sig = row.signature or ""
    preview = f"{sig[:14]}…{sig[-6:]}" if len(sig) > 20 else sig
    out = {
        "id": row.id,
        "user_id": row.user_id,
        "address": row.address,
        "identity": row.identity,
        "status": row.status,
        "label": row.label or "",
        "signature_preview": preview,
        "message": row.message,
        "tx_hash": row.tx_hash,
        "unlink_tx_hash": row.unlink_tx_hash,
        "reviewer_id": row.reviewer_id,
        "review_note": row.review_note or "",
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
        "reviewed_at": row.reviewed_at.isoformat() + "Z" if row.reviewed_at else None,
        "unlinked_at": row.unlinked_at.isoformat() + "Z" if row.unlinked_at else None,
    }
    if owner is not None:
        out["user"] = {
            "id": owner.id,
            "username": owner.username,
            "display_name": owner.display_name,
            "address": owner.address,
        }
    return out


def _require_approved_investor_identity(db: Session, user: User, *, now: datetime) -> tuple[wf.InvestorProfile, str]:
    prof = wf.investor_profile(db, user.id)
    if prof.kyc_status != "approved":
        raise HTTPException(
            status_code=409,
            detail=tr(
                "Bạn cần hoàn tất duyệt KYC và có Hồ sơ định danh số trước khi liên kết ví phụ.",
                "You need an approved KYC and Digital Identity before linking a secondary wallet.",
            ),
        )
    if prof.kyc_expires_at is not None and prof.kyc_expires_at <= now:
        raise HTTPException(
            status_code=409,
            detail=tr("Hồ sơ KYC đã hết hạn. Vui lòng gia hạn KYC trước.", "Your KYC has expired. Please renew your KYC first."),
        )
    identity = _resolve_user_identity(db, user)
    if not identity:
        raise HTTPException(
            status_code=409,
            detail=tr(
                "Tài khoản chưa có Hồ sơ định danh số hợp lệ nên chưa thể liên kết ví phụ.",
                "Your account does not have a valid Digital Identity yet and cannot link a secondary wallet.",
            ),
        )
    return prof, Web3.to_checksum_address(identity)


@router.get("/me/linked-wallets/challenge")
def linked_wallet_challenge(
    address: str,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    """Create a single-use, time-bounded ASCII EIP-191 challenge for proving ownership of `address`."""
    _require_onchainid_available()
    now = datetime.utcnow()
    _prof, identity = _require_approved_investor_identity(db, user, now=now)
    addr = _validate_new_wallet_address(address, user.address)
    if _active_linked_count(db, user.id) >= MAX_LINKED_WALLETS_PER_USER:
        raise HTTPException(
            status_code=409,
            detail=tr(
                f"Đã đạt giới hạn tối đa {MAX_LINKED_WALLETS_PER_USER} ví phụ đang chờ hoặc đã liên kết.",
                f"You have reached the maximum of {MAX_LINKED_WALLETS_PER_USER} pending or linked secondary wallets.",
            ),
        )
    _assert_wallet_unclaimed(db, addr, owner_user_id=user.id, expected_identity=identity)
    # Invalidate any prior unused challenges for (user, address) before issuing a new one.
    (
        db.query(LinkedWalletChallenge)
        .filter(
            LinkedWalletChallenge.user_id == user.id,
            func.lower(LinkedWalletChallenge.address) == addr.lower(),
            LinkedWalletChallenge.used_at.is_(None),
            LinkedWalletChallenge.expires_at > now,
        )
        .update({"expires_at": now - timedelta(seconds=1)}, synchronize_session=False)
    )
    chain_id = int(get_settings().chain_id or 31337)
    nonce = secrets.token_hex(16)
    expires_at = (now + timedelta(minutes=LINKED_WALLET_CHALLENGE_TTL_MINUTES)).replace(microsecond=0)
    message = linked_wallet_message(
        user,
        addr,
        identity,
        nonce=nonce,
        chain_id=chain_id,
        expires_at=expires_at,
    )
    ch = LinkedWalletChallenge(
        user_id=user.id,
        address=addr,
        identity=identity,
        nonce=nonce,
        chain_id=chain_id,
        message=message,
        expires_at=expires_at,
        created_at=now,
    )
    db.add(ch)
    db.commit()
    return {
        "address": addr,
        "identity": identity,
        "nonce": nonce,
        "chain_id": chain_id,
        "expires_at": expires_at.isoformat() + "Z",
        "message": message,
    }


@router.get("/me/linked-wallets")
def my_linked_wallets(
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(LinkedWallet)
        .filter(LinkedWallet.user_id == user.id)
        .order_by(LinkedWallet.id.desc())
        .all()
    )
    primary = Web3.to_checksum_address(user.address) if user.address and Web3.is_address(user.address) else None
    return {
        "primary_address": primary,
        "identity": _resolve_user_identity(db, user),
        "wallets": [_linked_wallet_dict(r) for r in rows],
    }


@router.post("/me/linked-wallets", status_code=201)
def request_linked_wallet(
    body: LinkedWalletRequestBody,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    _require_onchainid_available()
    now = datetime.utcnow()
    _prof, identity = _require_approved_investor_identity(db, user, now=now)
    addr = _validate_new_wallet_address(body.address, user.address)
    if _active_linked_count(db, user.id) >= MAX_LINKED_WALLETS_PER_USER:
        raise HTTPException(
            status_code=409,
            detail=tr(
                f"Đã đạt giới hạn tối đa {MAX_LINKED_WALLETS_PER_USER} ví phụ đang chờ hoặc đã liên kết.",
                f"You have reached the maximum of {MAX_LINKED_WALLETS_PER_USER} pending or linked secondary wallets.",
            ),
        )

    q_ch = db.query(LinkedWalletChallenge).filter(
        LinkedWalletChallenge.user_id == user.id,
        func.lower(LinkedWalletChallenge.address) == addr.lower(),
    )
    if body.nonce:
        q_ch = q_ch.filter(LinkedWalletChallenge.nonce == body.nonce.strip())
    else:
        q_ch = q_ch.filter(LinkedWalletChallenge.used_at.is_(None)).order_by(LinkedWalletChallenge.id.desc())
    ch = q_ch.first()
    if ch is None:
        raise HTTPException(
            status_code=400,
            detail=tr("Không tìm thấy yêu cầu ký cho ví này. Vui lòng tạo thông điệp xác nhận mới.", "No signing challenge found for this wallet. Please request a new message."),
        )
    if ch.used_at is not None:
        raise HTTPException(
            status_code=400,
            detail=tr("Thông điệp xác nhận này đã được sử dụng. Vui lòng tạo thông điệp mới.", "This signing challenge has already been used. Please request a new message."),
        )
    if ch.expires_at < now:
        raise HTTPException(
            status_code=400,
            detail=tr("Thông điệp xác nhận đã hết hạn. Vui lòng tạo thông điệp mới.", "This signing challenge has expired. Please request a new message."),
        )
    if ch.identity.lower() != identity.lower():
        raise HTTPException(
            status_code=409,
            detail=tr("Hồ sơ định danh số của tài khoản đã thay đổi. Vui lòng ký lại thông điệp mới.", "Your Digital Identity has changed. Please sign a new message."),
        )

    _verify_wallet_ownership_sig(ch.message, body.signature, addr)
    _assert_wallet_unclaimed(db, addr, owner_user_id=user.id, expected_identity=identity)

    consumed = (
        db.query(LinkedWalletChallenge)
        .filter(LinkedWalletChallenge.id == ch.id, LinkedWalletChallenge.used_at.is_(None))
        .update({"used_at": now}, synchronize_session=False)
    )
    if consumed != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail=tr("Thông điệp xác nhận này đã được sử dụng.", "This signing challenge has already been used."))

    row = LinkedWallet(
        user_id=user.id,
        address=addr,
        address_lower=addr.lower(),
        identity=identity,
        status="pending",
        message=ch.message,
        signature=body.signature.strip(),
        label=(body.label or "").strip(),
        created_at=now,
    )
    db.add(row)
    try:
        db.flush()
        wf.append_audit(
            db,
            "linked_wallet",
            row.id,
            "none",
            "pending",
            user,
            {"now": now, "reason": f"Yêu cầu liên kết ví phụ {addr} vào {identity}"},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=tr("Ví này đã có yêu cầu đang chờ hoặc đã được liên kết.", "This wallet already has a pending or active link request."),
        ) from exc
    db.refresh(row)
    notify_role(
        db,
        "compliance",
        "kyc",
        "Yêu cầu liên kết ví phụ mới",
        f"{user.display_name} ({user.username}) yêu cầu liên kết ví {addr}.",
        link="/dashboard/review",
        title_en="New secondary wallet link request",
        message_en=f"{user.display_name} ({user.username}) requested to link wallet {addr}.",
    )
    return _linked_wallet_dict(row)


@router.get("/linked-wallets")
def list_linked_wallets_queue(
    status: str | None = None,
    _: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    q = db.query(LinkedWallet)
    if status is not None and status != "":
        if status not in LINKED_WALLET_STATUSES:
            raise HTTPException(status_code=400, detail=tr("Trạng thái lọc không hợp lệ.", "Invalid filter status."))
        q = q.filter(LinkedWallet.status == status)
    rows = q.order_by(LinkedWallet.id.desc()).all()
    user_ids = {r.user_id for r in rows}
    users_by_id = (
        {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()}
        if user_ids
        else {}
    )
    return [_linked_wallet_dict(r, users_by_id.get(r.user_id)) for r in rows]


@router.post("/linked-wallets/{link_id}/approve")
def approve_linked_wallet(
    link_id: int,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    _require_onchainid_available()
    row = db.get(LinkedWallet, link_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy yêu cầu liên kết ví.", "Wallet link request not found."))
    if row.status not in ("pending", "approving"):
        raise HTTPException(status_code=400, detail=tr("Yêu cầu liên kết ví này đã được xử lý.", "This wallet link request has already been processed."))
    from_state = row.status
    prev_reviewed_at = row.reviewed_at
    owner = db.get(User, row.user_id)
    if not owner or not owner.address or not Web3.is_address(owner.address):
        raise HTTPException(
            status_code=400,
            detail=tr("Không tìm thấy tài khoản hoặc địa chỉ ví chính hợp lệ.", "Account or valid primary wallet address not found."),
        )

    _verify_wallet_ownership_sig(row.message, row.signature, row.address)
    now = datetime.utcnow()
    prof, identity = _require_approved_investor_identity(db, owner, now=now)
    if not row.identity or row.identity.lower() != identity.lower():
        raise HTTPException(
            status_code=409,
            detail=tr("Chữ ký không khớp với Hồ sơ định danh số hiện tại. Nhà đầu tư cần ký lại.", "Signature does not match the current Digital Identity; the investor must re-sign."),
        )

    try:
        chain_st = onchainid.status(owner.address)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to query ONCHAINID status(%s): %s", owner.address, exc)
        raise HTTPException(
            status_code=503,
            detail=tr("Không thể kiểm tra trạng thái Hồ sơ định danh số lúc này.", "Could not check Digital Identity status right now."),
        ) from exc
    if not chain_st.get("verified"):
        raise HTTPException(
            status_code=409,
            detail=tr("Ví chính của nhà đầu tư chưa được xác minh Hồ sơ định danh số.", "The investor's primary wallet does not have a verified Digital Identity."),
        )
    chain_ident = chain_st.get("identity")
    if not chain_ident or chain_ident.lower() != identity.lower():
        raise HTTPException(
            status_code=409,
            detail=tr("Hồ sơ định danh số trên hệ thống không khớp với hồ sơ nhà đầu tư.", "Recorded Digital Identity does not match the investor's profile."),
        )
    if prof.residency_country is not None:
        country = int(prof.residency_country)
    elif chain_st.get("country") is not None:
        country = int(chain_st["country"])
    else:
        raise HTTPException(
            status_code=409,
            detail=tr("Thiếu thông tin quốc gia cư trú. Vui lòng cập nhật hồ sơ KYC trước.", "Missing residency country information. Please update the KYC profile first."),
        )

    try:
        chain_w_ident = onchainid.identity_of(row.address)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to query ONCHAINID identity_of(%s): %s", row.address, exc)
        raise HTTPException(
            status_code=503,
            detail=tr("Không thể kiểm tra Hồ sơ định danh số lúc này.", "Could not check Digital Identity status right now."),
        ) from exc

    if from_state == "approving":
        if chain_w_ident is not None and chain_w_ident.lower() == identity.lower():
            _assert_wallet_unclaimed(
                db,
                row.address,
                owner_user_id=owner.id,
                expected_identity=identity,
                exclude_link_id=row.id,
            )
            finalized = (
                db.query(LinkedWallet)
                .filter(LinkedWallet.id == link_id, LinkedWallet.status == "approving")
                .update(
                    {
                        "status": "approved",
                        "identity": identity,
                        "reviewer_id": reviewer.id,
                        "reviewed_at": now,
                    },
                    synchronize_session=False,
                )
            )
            if finalized != 1:
                db.rollback()
                raise HTTPException(status_code=409, detail=tr("Yêu cầu liên kết ví này đã được xử lý.", "This wallet link request has already been processed."))
            db.expire(row)
            row = db.get(LinkedWallet, link_id)
            wf.append_audit(
                db,
                "linked_wallet",
                row.id,
                "approving",
                "approved",
                reviewer,
                {
                    "now": now,
                    "reason": f"Đối soát hoàn tất liên kết ví phụ {row.address} vào {identity}",
                    "tx_hash": row.tx_hash or "",
                },
            )
            db.commit()
            db.refresh(row)
            notify(
                db,
                owner.id,
                "kyc",
                "Ví phụ đã được liên kết vào Hồ sơ định danh số",
                f"Ví {row.address} đã được duyệt và gắn vào Hồ sơ định danh số của bạn.",
                tx_hash=row.tx_hash,
                link="/dashboard/profile",
                title_en="Secondary wallet linked to Digital Identity",
                message_en=f"Wallet {row.address} has been approved and linked to your Digital Identity.",
            )
            return _linked_wallet_dict(row, owner)

        is_stale = prev_reviewed_at is None or (now - prev_reviewed_at).total_seconds() >= LINKED_WALLET_STUCK_SECONDS
        if not is_stale:
            raise HTTPException(status_code=409, detail=tr("Yêu cầu liên kết ví này đang được xử lý.", "This wallet link request is currently being processed."))
        if chain_w_ident is not None:
            db.query(LinkedWallet).filter(
                LinkedWallet.id == link_id, LinkedWallet.status == "approving"
            ).update({"status": "pending", "reviewed_at": None}, synchronize_session=False)
            db.commit()
            raise HTTPException(
                status_code=409,
                detail=tr("Ví này đã thuộc Hồ sơ định danh số của tài khoản khác.", "This wallet is already attached to another Digital Identity."),
            )
        _assert_wallet_unclaimed(
            db,
            row.address,
            owner_user_id=owner.id,
            expected_identity=identity,
            exclude_link_id=row.id,
        )
        stale_cond = (
            LinkedWallet.reviewed_at.is_(None)
            if prev_reviewed_at is None
            else LinkedWallet.reviewed_at == prev_reviewed_at
        )
        claimed = (
            db.query(LinkedWallet)
            .filter(LinkedWallet.id == link_id, LinkedWallet.status == "approving", stale_cond)
            .update({"reviewed_at": now}, synchronize_session=False)
        )
        if claimed != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail=tr("Yêu cầu liên kết ví này đang được xử lý.", "This wallet link request is currently being processed."))
        db.commit()
    else:
        _assert_wallet_unclaimed(
            db,
            row.address,
            owner_user_id=owner.id,
            expected_identity=identity,
            exclude_link_id=row.id,
        )
        # Atomically claim the row before sending the on-chain tx so concurrent reviewers cannot
        # submit duplicate ClaimIdentityRegistry.registerIdentity transactions.
        claimed = (
            db.query(LinkedWallet)
            .filter(LinkedWallet.id == link_id, LinkedWallet.status == "pending")
            .update({"status": "approving", "reviewed_at": now}, synchronize_session=False)
        )
        if claimed != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail=tr("Yêu cầu liên kết ví này đang được xử lý.", "This wallet link request is currently being processed."))
        db.commit()

    try:
        tx_hash = onchainid.register_linked_wallet(
            db,
            wallet=row.address,
            identity=identity,
            country=country,
            actor_id=reviewer.id,
        )
    except Exception:
        db.rollback()
        db.query(LinkedWallet).filter(
            LinkedWallet.id == link_id, LinkedWallet.status == "approving"
        ).update({"status": "pending", "reviewed_at": None}, synchronize_session=False)
        db.commit()
        raise

    row = db.get(LinkedWallet, link_id)
    row.status = "approved"
    row.identity = identity
    row.tx_hash = tx_hash
    row.reviewer_id = reviewer.id
    row.reviewed_at = now
    wf.append_audit(
        db,
        "linked_wallet",
        row.id,
        from_state,
        "approved",
        reviewer,
        {"now": now, "reason": f"Duyệt liên kết ví phụ {row.address} vào {identity}", "tx_hash": tx_hash or ""},
    )
    db.commit()
    db.refresh(row)
    notify(
        db,
        owner.id,
        "kyc",
        "Ví phụ đã được liên kết vào Hồ sơ định danh số",
        f"Ví {row.address} đã được duyệt và gắn vào Hồ sơ định danh số của bạn.",
        tx_hash=tx_hash,
        link="/dashboard/profile",
        title_en="Secondary wallet linked to Digital Identity",
        message_en=f"Wallet {row.address} has been approved and linked to your Digital Identity.",
    )
    return _linked_wallet_dict(row, owner)


@router.post("/linked-wallets/{link_id}/reject")
def reject_linked_wallet(
    link_id: int,
    body: LinkedWalletActionBody | None = None,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    row = db.get(LinkedWallet, link_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy yêu cầu liên kết ví.", "Wallet link request not found."))
    if row.status != "pending":
        raise HTTPException(status_code=400, detail=tr("Yêu cầu liên kết ví này đã được xử lý.", "This wallet link request has already been processed."))
    if body is not None and body.reason is not None and not body.reason.strip():
        raise HTTPException(status_code=400, detail=tr("Vui lòng nhập lý do từ chối.", "Please enter a rejection reason."))
    reason = (body.reason.strip() if body and body.reason else tr("Yêu cầu liên kết ví bị từ chối", "Wallet link request rejected"))
    reason_code = (body.reason_code.strip() if body and body.reason_code else "WALLET_LINK_REJECTED")
    now = datetime.utcnow()
    updated = (
        db.query(LinkedWallet)
        .filter(LinkedWallet.id == link_id, LinkedWallet.status == "pending")
        .update(
            {
                "status": "rejected",
                "reviewer_id": reviewer.id,
                "reviewed_at": now,
                "review_note": reason,
            },
            synchronize_session=False,
        )
    )
    if updated != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail=tr("Yêu cầu liên kết ví này đã được xử lý.", "This wallet link request has already been processed."))
    db.expire(row)
    row = db.get(LinkedWallet, link_id)
    wf.append_audit(
        db,
        "linked_wallet",
        row.id,
        "pending",
        "rejected",
        reviewer,
        {"now": now, "reason": f"[{row.address}] {reason}", "reason_code": reason_code},
    )
    db.commit()
    db.refresh(row)
    notify(
        db,
        row.user_id,
        "kyc",
        "Yêu cầu liên kết ví bị từ chối",
        f"Yêu cầu liên kết ví {row.address} bị từ chối: {reason}.",
        link="/dashboard/profile",
        title_en="Secondary wallet link rejected",
        message_en=f"Your request to link wallet {row.address} was rejected: {reason}.",
    )
    return _linked_wallet_dict(row, db.get(User, row.user_id))


@router.post("/linked-wallets/{link_id}/unlink")
def unlink_linked_wallet(
    link_id: int,
    body: LinkedWalletActionBody | None = None,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    _require_onchainid_available()
    row = db.get(LinkedWallet, link_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy ví phụ đã liên kết.", "Linked wallet not found."))
    if row.status not in ("approved", "unlinking"):
        raise HTTPException(
            status_code=400,
            detail=tr("Chỉ có thể gỡ ví phụ đang ở trạng thái đã liên kết.", "Only currently linked secondary wallets can be unlinked."),
        )
    if body is not None and body.reason is not None and not body.reason.strip():
        raise HTTPException(status_code=400, detail=tr("Vui lòng nhập lý do gỡ liên kết.", "Please enter a reason for unlinking."))
    reason = (body.reason.strip() if body and body.reason else tr("Bộ phận Tuân thủ gỡ liên kết ví phụ", "Compliance unlinked secondary wallet"))
    reason_code = (body.reason_code.strip() if body and body.reason_code else "WALLET_UNLINKED")
    from_state = row.status
    prev_unlinked_at = row.unlinked_at
    now = datetime.utcnow()

    if from_state == "unlinking":
        try:
            chain_w_ident = onchainid.identity_of(row.address)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to query ONCHAINID identity_of(%s): %s", row.address, exc)
            raise HTTPException(
                status_code=503,
                detail=tr("Không thể kiểm tra Hồ sơ định danh số lúc này.", "Could not check Digital Identity status right now."),
            ) from exc
        if chain_w_ident is None:
            finalized = (
                db.query(LinkedWallet)
                .filter(LinkedWallet.id == link_id, LinkedWallet.status == "unlinking")
                .update(
                    {
                        "status": "unlinked",
                        "unlinked_at": now,
                        "reviewer_id": reviewer.id,
                        "review_note": reason,
                    },
                    synchronize_session=False,
                )
            )
            if finalized != 1:
                db.rollback()
                raise HTTPException(status_code=409, detail=tr("Ví phụ này đã được gỡ liên kết.", "This secondary wallet has already been unlinked."))
            db.expire(row)
            row = db.get(LinkedWallet, link_id)
            wf.append_audit(
                db,
                "linked_wallet",
                row.id,
                "unlinking",
                "unlinked",
                reviewer,
                {
                    "now": now,
                    "reason": f"[{row.address} / {row.identity or '-'}] {reason}",
                    "reason_code": reason_code,
                    "tx_hash": row.unlink_tx_hash or "",
                },
            )
            db.commit()
            db.refresh(row)
            notify(
                db,
                row.user_id,
                "kyc",
                "Ví phụ đã bị gỡ khỏi Hồ sơ định danh số",
                f"Bộ phận Tuân thủ đã gỡ liên kết ví {row.address}: {reason}.",
                tx_hash=row.unlink_tx_hash,
                link="/dashboard/profile",
                title_en="Secondary wallet unlinked from Digital Identity",
                message_en=f"Compliance has unlinked wallet {row.address}: {reason}.",
            )
            return _linked_wallet_dict(row, db.get(User, row.user_id))

        is_stale = prev_unlinked_at is None or (now - prev_unlinked_at).total_seconds() >= LINKED_WALLET_STUCK_SECONDS
        if not is_stale:
            raise HTTPException(status_code=409, detail=tr("Ví phụ này đang được xử lý gỡ liên kết.", "This secondary wallet is currently being unlinked."))
        stale_cond = (
            LinkedWallet.unlinked_at.is_(None)
            if prev_unlinked_at is None
            else LinkedWallet.unlinked_at == prev_unlinked_at
        )
        claimed = (
            db.query(LinkedWallet)
            .filter(LinkedWallet.id == link_id, LinkedWallet.status == "unlinking", stale_cond)
            .update({"unlinked_at": now}, synchronize_session=False)
        )
        if claimed != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail=tr("Ví phụ này đang được xử lý gỡ liên kết.", "This secondary wallet is currently being unlinked."))
        db.commit()
    else:
        claimed = (
            db.query(LinkedWallet)
            .filter(LinkedWallet.id == link_id, LinkedWallet.status == "approved")
            .update({"status": "unlinking", "unlinked_at": now}, synchronize_session=False)
        )
        if claimed != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail=tr("Ví phụ này đang được xử lý gỡ liên kết.", "This secondary wallet is currently being unlinked."))
        db.commit()

    try:
        tx_hash = onchainid.unlink_wallet(db, wallet=row.address, actor_id=reviewer.id)
    except Exception:
        db.rollback()
        db.query(LinkedWallet).filter(
            LinkedWallet.id == link_id, LinkedWallet.status == "unlinking"
        ).update({"status": "approved", "unlinked_at": None}, synchronize_session=False)
        db.commit()
        raise

    now = datetime.utcnow()
    row = db.get(LinkedWallet, link_id)
    row.status = "unlinked"
    row.unlink_tx_hash = tx_hash
    row.unlinked_at = now
    row.reviewer_id = reviewer.id
    row.review_note = reason
    wf.append_audit(
        db,
        "linked_wallet",
        row.id,
        from_state,
        "unlinked",
        reviewer,
        {"now": now, "reason": f"[{row.address} / {row.identity or '-'}] {reason}", "reason_code": reason_code, "tx_hash": tx_hash or ""},
    )
    db.commit()
    db.refresh(row)
    notify(
        db,
        row.user_id,
        "kyc",
        "Ví phụ đã bị gỡ khỏi Hồ sơ định danh số",
        f"Bộ phận Tuân thủ đã gỡ liên kết ví {row.address}: {reason}.",
        tx_hash=tx_hash,
        link="/dashboard/profile",
        title_en="Secondary wallet unlinked from Digital Identity",
        message_en=f"Compliance has unlinked wallet {row.address}: {reason}.",
    )
    return _linked_wallet_dict(row, db.get(User, row.user_id))


@router.get("/{kyc_id}/selfie")
def get_kyc_selfie(
    kyc_id: int,
    _: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    """Decrypt the stored selfie for compliance review (image bytes, not IPFS)."""
    app = db.get(KycApplication, kyc_id)
    if not app:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy hồ sơ KYC.", "KYC application not found."))
    if not app.selfie_enc:
        raise HTTPException(status_code=404, detail=tr("Hồ sơ này chưa có ảnh chân dung.", "This application does not have a selfie image."))
    try:
        data = decrypt_bytes(app.selfie_enc)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=tr("Không thể mở ảnh chân dung đã mã hóa.", "Could not decrypt the stored selfie image.")) from exc
    # Prefer sniffed bytes over any stored/client type (blocks SVG/XSS even if legacy rows exist).
    ctype = _sniff_selfie(data) or (
        app.selfie_content_type if app.selfie_content_type in _SELFIE_TYPES else None
    )
    if ctype is None:
        raise HTTPException(status_code=400, detail=tr("Ảnh chân dung lưu trữ không hợp lệ.", "Stored selfie image is invalid."))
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
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy hồ sơ KYC.", "KYC application not found."))
    if app.id_number_enc:
        try:
            number = decrypt_pii(app.id_number_enc)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status_code=500,
                detail=tr("Không thể giải mã số giấy tờ tùy thân. Vui lòng kiểm tra cấu hình khóa bảo mật.", "Could not decrypt the ID number. Please check server encryption configuration."),
            ) from exc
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
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài khoản.", "Account not found."))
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
            raise HTTPException(
                status_code=503,
                detail=tr(f"Không thể kết nối đến hệ thống: {exc}", f"Could not connect to the network: {exc}"),
            ) from exc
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
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài khoản.", "Account not found."))

    addr = Web3.to_checksum_address(target.address)
    if tier not in (1, 2):
        raise HTTPException(status_code=400, detail=tr("Bậc KYC phải là 1 hoặc 2.", "KYC tier must be 1 or 2."))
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
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy hồ sơ KYC.", "KYC application not found."))
    if app.status != "pending":
        raise HTTPException(status_code=400, detail=tr("Hồ sơ KYC này đã được xử lý.", "This KYC application has already been processed."))
    applicant = db.get(User, app.user_id)
    if not applicant:
        raise HTTPException(status_code=400, detail=tr("Không tìm thấy người nộp hồ sơ.", "Applicant account not found."))

    if tier not in (1, 2):
        raise HTTPException(status_code=400, detail=tr("Bậc KYC phải là 1 hoặc 2.", "KYC tier must be 1 or 2."))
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
    notify(
        db,
        applicant.id,
        "kyc",
        "Hồ sơ KYC đã được duyệt",
        "Ví của bạn đã được xác minh, bạn có thể mua và nhận token.",
        tx_hash=tx_hash,
        link="/dashboard",
        title_en="KYC application approved",
        message_en="Your wallet is now verified. You can buy and receive property tokens.",
    )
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
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy hồ sơ KYC.", "KYC application not found."))
    if app.status != "pending":
        raise HTTPException(status_code=400, detail=tr("Hồ sơ KYC này đã được xử lý.", "This KYC application has already been processed."))
    body = body or RejectBody()
    applicant = db.get(User, app.user_id)
    if applicant is not None:
        _profile_to(db, applicant, "rejected", reviewer, reason=body.reason, reason_code=body.reason_code)
    app.status = "rejected"
    app.note = (app.note + "\n" if app.note else "") + f"[{body.reason_code}] {body.reason}"
    app.reviewed_at = datetime.utcnow()
    app.reviewer_id = reviewer.id
    db.commit()
    notify(
        db,
        app.user_id,
        "kyc",
        "Hồ sơ KYC bị từ chối",
        "Bộ phận Tuân thủ đã từ chối hồ sơ. Vui lòng kiểm tra lại thông tin và nộp lại.",
        link="/dashboard/kyc",
        title_en="KYC application rejected",
        message_en="Compliance rejected your KYC application. Please review your details and resubmit.",
    )
    return {"id": app.id, "status": app.status}


@router.post("/unwhitelist/{user_id}")
def unwhitelist_lab_wallet(
    user_id: int,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài khoản.", "Account not found."))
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
    _profile_to(db, target, "revoked", reviewer, reason="Bộ phận Tuân thủ gỡ trạng thái xác minh ví",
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
    notify(
        db,
        target.id,
        "kyc",
        "Trạng thái xác minh ví đã bị gỡ",
        "Bộ phận Tuân thủ đã gỡ trạng thái xác minh ví của bạn; bạn tạm thời không thể giao dịch.",
        tx_hash=tx_hash,
        title_en="Wallet verification removed",
        message_en="Compliance has removed your wallet's verified status; trading is temporarily unavailable.",
    )
    return {"user_id": target.id, "address": addr, "verified": False, "tx_hash": tx_hash}


def _asset_or_404(asset_id: int, db: Session) -> RealEstate:
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Asset or token not found."))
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
    reason_code: str | None = None
    reason_text: str = ""
    reason: str | None = None
    basis_doc_sha256: str = ""
    basis_doc_uri: str = ""
    # Opt-in: also revoke the investor's KYC (ONCHAINID claims + legacy whitelist). Freeze only.
    revoke_kyc: bool = False


@router.post("/freeze")
def set_frozen(
    body: FreezeBody,
    reviewer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    from app.api.auditor import parse_enforcement_reason, record_enforcement

    reason = parse_enforcement_reason(
        reason_code=body.reason_code,
        reason_text=body.reason_text,
        reason=body.reason,
        basis_doc_sha256=body.basis_doc_sha256,
        basis_doc_uri=body.basis_doc_uri,
        legacy_ok=False,
    )
    row = _asset_or_404(body.asset_id, db)
    target = db.get(User, body.user_id)
    if not target:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài khoản.", "Account not found."))
    addr = Web3.to_checksum_address(target.address)
    token = asset_token(row.token_address)
    kind = "freeze" if body.frozen else "unfreeze"
    tx_hash = send_role_tx(
        role="compliance",
        user_id=reviewer.id,
        action=kind,
        contract_name="AssetToken",
        fn=token.functions.setFrozen(addr, body.frozen),
        db=db,
        note=json.dumps(
            {
                "asset_id": row.id,
                "user_id": target.id,
                "frozen": body.frozen,
                "reason_code": reason["reason_code"],
                "reason": reason["reason_text"],
                "basis_doc_sha256": reason["basis_doc_sha256"],
            },
            ensure_ascii=False,
        ),
    )
    record_enforcement(
        db,
        kind=kind,
        asset_id=row.id,
        target_user_id=target.id,
        actor=reviewer,
        reason=reason,
        tx_hash=tx_hash,
    )
    if body.frozen:
        notify(
            db,
            target.id,
            "freeze",
            f"Tài khoản bị tạm khóa với {row.symbol}",
            f"Bộ phận Tuân thủ đã tạm khóa tài khoản của bạn với tài sản «{row.title}». Lý do: {reason['reason_text']}",
            tx_hash=tx_hash,
            title_en=f"Account frozen for {row.symbol}",
            message_en=f"Compliance has temporarily frozen your account for «{row.title}». Reason: {reason['reason_text']}",
        )
    else:
        notify(
            db,
            target.id,
            "freeze",
            f"Tài khoản đã được mở khóa với {row.symbol}",
            f"Tài khoản của bạn đã có thể giao dịch trở lại với tài sản «{row.title}». Lý do: {reason['reason_text']}",
            tx_hash=tx_hash,
            title_en=f"Account unfrozen for {row.symbol}",
            message_en=f"Your account can trade «{row.title}» again. Reason: {reason['reason_text']}",
        )
    result = {
        "asset_id": row.id,
        "user_id": target.id,
        "address": addr,
        "frozen": body.frozen,
        "tx_hash": tx_hash,
        "reason_code": reason["reason_code"],
        "reason_text": reason["reason_text"],
        "basis_doc_sha256": reason["basis_doc_sha256"],
    }
    if body.frozen and body.revoke_kyc:
        from app.services.enforcement import revoke_kyc_on_enforcement

        result["kyc_revocation"] = revoke_kyc_on_enforcement(
            db, target=target, wallet=addr, actor=reviewer, asset_id=row.id, reason=reason
        )
    return result
