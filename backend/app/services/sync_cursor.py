"""Race-safe creation of chain_sync_cursors rows (C5).

Two concurrent requests can both find no cursor and both insert the same cursor_key; the second
insert then fails with UNIQUE constraint failed: chain_sync_cursors.cursor_key (HTTP 500).
Insert inside a SAVEPOINT and, on conflict, reuse the row the other request committed.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.db import ChainSyncCursor


def get_or_create_cursor(db: Session, key: str, address: str, last_block: int, now: datetime | None = None) -> tuple[ChainSyncCursor, bool]:
    """Return (row, created)."""
    row = db.query(ChainSyncCursor).filter(ChainSyncCursor.cursor_key == key).one_or_none()
    if row is not None:
        return row, False
    row = ChainSyncCursor(cursor_key=key, contract_address=address, last_block=last_block,
                          updated_at=now or datetime.utcnow())
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
        return row, True
    except IntegrityError:
        existing = db.query(ChainSyncCursor).filter(ChainSyncCursor.cursor_key == key).one_or_none()
        if existing is None:
            raise
        return existing, False
