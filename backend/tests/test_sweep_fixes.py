"""Regression tests for the full-app bug sweep (Nov 2026).

Unit part runs without a chain. The live part needs a running demo-up lab
deployed from this commit and restores the wallets it touches.
"""

from __future__ import annotations

import json
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.units import fmt_tokens, fmt_usdc, parse_positive_int
from app.main import app
from app.services.auth import get_current_user
from app.services.chain import REVERT_SELECTORS
from doc_signing_helpers import sign_deed
from test_compliance_rules import API, TOKEN, USDC, _call
from tests.lab_seed import mint_legacy  # noqa: E402

SEL_SALE_OPEN = "0x96ebe029"
ORIGIN = "http://127.0.0.1:3000"


class Units(unittest.TestCase):
    def test_vietnamese_amounts(self):
        self.assertEqual(fmt_tokens(1_500_000_000_000_000_000, "SUN"), "1,5 SUN")
        self.assertEqual(fmt_tokens(1000 * TOKEN), "1.000")
        self.assertEqual(fmt_usdc(15_000 * USDC), "15.000 mUSDC")

    def test_parse_positive_int_is_vietnamese(self):
        for raw, word in (("0", "lớn hơn 0"), ("-5", "lớn hơn 0"), ("abc", "không hợp lệ")):
            with self.subTest(raw=raw):
                with self.assertRaises(Exception) as ctx:
                    parse_positive_int(raw, "amount")
                self.assertIn(word, ctx.exception.detail)
                self.assertIn("Số lượng", ctx.exception.detail)

    def test_sale_already_open_selector_is_mapped(self):
        self.assertIn(SEL_SALE_OPEN, REVERT_SELECTORS)


class ApiValidation(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=2, role_label="issuer", address="0x" + "11" * 20, username="issuer", display_name="Issuer"
        )

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_transfer_amounts_rejected_before_chain(self):
        row = SimpleNamespace(token_address="0x" + "33" * 20)
        with patch("app.api.assets._token_for_asset", return_value=(row, None)):
            for path in ("/assets/1/transfer",):
                for amount in ("0", "-1", "abc"):
                    with self.subTest(path=path, amount=amount):
                        res = self.client.post(path, json={"to": "0x" + "44" * 20, "amount": amount})
                        self.assertEqual(res.status_code, 400, res.text)
                res = self.client.post(path, json={"to": "not-an-address", "amount": "1"})
                self.assertEqual(res.status_code, 400, res.text)
                self.assertIn("Địa chỉ ví", res.json()["detail"])

    def test_unhandled_error_keeps_cors(self):
        with patch("app.api.usdc._balance", side_effect=RuntimeError("rpc exploded")):
            res = self.client.get("/usdc/me", headers={"Origin": ORIGIN})
        self.assertEqual(res.status_code, 500)
        self.assertEqual(res.headers.get("access-control-allow-origin"), ORIGIN)
        self.assertIn("rpc exploded", res.json()["detail"])


