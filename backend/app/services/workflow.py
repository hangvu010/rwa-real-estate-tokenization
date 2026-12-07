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
from app.models.db import AssetDossier, InvestorProfile, Offering, StateTransition

SYSTEM = "system"
GENESIS_HASH = "0" * 64
DEFAULT_PRICE_RAW = "50000000"  # 50 mUSDC per token (decision 08/12/2026), issuer may override
MAX_FEE_BPS = 1000
KYC_VALID_DAYS = 365
KYC_MAX_REJECTIONS = 3
KYC_LOCK_DAYS = 30
VIETNAM = 704

# Compliance legal checklist (thẩm định pháp lý); every item must pass before listing review.
LEGAL_CHECKLIST = (
    "original_certificate",  # GCN bản gốc khớp bản scan
    "owner_matches",  # chủ sở hữu trên GCN khớp hồ sơ / SPV
    "land_use_plan",  # không vướng quy hoạch
    "no_dispute",  # không tranh chấp
    "no_mortgage",  # không thế chấp hoặc đã giải chấp
    "tax_obligations",  # đã hoàn thành nghĩa vụ tài chính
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


def _ready_for_listing(db: Session, d: AssetDossier, p: dict) -> list[str]:
    checklist = d.legal_checklist or {}
    missing = [f"legal_checklist.{k}" for k in LEGAL_CHECKLIST if not (checklist.get(k) or {}).get("passed")]
    if not d.valuation_raw or d.valuation_valid_until is None or d.valuation_valid_until <= p["now"]:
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
        ("operating", "liquidating"): Rule(("admin",), reason=True),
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


def machine_for(entity: Any) -> Machine:
    if isinstance(entity, AssetDossier):
        return ASSET
    if isinstance(entity, Offering):
        return OFFERING
    if isinstance(entity, InvestorProfile):
        return KYC
    raise TypeError(f"no state machine for {type(entity).__name__}")


def _owner_id(entity: Any) -> int | None:
    if isinstance(entity, AssetDossier):
        return entity.issuer_id
    if isinstance(entity, Offering):
        return entity.dossier.issuer_id
    if isinstance(entity, InvestorProfile):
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
        raise TransitionError("invalid_transition", f"Không thể chuyển từ '{cur}' sang '{to}'")
    if _role(actor) not in rule.roles:
        raise TransitionError("forbidden_role", "Vai trò của bạn không được thực hiện bước này")
    if not _owner_ok(rule, entity, actor):
        raise TransitionError("not_owner", "Bạn không sở hữu hồ sơ này")
    if rule.reason and not (p.get("reason") or "").strip():
        raise TransitionError("reason_required", "Bước này cần ghi lý do")
    if rule.reason_code and not (p.get("reason_code") or "").strip():
        raise TransitionError("reason_code_required", "Bước này cần mã lý do")
    if rule.guard is not None:
        missing = rule.guard(db, entity, p)
        if missing:
            raise TransitionError("guard_failed", "Chưa đủ điều kiện chuyển trạng thái", missing)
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
        raise TransitionError("not_owner", "Chỉ chủ hồ sơ được tạo đợt chào bán")
    if d.state != "approved":
        raise TransitionError("dossier_not_approved", "Hồ sơ chưa được duyệt niêm yết")
    if any(o.state in LIVE_OFFERING_STATES for o in d.offerings):
        raise TransitionError("offering_exists", "Tài sản đã có đợt chào bán đang hoạt động")
    unknown = set(terms) - set(_TERM_FIELDS)
    if unknown:
        raise TransitionError("invalid_terms", "Điều khoản không hợp lệ", sorted(unknown))
    t = {"price_raw": price_raw or DEFAULT_PRICE_RAW, **terms}
    bad = validate_terms(d, t)
    if bad:
        raise TransitionError("invalid_terms", "Điều khoản chào bán không hợp lệ", bad)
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
        raise TransitionError("forbidden_role", "Chỉ Compliance được đổi bậc nhà đầu tư")
    if prof.kyc_status != "approved":
        raise TransitionError("guard_failed", "Nhà đầu tư chưa được duyệt KYC", ["kyc.approved"])
    if new_tier not in (1, 2) or new_tier == prof.tier:
        raise TransitionError("invalid_transition", "Bậc mới không hợp lệ")
    if not (reason or "").strip():
        raise TransitionError("reason_required", "Đổi bậc cần ghi lý do")
    p = {"now": now or datetime.utcnow(), "reason": reason, "attachment_sha256": attachment_sha256}
    try:
        row = append_audit(db, "kyc_tier", prof.id, str(prof.tier), str(new_tier), actor, p)
        prof.tier = new_tier
        db.commit()
    except Exception:
        db.rollback()
        raise
    return row
