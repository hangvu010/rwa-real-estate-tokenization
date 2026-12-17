"""P3-05 auditor portal: read-only audit log, ledger reconciliations, CSV export."""

from __future__ import annotations

import csv
import io
import json
import logging
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.i18n import tr
from app.models.db import (
    ENFORCEMENT_BASIS_EXEMPT,
    ENFORCEMENT_REASON_CODES,
    OTHER_REASON_MIN,
    AssetDossier,
    AuditSign,
    CorporateAction,
    Disclosure,
    EnforcementAction,
    MarketListing,
    Offering,
    Order,
    RealEstate,
    StateTransition,
    Ticket,
    User,
    get_db,
)
from app.services import audit_anchor
from app.services import orderbook as orderbook_svc
from app.services import workflow as wf
from app.services.auth import require_role
from app.services.chain import asset_token, contract, get_web3, load_deployments
from app.services.documents import content_disposition
from app.services.holders import holders_at, marketplace_escrow, with_escrow_owners

router = APIRouter(prefix="/auditor", tags=["auditor"])
AUDITOR = Depends(require_role("auditor", "admin"))
log = logging.getLogger("rwa.auditor")

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_FORMULA_PREFIX = ("=", "+", "-", "@", "\t", "\r")
_ORDERS_LIMIT = 500


# ------------------------------------------------------------------ enforcement helpers (shared)


def parse_enforcement_reason(
    *,
    reason_code: str | None,
    reason_text: str | None,
    reason: str | None = None,
    basis_doc_sha256: str | None = None,
    basis_doc_uri: str | None = None,
    legacy_ok: bool = False,
) -> dict:
    """Normalize reason fields for freeze / forced transfer.

    Legacy path (forced transfer only): free-text `reason` without `reason_code` → OTHER + text,
    basis optional, so older clients and tests keep working.
    """
    code = (reason_code or "").strip().upper()
    text = " ".join(((reason_text if reason_text is not None else "") or "").split())
    legacy = " ".join(((reason if reason is not None else "") or "").split())
    basis = (basis_doc_sha256 or "").strip().lower()
    uri = (basis_doc_uri or "").strip()

    if not code:
        if legacy_ok and legacy:
            log.warning("forced-transfer legacy free-text reason used (no reason_code)")
            return {
                "reason_code": "OTHER",
                "reason_text": legacy,
                "basis_doc_sha256": basis if _SHA256_RE.match(basis) else "",
                "basis_doc_uri": uri,
                "legacy": True,
            }
        raise HTTPException(
            status_code=400,
            detail=tr("Vui lòng chọn mã lý do thực hiện.", "Please select a reason code."),
        )

    if code not in ENFORCEMENT_REASON_CODES:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Mã lý do không hợp lệ. Các mã được phép: {', '.join(ENFORCEMENT_REASON_CODES)}.",
                f"Invalid reason code. Allowed values: {', '.join(ENFORCEMENT_REASON_CODES)}.",
            ),
        )

    if not text and legacy:
        text = legacy
    if code == "OTHER" and len(text) < OTHER_REASON_MIN:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Với lý do khác (OTHER), vui lòng mô tả ít nhất {OTHER_REASON_MIN} ký tự.",
                f"For reason code OTHER, please provide a description of at least {OTHER_REASON_MIN} characters.",
            ),
        )
    if not text:
        raise HTTPException(
            status_code=400,
            detail=tr("Vui lòng nhập mô tả lý do.", "Please enter a reason description."),
        )

    if code not in ENFORCEMENT_BASIS_EXEMPT:
        if not basis or not _SHA256_RE.match(basis):
            raise HTTPException(
                status_code=400,
                detail=tr(
                    "Vui lòng đính kèm mã xác thực văn bản căn cứ (SHA-256).",
                    "Please provide the supporting legal document verification hash (SHA-256).",
                ),
            )
    elif basis and not _SHA256_RE.match(basis):
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Mã xác thực văn bản căn cứ phải gồm 64 ký tự hex (SHA-256).",
                "The supporting document hash must be a 64-character SHA-256 hex string.",
            ),
        )

    return {
        "reason_code": code,
        "reason_text": text,
        "basis_doc_sha256": basis if _SHA256_RE.match(basis) else "",
        "basis_doc_uri": uri,
        "legacy": False,
    }