def _raw(method: str, path: str, headers: dict, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"{API}{path}", data=data, headers={"content-type": "application/json", **headers}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


class LiveSweepFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            status, health = _call("GET", "/health")
        except Exception as exc:
            raise unittest.SkipTest(f"lab API is not up: {exc}")
        if not health.get("ipfs"):
            raise unittest.SkipTest("IPFS is not up")
        cls.t = {}
        for name in ("admin", "compliance", "issuer", "investorA", "investorB"):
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
            {"title": "Sweep test", "subtype": "apartment", "location": "Q3", "symbol": "SWP"},
            cls.t["issuer"],
        )
        assert status == 200, asset
        cls.asset_id = asset["id"]
        mint_legacy(asset["token_address"], cls.acc["investorA"]["address"], 10 * TOKEN)
        mint_legacy(asset["token_address"], cls.acc["issuer"]["address"], 100 * TOKEN)
        sign_deed(_call, cls.asset_id, cls.t["issuer"], comp)
        for name in ("investorA", "investorB"):
            _call("POST", "/usdc/faucet", {"amount": str(5000 * USDC)}, cls.t[name])

    def test_bearer_wins_over_cookie_and_logout_revokes(self):
        _, a = _call("POST", "/auth/login", {"username": "investorA", "password": "lab"})
        _, b = _call("POST", "/auth/login", {"username": "investorB", "password": "lab"})
        status, me = _raw(
            "GET", "/auth/me", {"authorization": f"Bearer {b['access_token']}", "cookie": f"lab_session={a['access_token']}"}
        )
        self.assertEqual(status, 200, me)
        self.assertEqual(me["username"], "investorB")
        status, body = _raw("POST", "/auth/logout", {"authorization": f"Bearer {b['access_token']}"})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["revoked"])
        status, body = _raw("GET", "/auth/me", {"authorization": f"Bearer {b['access_token']}"})
        self.assertEqual(status, 401, body)

    def test_kyc_duplicates_reject_and_removed_status(self):
        inv, comp = self.t["investorB"], self.t["compliance"]
        uid = self.acc["investorB"]["id"]
        status, body = _call("POST", "/kyc/submit", {"full_name": "B", "id_number": "X1"}, inv)
        self.assertEqual(status, 409, body)  # already verified
        try:
            status, body = _call("POST", f"/kyc/unwhitelist/{uid}", token=comp)
            self.assertEqual(status, 200, body)
            _, st = _call("GET", "/kyc/status", token=inv)
            self.assertFalse(st["verified"])
            self.assertTrue(st["removed"])
            status, first = _call("POST", "/kyc/submit", {"full_name": "B", "id_number": "X1"}, inv)
            self.assertEqual(status, 200, first)
            status, body = _call("POST", "/kyc/submit", {"full_name": "B", "id_number": "X1"}, inv)
            self.assertEqual(status, 409, body)  # one pending file at a time
            _, pending = _call("GET", "/kyc/pending", token=comp)
            row = next(p for p in pending if p["id"] == first["id"])
            self.assertFalse(row["verified"])
            status, body = _call("POST", f"/kyc/{first['id']}/reject", token=comp)
            self.assertEqual(status, 200, body)
            status, body = _call("POST", f"/kyc/{first['id']}/reject", token=comp)
            self.assertEqual(status, 400, body)
        finally:
            _call("POST", f"/kyc/whitelist/{uid}?foreign=true", token=comp)
        _, st = _call("GET", "/kyc/status", token=inv)
        self.assertTrue(st["verified"])
        self.assertTrue(st["foreign"])

    def test_sale_cannot_be_reopened_while_open(self):
        iss = self.t["issuer"]
        body = {"asset_id": self.asset_id, "amount": str(20 * TOKEN), "price_per_token": str(USDC)}
        status, res = _call("POST", "/sales", body, iss)
        self.assertEqual(status, 200, res)
        status, res = _call("POST", "/sales", {**body, "price_per_token": "1"}, iss)
        self.assertEqual(status, 400, res)
        self.assertIn(SEL_SALE_OPEN, res["detail"])
        status, res = _call("POST", f"/sales/{self.asset_id}/close", token=iss)
        self.assertEqual(status, 200, res)

    def test_listing_escrows_tokens_so_they_cannot_be_promised_twice(self):
        inv = self.t["investorA"]
        mk = lambda n: {"asset_id": self.asset_id, "amount": str(n * TOKEN), "price_per_token": str(USDC)}  # noqa: E731
        status, before = _call("GET", f"/assets/{self.asset_id}/balance/{self.acc['investorA']['address']}")
        self.assertEqual(status, 200, before)
        status, first = _call("POST", "/market/listings", mk(6), inv)
        self.assertEqual(status, 200, first)
        self.assertEqual(first["seller_display_name"], "Investor A")
        self.assertTrue(first["escrow"])
        # The 6 tokens left the wallet: they cannot be listed or transferred again.
        status, after = _call("GET", f"/assets/{self.asset_id}/balance/{self.acc['investorA']['address']}")
        self.assertEqual(int(after["balance"]), int(before["balance"]) - 6 * TOKEN)
        status, body = _call("POST", "/market/listings", mk(int(after["balance"]) // TOKEN + 1), inv)
        self.assertEqual(status, 400, body)
        self.assertIn("niêm yết", body["detail"])
        # Cancel returns the escrow.
        status, body = _call("POST", f"/market/listings/{first['chain_id']}/cancel", token=inv)
        self.assertEqual(status, 200, body)
        status, back = _call("GET", f"/assets/{self.asset_id}/balance/{self.acc['investorA']['address']}")
        self.assertEqual(back["balance"], before["balance"])

    def test_my_flags_paused_and_frozen(self):
        admin, comp, inv = self.t["admin"], self.t["compliance"], self.t["investorA"]
        uid = self.acc["investorA"]["id"]
        from tests.test_compliance_rules import admin_handed_over

        if admin_handed_over(admin):
            self.skipTest("admin pause moved to the multisig (see test_governance_live)")
        try:
            _call("POST", f"/admin/assets/{self.asset_id}/pause", token=admin)
            _call("POST", "/kyc/freeze", {"asset_id": self.asset_id, "user_id": uid, "frozen": True, "reason_code": "OTHER", "reason_text": "Live test freeze or unfreeze reason", "basis_doc_sha256": "beac364c8ed8065c8654a45da61400dd92a951bd36bf3c6a7adbaa3688ba89d2"}, comp)
            status, flags = _call("GET", "/kyc/my-flags", token=inv)
            self.assertEqual(status, 200, flags)
            mine = next(f for f in flags if f["asset_id"] == self.asset_id)
            self.assertTrue(mine["paused"])
            self.assertTrue(mine["frozen"])
        finally:
            _call("POST", f"/admin/assets/{self.asset_id}/unpause", token=admin)
            _call("POST", "/kyc/freeze", {"asset_id": self.asset_id, "user_id": uid, "frozen": False, "reason_code": "OTHER", "reason_text": "Live test freeze or unfreeze reason", "basis_doc_sha256": "beac364c8ed8065c8654a45da61400dd92a951bd36bf3c6a7adbaa3688ba89d2"}, comp)
        _, flags = _call("GET", "/kyc/my-flags", token=inv)
        mine = next(f for f in flags if f["asset_id"] == self.asset_id)
        self.assertFalse(mine["paused"] or mine["frozen"])


if __name__ == "__main__":
    unittest.main()
