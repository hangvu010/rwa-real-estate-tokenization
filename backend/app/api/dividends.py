"""Rental income / dividend distribution in MockUSDC, pro rata to on-chain balances.

Two modes:
- merkle (default in the UI): POST /dividends/merkle. The issuer funds DividendDistributor once
  with the whole amount and a Merkle root; each investor claims with a proof (pull). See
  app/services/dividends_merkle.py and docs/co-tuc-merkle.md.
- push (legacy, kept for comparison and old rows): POST /dividends/distribute, described below.

1. Snapshot: pick the latest block, rebuild the holder list from Transfer events and read
   every balanceOf at that block.
2. Eligibility: ISSUER_ROLE wallets (the treasury) are skipped; frozen or no-longer-verified
   wallets are excluded and listed with the reason, like the teammate design.
3. Pay: amount_i = floor(total * balance_i / eligible_supply); the rounding dust stays with
   the issuer. Each payout is one MockUSDC.transfer signed by the issuer, recorded per holder.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_tokens, fmt_usdc, parse_positive_int
from app.core.i18n import tr
from app.models.db import DividendDistribution, DividendPayout, LinkedWallet, RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.wallet import finalizer
from app.services.chain import (
    ChainError,
    asset_token,
    contract,
    ensure_allowance,
    get_web3,
    load_deployments,
    revert_detail,
    send_address_tx,
)
from app.services.dividends_merkle import mark_claimed, merkle_plan, sync_dividends
from app.services.holders import SnapshotError, holders_at, with_escrow_owners
from app.services.notify import notify, user_by_address
from app.services import period_reports as pr
from app.services.merkle import build_tree

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/dividends", tags=["dividends"])

BPS = 10_000
DEADLINE_PAD = 300  # seconds


class DistributeBody(BaseModel):
    asset_id: int
    total_amount: str  # raw mUSDC (6 decimals)
    period_label: str = Field(min_length=2, max_length=120)
    notes: str = ""


class MerkleBody(DistributeBody):
    snapshot_block: int | None = None  # default: latest block
    claim_days: int = Field(default=30, ge=1, le=3650)
    # Lab demo only: a shorter window in seconds (>= 1 hour, the contract minimum).
    claim_seconds: int | None = Field(default=None, ge=3600, le=3650 * 86400)
    # P2-06: dossier assets must pass an approved period_report_id; legacy may omit.
    period_report_id: int | None = None
    # Withholding tax in basis points (configurable; default 0 — rate not finalized in spec).
    tax_bps: int = Field(default=0, ge=0, le=10_000)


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
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))
    return row


def plan(row: RealEstate, total: int, db: Session) -> dict:
    """Snapshot + pro-rata split, no transaction."""
    w3 = get_web3()
    token = asset_token(row.token_address)
    registry = contract("IdentityRegistry")
    issuer_role = token.functions.ISSUER_ROLE().call()
    block = int(w3.eth.block_number)
    balances = with_escrow_owners(holders_at(token, block), row.token_address, block)
    eligible: list[dict] = []
    excluded: list[dict] = []
    for addr, bal in balances.items():
        user = user_by_address(db, addr)
        who = {"address": addr, "balance": str(bal), "user_id": user.id if user else None,
               "display_name": user.display_name if user else None}
        if token.functions.hasRole(issuer_role, addr).call():
            excluded.append({**who, "reason": tr("Ví phát hành (kho token chưa bán)", "Issuer treasury wallet (unsold tokens)")})
        elif token.functions.isFrozen(addr).call():
            excluded.append({**who, "reason": tr("Tài khoản ví đang bị tạm khóa đối với tài sản này", "Wallet account is frozen for this property")})
        elif not registry.functions.isVerified(addr).call():
            excluded.append({**who, "reason": tr("Ví chưa được xác minh KYC", "Wallet is not KYC verified")})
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
        raise HTTPException(
            status_code=403,
            detail=tr("Chỉ đơn vị phát hành của tài sản mới được chia lợi nhuận.", "Only the property issuer can distribute dividends."),
        )
    total = parse_positive_int(body.total_amount, "total_amount")
    p = plan(row, total, db)
    payable = [x for x in p["payouts"] if int(x["amount"]) > 0]
    if not payable:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Không có nhà đầu tư đủ điều kiện nào đang nắm giữ token (đã xác minh KYC và không bị tạm khóa) để chia lợi nhuận.",
                "No eligible verified, unfrozen investors currently hold tokens for this payout.",
            ),
        )
    usdc = contract("MockUSDC")
    balance = int(usdc.functions.balanceOf(Web3.to_checksum_address(issuer.address)).call())
    if balance < int(p["distributed_amount"]):
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Ví phát hành chỉ có {fmt_usdc(balance)}, cần {fmt_usdc(p['distributed_amount'])}. Vui lòng nạp thêm mUSDC trước.",
                f"Issuer wallet holds {fmt_usdc(balance)}, but {fmt_usdc(p['distributed_amount'])} is required. Please top up mUSDC first.",
            ),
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
            f"Nhận lợi nhuận {row.symbol} ({dist.period_label})",
            f"Bạn đã nhận {fmt_usdc(item['amount'])} từ «{row.title}», tương ứng "
            f"{fmt_tokens(item['balance'], row.symbol)} ({item['share_bps'] / 100:.2f}% phần hợp lệ).",
            title_en=f"Dividend received: {row.symbol} ({dist.period_label})",
            message_en=(
                f"You received {fmt_usdc(item['amount'])} from '{row.title}' for holding "
                f"{fmt_tokens(item['balance'], row.symbol)} ({item['share_bps'] / 100:.2f}% eligible share)."
            ),
            tx_hash=tx_hash,
            link="/dashboard/dividends",
        )
    dist.distributed_amount = str(paid)
    dist.status = "done" if failed == 0 else "partial"
    db.commit()
    return _dist_dict(dist, db, with_payouts=True)


# ------------------------------------------------------------------ Merkle (pull) dividends


def _distributor(d: DividendDistribution | None = None):
    """The contract a distribution lives on (its stored address: a redeploy must not strand it),
    or the currently deployed DividendDistributor for new distributions."""
    if d is not None and d.distributor_address:
        return contract("DividendDistributor", d.distributor_address)
    if not load_deployments().get("DividendDistributor"):
        raise HTTPException(
            status_code=503,
            detail=tr(
                "Chức năng phân bổ lợi nhuận xác thực hiện chưa sẵn sàng trên môi trường này.",
                "Verified dividend distribution is not available on this environment yet.",
            ),
        )
    return contract("DividendDistributor")


def _wait_past_block(w3, block: int, timeout: float = 12.0) -> None:
    """createDistribution requires snapshotBlock < block.number, and eth_estimateGas runs on top of
    the latest block. Besu seals a block every ~2 s, so wait; Anvil only mines on a tx, so mine one."""
    import time

    deadline = time.monotonic() + timeout
    while int(w3.eth.block_number) <= block:
        if "anvil" in str(w3.client_version).lower():
            w3.provider.make_request("evm_mine", [])
            continue
        if time.monotonic() > deadline:
            raise HTTPException(
                status_code=503,
                detail=tr("Hệ thống chưa xác nhận xong thời điểm chốt danh sách. Vui lòng thử lại sau.", "Network has not finalized the snapshot block yet. Please try again shortly."),
            )
        time.sleep(0.5)


def _merkle_plan_or_400(row: RealEstate, total: int, db: Session, snapshot_block: int | None) -> dict:
    try:
        return merkle_plan(row, total, db, snapshot_block)
    except (ValueError, SnapshotError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _public_plan(p: dict) -> dict:
    return {k: v for k, v in p.items() if not k.startswith("_")}


@router.get("/merkle/preview")
def merkle_preview(
    asset_id: int,
    total_amount: str,
    snapshot_block: int | None = None,
    _: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    total = parse_positive_int(total_amount, "total_amount")
    return _public_plan(_merkle_plan_or_400(_asset(asset_id, db), total, db, snapshot_block))


def _apply_tax_to_plan(p: dict, tax_bps: int) -> tuple[dict, int, int]:
    """Rewrite merkle plan payouts to net amounts; rebuild tree. Returns (plan, net_total, tax_total).

    On-chain DividendDistributor is funded with net_total only. Tax is recorded off-chain
    (and optionally transferred to Marketplace.taxWallet elsewhere).
    """
    tax_total = 0
    net_leaves: dict[str, int] = {}
    new_payouts = []
    for item in p["payouts"]:
        gross = int(item["amount"])
        _, tax, net = pr.apply_tax(gross, tax_bps)
        tax_total += tax
        entry = {
            **item,
            "gross_raw": str(gross),
            "tax_raw": str(tax),
            "net_raw": str(net),
            "amount": str(net),
        }
        if net > 0:
            net_leaves[item["address"]] = net
        entry["proof"] = []
        new_payouts.append(entry)
    tree = build_tree(net_leaves) if net_leaves else None
    if tree:
        for entry in new_payouts:
            amt = int(entry["amount"])
            entry["proof"] = tree.proof(entry["address"]) if amt > 0 else []
    net_total = sum(net_leaves.values())
    p = {
        **p,
        "payouts": new_payouts,
        "merkle_root": tree.root if tree else None,
        "leaves": len(net_leaves),
        "distributed_amount": str(net_total),
        "total_amount": str(net_total),
        "tax_total": str(tax_total),
        "tax_bps": tax_bps,
        "_tree": tree,
    }
    return p, net_total, tax_total


def _publish_zero_distribution(
    *,
    db: Session,
    row: RealEstate,
    issuer: User,
    body: MerkleBody,
    report,
) -> dict:
    """Zero-amount period: publish off-chain with reason; no DividendDistributor tx.

    Creates per-holder DividendPayout rows (amount 0, status published) when a snapshot
    is available so GET /dividends/mine surfaces the period + zero_reason for NĐT.
    """
    if report is not None:
        dup = (
            db.query(DividendDistribution)
            .filter(DividendDistribution.period_report_id == report.id)
            .one_or_none()
        )
        if dup is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "period_report_already_distributed",
                    "message": tr("Báo cáo kỳ này đã được dùng cho một đợt chia lợi nhuận trước đó.", "This period report already has a dividend distribution."),
                },
            )

    reason = (report.zero_reason if report else "") or tr("Kỳ phân phối 0 đồng", "Zero-payout period")
    notes = (body.notes.strip() + " | " if body.notes.strip() else "") + reason

    payout_rows: list[dict] = []
    snapshot_block = 0
    eligible_supply = "0"
    excluded: list = []
    try:
        plan = merkle_plan(row, 0, db, body.snapshot_block)
        snapshot_block = int(plan["snapshot_block"])
        eligible_supply = plan["eligible_supply"]
        excluded = plan.get("excluded") or []
        payout_rows = plan.get("payouts") or []
    except Exception as exc:  # noqa: BLE001 — chain/RPC down: still publish, but log
        logger.warning(
            "zero-distribution asset_id=%s period_report_id=%s: merkle_plan failed: %s",
            row.id,
            report.id if report else None,
            exc,
        )
        payout_rows = []

    dist = DividendDistribution(
        real_estate_id=row.id,
        token_address=row.token_address,
        period_label=body.period_label.strip() or (report.period if report else "0"),
        notes=notes,
        total_amount="0",
        distributed_amount="0",
        snapshot_block=snapshot_block,
        eligible_supply=eligible_supply,
        recipients_count=len(payout_rows),
        excluded_json=json.dumps(excluded, ensure_ascii=False),
        status="published",
        distributed_by=issuer.id,
        mode="merkle",
        onchain_id=None,
        distributor_address=None,
        merkle_root=None,
        deadline=None,
        create_tx=None,
        create_block=None,
        claimed_amount="0",
        tree_json=None,
        period_report_id=report.id if report else None,
        tax_bps=int(body.tax_bps or 0),
    )
    db.add(dist)
    db.commit()
    db.refresh(dist)
    for item in payout_rows:
        db.add(
            DividendPayout(
                distribution_id=dist.id,
                investor_id=item.get("user_id"),
                investor_address=item["address"],
                balance=item["balance"],
                share_bps=item.get("share_bps") or 0,
                amount="0",
                status="published",
                error=reason,
                gross_raw="0",
                tax_raw="0",
                net_raw="0",
            )
        )
    db.commit()
    if report is not None:
        pr.mark_distributed(db, report)
    out = _dist_dict(dist, db, with_payouts=True)
    out["zero_reason"] = reason
    return out


@router.post("/merkle")
def create_merkle_distribution(
    body: MerkleBody,
    issuer: User = Depends(require_role("issuer")),
    db: Session = Depends(get_db),
):
    row = _asset(body.asset_id, db)
    if row.issuer_id != issuer.id:
        raise HTTPException(
            status_code=403,
            detail=tr("Chỉ đơn vị phát hành của tài sản mới được chia lợi nhuận.", "Only the property issuer can distribute dividends."),
        )

    try:
        report = pr.require_period_report_for_dossier(db, row.id, body.period_report_id)
    except pr.PeriodReportError as exc:
        pr.raise_http(exc)

    tax_bps = int(body.tax_bps or 0)
    if report is not None:
        dup = (
            db.query(DividendDistribution)
            .filter(DividendDistribution.period_report_id == report.id)
            .one_or_none()
        )
        if dup is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "period_report_already_distributed",
                    "message": tr("Báo cáo kỳ này đã được dùng cho một đợt chia lợi nhuận trước đó.", "This period report already has a dividend distribution."),
                },
            )
        # Totals come from the approved report — never trust a hand-typed amount for dossier assets.
        total = int(report.distributable_raw)
        if body.period_label.strip() == "":
            body.period_label = report.period
        if total <= 0:
            return _publish_zero_distribution(db=db, row=row, issuer=issuer, body=body, report=report)
    else:
        total = parse_positive_int(body.total_amount, "total_amount")

    dd = _distributor()
    p = _merkle_plan_or_400(row, total, db, body.snapshot_block)
    if not p.get("payouts") or int(p.get("eligible_supply") or 0) <= 0:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Không có nhà đầu tư nào đang nắm giữ token tại thời điểm chốt danh sách để chia lợi nhuận.",
                "No investors held tokens at the record date for this dividend payout.",
            ),
        )
    p, net_total, tax_total = _apply_tax_to_plan(p, tax_bps)
    if net_total <= 0:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Sau khi khấu trừ thuế không còn số tiền phân bổ. Vui lòng kiểm tra lại mức thuế hoặc tổng tiền chia.",
                "No distributable amount remains after tax withholding. Please check the tax rate or gross amount.",
            ),
        )
    if not p["merkle_root"]:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Không thể tạo bảng phân bổ xác thực vì không có khoản thực nhận dương sau thuế.",
                "Could not generate the verified distribution table because no positive net payouts remain after tax.",
            ),
        )
    usdc = contract("MockUSDC")
    issuer_cs = Web3.to_checksum_address(issuer.address)
    balance = int(usdc.functions.balanceOf(issuer_cs).call())
    if balance < net_total:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Ví phát hành chỉ có {fmt_usdc(balance)}, cần {fmt_usdc(net_total)} (sau thuế). Vui lòng nạp thêm mUSDC trước.",
                f"Issuer wallet holds {fmt_usdc(balance)}, but {fmt_usdc(net_total)} (net of tax) is required. Please top up mUSDC first.",
            ),
        )
    w3 = get_web3()
    _wait_past_block(w3, int(p["snapshot_block"]))
    now = int(w3.eth.get_block("latest")["timestamp"])  # chain time (Anvil may be warped)
    # +5 minutes: the tx lands in a later block, and the contract wants deadline >= block.timestamp + 1 hour.
    deadline = now + (body.claim_seconds or body.claim_days * 86400) + DEADLINE_PAD
    try:
        ensure_allowance(
            token=usdc,
            owner=issuer_cs,
            spender=dd.address,
            amount=net_total,
            role_label=issuer.role_label,
            user_id=issuer.id,
            action="approveDividendDistributor",
            contract_name="MockUSDC",
            db=db,
        )
        tx_hash = send_address_tx(
            address=issuer.address,
            role_label=issuer.role_label,
            user_id=issuer.id,
            action="createDividendDistribution",
            contract_name="DividendDistributor",
            fn=dd.functions.createDistribution(
                Web3.to_checksum_address(row.token_address),
                bytes.fromhex(p["merkle_root"].removeprefix("0x")),
                net_total,
                int(p["snapshot_block"]),
                deadline,
            ),
            db=db,
        )
    except (ChainError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    receipt = w3.eth.get_transaction_receipt(tx_hash)
    created = dd.events.DistributionCreated().process_receipt(receipt)
    if not created:
        raise HTTPException(
            status_code=500,
            detail=tr("Không thể xác nhận đợt chia lợi nhuận vừa tạo. Vui lòng thử lại.", "Could not confirm the newly created dividend distribution. Please try again."),
        )
    onchain_id = int(created[0]["args"]["distributionId"])

    tax_note = ""
    if tax_total > 0:
        tax_note = tr(
            f" Thuế khấu trừ {tax_bps / 100:.2f}% ({fmt_usdc(tax_total)}) được ghi nhận tách riêng.",
            f" Withholding tax {tax_bps / 100:.2f}% ({fmt_usdc(tax_total)}) recorded separately.",
        )
    dist = DividendDistribution(
        real_estate_id=row.id,
        token_address=row.token_address,
        period_label=body.period_label.strip(),
        notes=(body.notes.strip() + tax_note).strip(),
        total_amount=str(net_total),
        distributed_amount=p["distributed_amount"],
        snapshot_block=p["snapshot_block"],
        eligible_supply=p["eligible_supply"],
        recipients_count=p["leaves"],
        excluded_json=json.dumps(p["excluded"], ensure_ascii=False),
        status="open",
        distributed_by=issuer.id,
        mode="merkle",
        onchain_id=onchain_id,
        distributor_address=dd.address,
        merkle_root=p["merkle_root"],
        deadline=deadline,
        create_tx=tx_hash,
        create_block=int(receipt["blockNumber"]),
        claimed_amount="0",
        tree_json=json.dumps(p["_tree"].dump()),
        period_report_id=report.id if report else None,
        tax_bps=tax_bps,
    )
    db.add(dist)
    db.commit()
    db.refresh(dist)
    for item in p["payouts"]:
        if int(item["amount"]) <= 0:
            continue
        db.add(
            DividendPayout(
                distribution_id=dist.id,
                investor_id=item["user_id"],
                investor_address=item["address"],
                balance=item["balance"],
                share_bps=item["share_bps"],
                amount=item["amount"],
                status="claimable",
                error=item["claim_blocked"],
                proof_json=json.dumps(item["proof"]),
                gross_raw=item.get("gross_raw"),
                tax_raw=item.get("tax_raw"),
                net_raw=item.get("net_raw"),
            )
        )
    db.commit()
    if report is not None:
        pr.mark_distributed(db, report)
    for item in p["payouts"]:
        if int(item["amount"]) <= 0:
            continue
        notify(
            db,
            item["user_id"],
            "dividend",
            f"Có lợi nhuận {row.symbol} chờ nhận ({dist.period_label})",
            f"Bạn được phân bổ {fmt_usdc(item['amount'])} từ «{row.title}» tương ứng "
            f"{fmt_tokens(item['balance'], row.symbol)}. "
            "Vui lòng vào mục Lợi nhuận và bấm «Nhận lợi nhuận» trước hạn.",
            title_en=f"Dividend ready to claim: {row.symbol} ({dist.period_label})",
            message_en=(
                f"You have {fmt_usdc(item['amount'])} ready to claim from '{row.title}' for holding "
                f"{fmt_tokens(item['balance'], row.symbol)}. Visit Dividends to claim before the deadline."
            ),
            tx_hash=tx_hash,
            link="/dashboard/dividends",
        )
    return _dist_dict(dist, db, with_payouts=True)


def _user_wallets(db: Session, user: User) -> list[str]:
    """Primary wallet plus any approved linked wallets (checksummed, deduplicated)."""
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
    return addrs


def _my_merkle_payout(dist_id: int, user: User, db: Session) -> tuple[DividendDistribution, DividendPayout]:
    d = db.get(DividendDistribution, dist_id)
    if d is None or d.mode != "merkle":
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đợt chia lợi nhuận này.", "Dividend distribution not found."))
    wallets = _user_wallets(db, user)
    p = (
        db.query(DividendPayout)
        .filter(
            DividendPayout.distribution_id == d.id,
            DividendPayout.investor_address == wallets[0],
        )
        .one_or_none()
    )
    if p is None and len(wallets) > 1:
        p = (
            db.query(DividendPayout)
            .filter(
                DividendPayout.distribution_id == d.id,
                DividendPayout.investor_address.in_(wallets[1:]),
            )
            .order_by(DividendPayout.id)
            .first()
        )
    if p is None:
        raise HTTPException(
            status_code=404,
            detail=tr("Ví của bạn không có khoản phân bổ trong đợt chia này.", "Your wallet does not have an allocation in this dividend payout."),
        )
    return d, p


def _claim_args(d: DividendDistribution, p: DividendPayout) -> dict:
    return {
        "distributor": d.distributor_address,
        "distribution_id": d.onchain_id,
        "account": p.investor_address,
        "amount": p.amount,
        "proof": json.loads(p.proof_json or "[]"),
        "merkle_root": d.merkle_root,
        "deadline": d.deadline,
    }


@router.get("/{dist_id}/proof")
def my_proof(dist_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Everything needed to call DividendDistributor.claim yourself (cast, wallet)."""
    d, p = _my_merkle_payout(dist_id, user, db)
    return {**_claim_args(d, p), "status": p.status, "claim_tx": p.tx_hash}


