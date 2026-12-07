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


if __name__ == "__main__":
    unittest.main()
