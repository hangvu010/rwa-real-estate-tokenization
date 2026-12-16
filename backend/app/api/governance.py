"""Holder governance + admin multisig / timelock (docs/quan-tri-timelock-multisig.md).

Holder side (per asset): enable governance, fund the treasury (the asset's timelock), propose,
vote, queue, execute. Admin side: hand the admin roles over to AdminTimelock + AdminMultisig, then
submit / confirm (on-chain or EIP-712 signature) / execute multisig transactions and execute the
timelocked operations they schedule. Lab keys sign server-side like the rest of the app.
"""

from __future__ import annotations

import json
import time
from typing import Literal

from eth_account import Account
from eth_account.messages import encode_typed_data
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_tokens, fmt_usdc, parse_positive_int
from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import (
    GovernanceAsset,
    GovernanceProposal,
    GovernanceVote,
    MultisigTransaction,
    RealEstate,
    User,
    get_db,
)
from app.services import governance as gov
from app.services import governance_motions as motions
from app.services.auth import get_current_user, require_role
from app.services.chain import (
    asset_token,
    contract,
    get_web3,
    load_deployments,
    send_address_tx,
    send_role_tx,
)
from app.services.notify import notify_role, user_by_address
from app.services.wallet import submitted_tx_hashes

router = APIRouter(prefix="/governance", tags=["governance"])

ZERO32 = b"\x00" * 32


def _guard(fn):
    """Map GovernanceError to HTTP."""
    try:
        return fn()
    except gov.GovernanceError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


def _asset_row(asset_id: int, db: Session) -> RealEstate:
    row = db.get(RealEstate, asset_id)
    if not row or not row.token_address:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Asset or token not found."))
    return row


def _ga(asset_id: int, db: Session) -> GovernanceAsset:
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.real_estate_id == asset_id).one_or_none()
    if ga is None:
        raise HTTPException(
            status_code=409,
            detail=tr(
                'Tài sản này chưa bật biểu quyết. Nhà phát hành cần bấm "Bật biểu quyết" trước.',
                'Governance voting is not enabled for this asset yet. The Issuer must enable it first.',
            ),
        )
    return ga


def _wire_governor_marketplace(ga: GovernanceAsset, *, user: User, db: Session) -> str | None:
    """Admin setMarketplace when factory did not auto-wire. Soft-skip if chain/ABI unavailable.

    `send_role_tx` → `record_tx` already commits the AuditSign row.
    """
    import logging

    log = logging.getLogger("rwa.governance")
    try:
        market_addr = load_deployments().get("Marketplace")
        if not market_addr:
            return None
        gov_c = contract("AssetGovernor", address=ga.governor_address)
        try:
            current = gov_c.functions.marketplace().call()
        except Exception as exc:  # noqa: BLE001 — old ABI without marketplace()/setMarketplace
            log.warning("Marketplace wire skipped (no marketplace() on governor): %s", exc)
            return None
        if current and int(current, 16) != 0:
            return None
        return send_role_tx(
            role="admin",
            user_id=user.id if user.role_label == "admin" else None,
            action="governance:setMarketplace",
            contract_name="AssetGovernor",
            fn=gov_c.functions.setMarketplace(Web3.to_checksum_address(market_addr)),
            db=db,
        )
    except Exception as exc:  # noqa: BLE001 — unit tests / offline lab must not 500 on enable
        log.warning("Marketplace wire skipped: %s", exc)
        return None


def _receipt(tx_hash: str):
    return get_web3().eth.get_transaction_receipt(tx_hash)


def _apply_governor_receipt(db: Session, ga: GovernanceAsset, tx_hash: str) -> list[str]:
    from web3.logs import DISCARD

    g = gov.governor_of(ga)
    rcpt = _receipt(tx_hash)
    seen = []
    for name in gov.GOVERNOR_EVENTS:
        for ev in getattr(g.events, name)().process_receipt(rcpt, errors=DISCARD):
            gov.apply_governor_event(db, ga, name, ev)
            seen.append(name)
    db.commit()
    return seen


def _sync(db: Session) -> None:
    try:
        gov.sync_governance(db)
    except Exception:  # noqa: BLE001 - a stale cache must never break the page
        db.rollback()


# =========================================================================== overview


@router.get("/overview")
def overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_settings()
    if not gov.governance_available():
        return {"available": False, "chain": s.chain}

    def build():
        w3 = get_web3()
        ms = gov.multisig()
        tl = gov.admin_timelock()
        labels = gov.signer_labels()
        owners = ms.functions.getOwners().call()
        return {
            "available": True,
            "chain": s.chain,
            "current_block": int(w3.eth.block_number),
            "now": int(w3.eth.get_block("latest")["timestamp"]),
            "config": gov.factory_config(),
            "factory": gov.gov_factory().address,
            "multisig": {
                "address": ms.address,
                "threshold": int(ms.functions.threshold().call()),
                "owners": [{"address": o, "label": labels.get(o, "owner")} for o in owners],
            },
            "admin_timelock": {"address": tl.address, "delay_seconds": int(tl.functions.getMinDelay().call())},
            "handover": gov.handover_status(db) if user.role_label == "admin" else None,
            "lab_time_travel": s.chain == "anvil",
        }

    return _guard(build)


# =========================================================================== assets


@router.get("/assets")
def list_assets(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _guard(gov.require_available)
    if user.role_label != "auditor":
        _sync(db)
    out = []
    for row in db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).order_by(RealEstate.id).all():
        ga = db.query(GovernanceAsset).filter(GovernanceAsset.real_estate_id == row.id).one_or_none()
        item = {
            "asset_id": row.id,
            "title": row.title,
            "symbol": row.symbol,
            "token_address": row.token_address,
            "enabled": ga is not None,
            "supports_votes": gov.token_supports_votes(row.token_address),
        }
        if ga is not None:
            item.update(gov.asset_live(ga))
            item["treasury_display"] = fmt_usdc(item["treasury_musdc"])
            item["votable_display"] = fmt_tokens(item["votable_supply"], row.symbol)
            if user.address:
                token = asset_token(row.token_address)
                item["my_votes"] = str(int(token.functions.getVotes(Web3.to_checksum_address(user.address)).call()))
        out.append(item)
    if user.role_label != "auditor":
        db.commit()
    else:
        db.rollback()
    return out