@router.post("/{dist_id}/claim")
def claim(dist_id: int, user: User = Depends(require_role("investor")), db: Session = Depends(get_db)):
    d, p = _my_merkle_payout(dist_id, user, db)
    if p.status == "claimed":
        raise HTTPException(status_code=400, detail=revert_detail("AlreadyClaimed(uint256,address)"))
    dd = _distributor(d)
    account = Web3.to_checksum_address(p.investor_address)
    if bool(dd.functions.isClaimed(int(d.onchain_id), account).call()):
        sync_dividends(db)
        raise HTTPException(status_code=400, detail=revert_detail("AlreadyClaimed(uint256,address)"))
    w3 = get_web3()
    if d.deadline is not None and int(w3.eth.get_block("latest")["timestamp"]) > int(d.deadline):
        raise HTTPException(status_code=400, detail=revert_detail("ClaimClosed(uint256,uint64)"))
    if not contract("IdentityRegistry").functions.isVerified(account).call():
        raise HTTPException(status_code=400, detail=revert_detail("NotVerified(address)"))
    if asset_token(d.token_address).functions.isFrozen(account).call():
        raise HTTPException(status_code=400, detail=revert_detail("AccountFrozen(address)"))
    args = _claim_args(d, p)
    ctx = {"dist_id": d.id}
    try:
        tx_hash = send_address_tx(
            address=user.address,
            role_label=user.role_label,
            user_id=user.id,
            action="claimDividend",
            contract_name="DividendDistributor",
            fn=dd.functions.claim(
                int(d.onchain_id),
                account,
                int(p.amount),
                [bytes.fromhex(x.removeprefix("0x")) for x in args["proof"]],
            ),
            db=db,
            wallet_action=("dividends.claim", ctx),
        )
    except (ChainError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return finish_claim(db, user, tx_hash, ctx)


@finalizer("dividends.claim")
def finish_claim(db: Session, user: User, tx_hash: str, ctx: dict) -> dict:
    """After DividendDistributor.claim is mined (server or the investor's wallet)."""
    d, p = _my_merkle_payout(int(ctx["dist_id"]), user, db)
    dd = _distributor(d)
    w3 = get_web3()
    # Index this receipt (chain_events) and mark the claim from its Claimed event.
    receipt = w3.eth.get_transaction_receipt(tx_hash)
    ts = int(w3.eth.get_block(receipt["blockNumber"])["timestamp"])
    for ev in dd.events.Claimed().process_receipt(receipt):
        mark_claimed(db, d, ev["args"]["account"], int(ev["args"]["amount"]), tx_hash, ts)
    db.commit()
    try:
        from app.services.aml.indexer import index_receipt

        index_receipt(db, receipt)
    except Exception:  # noqa: BLE001 - bookkeeping only, the claim itself succeeded
        db.rollback()
    asset = db.get(RealEstate, d.real_estate_id)
    notify(
        db,
        user.id,
        "dividend",
        f"Đã nhận lợi nhuận {asset.symbol if asset else ''} ({d.period_label})".strip(),
        f"{fmt_usdc(p.amount)} đã được chuyển về ví của bạn qua bảng phân bổ xác thực.",
        title_en=f"Dividend claimed: {asset.symbol if asset else ''} ({d.period_label})".strip(),
        message_en=f"{fmt_usdc(p.amount)} has been transferred to your wallet via Verified Distribution.",
        tx_hash=tx_hash,
        link="/dashboard/dividends",
    )
    db.refresh(p)
    return {"tx_hash": tx_hash, "status": p.status, "amount": p.amount, "distribution_id": d.id}


@router.post("/{dist_id}/reclaim")
def reclaim(dist_id: int, issuer: User = Depends(require_role("issuer")), db: Session = Depends(get_db)):
    d = db.get(DividendDistribution, dist_id)
    if d is None or d.mode != "merkle" or d.distributed_by != issuer.id:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đợt chia lợi nhuận của bạn.", "Your dividend distribution was not found."))
    if d.status == "reclaimed":
        raise HTTPException(status_code=400, detail=revert_detail("AlreadyReclaimed(uint256)"))
    dd = _distributor(d)
    w3 = get_web3()
    if d.deadline is not None and int(w3.eth.get_block("latest")["timestamp"]) <= int(d.deadline):
        raise HTTPException(status_code=400, detail=revert_detail("ClaimStillOpen(uint256,uint64)"))
    try:
        tx_hash = send_address_tx(
            address=issuer.address,
            role_label=issuer.role_label,
            user_id=issuer.id,
            action="reclaimDividend",
            contract_name="DividendDistributor",
            fn=dd.functions.reclaim(int(d.onchain_id)),
            db=db,
        )
    except (ChainError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    receipt = w3.eth.get_transaction_receipt(tx_hash)
    for ev in dd.events.Reclaimed().process_receipt(receipt):
        d.reclaimed_amount = str(int(ev["args"]["amount"]))
    d.status = "reclaimed"
    d.reclaim_tx = tx_hash
    db.commit()
    return _dist_dict(d, db, with_payouts=True)


@router.post("/sync")
def sync(
    _: User = Depends(require_role("admin", "compliance", "issuer", "investor")),
    db: Session = Depends(get_db),
):
    """Pull DividendDistributor events into chain_events and mark claims (also claims sent with cast)."""
    if not load_deployments().get("DividendDistributor"):
        return {"inserted": 0, "changed": 0}
    return sync_dividends(db)


def _try_sync(db: Session) -> None:
    try:
        if load_deployments().get("DividendDistributor"):
            sync_dividends(db)
    except Exception:  # noqa: BLE001 - listing must still work when the chain is down
        db.rollback()


def _period_report_brief(db: Session, report_id: int | None) -> dict | None:
    if not report_id:
        return None
    from app.models.db import PeriodReport

    r = db.get(PeriodReport, report_id)
    if r is None:
        return None
    return {
        "id": r.id,
        "period": r.period,
        "status": r.status,
        "report_sha256": r.report_sha256,
        "report_uri": r.report_uri,
        "distributable_raw": r.distributable_raw,
    }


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
        "mode": d.mode or "push",
        "onchain_id": d.onchain_id,
        "distributor_address": d.distributor_address,
        "merkle_root": d.merkle_root,
        "deadline": d.deadline,
        "create_tx": d.create_tx,
        "claimed_amount": d.claimed_amount or "0",
        "reclaimed_amount": d.reclaimed_amount,
        "reclaim_tx": d.reclaim_tx,
        "period_report_id": getattr(d, "period_report_id", None),
        "period_report": _period_report_brief(db, getattr(d, "period_report_id", None)),
        "tax_bps": int(getattr(d, "tax_bps", 0) or 0),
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
                "gross_raw": r.gross_raw,
                "tax_raw": r.tax_raw,
                "net_raw": r.net_raw,
                "tx_hash": r.tx_hash,
                "status": r.status,
                "error": r.error,
                "claimed_at": r.claimed_at.isoformat() + "Z" if r.claimed_at else None,
            }
            for r in rows
        ]
    return out


