"""Compliance AML queue: index events, score trades, review (dismiss / escalate / freeze)."""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from web3 import Web3

from app.core.i18n import tr
from app.models.db import AmlAlert, RealEstate, User, get_db
from app.services.aml.constants import DECISION_DISMISSED, DECISION_ESCALATED, DECISION_FROZEN
from app.services.aml.pipeline import index_and_score, score_new
from app.services.aml.report import compute_report_hash
from app.services.auth import require_role
from app.services.chain import asset_token, contract, load_deployments, send_role_tx
from app.services.notify import notify, user_by_address

router = APIRouter(prefix="/compliance/aml", tags=["aml"])


class ReviewBody(BaseModel):
    note: str = Field(default="", max_length=500)


class FreezeBody(ReviewBody):
    # Opt-in: also revoke the flagged wallet's KYC (ONCHAINID claims + legacy whitelist).
    revoke_kyc: bool = False


def _asset_symbol(db: Session, asset_id: int | None) -> tuple[str | None, str | None]:
    if not asset_id:
        return None, None
    row = db.get(RealEstate, asset_id)
    if not row:
        return None, None
    return row.title, row.symbol


def _payload(row: AmlAlert, db: Session) -> dict:
    title, symbol = _asset_symbol(db, row.real_estate_id)
    try:
        flags = json.loads(row.rule_flags or "[]")
    except ValueError:
        flags = []
    try:
        features = json.loads(row.feature_vector or "{}")
    except ValueError:
        features = {}
    try:
        contrib = json.loads(row.contributions or "[]")
    except ValueError:
        contrib = []
    wallet_user = user_by_address(db, row.wallet)
    counter = user_by_address(db, row.counterparty)
    reviewer = db.get(User, row.reviewer_id) if row.reviewer_id else None
    return {
        "id": row.id,
        "event_id": row.event_id,
        "tx_hash": row.tx_hash,
        "log_index": row.log_index,
        "kind": row.kind,
        "wallet": row.wallet,
        "wallet_name": wallet_user.display_name if wallet_user else None,
        "wallet_user_id": wallet_user.id if wallet_user else None,
        "counterparty": row.counterparty,
        "counterparty_name": counter.display_name if counter else None,
        "real_estate_id": row.real_estate_id,
        "title": title,
        "symbol": symbol,
        "token_address": row.token_address,
        "amount": row.amount,
        "cost": row.cost,
        "price_per_token": row.price_per_token,
        "block_number": row.block_number,
        "block_timestamp": row.block_timestamp,
        "risk_score": row.risk_score,
        "iforest_score": row.iforest_score,
        "rule_flags": flags,
        "feature_vector": features,
        "contributions": contrib,
        "model_version": row.model_version,
        "status": row.status,
        "reviewer": reviewer.display_name if reviewer else None,
        "reviewed_at": row.reviewed_at.isoformat() + "Z" if row.reviewed_at else None,
        "note": row.note,
        "report_hash": row.report_hash,
        "anchor_tx_hash": row.anchor_tx_hash,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
    }


def _ensure_hash(row: AmlAlert) -> str:
    if row.report_hash:
        return row.report_hash
    try:
        flags = json.loads(row.rule_flags or "[]")
        feat = json.loads(row.feature_vector or "{}")
    except ValueError:
        flags, feat = [], {}
    digest = compute_report_hash(
        tx_hash=row.tx_hash,
        log_index=row.log_index,
        risk_score=row.risk_score,
        rule_codes=[f.get("code") for f in flags if f.get("code")],
        features=feat,
        model_version=row.model_version or "",
        created_at_ts=int(row.block_timestamp or 0),
    )
    row.report_hash = digest
    return digest


def _anchor(row: AmlAlert, decision: int, officer: User, db: Session) -> str | None:
    deps = load_deployments()
    addr = deps.get("RiskAnchor")
    if not addr:
        return None
    try:
        risk = contract("RiskAnchor", addr)
    except Exception:
        try:
            risk = contract("RiskAnchor")
        except Exception:
            return None
    digest = _ensure_hash(row)
    asset = Web3.to_checksum_address(row.token_address) if row.token_address else Web3.to_checksum_address("0x" + "00" * 20)
    account = Web3.to_checksum_address(row.wallet) if row.wallet else asset
    tx_hash = send_role_tx(
        role="compliance",
        user_id=officer.id,
        action="amlAnchor",
        contract_name="RiskAnchor",
        fn=risk.functions.anchor(digest, account, asset, decision, int(row.id)),
        db=db,
        note=json.dumps({"alert_id": row.id, "decision": decision, "report_hash": digest}, ensure_ascii=False),
    )
    row.anchor_tx_hash = tx_hash
    return tx_hash


@router.post("/index")
def index_events(
    _: User = Depends(require_role("compliance", "admin")),
    db: Session = Depends(get_db),
):
    try:
        return index_and_score(db)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=tr(
                f"Không thể đồng bộ dữ liệu giao dịch từ hệ thống: {exc}",
                f"Could not sync transaction events from the network: {exc}",
            ),
        ) from exc


@router.post("/score")
def rescore(
    _: User = Depends(require_role("compliance", "admin")),
    db: Session = Depends(get_db),
):
    try:
        return score_new(db)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=500,
            detail=tr(
                f"Không thể chấm điểm rủi ro giao dịch: {exc}",
                f"Could not calculate AML risk scores: {exc}",
            ),
        ) from exc


