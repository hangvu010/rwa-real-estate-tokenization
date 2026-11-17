from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from jose import JWTError, jwt
from sqlalchemy.orm import Session as OrmSession

from app.core.config import get_settings
from app.models.db import Session as DbSession
from app.models.db import User, get_db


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
        raise HTTPException(status_code=401, detail="Chưa đăng nhập")
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError as exc:
        raise HTTPException(status_code=401, detail="Phiên đăng nhập không hợp lệ") from exc

    jti = payload.get("jti")
    sess = db.query(DbSession).filter(DbSession.token_jti == jti, DbSession.revoked.is_(False)).first()
    if not sess:
        raise HTTPException(status_code=401, detail="Phiên đăng nhập đã hết hiệu lực, hãy đăng nhập lại")
    user = db.get(User, int(payload["sub"]))
    if not user:
        raise HTTPException(status_code=401, detail="Không tìm thấy tài khoản")
    return user


def require_role(*roles: str):
    def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role_label not in roles:
            raise HTTPException(status_code=403, detail="Vai trò của bạn không được phép thao tác này")
        return user

    return _dep