@router.get("")
def list_distributions(
    asset_id: int | None = None,
    user: User = Depends(require_role("issuer", "admin", "compliance", "auditor")),
    db: Session = Depends(get_db),
):
    if user.role_label != "auditor":
        _try_sync(db)
    q = db.query(DividendDistribution)
    if asset_id is not None:
        q = q.filter(DividendDistribution.real_estate_id == asset_id)
    if user.role_label == "issuer":
        q = q.filter(DividendDistribution.distributed_by == user.id)
    return [_dist_dict(d, db) for d in q.order_by(DividendDistribution.id.desc()).all()]


@router.get("/mine")
def my_payouts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role_label != "auditor":
        _try_sync(db)
    wallets = _user_wallets(db, user)
    rows = (
        db.query(DividendPayout)
        .filter(DividendPayout.investor_address.in_(wallets))
        .order_by(DividendPayout.id.desc())
        .all()
    )
    out = []
    total = 0
    pending = 0
    for r in rows:
        d = db.get(DividendDistribution, r.distribution_id)
        asset = db.get(RealEstate, d.real_estate_id) if d else None
        if r.status in ("paid", "claimed"):
            total += int(r.amount)
        claimable = 0
        if r.status == "claimable":
            claimable = int(r.amount)
            pending += claimable
        gross = r.gross_raw if r.gross_raw is not None else r.amount
        tax = r.tax_raw if r.tax_raw is not None else "0"
        net = r.net_raw if r.net_raw is not None else r.amount
        zero_reason = None
        if d and d.status == "published":
            zero_reason = r.error or (d.notes.split(" | ")[-1] if d.notes else "Kỳ phân phối 0 đồng")
        out.append(
            {
                "id": r.id,
                "distribution_id": r.distribution_id,
                "period_label": d.period_label if d else None,
                "asset_id": asset.id if asset else None,
                "title": asset.title if asset else None,
                "symbol": asset.symbol if asset else None,
                "snapshot_block": d.snapshot_block if d else None,
                "address": r.investor_address,
                "balance": r.balance,
                "share_bps": r.share_bps,
                "amount": r.amount,
                "gross_raw": gross,
                "tax_raw": tax,
                "net_raw": net,
                "tx_hash": r.tx_hash,
                "status": r.status,
                "created_at": r.created_at.isoformat() + "Z" if r.created_at else None,
                "mode": (d.mode if d else None) or "push",
                "deadline": d.deadline if d else None,
                "dist_status": d.status if d else None,
                "claim_note": r.error if r.status == "claimable" else None,
                "claimable": str(claimable),
                "period_report": _period_report_brief(db, getattr(d, "period_report_id", None) if d else None),
                "tax_bps": int(getattr(d, "tax_bps", 0) or 0) if d else 0,
                "zero_reason": zero_reason,
            }
        )
    return {"total_received": str(total), "total_claimable": str(pending), "items": out}


@router.get("/{dist_id}")
def distribution_detail(
    dist_id: int,
    user: User = Depends(require_role("issuer", "admin", "compliance", "auditor")),
    db: Session = Depends(get_db),
):
    d = db.get(DividendDistribution, dist_id)
    if d is None or (user.role_label == "issuer" and d.distributed_by != user.id):
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đợt chia lợi nhuận.", "Dividend distribution not found."))
    if d.mode == "merkle" and user.role_label != "auditor":
        _try_sync(db)
        db.refresh(d)
    return _dist_dict(d, db, with_payouts=True)


@router.get("/{dist_id}/tree")
def distribution_tree(dist_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Full Merkle tree (OpenZeppelin standard-v1 JSON): anyone logged in can recompute the root."""
    d = db.get(DividendDistribution, dist_id)
    if d is None or d.mode != "merkle" or not d.tree_json:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy dữ liệu bảng phân bổ xác thực của đợt này.", "Verified distribution data not found for this payout."))
    return json.loads(d.tree_json)
