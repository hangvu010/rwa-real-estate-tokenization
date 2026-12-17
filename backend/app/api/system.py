"""Chain ↔ DB reconciliation. The chain is the source of truth; the SQLite rows
(sale and listing caches, metadata, valuation, KYC status) are caches or off-chain
records that can drift, e.g. after an Anvil restart without its state file or a
transaction sent outside the backend."""

from __future__ import annotations

import json
import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import AuditSign, KycApplication, MarketListing, PrimarySaleRow, RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import asset_token, contract, get_web3, load_deployments, rpc_url
from app.services.network import network_status

router = APIRouter(prefix="/system", tags=["system"])

CORE = ["IdentityRegistry", "AssetFactory", "MockUSDC", "Marketplace", "PrimarySale"]


def _has_code(w3: Web3, address: str | None) -> bool:
    if not address:
        return False
    try:
        return len(w3.eth.get_code(Web3.to_checksum_address(address))) > 0
    except Exception:
        return False


def _drift(kind: str, entity: str, db_value, chain_value, fixable: bool, **extra) -> dict:
    return {
        "type": kind,
        "entity": entity,
        "db_value": db_value,
        "onchain_value": chain_value,
        "fixable": fixable,
        **extra,
    }


# GET /sync-status must not occupy the API worker (or a SQLite lock) indefinitely:
# a lab with many tokenized assets issues hundreds of eth_calls. Live tests also
# used to hang because urlopen had no timeout while waiting on this endpoint.
SYNC_STATUS_BUDGET_SEC = 20.0
RECONCILE_BUDGET_SEC = 45.0


