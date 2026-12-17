"""Forced transfer (ERC-3643 agent recovery), compliance only.

Use cases in the lab: an investor lost the wallet key, a court order, or an
inheritance. AssetToken.forcedTransfer bypasses the whitelist, freeze, pause and
the rules on purpose, so the policy checks live here: a reason is mandatory, the
receiving wallet must be KYC'd and not frozen, and every call is written to the
audit log (audit_signs) with its reason.
"""

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.kyc import _asset_or_404, _on_chain_verified
from app.api.units import fmt_tokens, parse_positive_int
from app.core.i18n import tr
from app.models.db import AuditSign, User, get_db
from app.services.auth import require_role
from app.services import onchainid
from app.services.chain import asset_token, contract, send_role_tx
from app.services.notify import notify

router = APIRouter(prefix="/compliance", tags=["compliance"])

ACTION = "forced_transfer"
REASON_MIN = 5
REASON_MAX = 300


class ForcedTransferBody(BaseModel):
    asset_id: int
    from_user_id: int
    to_user_id: int
    amount: str  # raw token units (18 decimals), integer string
    reason: str = ""  # legacy free-text; maps to OTHER when reason_code omitted
    reason_code: str | None = None
    reason_text: str = ""
    basis_doc_sha256: str = ""
    basis_doc_uri: str = ""


