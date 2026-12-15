"""Audit-log head anchored on RiskAnchor (P0): the backend anchors the entry_hash of the newest
state-transition row and the row count; verify proves the off-chain log still contains the anchored
prefix unchanged, even if someone rewrote rows and recomputed the whole hash chain."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.db import AuditAnchor, Base, StateTransition, get_db
from app.services import audit_anchor as aa
from app.services import workflow as wf

COMPLIANCE = SimpleNamespace(id=3, role_label="compliance")
NOW = datetime(2026, 12, 8, 3, 0, 0)


class AuditAnchorService(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        self.chain = {"head": None, "entries": 0, "at": 0}
        self.sent = []

        def send(head_hex, entries, actor_id, db):
            self.sent.append((head_hex, entries))
            self.chain.update(head=head_hex, entries=entries, at=1_800_000_000)
            return "0x" + "ab" * 32

        def read():
            return dict(self.chain)

        self.patches = [patch.object(aa, "_send_anchor", side_effect=send), patch.object(aa, "_read_latest", side_effect=read),
                        patch.object(aa, "available", return_value=True)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.db.close()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def log(self, n):
        for i in range(n):
            wf.append_audit(self.db, "asset", 1, f"s{i}", f"s{i + 1}", COMPLIANCE, {"now": NOW, "reason": "x"})
        self.db.commit()

    def test_anchor_covers_the_newest_entry(self):
        self.log(3)
        out = aa.anchor(self.db, COMPLIANCE)
        last = self.db.query(StateTransition).order_by(StateTransition.id.desc()).first()
        self.assertEqual(self.sent, [(last.entry_hash, 3)])
        self.assertEqual((out["head"], out["entries"], out["tx_hash"]), (last.entry_hash, 3, "0x" + "ab" * 32))
        row = self.db.query(AuditAnchor).one()
        self.assertEqual((row.head, row.entries, row.last_transition_id), (last.entry_hash, 3, last.id))

    def test_nothing_new_or_empty_log_is_refused(self):
        with self.assertRaises(aa.AnchorError) as e:
            aa.anchor(self.db, COMPLIANCE)
        self.assertEqual(e.exception.code, "empty_log")
        self.log(2)
        aa.anchor(self.db, COMPLIANCE)
        with self.assertRaises(aa.AnchorError) as e:
            aa.anchor(self.db, COMPLIANCE)
        self.assertEqual(e.exception.code, "already_anchored")
        self.log(1)
        self.assertEqual(aa.anchor(self.db, COMPLIANCE)["entries"], 3)

    def test_broken_log_is_never_anchored(self):
        self.log(2)
        self.db.query(StateTransition).first().reason = "sửa lén"
        self.db.commit()
        with self.assertRaises(aa.AnchorError) as e:
            aa.anchor(self.db, COMPLIANCE)
        self.assertEqual(e.exception.code, "log_broken")
        self.assertEqual(self.sent, [])

    def test_verify_ok_then_entries_since(self):
        self.log(2)
        aa.anchor(self.db, COMPLIANCE)
        self.log(2)
        v = aa.verify(self.db)
        self.assertTrue(v["ok"])
        self.assertTrue(v["matches"])
        self.assertEqual((v["anchored"]["entries"], v["entries"], v["entries_since_anchor"]), (2, 4, 2))

    def test_verify_catches_a_rewritten_and_rehashed_log(self):
        self.log(3)
        aa.anchor(self.db, COMPLIANCE)
        # Attacker edits row 2 and recomputes every hash: the local chain verifies again...
        rows = self.db.query(StateTransition).order_by(StateTransition.id).all()
        rows[1].reason = "đã sửa"
        prev = wf.GENESIS_HASH
        for r in rows:
            r.prev_hash = prev
            r.entry_hash = wf._entry_hash(prev, r)
            prev = r.entry_hash
        self.db.commit()
        self.assertEqual(wf.verify_chain(self.db), (True, None))
        # ...but no longer matches the head anchored on chain.
        v = aa.verify(self.db)
        self.assertFalse(v["matches"])
        self.assertFalse(v["ok"])
        self.assertTrue(v["chain_ok"])

    def test_verify_without_anchor(self):
        self.log(1)
        v = aa.verify(self.db)
        self.assertIsNone(v["anchored"])
        self.assertTrue(v["ok"])
        self.assertIsNone(v["matches"])


class AuditAnchorApi(unittest.TestCase):
    def test_routes_and_roles(self):
        from app.main import app
        from app.services.auth import get_current_user

        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        engine = create_engine(f"sqlite:///{tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        S = sessionmaker(bind=engine, autoflush=False)
        who = {"u": SimpleNamespace(id=2, role_label="issuer", address="0x" + "11" * 20)}

        def _db():
            s = S()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = lambda: who["u"]
        try:
            c = TestClient(app)
            self.assertEqual(c.post("/workflow/audit/anchor").status_code, 403)
            who["u"] = SimpleNamespace(id=3, role_label="compliance", address="0x" + "22" * 20)
            with patch.object(aa, "available", return_value=True), \
                    patch.object(aa, "_read_latest", return_value={"head": None, "entries": 0, "at": 0}):
                r = c.post("/workflow/audit/anchor")
                self.assertEqual(r.status_code, 409, r.text)
                self.assertEqual(r.json()["detail"]["code"], "empty_log")
                r = c.get("/workflow/audit/anchor")
                self.assertEqual(r.status_code, 200, r.text)
                self.assertIn("matches", r.json())
        finally:
            app.dependency_overrides.clear()
            engine.dispose()
            os.unlink(tmp.name)


if __name__ == "__main__":
    unittest.main()
