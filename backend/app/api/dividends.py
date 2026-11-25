"""Rental income / dividend distribution in MockUSDC, pro rata to on-chain balances.

1. Snapshot: pick the latest block, rebuild the holder list from Transfer events and read
   every balanceOf at that block.
2. Eligibility: ISSUER_ROLE wallets (the treasury) are skipped; frozen or no-longer-verified
   wallets are excluded and listed with the reason, like the teammate design.
3. Pay: amount_i = floor(total * balance_i / eligible_supply); the rounding dust stays with
   the issuer. Each payout is one MockUSDC.transfer signed by the issuer, recorded per holder.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_tokens, fmt_usdc, parse_positive_int
from app.models.db import DividendDistribution, DividendPayout, RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import ChainError, asset_token, contract, get_web3, send_address_tx
from app.services.holders import holders_at
from app.services.notify import notify, user_by_address

router = APIRouter(prefix="/dividends", tags=["dividends"])

BPS = 10_000


class DistributeBody(BaseModel):
    asset_id: int
    total_amount: str  # raw mUSDC (6 decimals)
    period_label: str = Field(min_length=2, max_length=120)
    notes: str = ""


def pro_rata(total: int, balances: dict[str, int]) -> dict[str, tuple[int, int]]:
    """address -> (amount, share_bps). amount = floor(total * balance / supply), so the sum
    never exceeds `total`; the remainder (dust) stays with the payer."""
    supply = sum(balances.values())
    if supply <= 0:
        return {a: (0, 0) for a in balances}
    return {a: (total * b // supply, b * BPS // supply) for a, b in balances.items()}


def _asset(asset_id: int, db: Session) -> RealEstate:
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài sản hoặc token")
    return row


def plan(row: RealEstate, total: int, db: Session) -> dict:
    """Snapshot + pro-rata split, no transaction."""
    w3 = get_web3()
    token = asset_token(row.token_address)
    registry = contract("IdentityRegistry")
    issuer_role = token.functions.ISSUER_ROLE().call()
    block = int(w3.eth.block_number)
    balances = holders_at(token, block)
    eligible: list[dict] = []
    excluded: list[dict] = []
    for addr, bal in balances.items():
        user = user_by_address(db, addr)
        who = {"address": addr, "balance": str(bal), "user_id": user.id if user else None,
               "display_name": user.display_name if user else None}
        if token.functions.hasRole(issuer_role, addr).call():
            excluded.append({**who, "reason": "Ví phát hành (kho token chưa bán)"})
        elif token.functions.isFrozen(addr).call():
            excluded.append({**who, "reason": "Ví đang bị đóng băng với tài sản này"})
        elif not registry.functions.isVerified(addr).call():
            excluded.append({**who, "reason": "Ví không còn trong whitelist KYC"})
        else:
            eligible.append({**who, "_bal": bal})
    supply = sum(h["_bal"] for h in eligible)
    split = pro_rata(total, {h["address"]: h["_bal"] for h in eligible})
    payouts = []
    for h in eligible:
        amount, share = split[h["address"]]
        payouts.append(
            {
                "address": h["address"],
                "user_id": h["user_id"],
                "display_name": h["display_name"],
                "balance": h["balance"],
                "share_bps": share,
                "amount": str(amount),
            }
        )
    distributed = sum(int(p["amount"]) for p in payouts)
    return {
        "asset_id": row.id,
        "symbol": row.symbol,
        "snapshot_block": block,
        "total_supply": str(int(token.functions.totalSupply().call())),
        "eligible_supply": str(supply),
        "total_amount": str(total),
        "distributed_amount": str(distributed),
        "dust": str(total - distributed),
        "payouts": payouts,
        "excluded": excluded,
    }


@router.get("/preview")
def preview(
    asset_id: int,
    total_amount: str,
    _: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    return plan(_asset(asset_id, db), parse_positive_int(total_amount, "total_amount"), db)


@router.post("/distribute")
def distribute(
    body: DistributeBody,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    row = _asset(body.asset_id, db)
    if row.issuer_id != issuer.id:
        raise HTTPException(status_code=403, detail="Chỉ nhà phát hành của tài sản mới được chia cổ tức")
    total = parse_positive_int(body.total_amount, "total_amount")
    p = plan(row, total, db)
    payable = [x for x in p["payouts"] if int(x["amount"]) > 0]
    if not payable:
        raise HTTPException(
            status_code=400,
            detail="Không có nhà đầu tư hợp lệ nào đang nắm giữ token (đã KYC, không bị đóng băng) để chia",
        )
    usdc = contract("MockUSDC")
    balance = int(usdc.functions.balanceOf(Web3.to_checksum_address(issuer.address)).call())
    if balance < int(p["distributed_amount"]):
        raise HTTPException(
            status_code=400,
            detail=f"Ví phát hành có {fmt_usdc(balance)}, cần {fmt_usdc(p['distributed_amount'])}. Hãy nhận thêm mUSDC trước.",
        )
    dist = DividendDistribution(
        real_estate_id=row.id,
        token_address=row.token_address,
        period_label=body.period_label.strip(),
        notes=body.notes.strip(),
        total_amount=str(total),
        distributed_amount="0",
        snapshot_block=p["snapshot_block"],
        eligible_supply=p["eligible_supply"],
        recipients_count=len(payable),
        excluded_json=json.dumps(p["excluded"], ensure_ascii=False),
        status="pending",
        distributed_by=issuer.id,
    )
    db.add(dist)
    db.commit()
    db.refresh(dist)
    paid = 0
    failed = 0
    for item in payable:
        payout = DividendPayout(
            distribution_id=dist.id,
            investor_id=item["user_id"],
            investor_address=item["address"],
            balance=item["balance"],
            share_bps=item["share_bps"],
            amount=item["amount"],
            status="pending",
        )
        db.add(payout)
        db.commit()
        try:
            tx_hash = send_address_tx(
                address=issuer.address,
                role_label=issuer.role_label,
                user_id=issuer.id,
                action="dividendPayout",
                contract_name="MockUSDC",
                fn=usdc.functions.transfer(Web3.to_checksum_address(item["address"]), int(item["amount"])),
                db=db,
            )
        except (ChainError, RuntimeError) as exc:
            payout.status = "failed"
            payout.error = str(exc)[:500]
            failed += 1
            db.commit()
            continue
        payout.status = "paid"
        payout.tx_hash = tx_hash
        paid += int(item["amount"])
        db.commit()
        notify(
            db,
            item["user_id"],
            "dividend",
            f"Nhận cổ tức {row.symbol} ({dist.period_label})",
            f"Bạn nhận {fmt_usdc(item['amount'])} từ «{row.title}», tương ứng "
            f"{fmt_tokens(item['balance'], row.symbol)} ({item['share_bps'] / 100:.2f}% phần hợp lệ) tại khối #{dist.snapshot_block}.",
            tx_hash=tx_hash,
            link="/dashboard/dividends",
        )
    dist.distributed_amount = str(paid)
    dist.status = "done" if failed == 0 else "partial"
    db.commit()
    return _dist_dict(dist, db, with_payouts=True)


def _dist_dict(d: DividendDistribution, db: Session, with_payouts: bool = False) -> dict:
    asset = db.get(RealEstate, d.real_estate_id)
    out = {
        "id": d.id,
        "asset_id": d.real_estate_id,
        "title": asset.title if asset else None,
        "symbol": asset.symbol if asset else None,
        "token_address": d.token_address,
        "period_label": d.period_label,
        "notes": d.notes,
        "total_amount": d.total_amount,
        "distributed_amount": d.distributed_amount,
        "snapshot_block": d.snapshot_block,
        "eligible_supply": d.eligible_supply,
        "recipients_count": d.recipients_count,
        "excluded": json.loads(d.excluded_json or "[]"),
        "status": d.status,
        "created_at": d.created_at.isoformat() + "Z" if d.created_at else None,
    }
    if with_payouts:
        rows = db.query(DividendPayout).filter(DividendPayout.distribution_id == d.id).order_by(DividendPayout.id).all()
        names = {u.id: u.display_name for u in db.query(User).all()}
        out["payouts"] = [
            {
                "id": r.id,
                "investor_id": r.investor_id,
                "display_name": names.get(r.investor_id),
                "address": r.investor_address,
                "balance": r.balance,
                "share_bps": r.share_bps,
                "amount": r.amount,
                "tx_hash": r.tx_hash,
                "status": r.status,
                "error": r.error,
            }
            for r in rows
        ]
    return out


@router.get("")
def list_distributions(
    asset_id: int | None = None,
    user: User = Depends(require_role("issuer", "admin", "compliance")),
    db: Session = Depends(get_db),
):
    q = db.query(DividendDistribution)
    if asset_id is not None:
        q = q.filter(DividendDistribution.real_estate_id == asset_id)
    if user.role_label == "issuer":
        q = q.filter(DividendDistribution.distributed_by == user.id)
    return [_dist_dict(d, db) for d in q.order_by(DividendDistribution.id.desc()).all()]


@router.get("/mine")
def my_payouts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(DividendPayout)
        .filter(DividendPayout.investor_address == Web3.to_checksum_address(user.address))
        .order_by(DividendPayout.id.desc())
        .all()
    )
    out = []
    total = 0
    for r in rows:
        d = db.get(DividendDistribution, r.distribution_id)
        asset = db.get(RealEstate, d.real_estate_id) if d else None
        if r.status == "paid":
            total += int(r.amount)
        out.append(
            {
                "id": r.id,
                "distribution_id": r.distribution_id,
                "period_label": d.period_label if d else None,
                "asset_id": asset.id if asset else None,
                "title": asset.title if asset else None,
                "symbol": asset.symbol if asset else None,
                "snapshot_block": d.snapshot_block if d else None,
                "balance": r.balance,
                "share_bps": r.share_bps,
                "amount": r.amount,
                "tx_hash": r.tx_hash,
                "status": r.status,
                "created_at": r.created_at.isoformat() + "Z" if r.created_at else None,
            }
        )
    return {"total_received": str(total), "items": out}


@router.get("/{dist_id}")
def distribution_detail(
    dist_id: int,
    user: User = Depends(require_role("issuer", "admin", "compliance")),
    db: Session = Depends(get_db),
):
    d = db.get(DividendDistribution, dist_id)
    if d is None or (user.role_label == "issuer" and d.distributed_by != user.id):
        raise HTTPException(status_code=404, detail="Không tìm thấy đợt chia cổ tức")
    return _dist_dict(d, db, with_payouts=True)
