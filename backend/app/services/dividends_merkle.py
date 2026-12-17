"""Merkle (pull) dividends: snapshot -> allocation -> tree, and claim bookkeeping.

Flow (contracts/src/DividendDistributor.sol):
1. plan(): balances of the AssetToken at `snapshot_block`, rebuilt from Transfer logs and
   cross-checked with eth_call when the node still has that state (services/holders.py).
2. Tokens escrowed by the Marketplace are credited to their sellers (holders.with_escrow_owners).
   Eligible holders = everyone except ISSUER_ROLE wallets (unsold treasury) and contracts.
   Frozen / no-longer-KYC holders stay in the tree: the contract refuses their claim until
   Compliance clears them, and after the deadline the issuer reclaims what is left.
3. allocate(): pro rata with the largest-remainder rule, so the leaves add up to exactly `total`.
4. build_tree(): OpenZeppelin StandardMerkleTree layout; the root goes on-chain, every holder
   gets its proof from the API.
5. Claims are marked from DividendDistributor events stored in chain_events by the indexer
   (services/aml/indexer.py), whoever sent the claim (UI, cast, another relayer).
"""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session
from web3 import Web3

from app.core.i18n import tr
from app.models.db import ChainEvent, DividendDistribution, DividendPayout, RealEstate
from app.services.chain import asset_token, contract, get_web3
from app.services.holders import snapshot_balances, token_start_block, with_escrow_owners
from app.services.merkle import allocate, build_tree
from app.services.notify import user_by_address

BPS = 10_000


def merkle_plan(row: RealEstate, total: int, db: Session, snapshot_block: int | None = None) -> dict:
    """Snapshot + allocation + tree. No transaction."""
    w3 = get_web3()
    token = asset_token(row.token_address)
    registry = contract("IdentityRegistry")
    issuer_role = token.functions.ISSUER_ROLE().call()
    head = int(w3.eth.block_number)
    block = head if snapshot_block is None else int(snapshot_block)
    if block < 0 or block > head:
        raise ValueError(
            tr(f"Thời điểm chốt danh sách phải nằm trong khoảng [0, {head}].", f"Snapshot block must be between 0 and {head}.")
        )
    start = min(token_start_block(w3, row.create_tx_hash), block)
    balances, check = snapshot_balances(token, block, start)
    # Tokens listed on the Marketplace sit in its escrow but still belong to the seller.
    balances = with_escrow_owners(balances, row.token_address, block)

    eligible: dict[str, int] = {}
    info: dict[str, dict] = {}
    excluded: list[dict] = []
    for addr, bal in balances.items():
        user = user_by_address(db, addr)
        who = {
            "address": addr,
            "balance": str(bal),
            "user_id": user.id if user else None,
            "display_name": user.display_name if user else None,
        }
        if token.functions.hasRole(issuer_role, addr).call():
            excluded.append({**who, "reason": tr("Ví phát hành (kho token chưa bán)", "Issuer treasury wallet (unsold tokens)")})
            continue
        code = w3.eth.get_code(addr)
        if code and len(code) > 0:
            excluded.append({**who, "reason": tr("Ví hệ thống, không thể nhận trực tiếp", "System contract address, cannot claim directly")})
            continue
        blocked = None
        if token.functions.isFrozen(addr).call():
            blocked = tr(
                "Tài khoản đang bị tạm khóa: bạn chỉ có thể nhận sau khi bộ phận tuân thủ mở khóa.",
                "Account is frozen: you can claim once compliance lifts the freeze.",
            )
        elif not registry.functions.isVerified(addr).call():
            blocked = tr(
                "Ví chưa được xác minh KYC: bạn chỉ có thể nhận sau khi hoàn tất xác minh lại.",
                "Wallet is not KYC verified: you can claim once re-verified.",
            )
        eligible[addr] = bal
        info[addr] = {**who, "claim_blocked": blocked}

    supply = sum(eligible.values())
    amounts = allocate(total, eligible)
    leaves = {a: v for a, v in amounts.items() if v > 0}
    tree = build_tree(leaves) if leaves else None
    payouts = []
    for addr, bal in eligible.items():
        amt = amounts[addr]
        payouts.append(
            {
                **info[addr],
                "share_bps": bal * BPS // supply if supply else 0,
                "amount": str(amt),
                "proof": tree.proof(addr) if (tree and amt > 0) else [],
            }
        )
    distributed = sum(leaves.values())
    return {
        "mode": "merkle",
        "asset_id": row.id,
        "symbol": row.symbol,
        "snapshot_block": block,
        "snapshot_check": check,
        "head_block": head,
        "total_supply": str(sum(balances.values())),
        "eligible_supply": str(supply),
        "total_amount": str(total),
        "distributed_amount": str(distributed),
        "dust": str(total - distributed),
        "merkle_root": tree.root if tree else None,
        "leaves": len(leaves),
        "payouts": payouts,
        "excluded": excluded,
        "_tree": tree,
    }


