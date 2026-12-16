"""One-time codes that confirm a payment before the server signs it (2FA)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import PaymentOtp, User
from app.services.mailer import mask_email, send_email, smtp_configured

TX_TYPES = {"PRIMARY_BUY", "MARKET_BUY", "OFFERING_SUBSCRIBE"}


def otp_required(user: User) -> bool:
    mode = get_settings().payment_otp.strip().lower()
    if mode == "off":
        return False
    if mode == "always":
        return True
    return bool(getattr(user, "email", None))


def _hash(salt: str, code: str) -> str:
    return hashlib.sha256(f"{salt}:{code}".encode()).hexdigest()


def issue_otp(db: Session, user: User, tx_type: str, target_id: int, amount: int, summary: str) -> dict:
    if tx_type not in TX_TYPES:
        raise HTTPException(
            status_code=400,
            detail=tr("Loại thanh toán không hợp lệ.", "Invalid payment type."),
        )
    s = get_settings()
    now = datetime.utcnow()
    # A new code replaces any earlier pending one of this user.
    db.query(PaymentOtp).filter(PaymentOtp.user_id == user.id, PaymentOtp.status == "pending").update(
        {"status": "expired"}
    )
    code = f"{secrets.randbelow(10**6):06d}"
    salt = secrets.token_hex(8)
    row = PaymentOtp(
        public_id=str(uuid.uuid4()),
        user_id=user.id,
        tx_type=tx_type,
        target_id=target_id,
        amount=str(amount),
        code_hash=_hash(salt, code),
        salt=salt,
        attempts=0,
        status="pending",
        expires_at=now + timedelta(seconds=s.otp_ttl_seconds),
        created_at=now,
    )
    db.add(row)
    db.commit()

    email = getattr(user, "email", None)
    delivery = "lab"
    if email:
        delivery = send_email(
            db,
            user_id=user.id,
            to=email,
            kind="otp",
            subject=tr("Mã OTP xác nhận thanh toán Địa Số", "Địa Số payment confirmation OTP"),
            body=tr(
                f"Mã OTP của bạn: {code}\n\n{summary}\n\n"
                f"Mã hết hạn sau {s.otp_ttl_seconds // 60} phút và chỉ dùng được một lần. "
                "Không chia sẻ mã này cho bất kỳ ai.",
                f"Your OTP code: {code}\n\n{summary}\n\n"
                f"This code expires in {s.otp_ttl_seconds // 60} minutes and can only be used once. "
                "Never share this code with anyone.",
            ),
        )
    out = {
        "otp_id": row.public_id,
        "expires_at": row.expires_at.isoformat() + "Z",
        "ttl_seconds": s.otp_ttl_seconds,
        "max_attempts": s.otp_max_attempts,
        "delivery": delivery,
        "email_masked": mask_email(email) if email else None,
    }
    # Lab mode (no SMTP, or no email on the account): the UI shows the code so the demo still works.
    if delivery == "lab" and s.lab_show_otp and not (email and smtp_configured()):
        out["lab_code"] = code
    return out


def check_otp(
    db: Session,
    user: User,
    *,
    tx_type: str,
    target_id: int,
    amount: int,
    otp_id: str | None,
    otp_code: str | None,
) -> bool:
    """Raise unless a valid code is given when the account needs one. Returns True if a code was used."""
    if not otp_id and not otp_code:
        if otp_required(user):
            raise HTTPException(
                status_code=428,
                detail=tr(
                    "Giao dịch cần mã OTP: vui lòng lấy mã và nhập 6 chữ số để xác nhận.",
                    "OTP verification required: please request a 6-digit code to confirm payment.",
                ),
            )
        return False
    s = get_settings()
    row = db.query(PaymentOtp).filter(PaymentOtp.public_id == (otp_id or "")).one_or_none()
    if row is None or row.user_id != user.id:
        raise HTTPException(
            status_code=400,
            detail=tr("Mã OTP không tồn tại. Vui lòng yêu cầu mã mới.", "OTP code not found. Please request a new code."),
        )
    if row.status != "pending":
        raise HTTPException(
            status_code=400,
            detail=tr("Mã OTP đã được sử dụng hoặc đã bị hủy. Vui lòng yêu cầu mã mới.", "This OTP has already been used or cancelled. Please request a new code."),
        )
    if datetime.utcnow() > row.expires_at:
        row.status = "expired"
        db.commit()
        raise HTTPException(
            status_code=400,
            detail=tr("Mã OTP đã hết hạn. Vui lòng yêu cầu mã mới.", "This OTP has expired. Please request a new code."),
        )
    if row.tx_type != tx_type or row.target_id != target_id or row.amount != str(amount):
        raise HTTPException(
            status_code=400,
            detail=tr("Mã OTP không khớp với giao dịch này. Vui lòng yêu cầu mã mới.", "This OTP does not match the current transaction. Please request a new code."),
        )
    if not hmac.compare_digest(row.code_hash, _hash(row.salt, (otp_code or "").strip())):
        row.attempts += 1
        left = s.otp_max_attempts - row.attempts
        if left <= 0:
            row.status = "locked"
            db.commit()
            raise HTTPException(
                status_code=400,
                detail=tr("Bạn đã nhập sai OTP quá số lần cho phép. Mã đã bị khóa.", "Too many incorrect OTP attempts. This code is now locked."),
            )
        db.commit()
        raise HTTPException(
            status_code=400,
            detail=tr(f"Mã OTP không đúng. Bạn còn {left} lần thử.", f"Incorrect OTP code. {left} attempts remaining."),
        )
    row.status = "used"
    db.commit()
    return True


def send_receipt(db: Session, user: User, *, title: str, lines: list[str], tx_hash: str) -> None:
    email = getattr(user, "email", None)
    if not email:
        return
    body = "\n".join(
        [
            title,
            "",
            *lines,
            "",
            tr(f"Mã giao dịch: {tx_hash}", f"Transaction reference: {tx_hash}"),
            "",
            tr("Địa Số — Nền tảng Đầu tư Bất động sản Số hóa", "Địa Số — Digital Real Estate Investment Platform"),
        ]
    )
    send_email(
        db,
        user_id=user.id,
        to=email,
        kind="receipt",
        subject=tr(f"Biên lai: {title}", f"Receipt: {title}"),
        body=body,
        tx_hash=tx_hash,
    )
