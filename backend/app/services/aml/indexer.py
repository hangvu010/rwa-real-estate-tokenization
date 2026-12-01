"""Index on-chain events into chain_events. The chain is the source of truth."""

from __future__ import annotations

import json
import logging
from datetime import datetime

from sqlalchemy.orm import Session
from web3 import Web3

from app.models.db import ChainEvent, ChainSyncCursor, RealEstate
from app.services.aml.constants import ZERO
from app.services.chain import asset_token, contract, get_web3, load_deployments

log = logging.getLogger("rwa.aml.indexer")
CHUNK = 2_000
SKIP_EVENTS = {"MetadataURIUpdated", "MetadataUpdated", "TokensLockedUntil", "ForeignStatusSynced"}


def _cs(addr: str | None) -> str | None:
    if not addr:
        return None
    try:
        return Web3.to_checksum_address(addr)
    except Exception:
        return addr


def _hx(value) -> str:
    if value is None:
        return ""
    if hasattr(value, "hex"):
        text = value.hex()
    else:
        text = str(value)
    text = text.removeprefix("0x")
    return "0x" + text


def _cursor(db: Session, key: str, address: str) -> ChainSyncCursor:
    row = db.query(ChainSyncCursor).filter(ChainSyncCursor.cursor_key == key).one_or_none()
    if row is None:
        row = ChainSyncCursor(cursor_key=key, contract_address=address, last_block=-1, updated_at=datetime.utcnow())
        db.add(row)
        db.flush()
    return row


def _block_times(w3, numbers: set[int], cache: dict[int, int]) -> None:
    missing = [n for n in numbers if n not in cache]
    for n in missing:
        try:
            block = w3.eth.get_block(n)
            cache[n] = int(block["timestamp"])
        except Exception:
            cache[n] = 0


def _existing_keys(db: Session, hashes: list[tuple[str, int]]) -> set[tuple[str, int]]:
    if not hashes:
        return set()
    # SQLite is fine with a moderate IN clause.
    tx_set = {h for h, _ in hashes}
    rows = db.query(ChainEvent.tx_hash, ChainEvent.log_index).filter(ChainEvent.tx_hash.in_(list(tx_set))).all()
    return {(r.tx_hash.lower(), int(r.log_index)) for r in rows}


def _iter_logs(ev, start: int, end: int):
    if start > end:
        return
    for lo in range(start, end + 1, CHUNK):
        hi = min(lo + CHUNK - 1, end)
        try:
            yield from ev.get_logs(from_block=lo, to_block=hi)
        except Exception as exc:  # noqa: BLE001
            log.warning("get_logs failed %s [%s, %s]: %s", ev, lo, hi, exc)


def _token_map(db: Session) -> dict[str, int]:
    out = {}
    for row in db.query(RealEstate).filter(RealEstate.token_address.isnot(None)).all():
        out[row.token_address.lower()] = row.id
    return out


def _add(
    db: Session,
    *,
    chain_id: int,
    ev,
    event_name: str,
    token: str | None,
    assets: dict[str, int],
    times: dict[int, int],
    from_addr: str | None = None,
    to_addr: str | None = None,
    amount=None,
    cost=None,
    price=None,
    listing_id: int | None = None,
    payload: dict | None = None,
) -> ChainEvent | None:
    tx = _hx(ev["transactionHash"])
    log_index = int(ev["logIndex"])
    block = int(ev["blockNumber"])
    token_cs = _cs(token)
    row = ChainEvent(
        chain_id=chain_id,
        block_number=block,
        block_timestamp=int(times.get(block, 0)),
        tx_hash=tx,
        log_index=log_index,
        contract=_cs(ev["address"]) or ev["address"],
        event_name=event_name,
        token_address=token_cs,
        real_estate_id=assets.get((token or "").lower()) if token else None,
        from_addr=_cs(from_addr),
        to_addr=_cs(to_addr),
        amount=None if amount is None else str(int(amount)),
        cost=None if cost is None else str(int(cost)),
        price_per_token=None if price is None else str(int(price)),
        listing_id=listing_id,
        payload=json.dumps(payload or {}, default=str),
        created_at=datetime.utcnow(),
    )
    db.add(row)
    return row




