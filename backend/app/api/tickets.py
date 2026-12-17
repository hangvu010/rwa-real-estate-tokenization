"""P3-04: Complaint tickets — investor create/thread, compliance queue/SLA, auditor read-only."""

from __future__ import annotations

import os
import re
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import tr
from app.models.db import RealEstate, Ticket, TicketMessage, User, get_db
from app.services import notify as notify_svc
from app.services import workflow as wf
from app.services.auth import require_role

router = APIRouter(prefix="/tickets", tags=["tickets"])

CATEGORIES = frozenset({"transaction", "dividend", "kyc", "disclosure", "governance", "other"})
PRIORITIES = frozenset({"low", "normal", "high"})
STAFF_ROLES = frozenset({"compliance", "admin", "auditor"})
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _now() -> datetime:
    return datetime.utcnow()


def sla_hours() -> int:
    """Live env override first (tests / ops), then Settings (.env via get_settings)."""
    raw = os.environ.get("TICKET_SLA_HOURS")
    if raw is not None and str(raw).strip() != "":
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return max(1, int(get_settings().ticket_sla_hours))


def _iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.replace(microsecond=0).isoformat()


def _is_overdue(ticket: Ticket, now: datetime | None = None) -> bool:
    now = now or _now()
    return ticket.first_response_at is None and now > ticket.sla_due_at


def _normalize_sha256(raw: str) -> str:
    s = (raw or "").strip().lower()
    if s.startswith("0x"):
        s = s[2:]
    return s


def _parse_attachment(sha_raw: str, uri_raw: str) -> tuple[str, str]:
    sha = _normalize_sha256(sha_raw)
    uri = (uri_raw or "").strip()
    if len(uri) > 512:
        raise HTTPException(
            status_code=400,
            detail=tr("Đường dẫn tệp đính kèm quá dài.", "Attachment link is too long."),
        )
    if sha and not _HEX64.match(sha):
        raise HTTPException(
            status_code=400,
            detail=tr("Mã kiểm tra tệp đính kèm phải gồm đúng 64 ký tự hex.", "Attachment SHA-256 checksum must be 64 hex characters."),
        )
    return sha, uri


def _msg_dict(m: TicketMessage) -> dict:
    return {
        "id": m.id,
        "ticket_id": m.ticket_id,
        "author_id": m.author_id,
        "body": m.body,
        "attachment_sha256": m.attachment_sha256 or "",
        "attachment_uri": m.attachment_uri or "",
        "internal": bool(m.internal),
        "created_at": _iso(m.created_at),
    }


def _ticket_dict(
    ticket: Ticket,
    *,
    include_messages: bool = False,
    viewer: User | None = None,
    now: datetime | None = None,
) -> dict:
    now = now or _now()
    out: dict = {
        "id": ticket.id,
        "public_code": ticket.public_code,
        "user_id": ticket.user_id,
        "asset_id": ticket.asset_id,
        "category": ticket.category,
        "subject": ticket.subject,
        "body": ticket.body,
        "state": ticket.state,
        "priority": ticket.priority,
        "sla_due_at": _iso(ticket.sla_due_at),
        "first_response_at": _iso(ticket.first_response_at),
        "assignee_id": ticket.assignee_id,
        "overdue": _is_overdue(ticket, now),
        "created_at": _iso(ticket.created_at),
        "updated_at": _iso(ticket.updated_at),
    }
    if include_messages:
        msgs = sorted(ticket.messages or [], key=lambda m: (m.created_at or datetime.min, m.id))
        # Deny-by-default: only staff roles see internal notes.
        if viewer is None or viewer.role_label not in STAFF_ROLES:
            msgs = [m for m in msgs if not m.internal]
        out["messages"] = [_msg_dict(m) for m in msgs]
    return out


def _assign_public_code(ticket: Ticket, now: datetime) -> None:
    """Stable unique code from primary key after flush (avoids concurrent KN-YYYY-NNNN races)."""
    ticket.public_code = f"KN-{now.year}-{ticket.id:04d}"


def _get_ticket(db: Session, ticket_id: int) -> Ticket:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy phiếu khiếu nại.", "Support ticket not found."))
    return ticket


def _assert_can_view(ticket: Ticket, user: User) -> None:
    if user.role_label in STAFF_ROLES:
        return
    if ticket.user_id != user.id:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy phiếu khiếu nại.", "Support ticket not found."))


def _mark_first_response(ticket: Ticket, now: datetime) -> None:
    if ticket.first_response_at is None:
        ticket.first_response_at = now.replace(microsecond=0)


def _touch(ticket: Ticket, now: datetime) -> None:
    ticket.updated_at = now.replace(microsecond=0)


class CreateTicketBody(BaseModel):
    category: str = Field(..., min_length=1)
    subject: str = Field(..., min_length=1, max_length=256)
    body: str = Field(..., min_length=1)
    asset_id: int | None = None
    priority: str = "normal"
    attachment_sha256: str = Field(default="", max_length=66)
    attachment_uri: str = Field(default="", max_length=512)


