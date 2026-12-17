"""Test defaults: the suite runs in lab mode (public Anvil keys, lab JWT secret) unless a test
builds its own Settings. A real deployment never sets LAB_MODE (see README, "Giới hạn và mô hình
lưu ký")."""

import os
import sys

os.environ.setdefault("LAB_MODE", "true")

# On Windows, SQLite file handles kept open by SQLAlchemy's default QueuePool prevent
# unittest tearDown/addCleanup from unlinking temp .db files (PermissionError WinError 32).
# Defaulting file-backed sqlite:/// engines to NullPool in tests releases handles on close().
if sys.platform == "win32":
    import sqlalchemy
    from sqlalchemy.pool import NullPool

    _orig_create_engine = sqlalchemy.create_engine

    def _win_sqlite_create_engine(url, *args, **kwargs):
        url_str = str(url)
        if url_str.startswith("sqlite:///") and url_str != "sqlite:///:memory:" and "poolclass" not in kwargs:
            kwargs["poolclass"] = NullPool
        return _orig_create_engine(url, *args, **kwargs)

    sqlalchemy.create_engine = _win_sqlite_create_engine
