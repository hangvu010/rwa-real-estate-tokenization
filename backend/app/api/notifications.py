from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.i18n import get_lang, tr
from app.models.db import Notification, User, get_db
from app.services.auth import get_current_user

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _item(r: Notification) -> dict:
    is_en = get_lang() == "en"
    return {
        "id": r.id,
        "category": r.category,
        "title": (r.title_en or r.title) if is_en else r.title,
        "message": (r.message_en or r.message) if is_en else r.message,
        "tx_hash": r.tx_hash,
        "link": r.link,
        "is_read": r.is_read,
        "created_at": r.created_at.isoformat() + "Z" if r.created_at else None,
    }


@router.get("")
def list_my_notifications(
    limit: int = 30,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(Notification)
        .filter(Notification.user_id == user.id)
        .order_by(Notification.id.desc())
        .limit(max(1, min(limit, 100)))
        .all()
    )
    unread = (
        db.query(Notification)
        .filter(Notification.user_id == user.id, Notification.is_read.is_(False))
        .count()
    )
    return {"unread_count": unread, "items": [_item(r) for r in rows]}


@router.post("/read-all")
def mark_all_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    n = (
        db.query(Notification)
        .filter(Notification.user_id == user.id, Notification.is_read.is_(False))
        .update({"is_read": True})
    )
    db.commit()
    return {"ok": True, "updated": n}


@router.post("/{notif_id}/read")
def mark_read(notif_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(Notification, notif_id)
    # Someone else's notification answers 404 too, so ids cannot be probed.
    if row is None or row.user_id != user.id:
        raise HTTPException(
            status_code=404,
            detail=tr("Không tìm thấy thông báo.", "Notification not found."),
        )
    row.is_read = True
    db.commit()
    return {"ok": True, "id": row.id}
