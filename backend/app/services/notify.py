"""In-app notifications (the bell in the UI). Best effort: a failure here never
undoes the on-chain action that triggered it."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.models.db import Notification, User

log = logging.getLogger("rwa.notify")


def notify(
    db: Session,
    user_id: int | None,
    category: str,
    title: str,
    message: str,
    tx_hash: str | None = None,
    link: str | None = None,
    title_en: str | None = None,
    message_en: str | None = None,
) -> None:
    if user_id is None:
        return
    try:
        db.add(
            Notification(
                user_id=user_id,
                category=category,
                title=title[:160],
                message=message,
                title_en=title_en[:160] if title_en is not None else None,
                message_en=message_en,
                tx_hash=tx_hash,
                link=link,
            )
        )
        db.commit()
    except Exception:  # noqa: BLE001
        log.exception("could not store notification for user %s", user_id)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass


def user_by_address(db: Session, address: str | None) -> User | None:
    if not address:
        return None
    target = address.lower()
    for user in db.query(User).all():
        if user.address.lower() == target:
            return user
    return None


def notify_address(
    db: Session,
    address: str | None,
    category: str,
    title: str,
    message: str,
    title_en: str | None = None,
    message_en: str | None = None,
    **kw,
) -> None:
    user = user_by_address(db, address)
    if user is not None:
        notify(db, user.id, category, title, message, title_en=title_en, message_en=message_en, **kw)


def notify_role(
    db: Session,
    role: str,
    category: str,
    title: str,
    message: str,
    title_en: str | None = None,
    message_en: str | None = None,
    **kw,
) -> None:
    for user in db.query(User).filter(User.role_label == role).all():
        notify(db, user.id, category, title, message, title_en=title_en, message_en=message_en, **kw)
