"""Holder governance (AssetGovernor + TimelockController + PropertyRecord per asset) and the admin
multisig / admin timelock. See docs/quan-tri-timelock-multisig.md.

The chain is the source of truth. The tables governance_* and multisig_transactions are caches
filled from events (sync_governance) so the UI can list proposals quickly; state, tallies,
confirmations and the executed flag are always re-read live.
"""

from __future__ import annotations
from app.services.sync_cursor import get_or_create_cursor

import json
import logging
from datetime import datetime

from eth_account import Account
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import (
    ChainSyncCursor,
    GovernanceAsset,
    GovernanceProposal,
    GovernanceVote,
    MultisigTransaction,
    RealEstate,
)
from app.services.chain import asset_token, contract, get_web3, load_abi, load_deployments

log = logging.getLogger("rwa.governance")

CHUNK = 2_000
ZERO = "0x0000000000000000000000000000000000000000"
DEFAULT_ADMIN_ROLE = b"\x00" * 32
# OpenZeppelin IGovernor.ProposalState order.
STATES = ["Pending", "Active", "Canceled", "Defeated", "Succeeded", "Queued", "Expired", "Executed"]
SUPPORT = {"against": 0, "for": 1, "abstain": 2}
SUPPORT_LABEL = {0: "Phản đối", 1: "Tán thành", 2: "Không ý kiến"}
SUPPORT_LABEL_EN = {0: "Against", 1: "For", 2: "Abstain"}
PROPERTY_STATUS = ["Active", "ForSale", "UnderRenovation", "Sold"]
PROPERTY_STATUS_VI = {
    "Active": "Đang khai thác",
    "ForSale": "Đang rao bán",
    "UnderRenovation": "Đang sửa chữa lớn",
    "Sold": "Đã bán",
}
PROPERTY_STATUS_EN = {
    "Active": "Active",
    "ForSale": "For Sale",
    "UnderRenovation": "Under Renovation",
    "Sold": "Sold",
}


def support_label(support: int) -> str:
    return tr(SUPPORT_LABEL.get(support, str(support)), SUPPORT_LABEL_EN.get(support, str(support)))


def property_status_label(status: str) -> str:
    return tr(PROPERTY_STATUS_VI.get(status, status), PROPERTY_STATUS_EN.get(status, status))


