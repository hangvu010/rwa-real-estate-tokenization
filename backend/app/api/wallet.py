"""POST /wallet/actions/{id}/confirm: finish a request whose transaction the investor sent from
their own wallet (see app.services.wallet)."""

import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

# The finalizers register themselves when their routers are imported (app.main imports them all).
from app.core.i18n import tr
from app.models.db import User, WalletAction, get_db
from app.services import wallet
from app.services.auth import get_current_user
from app.services.chain import record_tx

router = APIRouter(prefix="/wallet", tags=["wallet"])

ACTION_TTL = timedelta(hours=1)


class ConfirmBody(BaseModel):
    tx_hash: str


@router.get("/actions/{public_id}")
def action_status(public_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.query(WalletAction).filter(WalletAction.public_id == public_id).one_or_none()
    if row is None or row.user_id != user.id:
        raise HTTPException(
            status_code=404,
            detail=tr("Không tìm thấy giao dịch chờ ký.", "Pending wallet transaction not found."),
        )
    return {"id": row.public_id, "action": row.action, "status": row.status, "tx_hash": row.tx_hash,
            "tx": {"from": row.from_address, "to": row.to_address, "data": row.data}}


@router.post("/actions/{public_id}/confirm")
def confirm_action(
    public_id: str, body: ConfirmBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    row = db.query(WalletAction).filter(WalletAction.public_id == public_id).one_or_none()
    if row is None or row.user_id != user.id:
        raise HTTPException(
            status_code=404,
            detail=tr("Không tìm thấy giao dịch chờ ký.", "Pending wallet transaction not found."),
        )
    if row.status != "pending":
        raise HTTPException(
            status_code=409,
            detail=tr("Giao dịch này đã được xác nhận trước đó.", "This transaction has already been confirmed."),
        )
    if row.created_at and datetime.utcnow() - row.created_at > ACTION_TTL:
        raise HTTPException(
            status_code=410,
            detail=tr("Yêu cầu ký đã hết hạn. Vui lòng thực hiện lại thao tác.", "This signing request has expired. Please try again."),
        )
    fin = wallet.FINALIZERS.get(row.kind)
    if fin is None:
        raise HTTPException(
            status_code=500,
            detail=tr("Không thể hoàn tất giao dịch này. Vui lòng thử lại sau.", "Could not finalize this transaction. Please try again later."),
        )
    found = wallet.verify_submitted(
        db, sender=row.from_address, to=row.to_address, data=row.data, candidates=(body.tx_hash.strip(),)
    )
    if not found:
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Giao dịch không khớp với yêu cầu đã chuẩn bị hoặc đã được sử dụng trước đó.",
                "The submitted transaction does not match the prepared request or has already been used.",
            ),
        )
    tx_hash, receipt = found
    record_tx(db, receipt=receipt, tx_hash=tx_hash, role_label=user.role_label, user_id=user.id, action=row.action,
              contract_name=row.contract, note="wallet")
    row.status = "done"
    row.tx_hash = tx_hash
    db.commit()
    return fin(db, user, tx_hash, json.loads(row.context_json or "{}"))