class MessageBody(BaseModel):
    body: str = Field(..., min_length=1)
    internal: bool = False
    attachment_sha256: str = Field(default="", max_length=66)
    attachment_uri: str = Field(default="", max_length=512)


class TransitionBody(BaseModel):
    to: str = Field(..., min_length=1)
    reason: str = ""


class AssignBody(BaseModel):
    assignee_id: int


@router.post("")
def create_ticket(
    body: CreateTicketBody,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    category = body.category.strip().lower()
    if category not in CATEGORIES:
        raise HTTPException(status_code=400, detail=tr("Loại khiếu nại không hợp lệ.", "Invalid ticket category."))
    priority = (body.priority or "normal").strip().lower()
    if priority not in PRIORITIES:
        raise HTTPException(status_code=400, detail=tr("Mức ưu tiên không hợp lệ.", "Invalid priority level."))
    if body.asset_id is not None:
        asset = db.get(RealEstate, body.asset_id)
        if asset is None:
            raise HTTPException(status_code=404, detail=tr("Không tìm thấy tài sản.", "Asset not found."))

    sha, uri = _parse_attachment(body.attachment_sha256, body.attachment_uri)
    now = _now().replace(microsecond=0)
    ticket = Ticket(
        public_code=f"TMP-{secrets.token_hex(8)}",
        user_id=user.id,
        asset_id=body.asset_id,
        category=category,
        subject=body.subject.strip(),
        body=body.body.strip(),
        state="new",
        priority=priority,
        sla_due_at=now + timedelta(hours=sla_hours()),
        first_response_at=None,
        assignee_id=None,
        created_at=now,
        updated_at=now,
    )
    db.add(ticket)
    db.flush()
    _assign_public_code(ticket, now)

    # First thread message only when there is evidence (avoids duplicating Ticket.body in the UI).
    if sha or uri:
        db.add(
            TicketMessage(
                ticket_id=ticket.id,
                author_id=user.id,
                body=body.body.strip(),
                attachment_sha256=sha,
                attachment_uri=uri,
                internal=False,
                created_at=now,
            )
        )
    db.commit()
    db.refresh(ticket)

    notify_svc.notify_role(
        db,
        "compliance",
        "ticket",
        f"Khiếu nại mới {ticket.public_code}",
        ticket.subject,
        link=f"/dashboard/tickets/{ticket.id}",
        title_en=f"New support ticket {ticket.public_code}",
        message_en=ticket.subject,
    )
    return _ticket_dict(ticket, include_messages=True, viewer=user, now=now)


@router.get("/mine")
def list_mine(
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    now = _now()
    rows = (
        db.query(Ticket)
        .filter(Ticket.user_id == user.id)
        .order_by(Ticket.id.desc())
        .all()
    )
    return [_ticket_dict(t, now=now) for t in rows]


@router.get("/queue")
def list_queue(
    state: str | None = Query(default=None),
    overdue: bool | None = Query(default=None),
    user: User = Depends(require_role("compliance", "admin", "auditor")),
    db: Session = Depends(get_db),
):
    now = _now()
    q = db.query(Ticket).order_by(Ticket.sla_due_at.asc(), Ticket.id.asc())
    if state:
        q = q.filter(Ticket.state == state.strip())
    if overdue is True:
        q = q.filter(Ticket.first_response_at.is_(None), Ticket.sla_due_at < now)
    elif overdue is False:
        q = q.filter((Ticket.first_response_at.isnot(None)) | (Ticket.sla_due_at >= now))
    rows = q.all()
    return [_ticket_dict(t, now=now) for t in rows]


@router.get("/{ticket_id}")
def get_ticket(
    ticket_id: int,
    user: User = Depends(require_role("investor", "compliance", "admin", "auditor")),
    db: Session = Depends(get_db),
):
    ticket = _get_ticket(db, ticket_id)
    _assert_can_view(ticket, user)
    _ = ticket.messages
    return _ticket_dict(ticket, include_messages=True, viewer=user)


@router.post("/{ticket_id}/messages")
def post_message(
    ticket_id: int,
    body: MessageBody,
    user: User = Depends(require_role("investor", "compliance", "admin")),
    db: Session = Depends(get_db),
):
    ticket = _get_ticket(db, ticket_id)
    _assert_can_view(ticket, user)

    internal = bool(body.internal)
    if internal and user.role_label not in ("compliance", "admin"):
        raise HTTPException(
            status_code=403,
            detail=tr("Chỉ bộ phận Tuân thủ mới được thêm ghi chú nội bộ.", "Only Compliance can post internal notes."),
        )
    if user.role_label == "investor" and ticket.user_id != user.id:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy phiếu khiếu nại.", "Support ticket not found."))

    sha, uri = _parse_attachment(body.attachment_sha256, body.attachment_uri)
    now = _now().replace(microsecond=0)
    msg = TicketMessage(
        ticket_id=ticket.id,
        author_id=user.id,
        body=body.body.strip(),
        attachment_sha256=sha,
        attachment_uri=uri,
        internal=internal,
        created_at=now,
    )
    db.add(msg)

    if user.role_label in ("compliance", "admin") and not internal:
        _mark_first_response(ticket, now)

    # Investor reply while waiting_other → in_progress (via TICKET machine).
    if user.role_label == "investor" and ticket.state == "waiting_other":
        try:
            wf.transition(db, ticket, "in_progress", user, now=now, reason="investor_reply")
        except wf.TransitionError as exc:
            raise HTTPException(status_code=400, detail=exc.as_detail()) from exc
    else:
        _touch(ticket, now)
        db.commit()

    db.refresh(ticket)
    _ = ticket.messages

    if not internal:
        if user.role_label == "investor":
            notify_svc.notify_role(
                db,
                "compliance",
                "ticket",
                f"Phản hồi {ticket.public_code}",
                body.body.strip()[:200],
                link=f"/dashboard/tickets/{ticket.id}",
                title_en=f"Reply on {ticket.public_code}",
                message_en=body.body.strip()[:200],
            )
        else:
            notify_svc.notify(
                db,
                ticket.user_id,
                "ticket",
                f"Cập nhật {ticket.public_code}",
                body.body.strip()[:200],
                link=f"/dashboard/tickets/{ticket.id}",
                title_en=f"Update on {ticket.public_code}",
                message_en=body.body.strip()[:200],
            )

    return _ticket_dict(ticket, include_messages=True, viewer=user, now=now)


@router.post("/{ticket_id}/transition")
def post_transition(
    ticket_id: int,
    body: TransitionBody,
    user: User = Depends(require_role("compliance", "admin")),
    db: Session = Depends(get_db),
):
    ticket = _get_ticket(db, ticket_id)
    now = _now().replace(microsecond=0)
    try:
        wf.transition(db, ticket, body.to.strip(), user, now=now, reason=body.reason or "")
    except wf.TransitionError as exc:
        raise HTTPException(status_code=400, detail=exc.as_detail()) from exc

    db.refresh(ticket)
    if ticket.state != "new":
        _mark_first_response(ticket, now)
        _touch(ticket, now)
        db.commit()
        db.refresh(ticket)

    notify_svc.notify(
        db,
        ticket.user_id,
        "ticket",
        f"{ticket.public_code}: {ticket.state}",
        (body.reason or f"Trạng thái mới: {ticket.state}")[:200],
        link=f"/dashboard/tickets/{ticket.id}",
        title_en=f"{ticket.public_code}: {ticket.state}",
        message_en=(body.reason or f"New status: {ticket.state}")[:200],
    )
    return _ticket_dict(ticket, include_messages=True, viewer=user, now=now)


@router.post("/{ticket_id}/assign")
def post_assign(
    ticket_id: int,
    body: AssignBody,
    user: User = Depends(require_role("compliance", "admin")),
    db: Session = Depends(get_db),
):
    ticket = _get_ticket(db, ticket_id)
    assignee = db.get(User, body.assignee_id)
    if assignee is None or assignee.role_label not in ("compliance", "admin"):
        raise HTTPException(
            status_code=400,
            detail=tr("Người phụ trách phải thuộc bộ phận Tuân thủ hoặc Quản trị.", "Assignee must be a Compliance or Admin user."),
        )
    now = _now().replace(microsecond=0)
    ticket.assignee_id = assignee.id
    _touch(ticket, now)
    db.commit()
    db.refresh(ticket)
    return _ticket_dict(ticket, now=now)


@router.post("/{ticket_id}/reopen")
def post_reopen(
    ticket_id: int,
    user: User = Depends(require_role("investor")),
    db: Session = Depends(get_db),
):
    ticket = _get_ticket(db, ticket_id)
    if ticket.user_id != user.id:
        raise HTTPException(status_code=404, detail=tr("Không tìm thấy phiếu khiếu nại.", "Support ticket not found."))
    now = _now().replace(microsecond=0)
    try:
        wf.transition(db, ticket, "in_progress", user, now=now, reason="reopen")
    except wf.TransitionError as exc:
        raise HTTPException(status_code=400, detail=exc.as_detail()) from exc
    db.refresh(ticket)
    notify_svc.notify_role(
        db,
        "compliance",
        "ticket",
        f"Mở lại {ticket.public_code}",
        ticket.subject,
        link=f"/dashboard/tickets/{ticket.id}",
        title_en=f"Reopened {ticket.public_code}",
        message_en=ticket.subject,
    )
    return _ticket_dict(ticket, include_messages=True, viewer=user, now=now)
