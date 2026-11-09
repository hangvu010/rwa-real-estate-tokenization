from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.models.db import User, get_db
from app.services.auth import create_access_token, get_current_user

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginBody(BaseModel):
    username: str
    password: str = "lab"


@router.get("/accounts")
def list_lab_accounts(db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.id).all()
    return [
        {
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name,
            "role_label": u.role_label,
            "address": u.address,
        }
        for u in users
    ]


@router.post("/login")
def login(body: LoginBody, response: Response, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username).first()
    if not user or user.password != body.password:
        raise HTTPException(status_code=401, detail="Invalid credentials")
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
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "role_label": user.role_label,
            "address": user.address,
        },
    }


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie("lab_session")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "role_label": user.role_label,
        "address": user.address,
    }
