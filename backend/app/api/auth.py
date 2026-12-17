import re

from eth_account import Account
from eth_account.messages import encode_defunct
from web3 import Web3

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import KycApplication, LinkedWallet, User, get_db
from app.services import workflow as wf
from app.services.auth import create_access_token, get_current_user, request_token, revoke_token
from app.services.chain import extra_lab_addresses
from app.services.crypto import encrypt_pii, hash_password, mask_tail, verify_password
from app.services.notify import notify, notify_role

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginBody(BaseModel):
    username: str
    password: str


class RegisterBody(BaseModel):
    username: str
    password: str
    display_name: str
    email: str
    full_name: str
    cccd: str  # 12-digit citizen id; stored AES-256-GCM encrypted, never on-chain
    note: str = ""
    # Own wallet (MetaMask): the address plus a personal_sign of wallet_link_message(username, address).
    # Without it the account gets a free lab wallet (#5..#9, lab mode only).
    wallet_address: str | None = None
    wallet_signature: str | None = None


class ProfileBody(BaseModel):
    email: str | None = None


USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,39}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CCCD_RE = re.compile(r"^\d{12}$")


def wallet_link_message(username: str, address: str) -> str:
    """Text the investor signs (personal_sign) to prove they control the wallet they register."""
    return f"TTCS RWA: liên kết ví {Web3.to_checksum_address(address)} với tài khoản {username}"


def _own_wallet(body: "RegisterBody", username: str) -> str:
    try:
        address = Web3.to_checksum_address(body.wallet_address or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=tr("Địa chỉ ví không hợp lệ.", "Invalid wallet address.")) from exc
    try:
        signer = Account.recover_message(
            encode_defunct(text=wallet_link_message(username, address)), signature=body.wallet_signature or ""
        )
    except Exception as exc:  # noqa: BLE001 - malformed signature
        raise HTTPException(
            status_code=400,
            detail=tr("Chữ ký liên kết ví không hợp lệ.", "Invalid wallet verification signature."),
        ) from exc
    if signer != address:
        raise HTTPException(
            status_code=400,
            detail=tr("Chữ ký liên kết ví không khớp với ví này.", "Signature does not match this wallet address."),
        )
    return address


def _public(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "role_label": user.role_label,
        "address": user.address,
        "email": user.email,
        "self_registered": bool(user.self_registered),
    }


def _check_password(user: User, password: str) -> bool:
    return verify_password(password, user.password_hash)


@router.get("/accounts")
def list_lab_accounts(db: Session = Depends(get_db)):
    """Quick-login list for the lab demo. Outside lab mode it would leak every username and
    wallet, so it does not exist there."""
    if not get_settings().lab_mode:
        raise HTTPException(status_code=404, detail="Not Found")
    users = db.query(User).order_by(User.id).all()
    return [
        {
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name,
            "role_label": u.role_label,
            "address": u.address,
            "self_registered": bool(u.self_registered),
        }
        for u in users
    ]


@router.get("/register/slots")
def registration_slots(db: Session = Depends(get_db)):
    used = {u.address.lower() for u in db.query(User).all()}
    used.update(
        lw.address_lower
        for lw in db.query(LinkedWallet)
        .filter(LinkedWallet.status.in_(("pending", "approving", "approved", "unlinking")))
        .all()
    )
    free = [a for a in extra_lab_addresses() if a.lower() not in used]
    return {"total": len(extra_lab_addresses()), "free": len(free)}


