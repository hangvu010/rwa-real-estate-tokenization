"""Investor-facing offerings (sales v2 on OfferingEscrow): browse, subscribe, cancel, refund, and the
issuer / compliance closing steps. Every read syncs chain outcomes into the state machine first."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_usdc
from app.core.i18n import tr
from app.models.db import InvestorProfile, LinkedWallet, Offering, RealEstate, User, get_db
from app.services import offerings as svc, onchainid
from app.services.auth import get_current_user, require_role
from app.services.chain import contract, ensure_allowance, send_address_tx, send_role_tx
from app.services.otp import check_otp
from app.services.wallet import finalizer

router = APIRouter(prefix="/offerings", tags=["offerings"])
logger = logging.getLogger(__name__)

PUBLIC_STATES = ("scheduled", "open", "paused", "succeeded", "settled", "failed", "cancelled")
E18 = svc.E18


def _iso(v):
    return v.isoformat() + "Z" if v else None


def _user_identity_and_wallets(
    db: Session, user: User
) -> tuple[str | None, list[str], list[str], dict[str, dict]]:
    """Return (identity, approved_wallets, all_user_wallets, wallet_meta).

    `approved_wallets` (primary + approved secondary) may subscribe. `all_user_wallets` also
    includes unlinked secondary wallets so identity limits, position views, and cancel/refund
    still work for positions created before unlinking.
    """
    prof = db.query(InvestorProfile).filter(InvestorProfile.user_id == user.id).one_or_none()
    ident = prof.onchain_identity if prof and prof.onchain_identity else None
    rows = (
        db.query(LinkedWallet)
        .filter(LinkedWallet.user_id == user.id, LinkedWallet.status.in_(("approved", "unlinked")))
        .order_by(LinkedWallet.id.asc())
        .all()
    )
    approved_lowers = {
        r.address.lower()
        for r in rows
        if r.status == "approved" and r.address and Web3.is_address(r.address)
    }
    latest_unlinked_id: dict[str, int] = {}
    for r in rows:
        if r.status == "unlinked" and r.address and Web3.is_address(r.address):
            addr_l = r.address.lower()
            if addr_l not in approved_lowers:
                latest_unlinked_id[addr_l] = r.id
    unlinked_lowers = set(latest_unlinked_id.keys())
    reassigned_lowers: set[str] = set()
    if unlinked_lowers:
        reassigned_lowers |= {
            u_addr.lower()
            for (u_addr,) in db.query(User.address)
            .filter(User.id != user.id, func.lower(User.address).in_(unlinked_lowers))
            .all()
            if u_addr
        }
        for lw_addr, lw_id, lw_status in (
            db.query(LinkedWallet.address_lower, LinkedWallet.id, LinkedWallet.status)
            .filter(
                LinkedWallet.user_id != user.id,
                LinkedWallet.address_lower.in_(unlinked_lowers),
                LinkedWallet.status.in_(("pending", "approving", "approved", "unlinking", "unlinked")),
            )
            .all()
        ):
            if not lw_addr:
                continue
            addr_l = lw_addr.lower()
            if lw_status in ("pending", "approving", "approved", "unlinking") or lw_id > latest_unlinked_id[addr_l]:
                reassigned_lowers.add(addr_l)
        if ident and onchainid.available():
            for addr_lower in unlinked_lowers - reassigned_lowers:
                try:
                    chain_w_ident = onchainid.identity_of(Web3.to_checksum_address(addr_lower))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to check on-chain owner of unlinked wallet %s: %s", addr_lower, exc)
                    reassigned_lowers.add(addr_lower)
                    continue
                if chain_w_ident is not None and chain_w_ident.lower() != ident.lower():
                    reassigned_lowers.add(addr_lower)

    approved_wallets: list[str] = []
    all_wallets: list[str] = []
    meta: dict[str, dict] = {}

    if user.address and Web3.is_address(user.address):
        primary_cs = Web3.to_checksum_address(user.address)
        approved_wallets.append(primary_cs)
        all_wallets.append(primary_cs)
        meta[primary_cs.lower()] = {"address": primary_cs, "label": tr("Ví chính", "Primary wallet"), "status": "primary"}

    for r in rows:
        if not r.address or not Web3.is_address(r.address):
            continue
        cs = Web3.to_checksum_address(r.address)
        key = cs.lower()
        if r.status == "unlinked" and key in reassigned_lowers:
            continue
        if key not in meta:
            all_wallets.append(cs)
            meta[key] = {"address": cs, "label": r.label or "", "status": r.status}
        elif meta[key]["status"] != "primary" and r.status == "approved":
            meta[key] = {"address": cs, "label": r.label or meta[key]["label"], "status": "approved"}
        if r.status == "approved" and cs.lower() not in {w.lower() for w in approved_wallets}:
            approved_wallets.append(cs)

    return ident, approved_wallets, all_wallets, meta


def _resolve_acting_wallet(
    db: Session,
    user: User,
    requested: str | None,
    *,
    allow_unlinked: bool = False,
) -> tuple[str, str | None, list[str]]:
    ident, approved_wallets, all_wallets, _meta = _user_identity_and_wallets(db, user)
    allowed = all_wallets if allow_unlinked else approved_wallets
    if not requested:
        if not user.address or not Web3.is_address(user.address):
            raise HTTPException(
                status_code=400,
                detail=tr("Tài khoản chưa có địa chỉ ví hợp lệ.", "Your account does not have a valid wallet address."),
            )
        return Web3.to_checksum_address(user.address), ident, all_wallets
    cleaned = requested.strip()
    if not Web3.is_address(cleaned):
        raise HTTPException(status_code=400, detail=tr("Địa chỉ ví không hợp lệ.", "Invalid wallet address."))
    addr = Web3.to_checksum_address(cleaned)
    if addr.lower() not in {w.lower() for w in allowed}:
        raise HTTPException(
            status_code=403,
            detail=tr("Ví này chưa được liên kết và phê duyệt cho tài khoản của bạn.", "This wallet is not linked and approved for your account."),
        )
    return addr, ident, all_wallets


def _mask_cert(raw: str | None) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    keep = 4 if len(text) > 5 else (2 if len(text) > 2 else 0)
    if keep == 0:
        return "•" * max(4, len(text))
    return ("•" * max(4, len(text) - keep)) + text[-keep:]


def _view(db: Session, o: Offering, user: User | None) -> dict:
    d = o.dossier
    chain = svc.chain_view(o)
    asset = db.get(RealEstate, d.real_estate_id) if d.real_estate_id else None
    cert_no = _mask_cert(d.certificate_no) if (user is None or user.role_label == "investor") else d.certificate_no
    out = {
        "id": o.id, "dossier_id": d.id, "real_estate_id": d.real_estate_id, "token_address": d.token_address,
        "symbol": asset.symbol if asset else None, "title": d.title, "address": d.address, "subtype": d.subtype,
        "area_m2": d.area_m2, "description": d.description, "valuation_raw": d.valuation_raw,
        "max_supply_tokens": d.max_supply_tokens, "state": o.state, "chain_status": chain["status"],
        "chain_offering_id": o.chain_offering_id, "price_raw": o.price_raw, "soft_cap_tokens": o.soft_cap_tokens,
        "hard_cap_tokens": o.hard_cap_tokens, "min_purchase_tokens": o.min_purchase_tokens,
        "tier1_max_tokens": o.tier1_max_tokens, "tier2_max_tokens": o.tier2_max_tokens,
        "opens_at": _iso(o.opens_at), "closes_at": _iso(o.closes_at), "foreign_only": o.foreign_only,
        "fee_bps": o.fee_bps, "retained_tokens": o.retained_tokens, "retained_lockup_days": o.retained_lockup_days,
        "sold_tokens": chain["sold_tokens"], "investor_count": chain["investor_count"], "settled": chain["settled"],
        "progress_pct": round(100 * chain["sold_tokens"] / o.hard_cap_tokens, 2) if o.hard_cap_tokens else 0,
        "soft_cap_reached": chain["sold_tokens"] >= o.soft_cap_tokens,
        # Disclosure for the property page: mask certificate number for investors.
        "certificate_no": cert_no, "certificate_sha256": d.certificate_sha256,
        "legal_checklist": d.legal_checklist or {}, "valuation_valid_until": _iso(d.valuation_valid_until),
        "spv_name": d.spv.name if d.spv else None,
    }
    if user is not None and user.role_label == "investor":
        ident, approved_wallets, all_wallets, meta = _user_identity_and_wallets(db, user)
        primary = user.address if user.address and Web3.is_address(user.address) else None
        elig = svc.eligibility(o, primary)
        pos = svc.position(o, primary)
        held = svc.identity_subscribed(o, primary, identity=ident, wallets=all_wallets)
        elig["identity_subscribed_tokens"] = held
        elig["remaining_tokens"] = max(0, elig["limit_tokens"] - held)
        positions_by_wallet = []
        for w in all_wallets:
            wp = svc.position(o, w)
            if wp and wp["state"] != "None":
                positions_by_wallet.append({**meta[w.lower()], **wp})
        out["eligibility"] = elig
        out["position"] = pos
        out["positions_by_wallet"] = positions_by_wallet
        out["linked_wallets"] = [meta[w.lower()] for w in approved_wallets]
    return out


def _get(db: Session, oid: int, user: User) -> Offering:
    o = db.get(Offering, oid)
    if o is None or o.chain_offering_id is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đợt chào bán.", "Offering not found."))
    if user.role_label == "issuer" and o.dossier.issuer_id != user.id:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đợt chào bán.", "Offering not found."))
    return o


@router.get("")
def list_offerings(state: str | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role_label != "auditor":
        svc.sync(db)
    q = db.query(Offering).filter(Offering.chain_offering_id.isnot(None), Offering.state.in_(PUBLIC_STATES))
    if state:
        q = q.filter(Offering.state == state)
    rows = q.order_by(Offering.id.desc()).all()
    if user.role_label == "issuer":
        rows = [o for o in rows if o.dossier.issuer_id == user.id]
    return [_view(db, o, user) for o in rows]


@router.get("/{oid}")
def get_offering(oid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role_label != "auditor":
        svc.sync(db)
    o = _get(db, oid, user)
    db.refresh(o)
    return _view(db, o, user)


@router.post("/sync")
def sync_now(_: User = Depends(require_role("issuer", "compliance", "admin")), db: Session = Depends(get_db)):
    return {"applied": [{"offering_id": i, "state": s} for i, s in svc.sync(db)]}


class SubscribeIn(BaseModel):
    amount: str = Field(pattern=r"^[0-9]+$")  # whole tokens
    wallet: str | None = None
    otp_id: str | None = None
    otp_code: str | None = None


def _open(db: Session, o: Offering) -> None:
    svc.sync(db)
    db.refresh(o)
    if o.state != "open":
        raise HTTPException(
            status_code=409,
            detail=tr("Đợt chào bán hiện không mở nhận đăng ký.", "This offering is not currently open for subscriptions."),
        )


@router.post("/{oid}/subscribe")
def subscribe(oid: int, body: SubscribeIn, user: User = Depends(require_role("investor")),
              db: Session = Depends(get_db)):
    o = _get(db, oid, user)
    _open(db, o)
    tokens = int(body.amount)
    if tokens <= 0:
        raise HTTPException(status_code=400, detail=tr("Số lượng token phải lớn hơn 0.", "Token quantity must be greater than 0."))
    acting_wallet, ident, wallets = _resolve_acting_wallet(db, user, body.wallet)
    elig = svc.eligibility(o, acting_wallet)
    if not elig["eligible"]:
        raise HTTPException(status_code=400, detail="; ".join(elig["reasons"]))
    held = svc.identity_subscribed(o, acting_wallet, identity=ident, wallets=wallets)
    if tokens + held > elig["limit_tokens"]:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Vượt hạn mức mua theo hạng KYC {elig['tier']}: tối đa {elig['limit_tokens']} token (hồ sơ của bạn đã đăng ký {held} token).",
                f"Exceeds your KYC Tier {elig['tier']} limit: maximum {elig['limit_tokens']} tokens ({held} already subscribed).",
            ),
        )
    left = o.hard_cap_tokens - svc.chain_view(o)["sold_tokens"]
    if left <= 0:
        raise HTTPException(status_code=400, detail=tr("Đợt chào bán đã bán hết token.", "This offering is sold out."))
    if tokens > left:
        raise HTTPException(
            status_code=400,
            detail=tr(f"Đợt chào bán chỉ còn {left} token. Vui lòng giảm số lượng đặt mua.", f"Only {left} tokens remain in this offering. Please reduce your order quantity."),
        )
    if tokens < o.min_purchase_tokens and tokens != left:
        raise HTTPException(
            status_code=400,
            detail=tr(f"Mức mua tối thiểu là {o.min_purchase_tokens} token.", f"Minimum purchase is {o.min_purchase_tokens} tokens."),
        )
    cost = tokens * int(o.price_raw)
    usdc = contract("MockUSDC")
    bal = int(usdc.functions.balanceOf(acting_wallet).call())
    if bal < cost:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Cần {fmt_usdc(cost)}, nhưng ví của bạn chỉ có {fmt_usdc(bal)}. Vui lòng nạp thêm mUSDC trước.",
                f"Requires {fmt_usdc(cost)}, but your wallet only has {fmt_usdc(bal)}. Please top up mUSDC first.",
            ),
        )
    e = svc.escrow()
    fn = e.functions.subscribe(o.chain_offering_id, tokens * E18)
    # Approval first: from a browser wallet it is its own transaction and the request is retried,
    # so the one-time OTP must not be spent before it.
    ensure_allowance(token=usdc, owner=acting_wallet, spender=e.address, amount=cost, role_label=user.role_label,
                     user_id=user.id, action="approveOfferingPayment", contract_name="MockUSDC", db=db)
    check_otp(db, user, tx_type="OFFERING_SUBSCRIBE", target_id=o.id, amount=tokens, otp_id=body.otp_id,
              otp_code=body.otp_code)
    ctx = {"offering_id": o.id, "amount": str(tokens), "wallet": acting_wallet}
    tx_hash = send_address_tx(address=acting_wallet, role_label=user.role_label, user_id=user.id,
                              action="subscribeOffering", contract_name="OfferingEscrow", fn=fn, db=db,
                              wallet_action=("offerings.subscribe", ctx))
    return finish_subscribe(db, user, tx_hash, ctx)


@finalizer("offerings.subscribe")
def finish_subscribe(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    o = db.get(Offering, int(ctx["offering_id"]))
    svc.sync(db)
    return {"tx_hash": tx_hash, "requested_tokens": int(ctx["amount"]), "offering": _view(db, o, user)}


class WalletBody(BaseModel):
    wallet: str | None = None


def _investor_tx(db: Session, user: User, o: Offering, action: str, fn, kind: str,
                 wallet: str | None = None, *, allow_unlinked: bool = False) -> dict:
    acting_wallet, _, _ = _resolve_acting_wallet(db, user, wallet, allow_unlinked=allow_unlinked)
    ctx = {"offering_id": o.id, "wallet": acting_wallet}
    tx_hash = send_address_tx(address=acting_wallet, role_label=user.role_label, user_id=user.id, action=action,
                              contract_name="OfferingEscrow", fn=fn, db=db, wallet_action=(kind, ctx))
    return _finish_investor(db, user, tx_hash, ctx)


@router.post("/{oid}/cancel-subscription")
def cancel_subscription(
    oid: int,
    body: WalletBody | None = None,
    wallet: str | None = None,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    o = _get(db, oid, user)
    selected = (body.wallet if body else None) or wallet
    return _investor_tx(
        db, user, o, "cancelSubscription",
        svc.escrow().functions.cancelSubscription(o.chain_offering_id), "offerings.cancel",
        wallet=selected, allow_unlinked=True,
    )


@router.post("/{oid}/claim-refund")
def claim_refund(
    oid: int,
    body: WalletBody | None = None,
    wallet: str | None = None,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    o = _get(db, oid, user)
    selected = (body.wallet if body else None) or wallet
    return _investor_tx(
        db, user, o, "claimRefund",
        svc.escrow().functions.claimRefund(o.chain_offering_id), "offerings.refund",
        wallet=selected, allow_unlinked=True,
    )


@finalizer("offerings.cancel")
@finalizer("offerings.refund")
def _finish_investor(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    o = db.get(Offering, int(ctx["offering_id"]))
    svc.sync(db)
    return {"tx_hash": tx_hash, "offering": _view(db, o, user)}


def _staff_role(user: User) -> str:
    return "issuer" if user.role_label == "issuer" else "compliance"


@router.post("/{oid}/finalize")
def finalize(oid: int, user: User = Depends(require_role("issuer", "compliance", "admin")),
             db: Session = Depends(get_db)):
    """Close after closesAt or once the hard cap is sold out (anyone may on chain; staff here)."""
    o = _get(db, oid, user)
    tx = send_role_tx(_staff_role(user), user.id, "finalizeOffering", "OfferingEscrow",
                      svc.escrow().functions.finalize(o.chain_offering_id), db)
    svc.sync(db)
    db.refresh(o)
    return {"tx_hash": tx, "offering": _view(db, o, user)}


class SettleIn(BaseModel):
    max_count: int = Field(default=100, ge=1, le=500)


@router.post("/{oid}/settle")
def settle(oid: int, body: SettleIn | None = None, user: User = Depends(require_role("issuer", "compliance", "admin")),
           db: Session = Depends(get_db)):
    """Mint to subscribers (Held for anyone no longer eligible), mint the retained tranche, release
    proceeds minus the platform fee. Call again until `settled` for large offerings."""
    o = _get(db, oid, user)
    n = (body or SettleIn()).max_count
    tx = send_role_tx(_staff_role(user), user.id, "settleOffering", "OfferingEscrow",
                      svc.escrow().functions.settle(o.chain_offering_id, n), db)
    svc.sync(db)
    db.refresh(o)
    return {"tx_hash": tx, "offering": _view(db, o, user)}


class ResolveIn(BaseModel):
    investor: str
    refund: bool


@router.post("/{oid}/resolve-held")
def resolve_held(oid: int, body: ResolveIn, user: User = Depends(require_role("compliance")),
                 db: Session = Depends(get_db)):
    """A Held position (investor lost eligibility before settlement): allocate after re-KYC or refund."""
    o = _get(db, oid, user)
    tx = send_role_tx("compliance", user.id, "resolveHeld", "OfferingEscrow",
                      svc.escrow().functions.resolveHeld(o.chain_offering_id, Web3.to_checksum_address(body.investor),
                                                         body.refund), db)
    return {"tx_hash": tx, "position": svc.position(o, body.investor)}