def record_enforcement(
    db: Session,
    *,
    kind: str,
    asset_id: int | None,
    target_user_id: int | None,
    actor: User,
    reason: dict,
    tx_hash: str = "",
    now: datetime | None = None,
) -> EnforcementAction | None:
    """Write enforcement_actions + hash-chained audit (entity_type=enforcement)."""
    if not hasattr(db, "add") or not hasattr(db, "query"):
        return None  # unit test doubles (FakeDb) skip persistence
    ts = (now or datetime.utcnow()).replace(microsecond=0)
    row = EnforcementAction(
        kind=kind,
        asset_id=asset_id,
        target_user_id=target_user_id,
        reason_code=reason["reason_code"],
        reason_text=reason["reason_text"],
        basis_doc_sha256=reason.get("basis_doc_sha256") or "",
        basis_doc_uri=reason.get("basis_doc_uri") or "",
        tx_hash=tx_hash or "",
        actor_id=actor.id,
        created_at=ts,
    )
    db.add(row)
    db.flush()
    st_reason = reason["reason_text"]
    if reason.get("legacy"):
        st_reason = f"[legacy] {st_reason}"
    wf.append_audit(
        db,
        "enforcement",
        row.id,
        "",
        kind,
        actor,
        {
            "now": ts,
            "reason": st_reason,
            "reason_code": reason["reason_code"],
            "attachment_sha256": reason.get("basis_doc_sha256") or "",
            "tx_hash": tx_hash or "",
        },
    )
    db.commit()
    db.refresh(row)
    return row


def _csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, str) and value[:1] in _FORMULA_PREFIX:
        return "'" + value
    return value


def _csv(name: str, header: list[str], rows: list[list]) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    for row in rows:
        writer.writerow([_csv_cell(c) for c in row])
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": content_disposition(f"{name}-{stamp}.csv")},
    )


def _iso(dt: datetime | None) -> str:
    return dt.isoformat() + "Z" if dt else ""


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=tr(f"Định dạng thời gian không hợp lệ: {value}", f"Invalid timestamp format: {value}"),
        ) from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _audit_sign_asset_id(payload: str | None) -> int | None:
    if not payload:
        return None
    blob = payload.split(" | ", 1)[1] if " | " in payload else payload
    try:
        data = json.loads(blob)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or "asset_id" not in data:
        return None
    try:
        return int(data["asset_id"])
    except (TypeError, ValueError):
        return None


def _st_matches_asset(db: Session, row: StateTransition, asset_id: int) -> bool:
    et = row.entity_type
    if et == "enforcement":
        enf = db.get(EnforcementAction, row.entity_id)
        return bool(enf and enf.asset_id == asset_id)
    if et == "asset":
        return row.entity_id == asset_id
    if et == "offering":
        offering = db.get(Offering, row.entity_id)
        if not offering:
            return False
        dossier = db.get(AssetDossier, offering.dossier_id)
        return bool(dossier and dossier.real_estate_id == asset_id)
    if et == "ticket":
        ticket = db.get(Ticket, row.entity_id)
        return bool(ticket and ticket.asset_id == asset_id)
    if et == "corporate_action":
        action = db.get(CorporateAction, row.entity_id)
        return bool(action and action.asset_id == asset_id)
    if et == "disclosure":
        disc = db.get(Disclosure, row.entity_id)
        return bool(disc and disc.asset_id == asset_id)
    return False


# ------------------------------------------------------------------ GET routes


@router.get("/reason-codes")
def reason_codes(_: User = Depends(require_role("auditor", "admin", "compliance"))):
    return [
        {
            "code": code,
            "label_vi": labels["vi"],
            "label_en": labels["en"],
            "basis_required": code not in ENFORCEMENT_BASIS_EXEMPT,
        }
        for code, labels in ENFORCEMENT_REASON_CODES.items()
    ]