@router.post("/forced-transfer")
def forced_transfer(
    body: ForcedTransferBody,
    officer: User = Depends(require_role("compliance")),
    db: Session = Depends(get_db),
):
    from app.api.auditor import parse_enforcement_reason, record_enforcement

    parsed = parse_enforcement_reason(
        reason_code=body.reason_code,
        reason_text=body.reason_text or None,
        reason=body.reason or None,
        basis_doc_sha256=body.basis_doc_sha256,
        basis_doc_uri=body.basis_doc_uri,
        legacy_ok=True,
    )
    reason = parsed["reason_text"]
    if len(reason) < REASON_MIN:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Vui lòng nhập lý do chuyển giao thu hồi (ít nhất {REASON_MIN} ký tự).",
                f"Please enter a recovery transfer reason (at least {REASON_MIN} characters).",
            ),
        )
    if len(reason) > REASON_MAX:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Lý do quá dài (tối đa {REASON_MAX} ký tự).",
                f"Reason is too long (maximum {REASON_MAX} characters).",
            ),
        )
    amount = parse_positive_int(body.amount, "amount")
    if body.from_user_id == body.to_user_id:
        raise HTTPException(
            status_code=400,
            detail=tr("Ví nguồn và ví nhận phải khác nhau.", "Source and destination wallets must be different."),
        )

    row = _asset_or_404(body.asset_id, db)
    src = db.get(User, body.from_user_id)
    dst = db.get(User, body.to_user_id)
    if not src or not dst:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài khoản.", "Account not found."))
    if dst.role_label not in ("investor", "issuer"):
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Chỉ có thể chuyển đến ví của nhà đầu tư hoặc đơn vị phát hành.",
                "Tokens can only be transferred to an investor or issuer wallet.",
            ),
        )

    token = asset_token(row.token_address)
    src_addr = Web3.to_checksum_address(src.address)
    dst_addr = Web3.to_checksum_address(dst.address)
    balance = int(token.functions.balanceOf(src_addr).call())
    if amount > balance:
        raise HTTPException(
            status_code=400,
            detail=tr(
                f"Ví nguồn chỉ có {fmt_tokens(balance, row.symbol or '')}, không đủ để chuyển {fmt_tokens(amount, row.symbol or '')}.",
                f"Source wallet only holds {fmt_tokens(balance, row.symbol or '')}, which is not enough to transfer {fmt_tokens(amount, row.symbol or '')}.",
            ),
        )
    # forcedTransfer skips every on-chain check, so the receiver is checked here.
    if not _on_chain_verified(dst_addr):
        raise HTTPException(
            status_code=400,
            detail=tr("Ví nhận chưa được xác minh KYC nên không thể nhận token.", "The recipient wallet is not KYC verified and cannot receive tokens."),
        )
    # Revoked KYC claims leave the wallet unverified on ONCHAINID even if the legacy list lags.
    if onchainid.available():
        try:
            claims_ok = bool(contract("ClaimIdentityRegistry").functions.isVerified(dst_addr).call())
        except Exception:  # noqa: BLE001 - cannot confirm the receiver's KYC: refuse
            claims_ok = False
        if not claims_ok:
            raise HTTPException(
                status_code=400,
                detail=tr(
                    "Ví nhận chưa có hồ sơ định danh số KYC hợp lệ (đã bị thu hồi hoặc chưa cấp) nên không thể nhận token.",
                    "The recipient wallet does not have an active verified Digital Identity and cannot receive tokens.",
                ),
            )
    if bool(token.functions.isFrozen(dst_addr).call()):
        raise HTTPException(
            status_code=400,
            detail=tr("Tài khoản ví nhận đang bị tạm khóa đối với tài sản này.", "The recipient account is frozen for this property."),
        )

    note = json.dumps(
        {
            "asset_id": row.id,
            "symbol": row.symbol,
            "from_user_id": src.id,
            "from": src_addr,
            "to_user_id": dst.id,
            "to": dst_addr,
            "amount": str(amount),
            "reason": reason,
            "reason_code": parsed["reason_code"],
            "basis_doc_sha256": parsed["basis_doc_sha256"],
        },
        ensure_ascii=False,
    )
    tx_hash = send_role_tx(
        role="compliance",
        user_id=officer.id,
        action=ACTION,
        contract_name="AssetToken",
        fn=token.functions.forcedTransfer(src_addr, dst_addr, amount),
        db=db,
        note=note,
    )
    record_enforcement(
        db,
        kind=ACTION,
        asset_id=row.id,
        target_user_id=src.id,
        actor=officer,
        reason=parsed,
        tx_hash=tx_hash,
    )
    moved = fmt_tokens(amount, row.symbol or "")
    notify(
        db,
        src.id,
        "freeze",
        f"Chuyển giao thu hồi {row.symbol}",
        f"Bộ phận tuân thủ đã chuyển {moved} khỏi ví của bạn. Lý do: {reason}",
        title_en=f"Recovery transfer: {row.symbol}",
        message_en=f"Compliance transferred {moved} out of your wallet. Reason: {reason}",
        tx_hash=tx_hash,
    )
    notify(
        db,
        dst.id,
        "freeze",
        f"Nhận chuyển giao thu hồi {row.symbol}",
        f"Ví của bạn nhận {moved} theo quyết định của bộ phận tuân thủ. Lý do: {reason}",
        title_en=f"Recovery transfer received: {row.symbol}",
        message_en=f"Your wallet received {moved} via a compliance recovery transfer. Reason: {reason}",
        tx_hash=tx_hash,
    )
    return {
        "asset_id": row.id,
        "from": src_addr,
        "to": dst_addr,
        "amount": str(amount),
        "reason": reason,
        "reason_code": parsed["reason_code"],
        "basis_doc_sha256": parsed["basis_doc_sha256"],
        "tx_hash": tx_hash,
        "from_balance": str(token.functions.balanceOf(src_addr).call()),
        "to_balance": str(token.functions.balanceOf(dst_addr).call()),
    }


@router.get("/forced-transfers")
def list_forced_transfers(
    asset_id: int | None = None,
    _: User = Depends(require_role("compliance", "auditor")),
    db: Session = Depends(get_db),
):
    """Audit trail of forced transfers, newest first (from audit_signs)."""
    rows = (
        db.query(AuditSign)
        .filter(AuditSign.action == ACTION)
        .order_by(AuditSign.id.desc())
        .limit(100)
        .all()
    )
    out = []
    for r in rows:
        try:
            info = json.loads(r.payload.split(" | ", 1)[1])
        except (IndexError, ValueError):
            info = {}
        if asset_id is not None and info.get("asset_id") != asset_id:
            continue
        officer = db.get(User, r.user_id) if r.user_id else None
        out.append(
            {
                "id": r.id,
                "tx_hash": r.tx_hash,
                "created_at": r.created_at.isoformat() + "Z",
                "officer": officer.display_name if officer else None,
                **info,
            }
        )
    return out
