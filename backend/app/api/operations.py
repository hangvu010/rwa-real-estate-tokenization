"""P2-05: Property operations API — leases, ledger, reserves, incidents.
P2-06: Period reports (dual EIP-712 → DocumentRegistry) for dividend distribution.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.i18n import tr
from app.models.db import User, get_db
from app.services import operations as svc
from app.services import period_reports as pr
from app.services.auth import require_role

router = APIRouter(prefix="/operations", tags=["operations"])

READ_ROLES = ("property_manager", "issuer", "auditor", "admin")
WRITE_ROLES = ("property_manager",)
REPORT_CREATE_ROLES = ("issuer", "admin")
REPORT_READ_ROLES = ("issuer", "auditor", "admin", "property_manager", "compliance")
REPORT_SIGN_ROLES = ("issuer", "auditor")


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except svc.OperationsError as exc:
        svc.raise_http(exc)


# ------------------------------------------------------------------ bodies

class LeaseCreateBody(BaseModel):
    tenant_name: str
    tenant_tax_code: str | None = None
    rent_raw: str
    deposit_raw: str = "0"
    start_date: str
    end_date: str
    payment_period: str
    escalation_json: str = ""
    file_sha256: str
    file_uri: str = ""
    status: str = "draft"


class LeaseUpdateBody(BaseModel):
    tenant_name: str | None = None
    tenant_tax_code: str | None = None
    rent_raw: str | None = None
    deposit_raw: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    payment_period: str | None = None
    escalation_json: str | None = None
    file_sha256: str | None = None
    file_uri: str | None = None
    status: str | None = None


class LedgerCreateBody(BaseModel):
    lease_id: int | None = None
    period: str
    kind: str
    category: str
    amount_raw: str
    currency_note: str = ""
    doc_sha256: str
    doc_uri: str = ""
    note: str = ""


class VoidBody(BaseModel):
    reason: str = Field(..., min_length=1)


class ReserveBody(BaseModel):
    vacancy_bps: int
    maintenance_bps: int


class IncidentCreateBody(BaseModel):
    title: str
    description: str = ""
    photo_sha256_json: str = "[]"
    quote_raw: str = "0"
    status: str = "open"


class IncidentUpdateBody(BaseModel):
    title: str | None = None
    description: str | None = None
    photo_sha256_json: str | None = None
    quote_raw: str | None = None
    status: str | None = None


# ------------------------------------------------------------------ leases

@router.get("/assets/{asset_id}/leases")
def get_leases(
    asset_id: int,
    _user: User = Depends(require_role(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.list_leases, db, asset_id)


@router.post("/assets/{asset_id}/leases")
def post_lease(
    asset_id: int,
    body: LeaseCreateBody,
    user: User = Depends(require_role(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.create_lease, db, asset_id, user, body.model_dump())


@router.put("/leases/{lease_id}")
def put_lease(
    lease_id: int,
    body: LeaseUpdateBody,
    user: User = Depends(require_role(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.update_lease, db, lease_id, user, body.model_dump(exclude_unset=True))


# ------------------------------------------------------------------ ledger

@router.get("/assets/{asset_id}/ledger")
def get_ledger(
    asset_id: int,
    period: str | None = None,
    _user: User = Depends(require_role(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.list_ledger, db, asset_id, period)


@router.post("/assets/{asset_id}/ledger")
def post_ledger(
    asset_id: int,
    body: LedgerCreateBody,
    user: User = Depends(require_role(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.create_ledger_entry, db, asset_id, user, body.model_dump())


@router.post("/ledger/{entry_id}/void")
def post_void_ledger(
    entry_id: int,
    body: VoidBody,
    user: User = Depends(require_role(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.void_ledger_entry, db, entry_id, user, body.reason)


# ------------------------------------------------------------------ reserves + summary

@router.get("/assets/{asset_id}/reserves")
def get_reserves(
    asset_id: int,
    _user: User = Depends(require_role(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.get_reserves, db, asset_id)


@router.put("/assets/{asset_id}/reserves")
def put_reserves(
    asset_id: int,
    body: ReserveBody,
    user: User = Depends(require_role(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.put_reserves, db, asset_id, user, body.vacancy_bps, body.maintenance_bps)


@router.get("/assets/{asset_id}/periods/{period}/summary")
def get_period_summary(
    asset_id: int,
    period: str,
    _user: User = Depends(require_role(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.period_summary, db, asset_id, period)


# ------------------------------------------------------------------ incidents

@router.get("/assets/{asset_id}/incidents")
def get_incidents(
    asset_id: int,
    _user: User = Depends(require_role(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.list_incidents, db, asset_id)


@router.post("/assets/{asset_id}/incidents")
def post_incident(
    asset_id: int,
    body: IncidentCreateBody,
    user: User = Depends(require_role(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.create_incident, db, asset_id, user, body.model_dump())


@router.put("/incidents/{incident_id}")
def put_incident(
    incident_id: int,
    body: IncidentUpdateBody,
    user: User = Depends(require_role(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    return _call(svc.update_incident, db, incident_id, user, body.model_dump(exclude_unset=True))


# ------------------------------------------------------------------ period reports (P2-06)

class PeriodReportCreateBody(BaseModel):
    period: str = Field(..., min_length=6, max_length=16)


class PeriodReportSignBody(BaseModel):
    signature: str = Field(pattern=r"^0x[0-9a-fA-F]+$")


def _pr_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except pr.PeriodReportError as exc:
        pr.raise_http(exc)


@router.post("/assets/{asset_id}/period-reports")
def post_period_report(
    asset_id: int,
    body: PeriodReportCreateBody,
    user: User = Depends(require_role(*REPORT_CREATE_ROLES)),
    db: Session = Depends(get_db),
):
    return _pr_call(pr.create_period_report, db, asset_id, body.period, user)


@router.get("/assets/{asset_id}/period-reports")
def get_period_reports(
    asset_id: int,
    user: User = Depends(require_role(*REPORT_READ_ROLES)),
    db: Session = Depends(get_db),
):
    _pr_call(pr.assert_can_list_asset, db, asset_id, user)
    return _pr_call(pr.list_reports, db, asset_id)


@router.get("/period-reports/{report_id}")
def get_period_report(
    report_id: int,
    user: User = Depends(require_role(*REPORT_READ_ROLES)),
    db: Session = Depends(get_db),
):
    row = _pr_call(pr.get_report, db, report_id)
    _pr_call(pr.assert_can_read_report, db, row, user)
    return pr.report_dict(row)


@router.get("/period-reports/{report_id}/typed-data")
def get_period_report_typed_data(
    report_id: int,
    user: User = Depends(require_role(*REPORT_SIGN_ROLES, "admin")),
    db: Session = Depends(get_db),
):
    row = _pr_call(pr.get_report, db, report_id)
    if user.role_label == "issuer":
        _pr_call(pr.assert_can_read_report, db, row, user)
    payload = _pr_call(pr.build_typed_data, db, report_id)
    return {
        "report": payload["report"],
        "typed_data": payload["typed_data"],
        "digest": payload["digest"],
    }


@router.post("/period-reports/{report_id}/sign")
def post_period_report_sign(
    report_id: int,
    body: PeriodReportSignBody,
    user: User = Depends(require_role(*REPORT_SIGN_ROLES)),
    db: Session = Depends(get_db),
):
    return _pr_call(pr.sign_report, db, report_id, user, body.signature)


@router.get("/period-reports/{report_id}/file")
def get_period_report_file(
    report_id: int,
    user: User = Depends(require_role(*REPORT_READ_ROLES, "investor")),
    db: Session = Depends(get_db),
):
    """Download period-report DOCX (Bearer auth). Investors only for approved/distributed + payout."""
    from fastapi.responses import FileResponse

    row = _pr_call(pr.get_report, db, report_id)
    _pr_call(pr.assert_can_download_report_file, db, row, user)
    safe = _pr_call(pr.report_file_basename, row)
    path = pr.REPORTS_DIR / safe
    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail=tr("Không tìm thấy tệp báo cáo.", "Report file not found."),
        )
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=safe,
    )