def dividend_distributor_addresses(db: Session) -> list[str]:
    """Current DividendDistributor plus any older one that still has distributions in the DB
    (a redeploy must not stop claims on the old contract from being marked)."""
    from app.models.db import DividendDistribution

    out: list[str] = []
    current = load_deployments().get("DividendDistributor")
    if current:
        out.append(Web3.to_checksum_address(current))
    rows = (
        db.query(DividendDistribution.distributor_address)
        .filter(DividendDistribution.mode == "merkle", DividendDistribution.distributor_address.isnot(None))
        .distinct()
        .all()
    )
    for (addr,) in rows:
        a = Web3.to_checksum_address(addr)
        if a not in out:
            out.append(a)
    return out

def _event_specs(db: Session):
    """(cursor_key, address, event_obj, event_name, parse) for every watched contract."""
    deps = load_deployments()
    assets = _token_map(db)
    specs: list[tuple] = []

    if deps.get("Marketplace"):
        m = contract("Marketplace")
        specs.append((
            f"Marketplace:{m.address}",
            m.address,
            m.events.Listed(),
            "Listed",
            lambda ev: dict(
                token=ev["args"]["assetToken"],
                from_addr=ev["args"]["seller"],
                amount=ev["args"]["amount"],
                price=ev["args"]["pricePerToken"],
                listing_id=int(ev["args"]["listingId"]),
            ),
        ))
        specs.append((
            f"MarketplacePurchased:{m.address}",
            m.address,
            m.events.Purchased(),
            "MarketPurchased",
            lambda ev: dict(
                to_addr=ev["args"]["buyer"],
                amount=ev["args"]["amount"],
                cost=ev["args"]["cost"],
                listing_id=int(ev["args"]["listingId"]),
                payload={"remaining": int(ev["args"]["remaining"])},
            ),
        ))
        specs.append((
            f"MarketplaceCancelled:{m.address}",
            m.address,
            m.events.Cancelled(),
            "Cancelled",
            lambda ev: dict(
                from_addr=ev["args"]["seller"],
                listing_id=int(ev["args"]["listingId"]),
                amount=ev["args"]["remaining"],
            ),
        ))
    if deps.get("PrimarySale"):
        s = contract("PrimarySale")
        specs.append((
            f"PrimarySaleOpened:{s.address}",
            s.address,
            s.events.SaleOpened(),
            "SaleOpened",
            lambda ev: dict(
                token=ev["args"]["asset"],
                from_addr=ev["args"]["seller"],
                amount=ev["args"]["inventory"],
                price=ev["args"]["pricePerToken"],
                payload={"proceedsReceiver": ev["args"]["proceedsReceiver"]},
            ),
        ))
        specs.append((
            f"PrimarySalePurchased:{s.address}",
            s.address,
            s.events.Purchased(),
            "PrimaryPurchased",
            lambda ev: dict(
                token=ev["args"]["asset"],
                to_addr=ev["args"]["buyer"],
                amount=ev["args"]["amount"],
                cost=ev["args"]["cost"],
                payload={"inventory": int(ev["args"]["inventory"])},
            ),
        ))
        specs.append((
            f"PrimarySaleClosed:{s.address}",
            s.address,
            s.events.SaleClosed(),
            "SaleClosed",
            lambda ev: dict(token=ev["args"]["asset"], from_addr=ev["args"]["seller"]),
        ))
    if deps.get("IdentityRegistry"):
        r = contract("IdentityRegistry")
        specs.append((
            f"IdentityWhitelisted:{r.address}",
            r.address,
            r.events.Whitelisted(),
            "Whitelisted",
            lambda ev: dict(to_addr=ev["args"]["account"], payload={"status": bool(ev["args"]["status"])}),
        ))
        specs.append((
            f"IdentityNationality:{r.address}",
            r.address,
            r.events.InvestorNationality(),
            "InvestorNationality",
            lambda ev: dict(to_addr=ev["args"]["account"], payload={"foreign": bool(ev["args"]["foreign"])}),
        ))
    for dd_addr in dividend_distributor_addresses(db):
        dd = contract("DividendDistributor", dd_addr)
        # Merkle dividends: claims are marked in dividend_payouts from these rows
        # (app/api/dividends.py apply_dividend_events). Not AML trades: events_to_trades ignores them.
        specs.append((
            f"DividendCreated:{dd.address}",
            dd.address,
            dd.events.DistributionCreated(),
            "DividendCreated",
            lambda ev: dict(
                token=ev["args"]["assetToken"],
                from_addr=ev["args"]["issuer"],
                amount=ev["args"]["total"],
                payload={
                    "distributionId": int(ev["args"]["distributionId"]),
                    "merkleRoot": _hx(ev["args"]["merkleRoot"]),
                    "snapshotBlock": int(ev["args"]["snapshotBlock"]),
                    "deadline": int(ev["args"]["deadline"]),
                },
            ),
        ))
        specs.append((
            f"DividendClaimed:{dd.address}",
            dd.address,
            dd.events.Claimed(),
            "DividendClaimed",
            lambda ev: dict(
                to_addr=ev["args"]["account"],
                amount=ev["args"]["amount"],
                payload={"distributionId": int(ev["args"]["distributionId"])},
            ),
        ))
        specs.append((
            f"DividendReclaimed:{dd.address}",
            dd.address,
            dd.events.Reclaimed(),
            "DividendReclaimed",
            lambda ev: dict(
                to_addr=ev["args"]["issuer"],
                amount=ev["args"]["amount"],
                payload={"distributionId": int(ev["args"]["distributionId"])},
            ),
        ))

    for addr, asset_id in list(assets.items()):
        try:
            token = asset_token(addr)
        except Exception:
            continue
        taddr = token.address
        specs.append((
            f"Transfer:{taddr}",
            taddr,
            token.events.Transfer(),
            "Transfer",
            lambda ev, a=taddr: dict(
                token=a,
                from_addr=ev["args"]["from"],
                to_addr=ev["args"]["to"],
                amount=ev["args"]["value"],
            ),
        ))
        specs.append((
            f"ValuationUpdated:{taddr}",
            taddr,
            token.events.ValuationUpdated(),
            "ValuationUpdated",
            lambda ev, a=taddr: dict(
                token=a,
                from_addr=ev["args"]["issuer"],
                payload={
                    "oldValuation": int(ev["args"]["oldValuation"]),
                    "newValuation": int(ev["args"]["newValuation"]),
                },
            ),
        ))
        specs.append((
            f"Frozen:{taddr}",
            taddr,
            token.events.Frozen(),
            "Frozen",
            lambda ev, a=taddr: dict(
                token=a, to_addr=ev["args"]["account"], payload={"frozen": bool(ev["args"]["status"])}
            ),
        ))
        specs.append((
            f"ForcedTransfer:{taddr}",
            taddr,
            token.events.ForcedTransfer(),
            "ForcedTransfer",
            lambda ev, a=taddr: dict(
                token=a, from_addr=ev["args"]["from"], to_addr=ev["args"]["to"], amount=ev["args"]["amount"]
            ),
        ))
        specs.append((
            f"ComplianceRulesUpdated:{taddr}",
            taddr,
            token.events.ComplianceRulesUpdated(),
            "ComplianceRulesUpdated",
            lambda ev, a=taddr: dict(
                token=a,
                payload={
                    "foreignCapBps": int(ev["args"]["foreignCapBps"]),
                    "maxHolders": int(ev["args"]["maxHolders"]),
                    "lockupPeriod": int(ev["args"]["lockupPeriod"]),
                },
            ),
        ))
    return specs, assets


