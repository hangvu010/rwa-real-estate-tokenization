"""Sales v2 pieces that need no chain: terms sent to OfferingEscrow, the sync plan that turns chain
state / events into "system" transitions, and the removal of the free-mint API."""

from __future__ import annotations

import unittest
from datetime import datetime
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.services import offerings as svc

E18 = 10**18


class ChainTerms(unittest.TestCase):
    def test_terms_are_converted_to_escrow_units(self):
        o = SimpleNamespace(price_raw="50000000", soft_cap_tokens=1600, hard_cap_tokens=2688, min_purchase_tokens=2,
                            tier1_max_tokens=200, tier2_max_tokens=2000, opens_at=datetime(2027, 1, 1),
                            closes_at=datetime(2027, 1, 15), foreign_only=False, fee_bps=150, retained_tokens=672,
                            retained_lockup_days=365)
        t = svc.chain_terms(o, asset="0x" + "11" * 20, proceeds="0x" + "22" * 20, retained="0x" + "33" * 20)
        self.assertEqual(t[0], "0x" + "11" * 20)
        self.assertEqual(t[1:7], (50_000_000, 1600 * E18, 2688 * E18, 2 * E18, 200 * E18, 2000 * E18))
        self.assertEqual(t[7:9], (1798761600, 1799971200))  # naive datetimes are UTC
        self.assertEqual(t[9:], (False, "0x" + "22" * 20, 150, "0x" + "33" * 20, 672 * E18, 365 * 86400))


class SyncPlan(unittest.TestCase):
    T0 = 1_800_000_000

    def plan(self, state, chain, settled=False, now=T0, opens=T0 - 10):
        return svc.plan_sync(state, chain_status=chain, settled=settled, chain_now=now, opens_at=opens)

    def test_opens_when_the_window_starts(self):
        self.assertEqual(self.plan("scheduled", "Active"), ["open"])
        self.assertEqual(self.plan("scheduled", "Active", opens=self.T0 + 60), [])

    def test_outcomes_follow_the_chain(self):
        self.assertEqual(self.plan("open", "Succeeded"), ["succeeded"])
        self.assertEqual(self.plan("open", "Succeeded", settled=True), ["succeeded", "settled"])
        self.assertEqual(self.plan("scheduled", "Succeeded", settled=True), ["open", "succeeded", "settled"])
        self.assertEqual(self.plan("open", "Failed"), ["failed"])
        self.assertEqual(self.plan("paused", "Cancelled"), ["cancelled"])
        self.assertEqual(self.plan("succeeded", "Succeeded", settled=True), ["settled"])

    def test_nothing_to_do(self):
        self.assertEqual(self.plan("open", "Active"), [])
        self.assertEqual(self.plan("settled", "Succeeded", settled=True), [])
        self.assertEqual(self.plan("failed", "Failed"), [])


class MintApiRemoved(unittest.TestCase):
    def test_free_mint_endpoint_is_gone(self):
        from app.main import app

        paths = {getattr(r, "path", "") for r in app.routes}
        self.assertNotIn("/assets/{asset_id}/mint", paths)
        r = TestClient(app).post("/assets/1/mint", json={"to": "0x" + "11" * 20, "amount": "1"})
        self.assertIn(r.status_code, (404, 405))


class OfferingOtp(unittest.TestCase):
    def test_otp_summary_for_an_offering_subscription(self):
        import os
        import tempfile

        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        from app.main import app
        from app.models.db import AssetDossier, Base, Offering, PaymentOtp, User, get_db
        from app.services.auth import get_current_user

        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        engine = create_engine(f"sqlite:///{tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        S = sessionmaker(bind=engine, autoflush=False)
        db = S()
        db.add(User(id=4, username="investorA", display_name="A", role_label="investor", address="0x" + "44" * 20,
                    email="a@example.com"))
        d = AssetDossier(id=1, issuer_id=2, title="Căn hộ Lam Sơn", state="offering", max_supply_tokens=1000)
        db.add(d)
        db.add(Offering(id=7, dossier_id=1, state="open", chain_offering_id=3, price_raw="50000000", soft_cap_tokens=10,
                        hard_cap_tokens=100, opens_at=datetime(2027, 1, 1), closes_at=datetime(2027, 1, 9)))
        db.commit()

        def _db():
            s = S()
            try:
                yield s
            finally:
                s.close()

        user = db.get(User, 4)
        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = lambda: user
        try:
            r = TestClient(app).post("/payments/otp", json={"tx_type": "OFFERING_SUBSCRIBE", "target_id": 7, "amount": "20"})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["cost"], str(20 * 50_000_000))
            self.assertIn("Căn hộ Lam Sơn", r.json()["summary"])
            with S() as check_s:
                row = check_s.query(PaymentOtp).one()
                self.assertEqual((row.tx_type, row.target_id, row.amount), ("OFFERING_SUBSCRIBE", 7, "20"))
        finally:
            app.dependency_overrides.clear()
            db.close()
            engine.dispose()
            os.unlink(tmp.name)


if __name__ == "__main__":
    unittest.main()
