"""Sales v2: offerings on OfferingEscrow (spec F3/F4).

The chain is the source of truth for an offering's outcome. The backend sends the issuer /
compliance / investor transactions, then `sync` reads OfferingEscrow events and state and applies
the matching "system" transitions of the offering state machine (scheduled -> open by block time,
OfferingFinalized -> succeeded | failed, OfferingCancelled -> cancelled, settle -> settled). The
dossier follows through the machine's on_enter hooks (operating / offering_failed / approved)."""

from __future__ import annotations
from app.services.sync_cursor import get_or_create_cursor

import calendar
import logging
from datetime import datetime

from sqlalchemy.orm import Session
from web3 import Web3

from app.core.i18n import tr
from app.models.db import AssetDossier, ChainSyncCursor, Offering, RealEstate
from app.services import onchainid
from app.services import workflow as wf
from app.services.chain import ChainError, asset_token, contract, get_web3, load_abi, load_deployments, send_role_tx

log = logging.getLogger(__name__)

E18 = 10**18
STATUS = ("None", "Active", "Paused", "Succeeded", "Failed", "Cancelled")
POSITION = ("None", "Escrowed", "Allocated", "Held", "Refunded")
SYNC_STATES = ("scheduled", "open", "paused", "succeeded")
CURSOR_KEY = "offering-escrow"
EVENTS = ("OfferingFinalized", "OfferingCancelled", "ProceedsReleased", "Allocated")
LOG_CHUNK = 10_000

__all__ = ["ChainError"]


def available() -> bool:
    deps = load_deployments()
    return bool(deps.get("OfferingEscrow") and deps.get("OfferingAssetFactory"))


def escrow():
    return contract("OfferingEscrow")


def asset_factory():
    deps = load_deployments()
    return get_web3().eth.contract(address=Web3.to_checksum_address(deps["OfferingAssetFactory"]),
                                   abi=load_abi("AssetFactory"))


def _ts(v: datetime) -> int:
    return calendar.timegm(v.timetuple())  # naive datetimes in the DB are UTC


def chain_terms(o, *, asset: str, proceeds: str, retained: str) -> tuple:
    """OfferingEscrow.Terms in struct order (token amounts in 1e18 units, price in raw mUSDC)."""
    return (
        asset, int(o.price_raw), o.soft_cap_tokens * E18, o.hard_cap_tokens * E18, o.min_purchase_tokens * E18,
        o.tier1_max_tokens * E18, o.tier2_max_tokens * E18, _ts(o.opens_at), _ts(o.closes_at), bool(o.foreign_only),
        proceeds, int(o.fee_bps), retained, o.retained_tokens * E18, o.retained_lockup_days * 86400,
    )


def plan_sync(state: str, *, chain_status: str, settled: bool, chain_now: int, opens_at: int) -> list[str]:
    """The system transitions that bring DB `state` in line with the chain, in order."""
    steps: list[str] = []
    s = state
    if s == "scheduled" and (chain_status in ("Succeeded", "Failed") or (chain_status == "Active" and chain_now >= opens_at)):
        steps.append("open")
        s = "open"
    if chain_status == "Cancelled":
        return steps + ["cancelled"] if s in ("scheduled", "open", "paused") else steps
    if s == "open" and chain_status == "Succeeded":
        steps.append("succeeded")
        s = "succeeded"
    elif s == "open" and chain_status == "Failed":
        steps.append("failed")
    if s == "succeeded" and settled:
        steps.append("settled")
    return steps


# ---------------------------------------------------------------- chain reads


def chain_now() -> int:
    """Block time of the next block: Anvil only mines on a transaction, so the latest block can lag
    the wall clock (the next tx is mined at >= now); after evm_increaseTime the chain is ahead."""
    import time

    return max(int(get_web3().eth.get_block("latest")["timestamp"]), int(time.time()))


def chain_view(o: Offering) -> dict:
    """Live numbers for an offering that is on chain."""
    if o.chain_offering_id is None or not available():
        return {"status": None, "sold_tokens": 0, "investor_count": 0, "settled": False}
    e = escrow()
    cid = o.chain_offering_id
    return {
        "status": STATUS[int(e.functions.status(cid).call())],
        "sold_tokens": int(e.functions.sold(cid).call()) // E18,
        "investor_count": int(e.functions.investorCount(cid).call()),
        "settled": bool(e.functions.isSettled(cid).call()),
    }