def _persist_collected(db: Session, *, chain_id: int, collected: list, assets: dict, times: dict, scanned: int, update_cursors: bool = True) -> dict:
    existing = _existing_keys(db, [(_hx(ev["transactionHash"]), int(ev["logIndex"])) for _, ev, _ in collected])
    inserted = 0
    for name, ev, fields in collected:
        key = (_hx(ev["transactionHash"]).lower(), int(ev["logIndex"]))
        if key in existing:
            continue
        _add(
            db,
            chain_id=chain_id,
            ev=ev,
            event_name=name,
            token=fields.get("token"),
            assets=assets,
            times=times,
            from_addr=fields.get("from_addr"),
            to_addr=fields.get("to_addr"),
            amount=fields.get("amount"),
            cost=fields.get("cost"),
            price=fields.get("price"),
            listing_id=fields.get("listing_id"),
            payload=fields.get("payload"),
        )
        inserted += 1
        existing.add(key)
    db.commit()
    head = max((int(ev["blockNumber"]) for _, ev, _ in collected), default=0)
    return {"head": head, "scanned_logs": scanned, "inserted": inserted, "chain_id": chain_id}


def index_from_chain(db: Session, only_prefixes: tuple[str, ...] | None = None) -> dict:
    """Pull new logs from the last cursor to head. Returns counts.

    `only_prefixes` limits the run to specs whose cursor key starts with one of them
    (e.g. ("Dividend",) to sync Merkle dividend claims without a full AML catch-up)."""
    w3 = get_web3()
    chain_id = int(w3.eth.chain_id)
    head = int(w3.eth.block_number)
    specs, assets = _event_specs(db)
    if only_prefixes:
        specs = [sp for sp in specs if sp[0].startswith(only_prefixes)]
    times: dict[int, int] = {}
    seen_blocks: set[int] = set()
    collected: list[tuple] = []

    scanned = 0
    for start_key, address, ev_obj, name, parse in specs:
        if not address:
            continue
        addr = Web3.to_checksum_address(address)
        cur = _cursor(db, start_key, addr)
        start = int(cur.last_block) + 1
        logs = list(_iter_logs(ev_obj, start, head))
        for ev in logs:
            seen_blocks.add(int(ev["blockNumber"]))
            collected.append((name, ev, parse(ev)))
            scanned += 1
        cur.last_block = head
        cur.contract_address = addr
        cur.updated_at = datetime.utcnow()

    _block_times(w3, seen_blocks, times)
    result = _persist_collected(db, chain_id=chain_id, collected=collected, assets=assets, times=times, scanned=scanned)
    result["head"] = head
    return result


def index_receipt(db: Session, receipt) -> dict:
    """Index logs of a single mined receipt. Does not advance cursors (POST /index catch-up does)."""
    from web3.logs import DISCARD

    w3 = get_web3()
    chain_id = int(w3.eth.chain_id)
    block = int(receipt["blockNumber"])
    times: dict[int, int] = {}
    _block_times(w3, {block}, times)
    specs, assets = _event_specs(db)
    wanted = {(lg["address"].lower() if isinstance(lg["address"], str) else lg["address"]) for lg in receipt.get("logs") or []}
    # normalize
    wanted = {str(a).lower() for a in wanted}
    collected: list[tuple] = []
    scanned = 0
    for _key, address, ev_obj, name, parse in specs:
        if not address or address.lower() not in wanted:
            continue
        try:
            decoded = ev_obj.process_receipt(receipt, errors=DISCARD)
        except Exception as exc:  # noqa: BLE001
            log.warning("process_receipt failed %s: %s", name, exc)
            continue
        for ev in decoded:
            collected.append((name, ev, parse(ev)))
            scanned += 1
    result = _persist_collected(db, chain_id=chain_id, collected=collected, assets=assets, times=times, scanned=scanned)
    result["head"] = block
    return result
