"""P0 domain state machines (asset dossier, offering, investor KYC) with a hash-chained audit log.

Only the edges listed in the rule tables below are allowed; every other move is refused. Each
accepted move writes one StateTransition row (who, when, from, to, reason, attachment, tx hash),
chained by SHA-256 so editing or deleting history is detectable (verify_chain). Moves made by the
chain itself (offering opened, soft cap reached or not) use actor=None and are logged as "system":
no user role, including admin, can fake them through the API.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import AssetDossier, InvestorProfile, Offering, StateTransition, Ticket

SYSTEM = "system"
GENESIS_HASH = "0" * 64
DEFAULT_PRICE_RAW = "50000000"  # 50 mUSDC per token (decision 08/12/2026), issuer may override
MAX_FEE_BPS = 1000
KYC_VALID_DAYS = 365
KYC_MAX_REJECTIONS = 3
KYC_LOCK_DAYS = 30
VIETNAM = 704
MIN_DOSSIER_PHOTOS = 6
MIN_APPRAISALS = 2

# Compliance legal checklist (thẩm định pháp lý); every item must pass before listing review.
LEGAL_CHECKLIST = (
    "original_certificate",  # GCN bản gốc khớp bản scan
    "owner_matches",  # chủ sở hữu trên GCN khớp hồ sơ / SPV
    "land_use_plan",  # không vướng quy hoạch
    "no_dispute",  # không tranh chấp
    "no_mortgage",  # không thế chấp hoặc đã giải chấp
    "tax_obligations",  # đã hoàn thành nghĩa vụ tài chính
)

# Issuer-side owner papers (wizard step 3), collected before submit.
OWNER_LEGAL_KEYS = (
    "id_card",
    "co_owner_consent",
    "no_dispute",
    "no_seizure",
    "mortgage_cleared",
    "planning_ok",
    "building_permit",
    "lease_contract",  # optional ("nếu có"); kept for storage / UI, not required to submit
)

# Keys that must be true for wizard completeness (lease_contract is optional).
OWNER_LEGAL_REQUIRED = tuple(k for k in OWNER_LEGAL_KEYS if k != "lease_contract")

WIZARD_STEPS = (
    ("info", ("Thông tin cơ bản", "Basic information")),
    ("certificate", ("Giấy chứng nhận", "Property certificate")),
    ("legal", ("Pháp lý và giấy tờ chủ sở hữu", "Legal & owner documents")),
    ("photos", ("Ảnh và kiểm định", "Photos & inspection")),
    ("valuation", ("Định giá độc lập", "Independent valuation")),
    ("spv", ("Pháp nhân sở hữu tài sản (SPV)", "Asset Entity (SPV)")),
    ("terms", ("Điều khoản chào bán", "Offering terms")),
)

LIVE_OFFERING_STATES = ("scheduled", "open", "paused", "succeeded", "settled")


class TransitionError(Exception):
    """code: invalid_transition | forbidden_role | not_owner | guard_failed | reason_required |
    reason_code_required | invalid_terms | offering_exists | dossier_not_approved."""

    def __init__(self, code: str, message: str, missing: list[str] | tuple[str, ...] = ()):
        super().__init__(message)
        self.code = code
        self.message = message
        self.missing = list(missing)

    def as_detail(self) -> dict:
        return {"code": self.code, "message": self.message, "missing": self.missing}


@dataclass(frozen=True)
class Rule:
    roles: tuple[str, ...]
    reason: bool = False
    reason_code: bool = False
    owner: bool = False  # issuer/investor actors must own the entity
    guard: Callable[[Session, Any, dict], list[str]] | None = None
    on_enter: Callable[[Session, Any, dict], None] | None = None


@dataclass(frozen=True)
class Machine:
    entity_type: str
    state_attr: str
    rules: dict[tuple[str, str], Rule] = field(default_factory=dict)


# ---------------------------------------------------------------- guards and side effects


def _dossier_complete(db: Session, d: AssetDossier, p: dict) -> list[str]:
    missing = [f for f in ("title", "subtype", "address", "certificate_no", "certificate_sha256") if not getattr(d, f)]
    if not d.area_m2 or d.area_m2 <= 0:
        missing.append("area_m2")
    if not d.max_supply_tokens or d.max_supply_tokens <= 0:
        missing.append("max_supply_tokens")
    if d.spv is None:
        missing.append("spv")
    return missing


def _doc_kinds(d: AssetDossier) -> list[str]:
    docs = getattr(d, "documents", None) or []
    return [doc.kind for doc in docs]


def wizard_missing(d: AssetDossier) -> list[str]:
    """Fields / artefacts still needed for the 7-step issuer wizard (spec P1-03)."""
    missing: list[str] = []
    if not d.title or not d.subtype or not d.address:
        missing.append("info.core")
    if not d.area_m2 or d.area_m2 <= 0:
        missing.append("area_m2")
    if not (d.province and d.commune and d.condition):
        missing.append("info.location")
    if d.year_built is None or d.floors is None:
        missing.append("info.building")
    if not d.certificate_no or not d.certificate_sha256:
        missing.append("certificate.scan")
    if not d.owner_name or not d.certificate_issue_no:
        missing.append("certificate.details")
    if not all((d.parcel_no, d.map_sheet, d.land_purpose, d.land_term, d.ownership_form)):
        missing.append("certificate.parcel")
    legal = d.owner_legal or {}
    for key in OWNER_LEGAL_REQUIRED:
        if not legal.get(key):
            missing.append(f"owner_legal.{key}")
    kinds = _doc_kinds(d)
    if sum(1 for k in kinds if k == "photo") < MIN_DOSSIER_PHOTOS:
        missing.append("photos.min_6")
    if "inspection" not in kinds:
        missing.append("inspection")
    appraisals = list(d.appraisals_json or [])
    good = [
        a for a in appraisals
        if a.get("appraiser") and a.get("value_raw") and a.get("report_sha256") and a.get("signature")
    ]
    if len(good) < MIN_APPRAISALS:
        missing.append("appraisals.min_2")
    if d.spv is None:
        missing.append("spv")
    else:
        if not d.spv.name or not d.spv.enterprise_code:
            missing.append("spv.identity")
        if not (d.spv.representative_name and d.spv.charter_capital_raw):
            missing.append("spv.details")
        if not (d.spv.transfer_contract_sha256 and d.spv.spv_certificate_sha256):
            missing.append("spv.docs")
    if not d.max_supply_tokens or d.max_supply_tokens <= 0:
        missing.append("max_supply_tokens")
    terms = d.terms_draft or {}
    if not terms.get("price_raw") or not terms.get("soft_cap_tokens") or not terms.get("hard_cap_tokens"):
        missing.append("terms_draft")
    return missing


def wizard_step_status(d: AssetDossier) -> list[dict]:
    missing = set(wizard_missing(d))
    checks = {
        "info": not any(m.startswith("info.") or m == "area_m2" for m in missing),
        "certificate": not any(m.startswith("certificate.") for m in missing),
        "legal": not any(m.startswith("owner_legal.") for m in missing),
        "photos": "photos.min_6" not in missing and "inspection" not in missing,
        "valuation": "appraisals.min_2" not in missing,
        "spv": not any(m == "spv" or m.startswith("spv.") or m == "max_supply_tokens" for m in missing),
        "terms": "terms_draft" not in missing,
    }
    return [{"key": k, "label": tr(*label), "ok": checks[k]} for k, label in WIZARD_STEPS]


def wizard_completeness(d: AssetDossier) -> dict:
    missing = wizard_missing(d)
    terms = d.terms_draft or {}
    return {
        "complete": not missing,
        "ready_to_submit": not missing,
        "missing": missing,
        "steps": wizard_step_status(d),
        "price_raw": str(terms.get("price_raw") or DEFAULT_PRICE_RAW),
        "foreign_only": bool(terms.get("foreign_only", False)),
    }


def _ready_for_listing(db: Session, d: AssetDossier, p: dict) -> list[str]:
    checklist = d.legal_checklist or {}
    missing = [f"legal_checklist.{k}" for k in LEGAL_CHECKLIST if not (checklist.get(k) or {}).get("passed")]
    if (
        not d.valuation_raw
        or not str(d.valuation_raw).isdigit()
        or int(d.valuation_raw) <= 0
        or d.valuation_valid_until is None
        or d.valuation_valid_until <= p["now"]
    ):
        missing.append("valuation")
    if d.spv is None or d.spv.status != "registered":
        missing.append("spv.registered")
    return missing


def _has_scheduled_offering(db: Session, d: AssetDossier, p: dict) -> list[str]:
    return [] if any(o.state == "scheduled" for o in d.offerings) else ["offering.scheduled"]


def _can_schedule(db: Session, o: Offering, p: dict) -> list[str]:
    missing = []
    days = p.get("notice_days")
    if days is None:
        days = get_settings().offering_notice_days
    if o.opens_at < p["now"] + timedelta(days=days):
        missing.append("notice_period")
    if o.dossier.state != "approved":
        missing.append("dossier.approved")
    if any(x.id != o.id and x.state in LIVE_OFFERING_STATES for x in o.dossier.offerings):
        missing.append("offering.unique")
    if not o.dossier.token_address:
        missing.append("dossier.tokenized")
    return missing


def _announce(db: Session, o: Offering, p: dict) -> None:
    o.announced_at = p["now"]


def _dossier_follows(to: str, only_from: str = "offering"):
    def _hook(db: Session, o: Offering, p: dict) -> None:
        d = o.dossier
        if d.state == only_from:
            _apply(db, d, to, None, {**p, "reason": f"offering #{o.id} {o.state}"})

    return _hook


def _not_locked(db: Session, prof: InvestorProfile, p: dict) -> list[str]:
    return ["locked"] if prof.locked_until is not None and prof.locked_until > p["now"] else []


def _tier_given(db: Session, prof: InvestorProfile, p: dict) -> list[str]:
    return [] if p.get("tier") in (1, 2) else ["tier"]


def _kyc_approved(db: Session, prof: InvestorProfile, p: dict) -> None:
    prof.tier = int(p["tier"])
    country = p.get("residency_country")
    prof.residency_country = int(country) if country is not None else VIETNAM
    prof.kyc_expires_at = p["now"] + timedelta(days=KYC_VALID_DAYS)


def _kyc_rejected(db: Session, prof: InvestorProfile, p: dict) -> None:
    prof.rejection_count = (prof.rejection_count or 0) + 1
    if prof.rejection_count % KYC_MAX_REJECTIONS == 0:
        prof.locked_until = p["now"] + timedelta(days=KYC_LOCK_DAYS)


def _kyc_lapsed(db: Session, prof: InvestorProfile, p: dict) -> None:
    prof.tier = 0


# ---------------------------------------------------------------- machines

_PRE_APPROVAL = ("draft", "submitted", "legal_review", "needs_info", "listing_review")

ASSET = Machine(
    "asset",
    "state",
    {
        ("draft", "submitted"): Rule(("issuer",), owner=True, guard=_dossier_complete),
        ("needs_info", "submitted"): Rule(("issuer",), owner=True, guard=_dossier_complete),
        ("submitted", "legal_review"): Rule(("compliance",)),
        ("legal_review", "needs_info"): Rule(("compliance",), reason=True),
        ("legal_review", "listing_review"): Rule(("compliance",), guard=_ready_for_listing),
        ("listing_review", "approved"): Rule(("admin",)),
        ("listing_review", "legal_review"): Rule(("admin",), reason=True),
        ("approved", "offering"): Rule(("issuer",), owner=True, guard=_has_scheduled_offering),
        ("offering", "operating"): Rule((SYSTEM,)),
        ("offering", "offering_failed"): Rule((SYSTEM,)),
        ("offering", "approved"): Rule((SYSTEM,)),  # offering cancelled before it closed
        # SYSTEM: PropertyRecord StatusChanged → ForSale (observed on chain during corporate-actions sync).
        ("operating", "liquidating"): Rule(("admin", SYSTEM), reason=True),
        ("liquidating", "closed"): Rule(("admin",), reason=True),
        **{(s, "rejected"): Rule(("compliance",), reason=True, reason_code=True) for s in _PRE_APPROVAL},
    },
)

OFFERING = Machine(
    "offering",
    "state",
    {
        ("draft", "scheduled"): Rule(("issuer",), owner=True, guard=_can_schedule, on_enter=_announce),
        ("scheduled", "open"): Rule((SYSTEM,)),
        ("open", "paused"): Rule(("compliance",), reason=True),
        ("paused", "open"): Rule(("compliance",)),
        ("open", "succeeded"): Rule((SYSTEM,), on_enter=_dossier_follows("operating")),
        ("open", "failed"): Rule((SYSTEM,), on_enter=_dossier_follows("offering_failed")),
        ("succeeded", "settled"): Rule((SYSTEM,)),
        **{
            # SYSTEM: OfferingCancelled seen on chain (cancelled from a wallet / another client).
            (s, "cancelled"): Rule(("issuer", "compliance", SYSTEM), reason=True, owner=True,
                                   on_enter=_dossier_follows("approved"))
            for s in ("draft", "scheduled", "open", "paused")
        },
    },
)

KYC = Machine(
    "kyc",
    "kyc_status",
    {
        **{(s, "pending"): Rule(("investor",), owner=True, guard=_not_locked)
           for s in ("none", "rejected", "expired", "revoked")},
        ("approved", "pending"): Rule(("investor",), owner=True),  # re-KYC / update before expiry
        ("pending", "approved"): Rule(("compliance",), guard=_tier_given, on_enter=_kyc_approved),
        # Direct onboarding by compliance (lab whitelist, re-admission after a revocation): reason required.
        **{(s, "approved"): Rule(("compliance",), reason=True, guard=_tier_given, on_enter=_kyc_approved)
           for s in ("none", "rejected", "expired", "revoked")},
        ("pending", "rejected"): Rule(("compliance",), reason=True, reason_code=True, on_enter=_kyc_rejected),
        ("approved", "expired"): Rule((SYSTEM,), on_enter=_kyc_lapsed),
        ("approved", "revoked"): Rule(("compliance",), reason=True, reason_code=True, on_enter=_kyc_lapsed),
    },
)

TICKET_REOPEN_DAYS = 7


def _ticket_reopen_within_window(db: Session, ticket: Any, p: dict) -> list[str]:
    """Investor may reopen only within TICKET_REOPEN_DAYS of the resolve transition."""
    now = p.get("now") or datetime.utcnow()
    resolved_at = None
    for row in reversed(timeline(db, "ticket", ticket.id)):
        if row.to_state == "resolved":
            resolved_at = row.created_at
            break
    if resolved_at is None:
        resolved_at = getattr(ticket, "updated_at", None) or getattr(ticket, "created_at", None)
    if resolved_at is None:
        return ["resolved_at"]
    if now > resolved_at + timedelta(days=TICKET_REOPEN_DAYS):
        return ["reopen_window"]
    return []


TICKET = Machine(
    "ticket",
    "state",
    {
        # admin mirrors compliance for ticket handling; owner=True only binds issuer/investor actors.
        ("new", "in_progress"): Rule(("compliance", "admin")),
        ("in_progress", "waiting_other"): Rule(("compliance", "admin")),
        ("waiting_other", "in_progress"): Rule(("compliance", "admin", "investor"), owner=True),
        ("in_progress", "resolved"): Rule(("compliance", "admin"), reason=True),
        ("in_progress", "escalated"): Rule(("compliance", "admin"), reason=True),
        ("resolved", "in_progress"): Rule(("investor",), owner=True, guard=_ticket_reopen_within_window),
    },
)


def machine_for(entity: Any) -> Machine:
    if isinstance(entity, AssetDossier):
        return ASSET
    if isinstance(entity, Offering):
        return OFFERING
    if isinstance(entity, InvestorProfile):
        return KYC
    if isinstance(entity, Ticket):
        return TICKET
    raise TypeError(f"no state machine for {type(entity).__name__}")


def _owner_id(entity: Any) -> int | None:
    if isinstance(entity, AssetDossier):
        return entity.issuer_id
    if isinstance(entity, Offering):
        return entity.dossier.issuer_id
    if isinstance(entity, InvestorProfile):
        return entity.user_id
    if isinstance(entity, Ticket):
        return entity.user_id
    return None


def _role(actor: Any) -> str:
    return SYSTEM if actor is None else actor.role_label


def _owner_ok(rule: Rule, entity: Any, actor: Any) -> bool:
    if not rule.owner or actor is None or actor.role_label not in ("issuer", "investor"):
        return True
    return _owner_id(entity) == actor.id


def allowed(entity: Any, actor: Any) -> list[str]:
    """Next states this actor may request (role and ownership only; guards are checked on move)."""
    m = machine_for(entity)
    cur = getattr(entity, m.state_attr)
    role = _role(actor)
    return [to for (frm, to), r in m.rules.items() if frm == cur and role in r.roles and _owner_ok(r, entity, actor)]


# ---------------------------------------------------------------- audit chain


def _entry_hash(prev_hash: str, row: StateTransition) -> str:
    payload = [
        prev_hash,
        row.entity_type,
        row.entity_id,
        row.from_state,
        row.to_state,
        row.actor_id,
        row.actor_role,
        row.reason or "",
        row.reason_code or "",
        row.attachment_sha256 or "",
        row.tx_hash or "",
        row.created_at.replace(microsecond=0).isoformat(),
    ]
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()


def append_audit(db: Session, entity_type: str, entity_id: int, from_state: str, to_state: str, actor: Any,
                 p: dict) -> StateTransition:
    last = db.query(StateTransition).order_by(StateTransition.id.desc()).first()
    prev = last.entry_hash if last else GENESIS_HASH
    row = StateTransition(
        entity_type=entity_type,
        entity_id=entity_id,
        from_state=from_state,
        to_state=to_state,
        actor_id=None if actor is None else actor.id,
        actor_role=_role(actor),
        reason=p.get("reason") or "",
        reason_code=p.get("reason_code") or "",
        attachment_sha256=p.get("attachment_sha256") or "",
        tx_hash=p.get("tx_hash") or "",
        created_at=p["now"].replace(microsecond=0),
        prev_hash=prev,
    )
    row.entry_hash = _entry_hash(prev, row)
    db.add(row)
    db.flush()
    return row


def verify_chain(db: Session) -> tuple[bool, int | None]:
    """(True, None) when intact, else (False, id of the first row whose link or hash is wrong)."""
    prev = GENESIS_HASH
    for row in db.query(StateTransition).order_by(StateTransition.id).yield_per(500):
        if row.prev_hash != prev or _entry_hash(prev, row) != row.entry_hash:
            return False, row.id
        prev = row.entry_hash
    return True, None


def timeline(db: Session, entity_type: str, entity_id: int) -> list[StateTransition]:
    return (
        db.query(StateTransition)
        .filter(StateTransition.entity_type == entity_type, StateTransition.entity_id == entity_id)
        .order_by(StateTransition.id)
        .all()
    )


# ---------------------------------------------------------------- transitions


def _validate(db: Session, entity: Any, to: str, actor: Any, p: dict):
    m = machine_for(entity)
    cur = getattr(entity, m.state_attr)
    rule = m.rules.get((cur, to))
    if rule is None:
        raise TransitionError(
            "invalid_transition",
            tr(f"Không thể chuyển từ trạng thái '{cur}' sang '{to}'.", f"Cannot transition from '{cur}' to '{to}'."),
        )
    if _role(actor) not in rule.roles:
        raise TransitionError(
            "forbidden_role",
            tr("Tài khoản của bạn không có quyền thực hiện bước này.", "Your account does not have permission for this step."),
        )
    if not _owner_ok(rule, entity, actor):
        raise TransitionError(
            "not_owner",
            tr("Bạn không phải chủ sở hữu của hồ sơ này.", "You do not own this record."),
        )
    if rule.reason and not (p.get("reason") or "").strip():
        raise TransitionError(
            "reason_required",
            tr("Vui lòng nhập lý do cho thao tác này.", "A reason is required for this action."),
        )
    if rule.reason_code and not (p.get("reason_code") or "").strip():
        raise TransitionError(
            "reason_code_required",
            tr("Vui lòng chọn mã lý do cho thao tác này.", "A reason code is required for this action."),
        )
    if rule.guard is not None:
        missing = rule.guard(db, entity, p)
        if missing:
            raise TransitionError(
                "guard_failed",
                tr("Hồ sơ chưa đáp ứng đủ điều kiện để chuyển trạng thái.", "Prerequisites are not met for this state change."),
                missing,
            )
    return m, cur, rule


def _apply(db: Session, entity: Any, to: str, actor: Any, p: dict) -> StateTransition:
    m, cur, rule = _validate(db, entity, to, actor, p)
    setattr(entity, m.state_attr, to)
    row = append_audit(db, m.entity_type, entity.id, cur, to, actor, p)
    if rule.on_enter is not None:
        rule.on_enter(db, entity, p)
    return row


def transition(db: Session, entity: Any, to: str, actor: Any, *, now: datetime | None = None, reason: str = "",
               reason_code: str = "", attachment_sha256: str = "", tx_hash: str = "", **params) -> StateTransition:
    """Move `entity` to `to` as `actor` (None = system / chain outcome). Raises TransitionError and
    changes nothing when the edge, role, ownership, reason or guard is not satisfied."""
    p = dict(params, now=now or datetime.utcnow(), reason=reason, reason_code=reason_code,
             attachment_sha256=attachment_sha256, tx_hash=tx_hash)
    try:
        row = _apply(db, entity, to, actor, p)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return row


def check(db: Session, entity: Any, to: str, actor: Any, *, now: datetime | None = None, reason: str = "",
          reason_code: str = "", **params) -> None:
    """Dry run of `transition` (edge, role, owner, reason, guard) so callers can validate before an
    irreversible chain transaction. Changes nothing."""
    p = dict(params, now=now or datetime.utcnow(), reason=reason, reason_code=reason_code)
    _validate(db, entity, to, actor, p)


# ---------------------------------------------------------------- offerings and KYC helpers

_TERM_FIELDS = ("soft_cap_tokens", "hard_cap_tokens", "min_purchase_tokens", "tier1_max_tokens", "tier2_max_tokens",
                "opens_at", "closes_at", "fee_bps", "retained_tokens", "retained_lockup_days")


def validate_terms(d: AssetDossier, t: dict) -> list[str]:
    bad = []
    try:
        if int(t.get("price_raw") or DEFAULT_PRICE_RAW) <= 0:
            bad.append("price_raw")
    except ValueError:
        bad.append("price_raw")
    soft, hard = t["soft_cap_tokens"], t["hard_cap_tokens"]
    if soft <= 0 or hard < soft:
        bad.append("soft_cap_tokens")
    if hard + t.get("retained_tokens", 0) > d.max_supply_tokens:
        bad.append("hard_cap_tokens")
    if not 1 <= t.get("min_purchase_tokens", 1) <= hard:
        bad.append("min_purchase_tokens")
    if t.get("tier1_max_tokens", 0) < 0 or t.get("tier2_max_tokens", 0) < 0:
        bad.append("tier_max_tokens")
    if t["closes_at"] <= t["opens_at"]:
        bad.append("closes_at")
    if not 0 <= t.get("fee_bps", 0) <= MAX_FEE_BPS:
        bad.append("fee_bps")
    if t.get("retained_tokens", 0) < 0 or t.get("retained_lockup_days", 0) < 0:
        bad.append("retained_tokens")
    return bad


def create_offering(db: Session, d: AssetDossier, actor: Any, *, now: datetime | None = None,
                    price_raw: str | None = None, foreign_only: bool = False, **terms) -> Offering:
    if actor is None or actor.role_label != "issuer" or actor.id != d.issuer_id:
        raise TransitionError(
            "not_owner",
            tr("Chỉ đơn vị phát hành sở hữu hồ sơ mới được tạo đợt chào bán.", "Only the dossier owner can create an offering."),
        )
    if d.state != "approved":
        raise TransitionError(
            "dossier_not_approved",
            tr("Hồ sơ tài sản chưa được phê duyệt niêm yết.", "The property dossier has not been approved for listing yet."),
        )
    if any(o.state in LIVE_OFFERING_STATES for o in d.offerings):
        raise TransitionError(
            "offering_exists",
            tr("Tài sản này đã có một đợt chào bán đang hoạt động.", "This property already has an active offering."),
        )
    unknown = set(terms) - set(_TERM_FIELDS)
    if unknown:
        raise TransitionError(
            "invalid_terms",
            tr("Điều khoản chào bán chứa thông tin không hợp lệ.", "The offering terms contain unrecognized fields."),
            sorted(unknown),
        )
    t = {"price_raw": price_raw or DEFAULT_PRICE_RAW, **terms}
    bad = validate_terms(d, t)
    if bad:
        raise TransitionError(
            "invalid_terms",
            tr("Điều khoản chào bán không hợp lệ. Vui lòng kiểm tra lại.", "Invalid offering terms. Please review and try again."),
            bad,
        )
    o = Offering(dossier_id=d.id, state="draft", price_raw=str(int(t["price_raw"])), foreign_only=bool(foreign_only),
                 **terms)
    db.add(o)
    db.commit()
    db.refresh(d)
    return o


def investor_profile(db: Session, user_id: int) -> InvestorProfile:
    prof = db.query(InvestorProfile).filter(InvestorProfile.user_id == user_id).first()
    if prof is None:
        prof = InvestorProfile(user_id=user_id, kyc_status="none", tier=0, rejection_count=0)
        db.add(prof)
        db.commit()
    return prof


def change_tier(db: Session, prof: InvestorProfile, new_tier: int, actor: Any, *, reason: str,
                now: datetime | None = None, attachment_sha256: str = "") -> StateTransition:
    """Compliance moves an approved investor between tier 1 (phổ thông) and 2 (chuyên nghiệp)."""
    if actor is None or actor.role_label != "compliance":
        raise TransitionError(
            "forbidden_role",
            tr("Chỉ bộ phận tuân thủ mới được thay đổi hạng nhà đầu tư.", "Only compliance staff can update an investor's tier."),
        )
    if prof.kyc_status != "approved":
        raise TransitionError(
            "guard_failed",
            tr("Nhà đầu tư chưa được phê duyệt KYC.", "The investor has not completed KYC approval."),
            ["kyc.approved"],
        )
    if new_tier not in (1, 2) or new_tier == prof.tier:
        raise TransitionError(
            "invalid_transition",
            tr("Hạng nhà đầu tư mới không hợp lệ.", "Invalid target investor tier."),
        )
    if not (reason or "").strip():
        raise TransitionError(
            "reason_required",
            tr("Vui lòng nhập lý do thay đổi hạng nhà đầu tư.", "A reason is required to change the investor tier."),
        )
    p = {"now": now or datetime.utcnow(), "reason": reason, "attachment_sha256": attachment_sha256}
    try:
        row = append_audit(db, "kyc_tier", prof.id, str(prof.tier), str(new_tier), actor, p)
        prof.tier = new_tier
        db.commit()
    except Exception:
        db.rollback()
        raise
    return row