def position(o: Offering, wallet: str | None) -> dict | None:
    if o.chain_offering_id is None or not wallet or not available():
        return None
    amount, paid, state = escrow().functions.positionOf(o.chain_offering_id, Web3.to_checksum_address(wallet)).call()
    return {"amount_tokens": int(amount) // E18, "paid_raw": str(int(paid)), "state": POSITION[int(state)]}


def identity_subscribed(
    o: Offering,
    wallet: str | None,
    *,
    identity: str | None = None,
    wallets: list[str] | None = None,
) -> int:
    """Tokens already subscribed across the investor's ONCHAINID (on-chain counter + all linked wallets)."""
    if o.chain_offering_id is None or not available():
        return 0
    ident = identity or (onchainid.status(wallet).get("identity") if wallet else None)
    onchain_total = 0
    if ident:
        try:
            onchain_total = int(
                escrow().functions.identitySubscribed(o.chain_offering_id, Web3.to_checksum_address(ident)).call()
            ) // E18
        except Exception as exc:  # noqa: BLE001
            log.warning("Failed to read OfferingEscrow.identitySubscribed(%s, %s): %s", o.chain_offering_id, ident, exc)
            raise ChainError(
                tr(
                    "Không thể kiểm tra hạn mức đăng ký theo hồ sơ định danh số. Vui lòng thử lại sau.",
                    "Could not verify your subscription limit under your Digital Identity. Please try again later.",
                )
            ) from exc
    seen: set[str] = set()
    wallet_total = 0
    for w in [*(wallets or []), wallet]:
        if not w:
            continue
        key = w.lower()
        if key in seen:
            continue
        seen.add(key)
        if ident and wallet and key != wallet.lower() and onchainid.available():
            try:
                w_ident = onchainid.identity_of(w)
            except Exception as exc:  # noqa: BLE001
                log.warning("Failed to read ClaimIdentityRegistry.identity(%s): %s", w, exc)
                raise ChainError(
                    tr(
                        "Không thể kiểm tra hồ sơ định danh số của ví liên kết. Vui lòng thử lại sau.",
                        "Could not verify the Digital Identity of the linked wallet. Please try again later.",
                    )
                ) from exc
            if w_ident is not None and w_ident.lower() != ident.lower():
                continue
        pos = position(o, w)
        if pos and pos["state"] in ("Escrowed", "Held"):
            wallet_total += pos["amount_tokens"]
    return max(onchain_total, wallet_total)


def eligibility(o: Offering, wallet: str | None) -> dict:
    st = onchainid.status(wallet) if wallet else {"verified": False, "tier": 0, "foreign": None}
    tier = int(st.get("tier") or 0)
    limit = o.tier2_max_tokens if tier >= 2 else o.tier1_max_tokens if tier == 1 else 0
    reasons = []
    if not st.get("verified"):
        reasons.append(
            tr(
                "Ví của bạn chưa được xác minh KYC (chưa có hồ sơ định danh số hợp lệ).",
                "Your wallet is not KYC verified yet (missing an active Digital Identity).",
            )
        )
    elif limit <= 0:
        reasons.append(
            tr(
                f"Hạng KYC {tier} không đủ điều kiện tham gia đợt chào bán này.",
                f"KYC Tier {tier} is not eligible to participate in this offering.",
            )
        )
    if o.foreign_only and not st.get("foreign"):
        reasons.append(
            tr(
                "Đợt chào bán này chỉ dành cho NĐT nước ngoài.",
                "This offering is for Foreign Investors Only.",
            )
        )
    return {"eligible": not reasons, "reasons": reasons, "tier": tier, "foreign": st.get("foreign"),
            "limit_tokens": limit}


# ---------------------------------------------------------------- issuer / compliance actions


def tokenize(db: Session, d: AssetDossier, issuer, symbol: str) -> RealEstate:
    """Deploy the fixed-supply AssetToken for an approved dossier (OfferingAssetFactory) and link a
    RealEstate row so documents, dividends and the market keep working on it."""
    from app.services.documents import pin_metadata
    from app.services.ipfs import IpfsError

    if d.state != "approved":
        raise wf.TransitionError(
            "dossier_not_approved",
            tr("Chỉ có thể số hóa hồ sơ đã được phê duyệt niêm yết.", "Only approved property dossiers can be tokenized."),
        )
    if d.token_address:
        raise wf.TransitionError(
            "already_tokenized",
            tr("Hồ sơ tài sản này đã được số hóa trước đó.", "This property dossier has already been tokenized."),
        )
    row = RealEstate(title=d.title, subtype=d.subtype or "apartment", location=d.address, description=d.description,
                     area_m2=d.area_m2, legal_status=f"GCN {d.certificate_no}".strip(), symbol=symbol,
                     issuer_id=d.issuer_id, status="pending", valuation=d.valuation_raw or "")
    db.add(row)
    db.flush()
    try:
        cid, uri, digest = pin_metadata(row, [])
    except (IpfsError, Exception) as exc:  # noqa: BLE001 - lab without an IPFS node: anchor the hash only
        import hashlib

        from app.services.documents import canonical_metadata, metadata_payload

        log.warning("IPFS unavailable, metadata hash only: %s", exc)
        digest = hashlib.sha256(canonical_metadata(metadata_payload(row, []))).digest()
        cid, uri = "", f"sha256:{digest.hex()}"
    f = asset_factory()
    tx_hash = send_role_tx("issuer", issuer.id, "createOfferingAsset", "AssetFactory",
                           f.functions.createOfferingAsset(d.title[:32], symbol, uri, digest, d.max_supply_tokens * E18),
                           db)
    receipt = get_web3().eth.get_transaction_receipt(tx_hash)
    events = f.events.OfferingAssetCreated().process_receipt(receipt)
    if not events:
        db.rollback()
        raise ChainError(
            tr(
                "Không thể xác nhận thông tin token vừa khởi tạo. Vui lòng thử lại.",
                "Could not confirm the newly created property token. Please try again.",
            )
        )
    row.token_address = Web3.to_checksum_address(events[0]["args"]["token"])
    row.metadata_uri, row.metadata_cid, row.metadata_sha256 = uri, cid, "0x" + digest.hex()
    row.create_tx_hash = tx_hash
    row.status = "tokenized"
    if d.valuation_raw and int(d.valuation_raw) > 0:
        # Record the independent appraisal on the token too (same as legacy assets), so the
        # Chain-DB sync check and the valuation screens read the same figure.
        from app.services.chain import asset_token

        send_role_tx("issuer", issuer.id, "updateValuation", "AssetToken",
                     asset_token(row.token_address).functions.updateValuation(int(d.valuation_raw)), db)
    d.token_address = row.token_address
    d.real_estate_id = row.id
    db.commit()
    return row


def schedule(db: Session, o: Offering, issuer, **p) -> str:
    """draft -> scheduled: createOffering on chain from the issuer, then the dossier goes to `offering`."""
    p.pop("tx_hash", None)
    wf.check(db, o, "scheduled", issuer, **p)
    d = o.dossier
    if o.foreign_only and d.token_address:
        tok = asset_token(d.token_address)
        if int(tok.functions.foreignCapBps().call()) != 10_000:
            max_holders = int(tok.functions.maxHolders().call())
            lockup_sec = int(tok.functions.lockupPeriod().call())
            send_role_tx("compliance", issuer.id, "setComplianceRules", "AssetToken",
                         tok.functions.setComplianceRules(10_000, max_holders, lockup_sec), db)
        try:
            if not bool(tok.functions.foreignOnly().call()):
                send_role_tx("compliance", issuer.id, "setForeignOnly", "AssetToken",
                             tok.functions.setForeignOnly(True), db)
        except Exception as exc:  # noqa: BLE001 - legacy token without foreignOnly
            log.debug("setForeignOnly skipped on token %s: %s", d.token_address, exc)
    receiver = (d.spv.wallet_address if d.spv and d.spv.wallet_address else None) or issuer.address
    terms = chain_terms(o, asset=Web3.to_checksum_address(d.token_address),
                        proceeds=Web3.to_checksum_address(receiver), retained=Web3.to_checksum_address(issuer.address))
    e = escrow()
    tx_hash = send_role_tx("issuer", issuer.id, "createOffering", "OfferingEscrow", e.functions.createOffering(terms), db)
    receipt = get_web3().eth.get_transaction_receipt(tx_hash)
    created = e.events.OfferingCreated().process_receipt(receipt)
    o.chain_offering_id = int(created[0]["args"]["id"])
    wf.transition(db, o, "scheduled", issuer, tx_hash=tx_hash, **p)
    wf.transition(db, d, "offering", issuer, reason=f"offering #{o.id} scheduled")
    return tx_hash


def _signer_role(actor) -> str:
    # OfferingEscrow.cancelOffering: creator (issuer) or DEFAULT_ADMIN_ROLE; compliance cancels via the admin key.
    return "issuer" if actor.role_label == "issuer" else "admin"


def move(db: Session, o: Offering, to: str, actor, **p) -> str | None:
    """Staff / issuer transition that has a chain side (pause, resume, cancel); others pass through."""
    client_tx = p.pop("tx_hash", "") or ""  # the chain tx below is what gets logged for chain moves
    if to == "scheduled":
        return schedule(db, o, actor, **p)
    tx_hash = None
    if o.chain_offering_id is not None and to in ("paused", "open", "cancelled"):
        wf.check(db, o, to, actor, **p)
        e = escrow()
        cid = o.chain_offering_id
        if to == "paused":
            tx_hash = send_role_tx("compliance", actor.id, "pauseOffering", "OfferingEscrow", e.functions.pause(cid), db)
        elif to == "open":
            tx_hash = send_role_tx("compliance", actor.id, "resumeOffering", "OfferingEscrow", e.functions.resume(cid), db)
        else:
            tx_hash = send_role_tx(_signer_role(actor), actor.id, "cancelOffering", "OfferingEscrow",
                                   e.functions.cancelOffering(cid), db)
    wf.transition(db, o, to, actor, tx_hash=tx_hash or client_tx, **p)
    return tx_hash


# ---------------------------------------------------------------- event sync


def _cursor(db: Session, address: str) -> ChainSyncCursor:
    row = db.query(ChainSyncCursor).filter(ChainSyncCursor.cursor_key == CURSOR_KEY).one_or_none()
    if row is None or (row.contract_address or "").lower() != address.lower():
        if row is None:
            row, created = get_or_create_cursor(db, CURSOR_KEY, address, -1)
            if not created and (row.contract_address or "").lower() == address.lower():
                return row
        row.contract_address, row.last_block = address, -1
    return row


def read_events(db: Session) -> dict[tuple[int, str], str]:
    """New OfferingEscrow events since the cursor: {(chain offering id, event name): last tx hash}."""
    e = escrow()
    w3 = get_web3()
    cur = _cursor(db, e.address)
    head = int(w3.eth.block_number)
    seen: dict[tuple[int, str], str] = {}
    lo = cur.last_block + 1
    while lo <= head:
        hi = min(head, lo + LOG_CHUNK - 1)
        for name in EVENTS:
            for ev in getattr(e.events, name)().get_logs(from_block=lo, to_block=hi):
                h = ev["transactionHash"]
                h = h.hex() if hasattr(h, "hex") else str(h)
                seen[(int(ev["args"]["id"]), name)] = h if h.startswith("0x") else "0x" + h
        lo = hi + 1
    cur.last_block = head
    cur.updated_at = datetime.utcnow()
    db.commit()
    return seen


_TX_FOR = {"succeeded": "OfferingFinalized", "failed": "OfferingFinalized", "cancelled": "OfferingCancelled",
           "settled": "ProceedsReleased"}


def sync(db: Session) -> list[tuple[int, str]]:
    """Apply chain outcomes to every live offering. Returns [(offering id, new state)]."""
    if not available():
        return []
    try:
        events = read_events(db)
        now = chain_now()
    except Exception as exc:  # noqa: BLE001 - chain down: serve the DB view
        log.warning("offering sync skipped: %s", exc)
        return []
    done = []
    for o in db.query(Offering).filter(Offering.state.in_(SYNC_STATES), Offering.chain_offering_id.isnot(None)).all():
        view = chain_view(o)
        steps = plan_sync(o.state, chain_status=view["status"], settled=view["settled"], chain_now=now,
                          opens_at=_ts(o.opens_at))
        for to in steps:
            ev = _TX_FOR.get(to)
            tx = events.get((o.chain_offering_id, ev), "") if ev else ""
            try:
                wf.transition(db, o, to, None, reason=f"chain: {ev or 'opensAt reached'}", tx_hash=tx)
            except wf.TransitionError as exc:
                log.warning("offering %s sync %s -> %s failed: %s", o.id, o.state, to, exc)
                break
            done.append((o.id, to))
    return done