@router.post("/assets/{asset_id}/enable")
def enable_governance(asset_id: int, user: User = Depends(require_role("issuer", "admin")), db: Session = Depends(get_db)):
    _guard(gov.require_available)
    row = _asset_row(asset_id, db)
    issuer_id = getattr(row, "issuer_id", None)
    if user.role_label == "issuer" and issuer_id is not None and issuer_id != user.id:
        raise HTTPException(
            status_code=403,
            detail=tr(
                "Chỉ Nhà phát hành của tài sản này mới có thể bật biểu quyết.",
                "Only this asset's Issuer can enable governance voting.",
            ),
        )
    existing = db.query(GovernanceAsset).filter(GovernanceAsset.real_estate_id == row.id).one_or_none()
    if existing:
        return {"asset_id": row.id, "already": True, **gov.asset_live(existing)}
    token = Web3.to_checksum_address(row.token_address)

    def _pick_and_create():
        factory_key, f = gov.gov_factory_for_token(token)
        tx = send_address_tx(
            address=user.address, role_label=user.role_label, user_id=user.id, action="governance:enable",
            contract_name=factory_key, fn=f.functions.createGovernance(token), db=db,
        )
        return f, tx

    f, tx = _guard(_pick_and_create)
    from web3.logs import DISCARD

    rcpt = _receipt(tx)
    ga = None
    for ev in f.events.GovernanceCreated().process_receipt(rcpt, errors=DISCARD):
        a = ev["args"]
        ga = gov.upsert_governance_asset(
            db, asset=a["asset"], governor=a["governor"], timelock=a["timelock"], record=a["record"],
            tx=tx, block=int(rcpt["blockNumber"]), factory_address=f.address,
        )
    db.commit()
    if ga is None:
        raise HTTPException(
            status_code=500,
            detail=tr(
                "Không thể xác nhận sự kiện kích hoạt biểu quyết từ hệ thống.",
                "Could not read the governance activation event from the network.",
            ),
        )

    # P2-04: ensure escrow votes are wired (factory auto-wires when marketplace was set at deploy;
    # labs that enabled governance before that still get an admin setMarketplace here).
    wire_tx = _wire_governor_marketplace(ga, user=user, db=db)

    out = {"asset_id": row.id, "tx_hash": tx, "gas_used": int(rcpt["gasUsed"]), **gov.asset_live(ga)}
    if wire_tx:
        out["marketplace_tx_hash"] = wire_tx
    return out


class AmountBody(BaseModel):
    amount: str  # raw mUSDC (6 decimals)


@router.post("/assets/{asset_id}/treasury")
def fund_treasury(asset_id: int, body: AmountBody, user: User = Depends(require_role("issuer")), db: Session = Depends(get_db)):
    """Issuer moves rental income into the asset's treasury (its timelock). Only a passed proposal
    can spend it afterwards."""
    row = _asset_row(asset_id, db)
    issuer_id = getattr(row, "issuer_id", None)
    if issuer_id is not None and issuer_id != user.id:
        raise HTTPException(
            status_code=403,
            detail=tr(
                "Chỉ Nhà phát hành của tài sản này mới có thể nạp quỹ.",
                "Only this asset's Issuer can fund the treasury.",
            ),
        )
    ga = _ga(asset_id, db)
    amount = parse_positive_int(body.amount, "amount")
    usdc = contract("MockUSDC")
    bal = int(usdc.functions.balanceOf(Web3.to_checksum_address(user.address)).call())
    if bal < amount:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Ví Nhà phát hành chỉ còn {fmt_usdc(bal)} mUSDC. Bạn có thể nhận thêm tiền thử nghiệm nếu cần.",
                f"Issuer wallet balance is only {fmt_usdc(bal)} mUSDC. You can request more demo funds if needed.",
            ),
        )
    tx = send_address_tx(
        address=user.address, role_label=user.role_label, user_id=user.id, action="governance:fund_treasury",
        contract_name="MockUSDC", fn=usdc.functions.transfer(Web3.to_checksum_address(ga.timelock_address), amount), db=db,
    )
    return {"asset_id": asset_id, "tx_hash": tx, **gov.asset_live(ga)}


# =========================================================================== proposals


class ActionSpec(BaseModel):
    type: Literal["treasury_payout", "set_status", "set_manager", "record_decision"]
    recipient: str | None = None
    recipient_user_id: int | None = None
    amount: str | None = None
    status: str | None = None
    manager: str | None = None
    manager_user_id: int | None = None
    name: str = ""
    note: str = ""
    document_hash: str | None = None


class ProposeBody(BaseModel):
    asset_id: int
    title: str = Field(min_length=4, max_length=160)
    body: str = Field(default="", max_length=4000)
    actions: list[ActionSpec] = Field(min_length=1, max_length=5)


def _resolve_actions(db: Session, actions: list[ActionSpec]) -> list[dict]:
    out = []
    for a in actions:
        d = a.model_dump()
        for key, uid_key in (("recipient", "recipient_user_id"), ("manager", "manager_user_id")):
            if d.get(uid_key):
                u = db.get(User, d[uid_key])
                if not u or not u.address:
                    raise HTTPException(
                        status_code=404,
                        detail=tr("Không tìm thấy tài khoản người nhận.", "Recipient account not found."),
                    )
                d[key] = u.address
        if d["type"] == "treasury_payout":
            if not d.get("recipient"):
                raise HTTPException(status_code=400, detail=tr("Vui lòng nhập ví nhận tiền.", "Recipient wallet address is required."))
            d["amount"] = str(parse_positive_int(d.get("amount") or "", "amount"))
        if d["type"] == "set_manager" and not d.get("manager"):
            raise HTTPException(
                status_code=400,
                detail=tr("Vui lòng nhập ví đơn vị quản lý mới.", "New property manager wallet address is required."),
            )
        out.append(d)
    return out


def _description(body: ProposeBody) -> str:
    text = f"# {body.title.strip()}"
    if body.body.strip():
        text += "\n\n" + body.body.strip()
    return text


@router.post("/proposals")
def propose(body: ProposeBody, user: User = Depends(require_role("investor", "issuer")), db: Session = Depends(get_db)):
    _guard(gov.require_available)
    ga = _ga(body.asset_id, db)
    actions = _resolve_actions(db, body.actions)
    targets, values, calldatas, summary = _guard(lambda: gov.build_actions(ga, actions))
    g = gov.governor_of(ga)
    description = _description(body)
    pid = int(g.functions.hashProposal(targets, values, calldatas, Web3.keccak(text=description)).call())
    if not submitted_tx_hashes() and int(g.functions.proposalSnapshot(pid).call()) != 0:
        raise HTTPException(
            status_code=409,
            detail=tr(
                "Đã tồn tại đề xuất trùng khớp (cùng tiêu đề, nội dung và hành động).",
                "An identical proposal (same title, body, and actions) already exists.",
            ),
        )
    tx = send_address_tx(
        address=user.address, role_label=user.role_label, user_id=user.id, action="governance:propose",
        contract_name="AssetGovernor", fn=g.functions.propose(targets, values, calldatas, description), db=db,
    )
    _apply_governor_receipt(db, ga, tx)
    row = gov._proposal_row(db, ga, pid)
    if row is not None:
        row.actions_json = json.dumps(summary)
        db.commit()
    asset = db.get(RealEstate, ga.real_estate_id)
    notify_role(
        db,
        "investor",
        "governance",
        f"Đề xuất mới cho {asset.symbol}",
        body.title,
        link="/dashboard/governance",
        title_en=f"New proposal for {asset.symbol}",
        message_en=body.title,
    )
    gas = int(_receipt(tx)["gasUsed"])
    return {"tx_hash": tx, "gas_used": gas, **_proposal_out(db, row, user)} if row else {"tx_hash": tx, "gas_used": gas}