def inspect(db: Session, *, fix: bool = False, deadline: float | None = None) -> dict:
    s = get_settings()
    report: dict = {
        "status": "OFFLINE",
        "chain": s.chain,
        "rpc_url": rpc_url(),
        "chain_id": None,
        "expected_chain_id": s.chain_id,
        "rpc_connected": False,
        "block_number": None,
        "core_contracts": {},
        "drifts": [],
        "drift_count": 0,
        "fixed": 0,
        "checked_at": datetime.utcnow().isoformat() + "Z",
    }
    drifts: list[dict] = report["drifts"]

    def timed_out() -> bool:
        return deadline is not None and time.monotonic() >= deadline

    def mark_incomplete() -> None:
        if not any(d.get("type") == "inspect_incomplete" for d in drifts):
            drifts.append(_drift("inspect_incomplete", "sync-status", "complete", "timeout", False))
            report["error"] = "inspect_timeout"

    try:
        w3 = get_web3()
        report["chain_id"] = int(w3.eth.chain_id)
        report["block_number"] = int(w3.eth.block_number)
        report["rpc_connected"] = True
    except Exception as exc:  # noqa: BLE001
        report["error"] = str(exc)
        return report

    deps = load_deployments()
    for name in CORE:
        addr = deps.get(name)
        report["core_contracts"][name] = {"address": addr, "deployed": _has_code(w3, addr)}
    fixed = 0
    if s.chain_id is not None and int(s.chain_id) != report["chain_id"]:
        drifts.append(_drift("wrong_chain", "RPC", s.chain_id, report["chain_id"], False))
    if not all(c["deployed"] for c in report["core_contracts"].values()):
        report["status"] = "DRIFT_DETECTED"
        drifts.append(_drift("missing_core_contracts", "deployments", "deployed", "no bytecode", False))
        report["drift_count"] = len(drifts)
        return report

    # Snapshot rows, then drop the SQLite transaction so RPC work cannot hold a
    # database lock (the sync endpoints are sync functions in a threadpool).
    estates = [
        {
            "id": row.id,
            "title": row.title,
            "symbol": row.symbol,
            "token_address": row.token_address,
            "metadata_uri": row.metadata_uri or "",
            "metadata_sha256": row.metadata_sha256 or "",
            "valuation": row.valuation or "",
            "status": row.status,
        }
        for row in db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).order_by(RealEstate.id).all()
    ]
    sale_rows = [
        {
            "id": row.id,
            "real_estate_id": row.real_estate_id,
            "open": bool(row.open),
            "inventory": row.inventory,
            "price_per_token": row.price_per_token,
        }
        for row in db.query(PrimarySaleRow).all()
    ]
    sale_assets = {
        a.id: a
        for a in db.query(RealEstate).filter(RealEstate.id.in_({r["real_estate_id"] for r in sale_rows} or {0})).all()
    }
    sale_asset_snap = {
        a.id: {"symbol": a.symbol, "token_address": a.token_address}
        for a in sale_assets.values()
    }
    listing_rows = [
        {
            "id": row.id,
            "chain_id": row.chain_id,
            "active": bool(row.active),
            "remaining": row.remaining,
            "price_per_token": row.price_per_token,
        }
        for row in db.query(MarketListing).all()
    ]
    investors = [
        {"id": u.id, "address": u.address, "display_name": u.display_name, "username": u.username}
        for u in db.query(User).filter(User.role_label == "investor").order_by(User.id).all()
    ]
    latest_kyc: dict[int, str | None] = {}
    for user in investors:
        latest = (
            db.query(KycApplication)
            .filter(KycApplication.user_id == user["id"])
            .order_by(KycApplication.id.desc())
            .first()
        )
        latest_kyc[user["id"]] = latest.status if latest else None
    db.rollback()

    # 1. Tokens and their metadata / valuation.
    metadata_fixes: list[dict] = []
    valuation_fixes: list[tuple[int, str]] = []
    status_fixes: list[int] = []
    for row in estates:
        if timed_out():
            mark_incomplete()
            break
        label = f"{row['symbol']} — {row['title']}"
        if not _has_code(w3, row["token_address"]):
            drifts.append(_drift("missing_onchain_token", label, row["token_address"], "no bytecode", False, real_estate_id=row["id"]))
            continue
        token = asset_token(row["token_address"])
        uri = token.functions.metadataURI().call()
        digest = "0x" + bytes(token.functions.metadataHash().call()).hex()
        if row["metadata_uri"] != uri or row["metadata_sha256"].lower() != digest.lower():
            drifts.append(
                _drift("metadata_mismatch", label, {"uri": row["metadata_uri"] or None, "sha256": row["metadata_sha256"] or None},
                       {"uri": uri, "sha256": digest}, True, real_estate_id=row["id"])
            )
            if fix:
                metadata_fixes.append({"id": row["id"], "uri": uri, "digest": digest})
        try:
            value = int(token.functions.valuation().call())
        except Exception:
            value = None  # token deployed before valuation existed
        if value is not None and row["valuation"] != (str(value) if value else ""):
            drifts.append(_drift("valuation_mismatch", label, row["valuation"], str(value), True, real_estate_id=row["id"]))
            if fix:
                valuation_fixes.append((row["id"], str(value) if value else ""))
        if row["status"] != "tokenized":
            drifts.append(_drift("status_mismatch", label, row["status"], "tokenized", True, real_estate_id=row["id"]))
            if fix:
                status_fixes.append(row["id"])

    # 2. Primary sale cache.
    sale_fixes: list[dict] = []
    if not timed_out():
        sale = contract("PrimarySale")
        for row in sale_rows:
            if timed_out():
                mark_incomplete()
                break
            asset = sale_asset_snap.get(row["real_estate_id"])
            if not asset or not asset["token_address"] or not _has_code(w3, asset["token_address"]):
                continue
            seller, price, receiver, inventory, is_open = sale.functions.sales(
                Web3.to_checksum_address(asset["token_address"])
            ).call()
            db_v = {"open": row["open"], "inventory": row["inventory"], "price": row["price_per_token"]}
            ch_v = {"open": bool(is_open), "inventory": str(inventory), "price": str(price)}
            if db_v != ch_v:
                drifts.append(_drift("sale_cache_mismatch", f"Bán sơ cấp {asset['symbol']}", db_v, ch_v, True, real_estate_id=row["real_estate_id"]))
                if fix:
                    sale_fixes.append({
                        "id": row["id"],
                        "open": bool(is_open),
                        "inventory": str(inventory),
                        "price": str(price),
                        "seller": seller,
                        "receiver": receiver,
                    })
    else:
        mark_incomplete()

    # 3. Marketplace listing cache.
    listing_fixes: list[dict] = []
    if not timed_out():
        market = contract("Marketplace")
        for row in listing_rows:
            if timed_out():
                mark_incomplete()
                break
            try:
                seller, _asset, remaining, price, active, _fee = market.functions.listings(row["chain_id"]).call()
            except Exception:
                continue
            db_v = {"active": row["active"], "remaining": row["remaining"], "price": row["price_per_token"]}
            ch_v = {"active": bool(active), "remaining": str(remaining), "price": str(price)}
            if db_v != ch_v:
                drifts.append(_drift("listing_cache_mismatch", f"Lệnh niêm yết #{row['chain_id']}", db_v, ch_v, True))
                if fix:
                    listing_fixes.append({
                        "id": row["id"],
                        "active": bool(active),
                        "remaining": str(remaining),
                        "price": str(price),
                        "seller": seller,
                    })
    else:
        mark_incomplete()

    # 4. KYC: an approved application whose wallet is not whitelisted (or the reverse) is
    # reported only. Whitelisting is a compliance decision, never automatic.
    if not timed_out():
        registry = contract("IdentityRegistry")
        for user in investors:
            if timed_out():
                mark_incomplete()
                break
            latest_status = latest_kyc.get(user["id"])
            verified = bool(registry.functions.isVerified(Web3.to_checksum_address(user["address"])).call())
            if latest_status == "approved" and not verified:
                drifts.append(_drift("kyc_not_whitelisted", f"{user['display_name']} ({user['username']})", "approved", "not verified", False, user_id=user["id"]))
            if verified and latest_status in ("rejected", "removed"):
                drifts.append(_drift("whitelisted_without_kyc", f"{user['display_name']} ({user['username']})", latest_status, "verified", False, user_id=user["id"]))
    else:
        mark_incomplete()

    if fix and (metadata_fixes or valuation_fixes or status_fixes or sale_fixes or listing_fixes):
        for item in metadata_fixes:
            row = db.get(RealEstate, item["id"])
            if not row:
                continue
            row.metadata_uri = item["uri"]
            row.metadata_cid = item["uri"].removeprefix("ipfs://") if item["uri"].startswith("ipfs://") else ""
            row.metadata_sha256 = item["digest"]
            fixed += 1
        for eid, val in valuation_fixes:
            row = db.get(RealEstate, eid)
            if row is not None:
                row.valuation = val
                fixed += 1
        for eid in status_fixes:
            row = db.get(RealEstate, eid)
            if row is not None:
                row.status = "tokenized"
                fixed += 1
        for item in sale_fixes:
            row = db.get(PrimarySaleRow, item["id"])
            if not row:
                continue
            row.open = item["open"]
            row.inventory = item["inventory"]
            row.price_per_token = item["price"]
            row.seller_address = item["seller"]
            row.proceeds_receiver = item["receiver"]
            row.updated_at = datetime.utcnow()
            fixed += 1
        for item in listing_fixes:
            row = db.get(MarketListing, item["id"])
            if not row:
                continue
            row.active = item["active"]
            row.remaining = item["remaining"]
            row.price_per_token = item["price"]
            row.seller_address = item["seller"]
            row.updated_at = datetime.utcnow()
            fixed += 1
        db.commit()
    report["fixed"] = fixed
    remaining = [d for d in drifts if not (fix and d["fixable"])]
    report["drifts"] = remaining if fix else drifts
    report["drift_count"] = len(report["drifts"])
    report["status"] = "SYNCED" if not report["drifts"] else "DRIFT_DETECTED"
    return report