class GovernanceError(Exception):
    """Business rule refused before any transaction (API maps it to HTTP 400/409)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------- contracts


def cs(addr: str) -> str:
    return Web3.to_checksum_address(addr)


def deployed() -> dict:
    return load_deployments()


def governance_available() -> bool:
    deps = deployed()
    return bool(deps.get("AssetGovernanceFactory") and deps.get("AdminMultisig") and deps.get("AdminTimelock"))


def require_available() -> None:
    if not governance_available():
        raise GovernanceError(
            tr(
                "Tính năng quản trị biểu quyết chưa được kích hoạt trong môi trường thử nghiệm hiện tại.",
                "Governance voting is not enabled in the current demo environment.",
            ),
            status=409,
        )


def at(name: str, address: str):
    return get_web3().eth.contract(address=cs(address), abi=load_abi(name))


def gov_factory():
    return contract("AssetGovernanceFactory")


def offering_gov_factory():
    """Second AssetGovernanceFactory bound to OfferingAssetFactory (deployments key)."""
    addr = deployed().get("OfferingAssetGovernanceFactory")
    if not addr:
        raise GovernanceError(
            tr(
                "Tính năng biểu quyết cho đợt chào bán chưa sẵn sàng trong môi trường thử nghiệm hiện tại.",
                "Offering governance is not available in the current demo environment.",
            ),
            status=409,
        )
    # Same ABI as AssetGovernanceFactory; address comes from the dedicated deployment key.
    return contract("AssetGovernanceFactory", addr)


def asset_factory_at(address: str | None = None):
    return contract("AssetFactory", address)


def token_supports_votes(token: str) -> bool:
    """True if the token was created by the current AssetFactory or OfferingAssetFactory.

    Legacy factories (AssetFactoryLegacy) lack vote checkpoints; those tokens stay false.
    """
    token = cs(token)
    if asset_factory_at().functions.isAsset(token).call():
        return True
    offering = deployed().get("OfferingAssetFactory")
    if offering and asset_factory_at(offering).functions.isAsset(token).call():
        return True
    return False


def gov_factory_for_token(token: str) -> tuple[str, object]:
    """Return (deployments_key, factory_contract) that may createGovernance for `token`."""
    token = cs(token)
    deps = deployed()
    if asset_factory_at().functions.isAsset(token).call():
        return "AssetGovernanceFactory", gov_factory()
    offering = deps.get("OfferingAssetFactory")
    if offering and asset_factory_at(offering).functions.isAsset(token).call():
        return "OfferingAssetGovernanceFactory", offering_gov_factory()
    raise GovernanceError(
        tr(
            "Tài sản phiên bản cũ này không hỗ trợ biểu quyết theo tỷ lệ nắm giữ. Vui lòng tạo tài sản mới.",
            "This legacy asset does not support holder voting. Please create a new asset instead.",
        ),
        status=409,
    )


def gov_factory_addresses() -> list[tuple[str, str]]:
    """(deployments_key, address) for every governance factory present in deployments."""
    deps = deployed()
    out: list[tuple[str, str]] = []
    if deps.get("AssetGovernanceFactory"):
        out.append(("AssetGovernanceFactory", cs(deps["AssetGovernanceFactory"])))
    if deps.get("OfferingAssetGovernanceFactory"):
        out.append(("OfferingAssetGovernanceFactory", cs(deps["OfferingAssetGovernanceFactory"])))
    return out


def multisig():
    return contract("AdminMultisig")


def admin_timelock():
    return at("TimelockController", deployed()["AdminTimelock"])


def governor_of(row: GovernanceAsset):
    return at("AssetGovernor", row.governor_address)


def board_keys() -> list[str]:
    return [k.strip() for k in get_settings().board_private_keys.split(",") if k.strip()]


def signer_keys() -> dict[str, str]:
    """Lab signers of the admin multisig: label -> private key."""
    s = get_settings()
    out = {"admin": s.admin_private_key}
    for i, k in enumerate(board_keys(), start=1):
        out[f"board{i}"] = k
    return out


def signer_labels() -> dict[str, str]:
    return {Account.from_key(k).address: label for label, k in signer_keys().items()}


# --------------------------------------------------------------------------- config / status


def factory_config() -> dict:
    c = gov_factory().functions.config().call()
    return {
        "voting_delay_blocks": int(c[0]),
        "voting_period_blocks": int(c[1]),
        "proposal_threshold": str(int(c[2])),
        "quorum_percent": int(c[3]),
        "timelock_delay_seconds": int(c[4]),
    }


def handover_targets(db: Session) -> list[tuple[str, object]]:
    """Every contract whose DEFAULT_ADMIN_ROLE moves to the admin timelock."""
    deps = deployed()
    out: list[tuple[str, object]] = [
        ("IdentityRegistry", contract("IdentityRegistry")),
        ("AssetFactory", contract("AssetFactory")),
        ("PrimarySale", contract("PrimarySale")),
        ("AssetGovernanceFactory", gov_factory()),
    ]
    if deps.get("OfferingAssetGovernanceFactory"):
        out.append(("OfferingAssetGovernanceFactory", offering_gov_factory()))
    if deps.get("OfferingAssetFactory"):
        out.append(("OfferingAssetFactory", contract("AssetFactory", deps["OfferingAssetFactory"])))
    if deps.get("ValuationOracle"):
        out.append(("ValuationOracle", contract("ValuationOracle")))
    if deps.get("AssetFactoryLegacy"):
        out.append(("AssetFactoryLegacy", contract("AssetFactory", deps["AssetFactoryLegacy"])))
    for row in db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).order_by(RealEstate.id).all():
        out.append((f"AssetToken:{row.symbol}", asset_token(row.token_address)))
    return out


def handover_status(db: Session) -> dict:
    s = get_settings()
    admin_eoa = Account.from_key(s.admin_private_key).address
    tl = deployed().get("AdminTimelock")
    rows = []
    for name, c in handover_targets(db):
        try:
            eoa = bool(c.functions.hasRole(DEFAULT_ADMIN_ROLE, admin_eoa).call())
            timelock = bool(c.functions.hasRole(DEFAULT_ADMIN_ROLE, cs(tl)).call()) if tl else False
        except Exception as exc:  # noqa: BLE001
            rows.append({"contract": name, "address": c.address, "error": str(exc)[:160]})
            continue
        rows.append({"contract": name, "address": c.address, "admin_eoa": eoa, "admin_timelock": timelock})
    done = bool(rows) and all(r.get("admin_timelock") and not r.get("admin_eoa") for r in rows if "error" not in r)
    return {"admin_eoa": admin_eoa, "admin_timelock": tl, "done": done, "contracts": rows}


def admin_eoa_holds_admin(c) -> bool:
    admin_eoa = Account.from_key(get_settings().admin_private_key).address
    return bool(c.functions.hasRole(DEFAULT_ADMIN_ROLE, admin_eoa).call())


# --------------------------------------------------------------------------- proposal actions


def _usdc():
    return contract("MockUSDC")


def build_actions(ga: GovernanceAsset, actions: list[dict]) -> tuple[list[str], list[int], list[bytes], list[dict]]:
    """API action specs -> (targets, values, calldatas, human summary)."""
    if not actions:
        raise GovernanceError(tr("Đề xuất cần ít nhất một hành động.", "A proposal must include at least one action."))
    if len(actions) > 5:
        raise GovernanceError(tr("Mỗi đề xuất tối đa 5 hành động.", "A proposal can include at most 5 actions."))
    if sum(1 for a in actions if a.get("type") == "set_status" and a.get("status") == "ForSale") > 1:
        raise GovernanceError(
            tr("Mỗi đề xuất chỉ được rao bán tài sản một lần.", "A proposal can include only one listing-for-sale action.")
        )
    record = at("PropertyRecord", ga.record_address)
    usdc = _usdc()
    targets, values, calldatas, summary = [], [], [], []
    for a in actions:
        kind = a.get("type")
        if kind == "treasury_payout":
            to = cs(a["recipient"])
            amount = int(a["amount"])
            if amount <= 0:
                raise GovernanceError(tr("Số tiền mUSDC chi từ quỹ phải lớn hơn 0.", "Treasury payout amount must be greater than 0."))
            fn = usdc.functions.transfer(to, amount)
            targets.append(usdc.address)
            summary.append({"type": kind, "recipient": to, "amount": str(amount)})
        elif kind == "set_status":
            status = a["status"]
            if status not in PROPERTY_STATUS:
                raise GovernanceError(tr("Trạng thái tài sản không hợp lệ.", "Invalid property status."))
            if status == "ForSale" and deployed().get("ValuationOracle"):
                # Sale guard (docs/dinh-gia-ai-oracle.md): the timelock calls the oracle first at
                # execution time, so the sale only goes through with a fresh, unflagged appraisal.
                oracle = contract("ValuationOracle")
                guard = oracle.functions.requireFreshAppraisal(cs(ga.token_address))
                targets.append(oracle.address)
                values.append(0)
                calldatas.append(bytes.fromhex(guard._encode_transaction_data().removeprefix("0x")))
                summary.append({"type": "require_fresh_appraisal", "oracle": oracle.address})
            fn = record.functions.setStatus(PROPERTY_STATUS.index(status), a.get("note", ""))
            targets.append(record.address)
            summary.append({"type": kind, "status": status, "note": a.get("note", "")})
        elif kind == "set_manager":
            mgr = cs(a["manager"])
            fn = record.functions.setManager(mgr, a.get("name", ""), a.get("note", ""))
            targets.append(record.address)
            summary.append({"type": kind, "manager": mgr, "name": a.get("name", ""), "note": a.get("note", "")})
        elif kind == "record_decision":
            raw = str(a.get("document_hash") or "").removeprefix("0x")
            if len(raw) != 64:
                raise GovernanceError(
                    tr(
                        "Mã kiểm tra tài liệu phải gồm đúng 64 ký tự hex.",
                        "Document checksum must be 64 hex characters.",
                    )
                )
            fn = record.functions.recordDecision(bytes.fromhex(raw), a.get("note", ""))
            targets.append(record.address)
            summary.append({"type": kind, "document_hash": "0x" + raw, "note": a.get("note", "")})
        else:
            raise GovernanceError(
                tr(f"Loại hành động không được hỗ trợ: {kind}", f"Unsupported proposal action type: {kind}")
            )
        values.append(0)
        calldatas.append(bytes.fromhex(fn._encode_transaction_data().removeprefix("0x")))
    return targets, values, calldatas, summary


def decode_actions(ga: GovernanceAsset, targets: list[str], calldatas: list[str]) -> list[dict]:
    """Best-effort decoding of proposals created outside the backend (cast, another UI)."""
    known = {
        _usdc().address.lower(): _usdc(),
        ga.record_address.lower(): at("PropertyRecord", ga.record_address),
        ga.governor_address.lower(): governor_of(ga),
    }
    # at() checksums like contract(); prefer it so unit tests that patch at() stay offline.
    oracle_addr = deployed().get("ValuationOracle")
    if oracle_addr:
        known[oracle_addr.lower()] = at("ValuationOracle", oracle_addr)
    out = []
    for t, data in zip(targets, calldatas):
        c = known.get(t.lower())
        item: dict = {"type": "call", "target": cs(t), "data": data}
        if c is not None:
            try:
                fn, args = c.decode_function_input(data)
                item = {"type": "call", "target": cs(t), "function": fn.fn_name, "args": {k: _jsonable(v) for k, v in args.items()}}
                if fn.fn_name == "transfer" and c.address == _usdc().address:
                    item = {"type": "treasury_payout", "recipient": cs(args["to"]), "amount": str(args["value"])}
                elif fn.fn_name == "setStatus":
                    item = {"type": "set_status", "status": PROPERTY_STATUS[int(args["newStatus"])], "note": args["note"]}
                elif fn.fn_name == "setManager":
                    item = {"type": "set_manager", "manager": cs(args["newManager"]), "name": args["name"], "note": args["note"]}
                elif fn.fn_name == "requireFreshAppraisal":
                    item = {"type": "require_fresh_appraisal", "oracle": cs(t)}
                elif fn.fn_name == "recordDecision":
                    item = {"type": "record_decision", "document_hash": "0x" + bytes(args["documentHash"]).hex(), "note": args["note"]}
            except Exception:  # noqa: BLE001
                pass
        out.append(item)
    return out


def _jsonable(v):
    if isinstance(v, (bytes, bytearray)):
        return "0x" + bytes(v).hex()
    if isinstance(v, int):
        return str(v)
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def sale_appraisal_status(token_address: str) -> dict | None:
    """Sale precondition (ValuationOracle.requireFreshAppraisal) as data for the UI.

    Returns None when the lab has no ValuationOracle (no guard is prepended then).
    """
    if not deployed().get("ValuationOracle"):
        return None
    from app.services.valuation import oracle as O

    try:
        latest = O.latest(token_address)
        now = int(O.head_timestamp())
    except Exception as exc:  # noqa: BLE001 - RPC trouble must not break the governance page
        log.warning("appraisal status unavailable: %s", exc)
        return {"required": True, "ok": None, "reason": "unavailable"}
    if not latest:
        return {"required": True, "ok": False, "reason": "missing", "fresh": False, "flagged": False,
                "valid_until": None, "value_usdc": None, "now": now}
    fresh = bool(latest.get("fresh"))
    flagged = bool(latest.get("flagged"))
    reason = "ok" if fresh and not flagged else ("flagged" if fresh else "expired")
    return {
        "required": True,
        "ok": fresh and not flagged,
        "reason": reason,
        "fresh": fresh,
        "flagged": flagged,
        "valid_until": latest.get("valid_until"),
        "value_usdc": latest.get("value_usdc"),
        "now": now,
    }


# --------------------------------------------------------------------------- indexer


def _cursor(db: Session, key: str, address: str, start: int) -> ChainSyncCursor:
    row = db.query(ChainSyncCursor).filter(ChainSyncCursor.cursor_key == key).one_or_none()
    if row is None:
        row, _created = get_or_create_cursor(db, key, address, start - 1)
    return row


def _logs(ev, start: int, end: int):
    if start > end:
        return []
    out = []
    for lo in range(start, end + 1, CHUNK):
        hi = min(lo + CHUNK - 1, end)
        out.extend(ev.get_logs(from_block=lo, to_block=hi))
    return out


def _hx(v) -> str:
    text = v.hex() if hasattr(v, "hex") else str(v)
    return "0x" + text.removeprefix("0x")


def upsert_governance_asset(
    db: Session,
    *,
    asset: str,
    governor: str,
    timelock: str,
    record: str,
    tx: str | None,
    block: int | None,
    factory_address: str | None = None,
) -> GovernanceAsset | None:
    re_row = db.query(RealEstate).filter(RealEstate.token_address == cs(asset)).one_or_none()
    if re_row is None:
        return None
    row = db.query(GovernanceAsset).filter(GovernanceAsset.real_estate_id == re_row.id).one_or_none()
    if row is None:
        factory = cs(factory_address) if factory_address else gov_factory().address
        row = GovernanceAsset(
            real_estate_id=re_row.id,
            token_address=cs(asset),
            governor_address=cs(governor),
            timelock_address=cs(timelock),
            record_address=cs(record),
            factory_address=factory,
            create_tx=tx,
            create_block=block,
        )
        db.add(row)
        db.flush()
    return row


def is_chain_proposal_id(proposal_id: str | None) -> bool:
    """True for on-chain Governor ids; false for P2-07 off-chain placeholders (`motion:…`)."""
    if not proposal_id:
        return False
    text = str(proposal_id)
    if text.startswith("motion:"):
        return False
    try:
        int(text)
    except ValueError:
        return False
    return True


def _proposal_row(db: Session, ga: GovernanceAsset, proposal_id: int) -> GovernanceProposal | None:
    return (
        db.query(GovernanceProposal)
        .filter(GovernanceProposal.governor_address == ga.governor_address, GovernanceProposal.proposal_id == str(proposal_id))
        .one_or_none()
    )


def apply_governor_event(db: Session, ga: GovernanceAsset, name: str, ev) -> None:
    args = ev["args"]
    tx = _hx(ev["transactionHash"])
    block = int(ev["blockNumber"])
    if name == "ProposalCreated":
        pid = int(args["proposalId"])
        existing = _proposal_row(db, ga, pid)
        targets = [cs(t) for t in args["targets"]]
        calldatas = ["0x" + bytes(c).hex() for c in args["calldatas"]]
        if existing is not None:
            # Motion row rebound after a successful proposeTyped (same id kept): fill chain fields.
            if not existing.create_tx:
                existing.create_tx = tx
                existing.create_block = block
                existing.vote_start = int(args["voteStart"])
                existing.vote_end = int(args["voteEnd"])
                existing.proposer = cs(args["proposer"])
                existing.description = args["description"] or existing.description
                if not existing.targets_json or existing.targets_json == "[]":
                    existing.targets_json = json.dumps(targets)
                    existing.values_json = json.dumps([str(v) for v in args["values"]])
                    existing.calldatas_json = json.dumps(calldatas)
                    existing.actions_json = json.dumps(decode_actions(ga, targets, calldatas))
                existing.updated_at = datetime.utcnow()
                db.flush()
            return
        db.add(
            GovernanceProposal(
                real_estate_id=ga.real_estate_id,
                governor_address=ga.governor_address,
                proposal_id=str(pid),
                proposer=cs(args["proposer"]),
                description=args["description"],
                targets_json=json.dumps(targets),
                values_json=json.dumps([str(v) for v in args["values"]]),
                calldatas_json=json.dumps(calldatas),
                actions_json=json.dumps(decode_actions(ga, targets, calldatas)),
                vote_start=int(args["voteStart"]),
                vote_end=int(args["voteEnd"]),
                create_tx=tx,
                create_block=block,
            )
        )
        db.flush()
        return
    row = _proposal_row(db, ga, int(args["proposalId"]))
    if row is None:
        return
    row.updated_at = datetime.utcnow()
    if name == "VoteCast":
        voter = cs(args["voter"])
        exists = (
            db.query(GovernanceVote)
            .filter(GovernanceVote.proposal_row_id == row.id, GovernanceVote.voter == voter)
            .one_or_none()
        )
        if exists is None:
            db.add(
                GovernanceVote(
                    proposal_row_id=row.id,
                    voter=voter,
                    support=int(args["support"]),
                    weight=str(int(args["weight"])),
                    reason=args.get("reason", "") or "",
                    tx_hash=tx,
                    block_number=block,
                )
            )
    elif name == "ProposalQueued":
        row.queue_tx = tx
        row.eta = int(args["etaSeconds"])
        row.state = "Queued"
    elif name == "ProposalExecuted":
        row.execute_tx = tx
        row.state = "Executed"
    elif name == "ProposalCanceled":
        row.cancel_tx = tx
        row.state = "Canceled"


GOVERNOR_EVENTS = ("ProposalCreated", "VoteCast", "ProposalQueued", "ProposalExecuted", "ProposalCanceled")


def sync_governance(db: Session) -> dict:
    """Index GovernanceCreated, governor events and multisig Submitted/Executed since the last run."""
    if not governance_available():
        return {"available": False}
    w3 = get_web3()
    head = int(w3.eth.block_number)
    stats = {"assets": 0, "events": 0, "multisig": 0}

    factory_addrs = {addr for _, addr in gov_factory_addresses()}
    for _key, addr in gov_factory_addresses():
        f = at("AssetGovernanceFactory", addr)
        cur = _cursor(db, f"GovernanceCreated:{f.address}", f.address, 0)
        for ev in _logs(f.events.GovernanceCreated(), int(cur.last_block) + 1, head):
            a = ev["args"]
            if upsert_governance_asset(
                db,
                asset=a["asset"],
                governor=a["governor"],
                timelock=a["timelock"],
                record=a["record"],
                tx=_hx(ev["transactionHash"]),
                block=int(ev["blockNumber"]),
                factory_address=f.address,
            ):
                stats["assets"] += 1
        cur.last_block = head
        cur.updated_at = datetime.utcnow()

    # Index governors from every known factory (and any row whose factory_address matches).
    ga_rows = db.query(GovernanceAsset).all()
    for ga in ga_rows:
        if factory_addrs and cs(ga.factory_address) not in factory_addrs:
            continue
        g = governor_of(ga)
        start = int(ga.create_block or 0)
        collected = []
        for name in GOVERNOR_EVENTS:
            c = _cursor(db, f"{name}:{ga.governor_address}", ga.governor_address, start)
            for ev in _logs(getattr(g.events, name)(), int(c.last_block) + 1, head):
                collected.append((int(ev["blockNumber"]), int(ev["logIndex"]), name, ev))
            c.last_block = head
            c.updated_at = datetime.utcnow()
        # Created must be applied before votes of the same proposal.
        for _, _, name, ev in sorted(collected, key=lambda x: (x[0], x[1])):
            apply_governor_event(db, ga, name, ev)
            stats["events"] += 1

    ms = multisig()
    c = _cursor(db, f"MultisigSubmitted:{ms.address}", ms.address, 0)
    for ev in _logs(ms.events.Submitted(), int(c.last_block) + 1, head):
        if record_multisig_submitted(db, ev):
            stats["multisig"] += 1
    c.last_block = head
    db.commit()
    return stats


def record_multisig_submitted(db: Session, ev, action: str = "custom", action_json: dict | None = None,
                              timelock_op_id: str | None = None, timelock_call: dict | None = None) -> MultisigTransaction | None:
    ms_addr = cs(ev["address"])
    a = ev["args"]
    tx_id = int(a["txId"])
    row = (
        db.query(MultisigTransaction)
        .filter(MultisigTransaction.multisig_address == ms_addr, MultisigTransaction.tx_id == tx_id)
        .one_or_none()
    )
    if row is not None:
        return None
    row = MultisigTransaction(
        multisig_address=ms_addr,
        tx_id=tx_id,
        to_address=cs(a["to"]),
        value=str(int(a["value"])),
        data="0x" + bytes(a["data"]).hex(),
        description=a["description"],
        proposer=cs(a["proposer"]),
        action=action,
        action_json=json.dumps(action_json or {}),
        timelock_op_id=timelock_op_id,
        timelock_call_json=json.dumps(timelock_call) if timelock_call else None,
        submit_tx=_hx(ev["transactionHash"]),
    )
    db.add(row)
    db.flush()
    return row


# --------------------------------------------------------------------------- live views


def proposal_live(ga: GovernanceAsset, row: GovernanceProposal, voter: str | None) -> dict:
    if not is_chain_proposal_id(row.proposal_id):
        # Off-chain motion placeholder — never call the Governor with `motion:…`.
        return {
            "state": row.state or "Pending",
            "for_votes": row.for_votes or "0",
            "against_votes": row.against_votes or "0",
            "abstain_votes": row.abstain_votes or "0",
            "quorum": "0",
            "votable_supply_at_snapshot": "0",
            "quorum_reached": False,
            "snapshot_block": int(row.vote_start or 0),
            "deadline_block": int(row.vote_end or 0),
            "current_block": 0,
            "blocks_until_start": 0,
            "blocks_until_end": 0,
            "eta": row.eta,
            "now": int(datetime.utcnow().timestamp()),
        }
    w3 = get_web3()
    g = governor_of(ga)
    pid = int(row.proposal_id)
    head = int(w3.eth.block_number)
    state = STATES[int(g.functions.state(pid).call())]
    against, for_, abstain = (int(x) for x in g.functions.proposalVotes(pid).call())
    snapshot = int(g.functions.proposalSnapshot(pid).call())
    deadline = int(g.functions.proposalDeadline(pid).call())
    eta = int(g.functions.proposalEta(pid).call())
    token = asset_token(ga.token_address)
    if snapshot < head:
        votable = int(token.functions.getPastTotalSupply(snapshot).call())
        quorum = int(g.functions.quorum(snapshot).call())
    else:
        votable = int(token.functions.votableSupply().call())
        quorum = votable * factory_config()["quorum_percent"] // 100
    row.state = state
    row.for_votes, row.against_votes, row.abstain_votes = str(for_), str(against), str(abstain)
    if eta:
        row.eta = eta
    out = {
        "state": state,
        "for_votes": str(for_),
        "against_votes": str(against),
        "abstain_votes": str(abstain),
        "quorum": str(quorum),
        "votable_supply_at_snapshot": str(votable),
        "quorum_reached": (for_ + abstain) >= quorum and quorum > 0,
        "snapshot_block": snapshot,
        "deadline_block": deadline,
        "current_block": head,
        "blocks_until_start": max(0, snapshot + 1 - head),
        "blocks_until_end": max(0, deadline + 1 - head),
        "eta": eta or None,
        "now": int(w3.eth.get_block("latest")["timestamp"]),
    }
    if voter:
        v = cs(voter)
        out["my_has_voted"] = bool(g.functions.hasVoted(pid, v).call())
        out["my_votes"] = str(int(token.functions.getPastVotes(v, snapshot).call())) if snapshot < head else None
        out["my_eligible"] = bool(g.functions.isEligible(v).call())
    return out


def asset_live(ga: GovernanceAsset) -> dict:
    token = asset_token(ga.token_address)
    record = at("PropertyRecord", ga.record_address)
    status = PROPERTY_STATUS[int(record.functions.status().call())]
    tl = at("TimelockController", ga.timelock_address)
    return {
        "governor": ga.governor_address,
        "timelock": ga.timelock_address,
        "record": ga.record_address,
        "treasury_musdc": str(int(_usdc().functions.balanceOf(cs(ga.timelock_address)).call())),
        "property_status": status,
        "property_status_label": property_status_label(status),
        "manager": record.functions.manager().call(),
        "manager_name": record.functions.managerName().call(),
        "decision_count": int(record.functions.decisionCount().call()),
        "votable_supply": str(int(token.functions.votableSupply().call())),
        "total_supply": str(int(token.functions.totalSupply().call())),
        "timelock_delay_seconds": int(tl.functions.getMinDelay().call()),
        "guardian_can_cancel": bool(tl.functions.hasRole(tl.functions.CANCELLER_ROLE().call(), multisig().address).call()),
    }


def timelock_op_state(op_id: str | None) -> dict | None:
    if not op_id:
        return None
    tl = admin_timelock()
    oid = bytes.fromhex(op_id.removeprefix("0x"))
    ts = int(tl.functions.getTimestamp(oid).call())
    state = ["Unset", "Waiting", "Ready", "Done"][int(tl.functions.getOperationState(oid).call())]
    if ts == 0:
        state = "Unset"  # never scheduled, or cancelled
    return {"operation_id": op_id, "state": state, "ready_at": ts if ts > 1 else None}


def multisig_live(row: MultisigTransaction) -> dict:
    ms = multisig()
    owners = ms.functions.getOwners().call()
    labels = signer_labels()
    confirmed = {o: bool(ms.functions.isConfirmed(row.tx_id, o).call()) for o in owners}
    txn, count = ms.functions.getTransaction(row.tx_id).call()
    executed = bool(txn[3])
    row.executed = executed
    return {
        "confirmations": int(count),
        "threshold": int(ms.functions.threshold().call()),
        "executed": executed,
        "signers": [
            {"address": o, "label": labels.get(o, "owner"), "confirmed": confirmed[o]} for o in owners
        ],
        "timelock": timelock_op_state(row.timelock_op_id),
    }
