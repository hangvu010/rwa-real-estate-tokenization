"""On-chain compliance rules (foreign cap, max holders, lock-up) through the API.

Unit part runs without a chain. The live part needs a running demo-up lab
(Anvil + Kubo + API) and creates its own property so it does not disturb others.
"""

from __future__ import annotations

import json
import os
import unittest
from app.core.config import LAB_DEFAULTS
from tests.live_wallet import legacy_transfer
import urllib.error
import urllib.request
from types import SimpleNamespace

from fastapi.testclient import TestClient

from tests.lab_seed import mint_legacy
from app.main import app
from app.services.auth import get_current_user
from app.services.chain import REVERT_SELECTORS, friendly_revert, revert_detail
from doc_signing_helpers import ack_and_buy, sign_deed

TOKEN = 10**18
USDC = 10**6
SEL_CAP = "0xbe67f4f7"
SEL_MAX = "0xd370acbd"
SEL_LOCK = "0xac87f20a"


class RevertMapping(unittest.TestCase):
    def test_selectors_match_contract_errors(self):
        self.assertIn(SEL_CAP, REVERT_SELECTORS)
        self.assertIn(SEL_MAX, REVERT_SELECTORS)
        self.assertIn(SEL_LOCK, REVERT_SELECTORS)

    def test_friendly_revert_finds_selector_in_node_text(self):
        raw = f"execution reverted: custom error {SEL_CAP}000000000000000000000000000000000000"
        text = friendly_revert(raw)
        self.assertIsNotNone(text)
        self.assertIn("nước ngoài", text)
        # Plain-language copy: raw hex selectors are never shown to the user.
        self.assertNotIn(SEL_CAP, text)
        self.assertNotIn("[0x", text)
        self.assertIsNone(friendly_revert("execution reverted: something else"))

    def test_revert_detail_has_no_selector(self):
        text = revert_detail("TokensLocked(address,uint256)")
        self.assertIn("khóa", text)
        self.assertNotIn(SEL_LOCK, text)
        self.assertNotIn("[0x", text)


class RulesValidation(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=99, role_label="compliance", address="0x" + "22" * 20, username="c", display_name="c"
        )

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_out_of_range_values_are_rejected_before_chain(self):
        bad = [
            {"foreign_cap_bps": 10_001, "max_holders": 0, "lockup_seconds": 0},
            {"foreign_cap_bps": -1, "max_holders": 0, "lockup_seconds": 0},
            {"foreign_cap_bps": 3000, "max_holders": -1, "lockup_seconds": 0},
            {"foreign_cap_bps": 3000, "max_holders": 0, "lockup_seconds": 3650 * 86400 + 1},
        ]
        for body in bad:
            with self.subTest(body=body):
                res = self.client.put("/rules/1", json=body)
                self.assertEqual(res.status_code, 422, res.text)


# LAB_API_URL lets the live suites target a second lab (e.g. an isolated Anvil + API on another port).
API = os.environ.get("LAB_API_URL", "http://127.0.0.1:8000")


def _call(method: str, path: str, body=None, token: str | None = None):
    # Non-custodial lab: complete 409 wallet_action_required by signing with the lab investor key,
    # like the browser wallet / E2E apiWithWallet.
    from tests.live_wallet import call_with_wallet

    return call_with_wallet(method, path, body, token)


def admin_handed_over(admin_token: str) -> bool:
    """True once POST /governance/admin/handover ran on this lab: the admin wallet no longer holds
    DEFAULT_ADMIN_ROLE, so tests of the direct admin flow do not apply (scripts/governance-demo.sh)."""
    status, ov = _call("GET", "/governance/overview", token=admin_token)
    return status == 200 and bool((ov.get("handover") or {}).get("done"))