@router.get("/sync-status")
def sync_status(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return inspect(db, deadline=time.monotonic() + SYNC_STATUS_BUDGET_SEC)


@router.post("/reconcile")
def reconcile(
    user: User = Depends(require_role("admin", "compliance", "issuer")),
    db: Session = Depends(get_db),
):
    """Rewrite the DB caches from the chain. Never sends a transaction."""
    before = inspect(db, deadline=time.monotonic() + RECONCILE_BUDGET_SEC)
    if not before["rpc_connected"]:
        raise HTTPException(
            status_code=503,
            detail=tr("Không thể kết nối tới mạng hệ thống. Vui lòng thử lại sau.", "Unable to connect to the network node. Please try again later."),
        )
    after = inspect(db, fix=True, deadline=time.monotonic() + RECONCILE_BUDGET_SEC)
    db.add(
        AuditSign(
            user_id=user.id,
            role_label=user.role_label,
            action="reconcileChainDb",
            contract="off-chain",
            tx_hash="",
            payload=json.dumps(
                {"drifts_before": before["drift_count"], "fixed": after["fixed"], "remaining": after["drift_count"]}
            ),
        )
    )
    db.commit()
    return {"reconciled_records": after["fixed"], "before": before, "sync_report": inspect(db, deadline=time.monotonic() + SYNC_STATUS_BUDGET_SEC)}


@router.get("/audit")
def audit_log(
    limit: int = 200,
    _: User = Depends(require_role("admin", "compliance", "auditor")),
    db: Session = Depends(get_db),
):
    rows = db.query(AuditSign).order_by(AuditSign.id.desc()).limit(max(1, min(limit, 1000))).all()
    names = {u.id: u.username for u in db.query(User).all()}
    return [
        {
            "id": r.id,
            "user_id": r.user_id,
            "username": names.get(r.user_id),
            "role_label": r.role_label,
            "action": r.action,
            "contract": r.contract,
            "tx_hash": r.tx_hash,
            "payload": r.payload,
            "created_at": r.created_at.isoformat() + "Z" if r.created_at else None,
        }
        for r in rows
    ]


@router.get("/network")
def network(_: User = Depends(get_current_user)):
    """Read-only chain/network snapshot for the "Mạng" panel (any signed-in role)."""
    return network_status()