@router.get("/alerts")
def list_alerts(
    status: str | None = None,
    kind: str | None = None,
    limit: int = 200,
    _: User = Depends(require_role("compliance", "auditor")),
    db: Session = Depends(get_db),
):
    q = db.query(AmlAlert)
    if status:
        q = q.filter(AmlAlert.status == status)
    if kind:
        q = q.filter(AmlAlert.kind == kind)
    rows = q.order_by(AmlAlert.risk_score.desc(), AmlAlert.id.desc()).limit(max(1, min(limit, 1000))).all()
    open_n = db.query(AmlAlert).filter(AmlAlert.status == "open").count()
    from app.services.aml.model import model_status

    return {"open": open_n, "items": [_payload(r, db) for r in rows], "model": model_status()}


@router.get("/alerts/{alert_id}")
def get_alert(
    alert_id: int,
    _: User = Depends(require_role("compliance", "auditor")),
    db: Session = Depends(get_db),
):
    row = db.get(AmlAlert, alert_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy cảnh báo AML.", "AML alert not found."))
    return _payload(row, db)


def _review(row: AmlAlert, officer: User, body: ReviewBody, status: str, decision: int, db: Session) -> AmlAlert:
    if row.status in ("dismissed", "frozen"):
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Cảnh báo này đã được xử lý ({row.status}).",
                f"This alert has already been resolved ({row.status}).",
            ),
        )
    if status != "frozen" and row.status != "open":
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Cảnh báo đang ở trạng thái «{row.status}», không thể cập nhật.",
                f"This alert is already in '{row.status}' status.",
            ),
        )
    row.status = status
    row.reviewer_id = officer.id
    row.reviewed_at = datetime.utcnow()
    row.note = (body.note or "").strip() or row.note
    try:
        _anchor(row, decision, officer, db)
    except Exception as exc:  # noqa: BLE001
        # Decision is still recorded off-chain; the officer can see the error in the payload.
        row.note = (
            (row.note or "")
            + tr(f" (lỗi ghi nhận lên hệ thống: {exc})", f" (network recording failed: {exc})")
        ).strip()
    db.commit()
    db.refresh(row)
    return row


@router.post("/alerts/{alert_id}/dismiss")
def dismiss_alert(
    alert_id: int,
    body: ReviewBody,
    officer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    row = db.get(AmlAlert, alert_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy cảnh báo AML.", "AML alert not found."))
    row = _review(row, officer, body, "dismissed", DECISION_DISMISSED, db)
    return _payload(row, db)


@router.post("/alerts/{alert_id}/escalate")
def escalate_alert(
    alert_id: int,
    body: ReviewBody,
    officer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    row = db.get(AmlAlert, alert_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy cảnh báo AML.", "AML alert not found."))
    row = _review(row, officer, body, "escalated", DECISION_ESCALATED, db)
    return _payload(row, db)


@router.post("/alerts/{alert_id}/freeze")
def freeze_from_alert(
    alert_id: int,
    body: FreezeBody,
    officer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    """Freeze the flagged wallet on the asset token, then anchor the decision. Never automatic."""
    row = db.get(AmlAlert, alert_id)
    if not row:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy cảnh báo AML.", "AML alert not found."))
    if row.status in ("dismissed", "frozen"):
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Cảnh báo này đã được xử lý ({row.status}).",
                f"This alert has already been resolved ({row.status}).",
            ),
        )
    if not row.token_address or not row.wallet:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Cảnh báo thiếu thông tin tài sản hoặc ví để tạm khóa tài khoản.",
                "Alert is missing token or wallet information required to freeze the account.",
            ),
        )
    token = asset_token(row.token_address)
    addr = Web3.to_checksum_address(row.wallet)
    freeze_tx = send_role_tx(
        role="compliance",
        user_id=officer.id,
        action="freeze",
        contract_name="AssetToken",
        fn=token.functions.setFrozen(addr, True),
        db=db,
        note=json.dumps({"alert_id": row.id, "from": "aml_queue"}, ensure_ascii=False),
    )
    target = user_by_address(db, addr)
    asset = db.get(RealEstate, row.real_estate_id) if row.real_estate_id else None
    if target:
        sym = asset.symbol if asset else "token"
        notify(
            db,
            target.id,
            "freeze",
            f"Tài khoản bị tạm khóa với {sym}",
            f"Bộ phận Tuân thủ đã tạm khóa tài khoản của bạn sau cảnh báo AML #{row.id}.",
            tx_hash=freeze_tx,
            title_en=f"Account frozen for {sym}",
            message_en=f"Compliance has temporarily frozen your account following AML alert #{row.id}.",
        )
    row = _review(row, officer, body, "frozen", DECISION_FROZEN, db)
    from app.api.auditor import record_enforcement

    note = (body.note or "").strip()
    reason = {
        "reason_code": "AML_SUSPICION",
        "reason_text": f"Cảnh báo AML #{row.id}" + (f": {note}" if note else ""),
        "basis_doc_sha256": "",
        "basis_doc_uri": "",
        "legacy": False,
    }
    record_enforcement(
        db,
        kind="freeze",
        asset_id=asset.id if asset else None,
        target_user_id=target.id if target else None,
        actor=officer,
        reason=reason,
        tx_hash=freeze_tx,
    )
    data = _payload(row, db)
    data["freeze_tx_hash"] = freeze_tx
    if body.revoke_kyc:
        from app.services.enforcement import revoke_kyc_on_enforcement

        data["kyc_revocation"] = revoke_kyc_on_enforcement(
            db, target=target, wallet=addr, actor=officer, asset_id=asset.id if asset else None, reason=reason
        )
    return data