@router.post("/register")
def register(body: RegisterBody, response: Response, db: Session = Depends(get_db)):
    """Self-registration of an investor. The account gets the first free lab wallet (#5..#9),
    a pending KYC application is filed with the CCCD encrypted, and compliance is notified."""
    username = body.username.strip().lower()
    email = body.email.strip().lower()
    display = body.display_name.strip()
    full_name = body.full_name.strip()
    cccd = re.sub(r"\s", "", body.cccd)
    if not USERNAME_RE.match(username):
        raise HTTPException(
            status_code=400,
            detail=tr(
                "Tên đăng nhập cần từ 3–40 ký tự (chữ thường, số, dấu chấm, gạch dưới hoặc gạch ngang).",
                "Username must be 3–40 characters using lowercase letters, numbers, dots, underscores, or hyphens.",
            ),
        )
    if not EMAIL_RE.match(email) or len(email) > 255:
        raise HTTPException(status_code=400, detail=tr("Địa chỉ email không hợp lệ.", "Invalid email address."))
    if len(body.password) < 8 or len(body.password) > 128 or not body.password.strip():
        raise HTTPException(
            status_code=400,
            detail=tr("Mật khẩu phải từ 8 đến 128 ký tự.", "Password must be between 8 and 128 characters."),
        )
    if not 2 <= len(display) <= 100 or not 2 <= len(full_name) <= 200:
        raise HTTPException(
            status_code=400,
            detail=tr("Vui lòng nhập tên hiển thị và họ tên đầy đủ.", "Please enter a valid display name and full legal name."),
        )
    if not CCCD_RE.match(cccd):
        raise HTTPException(
            status_code=400,
            detail=tr("Số CCCD phải gồm đúng 12 chữ số.", "National ID number must be exactly 12 digits."),
        )
    if db.query(User).filter(func.lower(User.username) == username).first():
        raise HTTPException(
            status_code=409,
            detail=tr(f"Tên đăng nhập «{username}» đã được sử dụng.", f"Username '{username}' is already taken."),
        )
    if db.query(User).filter(func.lower(User.email) == email).first():
        raise HTTPException(
            status_code=409,
            detail=tr("Email này đã được đăng ký trước đó.", "This email address is already registered."),
        )
    used = {u.address.lower() for u in db.query(User).all()}
    used.update(
        lw.address_lower
        for lw in db.query(LinkedWallet)
        .filter(LinkedWallet.status.in_(("pending", "approving", "approved", "unlinking")))
        .all()
    )
    if body.wallet_address:
        own = _own_wallet(body, username)
        if own.lower() in used:
            raise HTTPException(
                status_code=409,
                detail=tr("Ví này đã được liên kết với một tài khoản khác.", "This wallet is already linked to another account."),
            )
        free = [own]
    else:
        free = [a for a in extra_lab_addresses() if a.lower() not in used]
    if not free:
        raise HTTPException(
            status_code=409,
            detail=tr(
                "Đã hết ví thử nghiệm có sẵn. Vui lòng kết nối ví cá nhân của bạn để đăng ký.",
                "All demo wallets are currently in use. Please connect your own wallet to register.",
            ),
        )
    user = User(
        username=username,
        display_name=display,
        role_label="investor",
        address=free[0],
        password_hash=hash_password(body.password),
        email=email,
        full_name=full_name,
        cccd_enc=encrypt_pii(cccd),
        cccd_last4=cccd[-4:],
        self_registered=True,
    )
    db.add(user)
    db.flush()
    db.add(
        KycApplication(
            user_id=user.id,
            full_name=full_name,
            id_number=mask_tail(cccd),
            id_number_enc=encrypt_pii(cccd),
            note=(body.note or "Tự đăng ký tài khoản").strip()[:500],
            status="pending",
        )
    )
    prof = wf.investor_profile(db, user.id)
    if prof.kyc_status in ("none", "rejected", "expired", "revoked"):
        wf.transition(db, prof, "pending", user, reason="Tự đăng ký tài khoản")
    db.commit()
    db.refresh(user)
    notify(
        db,
        user.id,
        "system",
        "Chào mừng bạn đến với Địa Số",
        f"Tài khoản của bạn dùng ví {user.address}. Hồ sơ KYC đang chờ bộ phận tuân thủ xét duyệt.",
        title_en="Welcome to Địa Số",
        message_en=f"Your account is linked to wallet {user.address}. Your KYC application is awaiting compliance review.",
    )
    notify_role(
        db,
        "compliance",
        "kyc",
        "Hồ sơ KYC mới chờ duyệt",
        f"{display} ({username}) vừa đăng ký tài khoản và nộp hồ sơ KYC.",
        title_en="New KYC application pending review",
        message_en=f"{display} ({username}) registered and submitted a KYC application.",
        link="/dashboard/review",
    )
    token = create_access_token(user, db)
    response.set_cookie(key="lab_session", value=token, httponly=True, samesite="lax", max_age=60 * 60 * 12)
    return {"access_token": token, "token_type": "bearer", "user": _public(user)}


@router.post("/login")
def login(body: LoginBody, response: Response, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username).first()
    if not user or not _check_password(user, body.password):
        raise HTTPException(
            status_code=401,
            detail=tr("Tên đăng nhập hoặc mật khẩu không đúng.", "Incorrect username or password."),
        )
    token = create_access_token(user, db)
    response.set_cookie(
        key="lab_session",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 12,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _public(user),
    }


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    """Revoke the session server-side (Bearer and cookie) and clear the cookie."""
    revoked = False
    for token in {request_token(request), request.cookies.get("lab_session")}:
        if token:
            revoked = revoke_token(token, db) or revoked
    response.delete_cookie("lab_session")
    return {"ok": True, "revoked": revoked}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {
        **_public(user),
        "full_name": user.full_name,
        "cccd_masked": f"••••••••{user.cccd_last4}" if user.cccd_last4 else None,
    }


@router.put("/me")
def update_profile(body: ProfileBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Set or clear the email used for payment OTP and receipts."""
    email = (body.email or "").strip().lower() or None
    if email is not None:
        if not EMAIL_RE.match(email) or len(email) > 255:
            raise HTTPException(status_code=400, detail=tr("Địa chỉ email không hợp lệ.", "Invalid email address."))
        other = db.query(User).filter(func.lower(User.email) == email, User.id != user.id).first()
        if other:
            raise HTTPException(
                status_code=409,
                detail=tr("Email này đã được sử dụng bởi tài khoản khác.", "This email address is already used by another account."),
            )
    user.email = email
    db.commit()
    return _public(user)
