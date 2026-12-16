"""Anchor the head of the hash-chained state-transition log on RiskAnchor (spec: audit log, P0).

`anchor` sends RiskAnchor.anchorAudit(entry_hash of the newest row, row count) from the compliance
key, after checking the local chain is intact. `verify` re-checks the local chain and that row
#entries still has the entry_hash anchored on chain: rewriting history (even with every hash
recomputed) breaks that match, so the DB alone can no longer be edited silently."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.core.i18n import tr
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
        raise AnchorError(
            "contract_outdated",
            tr(
                "Hệ thống lưu vết kiểm toán trên môi trường này là phiên bản cũ. Vui lòng khởi động lại môi trường thử nghiệm.",
                "The audit anchoring module on this environment is outdated. Please reset the demo environment.",
            ),
        ) from exc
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
        raise AnchorError("not_deployed", tr("Chức năng ghi dấu nhật ký kiểm toán chưa sẵn sàng.", "Audit anchoring is not available yet."))
    count = _rows(db).count()
    if count == 0:
        raise AnchorError("empty_log", tr("Nhật ký trạng thái chưa có bản ghi nào để ghi dấu.", "There are no audit log entries to anchor yet."))
    ok, bad = wf.verify_chain(db)
    if not ok:
        raise AnchorError(
            "log_broken",
            tr(f"Nhật ký kiểm toán có sai lệch tại bản ghi #{bad}, không thể ghi dấu.", f"Audit log integrity check failed at entry #{bad}; anchoring aborted."),
        )
    if _read_latest()["entries"] >= count:
        raise AnchorError("already_anchored", tr("Không có bản ghi mới kể từ lần ghi dấu gần nhất.", "No new entries since the last audit anchor."))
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
