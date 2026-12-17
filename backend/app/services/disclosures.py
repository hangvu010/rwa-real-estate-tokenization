"""P3-03: Periodic and extraordinary disclosures — draft → publish, DocumentRegistry hash, optional halt.

On-chain: DocumentRegistry.attest only accepts ISSUER_ATTEST / COMPLIANCE_REVIEW.
We anchor with purpose ISSUER_ATTEST and classify via docType:
  keccak256("DISCLOSURE_PERIODIC") / keccak256("DISCLOSURE_EXTRAORDINARY").
"""

from __future__ import annotations

import logging
import re
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.i18n import tr
from app.models.db import Disclosure, RealEstate, User
from app.services import eip712
from app.services import workflow as wf
from app.services.notify import notify, notify_role

log = logging.getLogger("rwa.disclosures")

CATEGORY_PERIODIC = "periodic"
CATEGORY_EXTRAORDINARY = "extraordinary"
CATEGORIES = {CATEGORY_PERIODIC, CATEGORY_EXTRAORDINARY}

PERIODIC_KINDS = {
    "monthly_operations",
    "quarterly_finance",
    "annual_audited",
    "annual_valuation",
}
EXTRAORDINARY_KINDS = {
    "vacancy",
    "damage",
    "litigation",
    "valuation_change",
    "manager_change",
    "other",
}
ALL_KINDS = PERIODIC_KINDS | EXTRAORDINARY_KINDS

ST_DRAFT = "draft"
ST_PUBLISHED = "published"

DOC_TYPE_PERIODIC = "disclosure_periodic"
DOC_TYPE_EXTRAORDINARY = "disclosure_extraordinary"

PERIOD_RE_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
PERIOD_RE_QUARTER = re.compile(r"^\d{4}-Q[1-4]$")
PERIOD_RE_YEAR = re.compile(r"^\d{4}$")


