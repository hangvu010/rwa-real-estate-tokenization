"""Email for payment OTP and receipts. SMTP is optional: with no SMTP_HOST the lab
mode writes the message to the backend log and the email_logs table instead."""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.db import EmailLog

log = logging.getLogger("rwa.mail")


def smtp_configured() -> bool:
    s = get_settings()
    return bool(s.smtp_host and (s.smtp_from or s.smtp_user))


def mask_email(email: str) -> str:
    name, _, domain = email.partition("@")
    if not domain:
        return email
    head = name[:2] if len(name) > 2 else name[:1]
    return f"{head}{'•' * max(len(name) - len(head), 1)}@{domain}"


def send_email(
    db: Session,
    *,
    user_id: int | None,
    to: str,
    kind: str,
    subject: str,
    body: str,
    tx_hash: str | None = None,
) -> str:
    """Returns the delivery used: 'smtp' or 'lab'. Never raises; failures are logged."""
    s = get_settings()
    delivery = "smtp" if smtp_configured() else "lab"
    status, error = "sent", None
    if delivery == "smtp":
        msg = EmailMessage()
        msg["From"] = s.smtp_from or s.smtp_user
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        try:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
                if s.smtp_starttls:
                    smtp.starttls()
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password)
                smtp.send_message(msg)
        except Exception as exc:  # noqa: BLE001
            status, error = "failed", str(exc)[:500]
            log.warning("SMTP send to %s failed: %s", mask_email(to), exc)
    else:
        log.info("[lab mail] to=%s subject=%s\n%s", to, subject, body)
    try:
        db.add(
            EmailLog(
                user_id=user_id,
                recipient=to,
                kind=kind,
                subject=subject[:255],
                tx_hash=tx_hash,
                delivery=delivery,
                status=status,
                error=error,
            )
        )
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
    return delivery
