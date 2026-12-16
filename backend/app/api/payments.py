from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from web3 import Web3

from app.api.units import fmt_tokens, fmt_usdc, parse_positive_int
from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import EmailLog, MarketListing, RealEstate, User, get_db
from app.services.auth import get_current_user, require_role
from app.services.chain import contract
from app.services.mailer import mask_email, smtp_configured
from app.services.otp import issue_otp, otp_required

router = APIRouter(prefix="/payments", tags=["payments"])


class OtpRequest(BaseModel):
    tx_type: str  # PRIMARY_BUY | MARKET_BUY | OFFERING_SUBSCRIBE
    target_id: int  # asset id for PRIMARY_BUY, listing chain id for MARKET_BUY, offering id for OFFERING_SUBSCRIBE
    amount: str  # raw token units


@router.get("/config")
def payment_config(user: User = Depends(get_current_user)):
    return {
        "otp_mode": get_settings().payment_otp,
        "otp_required": otp_required(user),
        "smtp": smtp_configured(),
        "email_masked": mask_email(user.email) if getattr(user, "email", None) else None,
    }


@router.post("/otp")
def request_otp(
    body: OtpRequest,
    user: User = Depends(require_role("investor", "issuer")),
    db: Session = Depends(get_db),
):
    amount = parse_positive_int(body.amount, "amount")
    if body.tx_type == "PRIMARY_BUY":
        asset = db.get(RealEstate, body.target_id)
        if not asset or not asset.token_address:
            raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản hoặc token.", "Property or token not found."))
        sale = contract("PrimarySale")
        _seller, price, _r, _inv, is_open = sale.functions.sales(Web3.to_checksum_address(asset.token_address)).call()
        if not is_open:
            raise HTTPException(status_code=400, detail=tr("Đợt bán này đã đóng.", "This sale has closed."))
        cost = int(sale.functions.quote(amount, int(price)).call())
        summary = tr(
            f"Mua sơ cấp {fmt_tokens(amount, asset.symbol)} của «{asset.title}», tổng {fmt_usdc(cost)}.",
            f"Primary purchase of {fmt_tokens(amount, asset.symbol)} in '{asset.title}', total {fmt_usdc(cost)}.",
        )
    elif body.tx_type == "MARKET_BUY":
        row = db.query(MarketListing).filter(MarketListing.chain_id == body.target_id).one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail=tr("Không tìm thấy lệnh bán niêm yết.", "Listing not found."))
        market = contract("Marketplace")
        cost = int(market.functions.quote(amount, int(row.price_per_token)).call())
        asset = db.get(RealEstate, row.real_estate_id)
        symbol = asset.symbol if asset else ""
        summary = tr(
            f"Mua thứ cấp {fmt_tokens(amount, symbol)} (lệnh #{body.target_id}), tổng {fmt_usdc(cost)}.",
            f"Secondary purchase of {fmt_tokens(amount, symbol)} (listing #{body.target_id}), total {fmt_usdc(cost)}.",
        )
    elif body.tx_type == "OFFERING_SUBSCRIBE":
        from app.models.db import Offering

        o = db.get(Offering, body.target_id)
        if o is None or o.chain_offering_id is None:
            raise HTTPException(status_code=404, detail=tr("Không tìm thấy đợt chào bán.", "Offering not found."))
        cost = amount * int(o.price_raw)  # amount = whole tokens
        summary = tr(
            f"Đăng ký mua {amount} token đợt chào bán «{o.dossier.title}», số tiền ký quỹ {fmt_usdc(cost)}.",
            f"Subscribe to {amount} tokens in offering '{o.dossier.title}', escrow deposit {fmt_usdc(cost)}.",
        )
    else:
        raise HTTPException(status_code=400, detail=tr("Loại thanh toán không hợp lệ.", "Invalid payment type."))
    return issue_otp(db, user, body.tx_type, body.target_id, amount, summary) | {"summary": summary, "cost": str(cost)}


@router.get("/receipts")
def my_receipts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(EmailLog)
        .filter(EmailLog.user_id == user.id, EmailLog.kind == "receipt")
        .order_by(EmailLog.id.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": r.id,
            "subject": r.subject,
            "tx_hash": r.tx_hash,
            "delivery": r.delivery,
            "status": r.status,
            "recipient": mask_email(r.recipient),
            "created_at": r.created_at.isoformat() + "Z" if r.created_at else None,
        }
        for r in rows
    ]
