"""C5: concurrent creation of a chain_sync_cursors row must not raise UNIQUE errors."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.db import Base, ChainSyncCursor
from app.services.sync_cursor import get_or_create_cursor


class SyncCursorRaceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.tmp.name) / 'c.db'}")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.tmp.cleanup()

    def test_second_insert_reuses_committed_row(self) -> None:
        a = self.Session()
        b = self.Session()
        # Both sessions see no cursor (the race window).
        self.assertIsNone(a.query(ChainSyncCursor).filter_by(cursor_key="k").one_or_none())
        self.assertIsNone(b.query(ChainSyncCursor).filter_by(cursor_key="k").one_or_none())
        row_a, created_a = get_or_create_cursor(a, "k", "0xabc", 5)
        a.commit()
        # b's cached view is stale; force the insert path by bypassing the first lookup.
        original = b.query

        calls = {"n": 0}

        def stale_first_query(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                class _Q:
                    def filter(self, *a, **k):
                        return self

                    def one_or_none(self):
                        return None
                return _Q()
            return original(*args, **kwargs)

        b.query = stale_first_query  # type: ignore[method-assign]
        row_b, created_b = get_or_create_cursor(b, "k", "0xabc", 5)
        b.commit()
        self.assertTrue(created_a)
        self.assertFalse(created_b)
        self.assertEqual(row_b.cursor_key, "k")
        self.assertEqual(a.query(ChainSyncCursor).count(), 1)
        a.close()
        b.close()

    def test_existing_row_returned(self) -> None:
        s = self.Session()
        get_or_create_cursor(s, "k2", "0x1", 1)
        s.commit()
        row, created = get_or_create_cursor(s, "k2", "0x2", 9)
        self.assertFalse(created)
        self.assertEqual(row.last_block, 1)
        s.close()


if __name__ == "__main__":
    unittest.main()