# ------------------------------------------------------------------ claim bookkeeping


def _payload(ev: ChainEvent) -> dict:
    try:
        return json.loads(ev.payload or "{}")
    except ValueError:
        return {}


def apply_dividend_events(db: Session) -> int:
    """Mark claims / reclaims from indexed DividendDistributor events. Idempotent."""
    changed = 0
    by_key = {
        ((d.distributor_address or "").lower(), int(d.onchain_id)): d
        for d in db.query(DividendDistribution).filter(DividendDistribution.mode == "merkle").all()
        if d.onchain_id is not None and d.distributor_address
    }
    if not by_key:
        return 0
    rows = (
        db.query(ChainEvent)
        .filter(ChainEvent.event_name.in_(["DividendClaimed", "DividendReclaimed"]))
        .order_by(ChainEvent.block_number, ChainEvent.log_index)
        .all()
    )
    for ev in rows:
        dist_id = _payload(ev).get("distributionId")
        d = by_key.get(((ev.contract or "").lower(), int(dist_id))) if dist_id is not None else None
        if d is None:
            continue
        if ev.event_name == "DividendClaimed":
            if mark_claimed(db, d, ev.to_addr or "", int(ev.amount or 0), ev.tx_hash, ev.block_timestamp):
                changed += 1
        elif ev.event_name == "DividendReclaimed" and d.status != "reclaimed":
            d.status = "reclaimed"
            d.reclaimed_amount = str(int(ev.amount or 0))
            d.reclaim_tx = ev.tx_hash
            changed += 1
    db.commit()
    return changed


def mark_claimed(db: Session, d: DividendDistribution, account: str, amount: int, tx_hash: str, ts: int | None) -> bool:
    if not account:
        return False
    addr = Web3.to_checksum_address(account)
    p = (
        db.query(DividendPayout)
        .filter(DividendPayout.distribution_id == d.id, DividendPayout.investor_address == addr)
        .one_or_none()
    )
    if p is None or p.status == "claimed":
        return False
    p.status = "claimed"
    p.tx_hash = tx_hash
    p.claimed_at = datetime.utcfromtimestamp(ts) if ts else datetime.utcnow()
    p.error = None if int(p.amount) == amount else f"on-chain amount {amount} != {p.amount}"
    d.claimed_amount = str(int(d.claimed_amount or "0") + amount)
    return True


def refresh_status(db: Session, now_ts: int) -> None:
    for d in (
        db.query(DividendDistribution)
        .filter(DividendDistribution.mode == "merkle", DividendDistribution.status == "open")
        .all()
    ):
        if d.deadline is not None and now_ts > int(d.deadline):
            d.status = "closed"
    db.commit()


def sync_dividends(db: Session) -> dict:
    """Index DividendDistributor events (only those cursors) and apply them."""
    from app.services.aml.indexer import _cursor, dividend_distributor_addresses, index_from_chain

    merkle = db.query(DividendDistribution).filter(DividendDistribution.mode == "merkle").all()
    if not merkle:
        return {"inserted": 0, "changed": 0}
    # First run per contract: start at its first distribution's block instead of scanning from genesis.
    for addr in dividend_distributor_addresses(db):
        blocks = [
            d.create_block
            for d in merkle
            if d.create_block and (d.distributor_address or "").lower() == addr.lower()
        ]
        if not blocks:
            continue
        for name in ("DividendCreated", "DividendClaimed", "DividendReclaimed"):
            cur = _cursor(db, f"{name}:{addr}", addr)
            if int(cur.last_block) < 0:
                cur.last_block = min(blocks) - 1
    db.flush()
    indexed = index_from_chain(db, only_prefixes=("Dividend",))
    changed = apply_dividend_events(db)
    w3 = get_web3()
    refresh_status(db, int(w3.eth.get_block("latest")["timestamp"]))
    return {"inserted": indexed.get("inserted", 0), "changed": changed, "head": indexed.get("head")}
