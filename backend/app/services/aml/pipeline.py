"""Index events, enrich trades, score with the hybrid detector, persist alerts."""

from __future__ import annotations

import json
import logging
from datetime import datetime

from sqlalchemy.orm import Session
from web3 import Web3

from app.models.db import AmlAlert, ChainEvent, User
from app.services.aml.constants import MODEL_VERSION, ZERO
from app.services.aml.features import features_for, zscores
from app.services.aml.indexer import index_from_chain
from app.services.aml.report import compute_report_hash
from app.services.aml.rules import apply_rules
from app.services.aml.trades import Trade, events_to_trades
from app.services.notify import notify

log = logging.getLogger("rwa.aml")


def _payload(ev: ChainEvent) -> dict:
    try:
        return json.loads(ev.payload or "{}")
    except ValueError:
        return {}


def _valuation_timeline(events: list[ChainEvent]) -> dict[str, list[tuple[int, int]]]:
    out: dict[str, list[tuple[int, int]]] = {}
    for ev in events:
        if ev.event_name != "ValuationUpdated" or not ev.token_address:
            continue
        raw = int(_payload(ev).get("newValuation") or 0)
        out.setdefault(ev.token_address.lower(), []).append((ev.block_timestamp, raw))
    for rows in out.values():
        rows.sort()
    return out


def _supply_timeline(events: list[ChainEvent]) -> dict[str, list[tuple[int, int]]]:
    """Cumulative supply after each mint/burn, keyed by token, entries (timestamp, supply)."""
    acc: dict[str, int] = {}
    series: dict[str, list[tuple[int, int]]] = {}
    for ev in sorted(events, key=lambda e: (e.block_number, e.log_index)):
        if ev.event_name != "Transfer" or not ev.token_address:
            continue
        token = ev.token_address.lower()
        amount = int(ev.amount or 0)
        if (ev.from_addr or "").lower() == ZERO.lower():
            acc[token] = acc.get(token, 0) + amount
            series.setdefault(token, []).append((ev.block_timestamp, acc[token]))
        elif (ev.to_addr or "").lower() == ZERO.lower():
            acc[token] = max(acc.get(token, 0) - amount, 0)
            series.setdefault(token, []).append((ev.block_timestamp, acc[token]))
    return series


def _lookup(series: list[tuple[int, int]], ts: int) -> int | None:
    val = None
    for t, v in series:
        if t <= ts:
            val = v
        else:
            break
    return val


def _first_seen(events: list[ChainEvent]) -> dict[str, int]:
    first: dict[str, int] = {}

    def touch(addr: str | None, ts: int) -> None:
        if not addr:
            return
        key = addr.lower()
        if key == ZERO.lower():
            return
        prev = first.get(key)
        if prev is None or ts < prev:
            first[key] = ts

    for ev in events:
        if ev.event_name == "Whitelisted" and _payload(ev).get("status", True):
            touch(ev.to_addr, ev.block_timestamp)
        elif ev.event_name == "Transfer":
            touch(ev.from_addr, ev.block_timestamp)
            touch(ev.to_addr, ev.block_timestamp)
        elif ev.event_name in ("PrimaryPurchased", "MarketPurchased"):
            touch(ev.to_addr, ev.block_timestamp)
            touch(ev.from_addr, ev.block_timestamp)
    return first


_FOREIGN_CACHE: dict[str, tuple[int, int]] = {}


def _current_foreign(token_addr: str | None) -> tuple[int, int]:
    if not token_addr:
        return 0, 3000
    key = token_addr.lower()
    cached = _FOREIGN_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        from app.services.chain import asset_token

        token = asset_token(token_addr)
        pair = (int(token.functions.foreignShareBps().call()), int(token.functions.foreignCapBps().call()))
        _FOREIGN_CACHE[key] = pair
        return pair
    except Exception:
        return 0, 3000


def enrich_trades(trades: list[Trade], events: list[ChainEvent], *, allow_rpc: bool = True) -> list[Trade]:
    vals = _valuation_timeline(events)
    supplies = _supply_timeline(events)
    first = _first_seen(events)
    foreign_cache: dict[str, tuple[int, int]] = {}
    for tr in trades:
        key = (tr.token or "").lower()
        val_raw = _lookup(vals.get(key, []), tr.timestamp)
        supply = _lookup(supplies.get(key, []), tr.timestamp)
        if val_raw and supply:
            tr.valuation_per_token = (val_raw * 10**18) // supply
        tr.wallet_first_ts = first.get(tr.subject.lower(), first.get(tr.from_addr.lower() if tr.from_addr else "", None))
        if key not in foreign_cache:
            if allow_rpc:
                foreign_cache[key] = _current_foreign(tr.token)
            else:
                foreign_cache[key] = _FOREIGN_CACHE.get(key, (0, 3000))
        tr.foreign_share_bps, tr.foreign_cap_bps = foreign_cache[key]
    return trades