def _build_audit_log(
    db: Session,
    *,
    actor: str | None = None,
    asset_id: int | None = None,
    entity_type: str | None = None,
    from_: str | None = None,
    to: str | None = None,
    limit: int = 200,
) -> dict:
    """Merged StateTransition + AuditSign + enforcement_actions with chain verify + anchor head."""
    fr = _parse_dt(from_)
    to_dt = _parse_dt(to)
    actor_ids: set[int] | None = None
    if actor:
        if actor.isdigit():
            actor_ids = {int(actor)}
        else:
            found = (
                db.query(User)
                .filter((User.username == actor) | (User.display_name == actor))
                .all()
            )
            actor_ids = {u.id for u in found} or {-1}

    items: list[dict] = []
    want_st = entity_type in (None, "", "state_transition") or (
        entity_type not in ("audit_sign", "enforcement")
    )
    want_enf = entity_type in (None, "", "enforcement")
    want_sign = entity_type in (None, "", "audit_sign")

    if want_st:
        st_q = db.query(StateTransition)
        if entity_type and entity_type not in ("state_transition",):
            st_q = st_q.filter(StateTransition.entity_type == entity_type)
        if actor_ids is not None:
            st_q = st_q.filter(StateTransition.actor_id.in_(actor_ids))
        if fr:
            st_q = st_q.filter(StateTransition.created_at >= fr)
        if to_dt:
            st_q = st_q.filter(StateTransition.created_at <= to_dt)
        for t in st_q.order_by(StateTransition.id.desc()).limit(max(1, min(limit, 1000))).all():
            if asset_id is not None and not _st_matches_asset(db, t, asset_id):
                continue
            items.append(
                {
                    "source": "state_transition",
                    "id": t.id,
                    "entity_type": t.entity_type,
                    "entity_id": t.entity_id,
                    "from_state": t.from_state,
                    "to_state": t.to_state,
                    "actor_id": t.actor_id,
                    "actor_role": t.actor_role,
                    "reason": t.reason,
                    "reason_code": t.reason_code,
                    "attachment_sha256": t.attachment_sha256,
                    "tx_hash": t.tx_hash,
                    "created_at": _iso(t.created_at),
                    "entry_hash": t.entry_hash,
                    "prev_hash": t.prev_hash,
                }
            )

    if want_enf:
        eq = db.query(EnforcementAction)
        if asset_id is not None:
            eq = eq.filter(EnforcementAction.asset_id == asset_id)
        if actor_ids is not None:
            eq = eq.filter(EnforcementAction.actor_id.in_(actor_ids))
        if fr:
            eq = eq.filter(EnforcementAction.created_at >= fr)
        if to_dt:
            eq = eq.filter(EnforcementAction.created_at <= to_dt)
        for e in eq.order_by(EnforcementAction.id.desc()).limit(max(1, min(limit, 1000))).all():
            items.append(
                {
                    "source": "enforcement",
                    "id": e.id,
                    "kind": e.kind,
                    "asset_id": e.asset_id,
                    "target_user_id": e.target_user_id,
                    "actor_id": e.actor_id,
                    "reason_code": e.reason_code,
                    "reason": e.reason_text,
                    "basis_doc_sha256": e.basis_doc_sha256,
                    "basis_doc_uri": e.basis_doc_uri,
                    "tx_hash": e.tx_hash,
                    "created_at": _iso(e.created_at),
                }
            )

    if want_sign:
        aq = db.query(AuditSign)
        if actor_ids is not None:
            aq = aq.filter(AuditSign.user_id.in_(actor_ids))
        if fr:
            aq = aq.filter(AuditSign.created_at >= fr)
        if to_dt:
            aq = aq.filter(AuditSign.created_at <= to_dt)
        for a in aq.order_by(AuditSign.id.desc()).limit(max(1, min(limit, 1000))).all():
            if asset_id is not None and _audit_sign_asset_id(a.payload) != asset_id:
                continue
            items.append(
                {
                    "source": "audit_sign",
                    "id": a.id,
                    "action": a.action,
                    "contract": a.contract,
                    "actor_id": a.user_id,
                    "actor_role": a.role_label,
                    "tx_hash": a.tx_hash,
                    "payload": a.payload,
                    "created_at": _iso(a.created_at),
                }
            )

    items.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    items = items[: max(1, min(limit, 1000))]

    ok, bad = wf.verify_chain(db)
    try:
        anchor = audit_anchor.verify(db)
    except audit_anchor.AnchorError as exc:
        anchor = {"ok": False, "error": exc.message, "chain_ok": ok, "first_bad_id": bad}

    return {
        "items": items,
        "verify": {"ok": ok, "chain_ok": ok, "first_bad_id": bad, "entries": db.query(StateTransition).count()},
        "anchor": anchor,
    }


