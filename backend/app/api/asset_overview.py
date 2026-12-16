"""P1-07: Investor asset overview and unauthenticated public asset endpoints.

Aggregates RealEstate, AssetDossier, Offering, Spv, DocumentSignature, AiValuation, Appraisal,
GovernanceAsset/Proposal, compliance rules, and investor KYC/NQ05 eligibility without leaking
sensitive certificate numbers or private owner details.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session, joinedload
from web3 import Web3

from app.api import offerings as offering_api
from app.api.rules import rule_state
from app.api.signatures import current_deed, document_signatures
from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import (
    AiValuation,
    Appraisal,
    AssetDossier,
    DocumentSignature,
    DossierDocument,
    GovernanceAsset,
    GovernanceProposal,
    InvestorProfile,
    AssetTradingHalt,
    MarketListing,
    Order,
    OrderFill,
    Offering,
    PrimarySaleRow,
    PropertyDocument,
    RealEstate,
    User,
    get_db,
)
from app.services import eip712, ipfs, offerings as offering_svc, onchainid, workflow as wf
from app.services.auth import get_current_user
from app.services.chain import asset_token, load_deployments
from app.services.documents import verification
from app.services.valuation import oracle as val_oracle

router = APIRouter(tags=["asset-overview"])
log = logging.getLogger(__name__)

ANNOUNCED_DOSSIER_STATES = ("offering", "operating", "liquidating", "closed")
ANNOUNCED_OFFERING_STATES = ("scheduled", "open", "paused", "succeeded", "settled")
ALLOWED_PUBLIC_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp", "image/gif"})



def _market_block(db: Session, row: RealEstate, dossier: AssetDossier | None, active_listings: int) -> dict[str, Any]:
    """Secondary-market summary for the asset page (public and logged-in).

    orderbook_enabled is true when OrderSettlement is deployed and the asset can trade on the
    EIP-712 order book: tokenized, and (for dossier assets) the dossier is operating.
    Only aggregate public data is returned (last settled price, open order count, halt flag).
    """
    settings = get_settings()
    deployed = bool((settings.order_settlement_address or "").strip() or load_deployments().get("OrderSettlement"))
    tradable = bool(row.token_address) and (row.status or "") != "draft"
    if dossier is not None and dossier.state != "operating":
        tradable = False
    enabled = deployed and tradable
    last_fill = (
        db.query(OrderFill)
        .filter(OrderFill.asset_id == row.id, OrderFill.status == "settled")
        .order_by(OrderFill.id.desc())
        .first()
    )
    open_orders = (
        db.query(Order)
        .filter(Order.asset_id == row.id, Order.status.in_(("open", "partially_filled")))
        .count()
    )
    halt = db.query(AssetTradingHalt).filter(AssetTradingHalt.asset_id == row.id).one_or_none()
    return {
        "orderbook_enabled": enabled,
        "phase": "live" if enabled else "unavailable",
        "active_escrow_listings": active_listings,
        "open_orders": open_orders,
        "trading_halted": bool(halt and halt.halted),
        "last_trade_price_raw": last_fill.price_raw if last_fill is not None else None,
        "message": (
            tr("Sổ lệnh giao dịch đang mở cho tài sản này.", "Secondary order book trading is open for this property.")
            if enabled
            else tr("Sổ lệnh giao dịch chưa mở cho tài sản này.", "Secondary order book trading is not open for this property yet.")
        ),
    }


def _market_after_sale(market: dict[str, Any], display_status: str) -> dict[str, Any]:
    if display_status in ("sold", "liquidating", "closed"):
        market = dict(market, orderbook_enabled=False, phase="unavailable")
    return market


def _utc_naive(v: datetime) -> datetime:
    if v.tzinfo is not None:
        return v.astimezone(timezone.utc).replace(tzinfo=None)
    return v


def _iso(v: datetime | None) -> str | None:
    return _utc_naive(v).isoformat() + "Z" if v else None


def _clean_image_mime(ct: str | None) -> str | None:
    norm = (ct or "").split(";", 1)[0].strip().lower()
    return norm if norm in ALLOWED_PUBLIC_IMAGE_MIMES else None


def _normalize_country(val: Any) -> int | None:
    if val is None or str(val).strip() == "":
        return None
    try:
        num = int(val)
    except (TypeError, ValueError):
        return None
    return num if num > 0 else None


def _resolve_foreign_only(
    offering: Offering | None,
    terms: dict[str, Any],
    onchain_flag: Any = None,
) -> bool:
    db_flag = bool(offering.foreign_only) if offering is not None else bool(terms.get("foreign_only", False))
    return db_flag or bool(onchain_flag)


def mask_sensitive_number(raw: str | None) -> str:
    """Mask certificate / issue numbers, preserving only the trailing 2-4 characters."""
    text = (raw or "").strip()
    if not text:
        return ""
    keep = 4 if len(text) > 5 else (2 if len(text) > 2 else 0)
    if keep == 0:
        return "•" * max(4, len(text))
    prefix_len = max(4, len(text) - keep)
    return ("•" * prefix_len) + text[-keep:]


def _mask_legal_summary(raw: str | None, cert_no: str, cert_issue_no: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    if cert_no and cert_no in text:
        text = text.replace(cert_no, mask_sensitive_number(cert_no))
    if cert_issue_no and cert_issue_no in text:
        text = text.replace(cert_issue_no, mask_sensitive_number(cert_issue_no))
    return re.sub(r"\d{5,}", lambda m: mask_sensitive_number(m.group(0)), text)


def _latest_offering(dossier: AssetDossier | None) -> Offering | None:
    if dossier is None or not dossier.offerings:
        return None
    return max(dossier.offerings, key=lambda o: o.id)


def _is_announced(
    row: RealEstate,
    dossier: AssetDossier | None,
    offering: Offering | None,
    legacy_sale: PrimarySaleRow | None,
) -> bool:
    if not row.token_address or (row.status or "") == "draft":
        return False
    if dossier is not None:
        if dossier.state in ANNOUNCED_DOSSIER_STATES:
            return True
        return offering is not None and offering.state in ANNOUNCED_OFFERING_STATES
    return legacy_sale is not None


def _display_status(
    row: RealEstate,
    dossier: AssetDossier | None,
    offering: Offering | None,
    legacy_sale: PrimarySaleRow | None,
) -> str:
    if dossier is not None:
        if dossier.state == "liquidating":
            return "liquidating"
        if dossier.state == "closed":
            return "closed"
        if offering is not None:
            if offering.state == "scheduled":
                return "upcoming"
            if offering.state in ("open", "paused", "succeeded"):
                return "offering"
            if offering.state == "settled":
                return "trading"
            if offering.state in ("failed", "cancelled"):
                return "failed"
        if dossier.state == "operating":
            return "trading"
        if dossier.state == "offering_failed":
            return "failed"
        return dossier.state
    if legacy_sale is not None and legacy_sale.open:
        return "offering"
    if row.token_address:
        return "trading"
    return "draft"


def _property_status(db: Session, row: RealEstate) -> str | None:
    """PropertyRecord status (Active / ForSale / UnderRenovation / Sold), best effort."""
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.real_estate_id == row.id).one_or_none()
    if ga is None or not ga.record_address:
        return None
    try:
        from app.services.governance_motions import property_status_of

        return property_status_of(ga)
    except Exception:  # noqa: BLE001
        return None


def _with_property_status(display_status: str, property_status: str | None, dossier: AssetDossier | None) -> str:
    """S6: once the property is sold / the asset is being liquidated or closed, the asset page must
    not keep saying "Đang giao dịch"."""
    if dossier is not None and dossier.state in ("liquidating", "closed"):
        return display_status
    if property_status == "Sold":
        return "sold"
    if property_status == "ForSale" and display_status == "trading":
        return "for_sale"
    return display_status


def _safe_chain_reads(
    row: RealEstate,
    offering: Offering | None,
    user: User | None,
    docs: list[PropertyDocument],
) -> dict[str, Any]:
    """Best-effort on-chain & IPFS reads; offline unit tests return safe defaults without blocking."""
    out: dict[str, Any] = {
        "offering_chain": {"status": None, "sold_tokens": 0, "investor_count": 0, "settled": False},
        "rules": None,
        "verification": None,
        "oracle_latest": None,
        "oracle_history": [],
        "total_supply_raw": None,
        "token_valuation_raw": row.valuation or "",
    }
    if offering is not None and offering.chain_offering_id is not None:
        try:
            out["offering_chain"] = offering_svc.chain_view(offering)
        except Exception as exc:  # noqa: BLE001
            log.debug("offering chain_view skipped: %s", exc)

    has_deployments = bool(load_deployments())
    if row.token_address and has_deployments:
        try:
            token = asset_token(row.token_address)
            out["rules"] = rule_state(token, user.address if user else None)
            out["total_supply_raw"] = str(int(token.functions.totalSupply().call()))
            val = int(token.functions.valuation().call())
            if val:
                out["token_valuation_raw"] = str(val)
        except Exception as exc:  # noqa: BLE001
            log.debug("token chain read skipped: %s", exc)

        try:
            out["verification"] = verification(row)
        except Exception as exc:  # noqa: BLE001
            log.debug("ipfs/chain verification skipped: %s", exc)

        try:
            if val_oracle.available():
                out["oracle_latest"] = val_oracle.latest(row.token_address)
                out["oracle_history"] = val_oracle.history(row.token_address)
        except Exception as exc:  # noqa: BLE001
            log.debug("valuation oracle read skipped: %s", exc)

    if out["verification"] is None:
        out["verification"] = {
            "status": "unavailable",
            "onchain_uri": row.metadata_uri or "",
            "onchain_sha256": row.metadata_sha256 or "",
            "metadata_cid": row.metadata_cid or "",
            "computed_sha256": None,
            "documents": [
                {"cid": d.cid, "sha256": d.sha256, "status": "unavailable"} for d in docs
            ],
        }
    return out


def _int_or_none(val: Any) -> int | None:
    if val is None or str(val).strip() == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _planned_financials(dossier: AssetDossier | None, valuation_raw: str) -> dict[str, Any]:
    terms = (dossier.terms_draft or {}) if dossier else {}
    yield_bps = int(dossier.expected_yield_bps or 0) if dossier else 0
    rent = _int_or_none(terms.get("annual_rent_raw"))
    expenses = _int_or_none(terms.get("annual_expenses_raw"))
    reserve = _int_or_none(terms.get("reserve_fund_raw"))
    net = _int_or_none(terms.get("net_cashflow_raw"))

    if rent is not None and rent >= 0:
        expenses = expenses if expenses is not None else 0
        reserve = reserve if reserve is not None else 0
        net = net if net is not None else max(0, rent - expenses - reserve)
        expense_ratio_pct: float | None = round(100 * expenses / rent, 2) if rent > 0 else None
        reserve_ratio_pct: float | None = round(100 * reserve / rent, 2) if rent > 0 else None
        basis = "dossier_terms"
    else:
        val_int = _int_or_none(valuation_raw)
        if val_int and val_int > 0 and yield_bps > 0:
            net = (val_int * yield_bps) // 10_000
            rent = (net * 100) // 80
            expenses = (rent * 15) // 100
            reserve = max(0, rent - net - expenses)
            expense_ratio_pct = 15
            reserve_ratio_pct = 5
            basis = "estimated_from_yield"
        else:
            rent = expenses = reserve = net = None
            expense_ratio_pct = None
            reserve_ratio_pct = None
            basis = "unavailable"

    return {
        "basis": basis,
        "expected_yield_bps": yield_bps,
        "annual_rent_raw": str(rent) if rent is not None else "",
        "annual_expenses_raw": str(expenses) if expenses is not None else "",
        "reserve_fund_raw": str(reserve) if reserve is not None else "",
        "net_cashflow_raw": str(net) if net is not None else "",
        "expense_ratio_pct": expense_ratio_pct,
        "reserve_ratio_pct": reserve_ratio_pct,
        "actual_ledger_available": False,
    }


def _sig_entry(sig: DocumentSignature, db: Session, *, public: bool = False) -> dict[str, Any]:
    signer = None if public or not sig.signer_user_id else db.get(User, sig.signer_user_id)
    return {
        "purpose": sig.purpose,
        "signer_address": sig.signer_address,
        "signer_name": signer.display_name if signer else None,
        "status": sig.status,
        "signed_via": sig.signed_via,
        "tx_hash": sig.tx_hash,
        "digest": sig.digest,
        "document_hash": sig.document_hash,
        "created_at": _iso(sig.created_at),
    }


def _legal_signatures(row: RealEstate, db: Session, *, public: bool = False) -> dict[str, Any]:
    rows = (
        db.query(DocumentSignature)
        .filter(
            DocumentSignature.real_estate_id == row.id,
            DocumentSignature.purpose.in_([eip712.PURPOSE_ISSUER, eip712.PURPOSE_COMPLIANCE]),
            DocumentSignature.status.in_(["verified", "onchain", "used"]),
        )
        .order_by(DocumentSignature.id.desc())
        .all()
    )
    issuer_row = next((r for r in rows if r.purpose == eip712.PURPOSE_ISSUER), None)
    comp_row = next((r for r in rows if r.purpose == eip712.PURPOSE_COMPLIANCE), None)
    deed = current_deed(row, db)
    registry = load_deployments().get("DocumentRegistry") or None
    onchain_deed = None
    if deed is not None and row.token_address and registry:
        try:
            onchain_deed = document_signatures(row, deed, db)
            if onchain_deed.get("registry"):
                registry = onchain_deed["registry"]
        except Exception as exc:  # noqa: BLE001
            log.debug("document_signatures read skipped: %s", exc)

    issuer_info = _sig_entry(issuer_row, db, public=public) if issuer_row else None
    comp_info = _sig_entry(comp_row, db, public=public) if comp_row else None
    if onchain_deed:
        if issuer_info is None and onchain_deed.get("issuer"):
            issuer_info = {"purpose": eip712.PURPOSE_ISSUER, **onchain_deed["issuer"], "status": "onchain"}
        if comp_info is None and onchain_deed.get("compliance"):
            comp_info = {"purpose": eip712.PURPOSE_COMPLIANCE, **onchain_deed["compliance"], "status": "onchain"}

    return {
        "registry": registry,
        "deed_id": deed.id if deed else None,
        "deed_cid": deed.cid if deed else None,
        "complete": bool(issuer_info and comp_info),
        "issuer": issuer_info,
        "compliance": comp_info,
    }


def _investor_eligibility(
    db: Session,
    user: User,
    offering: Offering | None,
    legacy_sale: PrimarySaleRow | None,
    foreign_only: bool,
    row: RealEstate,
    sold_tokens: int = 0,
) -> dict[str, Any]:
    if user.role_label != "investor":
        return {
            "is_investor": False,
            "role": user.role_label,
            "verified": False,
            "kyc_status": None,
            "tier": 0,
            "residency_country": None,
            "foreign": None,
            "limit_tokens": 0,
            "subscribed_tokens": 0,
            "remaining_tokens": 0,
            "balance_raw": "0",
            "can_subscribe": False,
            "warnings": [],
        }

    prof = db.query(InvestorProfile).filter(InvestorProfile.user_id == user.id).one_or_none()
    kyc_status = prof.kyc_status if prof else "none"
    tier = int(prof.tier or 0) if prof else 0
    residency = _normalize_country(prof.residency_country if prof else None)
    foreign: bool | None = None if residency is None else (residency != wf.VIETNAM)
    verified = kyc_status == "approved"
    expired = (kyc_status == "expired") or bool(
        prof and prof.kyc_expires_at is not None and _utc_naive(prof.kyc_expires_at) <= datetime.now(timezone.utc).replace(tzinfo=None)
    )
    identity = prof.onchain_identity if prof else None

    if user.address and onchainid.available():
        try:
            st = onchainid.status(user.address)
            if st.get("identity") or st.get("verified"):
                identity = st.get("identity") or identity
                verified = bool(st.get("verified"))
                if "tier" in st and st["tier"] is not None:
                    tier = int(st["tier"])
                residency = _normalize_country(st.get("country"))
                foreign = None if residency is None else (residency != wf.VIETNAM)
        except Exception as exc:  # noqa: BLE001
            log.debug("onchainid status skipped: %s", exc)

    limit_tokens = 0
    if offering is not None:
        if tier >= 2:
            limit_tokens = int(offering.tier2_max_tokens or 0)
        elif tier == 1:
            limit_tokens = int(offering.tier1_max_tokens or 0)

    warnings: list[dict[str, str]] = []
    if expired:
        warnings.append(
            {
                "code": "kyc_expired",
                "severity": "error",
                "message": tr(
                    "Hồ sơ KYC của bạn đã hết hạn. Vui lòng xác minh lại trước khi mua.",
                    "Your KYC verification has expired. Please renew it before investing.",
                ),
            }
        )
    elif not verified or tier < 1:
        warnings.append(
            {
                "code": "kyc_not_verified",
                "severity": "error",
                "message": tr(
                    "Tài khoản của bạn chưa hoàn tất KYC hoặc chưa có hồ sơ định danh số hợp lệ.",
                    "Your account has not completed KYC verification or lacks an active Digital Identity.",
                ),
            }
        )
    elif offering is not None and limit_tokens <= 0:
        warnings.append(
            {
                "code": "kyc_tier_insufficient",
                "severity": "error",
                "message": tr(
                    f"Hạng KYC {tier} chưa đủ điều kiện tham gia đợt này (cần nâng hạng KYC).",
                    f"KYC Tier {tier} is not eligible for this offering (a tier upgrade is required).",
                ),
            }
        )

    if residency is None:
        warnings.append(
            {
                "code": "residency_claim_missing",
                "severity": "error" if foreign_only else "warning",
                "message": (
                    tr(
                        "Đợt chào bán chỉ dành cho NĐT nước ngoài và yêu cầu xác nhận thông tin cư trú, nhưng hồ sơ của bạn chưa có thông tin này.",
                        "This Foreign Investors Only offering requires verified residency status, which is missing from your profile.",
                    )
                    if foreign_only
                    else tr(
                        "Hồ sơ định danh số của bạn chưa có thông tin cư trú; bạn nên bổ sung để đủ điều kiện tham gia mọi đợt chào bán.",
                        "Your Digital Identity does not include residency information yet; please update it to qualify for all offerings.",
                    )
                ),
            }
        )
    elif foreign_only and (foreign is False or residency == wf.VIETNAM):
        warnings.append(
            {
                "code": "nq05_foreign_only",
                "severity": "error",
                "message": tr(
                    "Tài sản/đợt chào bán này chỉ dành cho NĐT nước ngoài.",
                    "This property/offering is restricted to Foreign Investors Only.",
                ),
            }
        )

    subscribed_tokens = 0
    position = None
    if offering is not None and offering.chain_offering_id is not None and user.address:
        try:
            _ident, _approved_wallets, all_wallets, _wallet_meta = offering_api._user_identity_and_wallets(db, user)
            identity = identity or _ident
            position = offering_svc.position(offering, user.address)
            subscribed_tokens = offering_svc.identity_subscribed(
                offering,
                user.address,
                identity=identity,
                wallets=all_wallets,
            )
        except Exception as exc:  # noqa: BLE001
            log.debug("offering position read skipped: %s", exc)

    balance_raw = "0"
    if row.token_address and user.address and load_deployments():
        try:
            bal = asset_token(row.token_address).functions.balanceOf(Web3.to_checksum_address(user.address)).call()
            balance_raw = str(int(bal))
        except Exception as exc:  # noqa: BLE001
            log.debug("balanceOf read skipped: %s", exc)

    remaining_tokens = max(0, limit_tokens - subscribed_tokens) if offering is not None else 0
    if offering is not None and limit_tokens > 0 and remaining_tokens <= 0 and not any(w["severity"] == "error" for w in warnings):
        warnings.append(
            {
                "code": "kyc_limit_reached",
                "severity": "error",
                "message": tr(
                    "Bạn đã sử dụng hết hạn mức mua theo hạng KYC cho đợt chào bán này.",
                    "You have reached your KYC tier purchase limit for this offering.",
                ),
            }
        )
    sale_open = bool(offering is not None and offering.state == "open")
    sold_out = bool(offering is not None and offering.hard_cap_tokens > 0 and sold_tokens >= offering.hard_cap_tokens)
    has_blocking_error = any(w["severity"] == "error" for w in warnings)

    return {
        "is_investor": True,
        "role": user.role_label,
        "verified": verified and not expired,
        "kyc_status": kyc_status,
        "tier": tier,
        "residency_country": residency,
        "foreign": foreign,
        "onchain_identity": identity,
        "limit_tokens": limit_tokens,
        "subscribed_tokens": subscribed_tokens,
        "remaining_tokens": remaining_tokens,
        "position": position,
        "balance_raw": balance_raw,
        "can_subscribe": sale_open and not sold_out and not has_blocking_error,
        "warnings": warnings,
    }


def _photos_for_asset(
    asset_id: int,
    dossier: AssetDossier | None,
    prop_docs: list[PropertyDocument],
    *,
    authenticated: bool = False,
) -> list[dict[str, Any]]:
    prefix = f"/assets/{asset_id}/media" if authenticated else f"/public/assets/{asset_id}/media"
    photos: list[dict[str, Any]] = []
    if dossier is not None:
        for doc in dossier.documents or []:
            if doc.kind == "photo" and _clean_image_mime(doc.content_type or "image/jpeg"):
                photos.append(
                    {
                        "id": doc.id,
                        "filename": doc.filename,
                        "cid": doc.cid,
                        "sha256": doc.sha256,
                        "content_type": doc.content_type,
                        "url": f"{prefix}/{doc.cid}",
                    }
                )
    for doc in prop_docs:
        if _clean_image_mime(doc.content_type) and (doc.doc_type or "") != "legal_deed":
            if not any(p["cid"] == doc.cid for p in photos):
                photos.append(
                    {
                        "id": doc.id,
                        "filename": doc.filename,
                        "cid": doc.cid,
                        "sha256": doc.sha256,
                        "content_type": doc.content_type,
                        "url": f"{prefix}/{doc.cid}",
                    }
                )
    return photos


def _documents_block(
    row: RealEstate,
    dossier: AssetDossier | None,
    prop_docs: list[PropertyDocument],
    chain_verif: dict[str, Any],
    sigs: dict[str, Any],
    *,
    public: bool = False,
    include_sensitive: bool = False,
) -> dict[str, Any]:
    verif_by_cid = {d.get("cid"): d for d in (chain_verif.get("documents") or []) if d.get("cid")}
    items: list[dict[str, Any]] = []

    for doc in prop_docs:
        if (doc.content_type or "").startswith("image/") and (doc.doc_type or "") != "legal_deed":
            continue
        checked = verif_by_cid.get(doc.cid) or {}
        category = "prospectus" if doc.doc_type == "legal_deed" else "supporting"
        items.append(
            {
                "id": f"prop-{doc.id}",
                "source": "property_document",
                "category": category,
                "filename": doc.filename,
                "cid": doc.cid,
                "sha256": doc.sha256,
                "size_bytes": doc.size_bytes,
                "content_type": doc.content_type,
                "doc_type": doc.doc_type or "supporting",
                "onchain_status": checked.get("status") or ("hash_recorded" if row.metadata_sha256 else "unavailable"),
                "downloadable": bool(doc.cid) and not public,
            }
        )

    if dossier is not None:
        for doc in dossier.documents or []:
            if doc.kind == "photo":
                continue
            is_sensitive_doc = doc.kind in ("certificate", "legal")
            category = "inspection" if doc.kind == "inspection" else ("legal" if is_sensitive_doc else "supporting")
            if is_sensitive_doc and not include_sensitive:
                safe_name = (
                    tr("Bản scan Giấy chứng nhận (đã ẩn tệp gốc)", "Property certificate scan (original file hidden)")
                    if doc.kind == "certificate"
                    else tr("Tài liệu pháp lý chủ sở hữu (đã ẩn tệp gốc)", "Owner legal documents (original file hidden)")
                )
                items.append(
                    {
                        "id": f"dossier-{doc.id}",
                        "source": "dossier_document",
                        "category": category,
                        "filename": safe_name,
                        "cid": "",
                        "sha256": doc.sha256,
                        "size_bytes": 0,
                        "content_type": "application/sha256",
                        "doc_type": doc.kind,
                        "onchain_status": "hash_recorded" if doc.sha256 else "unavailable",
                        "downloadable": False,
                    }
                )
            else:
                items.append(
                    {
                        "id": f"dossier-{doc.id}",
                        "source": "dossier_document",
                        "category": category,
                        "filename": doc.filename,
                        "cid": doc.cid,
                        "sha256": doc.sha256,
                        "size_bytes": doc.size_bytes,
                        "content_type": doc.content_type,
                        "doc_type": doc.kind,
                        "onchain_status": "hash_recorded" if doc.sha256 else "unavailable",
                        "downloadable": False,
                    }
                )
        spv = dossier.spv
        if spv is not None:
            for key, label, digest in (
                ("spv_charter", tr("Điều lệ pháp nhân sở hữu tài sản (SPV)", "Asset Entity (SPV) charter"), spv.charter_sha256),
                ("management_transfer", tr("Hợp đồng chuyển nhượng / quản lý tài sản", "Property transfer & management agreement"), spv.transfer_contract_sha256),
                ("spv_certificate", tr("Giấy chứng nhận đứng tên pháp nhân sở hữu (SPV)", "Property certificate held by Asset Entity (SPV)"), spv.spv_certificate_sha256),
            ):
                if digest:
                    items.append(
                        {
                            "id": f"spv-{key}",
                            "source": "spv_hash",
                            "category": key,
                            "filename": label,
                            "cid": "",
                            "sha256": digest,
                            "size_bytes": 0,
                            "content_type": "application/sha256",
                            "doc_type": key,
                            "onchain_status": "hash_recorded",
                            "downloadable": False,
                        }
                    )

    return {
        "items": items,
        "onchain_verification": {
            "status": chain_verif.get("status", "unavailable"),
            "metadata_cid": chain_verif.get("metadata_cid") or row.metadata_cid or "",
            "onchain_uri": chain_verif.get("onchain_uri") or row.metadata_uri or "",
            "onchain_sha256": chain_verif.get("onchain_sha256") or row.metadata_sha256 or "",
            "computed_sha256": chain_verif.get("computed_sha256"),
            "registry": sigs.get("registry"),
        },
    }


def _valuation_block(
    db: Session,
    row: RealEstate,
    dossier: AssetDossier | None,
    chain_data: dict[str, Any],
) -> dict[str, Any]:
    latest_ai = (
        db.query(AiValuation)
        .filter(AiValuation.real_estate_id == row.id)
        .order_by(AiValuation.id.desc())
        .first()
    )
    appraisal_rows = (
        db.query(Appraisal)
        .filter(Appraisal.real_estate_id == row.id)
        .order_by(Appraisal.id.desc())
        .all()
    )

    valuation_raw = (
        chain_data.get("token_valuation_raw")
        or (dossier.valuation_raw if dossier else "")
        or row.valuation
        or ""
    )

    ai_est = latest_ai.estimate_usdc if latest_ai else (dossier.ai_valuation_raw if dossier else "")
    ai_block = None
    if latest_ai is not None or ai_est:
        val_int = _int_or_none(valuation_raw)
        ai_int = _int_or_none(ai_est)
        dev_pct = round(((val_int - ai_int) / ai_int) * 100, 2) if (val_int and ai_int) else None
        ai_block = {
            "estimate_usdc": str(ai_est or ""),
            "low_usdc": latest_ai.low_usdc if latest_ai else "",
            "high_usdc": latest_ai.high_usdc if latest_ai else "",
            "model_version": latest_ai.model_version if latest_ai else None,
            "model_hash": latest_ai.model_hash if latest_ai else None,
            "deviation_pct": dev_pct,
        }

    reports: list[dict[str, Any]] = []
    seen_sigs: set[str] = set()
    for a in appraisal_rows:
        seen_sigs.add((a.signature or "").lower())
        a_val = _int_or_none(a.value_usdc)
        ai_low = _int_or_none(a.ai_low_usdc)
        ai_high = _int_or_none(a.ai_high_usdc)
        reports.append(
            {
                "appraiser": a.appraiser,
                "appraiser_label": val_oracle.lab_label(a.appraiser),
                "value_usdc": a.value_usdc,
                "report_hash": a.report_hash,
                "report_cid": a.report_cid,
                "valid_until": (
                    datetime.fromtimestamp(a.valid_until, timezone.utc).replace(tzinfo=None).isoformat() + "Z"
                    if a.valid_until
                    else None
                ),
                "status": a.status,
                "signed": bool(a.signature),
                "outside_ai_range": bool(
                    a_val is not None
                    and ai_low is not None
                    and ai_high is not None
                    and not (ai_low <= a_val <= ai_high)
                ),
                "relay_tx": a.relay_tx,
            }
        )

    for raw_a in (dossier.appraisals_json if dossier else []) or []:
        sig_key = (raw_a.get("signature") or "").lower()
        if sig_key and sig_key in seen_sigs:
            continue
        reports.append(
            {
                "appraiser": raw_a.get("appraiser") or "",
                "appraiser_label": val_oracle.lab_label(raw_a.get("appraiser") or ""),
                "value_usdc": str(raw_a.get("value_raw") or ""),
                "report_hash": raw_a.get("report_sha256") or "",
                "report_cid": "",
                "valid_until": raw_a.get("valid_until"),
                "status": "signed_dossier",
                "signed": bool(raw_a.get("signature")),
                "outside_ai_range": False,
                "relay_tx": None,
            }
        )

    return {
        "current_usdc": valuation_raw,
        "valid_until": _iso(dossier.valuation_valid_until) if dossier else None,
        "onchain": chain_data.get("oracle_latest"),
        "ai": ai_block,
        "reports": reports,
        "history": chain_data.get("oracle_history") or [],
    }


def _governance_block(db: Session, row: RealEstate) -> dict[str, Any]:
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.real_estate_id == row.id).one_or_none()
    if ga is None:
        return {
            "enabled": False,
            "governor_address": None,
            "timelock_address": None,
            "record_address": None,
            "open_proposals": [],
            "executed_decisions": [],
        }
    proposals = (
        db.query(GovernanceProposal)
        .filter(GovernanceProposal.real_estate_id == row.id)
        .order_by(GovernanceProposal.id.desc())
        .all()
    )
    open_list: list[dict[str, Any]] = []
    executed_list: list[dict[str, Any]] = []
    for p in proposals:
        if str(p.proposal_id or "").startswith("motion:"):
            continue
        try:
            actions = json.loads(p.actions_json or "[]")
        except ValueError:
            actions = []
        item = {
            "id": p.id,
            "proposal_id": p.proposal_id,
            "description": p.description,
            "state": p.state,
            "for_votes": p.for_votes,
            "against_votes": p.against_votes,
            "abstain_votes": p.abstain_votes,
            "vote_start": p.vote_start,
            "vote_end": p.vote_end,
            "actions": actions,
            "execute_tx": p.execute_tx,
            "created_at": _iso(p.created_at),
        }
        if p.state == "Executed":
            executed_list.append(item)
        elif p.state in ("Pending", "Active", "Succeeded", "Queued"):
            open_list.append(item)
    return {
        "enabled": True,
        "governor_address": ga.governor_address,
        "timelock_address": ga.timelock_address,
        "record_address": ga.record_address,
        "open_proposals": open_list,
        "executed_decisions": executed_list,
    }


def _risks_block(foreign_only: bool, offering: Offering | None) -> dict[str, Any]:
    items = [
        {
            "code": "spv_legal_structure",
            "title": tr("Quyền lợi thông qua pháp nhân sở hữu tài sản (SPV)", "Ownership through Asset Entity (SPV)"),
            "detail": tr(
                "Token đại diện cho quyền lợi kinh tế và quyền biểu quyết gắn với bất động sản do pháp nhân sở hữu tài sản (SPV) đứng tên, không thay thế trực tiếp sổ đỏ cá nhân.",
                "Tokens represent economic rights and voting power linked to the property held by the Asset Entity (SPV), rather than direct individual land title.",
            ),
        },
        {
            "code": "liquidity_risk",
            "title": tr("Rủi ro thanh khoản thứ cấp", "Secondary market liquidity risk"),
            "detail": tr(
                "Giao dịch thứ cấp phụ thuộc nhu cầu thị trường và chỉ thực hiện được giữa các tài khoản đã hoàn tất xác minh KYC và hồ sơ định danh số.",
                "Secondary trading depends on market demand and is only permitted between accounts with verified KYC and Digital Identity.",
            ),
        },
        {
            "code": "valuation_rent_risk",
            "title": tr("Biến động định giá và công suất thuê", "Valuation and occupancy fluctuations"),
            "detail": tr(
                "Giá trị thị trường và dòng tiền cho thuê thực tế có thể biến động so với mức dự kiến ban đầu.",
                "Actual market valuation and rental cash flows may differ from initial projections.",
            ),
        },
    ]
    if offering is not None and offering.state in ("scheduled", "open", "paused"):
        items.append(
            {
                "code": "soft_cap_contingency",
                "title": tr("Rủi ro không đạt mục tiêu huy động tối thiểu", "Minimum funding target risk"),
                "detail": tr(
                    "Nếu tổng đăng ký không đạt mức tối thiểu khi kết thúc đợt chào bán, đợt phát hành sẽ bị hủy và hoàn trả 100% mUSDC cho nhà đầu tư.",
                    "If total subscriptions do not reach the minimum target by closing, the offering is cancelled and 100% of mUSDC deposits are refunded.",
                ),
            }
        )
    if foreign_only:
        items.append(
            {
                "code": "nq05_restriction",
                "title": tr("Giới hạn dành cho NĐT nước ngoài", "Foreign Investors Only restriction"),
                "detail": tr(
                    "Tài sản này chỉ dành cho NĐT nước ngoài: chỉ nhà đầu tư nước ngoài đã xác minh thông tin cư trú mới được đăng ký mua và nhận chuyển nhượng token.",
                    "This property is restricted to Foreign Investors Only: only verified non-Vietnamese residents may subscribe or receive token transfers.",
                ),
            }
        )
    return {
        "spv_interest_notice": tr(
            "Mỗi token là quyền lợi kinh tế gắn với bất động sản thực thông qua pháp nhân sở hữu tài sản (SPV) đứng tên Giấy chứng nhận.",
            "Each token represents an economic interest in the underlying property held by the Asset Entity (SPV).",
        ),
        "items": items,
    }


def _build_overview(
    db: Session,
    row: RealEstate,
    *,
    user: User | None,
    public: bool,
    dossier: AssetDossier | None = None,
    offering: Offering | None = None,
    legacy_sale: PrimarySaleRow | None = None,
) -> dict[str, Any]:
    if dossier is None:
        dossier = db.query(AssetDossier).filter(AssetDossier.real_estate_id == row.id).one_or_none()
    if offering is None:
        offering = _latest_offering(dossier)
    if legacy_sale is None:
        legacy_sale = db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id == row.id).one_or_none()
    prop_docs = (
        db.query(PropertyDocument)
        .filter(PropertyDocument.real_estate_id == row.id)
        .order_by(PropertyDocument.id.asc())
        .all()
    )

    include_sensitive = bool(
        not public
        and user is not None
        and (
            user.role_label in ("admin", "compliance")
            or (user.role_label == "issuer" and row.issuer_id == user.id)
        )
    )

    chain_data = _safe_chain_reads(row, offering, None if public else user, prop_docs)
    rules = chain_data["rules"]
    off_chain = chain_data["offering_chain"]

    terms = (dossier.terms_draft or {}) if dossier else {}
    foreign_only = _resolve_foreign_only(
        offering,
        terms,
        rules.get("foreign_only") if rules is not None else None,
    )
    price_raw = (
        offering.price_raw
        if offering is not None
        else (legacy_sale.price_per_token if legacy_sale is not None else str(terms.get("price_raw") or wf.DEFAULT_PRICE_RAW))
    )
    soft_cap = offering.soft_cap_tokens if offering is not None else int(terms.get("soft_cap_tokens") or 0)
    hard_cap = offering.hard_cap_tokens if offering is not None else int(terms.get("hard_cap_tokens") or 0)
    min_buy = offering.min_purchase_tokens if offering is not None else int(terms.get("min_purchase_tokens") or 1)
    sold_tokens = int(off_chain.get("sold_tokens") or 0)
    progress_pct = round(100 * sold_tokens / hard_cap, 2) if hard_cap > 0 else 0.0
    max_supply = int(dossier.max_supply_tokens or 0) if dossier else 0
    retained_tokens = offering.retained_tokens if offering is not None else int(terms.get("retained_tokens") or 0)
    retained_pct = round(100 * retained_tokens / max_supply, 2) if max_supply > 0 else 0.0
    lockup_days = offering.retained_lockup_days if offering is not None else int(terms.get("retained_lockup_days") or 0)
    fee_bps = offering.fee_bps if offering is not None else int(terms.get("fee_bps") or 0)
    offering_value_raw = str(hard_cap * int(price_raw)) if hard_cap > 0 and _int_or_none(price_raw) else ""

    display_status = _with_property_status(
            _display_status(row, dossier, offering, legacy_sale), _property_status(db, row), dossier
        )
    photos = _photos_for_asset(
        row.id,
        dossier,
        prop_docs,
        authenticated=not public and not _is_announced(row, dossier, offering, legacy_sale),
    )
    sigs = _legal_signatures(row, db, public=public)
    val_block = _valuation_block(db, row, dossier, chain_data)
    financials = _planned_financials(dossier, val_block["current_usdc"])

    # Checklist: always return all 6 compliance items in canonical order (hide internal notes on public views)
    raw_checklist = (dossier.legal_checklist or {}) if dossier else {}
    checklist = [
        {
            "key": k,
            "passed": bool((raw_checklist.get(k) or {}).get("passed", False)),
            "note": "" if public else (raw_checklist.get(k) or {}).get("note", ""),
        }
        for k in wf.LEGAL_CHECKLIST
    ]

    spv_block = None
    if dossier and dossier.spv:
        spv = dossier.spv
        spv_block = {
            "name": spv.name,
            "enterprise_code": spv.enterprise_code,
            "registered_address": spv.registered_address,
            "status": spv.status,
            "charter_capital_raw": spv.charter_capital_raw,
            "charter_sha256": spv.charter_sha256,
            "transfer_contract_sha256": spv.transfer_contract_sha256,
            "spv_certificate_sha256": spv.spv_certificate_sha256,
        }
        if include_sensitive:
            spv_block["wallet_address"] = spv.wallet_address
            spv_block["representative_name"] = spv.representative_name

    cert_no = dossier.certificate_no if dossier else ""
    cert_issue_no = dossier.certificate_issue_no if dossier else ""
    masked_cert_no = mask_sensitive_number(cert_no)
    masked_issue_no = mask_sensitive_number(cert_issue_no)
    legal_summary = "" if public else _mask_legal_summary(row.legal_status, cert_no, cert_issue_no)

    active_listings = (
        db.query(MarketListing)
        .filter(MarketListing.real_estate_id == row.id, MarketListing.active.is_(True))
        .count()
    )

    payload: dict[str, Any] = {
        "id": row.id,
        "symbol": row.symbol,
        "token_address": row.token_address,
        "dossier_id": dossier.id if dossier else None,
        "offering_id": offering.id if offering else None,
        "foreign_only": foreign_only,
        "header": {
            "title": row.title,
            "subtype": dossier.subtype if (dossier and dossier.subtype) else row.subtype,
            "address": dossier.address if (dossier and dossier.address) else row.location,
            "province": dossier.province if dossier else "",
            "commune": dossier.commune if dossier else "",
            "area_m2": dossier.area_m2 if (dossier and dossier.area_m2 is not None) else row.area_m2,
            "land_area_m2": dossier.land_area_m2 if dossier else None,
            "floor_area_m2": dossier.floor_area_m2 if dossier else None,
            "year_built": dossier.year_built if dossier else None,
            "floors": dossier.floors if dossier else None,
            "condition": dossier.condition if dossier else "",
            "description": dossier.description if (dossier and dossier.description) else row.description,
            "display_status": display_status,
            "dossier_state": dossier.state if dossier else None,
            "offering_state": offering.state if offering else None,
            "foreign_only": foreign_only,
            "photos": photos,
        },
        "action": {
            "offering_id": offering.id if offering else None,
            "offering_state": offering.state if offering else ("open" if (legacy_sale and legacy_sale.open) else None),
            "price_raw": price_raw,
            "min_purchase_tokens": min_buy,
            "tier1_max_tokens": offering.tier1_max_tokens if offering else int(terms.get("tier1_max_tokens") or 0),
            "tier2_max_tokens": offering.tier2_max_tokens if offering else int(terms.get("tier2_max_tokens") or 0),
            "soft_cap_tokens": soft_cap,
            "hard_cap_tokens": hard_cap,
            "sold_tokens": sold_tokens,
            "investor_count": int(off_chain.get("investor_count") or 0),
            "progress_pct": progress_pct,
            "soft_cap_reached": sold_tokens >= soft_cap if soft_cap > 0 else False,
            "opens_at": _iso(offering.opens_at) if offering else None,
            "closes_at": _iso(offering.closes_at) if offering else None,
            "legacy_sale_open": bool(legacy_sale and legacy_sale.open),
        },
        "investment": {
            "valuation_raw": val_block["current_usdc"],
            "offering_value_raw": offering_value_raw,
            "max_supply_tokens": max_supply,
            "total_supply_raw": chain_data.get("total_supply_raw"),
            "expected_yield_bps": dossier.expected_yield_bps if dossier else 0,
            "fee_bps": fee_bps,
            "retained_tokens": retained_tokens,
            "retained_pct": retained_pct,
            "retained_lockup_days": lockup_days,
            "token_lockup_seconds": rules.get("lockup_seconds") if rules else None,
            "foreign_cap_bps": rules.get("foreign_cap_bps") if rules else None,
            "max_holders": rules.get("max_holders") if rules else None,
        },
        "financials": financials,
        "legal": {
            "certificate": {
                "number_masked": masked_cert_no,
                "issue_no_masked": masked_issue_no,
                "sha256": dossier.certificate_sha256 if dossier else "",
                "parcel_no": dossier.parcel_no if dossier else "",
                "map_sheet": dossier.map_sheet if dossier else "",
                "land_purpose": dossier.land_purpose if dossier else "",
                "land_term": dossier.land_term if dossier else "",
                "ownership_form": dossier.ownership_form if dossier else "",
                "legal_status_summary": legal_summary,
            },
            "spv": spv_block,
            "checklist": checklist,
            "signatures": sigs,
        },
        "valuation": val_block,
        "documents": _documents_block(
            row,
            dossier,
            prop_docs,
            chain_data["verification"],
            sigs,
            public=public,
            include_sensitive=include_sensitive,
        ),
        "market": _market_after_sale(_market_block(db, row, dossier, active_listings), display_status),
        "governance": _governance_block(db, row),
        "risks": _risks_block(foreign_only, offering),
    }

    if not public and user is not None:
        payload["investor"] = _investor_eligibility(db, user, offering, legacy_sale, foreign_only, row, sold_tokens=sold_tokens)
        payload["rules"] = rules
    return payload


def _safe_sync_offerings(db: Session, user: User | None = None) -> None:
    if user is not None and user.role_label == "auditor":
        return
    if not load_deployments():
        return
    try:
        offering_svc.sync(db)
    except Exception as exc:  # noqa: BLE001
        log.debug("offering sync skipped: %s", exc)


@router.get("/assets/{asset_id}/overview")
def get_asset_overview(
    asset_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _safe_sync_offerings(db, user)
    row = db.get(RealEstate, asset_id)
    if row is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))
    dossier = db.query(AssetDossier).filter(AssetDossier.real_estate_id == row.id).one_or_none()
    offering = _latest_offering(dossier)
    legacy_sale = db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id == row.id).one_or_none()

    is_staff = user.role_label in ("admin", "compliance", "auditor", "appraiser", "property_manager")
    is_owner_issuer = user.role_label == "issuer" and row.issuer_id == user.id
    if not is_staff and not is_owner_issuer:
        if not _is_announced(row, dossier, offering, legacy_sale):
            raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))

    return _build_overview(
        db,
        row,
        user=user,
        public=False,
        dossier=dossier,
        offering=offering,
        legacy_sale=legacy_sale,
    )


@router.get("/public/assets")
def list_public_assets(status: str | None = None, db: Session = Depends(get_db)):
    _safe_sync_offerings(db)
    rows = (
        db.query(RealEstate)
        .filter(RealEstate.token_address.isnot(None))
        .order_by(RealEstate.id.desc())
        .all()
    )
    if not rows:
        return []

    asset_ids = [r.id for r in rows]
    dossiers = (
        db.query(AssetDossier)
        .options(joinedload(AssetDossier.offerings), joinedload(AssetDossier.documents))
        .filter(AssetDossier.real_estate_id.in_(asset_ids))
        .all()
    )
    dossier_by_asset = {d.real_estate_id: d for d in dossiers if d.real_estate_id is not None}
    legacy_by_asset = {
        s.real_estate_id: s
        for s in db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id.in_(asset_ids)).all()
    }
    prop_docs_by_asset: dict[int, list[PropertyDocument]] = {}
    for pd in (
        db.query(PropertyDocument)
        .filter(PropertyDocument.real_estate_id.in_(asset_ids))
        .order_by(PropertyDocument.id.asc())
        .all()
    ):
        prop_docs_by_asset.setdefault(pd.real_estate_id, []).append(pd)
    has_deployments = bool(load_deployments())

    items: list[dict[str, Any]] = []
    for row in rows:
        dossier = dossier_by_asset.get(row.id)
        offering = _latest_offering(dossier)
        legacy_sale = legacy_by_asset.get(row.id)
        if not _is_announced(row, dossier, offering, legacy_sale):
            continue
        display_status = _with_property_status(
            _display_status(row, dossier, offering, legacy_sale), _property_status(db, row), dossier
        )
        if status and display_status != status:
            continue

        terms = (dossier.terms_draft or {}) if dossier else {}
        onchain_foreign_only = False
        if row.token_address and has_deployments:
            try:
                onchain_foreign_only = bool(asset_token(row.token_address).functions.foreignOnly().call())
            except Exception as exc:  # noqa: BLE001
                log.debug("public list foreignOnly read skipped: %s", exc)
        foreign_only = _resolve_foreign_only(offering, terms, onchain_foreign_only)

        price_raw = (
            offering.price_raw
            if offering is not None
            else (legacy_sale.price_per_token if legacy_sale is not None else str(terms.get("price_raw") or wf.DEFAULT_PRICE_RAW))
        )
        hard_cap = offering.hard_cap_tokens if offering is not None else int(terms.get("hard_cap_tokens") or 0)
        soft_cap = offering.soft_cap_tokens if offering is not None else int(terms.get("soft_cap_tokens") or 0)

        sold_tokens = 0
        if offering is not None and offering.chain_offering_id is not None:
            try:
                sold_tokens = int(offering_svc.chain_view(offering).get("sold_tokens") or 0)
            except Exception:  # noqa: BLE001
                sold_tokens = 0
        progress_pct = round(100 * sold_tokens / hard_cap, 2) if hard_cap > 0 else 0.0

        prop_docs = prop_docs_by_asset.get(row.id, [])
        photos = _photos_for_asset(row.id, dossier, prop_docs, authenticated=False)

        items.append(
            {
                "id": row.id,
                "symbol": row.symbol,
                "title": row.title,
                "subtype": dossier.subtype if (dossier and dossier.subtype) else row.subtype,
                "location": dossier.address if (dossier and dossier.address) else row.location,
                "province": dossier.province if dossier else "",
                "area_m2": dossier.area_m2 if (dossier and dossier.area_m2 is not None) else row.area_m2,
                "price_raw": price_raw,
                "expected_yield_bps": dossier.expected_yield_bps if dossier else 0,
                "soft_cap_tokens": soft_cap,
                "hard_cap_tokens": hard_cap,
                "sold_tokens": sold_tokens,
                "progress_pct": progress_pct,
                "display_status": display_status,
                "foreign_only": foreign_only,
                "closes_at": _iso(offering.closes_at) if offering else None,
                "cover_photo": photos[0] if photos else None,
            }
        )
    return items


@router.get("/public/assets/{asset_id}")
def get_public_asset_detail(asset_id: int, db: Session = Depends(get_db)):
    _safe_sync_offerings(db)
    row = db.get(RealEstate, asset_id)
    if row is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản công khai.", "Public property not found."))
    dossier = db.query(AssetDossier).filter(AssetDossier.real_estate_id == row.id).one_or_none()
    offering = _latest_offering(dossier)
    legacy_sale = db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id == row.id).one_or_none()
    if not _is_announced(row, dossier, offering, legacy_sale):
        raise HTTPException(status_code=404, detail=tr("Tài sản chưa được công bố công khai.", "This property is not publicly available yet."))
    return _build_overview(
        db,
        row,
        user=None,
        public=True,
        dossier=dossier,
        offering=offering,
        legacy_sale=legacy_sale,
    )


def _serve_asset_media(db: Session, row: RealEstate, dossier: AssetDossier | None, cid: str) -> Response:
    media_type: str | None = None
    if dossier is not None:
        photo_doc = (
            db.query(DossierDocument)
            .filter(
                DossierDocument.dossier_id == dossier.id,
                DossierDocument.kind == "photo",
                DossierDocument.cid == cid,
            )
            .first()
        )
        if photo_doc is not None:
            media_type = _clean_image_mime(photo_doc.content_type or "image/jpeg")

    if not media_type:
        prop_img = (
            db.query(PropertyDocument)
            .filter(
                PropertyDocument.real_estate_id == row.id,
                PropertyDocument.cid == cid,
                PropertyDocument.doc_type != "legal_deed",
            )
            .first()
        )
        if prop_img is not None:
            media_type = _clean_image_mime(prop_img.content_type)

    if not media_type or cid.startswith("local-") or cid.startswith("meta-"):
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy hình ảnh tài sản.", "Property image not found."))

    try:
        data = ipfs.cat(cid)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=404,
            detail=tr("Hình ảnh hiện chưa khả dụng trong kho lưu trữ hồ sơ.", "Image is currently unavailable in document storage."),
        ) from exc

    return Response(
        content=data,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "public, max-age=300",
        },
    )


@router.get("/assets/{asset_id}/media/{cid}")
def get_asset_media(
    asset_id: int,
    cid: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.get(RealEstate, asset_id)
    if row is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản.", "Property not found."))
    dossier = db.query(AssetDossier).filter(AssetDossier.real_estate_id == row.id).one_or_none()
    offering = _latest_offering(dossier)
    legacy_sale = db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id == row.id).one_or_none()
    is_staff = user.role_label in ("admin", "compliance", "auditor", "appraiser", "property_manager")
    is_owner_issuer = user.role_label == "issuer" and row.issuer_id == user.id
    if not is_staff and not is_owner_issuer and not _is_announced(row, dossier, offering, legacy_sale):
        raise HTTPException(status_code=404, detail=tr("Tài sản chưa được công bố công khai.", "This property is not publicly available yet."))
    return _serve_asset_media(db, row, dossier, cid)


@router.get("/public/assets/{asset_id}/media/{cid}")
def get_public_asset_media(asset_id: int, cid: str, db: Session = Depends(get_db)):
    """Serve only raster image photos of an announced asset (never SVG, legal deeds, or drafts)."""
    row = db.get(RealEstate, asset_id)
    if row is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản.", "Property not found."))
    dossier = db.query(AssetDossier).filter(AssetDossier.real_estate_id == row.id).one_or_none()
    offering = _latest_offering(dossier)
    legacy_sale = db.query(PrimarySaleRow).filter(PrimarySaleRow.real_estate_id == row.id).one_or_none()
    if not _is_announced(row, dossier, offering, legacy_sale):
        raise HTTPException(status_code=404, detail=tr("Tài sản chưa được công bố công khai.", "This property is not publicly available yet."))
    return _serve_asset_media(db, row, dossier, cid)
