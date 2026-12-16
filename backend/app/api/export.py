"""CSV exports (UTF-8 with BOM so Excel shows Vietnamese correctly)."""

from __future__ import annotations

import csv
import io
from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.i18n import tr
from app.models.db import (
    AmlAlert,
    AuditSign,
    DividendDistribution,
    DividendPayout,
    LinkedWallet,
    MarketListing,
    PrimarySaleRow,
    RealEstate,
    User,
    get_db,
)
from app.services.auth import get_current_user, require_role
from app.services.chain import asset_token, get_web3
from app.services.documents import content_disposition
from app.services.holders import holders_at, with_escrow_owners
from app.services.notify import user_by_address

router = APIRouter(prefix="/export", tags=["export"])


def _csv(name: str, header: list[str], rows: list[list]) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": content_disposition(f"{name}-{stamp}.csv")},
    )


def _dec(raw, decimals: int) -> str:
    """Raw units -> plain decimal for spreadsheets (dot separator, no grouping)."""
    if raw in (None, ""):
        return ""
    value = Decimal(int(raw)) / (Decimal(10) ** decimals)
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _iso(dt) -> str:
    return dt.isoformat() + "Z" if dt else ""


@router.get("/assets.csv")
def export_assets(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(RealEstate).order_by(RealEstate.id).all()
    out = [
        [r.id, r.title, r.symbol, r.subtype, r.location, r.area_m2 or "", r.status, r.token_address or "",
         _dec(r.valuation, 6) if r.valuation else "", r.metadata_uri, r.metadata_sha256, _iso(r.created_at)]
        for r in rows
        if r.token_address or r.issuer_id == user.id
    ]
    return _csv("assets", ["id", "title", "symbol", "type", "location", "area_m2", "status", "token_address",
                           "valuation_musdc", "metadata_uri", "metadata_sha256", "created_at"], out)


@router.get("/audit.csv")
def export_audit(_: User = Depends(require_role("admin", "compliance", "auditor")), db: Session = Depends(get_db)):
    names = {u.id: u.username for u in db.query(User).all()}
    rows = db.query(AuditSign).order_by(AuditSign.id).all()
    return _csv(
        "audit-log",
        ["id", "created_at", "username", "role", "action", "contract", "tx_hash", "payload"],
        [[r.id, _iso(r.created_at), names.get(r.user_id, ""), r.role_label, r.action, r.contract, r.tx_hash, r.payload]
         for r in rows],
    )


@router.get("/my-activity.csv")
def export_my_activity(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(AuditSign).filter(AuditSign.user_id == user.id).order_by(AuditSign.id).all()
    return _csv(
        f"activity-{user.username}",
        ["id", "created_at", "action", "contract", "tx_hash"],
        [[r.id, _iso(r.created_at), r.action, r.contract, r.tx_hash] for r in rows],
    )


@router.get("/sales.csv")
def export_sales(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    out = []
    for r in db.query(PrimarySaleRow).order_by(PrimarySaleRow.id).all():
        a = db.get(RealEstate, r.real_estate_id)
        out.append([r.id, a.symbol if a else "", a.title if a else "", r.seller_address,
                    _dec(r.price_per_token, 6), _dec(r.inventory, 18), "open" if r.open else "closed", r.tx_hash or ""])
    return _csv("primary-sales", ["id", "symbol", "title", "seller", "price_per_token_musdc", "inventory_tokens",
                                  "status", "tx_hash"], out)


@router.get("/listings.csv")
def export_listings(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    out = []
    for r in db.query(MarketListing).order_by(MarketListing.chain_id).all():
        a = db.get(RealEstate, r.real_estate_id)
        out.append([r.chain_id, a.symbol if a else "", r.seller_address, _dec(r.amount, 18), _dec(r.remaining, 18),
                    _dec(r.price_per_token, 6), "active" if r.active else "closed", r.list_tx_hash or ""])
    return _csv("market-listings", ["listing_id", "symbol", "seller", "amount_tokens", "remaining_tokens",
                                    "price_per_token_musdc", "status", "list_tx_hash"], out)


@router.get("/holders/{asset_id}.csv")
def export_holders(
    asset_id: int,
    _: User = Depends(require_role("admin", "issuer", "compliance", "auditor")),
    db: Session = Depends(get_db),
):
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))
    token = asset_token(row.token_address)
    block = int(get_web3().eth.block_number)
    balances = with_escrow_owners(holders_at(token, block), row.token_address, block)
    supply = sum(balances.values())
    out = []
    for addr, bal in sorted(balances.items(), key=lambda kv: -kv[1]):
        u = user_by_address(db, addr)
        frozen = bool(token.functions.isFrozen(Web3.to_checksum_address(addr)).call())
        out.append([addr, u.username if u else "", u.display_name if u else "", _dec(bal, 18),
                    f"{bal * 100 / supply:.4f}" if supply else "0", "yes" if frozen else "no", block])
    return _csv(f"holders-{row.symbol}", ["address", "username", "display_name", "balance_tokens", "share_pct",
                                          "frozen", "snapshot_block"], out)


@router.get("/dividends/{dist_id}.csv")
def export_dividend(
    dist_id: int,
    user: User = Depends(require_role("issuer", "admin", "compliance", "auditor")),
    db: Session = Depends(get_db),
):
    d = db.get(DividendDistribution, dist_id)
    if d is None or (user.role_label == "issuer" and d.distributed_by != user.id):
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đợt chia lợi nhuận.", "Dividend distribution not found."))
    names = {u.id: u.display_name for u in db.query(User).all()}
    rows = db.query(DividendPayout).filter(DividendPayout.distribution_id == d.id).order_by(DividendPayout.id).all()
    return _csv(
        f"dividend-{d.id}",
        ["payout_id", "period", "snapshot_block", "investor", "address", "balance_tokens", "share_pct",
         "amount_musdc", "status", "tx_hash"],
        [[r.id, d.period_label, d.snapshot_block, names.get(r.investor_id, ""), r.investor_address, _dec(r.balance, 18),
          f"{r.share_bps / 100:.2f}", _dec(r.amount, 6), r.status, r.tx_hash or ""] for r in rows],
    )


@router.get("/my-dividends.csv")
def export_my_dividends(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    addrs = [Web3.to_checksum_address(user.address)]
    linked = (
        db.query(LinkedWallet)
        .filter(LinkedWallet.user_id == user.id, LinkedWallet.status == "approved")
        .all()
    )
    for lw in linked:
        cs = Web3.to_checksum_address(lw.address)
        if cs not in addrs:
            addrs.append(cs)
    rows = (
        db.query(DividendPayout)
        .filter(DividendPayout.investor_address.in_(addrs))
        .order_by(DividendPayout.id)
        .all()
    )
    out = []
    for r in rows:
        d = db.get(DividendDistribution, r.distribution_id)
        a = db.get(RealEstate, d.real_estate_id) if d else None
        out.append([r.id, a.symbol if a else "", d.period_label if d else "", d.snapshot_block if d else "",
                    _dec(r.balance, 18), _dec(r.amount, 6), r.status, r.tx_hash or "", _iso(r.created_at)])
    return _csv(f"dividends-{user.username}", ["payout_id", "symbol", "period", "snapshot_block", "balance_tokens",
                                               "amount_musdc", "status", "tx_hash", "created_at"], out)


@router.get("/aml-alerts.csv")
def export_aml_alerts(_: User = Depends(require_role("compliance", "admin", "auditor")), db: Session = Depends(get_db)):
    rows = db.query(AmlAlert).order_by(AmlAlert.id).all()
    names = {u.address.lower(): u.username for u in db.query(User).all()}
    out = []
    for r in rows:
        out.append([
            r.id, r.status, f"{r.risk_score:.2f}", r.kind, r.wallet, names.get((r.wallet or "").lower(), ""),
            r.counterparty or "", r.real_estate_id or "", _dec(r.amount, 18) if r.amount else "",
            _dec(r.cost, 6) if r.cost else "",
            r.rule_flags, r.model_version, r.tx_hash, r.report_hash or "", r.anchor_tx_hash or "",
            _iso(r.created_at), r.note or "",
        ])
    return _csv(
        "aml-alerts",
        ["id", "status", "risk_score", "kind", "wallet", "username", "counterparty", "asset_id",
         "amount", "cost", "rule_flags", "model_version", "tx_hash", "report_hash", "anchor_tx_hash",
         "created_at", "note"],
        out,
    )
