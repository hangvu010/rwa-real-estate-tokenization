"""P2-06: Period P&L reports — ledger summary → DOCX → dual EIP-712 → DocumentRegistry anchor.

On-chain DividendDistributor is unchanged: Merkle leaves use net (after optional withholding).
Tax is recorded off-chain (gross_raw / tax_raw / net_raw); when a Marketplace taxWallet is
available the withheld sum may be transferred there, otherwise it stays with the issuer wallet.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.i18n import tr
from app.models.db import AssetDossier, PeriodReport, RealEstate, User
from app.services import eip712
from app.services import operations as ops

logger = logging.getLogger(__name__)

PERIOD_REPORT_DOMAIN_NAME = "TTCS-RWA-PeriodReport"
PERIOD_REPORT_DOMAIN_VERSION = "1"
DOC_TYPE_PERIOD_REPORT = "period_report"

PERIOD_REPORT_TYPE = [
    {"name": "assetToken", "type": "address"},
    {"name": "period", "type": "string"},
    {"name": "distributable", "type": "uint256"},
    {"name": "reportHash", "type": "bytes32"},
]

PERIOD_RE_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
PERIOD_RE_QUARTER = re.compile(r"^\d{4}-Q[1-4]$")

REPORTS_DIR = Path(__file__).resolve().parents[2] / "data" / "period_reports"

# Status machine
ST_DRAFT = "draft"
ST_PENDING = "pending_signatures"
ST_APPROVED = "approved"
ST_DISTRIBUTED = "distributed"


class PeriodReportError(Exception):
    def __init__(self, message: str, status: int = 400, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


def raise_http(exc: PeriodReportError) -> None:
    detail: str | dict
    if exc.code:
        detail = {"code": exc.code, "message": str(exc)}
    else:
        detail = str(exc)
    raise HTTPException(status_code=exc.status, detail=detail) from exc


def apply_tax(gross: int, tax_bps: int) -> tuple[int, int, int]:
    """Return (gross, tax, net). tax_bps is configurable; 0 means no withholding."""
    if tax_bps < 0 or tax_bps > 10_000:
        raise ValueError(tr("Mức thuế suất phải nằm trong khoảng 0% đến 100%.", "Tax rate must be between 0% and 100%."))
    if gross < 0:
        raise ValueError(tr("Số tiền trước thuế không được âm.", "Gross amount cannot be negative."))
    tax = (gross * int(tax_bps)) // 10_000
    return gross, tax, gross - tax


def parse_period(period: str) -> str:
    p = (period or "").strip()
    if PERIOD_RE_MONTH.match(p) or PERIOD_RE_QUARTER.match(p):
        return p
    raise PeriodReportError(tr("Kỳ báo cáo phải có dạng YYYY-MM hoặc YYYY-Qn.", "Reporting period must use the YYYY-MM or YYYY-Qn format."))


def _quarter_months(period: str) -> list[str]:
    year, q = period.split("-Q")
    start = (int(q) - 1) * 3 + 1
    return [f"{year}-{m:02d}" for m in range(start, start + 3)]


def summary_for_period(db: Session, asset_id: int, period: str) -> dict:
    """Aggregate P2-05 ledger summary for a month or quarter."""
    period = parse_period(period)
    if PERIOD_RE_MONTH.match(period):
        return ops.period_summary(db, asset_id, period)

    months = _quarter_months(period)
    income = expense = 0
    by_category: dict[str, dict[str, str]] = {}
    entry_count = 0
    vacancy_bps = maintenance_bps = None
    for m in months:
        s = ops.period_summary(db, asset_id, m)
        income += int(s["income_raw"])
        expense += int(s["expense_raw"])
        entry_count += int(s["entry_count"])
        vacancy_bps = s["vacancy_bps"]
        maintenance_bps = s["maintenance_bps"]
        for cat, bucket in (s.get("by_category") or {}).items():
            dest = by_category.setdefault(cat, {"income_raw": "0", "expense_raw": "0"})
            dest["income_raw"] = str(int(dest["income_raw"]) + int(bucket["income_raw"]))
            dest["expense_raw"] = str(int(dest["expense_raw"]) + int(bucket["expense_raw"]))
    vacancy_bps = vacancy_bps if vacancy_bps is not None else ops.DEFAULT_VACANCY_BPS
    maintenance_bps = maintenance_bps if maintenance_bps is not None else ops.DEFAULT_MAINTENANCE_BPS
    vacancy_reserve = (income * vacancy_bps) // 10_000
    maintenance_reserve = (income * maintenance_bps) // 10_000
    signed = income - expense - vacancy_reserve - maintenance_reserve
    # EIP-712 PeriodReport.distributable is uint256 — never store a negative payout amount.
    distributable = max(0, signed)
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
        "signed_distributable_raw": str(signed),
        "vacant": income == 0,
        "by_category": by_category,
        "entry_count": entry_count,
    }


def clamp_distributable(summary: dict) -> dict:
    """Normalize a P2-05 month summary the same way as quarter aggregation."""
    signed = int(summary["distributable_raw"])
    out = dict(summary)
    out["signed_distributable_raw"] = str(signed)
    out["distributable_raw"] = str(max(0, signed))
    return out


def report_hash_bytes32(sha256_hex: str) -> str:
    raw = bytes.fromhex(sha256_hex.lower().removeprefix("0x"))
    if len(raw) != 32:
        raise PeriodReportError(tr("Mã xác thực báo cáo không hợp lệ.", "Invalid report verification hash."))
    return "0x" + raw.hex()


def make_period_report_domain(chain_id: int, verifying_contract: str) -> dict:
    return {
        "name": PERIOD_REPORT_DOMAIN_NAME,
        "version": PERIOD_REPORT_DOMAIN_VERSION,
        "chainId": int(chain_id),
        "verifyingContract": Web3.to_checksum_address(verifying_contract),
    }


def period_report_domain() -> dict:
    """Prefer DocumentRegistry as verifyingContract (same chain as other attestations)."""
    try:
        from app.services.chain import expected_chain_id, get_web3

        reg = eip712.registry_contract()
        return make_period_report_domain(expected_chain_id(get_web3()), reg.address)
    except Exception:  # noqa: BLE001 — unit tests / offline
        return make_period_report_domain(31337, "0x" + "11" * 20)


def period_report_typed_data(
    domain: dict,
    *,
    asset_token: str,
    period: str,
    distributable: int,
    report_hash: str,
) -> dict:
    # Ensure domain name is PeriodReport even if caller passed DocumentRegistry domain fields.
    dom = dict(domain)
    dom["name"] = PERIOD_REPORT_DOMAIN_NAME
    dom["version"] = PERIOD_REPORT_DOMAIN_VERSION
    return {
        "types": {"EIP712Domain": eip712.EIP712_DOMAIN_TYPE, "PeriodReport": PERIOD_REPORT_TYPE},
        "primaryType": "PeriodReport",
        "domain": dom,
        "message": {
            "assetToken": Web3.to_checksum_address(asset_token),
            "period": period,
            "distributable": int(distributable),
            "reportHash": report_hash_bytes32(report_hash),
        },
    }


def typed_data_json(td: dict) -> dict:
    out = json.loads(json.dumps(td))
    out["message"] = {
        **out["message"],
        "distributable": str(td["message"]["distributable"]),
    }
    return out


def _build_simple_docx(title: str, paragraphs: list[str]) -> bytes:
    """Minimal OOXML package (same zip layout as docx_service, no python-docx)."""
    import io
    import zipfile

    def esc(t: str) -> str:
        return (
            str(t or "")
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )

    body = [
        f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
        f'<w:r><w:rPr><w:b/><w:sz w:val="28"/></w:rPr><w:t>{esc(title)}</w:t></w:r></w:p>'
    ]
    for line in paragraphs:
        body.append(f"<w:p><w:r><w:t>{esc(line)}</w:t></w:r></w:p>")
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(body)}<w:sectPr/></w:body></w:document>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return buf.getvalue()


def _generate_docx(asset: RealEstate, summary: dict) -> tuple[str, str]:
    """Write a DOCX under data/period_reports/; return (sha256_hex, relative API path)."""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    signed = summary.get("signed_distributable_raw", summary["distributable_raw"])
    lines = [
        f"Tài sản: {asset.symbol} — {asset.title}",
        f"Token: {asset.token_address}",
        "",
        f"Thu nhập (income): {summary['income_raw']} raw mUSDC",
        f"Chi phí (expense): {summary['expense_raw']} raw mUSDC",
        f"Quỹ dự phòng trống: {summary['vacancy_reserve_raw']} ({summary['vacancy_bps']} bps)",
        f"Quỹ bảo trì: {summary['maintenance_reserve_raw']} ({summary['maintenance_bps']} bps)",
        f"Có thể phân phối (clamp ≥0): {summary['distributable_raw']} raw mUSDC",
        f"Số ký sổ (signed): {signed} raw mUSDC",
    ]
    if summary.get("vacant"):
        lines.append("")
        lines.append("Lý do 0 đồng: kỳ trống (không có thu nhập trên Sổ cái).")
    elif int(signed) < 0:
        lines.append("")
        lines.append("Lý do 0 đồng: kỳ lỗ — chi phí và quỹ dự phòng vượt thu nhập trên Sổ cái.")
    elif int(summary["distributable_raw"]) <= 0:
        lines.append("")
        lines.append("Lý do 0 đồng: sau chi phí và quỹ dự phòng không còn số phân phối.")
    raw = _build_simple_docx(title=f"Báo cáo kỳ {summary['period']}", paragraphs=lines)
    digest = hashlib.sha256(raw).hexdigest()
    filename = f"{asset.id}_{summary['period']}_{digest[:16]}.docx"
    path = REPORTS_DIR / filename
    path.write_bytes(raw)
    # Basename only — public report_uri is set after flush to /period-reports/{id}/file.
    return digest, filename


def report_dict(row: PeriodReport) -> dict:
    summary = {}
    try:
        summary = json.loads(row.summary_json or "{}")
    except ValueError:
        summary = {}
    return {
        "id": row.id,
        "asset_id": row.asset_id,
        "period": row.period,
        "income_raw": row.income_raw,
        "expense_raw": row.expense_raw,
        "reserve_raw": row.reserve_raw,
        "distributable_raw": row.distributable_raw,
        "report_sha256": row.report_sha256,
        "report_uri": row.report_uri,
        "status": row.status,
        "issuer_signature": row.issuer_signature,
        "issuer_signed_at": row.issuer_signed_at.isoformat() + "Z" if row.issuer_signed_at else None,
        "auditor_signature": row.auditor_signature,
        "auditor_signed_at": row.auditor_signed_at.isoformat() + "Z" if row.auditor_signed_at else None,
        "registry_tx": row.registry_tx,
        "zero_reason": row.zero_reason or None,
        "vacant": bool(summary.get("vacant")),
        "summary": summary,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
    }


def asset_has_dossier(db: Session, asset_id: int) -> bool:
    return (
        db.query(AssetDossier.id)
        .filter(AssetDossier.real_estate_id == asset_id)
        .first()
        is not None
    )


def require_period_report_for_dossier(
    db: Session, asset_id: int, period_report_id: int | None
) -> PeriodReport | None:
    """Dossier assets must pass an approved period_report_id. Legacy assets: no requirement.

    Returns the approved PeriodReport when provided and valid; None for legacy without report.
    Raises PeriodReportError with code for HTTP mapping.
    """
    has_dossier = asset_has_dossier(db, asset_id)
    if has_dossier and period_report_id is None:
        raise PeriodReportError(
            tr(
                "Tài sản này yêu cầu tạo đợt chia lợi nhuận từ báo cáo kỳ đã được phê duyệt.",
                "This property requires an approved periodic financial report before creating a dividend payout.",
            ),
            status=409,
            code="period_report_required",
        )
    if period_report_id is None:
        return None
    row = db.get(PeriodReport, period_report_id)
    if row is None or row.asset_id != asset_id:
        raise PeriodReportError(
            tr("Không tìm thấy báo cáo kỳ.", "Period report not found."),
            status=404,
            code="period_report_not_found",
        )
    if row.status != ST_APPROVED:
        raise PeriodReportError(
            tr(
                "Báo cáo kỳ chưa được phê duyệt (cần đủ chữ ký của đơn vị phát hành và kiểm toán viên).",
                "This period report is not approved yet (requires signatures from both the issuer and auditor).",
            ),
            status=409,
            code="period_report_not_approved",
        )
    return row


def create_period_report(db: Session, asset_id: int, period: str, user: User) -> dict:
    if user.role_label not in ("issuer", "admin"):
        raise PeriodReportError(
            tr("Chỉ đơn vị phát hành mới được tạo báo cáo kỳ.", "Only the issuer can create period reports."),
            status=403,
        )
    asset = db.get(RealEstate, asset_id)
    if asset is None or not asset.token_address:
        raise PeriodReportError(tr("Không tìm thấy tài sản.", "Property not found."), status=404)
    if user.role_label == "issuer" and asset.issuer_id != user.id:
        raise PeriodReportError(
            tr("Chỉ đơn vị phát hành của tài sản này mới được tạo báo cáo.", "Only the issuer of this property can create reports."),
            status=403,
        )

    period = parse_period(period)
    existing = (
        db.query(PeriodReport)
        .filter(PeriodReport.asset_id == asset_id, PeriodReport.period == period)
        .one_or_none()
    )
    # Allow recreate while unsigned / draft; lock once approved or distributed.
    if existing and existing.status in (ST_APPROVED, ST_DISTRIBUTED):
        raise PeriodReportError(
            tr(f"Báo cáo kỳ {period} đã được phê duyệt hoặc đã chia lợi nhuận.", f"Period report {period} has already been approved or distributed.")
        )

    try:
        summary = summary_for_period(db, asset_id, period)
        if PERIOD_RE_MONTH.match(period):
            summary = clamp_distributable(summary)
    except ops.OperationsError as exc:
        raise PeriodReportError(str(exc)) from exc

    reserve = int(summary["vacancy_reserve_raw"]) + int(summary["maintenance_reserve_raw"])
    signed = int(summary.get("signed_distributable_raw", summary["distributable_raw"]))
    zero_reason = ""
    if int(summary["distributable_raw"]) <= 0:
        if summary.get("vacant"):
            zero_reason = "Kỳ trống: không có thu nhập trên Sổ cái"
        elif signed < 0:
            zero_reason = "Kỳ lỗ: chi phí và quỹ dự phòng vượt thu nhập trên Sổ cái"
        else:
            zero_reason = "Sau chi phí và quỹ dự phòng không còn số phân phối"

    sha, filename = _generate_docx(asset, summary)
    summary = {**summary, "docx_filename": filename}
    row = existing or PeriodReport(asset_id=asset_id, period=period, created_by=user.id)
    row.income_raw = summary["income_raw"]
    row.expense_raw = summary["expense_raw"]
    row.reserve_raw = str(reserve)
    row.distributable_raw = summary["distributable_raw"]  # always ≥ 0
    row.report_sha256 = sha
    row.status = ST_PENDING
    row.issuer_signature = None
    row.issuer_signed_at = None
    row.auditor_signature = None
    row.auditor_signed_at = None
    row.registry_tx = None
    row.zero_reason = zero_reason
    row.summary_json = json.dumps(summary, ensure_ascii=False, sort_keys=True)
    if existing is None:
        db.add(row)
    db.flush()  # assign id before building the download URI
    row.report_uri = f"/operations/period-reports/{row.id}/file"
    db.commit()
    db.refresh(row)
    return report_dict(row)


def get_report(db: Session, report_id: int) -> PeriodReport:
    row = db.get(PeriodReport, report_id)
    if row is None:
        raise PeriodReportError(tr("Không tìm thấy báo cáo kỳ.", "Period report not found."), status=404)
    return row


def list_reports(db: Session, asset_id: int) -> list[dict]:
    rows = (
        db.query(PeriodReport)
        .filter(PeriodReport.asset_id == asset_id)
        .order_by(PeriodReport.id.desc())
        .all()
    )
    return [report_dict(r) for r in rows]


def build_typed_data(db: Session, report_id: int) -> dict:
    row = get_report(db, report_id)
    asset = db.get(RealEstate, row.asset_id)
    if asset is None or not asset.token_address:
        raise PeriodReportError(tr("Tài sản chưa được số hóa.", "This property has not been tokenized yet."), status=400)
    distributable = max(0, int(row.distributable_raw))
    td = period_report_typed_data(
        period_report_domain(),
        asset_token=asset.token_address,
        period=row.period,
        distributable=distributable,
        report_hash=row.report_sha256,
    )
    return {
        "report": report_dict(row),
        "typed_data": typed_data_json(td),
        "typed_data_int": td,
        "digest": eip712.digest_of(td),
    }


def _registry_available() -> bool:
    try:
        from app.services.chain import load_deployments

        return bool(load_deployments().get("DocumentRegistry"))
    except Exception:  # noqa: BLE001
        return False


def _registry_nonce(signer: str) -> int:
    reg = eip712.registry_contract()
    return int(reg.functions.nonces(Web3.to_checksum_address(signer)).call())


def build_anchor_typed_data(row: PeriodReport, asset: RealEstate, issuer: User, nonce: int | None = None) -> dict:
    """DocumentAttestation typed data for anchoring a period report (unit-testable)."""
    domain = eip712.domain() if _registry_available() else eip712.make_domain(31337, "0x" + "11" * 20)
    if nonce is None:
        nonce = _registry_nonce(issuer.address) if _registry_available() else int(row.id)
    cid = (row.report_uri or f"period-report/{row.id}")[:200]
    return eip712.attestation_typed_data(
        domain,
        asset_token=asset.token_address,
        document_hash="0x" + row.report_sha256,
        cid=cid,
        doc_type=DOC_TYPE_PERIOD_REPORT,
        purpose=eip712.PURPOSE_ISSUER,
        nonce=int(nonce),
        deadline=eip712.default_deadline(),
    )


def anchor_report_hash(db: Session, row: PeriodReport, issuer: User) -> str | None:
    """Attest report hash on DocumentRegistry (ISSUER_ATTEST, docType PERIOD_REPORT).

    Offline / no registry: return None and log (unit tests, lab without deploy).
    Chain up: must succeed — raises PeriodReportError on failure (no silent approve).
    """
    asset = db.get(RealEstate, row.asset_id)
    if asset is None or not asset.token_address:
        raise PeriodReportError(tr("Tài sản chưa được số hóa để ghi nhận xác thực báo cáo.", "This property has not been tokenized yet."), status=400)

    if not _registry_available():
        logger.warning(
            "period_report id=%s: DocumentRegistry chưa deploy — bỏ qua neo hash (offline)",
            row.id,
        )
        return None

    try:
        from app.services.chain import send_address_tx

        typed = build_anchor_typed_data(row, asset, issuer)
        key = _issuer_key(issuer)
        signature = eip712.sign(typed, key)
        reg = eip712.registry_contract()
        tx = send_address_tx(
            address=issuer.address,
            role_label=issuer.role_label,
            user_id=issuer.id,
            action="attestPeriodReport",
            contract_name="DocumentRegistry",
            fn=reg.functions.attest(eip712.tx_args_attestation(typed), bytes.fromhex(signature[2:])),
            db=db,
        )
        if not isinstance(tx, str) or not tx.startswith("0x"):
            raise PeriodReportError(tr("Không nhận được mã giao dịch xác nhận báo cáo.", "Could not confirm the report verification transaction."), status=502)
        return tx
    except PeriodReportError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("period_report id=%s: neo DocumentRegistry thất bại", row.id)
        raise PeriodReportError(
            tr("Không thể ghi nhận xác thực báo cáo kỳ. Vui lòng thử lại sau.", "Could not anchor the period report verification. Please try again later."),
            status=502,
        ) from exc


def _issuer_key(issuer: User) -> str:
    """Resolve a signing key for DocumentRegistry attest (lab custodial or stored key)."""
    from eth_account import Account

    from app.core.config import get_settings
    from app.services.chain import key_for_address

    pk = key_for_address(issuer.address)
    if pk:
        return pk
    settings = get_settings()
    for attr in (
        "issuer_private_key",
        "admin_private_key",
        "compliance_private_key",
        "investor_a_private_key",
        "investor_b_private_key",
    ):
        key = getattr(settings, attr, "") or ""
        if not key:
            continue
        try:
            if Account.from_key(key).address.lower() == issuer.address.lower():
                return key
        except Exception:  # noqa: BLE001
            continue
    raise PeriodReportError(
        tr("Không tìm thấy khóa ký xác nhận của đơn vị phát hành. Vui lòng liên hệ quản trị viên.", "Signing key for the issuer is not configured. Please contact the administrator."),
        status=400,
    )


def assert_can_read_report(db: Session, row: PeriodReport, user: User) -> None:
    """Issuers may only read their own asset reports; auditor/admin/pm/compliance may read all."""
    if user.role_label != "issuer":
        return
    asset = db.get(RealEstate, row.asset_id)
    if asset is None or asset.issuer_id != user.id:
        raise PeriodReportError(tr("Không tìm thấy báo cáo kỳ.", "Period report not found."), status=404)


def assert_can_list_asset(db: Session, asset_id: int, user: User) -> None:
    if user.role_label != "issuer":
        return
    asset = db.get(RealEstate, asset_id)
    if asset is None or asset.issuer_id != user.id:
        raise PeriodReportError(tr("Không tìm thấy tài sản.", "Property not found."), status=404)


def report_file_basename(row: PeriodReport) -> str:
    """Resolve on-disk DOCX name from summary_json or legacy report_uri shapes."""
    try:
        summary = json.loads(row.summary_json or "{}")
    except ValueError:
        summary = {}
    name = (summary.get("docx_filename") or "").strip()
    if not name:
        uri = (row.report_uri or "").strip()
        if "/period-reports/files/" in uri:
            name = uri.split("/period-reports/files/")[-1]
        elif uri.endswith(".docx"):
            name = uri.rsplit("/", 1)[-1]
    if not name or "/" in name or "\\" in name or ".." in name or not name.endswith(".docx"):
        raise PeriodReportError(tr("Đường dẫn tệp báo cáo không hợp lệ.", "Invalid report file path."), status=500)
    return name


def _investor_wallet_addrs(db: Session, user: User) -> set[str]:
    """Primary + approved LinkedWallet addresses (lowercase), same idea as /dividends/mine."""
    from app.models.db import LinkedWallet

    addrs = {user.address.lower()}
    for lw in (
        db.query(LinkedWallet)
        .filter(LinkedWallet.user_id == user.id, LinkedWallet.status == "approved")
        .all()
    ):
        addrs.add(lw.address.lower())
    return addrs


def assert_can_download_report_file(db: Session, row: PeriodReport, user: User) -> None:
    """Investors: only published reports they appear on (payout). Others: assert_can_read_report."""
    from sqlalchemy import func, or_

    from app.models.db import DividendDistribution, DividendPayout

    if user.role_label == "investor":
        if row.status not in (ST_APPROVED, ST_DISTRIBUTED):
            raise PeriodReportError(tr("Không tìm thấy báo cáo kỳ.", "Period report not found."), status=404)
        wallets = _investor_wallet_addrs(db, user)
        has = (
            db.query(DividendPayout.id)
            .join(DividendDistribution, DividendPayout.distribution_id == DividendDistribution.id)
            .filter(
                DividendDistribution.period_report_id == row.id,
                or_(
                    DividendPayout.investor_id == user.id,
                    func.lower(DividendPayout.investor_address).in_(wallets),
                ),
            )
            .first()
        )
        if not has:
            raise PeriodReportError(tr("Bạn không có quyền tải báo cáo kỳ này.", "You do not have permission to download this period report."), status=403)
        return
    assert_can_read_report(db, row, user)


def _finalize_approved(db: Session, row: PeriodReport, asset: RealEstate) -> None:
    """Anchor then mark approved. Caller must already have both signatures in memory or on row."""
    issuer = db.get(User, asset.issuer_id)
    registry_tx: str | None = None
    if issuer is not None:
        registry_tx = anchor_report_hash(db, row, issuer)
    row.status = ST_APPROVED
    if registry_tx:
        row.registry_tx = registry_tx


def sign_report(db: Session, report_id: int, user: User, signature: str) -> dict:
    row = get_report(db, report_id)
    if row.status not in (ST_PENDING, ST_DRAFT):
        raise PeriodReportError(tr("Báo cáo này không còn ở trạng thái chờ ký.", "This report is no longer accepting signatures."))

    asset = db.get(RealEstate, row.asset_id)
    if asset is None:
        raise PeriodReportError(tr("Không tìm thấy tài sản.", "Property not found."), status=404)

    # Retry: both signatures already present but still pending (e.g. prior send_address_tx committed mid-flight).
    if row.issuer_signature and row.auditor_signature and row.status == ST_PENDING:
        if user.role_label == "issuer" and asset.issuer_id != user.id:
            raise PeriodReportError(tr("Chỉ đơn vị phát hành của tài sản này mới được ký.", "Only the issuer of this property can sign."), status=403)
        if user.role_label not in ("issuer", "auditor"):
            raise PeriodReportError(tr("Chỉ đơn vị phát hành hoặc kiểm toán viên mới được ký báo cáo kỳ.", "Only the issuer or an auditor can sign period reports."), status=403)
        _finalize_approved(db, row, asset)
        db.commit()
        db.refresh(row)
        return report_dict(row)

    payload = build_typed_data(db, report_id)
    td = payload["typed_data_int"]
    try:
        signer = eip712.recover(td, signature)
    except eip712.SignatureError as exc:
        raise PeriodReportError(str(exc)) from exc

    if Web3.to_checksum_address(signer) != Web3.to_checksum_address(user.address):
        raise PeriodReportError(
            tr(f"Chữ ký thuộc ví {signer}, không khớp với ví {user.address}.", f"Signature belongs to wallet {signer}, expected {user.address}."),
            status=400,
        )

    now = datetime.utcnow()
    pending_issuer: tuple[str, datetime] | None = None
    pending_auditor: tuple[str, datetime] | None = None

    if user.role_label == "issuer":
        if asset.issuer_id != user.id:
            raise PeriodReportError(tr("Chỉ đơn vị phát hành của tài sản này mới được ký.", "Only the issuer of this property can sign."), status=403)
        if row.issuer_signature:
            raise PeriodReportError(tr("Đơn vị phát hành đã ký báo cáo này trước đó.", "The issuer has already signed this report."))
        if row.auditor_signature:
            # Completing pair — delay write until after successful anchor.
            pending_issuer = (signature, now)
        else:
            row.issuer_signature = signature
            row.issuer_signed_at = now
    elif user.role_label == "auditor":
        if row.auditor_signature:
            raise PeriodReportError(tr("Kiểm toán viên đã ký báo cáo này trước đó.", "The auditor has already signed this report."))
        if row.issuer_signature:
            pending_auditor = (signature, now)
        else:
            row.auditor_signature = signature
            row.auditor_signed_at = now
    else:
        raise PeriodReportError(tr("Chỉ đơn vị phát hành hoặc kiểm toán viên mới được ký báo cáo kỳ.", "Only the issuer or an auditor can sign period reports."), status=403)

    row.status = ST_PENDING
    if pending_issuer or pending_auditor:
        # Anchor before persisting the completing signature (avoids stuck "đã ký" if chain commit races).
        _finalize_approved(db, row, asset)
        if pending_issuer:
            row.issuer_signature, row.issuer_signed_at = pending_issuer
        if pending_auditor:
            row.auditor_signature, row.auditor_signed_at = pending_auditor

    db.commit()
    db.refresh(row)
    return report_dict(row)


def mark_distributed(db: Session, report: PeriodReport) -> None:
    report.status = ST_DISTRIBUTED
    db.commit()