def _proposal_out(db: Session, row: GovernanceProposal, user: User | None, with_votes: bool = False) -> dict:
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one()
    asset = db.get(RealEstate, row.real_estate_id)
    live = gov.proposal_live(ga, row, user.address if user and user.address else None)
    proposer_user = user_by_address(db, row.proposer)
    title, _, rest = row.description.partition("\n")
    out = {
        "id": row.id,
        "asset_id": row.real_estate_id,
        "symbol": asset.symbol if asset else "",
        "asset_title": asset.title if asset else "",
        "proposal_id": row.proposal_id,
        "proposer": row.proposer,
        "proposer_name": proposer_user.display_name if proposer_user else None,
        "title": title.removeprefix("# ").strip(),
        "body": rest.strip(),
        "actions": json.loads(row.actions_json or "[]"),
        "create_tx": row.create_tx,
        "queue_tx": row.queue_tx,
        "execute_tx": row.execute_tx,
        "cancel_tx": row.cancel_tx,
        "governor": row.governor_address,
        "timelock": ga.timelock_address,
        **live,
    }
    for a in out["actions"]:
        for key in ("recipient", "manager"):
            if a.get(key):
                u = user_by_address(db, a[key])
                a[f"{key}_name"] = u.display_name if u else None
        if a.get("type") == "treasury_payout":
            a["amount_display"] = fmt_usdc(a["amount"])
        if a.get("type") == "set_status":
            a["status_label"] = gov.property_status_label(a["status"])
    # A holder can propose straight on the Governor and leave out the oracle guard the backend
    # prepends to a ForSale action (docs/dinh-gia-ai-oracle.md, audit M-2): say so, so the board
    # can veto it (cancel_proposal, fast path) while it waits in the timelock.
    guarded = False
    out["missing_valuation_guard"] = False
    for a in out["actions"]:
        if a.get("type") == "require_fresh_appraisal":
            guarded = True
        elif a.get("type") == "set_status" and a.get("status") == "ForSale" and not guarded:
            out["missing_valuation_guard"] = True
    if guarded:
        out["sale_appraisal"] = gov.sale_appraisal_status(ga.token_address)
    if with_votes:
        votes = db.query(GovernanceVote).filter(GovernanceVote.proposal_row_id == row.id).order_by(GovernanceVote.id).all()
        out["votes"] = []
        for v in votes:
            u = user_by_address(db, v.voter)
            out["votes"].append(
                {
                    "voter": v.voter,
                    "voter_name": u.display_name if u else None,
                    "support": v.support,
                    "support_label": gov.support_label(v.support),
                    "weight": v.weight,
                    "weight_display": fmt_tokens(v.weight, asset.symbol if asset else ""),
                    "reason": v.reason,
                    "tx_hash": v.tx_hash,
                }
            )
    return out


