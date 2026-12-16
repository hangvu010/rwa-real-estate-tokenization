"""P2-05: Property operations — leases, ledger, reserves, period summary, incidents."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.i18n import tr
from app.models.db import Incident, Lease, LedgerEntry, RealEstate, ReservePolicy, User
from app.services import workflow as wf

LEASE_STATUSES = frozenset({"draft", "active", "ended", "terminated"})
PAYMENT_PERIODS = frozenset({"month", "quarter"})
LEDGER_KINDS = frozenset({"income", "expense"})
LEDGER_CATEGORIES = frozenset(
    {"rent", "management_fee", "maintenance", "land_tax", "insurance", "spv_fee", "other"}
)
INCIDENT_STATUSES = frozenset({"open", "in_progress", "resolved"})

VACANCY_BPS_MIN, VACANCY_BPS_MAX = 300, 500
MAINTENANCE_BPS_MIN, MAINTENANCE_BPS_MAX = 100, 300
DEFAULT_VACANCY_BPS = 300
DEFAULT_MAINTENANCE_BPS = 100

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
ALLOWED_URI_PREFIXES = ("https://", "http://", "ipfs://")

def proposal_link_for_incident(asset_id: int, incident_id: int | None = None) -> str:
    """Deep-link into the P2-07 motion wizard with the major-renovation template."""
    q = f"/dashboard/governance/new?template=major_renovation&asset_id={asset_id}"
    if incident_id is not None:
        q += f"&incident_id={incident_id}"
    return q


class OperationsError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _now() -> datetime:
    return datetime.utcnow()


def _require_asset(db: Session, asset_id: int) -> RealEstate:
    asset = db.get(RealEstate, asset_id)
    if asset is None:
        raise OperationsError(tr("Không tìm thấy tài sản.", "Property not found."), 404)
    return asset


def _parse_raw(value: str, field: str, *, allow_zero: bool = True) -> str:
    raw = (value or "").strip()
    if not raw or not raw.isascii() or not raw.isdigit():
        raise OperationsError(
            tr(f"Giá trị {field} phải là số nguyên không âm.", f"{field} must be a non-negative integer.")
        )
    n = int(raw)
    if not allow_zero and n == 0:
        raise OperationsError(tr(f"Giá trị {field} phải lớn hơn 0.", f"{field} must be greater than 0."))
    return str(n)


def _parse_date(value: str | date, field: str) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise OperationsError(tr(f"Ngày {field} không hợp lệ (định dạng YYYY-MM-DD).", f"Invalid date for {field} (expected YYYY-MM-DD).")) from exc


def _parse_period(period: str) -> str:
    p = (period or "").strip()
    if not PERIOD_RE.match(p):
        raise OperationsError(tr("Kỳ báo cáo phải có dạng YYYY-MM.", "Reporting period must use the YYYY-MM format."))
    return p


def _parse_sha256(value: str | None, field: str, *, required: bool = False) -> str:
    v = (value or "").strip()
    if not v:
        if required:
            raise OperationsError(tr(f"Thiếu mã xác thực tệp ({field}).", f"File verification hash ({field}) is required."))
        return ""
    if not SHA256_RE.match(v):
        raise OperationsError(tr(f"Mã xác thực tệp ({field}) không đúng định dạng.", f"Invalid file verification hash ({field})."))
    return v.lower()


def _parse_uri(value: str | None, field: str) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    lower = v.lower()
    if not any(lower.startswith(p) for p in ALLOWED_URI_PREFIXES):
        raise OperationsError(tr(f"Đường dẫn {field} không hợp lệ.", f"Invalid document link for {field}."))
    return v


def _parse_escalation_json(value: str | None) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    try:
        parsed = json.loads(v)
    except json.JSONDecodeError as exc:
        raise OperationsError(tr("Điều khoản điều chỉnh giá thuê không đúng định dạng JSON.", "Escalation schedule must be valid JSON.")) from exc
    if not isinstance(parsed, (dict, list)):
        raise OperationsError(tr("Điều khoản điều chỉnh giá thuê phải là đối tượng hoặc danh sách JSON.", "Escalation schedule must be a JSON object or array."))
    return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))


def _parse_photo_sha256_json(value: str | None) -> str:
    v = (value or "").strip() or "[]"
    try:
        parsed = json.loads(v)
    except json.JSONDecodeError as exc:
        raise OperationsError(tr("Danh sách mã ảnh đính kèm không hợp lệ.", "Invalid photo verification list.")) from exc
    if not isinstance(parsed, list):
        raise OperationsError(tr("Danh sách mã ảnh đính kèm không hợp lệ.", "Invalid photo verification list."))
    out: list[str] = []
    for item in parsed:
        if not isinstance(item, str) or not SHA256_RE.match(item.strip()):
            raise OperationsError(tr("Mã xác thực ảnh đính kèm không đúng định dạng.", "Invalid photo verification hash format."))
        out.append(item.strip().lower())
    return json.dumps(out, separators=(",", ":"))


def _audit(db: Session, entity_type: str, entity_id: int, from_state: str, to_state: str, actor: User, **extra: Any) -> None:
    p = {"now": _now(), **extra}
    wf.append_audit(db, entity_type, entity_id, from_state, to_state, actor, p)


# ------------------------------------------------------------------ serializers

def lease_dict(row: Lease) -> dict:
    return {
        "id": row.id,
        "asset_id": row.asset_id,
        "tenant_name": row.tenant_name,
        "tenant_tax_code": row.tenant_tax_code,
        "rent_raw": row.rent_raw,
        "deposit_raw": row.deposit_raw,
        "start_date": row.start_date.isoformat() if row.start_date else None,
        "end_date": row.end_date.isoformat() if row.end_date else None,
        "payment_period": row.payment_period,
        "escalation_json": row.escalation_json or "",
        "file_sha256": row.file_sha256 or "",
        "file_uri": row.file_uri or "",
        "status": row.status,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
    }


def ledger_dict(row: LedgerEntry, *, creator_name: str | None = None) -> dict:
    return {
        "id": row.id,
        "asset_id": row.asset_id,
        "lease_id": row.lease_id,
        "period": row.period,
        "kind": row.kind,
        "category": row.category,
        "amount_raw": row.amount_raw,
        "currency_note": row.currency_note or "",
        "doc_sha256": row.doc_sha256 or "",
        "doc_uri": row.doc_uri or "",
        "note": row.note or "",
        "created_by": row.created_by,
        "created_by_name": creator_name,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
        "voided": bool(row.voided),
        "void_reason": row.void_reason or "",
    }


def reserve_dict(row: ReservePolicy | None, asset_id: int) -> dict:
    if row is None:
        return {
            "asset_id": asset_id,
            "vacancy_bps": DEFAULT_VACANCY_BPS,
            "maintenance_bps": DEFAULT_MAINTENANCE_BPS,
            "updated_by": None,
            "is_default": True,
        }
    return {
        "asset_id": row.asset_id,
        "vacancy_bps": row.vacancy_bps,
        "maintenance_bps": row.maintenance_bps,
        "updated_by": row.updated_by,
        "is_default": False,
        "updated_at": row.updated_at.isoformat() + "Z" if row.updated_at else None,
    }


def incident_dict(row: Incident) -> dict:
    return {
        "id": row.id,
        "asset_id": row.asset_id,
        "title": row.title,
        "description": row.description or "",
        "photo_sha256_json": row.photo_sha256_json or "[]",
        "quote_raw": row.quote_raw or "0",
        "status": row.status,
        "proposal_ref": row.proposal_ref,
        "proposal_placeholder": proposal_link_for_incident(row.asset_id, row.id),
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
    }


# ------------------------------------------------------------------ leases

def list_leases(db: Session, asset_id: int) -> list[dict]:
    _require_asset(db, asset_id)
    rows = db.query(Lease).filter(Lease.asset_id == asset_id).order_by(Lease.id.desc()).all()
    return [lease_dict(r) for r in rows]


def create_lease(db: Session, asset_id: int, actor: User, data: dict) -> dict:
    _require_asset(db, asset_id)
    status = (data.get("status") or "draft").strip()
    if status not in LEASE_STATUSES:
        raise OperationsError(tr("Trạng thái hợp đồng thuê không hợp lệ.", "Invalid lease status."))
    payment_period = (data.get("payment_period") or "").strip()
    if payment_period not in PAYMENT_PERIODS:
        raise OperationsError(tr("Kỳ thanh toán phải là theo tháng hoặc theo quý.", "Payment period must be monthly or quarterly."))
    start = _parse_date(data.get("start_date"), "start_date")
    end = _parse_date(data.get("end_date"), "end_date")
    if end < start:
        raise OperationsError(tr("Ngày kết thúc không được trước ngày bắt đầu.", "End date cannot be earlier than start date."))
    tenant_name = (data.get("tenant_name") or "").strip()
    if not tenant_name:
        raise OperationsError(tr("Vui lòng nhập tên bên thuê.", "Tenant name is required."))

    row = Lease(
        asset_id=asset_id,
        tenant_name=tenant_name,
        tenant_tax_code=(data.get("tenant_tax_code") or None) or None,
        rent_raw=_parse_raw(str(data.get("rent_raw", "")), "rent_raw", allow_zero=False),
        deposit_raw=_parse_raw(str(data.get("deposit_raw", "0")), "deposit_raw"),
        start_date=start,
        end_date=end,
        payment_period=payment_period,
        escalation_json=_parse_escalation_json(data.get("escalation_json")),
        file_sha256=_parse_sha256(data.get("file_sha256"), "file_sha256", required=True),
        file_uri=_parse_uri(data.get("file_uri"), "file_uri"),
        status=status,
        created_by=actor.id,
        created_at=_now(),
    )
    db.add(row)
    db.flush()
    _audit(db, "lease", row.id, "", status, actor, reason="create_lease", attachment_sha256=row.file_sha256)
    db.commit()
    db.refresh(row)
    return lease_dict(row)


def update_lease(db: Session, lease_id: int, actor: User, data: dict) -> dict:
    row = db.get(Lease, lease_id)
    if row is None:
        raise OperationsError(tr("Không tìm thấy hợp đồng thuê.", "Lease agreement not found."), 404)
    old = row.status
    if "tenant_name" in data and data["tenant_name"] is not None:
        name = str(data["tenant_name"]).strip()
        if not name:
            raise OperationsError(tr("Tên bên thuê không được để trống.", "Tenant name cannot be empty."))
        row.tenant_name = name
    if "tenant_tax_code" in data:
        row.tenant_tax_code = data["tenant_tax_code"] or None
    if "rent_raw" in data and data["rent_raw"] is not None:
        row.rent_raw = _parse_raw(str(data["rent_raw"]), "rent_raw", allow_zero=False)
    if "deposit_raw" in data and data["deposit_raw"] is not None:
        row.deposit_raw = _parse_raw(str(data["deposit_raw"]), "deposit_raw")
    if "start_date" in data and data["start_date"] is not None:
        row.start_date = _parse_date(data["start_date"], "start_date")
    if "end_date" in data and data["end_date"] is not None:
        row.end_date = _parse_date(data["end_date"], "end_date")
    if row.end_date < row.start_date:
        raise OperationsError(tr("Ngày kết thúc không được trước ngày bắt đầu.", "End date cannot be earlier than start date."))
    if "payment_period" in data and data["payment_period"] is not None:
        pp = str(data["payment_period"]).strip()
        if pp not in PAYMENT_PERIODS:
            raise OperationsError(tr("Kỳ thanh toán phải là theo tháng hoặc theo quý.", "Payment period must be monthly or quarterly."))
        row.payment_period = pp
    if "escalation_json" in data and data["escalation_json"] is not None:
        row.escalation_json = _parse_escalation_json(data["escalation_json"])
    if "file_sha256" in data and data["file_sha256"] is not None:
        row.file_sha256 = _parse_sha256(data["file_sha256"], "file_sha256", required=True)
    if "file_uri" in data and data["file_uri"] is not None:
        row.file_uri = _parse_uri(data["file_uri"], "file_uri")
    if "status" in data and data["status"] is not None:
        st = str(data["status"]).strip()
        if st not in LEASE_STATUSES:
            raise OperationsError(tr("Trạng thái hợp đồng thuê không hợp lệ.", "Invalid lease status."))
        row.status = st
    _audit(db, "lease", row.id, old, row.status, actor, reason="update_lease", attachment_sha256=row.file_sha256)
    db.commit()
    db.refresh(row)
    return lease_dict(row)


# ------------------------------------------------------------------ ledger

def list_ledger(db: Session, asset_id: int, period: str | None = None) -> list[dict]:
    _require_asset(db, asset_id)
    q = db.query(LedgerEntry).filter(LedgerEntry.asset_id == asset_id)
    if period:
        q = q.filter(LedgerEntry.period == _parse_period(period))
    rows = q.order_by(LedgerEntry.id.desc()).all()
    user_ids = {r.created_by for r in rows}
    names = {}
    if user_ids:
        for u in db.query(User).filter(User.id.in_(user_ids)).all():
            names[u.id] = u.display_name or u.username
    return [ledger_dict(r, creator_name=names.get(r.created_by)) for r in rows]


def create_ledger_entry(db: Session, asset_id: int, actor: User, data: dict) -> dict:
    _require_asset(db, asset_id)
    kind = (data.get("kind") or "").strip()
    if kind not in LEDGER_KINDS:
        raise OperationsError(tr("Loại giao dịch sổ cái phải là thu hoặc chi.", "Ledger entry type must be income or expense."))
    category = (data.get("category") or "").strip()
    if category not in LEDGER_CATEGORIES:
        raise OperationsError(tr("Danh mục thu chi không hợp lệ.", "Invalid ledger category."))
    period = _parse_period(str(data.get("period") or ""))
    lease_id = data.get("lease_id")
    if lease_id is not None:
        lease = db.get(Lease, int(lease_id))
        if lease is None or lease.asset_id != asset_id:
            raise OperationsError(tr("Hợp đồng thuê không thuộc tài sản này.", "This lease does not belong to this property."), 400)

    row = LedgerEntry(
        asset_id=asset_id,
        lease_id=int(lease_id) if lease_id is not None else None,
        period=period,
        kind=kind,
        category=category,
        amount_raw=_parse_raw(str(data.get("amount_raw", "")), "amount_raw", allow_zero=False),
        currency_note=str(data.get("currency_note") or ""),
        doc_sha256=_parse_sha256(data.get("doc_sha256"), "doc_sha256", required=True),
        doc_uri=_parse_uri(data.get("doc_uri"), "doc_uri"),
        note=str(data.get("note") or ""),
        created_by=actor.id,
        created_at=_now(),
        voided=False,
        void_reason="",
    )
    db.add(row)
    db.flush()
    _audit(
        db,
        "ledger",
        row.id,
        "",
        kind,
        actor,
        reason=f"create_ledger:{category}",
        attachment_sha256=row.doc_sha256,
    )
    db.commit()
    db.refresh(row)
    return ledger_dict(row, creator_name=actor.display_name or actor.username)


def void_ledger_entry(db: Session, entry_id: int, actor: User, reason: str) -> dict:
    row = db.get(LedgerEntry, entry_id)
    if row is None:
        raise OperationsError(tr("Không tìm thấy khoản mục thu chi.", "Ledger entry not found."), 404)
    if row.voided:
        raise OperationsError(tr("Khoản mục thu chi này đã bị hủy trước đó.", "This ledger entry has already been voided."))
    why = (reason or "").strip()
    if not why:
        raise OperationsError(tr("Vui lòng nhập lý do hủy khoản mục.", "Please provide a reason for voiding this entry."))
    old = "active"
    row.voided = True
    row.void_reason = why
    _audit(db, "ledger", row.id, old, "voided", actor, reason=why, attachment_sha256=row.doc_sha256)
    db.commit()
    db.refresh(row)
    creator = db.get(User, row.created_by)
    return ledger_dict(
        row,
        creator_name=(creator.display_name or creator.username) if creator else None,
    )


# ------------------------------------------------------------------ reserves + summary

def get_reserves(db: Session, asset_id: int) -> dict:
    _require_asset(db, asset_id)
    row = db.get(ReservePolicy, asset_id)
    return reserve_dict(row, asset_id)


def put_reserves(db: Session, asset_id: int, actor: User, vacancy_bps: int, maintenance_bps: int) -> dict:
    _require_asset(db, asset_id)
    if not (VACANCY_BPS_MIN <= vacancy_bps <= VACANCY_BPS_MAX):
        raise OperationsError(
            tr("Tỷ lệ quỹ dự phòng trống phải nằm trong khoảng 3% – 5%.", "Vacancy reserve rate must be between 3% and 5%.")
        )
    if not (MAINTENANCE_BPS_MIN <= maintenance_bps <= MAINTENANCE_BPS_MAX):
        raise OperationsError(
            tr("Tỷ lệ quỹ bảo trì phải nằm trong khoảng 1% – 3%.", "Maintenance reserve rate must be between 1% and 3%.")
        )
    row = db.get(ReservePolicy, asset_id)
    old = f"v{row.vacancy_bps}/m{row.maintenance_bps}" if row else ""
    if row is None:
        row = ReservePolicy(
            asset_id=asset_id,
            vacancy_bps=vacancy_bps,
            maintenance_bps=maintenance_bps,
            updated_by=actor.id,
            updated_at=_now(),
        )
        db.add(row)
    else:
        row.vacancy_bps = vacancy_bps
        row.maintenance_bps = maintenance_bps
        row.updated_by = actor.id
        row.updated_at = _now()
    db.flush()
    _audit(
        db,
        "reserve",
        asset_id,
        old,
        f"v{vacancy_bps}/m{maintenance_bps}",
        actor,
        reason="put_reserves",
    )
    db.commit()
    db.refresh(row)
    return reserve_dict(row, asset_id)


def period_summary(db: Session, asset_id: int, period: str) -> dict:
    _require_asset(db, asset_id)
    period = _parse_period(period)
    policy = db.get(ReservePolicy, asset_id)
    vacancy_bps = policy.vacancy_bps if policy else DEFAULT_VACANCY_BPS
    maintenance_bps = policy.maintenance_bps if policy else DEFAULT_MAINTENANCE_BPS

    rows = (
        db.query(LedgerEntry)
        .filter(
            LedgerEntry.asset_id == asset_id,
            LedgerEntry.period == period,
            LedgerEntry.voided.is_(False),
        )
        .all()
    )
    income = 0
    expense = 0
    by_category: dict[str, dict[str, str]] = {}
    for r in rows:
        amt = int(r.amount_raw)
        if r.kind == "income":
            income += amt
        else:
            expense += amt
        bucket = by_category.setdefault(r.category, {"income_raw": "0", "expense_raw": "0"})
        if r.kind == "income":
            bucket["income_raw"] = str(int(bucket["income_raw"]) + amt)
        else:
            bucket["expense_raw"] = str(int(bucket["expense_raw"]) + amt)

    vacancy_reserve = (income * vacancy_bps) // 10_000
    maintenance_reserve = (income * maintenance_bps) // 10_000
    distributable = income - expense - vacancy_reserve - maintenance_reserve
    vacant = income == 0

    return {
        "asset_id": asset_id,
        "period": period,
        "income_raw": str(income),
        "expense_raw": str(expense),
        "vacancy_bps": vacancy_bps,
        "maintenance_bps": maintenance_bps,
        "vacancy_reserve_raw": str(vacancy_reserve),
        "maintenance_reserve_raw": str(maintenance_reserve),
        "distributable_raw": str(distributable),
        "vacant": vacant,
        "by_category": by_category,
        "entry_count": len(rows),
    }


# ------------------------------------------------------------------ incidents

def list_incidents(db: Session, asset_id: int) -> list[dict]:
    _require_asset(db, asset_id)
    rows = db.query(Incident).filter(Incident.asset_id == asset_id).order_by(Incident.id.desc()).all()
    return [incident_dict(r) for r in rows]


def create_incident(db: Session, asset_id: int, actor: User, data: dict) -> dict:
    _require_asset(db, asset_id)
    title = (data.get("title") or "").strip()
    if not title:
        raise OperationsError(tr("Vui lòng nhập tiêu đề sự cố.", "Incident title is required."))
    status = (data.get("status") or "open").strip()
    if status not in INCIDENT_STATUSES:
        raise OperationsError(tr("Trạng thái sự cố không hợp lệ.", "Invalid incident status."))
    quote = data.get("quote_raw")
    row = Incident(
        asset_id=asset_id,
        title=title,
        description=str(data.get("description") or ""),
        photo_sha256_json=_parse_photo_sha256_json(data.get("photo_sha256_json")),
        quote_raw=_parse_raw(str(quote if quote is not None else "0"), "quote_raw"),
        status=status,
        proposal_ref=None,
        created_by=actor.id,
        created_at=_now(),
    )
    db.add(row)
    db.flush()
    _audit(db, "incident", row.id, "", status, actor, reason="create_incident")
    db.commit()
    db.refresh(row)
    return incident_dict(row)


def update_incident(db: Session, incident_id: int, actor: User, data: dict) -> dict:
    row = db.get(Incident, incident_id)
    if row is None:
        raise OperationsError(tr("Không tìm thấy sự cố.", "Incident not found."), 404)
    old = row.status
    if "title" in data and data["title"] is not None:
        title = str(data["title"]).strip()
        if not title:
            raise OperationsError(tr("Tiêu đề sự cố không được để trống.", "Incident title cannot be empty."))
        row.title = title
    if "description" in data and data["description"] is not None:
        row.description = str(data["description"])
    if "photo_sha256_json" in data and data["photo_sha256_json"] is not None:
        row.photo_sha256_json = _parse_photo_sha256_json(data["photo_sha256_json"])
    if "quote_raw" in data and data["quote_raw"] is not None:
        row.quote_raw = _parse_raw(str(data["quote_raw"]), "quote_raw")
    if "status" in data and data["status"] is not None:
        st = str(data["status"]).strip()
        if st not in INCIDENT_STATUSES:
            raise OperationsError(tr("Trạng thái sự cố không hợp lệ.", "Invalid incident status."))
        row.status = st
    # proposal_ref is reserved for P2-07 — ignore client writes for now
    _audit(db, "incident", row.id, old, row.status, actor, reason="update_incident")
    db.commit()
    db.refresh(row)
    return incident_dict(row)


def raise_http(exc: OperationsError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
