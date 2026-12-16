import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from jose import JWTError, jwt
from sqlalchemy.orm import Session as OrmSession

from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import Session as DbSession
from app.models.db import User, get_db

BASE_ROLES = ("admin", "issuer", "compliance", "investor")
APP_ROLES = ("appraiser", "property_manager", "auditor")
ALL_ROLES = (*BASE_ROLES, *APP_ROLES)

READ_ONLY_ROLES = frozenset({"auditor"})
READ_ONLY_HTTP_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_PERIOD_REPORT_SIGN_RE = re.compile(r"^/operations/period-reports/\d+/sign$")


def _is_read_only_write_allowed(request: Request) -> bool:
    """P2-06: auditor may POST /operations/period-reports/{id}/sign (EIP-712 countersign)."""
    if request.method.upper() != "POST":
        return False
    path = (request.url.path or "").rstrip("/")
    return bool(_PERIOD_REPORT_SIGN_RE.match(path))


def _enforce_read_only(user: User, request: Request) -> None:
    """Block any non-read-only HTTP method for read-only roles (except /auth/logout, which does not depend on get_current_user).

    P2-06 allows POST .../operations/period-reports/{id}/sign so the auditor can countersign.
    """
    if user.role_label not in READ_ONLY_ROLES:
        return
    if request.method.upper() in READ_ONLY_HTTP_METHODS:
        return
    if _is_read_only_write_allowed(request):
        return
    raise HTTPException(
        status_code=403,
        detail=tr(
            "Vai trò kiểm toán chỉ có quyền xem, không được phép thay đổi dữ liệu.",
            "Auditor accounts are read-only and cannot modify data.",
        ),
    )


def create_access_token(user: User, db: OrmSession) -> str:
    settings = get_settings()
    jti = uuid4().hex
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role_label,
        "address": user.address,
        "jti": jti,
        "exp": expire,
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    db.add(
        DbSession(
            user_id=user.id,
            token_jti=jti,
            expires_at=expire.replace(tzinfo=None),
        )
    )
    db.commit()
    return token


def request_token(request: Request) -> str | None:
    """The Bearer header wins over the cookie: the UI keeps its session in
    localStorage and sends it on every call, so a stale cookie from another
    login in the same browser must not decide who is acting."""
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer ") and auth[7:].strip():
        return auth[7:].strip()
    return request.cookies.get("lab_session")


def revoke_token(token: str, db: OrmSession) -> bool:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError:
        return False
    sess = db.query(DbSession).filter(DbSession.token_jti == payload.get("jti")).first()
    if not sess:
        return False
    sess.revoked = True
    db.commit()
    return True


def get_current_user(request: Request, db: OrmSession = Depends(get_db)) -> User:
    settings = get_settings()
    token = request_token(request)
    if not token:
        raise HTTPException(status_code=401, detail=tr("Bạn chưa đăng nhập.", "Please sign in to continue."))
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError as exc:
        raise HTTPException(
            status_code=401,
            detail=tr("Phiên đăng nhập không hợp lệ.", "Invalid sign-in session."),
        ) from exc

    jti = payload.get("jti")
    sess = db.query(DbSession).filter(DbSession.token_jti == jti, DbSession.revoked.is_(False)).first()
    if not sess:
        raise HTTPException(
            status_code=401,
            detail=tr("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.", "Your session has expired. Please sign in again."),
        )
    user = db.get(User, int(payload["sub"]))
    if not user:
        raise HTTPException(status_code=401, detail=tr("Không tìm thấy tài khoản.", "Account not found."))
    _enforce_read_only(user, request)
    return user


def require_role(*roles: str):
    def _dep(request: Request, user: User = Depends(get_current_user)) -> User:
        # Defense-in-depth when tests override get_current_user directly.
        _enforce_read_only(user, request)
        if user.role_label not in roles:
            raise HTTPException(
                status_code=403,
                detail=tr(
                    "Tài khoản của bạn không có quyền thực hiện thao tác này.",
                    "Your account does not have permission to perform this action.",
                ),
            )
        return user

    return _dep