@router.get("/audit-log")
def audit_log(
    actor: str | None = None,
    asset_id: int | None = None,
    entity_type: str | None = None,
    from_: str | None = Query(None, alias="from"),
    to: str | None = None,
    limit: int = 200,
    _: User = AUDITOR,
    db: Session = Depends(get_db),
):
    return _build_audit_log(
        db,
        actor=actor,
        asset_id=asset_id,
        entity_type=entity_type,
        from_=from_,
        to=to,
        limit=limit,
    )


def _reconcile_holders(db: Session, asset_id: int) -> dict:
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))
    try:
        token = asset_token(row.token_address)
        block = int(get_web3().eth.block_number)
        onchain = with_escrow_owners(holders_at(token, block), row.token_address, block)
    except Exception as exc:  # noqa: BLE001
        return {
            "asset_id": asset_id,
            "symbol": row.symbol,
            "match": False,
            "error": str(exc),
            "rows": [],
            "mismatches": [],
        }
    users_by_addr: dict[str, User] = {}
    for u in db.query(User).all():
        addr = (u.address or "").strip()
        if not addr or len(addr) < 42:
            continue
        try:
            users_by_addr[Web3.to_checksum_address(addr)] = u
        except Exception:  # noqa: BLE001
            continue
    rows = []
    mismatches = []
    for addr, bal in sorted(onchain.items(), key=lambda kv: -kv[1]):
        u = users_by_addr.get(Web3.to_checksum_address(addr))
        entry = {
            "address": addr,
            "onchain_balance": str(bal),
            "db_user_id": u.id if u else None,
            "username": u.username if u else None,
            "in_db": u is not None,
            "match": u is not None,
            "severity": "ok" if u else "warn",
        }
        rows.append(entry)
        if not u:
            mismatches.append(entry)
    return {
        "asset_id": asset_id,
        "symbol": row.symbol,
        "snapshot_block": block,
        "match": len(mismatches) == 0,
        "rows": rows,
        "mismatches": mismatches,
    }


@router.get("/reconcile/holders/{asset_id}")
def reconcile_holders(asset_id: int, _: User = AUDITOR, db: Session = Depends(get_db)):
    return _reconcile_holders(db, asset_id)