@router.get("/proposals")
def list_proposals(asset_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _guard(gov.require_available)
    if user.role_label != "auditor":
        _sync(db)
    q = db.query(GovernanceProposal)
    if asset_id is not None:
        q = q.filter(GovernanceProposal.real_estate_id == asset_id)
    # Exclude P2-07 off-chain motion placeholders (`motion:…`) from the on-chain list.
    q = q.filter(~GovernanceProposal.proposal_id.like("motion:%"))
    rows = q.order_by(GovernanceProposal.id.desc()).limit(100).all()
    out = [_proposal_out(db, r, user) for r in rows]
    if user.role_label != "auditor":
        db.commit()
    else:
        db.rollback()
    return out


@router.get("/proposals/{row_id}")
def get_proposal(row_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _guard(gov.require_available)
    if user.role_label != "auditor":
        _sync(db)
    row = db.get(GovernanceProposal, row_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đề xuất.", "Proposal not found."))
    out = _proposal_out(db, row, user, with_votes=True)
    if user.role_label != "auditor":
        db.commit()
    else:
        db.rollback()
    return out


class VoteBody(BaseModel):
    support: Literal["for", "against", "abstain"]
    reason: str = Field(default="", max_length=500)


@router.post("/proposals/{row_id}/vote")
def vote(row_id: int, body: VoteBody, user: User = Depends(require_role("investor", "issuer")), db: Session = Depends(get_db)):
    row = db.get(GovernanceProposal, row_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đề xuất.", "Proposal not found."))
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one()
    g = gov.governor_of(ga)
    pid = int(row.proposal_id)
    state = gov.STATES[int(g.functions.state(pid).call())]
    if state != "Active":
        msg = (
            tr(
                "Đề xuất chưa mở bỏ phiếu (đang chờ đến thời điểm chốt quyền biểu quyết).",
                "Voting has not opened for this proposal yet (waiting for the voting snapshot).",
            )
            if state == "Pending"
            else tr(
                f"Đề xuất không còn mở bỏ phiếu (trạng thái hiện tại: {state}).",
                f"Voting is no longer open for this proposal (current status: {state}).",
            )
        )
        raise HTTPException(status_code=409, detail=msg)
    # Non-custodial retry: the wallet already mined this vote, so hasVoted is true; the submitted
    # hash is verified against this exact call in send_address_tx below.
    if not submitted_tx_hashes() and user.address and g.functions.hasVoted(pid, gov.cs(user.address)).call() is True:
        raise HTTPException(
            status_code=409,
            detail=tr("Bạn đã bỏ phiếu cho đề xuất này rồi.", "You have already voted on this proposal."),
        )
    support = gov.SUPPORT[body.support]
    fn = g.functions.castVoteWithReason(pid, support, body.reason) if body.reason else g.functions.castVote(pid, support)
    tx = send_address_tx(
        address=user.address, role_label=user.role_label, user_id=user.id, action=f"governance:vote:{body.support}",
        contract_name="AssetGovernor", fn=fn, db=db,
    )
    try:
        _apply_governor_receipt(db, ga, tx)
    except IntegrityError:
        # The vote is already on-chain and cached (e.g. a concurrent sync indexed the same VoteCast).
        db.rollback()
    return {"tx_hash": tx, "gas_used": int(_receipt(tx)["gasUsed"]), **_proposal_out(db, row, user)}


DUPLICATE_VOTE_MSG = "Bạn đã bỏ phiếu cho đề xuất này rồi (You have already voted on this proposal)"


def _proposal_call_args(row: GovernanceProposal):
    targets = [Web3.to_checksum_address(t) for t in json.loads(row.targets_json)]
    values = [int(v) for v in json.loads(row.values_json)]
    calldatas = [bytes.fromhex(c.removeprefix("0x")) for c in json.loads(row.calldatas_json)]
    return targets, values, calldatas, Web3.keccak(text=row.description)


def _keyed_sender(user: User):
    """Queue / execute are permissionless on-chain; lab wallets of admin/compliance users exist too."""
    return user.address


@router.post("/proposals/{row_id}/queue")
def queue(
    row_id: int,
    user: User = Depends(require_role("admin", "compliance", "issuer", "investor")),
    db: Session = Depends(get_db),
):
    row = db.get(GovernanceProposal, row_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đề xuất.", "Proposal not found."))
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one()
    g = gov.governor_of(ga)
    if not submitted_tx_hashes():
        state = gov.STATES[int(g.functions.state(int(row.proposal_id)).call())]
        if state != "Succeeded":
            raise HTTPException(
                status_code=409,
                detail=tr(
                    f"Chỉ có thể đưa vào hàng chờ thực thi các đề xuất đã được thông qua (hiện tại: {state}).",
                    f"Only approved proposals can be queued for execution (current status: {state}).",
                ),
            )
    tx = send_address_tx(
        address=_keyed_sender(user), role_label=user.role_label, user_id=user.id, action="governance:queue",
        contract_name="AssetGovernor", fn=g.functions.queue(*_proposal_call_args(row)), db=db,
    )
    _apply_governor_receipt(db, ga, tx)
    return {"tx_hash": tx, "gas_used": int(_receipt(tx)["gasUsed"]), **_proposal_out(db, row, user)}


@router.post("/proposals/{row_id}/execute")
def execute(
    row_id: int,
    user: User = Depends(require_role("admin", "compliance", "issuer", "investor")),
    db: Session = Depends(get_db),
):
    row = db.get(GovernanceProposal, row_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đề xuất.", "Proposal not found."))
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one()
    g = gov.governor_of(ga)
    pid = int(row.proposal_id)
    if not submitted_tx_hashes():
        state = gov.STATES[int(g.functions.state(pid).call())]
        if state != "Queued":
            raise HTTPException(
                status_code=409,
                detail=tr(
                    f"Chỉ có thể thực thi đề xuất đang ở hàng chờ (hiện tại: {state}).",
                    f"Only queued proposals can be executed (current status: {state}).",
                ),
            )
        eta = int(g.functions.proposalEta(pid).call())
        now = int(get_web3().eth.get_block("latest")["timestamp"])
        if now < eta:
            raise HTTPException(
                status_code=409,
                detail=tr(
                    f"Chưa hết thời gian chờ thực thi: còn {eta - now} giây.",
                    f"Waiting period has not finished yet: {eta - now} seconds remaining.",
                ),
            )
        actions = json.loads(row.actions_json or "[]")
        if any(a.get("type") == "require_fresh_appraisal" for a in actions):
            appr = gov.sale_appraisal_status(ga.token_address)
            if appr and appr.get("ok") is False:
                why_vi = {
                    "missing": "tài sản chưa có bản thẩm định giá nào",
                    "expired": "bản thẩm định giá gần nhất đã hết hạn",
                    "flagged": "bản thẩm định giá gần nhất đang bị gắn cờ xem xét",
                }.get(appr.get("reason"), "chưa có bản thẩm định giá còn hiệu lực")
                why_en = {
                    "missing": "the asset has no recorded appraisal",
                    "expired": "the latest appraisal has expired",
                    "flagged": "the latest appraisal is flagged for review",
                }.get(appr.get("reason"), "the asset has no valid appraisal")
                raise HTTPException(
                    status_code=409,
                    detail=tr(
                        f"Chưa thể thực thi đề xuất rao bán: {why_vi}. Vui lòng nhờ thẩm định viên ký và nộp bản thẩm định mới ở trang Định giá, sau đó thực thi lại.",
                        f"Cannot execute the sale proposal: {why_en}. Please record a new appraisal on the Valuation page and try again.",
                    ),
                )
    tx = send_address_tx(
        address=_keyed_sender(user), role_label=user.role_label, user_id=user.id, action="governance:execute",
        contract_name="AssetGovernor", fn=g.functions.execute(*_proposal_call_args(row)), db=db,
    )
    _apply_governor_receipt(db, ga, tx)
    asset = db.get(RealEstate, ga.real_estate_id)
    title_clean = row.description.partition("\n")[0].removeprefix("# ")
    notify_role(
        db,
        "investor",
        "governance",
        f"Đề xuất của {asset.symbol} đã được thực thi",
        title_clean,
        tx_hash=tx,
        link="/dashboard/governance",
        title_en=f"Proposal for {asset.symbol} executed",
        message_en=title_clean,
    )
    return {"tx_hash": tx, "gas_used": int(_receipt(tx)["gasUsed"]), **_proposal_out(db, row, user), "asset": gov.asset_live(ga)}


@router.post("/sync")
def sync(
    _: User = Depends(require_role("admin", "compliance", "issuer", "investor")),
    db: Session = Depends(get_db),
):
    return _guard(lambda: gov.sync_governance(db))


# =========================================================================== P2-07 business motions


def _motion_guard(fn):
    try:
        return fn()
    except motions.MotionError as exc:
        detail: dict | str
        if exc.code:
            detail = {"code": exc.code, "message": str(exc)}
        else:
            detail = str(exc)
        raise HTTPException(status_code=exc.status, detail=detail) from exc
    except gov.GovernanceError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


class MotionCreateBody(BaseModel):
    asset_id: int
    template: Literal[
        "sell_asset",
        "major_renovation",
        "change_manager",
        "change_rent",
        "accept_buyback",
        "new_issuance",
        "confirm_sale",
    ]
    title: str = Field(min_length=4, max_length=160)
    body: str = Field(default="", max_length=4000)
    payload: dict = Field(default_factory=dict)


class MotionCommentBody(BaseModel):
    body: str = Field(min_length=2, max_length=4000)


@router.post("/motions")
def create_motion(body: MotionCreateBody, user: User = Depends(require_role("investor", "issuer")), db: Session = Depends(get_db)):
    row = _motion_guard(
        lambda: motions.create_motion(
            db,
            asset_id=body.asset_id,
            user=user,
            template=body.template,
            title=body.title,
            body=body.body,
            payload=body.payload,
        )
    )
    return motions.motion_out(db, row, user)


@router.get("/motions")
def list_motions(asset_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = _motion_guard(lambda: motions.list_motions(db, asset_id=asset_id, actor=user))
    return [motions.motion_out(db, r, user) for r in rows]


@router.get("/motions/{row_id}")
def get_motion(row_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _motion_guard(lambda: motions.get_motion(db, row_id, actor=user))
    return motions.motion_out(db, row, user)


@router.post("/motions/{row_id}/submit")
def submit_motion(row_id: int, user: User = Depends(require_role("investor", "issuer")), db: Session = Depends(get_db)):
    row = _motion_guard(lambda: motions.submit_motion(db, row_id, user))
    return motions.motion_out(db, row, user)


@router.post("/motions/{row_id}/second")
def second_motion(row_id: int, user: User = Depends(require_role("investor", "issuer")), db: Session = Depends(get_db)):
    row = _motion_guard(lambda: motions.second_motion(db, row_id, user))
    return motions.motion_out(db, row, user)


@router.get("/motions/{row_id}/comments")
def get_motion_comments(row_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = _motion_guard(lambda: motions.list_comments(db, row_id))
    return [motions.comment_out(db, c) for c in rows]


@router.post("/motions/{row_id}/comments")
def post_motion_comment(
    row_id: int,
    body: MotionCommentBody,
    user: User = Depends(require_role("investor", "issuer", "admin", "compliance")),
    db: Session = Depends(get_db),
):
    c = _motion_guard(lambda: motions.add_comment(db, row_id, user, body.body))
    return motions.comment_out(db, c)


@router.post("/motions/{row_id}/open-voting")
def open_motion_voting(
    row_id: int,
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    if not user.address:
        raise HTTPException(status_code=400, detail=tr("Tài khoản chưa liên kết ví.", "Your account does not have a linked wallet."))
    row = db.get(GovernanceProposal, row_id)
    if not row or not row.template:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy đề xuất.", "Proposal not found."))
    ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one()

    def send_tx(fn):
        return send_address_tx(
            address=user.address,
            role_label=user.role_label,
            user_id=user.id,
            action="governance:proposeTyped",
            contract_name="AssetGovernor",
            fn=fn,
            db=db,
        )

    def apply_receipt(tx: str):
        _apply_governor_receipt(db, ga, tx)

    result_row, tx = _motion_guard(
        lambda: motions.open_voting(db, row_id, user, send_tx=send_tx, apply_receipt=apply_receipt)
    )
    out = motions.motion_out(db, result_row, user)
    out["tx_hash"] = tx
    return out


# =========================================================================== lab time travel


class AdvanceBody(BaseModel):
    blocks: int = Field(default=0, ge=0, le=10_000)
    seconds: int = Field(default=0, ge=0, le=90 * 86400)


@router.post("/lab/advance")
def lab_advance(
    body: AdvanceBody,
    _: User = Depends(require_role("admin", "compliance", "issuer", "investor")),
):
    """Anvil only: mine blocks / move time forward so a voting period or a timelock delay can pass
    in a demo. Besu runs on real time (2 s per block), there you just wait."""
    if get_settings().chain != "anvil":
        raise HTTPException(
            status_code=409,
            detail=tr(
                "Tính năng tua nhanh thời gian chỉ hỗ trợ trong môi trường thử nghiệm nội bộ. Mạng hiện tại chạy theo thời gian thực.",
                "Fast-forwarding time is only available in the local demo environment. The current network runs in real time.",
            ),
        )
    w3 = get_web3()
    if body.seconds:
        w3.provider.make_request("evm_increaseTime", [body.seconds])
    blocks = body.blocks or (1 if body.seconds else 0)
    if blocks:
        w3.provider.make_request("anvil_mine", [hex(blocks)])
    head = w3.eth.get_block("latest")
    return {"current_block": int(head["number"]), "now": int(head["timestamp"])}


# =========================================================================== admin multisig


def _admin_targets_for_role(db: Session, role: str) -> tuple[list[tuple[str, object]], str]:
    if role == "compliance":
        return [("IdentityRegistry", contract("IdentityRegistry"))], "COMPLIANCE_ROLE"
    deps = load_deployments()
    targets: list[tuple[str, object]] = [("AssetFactory", contract("AssetFactory")), ("PrimarySale", contract("PrimarySale"))]
    if deps.get("AssetFactoryLegacy"):
        targets.append(("AssetFactoryLegacy", contract("AssetFactory", deps["AssetFactoryLegacy"])))
    if deps.get("OfferingAssetFactory"):
        targets.append(("OfferingAssetFactory", contract("AssetFactory", deps["OfferingAssetFactory"])))
    for r in db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).order_by(RealEstate.id).all():
        targets.append((f"AssetToken:{r.symbol}", asset_token(r.token_address)))
    return targets, "ISSUER_ROLE"


def _data(fn) -> bytes:
    return bytes.fromhex(fn._encode_transaction_data().removeprefix("0x"))


def _supports(address: str, signature: str) -> bool:
    """Contracts from a lab deployed before this feature lack the new functions; the selector is
    a PUSH4 constant in the dispatcher of any contract that has the function."""
    selector = bytes(Web3.keccak(text=signature)[:4])
    return selector in bytes(get_web3().eth.get_code(Web3.to_checksum_address(address)))


class MultisigActionBody(BaseModel):
    action: Literal[
        "pause", "unpause", "grant_role", "revoke_role", "emergency_revoke", "set_governance_config", "cancel_proposal",
        "add_appraiser", "remove_appraiser", "suspend_appraiser",
    ]
    asset_id: int | None = None
    user_id: int | None = None
    role: Literal["issuer", "compliance"] | None = None
    proposal_row_id: int | None = None
    voting_delay_blocks: int | None = None
    voting_period_blocks: int | None = None
    proposal_threshold: str | None = None
    quorum_percent: int | None = None
    timelock_delay_seconds: int | None = None
    # ValuationOracle registry (docs/dinh-gia-ai-oracle.md)
    appraiser: str | None = None
    license_id: str | None = None
    license_days: int | None = None
    note: str = ""


def _schedule_on_admin_timelock(targets: list[str], payloads: list[bytes]) -> tuple[str, bytes, dict]:
    """Return (to, data, timelock call info) for a multisig tx that schedules on AdminTimelock."""
    tl = gov.admin_timelock()
    delay = int(tl.functions.getMinDelay().call())
    salt = Web3.keccak(text=f"rwa-admin:{time.time_ns()}")
    values = [0] * len(targets)
    if len(targets) == 1:
        data = _data(tl.functions.schedule(targets[0], 0, payloads[0], ZERO32, salt, delay))
        op_id = tl.functions.hashOperation(targets[0], 0, payloads[0], ZERO32, salt).call()
    else:
        data = _data(tl.functions.scheduleBatch(targets, values, payloads, ZERO32, salt, delay))
        op_id = tl.functions.hashOperationBatch(targets, values, payloads, ZERO32, salt).call()
    info = {
        "targets": targets,
        "values": [str(v) for v in values],
        "payloads": ["0x" + p.hex() for p in payloads],
        "predecessor": "0x" + ZERO32.hex(),
        "salt": "0x" + bytes(salt).hex(),
        "delay": delay,
    }
    return tl.address, data, {"op_id": "0x" + bytes(op_id).hex(), "call": info}


def _build_multisig_action(db: Session, body: MultisigActionBody) -> dict:
    ms = gov.multisig()
    tl_info = None
    if body.action in ("pause", "unpause"):
        if body.asset_id is None:
            raise HTTPException(status_code=400, detail=tr("Vui lòng chọn tài sản.", "Please select an asset."))
        asset = _asset_row(body.asset_id, db)
        token = asset_token(asset.token_address)
        if body.action == "pause":
            if not _supports(token.address, "PAUSER_ROLE()"):
                raise HTTPException(
                    status_code=409,
                    detail=tr(
                        f"Tài sản phiên bản cũ {asset.symbol} không hỗ trợ tạm dừng qua hội đồng đa chữ ký; chỉ Quản trị viên mới có thể tạm dừng.",
                        f"Legacy asset {asset.symbol} does not support multi-signature pausing; only an Admin can pause it.",
                    ),
                )
            to, data = token.address, _data(token.functions.pause())
            desc = tr(f"Tạm dừng giao dịch khẩn cấp {asset.symbol}", f"Emergency trading pause for {asset.symbol}")
        else:
            to, data, tl_info = _schedule_on_admin_timelock([token.address], [_data(token.functions.unpause())])
            desc = tr(f"Mở lại giao dịch {asset.symbol} (có thời gian chờ)", f"Resume trading for {asset.symbol} (scheduled)")
        meta = {"asset_id": asset.id, "symbol": asset.symbol}
    elif body.action in ("grant_role", "revoke_role", "emergency_revoke"):
        if body.user_id is None or body.role is None:
            raise HTTPException(
                status_code=400,
                detail=tr("Vui lòng chọn tài khoản và vai trò.", "Please select both an account and a role."),
            )
        target_user = db.get(User, body.user_id)
        if not target_user or not target_user.address:
            raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài khoản.", "Account not found."))
        addr = Web3.to_checksum_address(target_user.address)
        targets, role_name = _admin_targets_for_role(db, body.role)
        calls = []
        for _name, c in targets:
            role_id = getattr(c.functions, role_name)().call()
            has = bool(c.functions.hasRole(role_id, addr).call())
            if body.action == "grant_role" and not has:
                calls.append((c.address, _data(c.functions.grantRole(role_id, addr))))
            elif body.action == "revoke_role" and has:
                calls.append((c.address, _data(c.functions.revokeRole(role_id, addr))))
            elif body.action == "emergency_revoke" and has and _supports(c.address, "emergencyRevoke(bytes32,address)"):
                calls.append((c.address, _data(c.functions.emergencyRevoke(role_id, addr))))
        if not calls:
            raise HTTPException(
                status_code=409,
                detail=tr(
                    "Không có thay đổi nào cần thực hiện (vai trò đã ở đúng trạng thái).",
                    "No changes needed (the role is already in the requested state).",
                ),
            )
        verb_vi = {"grant_role": "Cấp", "revoke_role": "Thu hồi", "emergency_revoke": "Thu hồi khẩn cấp"}[body.action]
        verb_en = {"grant_role": "Grant", "revoke_role": "Revoke", "emergency_revoke": "Emergency revoke"}[body.action]
        desc = tr(
            f"{verb_vi} vai trò {body.role} cho {target_user.display_name}",
            f"{verb_en} {body.role} role for {target_user.display_name}",
        )
        if body.action == "emergency_revoke":
            if len(calls) == 1:
                to, data = calls[0]
            else:
                to = ms.address
                data = _data(ms.functions.batch([(t, 0, d) for t, d in calls]))
        else:
            to, data, tl_info = _schedule_on_admin_timelock([t for t, _ in calls], [d for _, d in calls])
            desc += tr(" (có thời gian chờ)", " (scheduled)")
        meta = {"user_id": target_user.id, "address": addr, "role": body.role, "calls": len(calls)}
    elif body.action in ("add_appraiser", "remove_appraiser", "suspend_appraiser"):
        deps = load_deployments()
        if not deps.get("ValuationOracle"):
            raise HTTPException(
                status_code=409,
                detail=tr(
                    "Hệ thống định giá chưa được kích hoạt trong môi trường thử nghiệm hiện tại.",
                    "Valuation service is not enabled in the current demo environment.",
                ),
            )
        if not body.appraiser or not Web3.is_address(body.appraiser):
            raise HTTPException(
                status_code=400,
                detail=tr("Vui lòng nhập địa chỉ ví hợp lệ của thẩm định viên.", "Please enter a valid appraiser wallet address."),
            )
        oracle = contract("ValuationOracle")
        who = Web3.to_checksum_address(body.appraiser)
        role = Web3.keccak(text="APPRAISER_ROLE")
        if body.action == "suspend_appraiser":
            # fast path: guardian revokes at once (revoke fast, grant slow)
            if not oracle.functions.hasRole(role, who).call():
                raise HTTPException(
                    status_code=409,
                    detail=tr("Ví này hiện không giữ quyền thẩm định viên.", "This wallet does not currently hold appraiser permissions."),
                )
            to, data = oracle.address, _data(oracle.functions.emergencyRevoke(role, who))
            desc = tr(f"Đình chỉ khẩn cấp thẩm định viên {who}", f"Emergency suspend appraiser {who}")
        elif body.action == "remove_appraiser":
            to, data, tl_info = _schedule_on_admin_timelock([oracle.address], [_data(oracle.functions.removeAppraiser(who))])
            desc = tr(f"Gỡ thẩm định viên {who} (có thời gian chờ)", f"Remove appraiser {who} (scheduled)")
        else:
            if not body.license_id:
                raise HTTPException(
                    status_code=400,
                    detail=tr("Vui lòng nhập mã giấy phép thẩm định viên.", "Appraiser license ID is required."),
                )
            until = int(get_web3().eth.get_block("latest")["timestamp"]) + int(body.license_days or 730) * 86400
            to, data, tl_info = _schedule_on_admin_timelock(
                [oracle.address], [_data(oracle.functions.addAppraiser(who, body.license_id, until))]
            )
            desc = tr(
                f"Cấp quyền thẩm định viên {who}, giấy phép {body.license_id} (có thời gian chờ)",
                f"Authorize appraiser {who}, license {body.license_id} (scheduled)",
            )
        meta = {"appraiser": who, "license_id": body.license_id}
    elif body.action == "set_governance_config":
        current = gov.factory_config()
        cfg = (
            body.voting_delay_blocks if body.voting_delay_blocks is not None else current["voting_delay_blocks"],
            body.voting_period_blocks if body.voting_period_blocks is not None else current["voting_period_blocks"],
            int(body.proposal_threshold) if body.proposal_threshold is not None else int(current["proposal_threshold"]),
            body.quorum_percent if body.quorum_percent is not None else current["quorum_percent"],
            body.timelock_delay_seconds if body.timelock_delay_seconds is not None else current["timelock_delay_seconds"],
        )
        # Apply the same config to every governance factory (legacy + offering).
        targets, payloads = [], []
        for _key, addr in gov.gov_factory_addresses():
            f = gov.at("AssetGovernanceFactory", addr)
            targets.append(f.address)
            payloads.append(_data(f.functions.setConfig(cfg)))
        to, data, tl_info = _schedule_on_admin_timelock(targets, payloads)
        desc = tr(
            "Cập nhật cấu hình biểu quyết cho các tài sản mới (có thời gian chờ)",
            "Update governance configuration for newly enabled assets (scheduled)",
        )
        meta = {"config": [str(x) for x in cfg], "factories": len(targets)}
    elif body.action == "cancel_proposal":
        row = db.get(GovernanceProposal, body.proposal_row_id or 0)
        if not row:
            raise HTTPException(status_code=404, detail=tr("Không tìm thấy đề xuất.", "Proposal not found."))
        ga = db.query(GovernanceAsset).filter(GovernanceAsset.governor_address == row.governor_address).one()
        tl = gov.at("TimelockController", ga.timelock_address)
        targets, values, calldatas, desc_hash = _proposal_call_args(row)
        salt = bytes(Web3.to_bytes(hexstr=ga.governor_address)).ljust(32, b"\x00")
        salt = bytes(a ^ b for a, b in zip(salt, desc_hash))
        op_id = tl.functions.hashOperationBatch(targets, values, calldatas, ZERO32, salt).call()
        if not tl.functions.isOperationPending(op_id).call():
            raise HTTPException(
                status_code=409,
                detail=tr(
                    "Đề xuất không ở trạng thái chờ thực thi (chưa xếp hàng hoặc đã thực thi).",
                    "This proposal is not currently waiting in the execution queue (not queued or already executed).",
                ),
            )
        to, data = tl.address, _data(tl.functions.cancel(op_id))
        title_clean = row.description.partition(chr(10))[0].removeprefix("# ")
        desc = tr(
            f"Phủ quyết đề xuất #{row.id}: {title_clean}",
            f"Veto proposal #{row.id}: {title_clean}",
        )
        meta = {"proposal_row_id": row.id}
    else:  # pragma: no cover
        raise HTTPException(status_code=400, detail=tr("Hành động không được hỗ trợ.", "Unsupported action."))
    if body.note:
        desc += f" — {body.note}"
    return {"to": to, "data": data, "description": desc, "meta": meta, "timelock": tl_info}


def _multisig_out(db: Session, row: MultisigTransaction) -> dict:
    live = gov.multisig_live(row)
    return {
        "id": row.id,
        "tx_id": row.tx_id,
        "to": row.to_address,
        "description": row.description,
        "action": row.action,
        "action_meta": json.loads(row.action_json or "{}"),
        "proposer": row.proposer,
        "submit_tx": row.submit_tx,
        "execute_tx": row.execute_tx,
        "timelock_execute_tx": row.timelock_execute_tx,
        "data": row.data,
        **live,
    }


@router.get("/multisig/transactions")
def list_multisig(user: User = Depends(require_role("admin", "compliance", "issuer", "auditor")), db: Session = Depends(get_db)):
    _guard(gov.require_available)
    if user.role_label != "auditor":
        _sync(db)
    ms = gov.multisig()
    rows = (
        db.query(MultisigTransaction)
        .filter(MultisigTransaction.multisig_address == ms.address)
        .order_by(MultisigTransaction.tx_id.desc())
        .limit(100)
        .all()
    )
    out = [_multisig_out(db, r) for r in rows]
    if user.role_label != "auditor":
        db.commit()
    else:
        db.rollback()
    return out


@router.post("/multisig/transactions")
def submit_multisig(body: MultisigActionBody, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    _guard(gov.require_available)
    spec = _build_multisig_action(db, body)
    ms = gov.multisig()
    tx = send_role_tx(
        role="admin", user_id=admin.id, action=f"multisig:submit:{body.action}", contract_name="AdminMultisig",
        fn=ms.functions.submit(Web3.to_checksum_address(spec["to"]), 0, spec["data"], spec["description"]), db=db,
    )
    from web3.logs import DISCARD

    rcpt = _receipt(tx)
    row = None
    for ev in ms.events.Submitted().process_receipt(rcpt, errors=DISCARD):
        tl = spec["timelock"]
        row = gov.record_multisig_submitted(
            db, ev, action=body.action, action_json=spec["meta"],
            timelock_op_id=tl["op_id"] if tl else None, timelock_call=tl["call"] if tl else None,
        )
        if row is None:  # already indexed by a concurrent sync: attach the metadata
            row = (
                db.query(MultisigTransaction)
                .filter(MultisigTransaction.multisig_address == ms.address, MultisigTransaction.tx_id == int(ev["args"]["txId"]))
                .one()
            )
            row.action, row.action_json = body.action, json.dumps(spec["meta"])
            if tl:
                row.timelock_op_id, row.timelock_call_json = tl["op_id"], json.dumps(tl["call"])
    db.commit()
    return {"tx_hash": tx, "gas_used": int(rcpt["gasUsed"]), **_multisig_out(db, row)}


def _ms_row(row_id: int, db: Session) -> MultisigTransaction:
    row = db.get(MultisigTransaction, row_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy giao dịch đa chữ ký.", "Multi-signature transaction not found."))
    return row


class ConfirmBody(BaseModel):
    signer: Literal["admin", "board1", "board2"]


def confirm_typed_data(ms_address: str, chain_id: int, tx_id: int, to: str, value: int, data: bytes) -> dict:
    """EIP-712 message a board member signs in their wallet (eth_signTypedData_v4)."""
    return {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            "Confirm": [
                {"name": "txId", "type": "uint256"},
                {"name": "to", "type": "address"},
                {"name": "value", "type": "uint256"},
                {"name": "dataHash", "type": "bytes32"},
            ],
        },
        "primaryType": "Confirm",
        "domain": {"name": "AdminMultisig", "version": "1", "chainId": chain_id, "verifyingContract": ms_address},
        "message": {"txId": tx_id, "to": to, "value": value, "dataHash": Web3.keccak(data)},
    }


@router.post("/multisig/transactions/{row_id}/confirm")
def confirm_multisig(row_id: int, body: ConfirmBody, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    row = _ms_row(row_id, db)
    ms = gov.multisig()
    keys = gov.signer_keys()
    if body.signer not in keys:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Không tìm thấy khóa thử nghiệm cho thành viên ký này.",
                "No demo signing key is configured for this signer.",
            ),
        )
    signer = Account.from_key(keys[body.signer]).address
    if ms.functions.isConfirmed(row.tx_id, signer).call():
        raise HTTPException(
            status_code=409,
            detail=tr("Thành viên này đã xác nhận giao dịch rồi.", "This signer has already confirmed the transaction."),
        )
    if body.signer == "admin":
        tx = send_role_tx(role="admin", user_id=admin.id, action="multisig:confirm", contract_name="AdminMultisig",
                          fn=ms.functions.confirm(row.tx_id), db=db)
        mode = "on-chain"
        signature = None
    else:
        # The board member's device: sign the EIP-712 message; the admin wallet relays it.
        typed = confirm_typed_data(ms.address, int(get_web3().eth.chain_id), row.tx_id, row.to_address, int(row.value), bytes.fromhex(row.data.removeprefix("0x")))
        signable = encode_typed_data(full_message=typed)
        signed = Account.sign_message(signable, keys[body.signer])
        onchain_digest = bytes(ms.functions.confirmDigest(row.tx_id).call())
        local_digest = Web3.keccak(b"\x19" + signable.version + signable.header + signable.body)
        if onchain_digest != bytes(local_digest):
            raise HTTPException(
                status_code=500,
                detail=tr(
                    "Mã xác thực chữ ký số không khớp với dữ liệu hệ thống.",
                    "Digital signature verification digest does not match network state.",
                ),
            )
        signature = "0x" + bytes(signed.signature).hex()
        tx = send_role_tx(role="admin", user_id=admin.id, action=f"multisig:confirmBySig:{body.signer}",
                          contract_name="AdminMultisig", fn=ms.functions.confirmBySig(row.tx_id, signer, signed.signature), db=db)
        mode = "eip712"
    return {"tx_hash": tx, "mode": mode, "signer": signer, "signature": signature, "gas_used": int(_receipt(tx)["gasUsed"]), **_multisig_out(db, row)}


@router.post("/multisig/transactions/{row_id}/execute")
def execute_multisig(row_id: int, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    row = _ms_row(row_id, db)
    ms = gov.multisig()
    txn, count = ms.functions.getTransaction(row.tx_id).call()
    threshold = int(ms.functions.threshold().call())
    if txn[3]:
        raise HTTPException(
            status_code=409,
            detail=tr("Giao dịch đa chữ ký này đã được thực thi.", "This multi-signature transaction has already been executed."),
        )
    if int(count) < threshold:
        raise HTTPException(
            status_code=409,
            detail=tr(
                f"Mới có {count}/{threshold} xác nhận, chưa đủ ngưỡng phê duyệt.",
                f"Only {count}/{threshold} confirmations received; approval threshold not met yet.",
            ),
        )
    tx = send_role_tx(role="admin", user_id=admin.id, action="multisig:execute", contract_name="AdminMultisig",
                      fn=ms.functions.execute(row.tx_id), db=db)
    row.execute_tx = tx
    row.executed = True
    db.commit()
    return {"tx_hash": tx, "gas_used": int(_receipt(tx)["gasUsed"]), **_multisig_out(db, row)}


@router.post("/multisig/transactions/{row_id}/timelock-execute")
def execute_admin_timelock(row_id: int, admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    row = _ms_row(row_id, db)
    if not row.timelock_call_json:
        raise HTTPException(
            status_code=409,
            detail=tr("Giao dịch này không có thời gian chờ thực thi.", "This transaction is not scheduled through the waiting queue."),
        )
    st = gov.timelock_op_state(row.timelock_op_id)
    if st["state"] == "Unset":
        raise HTTPException(
            status_code=409,
            detail=tr(
                "Thao tác chưa được lên lịch (cần thực thi giao dịch đa chữ ký trước) hoặc đã bị hủy.",
                "This action is not scheduled yet (execute the multi-signature transaction first) or has been cancelled.",
            ),
        )
    if st["state"] == "Waiting":
        now = int(get_web3().eth.get_block("latest")["timestamp"])
        raise HTTPException(
            status_code=409,
            detail=tr(
                f"Chưa hết thời gian chờ thực thi: còn {st['ready_at'] - now} giây.",
                f"Waiting period has not finished yet: {st['ready_at'] - now} seconds remaining.",
            ),
        )
    if st["state"] == "Done":
        raise HTTPException(
            status_code=409,
            detail=tr("Thao tác này đã được thực thi rồi.", "This scheduled action has already been executed."),
        )
    call = json.loads(row.timelock_call_json)
    tl = gov.admin_timelock()
    targets = [Web3.to_checksum_address(t) for t in call["targets"]]
    payloads = [bytes.fromhex(p.removeprefix("0x")) for p in call["payloads"]]
    salt = bytes.fromhex(call["salt"].removeprefix("0x"))
    if len(targets) == 1:
        fn = tl.functions.execute(targets[0], 0, payloads[0], ZERO32, salt)
    else:
        fn = tl.functions.executeBatch(targets, [0] * len(targets), payloads, ZERO32, salt)
    tx = send_role_tx(role="admin", user_id=admin.id, action="timelock:execute", contract_name="TimelockController", fn=fn, db=db)
    row.timelock_execute_tx = tx
    db.commit()
    return {"tx_hash": tx, "gas_used": int(_receipt(tx)["gasUsed"]), **_multisig_out(db, row)}


@router.post("/admin/handover")
def handover(admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    """Move DEFAULT_ADMIN_ROLE of every contract to AdminTimelock, GUARDIAN_ROLE (and PAUSER_ROLE on
    assets) to AdminMultisig, point the factory at them for new assets, then the admin EOA renounces.
    Idempotent: steps already done are skipped. Irreversible except through the timelock itself."""
    _guard(gov.require_available)
    deps = load_deployments()
    tl = Web3.to_checksum_address(deps["AdminTimelock"])
    ms = Web3.to_checksum_address(deps["AdminMultisig"])
    admin_eoa = Account.from_key(get_settings().admin_private_key).address
    txs = []

    def send(name, fn, action):
        txs.append({"contract": name, "action": action,
                    "tx_hash": send_role_tx(role="admin", user_id=admin.id, action=f"handover:{action}", contract_name=name, fn=fn, db=db)})

    targets = gov.handover_targets(db)
    # 1. grants (while the EOA can still grant)
    for name, c in targets:
        if not c.functions.hasRole(gov.DEFAULT_ADMIN_ROLE, admin_eoa).call():
            continue
        if not c.functions.hasRole(gov.DEFAULT_ADMIN_ROLE, tl).call():
            send(name, c.functions.grantRole(gov.DEFAULT_ADMIN_ROLE, tl), "grant DEFAULT_ADMIN_ROLE -> AdminTimelock")
        guardian = Web3.keccak(text="GUARDIAN_ROLE")
        if not c.functions.hasRole(guardian, ms).call():
            send(name, c.functions.grantRole(guardian, ms), "grant GUARDIAN_ROLE -> AdminMultisig")
        if name.startswith("AssetToken:"):
            pauser = Web3.keccak(text="PAUSER_ROLE")
            try:
                c.functions.PAUSER_ROLE().call()  # legacy assets have no PAUSER_ROLE (admin-only pause)
                if not c.functions.hasRole(pauser, ms).call():
                    send(name, c.functions.grantRole(pauser, ms), "grant PAUSER_ROLE -> AdminMultisig")
            except Exception:  # noqa: BLE001
                pass
        if name in ("AssetFactory", "OfferingAssetFactory"):
            if c.functions.admin().call() != tl or c.functions.assetPauser().call() != ms:
                send(name, c.functions.setAssetRoles(tl, ms), "setAssetRoles(AdminTimelock, AdminMultisig)")
    # 2. renounce
    for name, c in targets:
        if c.functions.hasRole(gov.DEFAULT_ADMIN_ROLE, admin_eoa).call() and c.functions.hasRole(gov.DEFAULT_ADMIN_ROLE, tl).call():
            send(name, c.functions.renounceRole(gov.DEFAULT_ADMIN_ROLE, admin_eoa), "admin EOA renounceRole(DEFAULT_ADMIN_ROLE)")
    return {"transactions": txs, "status": gov.handover_status(db)}
