"""Anchor the head of the hash-chained state-transition log on RiskAnchor (spec: audit log, P0).

`anchor` sends RiskAnchor.anchorAudit(entry_hash of the newest row, row count) from the compliance
key, after checking the local chain is intact. `verify` re-checks the local chain and that row
#entries still has the entry_hash anchored on chain: rewriting history (even with every hash
recomputed) breaks that match, so the DB alone can no longer be edited silently."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.models.db import AuditAnchor, StateTransition
from app.services import workflow as wf
from app.services.chain import ChainError, contract, load_deployments, send_role_tx


class AnchorError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

    def as_detail(self) -> dict:
        return {"code": self.code, "message": self.message}


def available() -> bool:
    return bool(load_deployments().get("RiskAnchor"))


def _risk():
    return contract("RiskAnchor")


def _read_latest() -> dict:
    try:
        head, entries, at = _risk().functions.latestAudit().call()
    except Exception as exc:  # noqa: BLE001 - RiskAnchor deployed before P0 has no latestAudit()
        raise AnchorError("contract_outdated",
                          "RiskAnchor trên lab này là bản cũ (chưa có anchorAudit): hãy triển khai lại (make demo-reset)") from exc
    h = bytes(head).hex()
    return {"head": None if int(entries) == 0 else h, "entries": int(entries), "at": int(at)}


def _send_anchor(head_hex: str, entries: int, actor_id: int | None, db: Session) -> str:
    return send_role_tx("compliance", actor_id, "anchorAudit", "RiskAnchor",
                        _risk().functions.anchorAudit(bytes.fromhex(head_hex), int(entries)), db,
                        note=f"audit head {head_hex} entries {entries}")


def _rows(db: Session):
    return db.query(StateTransition).order_by(StateTransition.id)


def anchor(db: Session, actor) -> dict:
    if not available():
        raise AnchorError("not_deployed", "Chưa triển khai RiskAnchor")
    count = _rows(db).count()
    if count == 0:
        raise AnchorError("empty_log", "Nhật ký trạng thái chưa có bản ghi nào để neo")
    ok, bad = wf.verify_chain(db)
    if not ok:
        raise AnchorError("log_broken", f"Nhật ký đã bị sửa (bản ghi #{bad}): không neo một nhật ký hỏng")
    if _read_latest()["entries"] >= count:
        raise AnchorError("already_anchored", "Không có bản ghi mới kể từ lần neo trước")
    last = _rows(db).offset(count - 1).first()
    try:
        tx_hash = _send_anchor(last.entry_hash, count, getattr(actor, "id", None), db)
    except ChainError as exc:
        raise AnchorError("chain_error", str(exc)) from exc
    row = AuditAnchor(head=last.entry_hash, entries=count, last_transition_id=last.id, tx_hash=tx_hash,
                      contract_address=load_deployments().get("RiskAnchor") or "",
                      anchored_by=getattr(actor, "id", None), created_at=datetime.utcnow())
    db.add(row)
    db.commit()
    return {"head": row.head, "entries": row.entries, "last_transition_id": row.last_transition_id,
            "tx_hash": tx_hash}


def verify(db: Session) -> dict:
    chain_ok, bad = wf.verify_chain(db)
    total = _rows(db).count()
    out = {"chain_ok": chain_ok, "first_bad_id": bad, "entries": total, "anchored": None, "matches": None,
           "entries_since_anchor": None, "history": []}
    for a in db.query(AuditAnchor).order_by(AuditAnchor.id.desc()).limit(20):
        out["history"].append({"head": a.head, "entries": a.entries, "tx_hash": a.tx_hash,
                               "created_at": a.created_at.isoformat() + "Z" if a.created_at else None})
    if available():
        latest = _read_latest()
        if latest["entries"]:
            row = _rows(db).offset(latest["entries"] - 1).first() if total >= latest["entries"] else None
            out["anchored"] = {"head": latest["head"], "entries": latest["entries"],
                               "anchored_at": datetime.utcfromtimestamp(latest["at"]).isoformat() + "Z"}
            out["db_head_at_anchor"] = row.entry_hash if row else None
            out["matches"] = bool(row and row.entry_hash == latest["head"])
            out["entries_since_anchor"] = total - latest["entries"]
    out["ok"] = bool(chain_ok and out["matches"] is not False)
    return out


__all__ = ["AnchorError", "anchor", "verify"]