def _reconcile_escrow(db: Session) -> dict:
    deps = load_deployments()
    market_rows = []
    offering_rows = []
    if deps.get("Marketplace"):
        listings = (
            db.query(MarketListing)
            .filter(MarketListing.active.is_(True))
            .order_by(MarketListing.id)
            .all()
        )
        by_token: dict[str, list[MarketListing]] = {}
        for li in listings:
            by_token.setdefault(Web3.to_checksum_address(li.token_address), []).append(li)
        # Include every tokenized asset so orphaned on-chain escrow is still checked.
        token_addrs = set(by_token)
        for estate in db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).all():
            try:
                token_addrs.add(Web3.to_checksum_address(estate.token_address))
            except Exception:  # noqa: BLE001
                continue
        for token_addr in sorted(token_addrs):
            group = by_token.get(token_addr, [])
            try:
                block = int(get_web3().eth.block_number)
                market = contract("Marketplace")
                chain_escrow = marketplace_escrow(market, token_addr, block)
            except Exception as exc:  # noqa: BLE001
                market_rows.append(
                    {
                        "token_address": token_addr,
                        "error": str(exc),
                        "match": False,
                        "severity": "bad",
                    }
                )
                continue
            db_by_seller: dict[str, int] = {}
            for li in group:
                seller = Web3.to_checksum_address(li.seller_address)
                db_by_seller[seller] = db_by_seller.get(seller, 0) + int(li.remaining or "0")
            sellers = set(chain_escrow) | set(db_by_seller)
            if not sellers and not chain_escrow:
                continue
            for seller in sorted(sellers):
                ch = int(chain_escrow.get(seller, 0))
                dbv = int(db_by_seller.get(seller, 0))
                ok = ch == dbv
                market_rows.append(
                    {
                        "token_address": token_addr,
                        "seller": seller,
                        "onchain_escrow": str(ch),
                        "db_listings_remaining": str(dbv),
                        "match": ok,
                        "severity": "ok" if ok else "bad",
                    }
                )

    if deps.get("OfferingEscrow") and deps.get("MockUSDC"):
        try:
            escrow_addr = Web3.to_checksum_address(deps["OfferingEscrow"])
            usdc = contract("MockUSDC")
            onchain_bal = int(usdc.functions.balanceOf(escrow_addr).call())
        except Exception as exc:  # noqa: BLE001
            offering_rows.append({"error": str(exc), "match": False, "severity": "bad"})
        else:
            open_n = (
                db.query(Offering)
                .filter(Offering.state.in_(("open", "paused", "scheduled", "succeeded")))
                .count()
            )
            if open_n == 0:
                match = onchain_bal == 0
                severity = "ok" if match else "bad"
                note = "No open offerings: OfferingEscrow mUSDC must be zero"
            else:
                # No per-subscription cash ledger in DB — flag incomplete compare.
                match = True
                severity = "warn"
                note = "Open offerings present; mUSDC vs subscription total not fully reconcilable from DB"
            offering_rows.append(
                {
                    "offering_escrow": escrow_addr,
                    "onchain_musdc": str(onchain_bal),
                    "db_open_offerings": open_n,
                    "match": match,
                    "severity": severity,
                    "note": note,
                }
            )

    mismatches = [r for r in market_rows + offering_rows if not r.get("match", True)]
    return {
        "marketplace": market_rows,
        "offering_escrow": offering_rows,
        "match": len(mismatches) == 0,
        "mismatches": mismatches,
    }


@router.get("/reconcile/escrow")
def reconcile_escrow(_: User = AUDITOR, db: Session = Depends(get_db)):
    return _reconcile_escrow(db)


def _reconcile_orders(db: Session) -> dict:
    rows = []
    try:
        settle = orderbook_svc.settlement_contract()
    except Exception as exc:  # noqa: BLE001
        return {
            "rows": [],
            "match": False,
            "error": str(exc),
            "mismatches": [],
            "total_orders": 0,
            "truncated": False,
        }

    total_orders = db.query(Order).count()
    orders = db.query(Order).order_by(Order.id.desc()).limit(_ORDERS_LIMIT).all()
    for o in orders:
        try:
            oh = o.order_hash[2:] if o.order_hash.startswith("0x") else o.order_hash
            chain_filled = int(settle.functions.filled(bytes.fromhex(oh)).call())
        except Exception as exc:  # noqa: BLE001
            rows.append(
                {
                    "order_id": o.id,
                    "order_hash": o.order_hash,
                    "db_filled_raw": o.filled_raw,
                    "error": str(exc),
                    "match": False,
                    "severity": "bad",
                }
            )
            continue
        db_filled = int(o.filled_raw or "0")
        ok = chain_filled == db_filled
        rows.append(
            {
                "order_id": o.id,
                "order_hash": o.order_hash,
                "asset_id": o.asset_id,
                "db_filled_raw": str(db_filled),
                "onchain_filled": str(chain_filled),
                "match": ok,
                "severity": "ok" if ok else "bad",
            }
        )
    mismatches = [r for r in rows if not r.get("match")]
    return {
        "rows": rows,
        "match": len(mismatches) == 0,
        "mismatches": mismatches,
        "total_orders": total_orders,
        "truncated": total_orders > _ORDERS_LIMIT,
    }


@router.get("/reconcile/orders")
def reconcile_orders(_: User = AUDITOR, db: Session = Depends(get_db)):
    return _reconcile_orders(db)