class DisclosureError(Exception):
    def __init__(self, message: str, status: int = 400, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


def raise_http(exc: DisclosureError) -> None:
    detail: str | dict
    if exc.code:
        detail = {"code": exc.code, "message": str(exc)}
    else:
        detail = str(exc)
    raise HTTPException(status_code=exc.status, detail=detail) from exc


def _now() -> datetime:
    return datetime.utcnow()


def _sha256_hex(value: str) -> str:
    text = (value or "").strip().lower().removeprefix("0x")
    if len(text) != 64 or any(c not in "0123456789abcdef" for c in text):
        raise DisclosureError(
            tr("Mã xác thực tệp (SHA-256) không đúng định dạng.", "Invalid file verification hash (SHA-256).")
        )
    return text


def _validate_kind(category: str, kind: str) -> None:
    if category not in CATEGORIES:
        raise DisclosureError(
            tr("Nhóm công bố phải là định kỳ hoặc bất thường.", "Disclosure category must be periodic or extraordinary.")
        )
    if kind not in ALL_KINDS:
        raise DisclosureError(tr("Loại công bố không hợp lệ.", "Invalid disclosure type."))
    if category == CATEGORY_PERIODIC and kind not in PERIODIC_KINDS:
        raise DisclosureError(tr("Loại công bố này không thuộc nhóm định kỳ.", "This disclosure type is not a periodic report."))
    if category == CATEGORY_EXTRAORDINARY and kind not in EXTRAORDINARY_KINDS:
        raise DisclosureError(tr("Loại công bố này không thuộc nhóm bất thường.", "This disclosure type is not an extraordinary disclosure."))


def _normalize_period(category: str, kind: str, period: str | None) -> str | None:
    p = (period or "").strip() or None
    if category != CATEGORY_PERIODIC:
        return p
    if not p:
        raise DisclosureError(
            tr("Công bố định kỳ cần nhập kỳ báo cáo (YYYY-MM, YYYY-Qn hoặc YYYY).", "Periodic disclosures require a reporting period (YYYY-MM, YYYY-Qn, or YYYY).")
        )
    if kind == "monthly_operations" and not PERIOD_RE_MONTH.match(p):
        raise DisclosureError(tr("Kỳ báo cáo tháng phải có dạng YYYY-MM.", "Monthly reporting period must use the YYYY-MM format."))
    if kind == "quarterly_finance" and not PERIOD_RE_QUARTER.match(p):
        raise DisclosureError(tr("Kỳ báo cáo quý phải có dạng YYYY-Qn.", "Quarterly reporting period must use the YYYY-Qn format."))
    if kind in ("annual_audited", "annual_valuation") and not PERIOD_RE_YEAR.match(p):
        raise DisclosureError(tr("Kỳ báo cáo năm phải có dạng YYYY.", "Annual reporting period must use the YYYY format."))
    return p


def _asset_or_404(db: Session, asset_id: int) -> RealEstate:
    asset = db.get(RealEstate, asset_id)
    if asset is None:
        raise DisclosureError(tr("Không tìm thấy tài sản.", "Property not found."), status=404)
    return asset


def _assert_issuer_owns(asset: RealEstate, user: User) -> None:
    if user.role_label == "admin":
        return
    if user.role_label != "issuer" or asset.issuer_id != user.id:
        raise DisclosureError(
            tr("Chỉ đơn vị phát hành của tài sản mới được tạo hoặc công bố thông tin.", "Only the property issuer can create or publish disclosures."),
            status=403,
        )


def _can_see_drafts(user: User, asset: RealEstate) -> bool:
    if user.role_label in ("admin", "compliance", "auditor"):
        return True
    return user.role_label == "issuer" and asset.issuer_id == user.id


def _assert_can_read(row: Disclosure, asset: RealEstate, user: User) -> None:
    """Published: any allowed role. Draft: owner issuer or staff only."""
    if row.status == ST_PUBLISHED:
        return
    if not _can_see_drafts(user, asset):
        raise DisclosureError(tr("Công bố này chưa được phát hành.", "This disclosure has not been published yet."), status=404)


KIND_LABELS_VI = {
    "monthly_operations": "báo cáo tháng (thu chi)",
    "quarterly_finance": "báo cáo quý (tài chính)",
    "annual_audited": "báo cáo năm (có kiểm toán)",
    "annual_valuation": "định giá lại hằng năm",
    "vacancy": "trống phòng",
    "damage": "hư hỏng",
    "litigation": "kiện tụng",
    "valuation_change": "thay đổi định giá > 10%",
    "manager_change": "thay đổi đơn vị quản lý",
    "other": "khác",
}

KIND_LABELS_EN = {
    "monthly_operations": "monthly operations report",
    "quarterly_finance": "quarterly financial report",
    "annual_audited": "annual audited report",
    "annual_valuation": "annual revaluation report",
    "vacancy": "vacancy notice",
    "damage": "property damage notice",
    "litigation": "legal / litigation notice",
    "valuation_change": "valuation change (>10%)",
    "manager_change": "property manager change",
    "other": "other notice",
}


def serialize(row: Disclosure) -> dict:
    return {
        "id": row.id,
        "asset_id": row.asset_id,
        "category": row.category,
        "kind": row.kind,
        "title": row.title,
        "body": row.body or "",
        "period": row.period,
        "file_sha256": row.file_sha256 or "",
        "file_uri": row.file_uri or "",
        "halt_trading": bool(row.halt_trading),
        "status": row.status,
        "published_at": row.published_at.isoformat() + "Z" if row.published_at else None,
        "registry_tx": row.registry_tx,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
    }


def create_draft(
    db: Session,
    user: User,
    asset_id: int,
    *,
    category: str,
    kind: str,
    title: str,
    body: str = "",
    period: str | None = None,
    file_sha256: str = "",
    file_uri: str = "",
    halt_trading: bool = False,
) -> dict:
    asset = _asset_or_404(db, asset_id)
    _assert_issuer_owns(asset, user)
    category = (category or "").strip().lower()
    kind = (kind or "").strip().lower()
    _validate_kind(category, kind)
    title = (title or "").strip()
    if not title:
        raise DisclosureError(tr("Tiêu đề công bố không được để trống.", "Disclosure title is required."))
    period_n = _normalize_period(category, kind, period)
    sha = _sha256_hex(file_sha256)

    dup_hash = (
        db.query(Disclosure)
        .filter(Disclosure.asset_id == asset.id, Disclosure.file_sha256 == sha)
        .first()
    )
    if dup_hash is not None:
        raise DisclosureError(
            tr("Tệp tài liệu này đã được dùng cho một công bố khác của tài sản.", "This document file has already been used in another disclosure for this property.")
        )

    if category == CATEGORY_PERIODIC and period_n:
        dup_period = (
            db.query(Disclosure)
            .filter(
                Disclosure.asset_id == asset.id,
                Disclosure.kind == kind,
                Disclosure.period == period_n,
                Disclosure.status == ST_PUBLISHED,
            )
            .first()
        )
        if dup_period is not None:
            raise DisclosureError(
                tr(f"Đã có công bố định kỳ cho kỳ {period_n}.", f"A periodic disclosure for period {period_n} has already been published.")
            )

    row = Disclosure(
        asset_id=asset.id,
        category=category,
        kind=kind,
        title=title[:256],
        body=(body or "").strip(),
        period=period_n,
        file_sha256=sha,
        file_uri=(file_uri or "").strip()[:512],
        halt_trading=bool(halt_trading) if category == CATEGORY_EXTRAORDINARY else False,
        status=ST_DRAFT,
        created_by=user.id,
        created_at=_now(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return serialize(row)


def list_for_asset(db: Session, asset_id: int, user: User) -> list[dict]:
    asset = _asset_or_404(db, asset_id)
    q = db.query(Disclosure).filter(Disclosure.asset_id == asset_id)
    if not _can_see_drafts(user, asset):
        q = q.filter(Disclosure.status == ST_PUBLISHED)
    rows = q.order_by(Disclosure.id.desc()).all()
    return [serialize(r) for r in rows]


def get_one(db: Session, disclosure_id: int, user: User) -> dict:
    row = db.get(Disclosure, disclosure_id)
    if row is None:
        raise DisclosureError(tr("Không tìm thấy công bố.", "Disclosure not found."), status=404)
    asset = _asset_or_404(db, row.asset_id)
    _assert_can_read(row, asset, user)
    return serialize(row)


def _doc_type_key(category: str) -> str:
    return DOC_TYPE_PERIODIC if category == CATEGORY_PERIODIC else DOC_TYPE_EXTRAORDINARY


def _registry_available() -> bool:
    try:
        from app.services.chain import load_deployments

        return bool(load_deployments().get("DocumentRegistry"))
    except Exception:  # noqa: BLE001
        return False


def _registry_nonce(address: str) -> int:
    reg = eip712.registry_contract()
    return int(reg.functions.nonces(Web3.to_checksum_address(address)).call())


def build_anchor_typed_data(
    row: Disclosure,
    asset: RealEstate,
    issuer: User,
    *,
    nonce: int | None = None,
    domain: dict | None = None,
) -> dict:
    """DocumentAttestation typed data for anchoring a disclosure hash (unit-testable)."""
    if domain is None:
        domain = eip712.domain() if _registry_available() else eip712.make_domain(31337, "0x" + "11" * 20)
    if nonce is None:
        nonce = _registry_nonce(issuer.address) if _registry_available() else int(row.id)
    cid = (row.file_uri or f"disclosure/{row.id}")[:200]
    return eip712.attestation_typed_data(
        domain,
        asset_token=asset.token_address,
        document_hash="0x" + row.file_sha256,
        cid=cid,
        doc_type=_doc_type_key(row.category),
        purpose=eip712.PURPOSE_ISSUER,
        nonce=int(nonce),
        deadline=eip712.default_deadline(),
    )


def _issuer_key(issuer: User) -> str:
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
    raise DisclosureError(
        tr(
            "Không tìm thấy khóa ký xác nhận của đơn vị phát hành. Vui lòng liên hệ quản trị viên.",
            "Signing key for the issuer is not configured. Please contact the administrator.",
        ),
        status=400,
    )


def anchor_disclosure_hash(db: Session, row: Disclosure, issuer: User) -> str | None:
    """Attest file hash on DocumentRegistry (ISSUER_ATTEST + DISCLOSURE_* docType).

    Offline / no registry: return None and log (unit tests, lab without deploy).
    """
    asset = db.get(RealEstate, row.asset_id)
    if asset is None or not asset.token_address:
        raise DisclosureError(
            tr("Tài sản chưa được số hóa nên chưa thể ghi nhận xác thực công bố.", "This property has not been tokenized yet, so the disclosure cannot be anchored."),
            status=400,
        )

    if not _registry_available():
        log.warning(
            "disclosure id=%s: DocumentRegistry chưa deploy — bỏ qua neo hash (offline)",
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
            action="attestDisclosure",
            contract_name="DocumentRegistry",
            fn=reg.functions.attest(eip712.tx_args_attestation(typed), bytes.fromhex(signature[2:])),
            db=db,
        )
        if not isinstance(tx, str) or not tx.startswith("0x"):
            raise DisclosureError(
                tr("Không nhận được mã giao dịch xác nhận công bố.", "Could not confirm the disclosure transaction."),
                status=502,
            )
        return tx
    except DisclosureError:
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception("disclosure id=%s: neo DocumentRegistry thất bại", row.id)
        raise DisclosureError(
            tr(
                "Không thể ghi nhận xác thực công bố lên hệ thống. Vui lòng thử lại sau.",
                "Could not anchor the disclosure verification. Please try again later.",
            ),
            status=502,
        ) from exc


def halt_secondary_trading(db: Session, asset: RealEstate, *, reason: str, tx_hash: str = "") -> None:
    """Reuse P2-02 / P3-02 halt writer (off-chain must succeed; on-chain best-effort)."""
    from app.services.corporate_actions import halt_secondary_trading as _halt

    _halt(db, asset, reason=reason, tx_hash=tx_hash)


def _notify_investors(db: Session, row: Disclosure, asset: RealEstate) -> None:
    link = f"/dashboard/assets/{asset.id}"
    title = f"Công bố mới: {row.title}"[:160]
    title_en = f"New disclosure: {row.title}"[:160]
    kind_vi = KIND_LABELS_VI.get(row.kind, row.kind)
    kind_en = KIND_LABELS_EN.get(row.kind, row.kind)
    extra_vi = " [Bất thường]" if row.category == CATEGORY_EXTRAORDINARY else ""
    extra_en = " [Extraordinary]" if row.category == CATEGORY_EXTRAORDINARY else ""
    message = (
        f"Tài sản {asset.symbol}: {kind_vi}{extra_vi}. "
        + ("Giao dịch thứ cấp đã tạm dừng. " if row.halt_trading else "")
        + (row.body[:240] if row.body else "")
    )
    message_en = (
        f"Property {asset.symbol}: {kind_en}{extra_en}. "
        + ("Secondary trading has been paused. " if row.halt_trading else "")
        + (row.body[:240] if row.body else "")
    )
    notify_role(
        db, "investor", "disclosure", title, message,
        title_en=title_en, message_en=message_en, tx_hash=row.registry_tx, link=link,
    )
    notify(
        db, row.created_by, "disclosure", title, message,
        title_en=title_en, message_en=message_en, tx_hash=row.registry_tx, link=link,
    )


def _signing_issuer(db: Session, asset: RealEstate, actor: User) -> User:
    """DocumentRegistry ISSUER_ATTEST must be signed by the asset issuer, not an admin EOA."""
    if actor.role_label == "issuer" and asset.issuer_id == actor.id:
        return actor
    issuer = db.get(User, asset.issuer_id)
    if issuer is None:
        raise DisclosureError(
            tr("Không tìm thấy đơn vị phát hành của tài sản để ký xác nhận.", "Could not find the property issuer to sign the disclosure."),
            status=400,
        )
    return issuer


def publish(db: Session, user: User, disclosure_id: int) -> dict:
    row = (
        db.query(Disclosure)
        .filter(Disclosure.id == disclosure_id)
        .with_for_update()
        .one_or_none()
    )
    if row is None:
        raise DisclosureError(tr("Không tìm thấy công bố.", "Disclosure not found."), status=404)
    asset = _asset_or_404(db, row.asset_id)
    _assert_issuer_owns(asset, user)
    if row.status != ST_DRAFT:
        raise DisclosureError(
            tr("Công bố này đã được phát hành trước đó.", "This disclosure has already been published."),
            status=409,
            code="already_published",
        )
    if not row.file_sha256:
        raise DisclosureError(tr("Thiếu mã xác thực tệp tài liệu để phát hành.", "Missing document verification hash for publishing."))

    signer = _signing_issuer(db, asset, user)
    tx = anchor_disclosure_hash(db, row, signer)

    # Re-check after chain call (another worker may have published).
    db.refresh(row)
    if row.status != ST_DRAFT:
        raise DisclosureError(
            tr("Công bố này đã được phát hành trước đó.", "This disclosure has already been published."),
            status=409,
            code="already_published",
        )

    now = _now()
    row.status = ST_PUBLISHED
    row.published_at = now
    row.registry_tx = tx
    db.flush()

    wf.append_audit(
        db,
        "disclosure",
        row.id,
        ST_DRAFT,
        ST_PUBLISHED,
        user,
        {
            "now": now,
            "asset_id": asset.id,
            "category": row.category,
            "kind": row.kind,
            "halt_trading": bool(row.halt_trading),
            "registry_tx": tx or "",
            "file_sha256": row.file_sha256,
        },
    )

    if row.halt_trading:
        halt_secondary_trading(
            db,
            asset,
            reason=f"Disclosure #{row.id}: {row.title}",
            tx_hash=tx or "",
        )

    db.commit()
    db.refresh(row)
    try:
        _notify_investors(db, row, asset)
    except Exception:  # noqa: BLE001
        log.exception("disclosure id=%s: notify investors failed after publish", row.id)
    return serialize(row)


def verify_onchain_hash(db: Session, row: Disclosure) -> dict:
    """Compare stored file hash with DocumentRegistry.attestationOf (ISSUER_ATTEST)."""
    asset = db.get(RealEstate, row.asset_id)
    base = {
        "disclosure_id": row.id,
        "file_sha256": row.file_sha256,
        "registry_tx": row.registry_tx,
        "matched": False,
        "onchain_signer": None,
        "onchain_doc_type": None,
        "onchain_signed_at": None,
        "offline": False,
    }
    if not row.file_sha256 or row.status != ST_PUBLISHED:
        return base
    if not asset or not asset.token_address:
        return base

    expected_doc = eip712.tag(
        "DISCLOSURE_PERIODIC" if row.category == CATEGORY_PERIODIC else "DISCLOSURE_EXTRAORDINARY"
    )
    purpose = eip712.tag("ISSUER_ATTEST")

    if not _registry_available():
        # Fail-closed: cannot claim a ledger match without querying DocumentRegistry.
        base["offline"] = True
        base["matched"] = False
        base["onchain_doc_type"] = expected_doc
        base["reason"] = tr(
            "Hệ thống xác thực hồ sơ hiện chưa khả dụng — chưa thể đối chiếu.",
            "Document verification registry is currently unavailable.",
        )
        return base

    try:
        reg = eip712.registry_contract()
        doc_hash = bytes.fromhex(row.file_sha256)
        signer, signed_at, doc_type = reg.functions.attestationOf(
            Web3.to_checksum_address(asset.token_address),
            doc_hash,
            bytes.fromhex(purpose[2:]),
        ).call()
        zero = "0x0000000000000000000000000000000000000000"
        signer_s = Web3.to_checksum_address(signer)
        if signer_s.lower() == zero:
            signer_s = None
        doc_type_hex = "0x" + bytes(doc_type).hex() if doc_type else None
        matched = bool(signer_s) and (doc_type_hex or "").lower() == expected_doc.lower()
        return {
            **base,
            "matched": matched,
            "onchain_signer": signer_s,
            "onchain_doc_type": doc_type_hex,
            "onchain_signed_at": int(signed_at) if signed_at else None,
        }
    except Exception as exc:  # noqa: BLE001
        log.warning("verify disclosure %s failed: %s", row.id, exc)
        return {**base, "error": str(exc)}


def verify(
    db: Session,
    disclosure_id: int,
    user: User,
    *,
    provided_sha256: str | None = None,
) -> dict:
    row = db.get(Disclosure, disclosure_id)
    if row is None:
        raise DisclosureError(tr("Không tìm thấy công bố.", "Disclosure not found."), status=404)
    asset = _asset_or_404(db, row.asset_id)
    _assert_can_read(row, asset, user)
    out = verify_onchain_hash(db, row)
    if provided_sha256:
        provided = _sha256_hex(provided_sha256)
        file_ok = provided == (row.file_sha256 or "")
        out["provided_sha256"] = provided
        out["file_matches_provided"] = file_ok
        out["matched"] = bool(out.get("matched")) and file_ok
    return out


def _current_periods(now: datetime) -> dict[str, str]:
    month = f"{now.year}-{now.month:02d}"
    quarter = f"{now.year}-Q{(now.month - 1) // 3 + 1}"
    year = f"{now.year}"
    return {
        "monthly_operations": month,
        "quarterly_finance": quarter,
        "annual_audited": year,
        "annual_valuation": year,
    }


def due_reports(db: Session, asset_id: int, user: User) -> dict:
    asset = _asset_or_404(db, asset_id)
    if user.role_label == "issuer" and asset.issuer_id != user.id:
        raise DisclosureError(
            tr("Chỉ đơn vị phát hành của tài sản mới được xem lịch hạn công bố.", "Only the property issuer can view disclosure deadlines."),
            status=403,
        )
    if user.role_label not in ("issuer", "admin", "compliance", "auditor", "property_manager"):
        raise DisclosureError(
            tr("Bạn không có quyền xem lịch hạn công bố.", "You do not have permission to view disclosure deadlines."),
            status=403,
        )

    now = _now()
    expected = _current_periods(now)
    published = (
        db.query(Disclosure)
        .filter(
            Disclosure.asset_id == asset_id,
            Disclosure.status == ST_PUBLISHED,
            Disclosure.category == CATEGORY_PERIODIC,
        )
        .all()
    )
    have = {(r.kind, r.period) for r in published}
    due = []
    for kind, period in expected.items():
        if (kind, period) not in have:
            due.append(
                {
                    "kind": kind,
                    "period": period,
                    "category": CATEGORY_PERIODIC,
                    "label": f"{kind} · {period}",
                }
            )
    return {"asset_id": asset_id, "as_of": now.isoformat() + "Z", "due": due}