class LiveComplianceRules(unittest.TestCase):
    """Against a running lab: the token enforces the rules, the API explains them."""

    @classmethod
    def setUpClass(cls):
        try:
            status, health = _call("GET", "/health")
        except Exception as exc:
            raise unittest.SkipTest(f"lab API is not up: {exc}")
        if not health.get("ipfs"):
            raise unittest.SkipTest("IPFS is not up")
        cls.t = {}
        for name in ("compliance", "issuer", "investorA", "investorB"):
            status, body = _call("POST", "/auth/login", {"username": name, "password": "lab"})
            if status != 200:
                raise unittest.SkipTest("lab users not seeded")
            cls.t[name] = body["access_token"]
        _, accounts = _call("GET", "/auth/accounts")
        cls.acc = {a["username"]: a for a in accounts}

        comp = cls.t["compliance"]
        for name, foreign in (("issuer", "false"), ("investorA", "false"), ("investorB", "true")):
            status, body = _call("POST", f"/kyc/whitelist/{cls.acc[name]['id']}?foreign={foreign}", token=comp)
            assert status == 200, body
        status, asset = _call(
            "POST",
            "/assets",
            {"title": "Rules test", "subtype": "apartment", "location": "Q2", "symbol": "RUL"},
            cls.t["issuer"],
        )
        assert status == 200, asset
        cls.asset_id = asset["id"]
        issuer_addr = cls.acc["issuer"]["address"]
        mint_legacy(asset["token_address"], issuer_addr, 1000 * TOKEN)
        sign_deed(_call, cls.asset_id, cls.t["issuer"], cls.t["compliance"])
        status, body = _call(
            "POST",
            "/sales",
            {"asset_id": cls.asset_id, "amount": str(1000 * TOKEN), "price_per_token": str(USDC)},
            cls.t["issuer"],
        )
        assert status == 200, body
        for name in ("investorA", "investorB"):
            _call("POST", "/usdc/faucet", {"amount": str(5000 * USDC)}, cls.t[name])

    def test_1_defaults_then_compliance_sets_rules(self):
        status, rules = _call("GET", f"/rules/{self.asset_id}", token=self.t["investorA"])
        self.assertEqual(status, 200, rules)
        self.assertEqual(rules["foreign_cap_bps"], 3000)
        self.assertEqual(rules["max_holders"], 50)
        self.assertEqual(rules["lockup_seconds"], 0)
        self.assertEqual(rules["holder_count"], 1)

        status, body = _call(
            "PUT",
            f"/rules/{self.asset_id}",
            {"foreign_cap_bps": 1000, "max_holders": 3, "lockup_seconds": 3600},
            self.t["compliance"],
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(body["foreign_cap_bps"], 1000)
        self.assertEqual(body["foreign_cap"], str(100 * TOKEN))

        status, wallets = _call("GET", "/kyc/lab-wallets", token=self.t["compliance"])
        by_name = {w["username"]: w for w in wallets}
        self.assertTrue(by_name["investorB"]["foreign"])
        self.assertFalse(by_name["investorA"]["foreign"])

    def test_2_foreign_cap_blocks_primary_buy(self):
        status, body = ack_and_buy(_call, self.asset_id, {"amount": str(101 * TOKEN)}, self.t["investorB"])
        self.assertEqual(status, 400, body)
        self.assertNotIn("[0x", body["detail"])
        self.assertIn("nước ngoài", body["detail"])
        status, body = ack_and_buy(_call, self.asset_id, {"amount": str(100 * TOKEN)}, self.t["investorB"])
        self.assertEqual(status, 200, body)
        _, rules = _call("GET", f"/rules/{self.asset_id}", token=self.t["investorB"])
        self.assertEqual(rules["foreign_held"], str(100 * TOKEN))
        self.assertEqual(rules["foreign_share_bps"], 1000)

    def test_3_lockup_blocks_resale(self):
        status, body = ack_and_buy(_call, self.asset_id, {"amount": str(10 * TOKEN)}, self.t["investorA"])
        self.assertEqual(status, 200, body)
        status, detail = _call("GET", f"/assets/{self.asset_id}", token=self.t["investorA"])
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["rules"]["mine"]["locked"], str(10 * TOKEN))
        self.assertGreater(detail["rules"]["mine"]["locked_until"], 0)

        status, body = _call(
            "POST",
            "/market/listings",
            {"asset_id": self.asset_id, "amount": str(5 * TOKEN), "price_per_token": str(USDC)},
            self.t["investorA"],
        )
        self.assertEqual(status, 400, body)
        self.assertIn("khóa", body["detail"])
        to_b = self.acc["investorB"]["address"]
        # Off-market P2P is disabled by default (P2-04), so send the same token transfer on chain,
        # signed by investorA's public lab key, and check the lockup revert.
        _, asset = _call("GET", f"/assets/{self.asset_id}", token=self.t["investorA"])
        status, body = legacy_transfer(asset["token_address"], LAB_DEFAULTS["investor_a_private_key"], to_b, TOKEN)
        self.assertEqual(status, 400, body)
        self.assertIn("khóa", body["detail"])

    def test_4_max_holders(self):
        # issuer + investorB + investorA = 3. Lowering max below the count only blocks new holders.
        _, rules = _call("GET", f"/rules/{self.asset_id}", token=self.t["investorA"])
        self.assertEqual(rules["holder_count"], 3)
        status, body = _call(
            "PUT",
            f"/rules/{self.asset_id}",
            {"foreign_cap_bps": 1000, "max_holders": 2, "lockup_seconds": 3600},
            self.t["compliance"],
        )
        self.assertEqual(status, 200, body)
        status, body = ack_and_buy(_call, self.asset_id, {"amount": str(TOKEN)}, self.t["investorA"])
        self.assertEqual(status, 200, body)  # existing holder may still buy

    def test_5_nationality_change_resyncs(self):
        comp = self.t["compliance"]
        status, body = _call("POST", "/kyc/nationality", {"user_id": self.acc["investorB"]["id"], "foreign": False}, comp)
        self.assertEqual(status, 200, body)
        _, rules = _call("GET", f"/rules/{self.asset_id}", token=comp)
        self.assertEqual(rules["foreign_held"], "0")
        status, body = _call("POST", "/kyc/nationality", {"user_id": self.acc["investorB"]["id"], "foreign": True}, comp)
        self.assertEqual(status, 200, body)
        _, rules = _call("GET", f"/rules/{self.asset_id}", token=comp)
        self.assertEqual(rules["foreign_held"], str(100 * TOKEN))


if __name__ == "__main__":
    unittest.main()
