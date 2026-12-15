"""RiskAnchor.anchorAudit on a real chain, in-process API (skips unless RiskAnchor is deployed).

LAB_MODE=true DEPLOYMENTS_PATH=<json> CHAIN_RPC_URL=<rpc> pytest tests/test_audit_anchor_live.py"""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.db import Base, StateTransition, get_db
from app.services import workflow as wf


class LiveAuditAnchor(unittest.TestCase):
    def setUp(self):
        try:
            from app.services.chain import contract, load_deployments

            if not load_deployments().get("RiskAnchor"):
                raise unittest.SkipTest("RiskAnchor not deployed")
            self.risk = contract("RiskAnchor")
            self.risk.functions.latestAudit().call()
        except unittest.SkipTest:
            raise
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"chain / new RiskAnchor not reachable: {exc}")
        from app.main import app
        from app.services.auth import get_current_user

        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.S = sessionmaker(bind=self.engine, autoflush=False)
        self.app = app

        def _db():
            s = self.S()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=3, role_label="compliance", address="0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC", username="compliance")
        self.client = TestClient(app)
        self.base = int(self.risk.functions.latestAudit().call()[1])  # earlier runs on the same chain

    def tearDown(self):
        self.app.dependency_overrides.clear()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def log(self, n):
        db = self.S()
        actor = SimpleNamespace(id=3, role_label="compliance")
        for i in range(n):
            wf.append_audit(db, "asset", 1, f"s{i}", f"s{i + 1}", actor, {"now": datetime(2026, 12, 8), "reason": "live"})
        db.commit()
        db.close()

    def test_anchor_then_verify_on_chain(self):
        self.log(self.base + 3)  # the on-chain count only grows, so cover more rows than any earlier run
        r = self.client.post("/workflow/audit/anchor")
        self.assertEqual(r.status_code, 200, r.text)
        out = r.json()
        head, entries, at = self.risk.functions.latestAudit().call()
        self.assertEqual((bytes(head).hex(), int(entries)), (out["head"], out["entries"]))
        self.assertGreater(int(at), 0)
        self.assertEqual(self.client.post("/workflow/audit/anchor").status_code, 409)
        v = self.client.get("/workflow/audit/anchor").json()
        self.assertTrue(v["ok"] and v["matches"], v)
        db = self.S()
        rows = db.query(StateTransition).order_by(StateTransition.id).all()
        rows[0].reason = "đã sửa"
        prev = wf.GENESIS_HASH
        for row in rows:
            row.prev_hash, row.entry_hash = prev, wf._entry_hash(prev, row)
            prev = row.entry_hash
        db.commit()
        db.close()
        v = self.client.get("/workflow/audit/anchor").json()
        self.assertTrue(v["chain_ok"])
        self.assertFalse(v["matches"])
        self.assertFalse(v["ok"])


if __name__ == "__main__":
    unittest.main()