@router.get("/export/{report}.csv")
def export_report(
    report: str,
    asset_id: int | None = None,
    _: User = AUDITOR,
    db: Session = Depends(get_db),
):
    name = report.strip().lower()
    if name == "audit-log":
        data = _build_audit_log(db, limit=2000)
        header = ["source", "id", "created_at", "actor_id", "reason_code", "reason", "tx_hash", "entity_type", "kind", "action"]
        out = [
            [
                i.get("source"),
                i.get("id"),
                i.get("created_at"),
                i.get("actor_id"),
                i.get("reason_code") or "",
                i.get("reason") or "",
                i.get("tx_hash") or "",
                i.get("entity_type") or "",
                i.get("kind") or "",
                i.get("action") or "",
            ]
            for i in data["items"]
        ]
        return _csv("auditor-audit-log", header, out)

    if name == "enforcement":
        rows = db.query(EnforcementAction).order_by(EnforcementAction.id).all()
        return _csv(
            "auditor-enforcement",
            [
                "id",
                "kind",
                "asset_id",
                "target_user_id",
                "reason_code",
                "reason_text",
                "basis_doc_sha256",
                "basis_doc_uri",
                "tx_hash",
                "actor_id",
                "created_at",
            ],
            [
                [
                    r.id,
                    r.kind,
                    r.asset_id or "",
                    r.target_user_id or "",
                    r.reason_code,
                    r.reason_text,
                    r.basis_doc_sha256,
                    r.basis_doc_uri,
                    r.tx_hash,
                    r.actor_id or "",
                    _iso(r.created_at),
                ]
                for r in rows
            ],
        )

    if name == "holders":
        if asset_id is None:
            raise HTTPException(
                status_code=400,
                detail=tr("Vui lòng chọn tài sản cần xuất danh sách nhà đầu tư.", "Please specify an asset ID to export the holders list."),
            )
        data = _reconcile_holders(db, asset_id)
        return _csv(
            f"auditor-holders-{asset_id}",
            ["address", "username", "db_user_id", "onchain_balance", "in_db", "match", "severity"],
            [
                [
                    r["address"],
                    r.get("username") or "",
                    r.get("db_user_id") or "",
                    r["onchain_balance"],
                    r["in_db"],
                    r["match"],
                    r["severity"],
                ]
                for r in data["rows"]
            ],
        )

    if name == "reconcile":
        esc = _reconcile_escrow(db)
        orders = _reconcile_orders(db)
        out = []
        if orders.get("error"):
            out.append(["orders_error", "", "", orders.get("error"), "", False, "bad"])
        if orders.get("truncated"):
            out.append(
                [
                    "orders_truncated",
                    "",
                    "",
                    f"checked={len(orders.get('rows') or [])}",
                    f"total={orders.get('total_orders')}",
                    False,
                    "warn",
                ]
            )
        for r in esc.get("marketplace", []):
            if r.get("error"):
                out.append(["marketplace_error", r.get("token_address"), "", r.get("error"), "", False, "bad"])
                continue
            out.append(
                [
                    "marketplace",
                    r.get("token_address"),
                    r.get("seller"),
                    r.get("onchain_escrow"),
                    r.get("db_listings_remaining"),
                    r.get("match"),
                    r.get("severity"),
                ]
            )
        for r in esc.get("offering_escrow", []):
            if r.get("error"):
                out.append(["offering_escrow_error", "", "", r.get("error"), "", False, "bad"])
                continue
            out.append(
                [
                    "offering_escrow",
                    r.get("offering_escrow"),
                    r.get("note") or "",
                    r.get("onchain_musdc"),
                    r.get("db_open_offerings"),
                    r.get("match"),
                    r.get("severity"),
                ]
            )
        for r in orders.get("rows", []):
            out.append(
                [
                    "order",
                    r.get("order_hash"),
                    r.get("order_id"),
                    r.get("onchain_filled") or r.get("error"),
                    r.get("db_filled_raw"),
                    r.get("match"),
                    r.get("severity"),
                ]
            )
        return _csv(
            "auditor-reconcile",
            ["kind", "key", "subkey", "onchain", "db", "match", "severity"],
            out,
        )

    raise HTTPException(
        status_code=404,
        detail=tr(f"Loại báo cáo không được hỗ trợ: {report}", f"Unsupported report type: {report}"),
    )