def _score_one(trade: Trade, history: list[Trade]) -> dict:
    feat = features_for(trade, history)
    flags = apply_rules(trade, feat)
    if_part = {"iforest_score": None, "risk_score": 0.0, "if_flagged": False, "model_version": MODEL_VERSION}
    means, stds = {}, {}
    try:
        from app.services.aml.model import get_model, score_features

        pipe, meta = get_model()
        if_part = score_features(feat, pipe, meta)
        means, stds = meta.get("means") or {}, meta.get("stds") or {}
    except FileNotFoundError:
        log.warning("AML model artifacts missing; scoring with rules only")
    hard = any(f["severity"] in ("high", "medium") for f in flags)
    risk = float(if_part.get("risk_score") or 0.0)
    if hard:
        risk = max(risk, 75.0 if any(f["severity"] == "high" for f in flags) else 65.0)
    elif flags:
        risk = max(risk, 55.0)
    flagged = hard or bool(if_part.get("if_flagged"))
    contrib = zscores(feat, means, stds, top_k=5) if means else []
    return {
        "feat": feat,
        "flags": flags,
        "iforest_score": if_part.get("iforest_score"),
        "risk_score": risk,
        "if_flagged": bool(if_part.get("if_flagged")),
        "flagged": flagged,
        "contributions": contrib,
        "model_version": if_part.get("model_version") or MODEL_VERSION,
    }


def load_history(db: Session, *, allow_rpc: bool = True) -> tuple[list[ChainEvent], list[Trade]]:
    events = db.query(ChainEvent).order_by(ChainEvent.block_number, ChainEvent.log_index).all()
    trades = enrich_trades(events_to_trades(events), events, allow_rpc=allow_rpc)
    return events, trades


def score_new(db: Session, *, persist_all: bool = False, allow_rpc: bool = True) -> dict:
    """Score trades that do not yet have an aml_alerts row. Persist flagged ones (or all if asked)."""
    events, trades = load_history(db, allow_rpc=allow_rpc)
    existing = {
        (r.tx_hash.lower(), int(r.log_index))
        for r in db.query(AmlAlert.tx_hash, AmlAlert.log_index).all()
    }
    history: list[Trade] = []
    created = 0
    flagged_n = 0
    new_alerts: list[AmlAlert] = []
    for tr in trades:
        history.append(tr)
        key = (tr.tx_hash.lower(), int(tr.log_index))
        if key in existing:
            continue
        result = _score_one(tr, history)
        if not result["flagged"] and not persist_all:
            continue
        flagged_n += 1 if result["flagged"] else 0
        created_at = datetime.utcnow()
        ts = int(tr.timestamp or 0)
        codes = [f["code"] for f in result["flags"]]
        digest = compute_report_hash(
            tx_hash=tr.tx_hash,
            log_index=tr.log_index,
            risk_score=result["risk_score"],
            rule_codes=codes,
            features=result["feat"],
            model_version=result["model_version"],
            created_at_ts=ts,
        )
        row = AmlAlert(
            event_id=tr.event_id,
            tx_hash=tr.tx_hash,
            log_index=tr.log_index,
            kind=tr.kind,
            wallet=Web3.to_checksum_address(tr.subject) if tr.subject else tr.subject,
            counterparty=Web3.to_checksum_address(tr.counterparty) if tr.counterparty else None,
            real_estate_id=tr.real_estate_id,
            token_address=tr.token or None,
            amount=str(tr.amount),
            cost=None if tr.cost is None else str(tr.cost),
            price_per_token=None if tr.price_per_token is None else str(tr.price_per_token),
            block_number=tr.block_number,
            block_timestamp=tr.timestamp,
            risk_score=result["risk_score"],
            iforest_score=result["iforest_score"],
            rule_flags=json.dumps(result["flags"], ensure_ascii=False),
            feature_vector=json.dumps(result["feat"], ensure_ascii=False),
            contributions=json.dumps(result["contributions"], ensure_ascii=False),
            model_version=result["model_version"],
            status="open",
            report_hash=digest,
            created_at=created_at,
        )
        db.add(row)
        new_alerts.append(row)
        created += 1
        existing.add(key)
    if created:
        db.commit()
        for row in new_alerts:
            if row.risk_score < 50:
                continue
            symbol = ""
            if row.real_estate_id:
                from app.models.db import RealEstate

                asset = db.get(RealEstate, row.real_estate_id)
                symbol = (asset.symbol + " ") if asset else ""
            for officer in db.query(User).filter(User.role_label == "compliance").all():
                notify(
                    db,
                    officer.id,
                    "aml",
                    f"Cảnh báo AML {symbol}".strip(),
                    f"Giao dịch {row.kind} của {row.wallet[:10]}… đạt điểm rủi ro {row.risk_score:.0f}/100. "
                    "Hệ thống chỉ gợi ý — vui lòng xem hàng đợi và quyết định.",
                    tx_hash=row.tx_hash,
                    link="/dashboard/aml",
                    title_en=f"AML alert {symbol}".strip(),
                    message_en=f"{row.kind} transaction by {row.wallet[:10]}… scored {row.risk_score:.0f}/100. "
                    "Automated flag only — please review the queue and decide.",
                )
    return {"scored_new_flagged": flagged_n, "inserted": created, "trades": len(trades)}


def index_and_score(db: Session) -> dict:
    indexed = index_from_chain(db)
    scored = score_new(db)
    return {**indexed, **scored}


def on_new_transaction(db: Session, receipt=None) -> None:
    """Best-effort hook after a signed tx is mined. Never raises into the caller.

    Skips the first full backfill (too slow mid-request). Indexes only the mined
    receipt's logs and scores unseen trades without extra eth_call enrichment.
    POST /compliance/aml/index remains the full catch-up path.
    """
    try:
        from app.models.db import ChainSyncCursor

        if db.query(ChainSyncCursor).first() is None:
            return
        if receipt is not None:
            from app.services.aml.indexer import index_receipt

            index_receipt(db, receipt)
        else:
            index_from_chain(db)
        score_new(db, allow_rpc=False)
    except Exception:  # noqa: BLE001
        log.exception("AML hook failed")
        try:
            db.rollback()
        except Exception:
            pass
